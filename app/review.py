"""What a person can answer: one finding at a time, or a phone call for a freeze."""

import hashlib
import json
from dataclasses import replace

from app import numbers as n
from app.checks import ASK_REVIEWER, FAILED, FREEZE, NOT_RUN, PASSED


def fingerprint(finding) -> str:
    """Changes when the values behind a finding change, so an old answer no longer counts."""
    seen = json.dumps([finding.check, finding.message, finding.evidence], sort_keys=True)
    return hashlib.sha256(seen.encode()).hexdigest()


def open_questions(findings, answers):
    """The findings that a reviewer still has to answer."""
    waiting = [f for f in findings if fingerprint(f) not in answers]
    asked = [f for f in waiting if f.outcome == FAILED and f.action == ASK_REVIEWER]
    return asked or [f for f in waiting if f.outcome == NOT_RUN]


def frozen_by(findings, answers):
    return [f for f in findings if f.outcome == FAILED and f.action == FREEZE
            and fingerprint(f) not in answers]


def apply_answers(findings, answers):
    """The findings with every answered one marked as accepted by that person."""
    result = []
    for f in findings:
        answer = answers.get(fingerprint(f))
        if answer:
            f = replace(f, outcome=PASSED, action=None, highlight=True, accepted=True,
                        message=f"{f.message} Accepted by {answer['by']}: {answer['reason']}")
        result.append(f)
    return result


def who_took_part(request, answers):
    """Who may not approve this case, and why: each name with what that person already did."""
    took_part = {request["requester"]: "asked for this change" if request["type"] == "bank_change"
                 else "asked for this vendor"}
    for answer in answers.values():
        took_part.setdefault(answer["by"], "made the call" if answer["reason"].startswith("Called ")
                             else "accepted a finding")
    return took_part


def problem_with_person(name, took_part):
    """Say why this person may not go on with the case, or None if they may.

    Names are typed in this demo. With a login, they would come from the account.
    """
    for other, what in took_part.items():
        if n.same(name, other, n.clean_name):
            return f"{other} {what}, so a different person has to do this."
    return None


def problem_with_digits(said, form):
    """Compare the digits that the vendor read out with the new account number."""
    said = n.clean_code(said)
    if len(said) != 4 or not said.isdigit():
        return "Enter the last four digits of the new account, as the vendor said them."
    if said != n.clean_code(form.get("account_number"))[-4:]:
        return (f"The vendor said {said}, but the new account does not end in that. "
                "The case stays frozen.")
    return None


def problem_with_call(number_called, trusted, form):
    """Say why a call cannot release a freeze, or None if it can."""
    on_file = (trusted or {}).get("phone")
    if not on_file:
        return ("No phone number was on file before the change, so no call can confirm it. "
                "The case stays frozen.")
    if n.same(number_called, on_file, n.clean_phone):
        return None
    if n.same(number_called, form.get("phone"), n.clean_phone):
        return ("That number came with the change, so it may belong to the person who sent it. "
                f"Call {on_file} instead.")
    return f"That number was not on file before the change. Call {on_file} instead."
