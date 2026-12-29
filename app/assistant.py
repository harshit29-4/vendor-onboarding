"""Mira's two writing jobs: a message to the vendor, and answers for the reviewer.

Both use only the case and the policy sections found for it. If the AI is
unavailable or its text fails a guardrail, the vendor message falls back to a
fixed template, so the app never depends on the AI to ask for a document.
"""

import json
import re
from dataclasses import dataclass, field

from app import guardrails, policy, prompts
from app.ai import ReaderUnavailable
from app.checks import ASK_VENDOR, DOCUMENT_NAMES, FAILED
from app.guardrails import safe_name
from app.permissions import require

MESSAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string"},
        "body": {"type": "string"},
        "policy_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["subject", "body", "policy_ids"],
    "additionalProperties": False,
}
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "can_answer": {"type": "boolean"},
        "answer": {"type": "string"},
        "policy_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["can_answer", "answer", "policy_ids"],
    "additionalProperties": False,
}

WRITE_PROMPT = prompts.IDENTITY + "\n" + prompts.WRITE
ANSWER_PROMPT = prompts.IDENTITY + "\n" + prompts.ANSWER


@dataclass
class Draft:
    subject: str
    body: str
    policy_ids: list
    written_by: str                                # "Mira", "template" or "standard"
    problems: list = field(default_factory=list)   # Why a template was used.


@dataclass
class Reply:
    answer: str
    policy_ids: list
    answered: bool


def draft_message(choose_ai, form, findings, log=None) -> Draft:
    """Draft the email that asks a vendor for what is missing or wrong."""
    require("ai", "draft_message")
    failed = [f for f in findings if f.outcome == FAILED and f.action == ASK_VENDOR]
    if not failed:
        raise ValueError("There is nothing to ask the vendor")
    passages = policy.for_checks([f.check for f in failed])
    given = [p.id for p in passages]
    material = json.dumps({
        "vendor_name": _business(form),
        "problems": [{"found": guardrails.hide_numbers(f.message), "why": " ".join(_why(f))}
                     for f in failed],
        "policy": {p.id: p.text for p in passages},
    }, ensure_ascii=False)
    differ = _which_differ(failed)
    fallback = _template(form, failed, given, differ)
    try:
        answer = _ask(choose_ai, "draft_message", WRITE_PROMPT, MESSAGE_SCHEMA, material, log)
    except ReaderUnavailable as error:
        fallback.problems = [str(error)]
        return fallback
    if answer is None:
        fallback.problems = ["The AI did not return a usable answer"]
        return fallback
    # The check reads the whole email, with every word that the vendor typed already in it.
    body = letter(form, answer["body"].strip() + differ)
    asked = {name for f in failed for name in f.asks}
    problems = guardrails.problems_with_message(
        answer["subject"], body, _must_mention(failed), answer["policy_ids"], given,
        [label for name, label in DOCUMENT_NAMES.items() if name not in asked])
    if problems:
        fallback.problems = problems
        _note(log, problems)
        return fallback
    return Draft(answer["subject"].strip(), body, answer["policy_ids"], "Mira")


def answer_question(choose_ai, question, decision, findings, log=None) -> Reply:
    """Answer a reviewer's question from the case and the policy."""
    require("ai", "answer_question")
    if problem := guardrails.problem_with_question(question):
        return Reply(problem, [], False)
    failed = [f.check for f in findings if f.outcome == FAILED]
    # The search puts the best sections first. The policy is short, so the rest comes along too,
    # and a question in unusual words still meets the section that answers it.
    closest = list(dict.fromkeys(policy.search(question) + policy.for_checks(failed)))[:6]
    passages = list(dict.fromkeys([*closest, *policy.sections()]))
    material = json.dumps({
        "result": decision.status.replace("_", " "),
        "next_step": decision.next_step,
        "checks": [{"check": f.title, "outcome": f.outcome.replace("_", " "),
                    "found": guardrails.hide_numbers(f.message)} for f in findings],
        "closest_policy_sections": [p.id for p in closest],
        "policy": {p.id: f"{p.title}. {p.text}" for p in passages},
        "question": guardrails.hide_numbers(question.strip()),
    }, ensure_ascii=False)
    try:
        answer = _ask(choose_ai, "answer_question", ANSWER_PROMPT, ANSWER_SCHEMA, material, log)
    except ReaderUnavailable as error:
        return Reply(str(error), [], False)
    if answer is None:
        return Reply("Mira could not answer. Please try again.", [], False)
    if not answer["can_answer"]:
        return Reply("The case and the policy do not answer this.", [], False)
    given = [p.id for p in passages]
    problems = guardrails.problems_with_answer(answer["answer"], answer["policy_ids"], given,
                                               material)
    if problems:
        _note(log, problems)
        return Reply("Mira's answer was held back, because it could not be confirmed from the "
                     "case and the policy.", [], False)
    return Reply(answer["answer"].strip(), answer["policy_ids"], True)


def _ask(choose_ai, job, prompt, schema, material, log):
    """Send one text request and return the parsed answer, or None if it is unusable."""
    reply = choose_ai().ask(prompt, schema, [], material, log=log, job=job)
    try:
        answer = json.loads(reply.text)
    except json.JSONDecodeError:
        return None
    if not isinstance(answer, dict) or set(schema["required"]) - set(answer):
        return None
    answer["policy_ids"] = [str(i).strip(" .") for i in answer["policy_ids"]]
    return answer


def letter(form, text):
    """Add the greeting and the sign-off. If the AI wrote its own, they are taken off first."""
    name = safe_name(form.get("contact_name"), "vendor")
    text = re.sub(rf"^(Dear|Hello|Hi)\s+{re.escape(name)}\s*[,.:]?\s*", "", text.strip(), flags=re.I)
    text = re.sub(r"\s*\b(Kind |Best )?Regards,?\s*Accounts team\.?$", "", text, flags=re.I)
    return f"Dear {name},\n\n{text.strip()}\n\nRegards,\nAccounts team"


def _business(form):
    return safe_name(form.get("trade_name"), "") or safe_name(form.get("legal_name"),
                                                              "your business")


def _note(log, problems):
    if log:
        log.guardrail(problems)


def _must_mention(failed):
    """Words the email has to contain, so nothing on the list is forgotten."""
    names = [name for name in DOCUMENT_NAMES.values()
             if any(f"The {name} " in f.message or f"the {name}" in f.message
                    for f in failed)]
    words = {"signed declaration of no GST registration": "declaration",
             "ISO 9001 certificate": "ISO"}
    needed = [words.get(name, name) for name in names]
    by_check = {2: "PAN", 3: "GST", 4: "bank", 5: "ISO"}
    typed = {"phone": "phone", "udyam_number": "Udyam"}
    return needed + [by_check[f.check] for f in failed if f.check in by_check] \
        + [word for key, word in typed.items() if any(key in f.asks for f in failed)]


# Why each thing is needed, for the text that is used when Mira's draft cannot be.
WHY = {
    "pan_card": "We need it to confirm who the business belongs to for tax.",
    "cancelled_cheque": "We need it to confirm the account that we will pay into.",
    "gst_certificate": "We need it to confirm the registered name and GST number of your "
                       "business.",
    "gst_declaration": "Without a GST number, we need your signed statement that you are not "
                       "registered.",
    "incorporation_certificate": "We need it to confirm that the company is registered "
                                 "under this name.",
    "udyam_certificate": "We need it because the form says you are a micro or small "
                         "enterprise.",
    "phone": "We call this number before we ever change your bank details.",
    "udyam_number": "We need it to record you as a micro or small enterprise.",
    "iso_certificate": "We need a valid one because our colleague asked for a supplier with ISO "
                       "9001.",
}
WHY_CHECK = {
    2: "We cannot register a business without a valid PAN.",
    3: "We need the right number to match your GST invoices to your business.",
    4: "We cannot pay into an account with an invalid number.",
    6: "We can only pay you when the form and the documents say the same.",
}


def _why(finding):
    if finding.check in WHY_CHECK:
        return [WHY_CHECK[finding.check]]
    return [WHY[name] for name in finding.asks if name in WHY]


def ask_list(findings):
    """One line for each thing that a vendor still has to send or correct, with the reason."""
    return ["- " + " ".join([guardrails.hide_numbers(f.message), *_why(f)]) for f in findings
            if f.outcome == FAILED and f.action == ASK_VENDOR]


def _which_differ(failed):
    """The values that differ between the form and a document, by their last digits only."""
    lines = []
    for finding in failed:
        if finding.check != 6:
            continue
        pairs = zip(finding.evidence[::2], finding.evidence[1::2], strict=True)
        for form, paper in pairs:
            lines.append(f"- {form['label']}: {_ending(form['value'])} on the form, "
                         f"{_ending(paper['value'])} on the {paper['source']}")
    return "\n\nThese details differ:\n" + "\n".join(lines) if lines else ""


def _ending(value):
    if re.search(r"\d", value):
        return f"ends in {re.sub(r'[^0-9A-Za-z]', '', value)[-4:]}"
    return f'"{safe_name(value, "another name")}"'


def _template(form, failed, given, differ):
    lines = ask_list(failed)
    return Draft(
        f"More information needed for {_business(form)}",
        letter(form, "Thank you for your details. We cannot finish your registration yet, for "
                      "this reason:\n\n" + "\n".join(lines) + differ
                      + "\n\nPlease correct this and send it using the link below."),
        given, "template")
