"""The web server: pages, and the small API behind them.

Run:  python -m uvicorn app.web:app
"""

import hashlib
import json
import re
import shutil
import sys
import threading
import traceback
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import ai, guardrails, mail, notices, pipeline, policy, review, settings, store
from app import numbers as n
from app.assistant import answer_question
from app.checks import (ASK_VENDOR, BANK_DETAILS, DOCUMENT_NAMES, FAILED, FORM_FIELDS,
                        required_documents)
from app.decide import decide
from app.permissions import require
from app.reader import (MAX_BYTES, file_type, find_on_page, page_count, page_picture,
                        problem_with_file)

ROOT = Path(__file__).parents[1]
PAGES = Path(__file__).parent / "static"
SAMPLES = ROOT / "samples" / "files"
SEED = ROOT / "seed"  # Real past runs, made by samples/make_seed.py.
FORM_KEYS = (*FORM_FIELDS, "trade_name", "gst_registered", "gstin", "micro_or_small",
             "udyam_number")
YES_NO = ("gst_registered", "micro_or_small")


class NewRequest(BaseModel):
    vendor_name: str = Field(min_length=1, max_length=120)
    requester: str = Field(min_length=1, max_length=80)
    department: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=200)
    supplies: str = Field(min_length=1, max_length=200)
    iso_required: bool = False


class Approval(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class Message(Approval):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=3000)


class Answer(Approval):
    check: int
    reason: str = Field(min_length=1, max_length=300)


class Rejection(Approval):
    reason: str = Field(min_length=1, max_length=300)


class Call(Approval):
    spoke_to: str = Field(min_length=1, max_length=80)
    number: str = Field(min_length=1, max_length=30)
    said: str = Field(min_length=1, max_length=300)
    confirmed: bool
    digits: str = Field(default="", max_length=10)  # The end of the new account, as they said it.


class Question(BaseModel):
    question: str


def create_app(data_dir, choose_ai=ai.choose, pause=0.6, in_background=True, seed=SEED,
               send_mail=None):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    approving = threading.Lock()

    def open_db():
        return closing(store.connect(data_dir / "app.db"))

    def load_start(db):
        """The starting data: the saved past runs if there are any, else only the records."""
        shutil.rmtree(data_dir / "files", ignore_errors=True)
        if (seed / "app.db").exists():
            store.restore(db, seed / "app.db")
            shutil.copytree(seed / "files", data_dir / "files", dirs_exist_ok=True)
        else:
            store.reset(db, json.loads((SAMPLES / "existing_records.json").read_text()))

    @asynccontextmanager
    async def on_start(_):
        with open_db() as db:
            if not store.active_vendors(db):
                load_start(db)
            # A restart in the middle of a run leaves the case half done.
            for row in db.execute("SELECT id FROM cases WHERE status = 'processing'").fetchall():
                store.stop_case(db, row["id"], "The app restarted during the run.")
        yield

    app = FastAPI(title="Vendor onboarding", lifespan=on_start, docs_url=None, redoc_url=None)

    def files_of(submission_id):
        folder = data_dir / "files" / str(submission_id)
        return {path.name: path.read_bytes() for path in sorted(folder.iterdir())}

    def process(submission_id):
        with open_db() as db:
            try:
                pipeline.run(db, choose_ai, submission_id, files_of(submission_id), pause)
            except Exception:
                # Never leave a case that looks as if it is still running.
                traceback.print_exc(file=sys.stderr)
                case_id = db.execute("SELECT case_id FROM submissions WHERE id = ?",
                                     (submission_id,)).fetchone()["case_id"]
                store.stop_case(db, case_id, "Something went wrong in the app.")

    def start(db, submission_id):
        pipeline.start(db, submission_id)
        if in_background:
            threading.Thread(target=process, args=(submission_id,), daemon=True).start()
        else:
            process(submission_id)

    def find_case(db, case_id):
        row = db.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "There is no such case.")
        return row

    def latest(db, case_id):
        return db.execute("SELECT * FROM submissions WHERE case_id = ? ORDER BY version DESC "
                          "LIMIT 1", (case_id,)).fetchone()

    # ---- The employee's request ----

    @app.post("/api/cases")
    def new_case(body: NewRequest):
        request = {"type": "new_vendor", **body.model_dump(exclude={"vendor_name"})}
        with open_db() as db:
            case_id = store.create_case(db, body.vendor_name.strip(), request)
            return {"id": case_id, "link_code": find_case(db, case_id)["link_code"]}

    # ---- The vendor's form ----

    def case_of_link(db, code):
        row = db.execute("SELECT * FROM cases WHERE link_code = ?", (code,)).fetchone()
        if row is None:
            raise HTTPException(404, "This link does not exist.")
        return row

    @app.get("/api/form/{code}")
    def form_details(code: str):
        with open_db() as db:
            case = case_of_link(db, code)
            return {"case_id": case["id"], "vendor_name": case["vendor_name"],
                    "iso_required": json.loads(case["request"])["iso_required"],
                    "open": case["status"] == "requested"}

    async def read_upload(request):
        """The form as text and the accepted files. Refuses anything that is not allowed."""
        size = int(request.headers.get("content-length") or 0)
        if size > MAX_BYTES * len(DOCUMENT_NAMES):
            raise HTTPException(413, "The files are too large together.")
        # Every field is limited, so a stranger cannot fill the disk.
        sent = await request.form(max_files=len(DOCUMENT_NAMES), max_fields=1,
                                  max_part_size=20_000)
        files, problems = {}, []
        for name, label in DOCUMENT_NAMES.items():
            upload = sent.get(name)
            if upload is None or isinstance(upload, str):
                continue
            files[name] = await upload.read(MAX_BYTES + 1)
            if problem := problem_with_file(files[name]):
                problems.append(f"{label[0].upper() + label[1:]}: {problem}")
        if problems:
            raise HTTPException(422, " ".join(problems))
        return _parse_form(sent.get("form")), files

    def submit(db, case_id, request, form, files, from_email):
        """Save a submission with the files it needs, and start the checks."""
        wanted = required_documents(request, form)
        files = {name: data for name, data in files.items() if name in wanted}
        submission_id = store.add_submission(db, case_id, form, from_email or "Vendor", len(files))
        folder = data_dir / "files" / str(submission_id)
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (folder / name).write_bytes(data)
        start(db, submission_id)
        return {"case_id": case_id}

    @app.post("/api/form/{code}")
    async def send_form(code: str, request: Request):
        sent, files = await read_upload(request)
        form = _clean_form(sent)
        with open_db() as db:
            case = case_of_link(db, code)
            if case["status"] != "requested":
                raise HTTPException(409, "This form was already sent.")
            return submit(db, case["id"], json.loads(case["request"]), form, files,
                          form["email"])

    # ---- The vendor's reply ----

    def asked_of_vendor(db, submission_id):
        """The form fields and documents that the message asked for."""
        asks = [name for f in store.findings(db, submission_id)
                if f.outcome == FAILED and f.action == ASK_VENDOR for name in f.asks]
        fields = [key for key in dict.fromkeys(asks) if key in FORM_KEYS]
        documents = [name for name in dict.fromkeys(asks) if name in DOCUMENT_NAMES]
        return fields, documents

    def open_reply(db, code):
        """The case, submission and message behind a reply link, if a reply is expected."""
        case = case_of_link(db, code)
        submission = latest(db, case["id"])
        message = submission and store.message(db, submission["id"])
        ready = case["status"] == "pending_vendor" and message and message["sent_at"]
        return case, submission, message if ready else None

    @app.get("/api/reply/{code}")
    def reply_details(code: str):
        with open_db() as db:
            case, submission, message = open_reply(db, code)
            if message is None:
                return {"vendor_name": case["vendor_name"], "open": False}
            fields, documents = asked_of_vendor(db, submission["id"])
            form = json.loads(submission["form"])
            return {"vendor_name": case["vendor_name"], "open": True,
                    "subject": message["subject"], "body": message["body"],
                    "fields": [{"name": key, "label": FORM_FIELDS.get(key, key.replace("_", " ")),
                                "value": form.get(key)} for key in fields],
                    "documents": [{"name": d, "label": DOCUMENT_NAMES[d]} for d in documents]}

    @app.post("/api/reply/{code}")
    async def send_reply(code: str, request: Request):
        sent, files = await read_upload(request)
        from_email = str(sent.get("from_email") or "").strip()[:200]
        if "@" not in from_email:
            raise HTTPException(422, "Enter the email address you are writing from.")
        with open_db() as db:
            case, submission, message = open_reply(db, code)
            if message is None:
                raise HTTPException(409, "No reply is expected for this case.")
            fields, documents = asked_of_vendor(db, submission["id"])
            # Only what was asked for can change, plus bank details, which are always
            # compared with the earlier ones.
            changes = {key: value for key, value in _clean_form(sent).items()
                       if value is not None and key in (*fields, *BANK_DETAILS)}
            files = {name: data for name, data in files.items()
                     if name in (*documents, "cancelled_cheque")}
            return submit(db, case["id"], json.loads(case["request"]),
                          {**json.loads(submission["form"]), **changes},
                          {**files_of(submission["id"]), **files}, from_email)

    # ---- An active vendor's new bank account ----

    @app.post("/api/bank-change")
    async def bank_change(request: Request):
        sent, files = await read_upload(request)
        form = _clean_form(sent)
        if not form["legal_name"]:
            raise HTTPException(422, "Enter the legal name.")
        if not n.clean_code(form["pan"]):
            raise HTTPException(422, "Enter the PAN, so we know which vendor this is.")
        details = {"type": "bank_change", "requester": form["contact_name"] or "Vendor",
                   "department": "the vendor", "reason": "Change of bank account",
                   "supplies": "Change of bank account", "iso_required": False}
        with open_db() as db:
            vendor = pipeline.find_vendor(db, form)
            # Fixed here, so nothing sent later can point the change at another vendor.
            details["vendor_code"] = vendor and vendor["vendor_code"]
            case_id = store.create_case(db, form["legal_name"], details,
                                        vendor and pipeline.trusted_details(vendor))
            return submit(db, case_id, details, form, files, form["email"])

    @app.post("/api/needed")
    def needed(form: dict):
        """Which documents this vendor has to send, for the form page."""
        names = required_documents({"iso_required": form.get("iso_required")}, form)
        if form.get("gst_registered") is None:  # Do not ask for either GST paper too early.
            names = [name for name in names if name != "gst_declaration"]
        return [{"name": name, "label": DOCUMENT_NAMES[name]} for name in names]

    @app.get("/api/states")
    def states():
        return sorted(n.GST_STATE_CODES.values())

    # ---- The case ----

    @app.get("/api/cases")
    def all_cases():
        with open_db() as db:
            rows = db.execute("SELECT id, vendor_name, status, waiting_on, waiting_since, "
                              "approved_by, vendor_code, created_at, "
                              "json_extract(request, '$.type') AS type, "
                              # True once a reviewer had to answer something.
                              "status IN ('pending_reviewer', 'frozen') OR EXISTS (SELECT 1 "
                              "FROM answers WHERE case_id = cases.id) AS judged, "
                              # The first stop with a problem, and the first problem found.
                              "(SELECT MIN(number) FROM stages WHERE submission_id = newest "
                              "AND number < 9 AND state IN "
                              "('running', 'stopped', 'attention', 'failed')) AS stage, "
                              # If a person ended the case, their reason counts.
                              "COALESCE((SELECT what FROM history WHERE case_id = cases.id AND "
                              "status = 'rejected' AND who != 'App' AND (what LIKE 'Called %' OR "
                              "what LIKE 'Rejected the case%') ORDER BY id DESC LIMIT 1), "
                              "(SELECT message FROM check_results WHERE submission_id = newest "
                              "AND outcome = 'failed' ORDER BY check_number LIMIT 1)) AS reason "
                              "FROM (SELECT *, (SELECT MAX(id) FROM submissions "
                              "WHERE case_id = cases.id) AS newest FROM cases) AS cases "
                              "ORDER BY id DESC")
            return [{**dict(row), "judged": bool(row["judged"])} for row in rows]

    @app.get("/api/measures")
    def measures():
        with open_db() as db:
            return store.measures(db)

    @app.get("/api/monitoring")
    def monitoring():
        """What the AI did: totals and the latest requests. It never holds document content."""
        with open_db() as db:
            rows = db.execute("SELECT a.at, a.case_id, c.vendor_name, a.job, a.model, "
                              "a.prompt_version, a.files, a.seconds, a.tokens_in + a.tokens_out "
                              "AS tokens, a.outcome FROM ai_calls a LEFT JOIN cases c "
                              "ON c.id = a.case_id ORDER BY a.id DESC LIMIT 50")
            return {"totals": store.ai_summary(db), 
                    "calls": [dict(row) for row in rows]}

    @app.post("/api/reset")
    def reset():
        """Back to the starting data, for a fresh demo. Saved readings stay."""
        with open_db() as db:
            if db.execute("SELECT 1 FROM cases WHERE status = 'processing'").fetchone():
                raise HTTPException(409, "A case is still running. Try again in a moment.")
            load_start(db)
        return {"ok": True}

    @app.get("/api/cases/{case_id}")
    def one_case(case_id: int):
        with open_db() as db:
            case = dict(find_case(db, case_id))
            case["request"] = json.loads(case["request"])
            case["trusted"] = case["trusted"] and json.loads(case["trusted"])
            case["history"] = store.history(db, case_id)
            case.update(stages=[], documents=[], checks=[], form=None)
            if submission := latest(db, case_id):
                key = (submission["id"],)
                findings = store.findings(db, submission["id"])
                answers = store.answers(db, case_id)
                case["form"] = json.loads(submission["form"])
                case["stages"] = [dict(r) for r in db.execute(
                    "SELECT number, title, state, result FROM stages WHERE submission_id = ? "
                    "ORDER BY number", key)]
                case["checks"] = [
                    {"check_number": f.check, "title": f.title, "outcome": f.outcome,
                     "highlight": f.highlight,
                     "action": f.action, "message": f.message, "evidence": f.evidence,
                     "accepted": review.fingerprint(old) in answers}
                    for old, f in zip(findings, review.apply_answers(findings, answers),
                                      strict=True)]
                case["took_part"] = review.who_took_part(case["request"], answers)
                case["questions"] = [f.check for f in review.open_questions(findings, answers)]
                case["message"] = store.message(db, submission["id"])
                if case["message"]:
                    # Never to the sender of a change, only to the address we had before it.
                    case["message"]["to"] = (case["trusted"] or case["form"])["email"]
                case["from_email"] = submission["from_email"]
                case["version"] = submission["version"]
                case["reading"] = store.reading(db, case_id, submission["created_at"],
                                                submission["version"])
                case["documents"] = [
                    {**dict(r), "label": DOCUMENT_NAMES[r["asked_for"]], "fields": [
                        dict(f) for f in db.execute(
                            "SELECT name, value, page, quote FROM extracted_fields "
                            "WHERE document_id = ?", (r["id"],))]}
                    for r in db.execute("SELECT id, asked_for, kind, readable FROM documents "
                                        "WHERE submission_id = ? ORDER BY id", key).fetchall()]
            return case

    @app.get("/api/cases/{case_id}/files")
    def all_files(case_id: int):
        """What the vendor sent each time: the form, the files and what was read on them."""
        sent, before = [], {}
        with open_db() as db:
            find_case(db, case_id)
            for row in db.execute("SELECT * FROM submissions WHERE case_id = ? ORDER BY version",
                                  (case_id,)).fetchall():
                read = {d["asked_for"]: d for d in db.execute(
                    "SELECT id, asked_for, kind, readable FROM documents WHERE submission_id = ?",
                    (row["id"],)).fetchall()}
                folder = data_dir / "files" / str(row["id"])
                found = files_of(row["id"]) if folder.exists() else {}
                files = []
                for name, label in DOCUMENT_NAMES.items():
                    if name not in found:
                        continue
                    document = read.get(name)
                    fields = db.execute("SELECT name, value, page, quote FROM extracted_fields "
                                        "WHERE document_id = ?", (document["id"],)).fetchall() \
                        if document else []
                    files.append({"asked_for": name, "label": label,
                                  "pages": page_count(found[name]),
                                  "new": row["version"] > 1 and found[name] != before.get(name),
                                  "read": document is not None,
                                  "kind": document and document["kind"],
                                  "readable": bool(document and document["readable"]),
                                  "fields": [dict(f) for f in fields]})
                before = found
                sent.append({"version": row["version"], "from_email": row["from_email"],
                             "sent_at": row["created_at"], "form": json.loads(row["form"]),
                             "files": files})
        return sent

    def saved_file(db, case_id, name, version=None):
        """A file of one submission of the case, the latest if no version is given, and its id."""
        if name not in DOCUMENT_NAMES:
            raise HTTPException(404, "There is no such file.")
        submission = latest(db, case_id) if version is None else db.execute(
            "SELECT * FROM submissions WHERE case_id = ? AND version = ?",
            (case_id, version)).fetchone()
        number = submission["id"] if submission else 0
        path = data_dir / "files" / str(number) / name
        if not path.exists():
            raise HTTPException(404, "There is no such file.")
        return path.read_bytes(), number

    @app.get("/api/cases/{case_id}/files/{name}")
    def one_file(case_id: int, name: str, version: int | None = None):
        with open_db() as db:
            data, _ = saved_file(db, case_id, name, version)
        return Response(data, media_type=file_type(data),
                        headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/cases/{case_id}/files/{name}/page/{number}")
    def one_page(case_id: int, name: str, number: int, version: int | None = None):
        """A page as a picture, so the case page can show what the AI looked at."""
        with open_db() as db:
            data, _ = saved_file(db, case_id, name, version)
        kind = file_type(data)
        if kind == "application/pdf":
            data, kind = page_picture(data, number), "image/png"
        elif number != 1:
            data = None
        if data is None:
            raise HTTPException(404, "There is no such page.")
        return Response(data, media_type=kind, headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/cases/{case_id}/files/{name}/marks")
    def marks(case_id: int, name: str, version: int | None = None):
        """Where each value stands on its page. A scan has no text to search, so no place."""
        with open_db() as db:
            data, submission_id = saved_file(db, case_id, name, version)
            fields = db.execute("SELECT f.name, f.value, f.page, f.quote FROM extracted_fields f "
                                "JOIN documents d ON d.id = f.document_id WHERE "
                                "d.submission_id = ? AND d.asked_for = ?",
                                (submission_id, name)).fetchall()
        if file_type(data) != "application/pdf":
            return {}
        places, seen = {}, []
        for f in fields:
            places[f["name"]] = find_on_page(data, f["page"], [f["quote"], f["value"]],
                                             skip=seen.count(f["quote"]))
            seen.append(f["quote"])
        return places

    @app.post("/api/cases/{case_id}/retry")
    def retry(case_id: int):
        with open_db() as db:
            find_case(db, case_id)
            with db:
                changed = db.execute("UPDATE cases SET status = 'processing', waiting_on = NULL, "
                                     "waiting_since = NULL WHERE id = ? AND status = 'not_read'",
                                     (case_id,)).rowcount
            if not changed:
                raise HTTPException(409, "This case does not need to be read again.")
            start(db, latest(db, case_id)["id"])
        return {"ok": True}

    def refuse_same_person(db, case, name, only_requester=False):
        """The person who asked for a vendor never decides on it, and two people approve it."""
        request = json.loads(case["request"])
        answers = {} if only_requester else store.answers(db, case["id"])
        if problem := review.problem_with_person(name, review.who_took_part(request, answers)):
            raise HTTPException(409, problem)

    @app.post("/api/cases/{case_id}/approve")
    def approve(case_id: int, body: Approval):
        require("reviewer", "approve")
        name = body.name.strip()
        if not name:
            raise HTTPException(422, "Enter your name.")
        # One approval at a time, so that two cases cannot pass the last look together.
        with approving, open_db() as db:
            case, submission = find_case(db, case_id), latest(db, case_id)
            if case["status"] != "ready_for_approval":
                raise HTTPException(409, "This case is not ready for approval.")
            refuse_same_person(db, case, name)
            if problem := pipeline.check_again(db, submission["id"], choose_ai):
                raise HTTPException(409, f"This changed since the checks ran. {problem}")
            form = json.loads(submission["form"])
            details = json.loads(case["request"])
            trusted = case["trusted"] and json.loads(case["trusted"])
            if details["type"] == "bank_change":
                code = details["vendor_code"]
                store.approve_bank_change(db, case_id, name, code,
                                          n.clean_code(form["account_number"]),
                                          n.clean_code(form["ifsc"]))
                store.set_stage(db, submission["id"], 9, pipeline.STAGES[9], "passed",
                                f"Approved by {name}. Bank account updated")
                store.save_message(db, submission["id"],
                                   notices.welcome(details, form, trusted, code))
                return {"vendor_code": code}
            vendor = {"legal_name": form["legal_name"], "pan": n.clean_code(form["pan"]),
                      "gstin": n.clean_code(form.get("gstin")) or None,
                      "email": form["email"], "phone": form["phone"],
                      "account_number": n.clean_code(form["account_number"]),
                      "ifsc": n.clean_code(form["ifsc"]),
                      "udyam_number": form.get("udyam_number")}
            try:
                code = store.approve(db, case_id, name, vendor)
            except ValueError as error:
                raise HTTPException(409, f"{error}.") from error
            store.set_stage(db, submission["id"], 9, pipeline.STAGES[9], "passed",
                            f"Approved by {name}. Vendor code {code}")
            store.save_message(db, submission["id"], notices.welcome(details, form, trusted, code))
        return {"vendor_code": code}

    # ---- What a reviewer can do ----

    def waiting_case(db, case_id, *statuses):
        """The case and its latest submission, if it is in one of these states."""
        case = find_case(db, case_id)
        if case["status"] not in statuses:
            raise HTTPException(409, "The case has moved on. Reload the page.")
        return case, latest(db, case_id)

    @app.post("/api/cases/{case_id}/send")
    def send(case_id: int, body: Message, request: Request):
        require("reviewer", "send_message")
        with open_db() as db:
            case, submission = waiting_case(db, case_id, "pending_vendor", "pending_reviewer",
                                         "frozen", "rejected", "approved")
            if store.message(db, submission["id"]) is None:
                raise HTTPException(409, "There is no message to send.")
            try:
                store.send_message(db, case_id, submission["id"], body.subject.strip(),
                                   body.body.strip(), body.name.strip())
            except ValueError as error:
                raise HTTPException(409, f"{error}.") from error
            if case["status"] == "approved" and json.loads(case["request"])["type"] == "new_vendor":
                store.note(db, case_id, f"Told {json.loads(case['request'])['requester']}, who "
                                        f"asked for this vendor, that {case['vendor_code']} is "
                                        "active (simulated)")
            if send_mail:
                to = json.loads(case["trusted"] or submission["form"])["email"]
                link = f"{request.base_url}reply/{case['link_code']}" \
                    if case["status"] == "pending_vendor" else None
                if result := send_mail(to, body.subject.strip(), body.body.strip(), link):
                    store.note(db, case_id, result)
        return {"ok": True}

    @app.post("/api/cases/{case_id}/answer")
    def answer(case_id: int, body: Answer):
        require("reviewer", "answer_review")
        with open_db() as db:
            case, submission = waiting_case(db, case_id, "pending_reviewer")
            refuse_same_person(db, case, body.name, only_requester=True)
            asked = {f.check: f for f in review.open_questions(
                store.findings(db, submission["id"]), store.answers(db, case_id))}
            if body.check not in asked:
                raise HTTPException(409, "This question is not open.")
            finding = asked[body.check]
            store.save_answers(db, case_id, [review.fingerprint(finding)], body.name.strip(),
                               body.reason.strip(),
                               f"Accepted \"{finding.title}\": {body.reason.strip()}")
            pipeline.decide_again(db, submission["id"], choose_ai)
        return {"ok": True}

    @app.post("/api/cases/{case_id}/reject")
    def reject(case_id: int, body: Rejection):
        require("reviewer", "reject")
        with open_db() as db:
            _, submission = waiting_case(db, case_id, "pending_reviewer", "frozen",
                                         "pending_vendor", "ready_for_approval")
            pipeline.tell_vendor(db, submission["id"], "rejected", said=body.reason)
            store.close_case(db, case_id, body.name.strip(),
                             f"Rejected the case: {body.reason.strip()}")
            store.set_stage(db, submission["id"], 9, pipeline.STAGES[9], "failed",
                            f"Rejected by {body.name.strip()}: {body.reason.strip()}")
        return {"ok": True}

    @app.post("/api/cases/{case_id}/call")
    def call(case_id: int, body: Call):
        """The only way to release a freeze: a call to a number we had before the change."""
        require("reviewer", "record_call")
        with open_db() as db:
            case, submission = waiting_case(db, case_id, "frozen")
            trusted, form = json.loads(case["trusted"]), json.loads(submission["form"])
            if problem := review.problem_with_call(body.number, trusted, form):
                raise HTTPException(422, problem)
            refuse_same_person(db, case, body.name, only_requester=True)
            name = body.name.strip()
            said = f"Called {trusted['phone']} and spoke to {body.spoke_to.strip()}: " \
                   f"{body.said.strip()}"
            if not body.confirmed:
                pipeline.tell_vendor(db, submission["id"], "rejected", denied_by_phone=True)
                store.close_case(db, case_id, name, f"{said}. The vendor denied the change, so "
                                                    "the case is rejected")
                store.set_stage(db, submission["id"], 9, pipeline.STAGES[9], "failed",
                                "The vendor denied the change")
                return {"ok": True}
            if problem := review.problem_with_digits(body.digits, form):
                if body.digits.strip():
                    store.note(db, case_id, f"{said}. {problem}", name)
                raise HTTPException(422, problem)
            said += f". They read out {n.clean_code(body.digits)}, which is how the new account ends"
            frozen = review.frozen_by(store.findings(db, submission["id"]),
                                      store.answers(db, case_id))
            store.save_answers(db, case_id, [review.fingerprint(f) for f in frozen], name, said,
                               f"{said}. The vendor confirmed the change",
                               {**trusted, "on_cheque": None,
                                **{key: form.get(key) for key in BANK_DETAILS}})
            pipeline.decide_again(db, submission["id"], choose_ai)
        return {"ok": True}

    @app.post("/api/cases/{case_id}/ask")
    def ask(case_id: int, body: Question):
        require("reviewer", "ask_question")
        with open_db() as db:
            ended = find_case(db, case_id)["status"] not in ("processing", "not_read")
            submission = latest(db, case_id)
            findings = store.findings(db, submission["id"]) if submission and ended else []
            if not findings:
                raise HTTPException(409, "There is no result to ask about yet.")
            findings = review.apply_answers(findings, store.answers(db, case_id))
            reply = answer_question(choose_ai, body.question, decide(findings), findings,
                                    store.AILog(db, case_id))
        cited = [s for s in policy.sections() if s.id in reply.policy_ids]
        return {"answer": reply.answer, "answered": reply.answered,
                "policy": [{"id": s.id, "title": s.title, "text": s.text} for s in cited]}

    # ---- Samples ----

    @app.get("/api/samples")
    def samples():
        found = []
        for path in sorted(SAMPLES.glob("*/form.json")):
            sample = json.loads(path.read_text(encoding="utf-8"))
            reply = path.parent / "reply" / "form.json"
            sample["reply"] = json.loads(reply.read_text(encoding="utf-8")) \
                if reply.exists() else None
            found.append({"id": path.parent.name, **sample})
        results = json.loads((SAMPLES / "expected_results.json").read_text(encoding="utf-8"))
        return [{**s, "situation": results[s["id"]]["situation"]} for s in found]

    # ---- Pages ----

    version = _static_version()
    for address, page in {"/": "index", "/cases": "cases", "/request": "request",
                          "/form/{code}": "form", "/case/{case_id}": "case",
                          "/reply/{code}": "reply", "/bank-change": "bank",
                          "/vendor": "vendor",
                          "/monitoring": "monitoring"}.items():
        # HEAD too, because uptime checkers ask with it.
        app.api_route(address, methods=["GET", "HEAD"], include_in_schema=False)(
            _page(PAGES / f"{page}.html", version))

    @app.exception_handler(404)
    async def not_found(request, error):
        if request.url.path.startswith(("/api/", "/static/", "/samples/")):
            return JSONResponse({"detail": getattr(error, "detail", "Not found")}, 404)
        return FileResponse(PAGES / "not-found.html", 404)

    app.mount("/static", FreshFiles(directory=PAGES), name="static")
    app.mount("/samples", StaticFiles(directory=SAMPLES), name="samples")
    return app


class FreshFiles(StaticFiles):
    """Without this header a browser may go on using an old script for hours after an update."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _static_version():
    """A short code that changes whenever a script or a style sheet changes."""
    files = sorted(path for path in PAGES.iterdir() if path.suffix in (".js", ".css"))
    return hashlib.sha256(b"".join(path.read_bytes() for path in files)).hexdigest()[:10]


def _page(path, version):
    """The page, with the version in each address, so it never gets an older script or style."""
    def page():
        text = re.sub(r'(/static/[\w-]+\.(?:js|css))"', rf'\1?v={version}"',
                      path.read_text(encoding="utf-8"))
        return HTMLResponse(text, headers={"Cache-Control": "no-cache"})
    return page


def _parse_form(text):
    try:
        sent = json.loads(text)
    except (TypeError, ValueError):
        sent = None
    if not isinstance(sent, dict):
        raise HTTPException(422, "The form could not be read.")
    return sent


def _clean_form(sent):
    """Keep only the fields we know, as short text or yes and no."""
    form = {}
    for key in FORM_KEYS:
        value = sent.get(key)
        if key in YES_NO:
            form[key] = value if isinstance(value, bool) else None
        else:
            form[key] = " ".join(str(value or "").split())[:200] or None
    for key, value in form.items():
        if key == "contact_name":
            problem = value and guardrails.problem_with_name(value)
        elif key in ("email", *YES_NO):
            problem = None
        else:
            problem = guardrails.problem_with_business_text(value)
        if key == "state" and value and value not in n.GST_STATE_CODES.values():
            problem = "Choose a state from the list."
        if problem:
            label = FORM_FIELDS.get(key, key.replace("_", " "))
            raise HTTPException(422, f"{label[0].upper() + label[1:]}: {problem}")
    if not form["gst_registered"]:
        form["gstin"] = None
    if not form["micro_or_small"]:
        form["udyam_number"] = None
    return form


app = create_app(settings.get("DATA_DIR", ROOT / "data"),
                 ai.daily_limit(ai.choose, int(settings.get("AI_REQUESTS_PER_DAY", 300))),
                 send_mail=mail.send)
