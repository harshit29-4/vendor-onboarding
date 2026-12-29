"""Takes one submission through the stages, and saves each result as it happens.

The case page reads the saved stages, so what is on screen is what really ran.
"""

import json
import time
from datetime import date

from app import store
from app.ai import ReaderUnavailable
from app import numbers as n
from app.assistant import draft_message
from app.checks import (BANK_DETAILS, FAILED, FORM_FIELDS, NOT_NEEDED, NOT_RUN,
                        REJECT, Submission, check_not_shared, run_all_checks,
                        run_known_vendor_checks)
from app.decide import decide
from app.notices import for_result
from app.review import apply_answers
from app.reader import (fill_missing, look_again_at, look_for_missing, read_documents,
                        second_look)

STAGES = {
    1: "Requested",
    2: "Known?",
    3: "Read",
    4: "Complete?",
    5: "Valid?",
    6: "Consistent?",
    7: "Changed?",
    8: "Decision",
    9: "Approval",
}
# Which checks belong to which stage.
STAGE_CHECKS = {2: (10, 11, 15), 4: (1, 14), 5: (2, 3, 4, 5), 6: (6, 7, 8, 9),
                7: (12, 13)}


def start(db, submission_id):
    """Show all stages as waiting. The request itself is already done."""
    for number, title in STAGES.items():
        store.set_stage(db, submission_id, number, title, "waiting")
    request = _load(db, submission_id)["request"]
    store.set_stage(db, submission_id, 1, STAGES[1], "passed",
                    f"{request['requester']}, {request['department']}: {request['reason']}")


def trusted_details(source):
    """What to remember from a first submission or from an active vendor."""
    return {key: source.get(key) for key in ("legal_name", "email", "phone", *BANK_DETAILS)}


def find_vendor(db, form):
    """The active vendor that a bank change is about, or None."""
    pan, gstin = n.clean_code(form.get("pan")), n.clean_code(form.get("gstin"))
    for vendor in store.active_vendors(db):
        if pan and n.clean_code(vendor["pan"]) == pan and n.clean_code(vendor["gstin"]) == gstin:
            return vendor
    return None


def run(db, choose_ai, submission_id, files, pause=0.0):
    """Run every stage. pause leaves a moment between the quick ones, so people can follow."""
    row = _load(db, submission_id)

    def show(number, state, result=""):
        store.set_stage(db, submission_id, number, STAGES[number], state, result)

    def begin(number):
        show(number, "running")
        time.sleep(pause)

    begin(2)
    known = run_known_vendor_checks(_submission(db, row, []))
    store.save_findings(db, submission_id, known)  # Before each result shows, so the page has it.
    show(2, *_summary(known, 2))
    if any(f.action == REJECT for f in known):
        return _finish(db, row, submission_id, known, show, skip=range(3, 8))

    show(3, "running", f"Reading {len(files)} documents")
    try:
        ai = choose_ai()
        cache, log = store.ReadingCache(db, row["case_at"]), store.AILog(db, row["case_id"])
        documents, _ = read_documents(ai, files, cache, log)
        if missing := look_for_missing(documents, files):
            show(3, "running", f"Looking for a missing value in {len(missing)} document"
                               f"{'s' * (len(missing) != 1)}")
            documents = fill_missing(ai, files, documents, missing, cache, log)
        doubtful = look_again_at(row["form"], documents, files)
        if doubtful:
            show(3, "running", f"Reading {len(doubtful)} unclear "
                               f"scan{'s' * (len(doubtful) != 1)} a second time")
            documents = second_look(ai, files, documents, doubtful, cache, log)
    except ReaderUnavailable as error:
        show(3, "stopped", str(error))
        store.stop_case(db, row["case_id"], str(error))
        return None
    store.save_documents(db, submission_id, documents)
    unread = sum(not d.readable for d in documents)
    values = sum(len(d.fields) for d in documents)
    show(3, "attention" if unread else "passed",
         f"{values} values read from {len(documents) - unread} documents"
         + (f". {unread} could not be read" if unread else "")
         + "." + _how_read(store.reading(db, row["case_id"], row["created_at"],
                                         row["version"])))

    findings = run_all_checks(_submission(db, row, documents))
    store.save_findings(db, submission_id, findings)
    if any(f.action == REJECT for f in findings):
        # A number on a document belongs to a blocked or active vendor.
        show(2, *_summary(findings, 2))
        return _finish(db, row, submission_id, findings, show, skip=range(4, 8))
    for number in (4, 5, 6):
        begin(number)
        show(number, *_summary(findings, number))
    if row["trusted"] is None:
        show(7, "skipped", "First submission, so there is nothing to compare")
    else:
        begin(7)
        state, text = _summary(findings, 7)
        show(7, state, " ".join(filter(None, [text + ("" if text.endswith(".") else "."),
                                              _what_is_new(db, row)])))
    return _finish(db, row, submission_id, findings, show, choose_ai=choose_ai)


def _how_read(reading):
    """One or two sentences that say whether the AI really read the files for this run."""
    def count(files):
        return f"{files} file{'s' * (files != 1)}"

    text = ""
    if reading["source"] == "now":
        text = (f" {reading['model']} read {count(reading['files_now'])} for this run, in "
                f"{reading['seconds']:.1f} seconds.")
    if reading["source"] == "saved":
        text = (f" The AI was not available, so an earlier reading of the same "
                f"{count(reading['files_saved'])} was used. {reading['why_saved']}")
    if reading["files_before"]:
        text += f" {count(reading['files_before'])} did not change since the last version, " \
                "so the reading from then was used."
    return text


def _finish(db, row, submission_id, findings, show, skip=(), choose_ai=None):
    for number in skip:
        show(number, "skipped", "Not needed, the vendor was already rejected")
    decision = decide(apply_answers(findings, store.answers(db, row["case_id"])))
    waiting_on = None
    if decision.status == "pending_vendor":
        show(8, "running", "Mira is drafting a message to the vendor")
        draft = draft_message(choose_ai, row["form"], findings, store.AILog(db, row["case_id"]))
        store.save_message(db, submission_id, draft)
        waiting_on = "reviewer"  # Until a person sends the message.
    else:
        tell_vendor(db, submission_id, decision.status,
                    apply_answers(findings, store.answers(db, row["case_id"])))
    state = {"ready_for_approval": "passed", "rejected": "failed"}.get(decision.status,
                                                                       "attention")
    show(8, state, decision.next_step)
    if decision.status == "ready_for_approval":
        show(9, "running", "Waiting for a named person")
    elif decision.status == "rejected":
        show(9, "skipped", "Not needed, the vendor was rejected")
    # Only a new vendor's first submission is trusted. A bank change is compared with the
    # vendor on file, never with what the sender typed.
    if (row["trusted"] is None and decision.status != "rejected"
            and row["request"]["type"] == "new_vendor"):
        with db:
            store.set_trusted(db, row["case_id"], {**trusted_details(row["form"]),
                                                   "on_cheque": _on_cheque(db, submission_id)})
    store.save_decision(db, submission_id, findings, decision, waiting_on)
    return decision


def _on_cheque(db, submission_id):
    """The bank details on the first cheque. A later correction to these is no new account."""
    fields = next((d.fields for d in store.documents(db, submission_id)
                   if d.kind == "cancelled_cheque" and d.readable), {})
    return {"account_number": fields.get("account_number"), "ifsc": fields.get("ifsc"),
            "bank_account_name": fields.get("account_name")}


def tell_vendor(db, submission_id, status, findings=None, denied_by_phone=False, said=""):
    """Prepare the message for a vendor who is held or rejected. A person sends it.

    Call this before the new status is saved.
    """
    row = _load(db, submission_id)
    if findings is None:
        findings = apply_answers(store.findings(db, submission_id),
                                 store.answers(db, row["case_id"]))
    notice = for_result(row["request"], row["form"], row["trusted"], status, findings,
                        denied_by_phone, said)
    old = store.message(db, submission_id)
    told = old and old["sent_at"] and old["written_by"] == "standard" and row["status"] == status
    if notice and not told:
        store.save_message(db, submission_id, notice)


def _summary(findings, stage):
    """The state and one line of text for a stage that is made of checks."""
    mine = [f for f in findings if f.check in STAGE_CHECKS[stage]]
    failed = [f for f in mine if f.outcome == FAILED]
    if failed:
        rejected = any(f.action == REJECT for f in failed)
        return "failed" if rejected else "attention", " ".join(f.message for f in failed)
    skipped = [f for f in mine if f.outcome == NOT_RUN]
    if skipped:
        return "attention", f"{len(skipped)} of {len(mine)} checks could not run"
    passed = sum(f.outcome != NOT_NEEDED for f in mine)
    text = f"{passed} of {passed} checks passed"
    if len(mine) > passed:
        text += f", {len(mine) - passed} not needed for this vendor"
    return "passed", text


def _what_is_new(db, row):
    """One line that says what this version of the submission adds or changes."""
    rows = db.execute("SELECT form FROM submissions WHERE case_id = ? AND version = ?",
                      (row["case_id"], row["version"] - 1)).fetchone()
    if rows is None:
        return ""
    before = json.loads(rows["form"])
    changed = [FORM_FIELDS.get(key, key.replace("_", " ")) for key, value in row["form"].items()
               if value != before.get(key)]
    return f"Changed on the form: {', '.join(changed)}." if changed else "The form is the same."


def decide_again(db, submission_id, choose_ai):
    """After a person's answer: the same findings, with the answers counted."""
    row = _load(db, submission_id)

    def show(number, state, result=""):
        store.set_stage(db, submission_id, number, STAGES[number], state, result)

    findings = store.findings(db, submission_id)
    answered = apply_answers(findings, store.answers(db, row["case_id"]))
    for number, checks in STAGE_CHECKS.items():
        if any(f.check in checks and f != old for f, old in zip(answered, findings, strict=True)):
            state, text = _summary(answered, number)
            show(number, state, "Accepted by a person" if state == "passed" else text)
    return _finish(db, row, submission_id, findings, show, choose_ai=choose_ai)


def _load(db, submission_id):
    row = db.execute("SELECT s.case_id, s.version, s.from_email, s.form, s.created_at, "
                     "c.trusted, c.request, c.status, c.created_at AS case_at FROM submissions s "
                     "JOIN cases c ON c.id = s.case_id WHERE s.id = ?",
                     (submission_id,)).fetchone()
    return {"case_id": row["case_id"], "version": row["version"], "status": row["status"],
            "from_email": row["from_email"], "created_at": row["created_at"],
            "case_at": row["case_at"], "trusted": row["trusted"] and json.loads(row["trusted"]), "form": json.loads(row["form"]),
            "request": json.loads(row["request"])}


def _submission(db, row, documents):
    return Submission(row["request"], row["form"], documents, store.active_vendors(db),
                      store.blocked_list(db), date.today(), row["trusted"], row["from_email"],
                      store.other_cases(db, row["case_id"]))


def check_again(db, submission_id, choose_ai):
    """Look for this vendor and its details once more, just before approval.

    Another case may have added the same vendor or bank account meanwhile. If so, the case
    goes back to where that problem belongs, and the problem is returned.
    """
    row = _load(db, submission_id)
    sub = _submission(db, row, store.documents(db, submission_id))
    fresh = {f.check: f for f in [*run_known_vendor_checks(sub), check_not_shared(sub)]}
    findings = [fresh.get(f.check, f) for f in store.findings(db, submission_id)]
    answers = store.answers(db, row["case_id"])
    problem = next((f.message for f in apply_answers(findings, answers)
                    if f.outcome == FAILED), None)
    if problem:
        def show(number, state, result=""):
            store.set_stage(db, submission_id, number, STAGES[number], state, result)

        for number in (2, 6):
            show(number, *_summary(apply_answers(findings, answers), number))
        show(9, "waiting")
        _finish(db, row, submission_id, findings, show, choose_ai=choose_ai)
    return problem
