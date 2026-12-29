"""The database: one SQLite file with the tables from section 6 of the plan."""

import json
import secrets
import sqlite3
from datetime import datetime, timezone

from app.checks import Document, Finding

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors (
    vendor_code TEXT PRIMARY KEY,
    legal_name TEXT NOT NULL,
    pan TEXT NOT NULL,
    gstin TEXT,
    email TEXT,
    phone TEXT,
    account_number TEXT NOT NULL,
    ifsc TEXT NOT NULL,
    udyam_number TEXT  -- Filled in for a micro or small enterprise.
);
CREATE TABLE IF NOT EXISTS blocked_list (
    pan TEXT PRIMARY KEY,
    legal_name TEXT NOT NULL,
    reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    vendor_name TEXT NOT NULL,
    request TEXT NOT NULL,
    status TEXT NOT NULL,
    waiting_on TEXT,
    waiting_since TEXT,
    approved_by TEXT,
    vendor_code TEXT REFERENCES vendors(vendor_code),
    link_code TEXT NOT NULL UNIQUE,
    trusted TEXT,  -- Contact and bank details from before any change. Only a call updates them.
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    version INTEGER NOT NULL,
    from_email TEXT,
    form TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (case_id, version)
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    submission_id INTEGER NOT NULL REFERENCES submissions(id),
    asked_for TEXT NOT NULL,
    kind TEXT,
    readable INTEGER,
    file_path TEXT
);
CREATE TABLE IF NOT EXISTS extracted_fields (
    document_id INTEGER NOT NULL REFERENCES documents(id),
    name TEXT NOT NULL,
    value TEXT,
    page INTEGER,
    quote TEXT,
    PRIMARY KEY (document_id, name)
);
CREATE TABLE IF NOT EXISTS check_results (
    submission_id INTEGER NOT NULL REFERENCES submissions(id),
    check_number INTEGER NOT NULL,
    title TEXT NOT NULL,
    outcome TEXT NOT NULL,
    action TEXT,
    message TEXT NOT NULL,
    evidence TEXT NOT NULL,
    highlight INTEGER NOT NULL,
    asks TEXT NOT NULL,
    PRIMARY KEY (submission_id, check_number)
);
-- A person's answer to one finding. It counts only for the exact values they saw.
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    fingerprint TEXT NOT NULL,
    by TEXT NOT NULL,
    reason TEXT NOT NULL,
    at TEXT NOT NULL,
    UNIQUE (case_id, fingerprint)
);
CREATE TABLE IF NOT EXISTS messages (
    submission_id INTEGER PRIMARY KEY REFERENCES submissions(id),
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    policy_ids TEXT NOT NULL,
    written_by TEXT NOT NULL,
    problems TEXT NOT NULL,
    sent_by TEXT,
    sent_at TEXT
);
CREATE TABLE IF NOT EXISTS stages (
    submission_id INTEGER NOT NULL REFERENCES submissions(id),
    number INTEGER NOT NULL,
    title TEXT NOT NULL,
    state TEXT NOT NULL,
    result TEXT NOT NULL,
    PRIMARY KEY (submission_id, number)
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    at TEXT NOT NULL,
    who TEXT NOT NULL,
    what TEXT NOT NULL
);
-- One row for every request to the AI, and for every time the cache was used instead.
CREATE TABLE IF NOT EXISTS ai_calls (
    id INTEGER PRIMARY KEY,
    case_id INTEGER REFERENCES cases(id),
    at TEXT NOT NULL,
    job TEXT NOT NULL,
    model TEXT,
    prompt_version TEXT,
    files INTEGER NOT NULL DEFAULT 0,
    seconds REAL NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0,
    outcome TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reading_cache (
    key TEXT PRIMARY KEY,
    answer TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- Submissions and history are records of what happened, so they never change.
CREATE TRIGGER IF NOT EXISTS submissions_are_final BEFORE UPDATE ON submissions
BEGIN SELECT RAISE(ABORT, 'A submission cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS history_is_final BEFORE UPDATE ON history
BEGIN SELECT RAISE(ABORT, 'History cannot be changed'); END;
"""

# The reading cache is kept on a reset, so the demo files are not read again.
TABLES = ("ai_calls", "history", "messages", "answers", "stages", "check_results",
          "extracted_fields", "documents", "submissions", "cases", "blocked_list", "vendors")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    if "udyam_number" not in _columns(db, "main", "vendors"):  # A database from before.
        try:
            db.execute("ALTER TABLE vendors ADD COLUMN udyam_number TEXT")
        except sqlite3.OperationalError:
            pass  # Another request added it a moment ago.
    return db


def _columns(db, schema, table):
    return [row["name"] for row in db.execute(f"PRAGMA {schema}.table_info({table})")]


def reset(db, records):
    """Empty the database and load the vendors and blocked list again."""
    with db:
        for table in TABLES:
            db.execute(f"DELETE FROM {table}")
        db.executemany(
            "INSERT INTO vendors VALUES (:vendor_code, :legal_name, :pan, :gstin, :email, "
            ":phone, :account_number, :ifsc, NULL)", records["active_vendors"])
        db.executemany("INSERT INTO blocked_list VALUES (:pan, :legal_name, :reason)",
                       records["blocked_list"])


def restore(db, saved):
    """Go back to the saved past runs in another database file. Readings made since are kept."""
    db.execute("ATTACH DATABASE ? AS saved", (str(saved),))
    try:
        with db:
            for table in TABLES:
                db.execute(f"DELETE FROM main.{table}")
            for table in reversed(TABLES):
                names = ", ".join(_columns(db, "saved", table))
                db.execute(f"INSERT INTO main.{table} ({names}) "
                           f"SELECT {names} FROM saved.{table}")
            db.execute("INSERT OR IGNORE INTO main.reading_cache "
                       "SELECT * FROM saved.reading_cache")
    finally:
        db.execute("DETACH DATABASE saved")


def active_vendors(db):
    return [dict(row) for row in db.execute("SELECT * FROM vendors ORDER BY vendor_code")]


def blocked_list(db):
    return [dict(row) for row in db.execute("SELECT * FROM blocked_list ORDER BY pan")]


def other_cases(db, case_id):
    """The latest details in every other case that is not approved, for checks 9 and 15."""
    found = []
    for row in db.execute(
            "SELECT c.id, c.vendor_name, c.status, s.form, "
            "(SELECT evidence FROM check_results WHERE submission_id = s.id AND check_number = 10 "
            "AND outcome = 'failed') AS known, "
            "EXISTS (SELECT 1 FROM check_results WHERE submission_id = s.id AND check_number = 12 "
            "AND outcome = 'failed') AS bank_changed "
            "FROM cases c JOIN submissions s ON s.id = (SELECT MAX(id) FROM submissions WHERE "
            "case_id = c.id) WHERE c.id != ? AND c.status != 'approved' ORDER BY c.id", (case_id,)):
        form = json.loads(row["form"])
        known = json.loads(row["known"] or "[]")
        found.append({
            "case_id": row["id"], "status": row["status"],
            "legal_name": form.get("legal_name") or row["vendor_name"],
            **{key: form.get(key) for key in ("pan", "account_number", "ifsc", "email", "phone")},
            "bank_changed": bool(row["bank_changed"]),
            # Rejected only because the vendor is already active, which is no mark against it.
            "duplicate": bool(known) and known[0]["source"].startswith("Vendor ")})
    return found


def create_case(db, vendor_name, request, trusted=None) -> int:
    """Open a case. A bank change starts with what we already trust about the vendor."""
    at = now()
    with db:
        case_id = db.execute(
            "INSERT INTO cases (vendor_name, request, status, waiting_on, waiting_since, "
            "link_code, trusted, created_at) VALUES (?, ?, 'requested', 'vendor', ?, ?, ?, ?)",
            (vendor_name, json.dumps(request), at, secrets.token_urlsafe(16),
             trusted and json.dumps(trusted), at)).lastrowid
        _log(db, case_id, request["requester"], "Asked to change the bank account"
             if request["type"] == "bank_change" else f"Requested this vendor: {request['reason']}")
    return case_id


def add_submission(db, case_id, form, from_email, file_count) -> int:
    """Save a new version of the form. Older ones stay as they are."""
    with db:
        version = db.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM submissions "
                             "WHERE case_id = ?", (case_id,)).fetchone()[0]
        submission_id = db.execute(
            "INSERT INTO submissions (case_id, version, from_email, form, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (case_id, version, from_email, json.dumps(form), now())).lastrowid
        db.execute("UPDATE cases SET status = 'processing', waiting_on = NULL, "
                   "waiting_since = NULL WHERE id = ?", (case_id,))
        _log(db, case_id, from_email, f"Sent version {version} with {file_count} documents")
    return submission_id


def save_documents(db, submission_id, documents):
    """Save what was read. Reading again after a failure replaces it."""
    with db:
        db.execute("DELETE FROM extracted_fields WHERE document_id IN "
                   "(SELECT id FROM documents WHERE submission_id = ?)", (submission_id,))
        db.execute("DELETE FROM documents WHERE submission_id = ?", (submission_id,))
        for doc in documents:
            document_id = db.execute(
                "INSERT INTO documents (submission_id, asked_for, kind, readable) "
                "VALUES (?, ?, ?, ?)",
                (submission_id, doc.asked_for, doc.kind, doc.readable)).lastrowid
            db.executemany(
                "INSERT INTO extracted_fields VALUES (?, ?, ?, ?, ?)",
                [(document_id, name, value, doc.sources.get(name, {}).get("page"),
                  doc.sources.get(name, {}).get("quote"))
                 for name, value in doc.fields.items()])


def documents(db, submission_id):
    """The documents of a submission as they were read, without pages and quotes."""
    rows = db.execute("SELECT * FROM documents WHERE submission_id = ? ORDER BY id",
                      (submission_id,)).fetchall()
    return [Document(r["asked_for"], r["kind"], bool(r["readable"]), {
        f["name"]: f["value"] for f in db.execute(
            "SELECT name, value FROM extracted_fields WHERE document_id = ?", (r["id"],))})
            for r in rows]


def set_stage(db, submission_id, number, title, state, result=""):
    with db:
        db.execute("INSERT OR REPLACE INTO stages VALUES (?, ?, ?, ?, ?)",
                   (submission_id, number, title, state, result))


def stop_case(db, case_id, reason):
    """The documents could not be read. This says nothing about the vendor."""
    with db:
        db.execute("UPDATE cases SET status = 'not_read', waiting_on = 'us', waiting_since = ? "
                   "WHERE id = ?", (now(), case_id))
        _log(db, case_id, "App", f"The documents could not be read. {reason}")


def findings(db, submission_id):
    """The findings of a submission, as the checks made them."""
    rows = db.execute("SELECT * FROM check_results WHERE submission_id = ? "
                      "ORDER BY check_number", (submission_id,))
    return [Finding(r["check_number"], r["title"], r["outcome"], r["message"], r["action"],
                    json.loads(r["evidence"]), bool(r["highlight"]), json.loads(r["asks"]))
            for r in rows]


def answers(db, case_id):
    rows = db.execute("SELECT * FROM answers WHERE case_id = ?", (case_id,))
    return {row["fingerprint"]: dict(row) for row in rows}


def save_answers(db, case_id, fingerprints, name, reason, what, trusted=None):
    """Save a person's answer. A confirmed call also updates what we trust."""
    with db:
        db.executemany("INSERT OR REPLACE INTO answers (case_id, fingerprint, by, reason, at) "
                       "VALUES (?, ?, ?, ?, ?)",
                       [(case_id, mark, name, reason, now()) for mark in fingerprints])
        if trusted:
            set_trusted(db, case_id, trusted)
        _log(db, case_id, name, what)


def set_trusted(db, case_id, trusted):
    db.execute("UPDATE cases SET trusted = ? WHERE id = ?", (json.dumps(trusted), case_id))


def close_case(db, case_id, name, what):
    """A person rejected the case."""
    with db:
        db.execute("UPDATE cases SET status = 'rejected', waiting_on = NULL, "
                   "waiting_since = NULL WHERE id = ?", (case_id,))
        _log(db, case_id, name, what)


def save_message(db, submission_id, draft):
    with db:
        db.execute("INSERT OR REPLACE INTO messages (submission_id, subject, body, policy_ids, "
                   "written_by, problems) VALUES (?, ?, ?, ?, ?, ?)",
                   (submission_id, draft.subject, draft.body, json.dumps(draft.policy_ids),
                    draft.written_by, json.dumps(draft.problems)))


def message(db, submission_id):
    row = db.execute("SELECT * FROM messages WHERE submission_id = ?",
                     (submission_id,)).fetchone()
    return row and {**dict(row), "policy_ids": json.loads(row["policy_ids"]),
                    "problems": json.loads(row["problems"])}


def send_message(db, case_id, submission_id, subject, body, name):
    """Put the message in the outbox."""
    with db:
        changed = db.execute("UPDATE messages SET subject = ?, body = ?, sent_by = ?, sent_at = ? "
                             "WHERE submission_id = ? AND sent_at IS NULL",
                             (subject, body, name, now(), submission_id)).rowcount
        if not changed:
            raise ValueError("This message was already sent")
        db.execute("UPDATE cases SET waiting_on = 'vendor', waiting_since = ? "
                   "WHERE id = ? AND status = 'pending_vendor'", (now(), case_id))
        _log(db, case_id, name, f"Sent the message to the vendor: {subject}")


def note(db, case_id, what, who="App"):
    """Add a line to the case history, from the app unless a person did it."""
    with db:
        _log(db, case_id, who, what)


def approve_bank_change(db, case_id, name, vendor_code, account_number, ifsc):
    """Use the new bank account for an active vendor."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("UPDATE cases SET status = 'approved', waiting_on = NULL, "
                             "waiting_since = NULL, approved_by = ?, vendor_code = ? "
                             "WHERE id = ? AND status = 'ready_for_approval'",
                             (name, vendor_code, case_id)).rowcount
        if not changed:
            raise ValueError("This case is not ready for approval")
        db.execute("UPDATE vendors SET account_number = ?, ifsc = ? WHERE vendor_code = ?",
                   (account_number, ifsc, vendor_code))
        _log(db, case_id, name, f"Approved the new bank account of {vendor_code}")


def approve(db, case_id, name, vendor) -> str:
    """Make the vendor active and return its new code. Works once per case."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        ready = db.execute("SELECT 1 FROM cases WHERE id = ? AND status = 'ready_for_approval'",
                           (case_id,)).fetchone()
        if not ready:
            raise ValueError("This case is not ready for approval")
        last = db.execute("SELECT COALESCE(MAX(CAST(SUBSTR(vendor_code, 3) AS INTEGER)), 1000) "
                          "FROM vendors").fetchone()[0]
        code = f"V-{last + 1}"
        db.execute("INSERT INTO vendors VALUES (:code, :legal_name, :pan, :gstin, :email, "
                   ":phone, :account_number, :ifsc, :udyam_number)",
                   {"udyam_number": None, **vendor, "code": code})
        db.execute("UPDATE cases SET status = 'approved', waiting_on = NULL, waiting_since = NULL, "
                   "approved_by = ?, vendor_code = ? WHERE id = ?", (name, code, case_id))
        _log(db, case_id, name, f"Approved the vendor. Code {code} created")
    return code


def save_findings(db, submission_id, findings):
    """Save what the checks found, in place of any earlier result."""
    with db:
        db.execute("DELETE FROM check_results WHERE submission_id = ?", (submission_id,))
        db.executemany(
            "INSERT INTO check_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(submission_id, f.check, f.title, f.outcome, f.action, f.message,
              json.dumps(f.evidence), f.highlight, json.dumps(f.asks)) for f in findings])


def save_decision(db, submission_id, findings, decision, waiting_on=None):
    """Save the findings as the checks made them, and the status that follows."""
    save_findings(db, submission_id, findings)
    with db:
        case_id = db.execute("SELECT case_id FROM submissions WHERE id = ?",
                             (submission_id,)).fetchone()[0]
        db.execute("UPDATE cases SET status = ?, waiting_on = ?, waiting_since = ? WHERE id = ?",
                   (decision.status, waiting_on or decision.waiting_on, now(), case_id))
        _log(db, case_id, "App", f"{decision.next_step}. {' '.join(decision.reasons)}")


def history(db, case_id):
    return [dict(row) for row in
            db.execute("SELECT id, at, who, what FROM history WHERE case_id = ? ORDER BY id",
                       (case_id,))]


class ReadingCache:
    """Remembers what the AI read, by the content of the file.

    since is when the case began. An older reading is from another case, and is only given
    to a caller that asks for one from any case.
    """

    def __init__(self, db, since=""):
        self.db, self.since = db, since

    def get(self, key, from_any_case=False):
        row = self.db.execute("SELECT answer FROM reading_cache WHERE key = ? AND created_at >= ?",
                              (key, "" if from_any_case else self.since)).fetchone()
        return row["answer"] if row else None

    def put(self, key, answer):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reading_cache VALUES (?, ?, ?)",
                            (key, answer, now()))


class AILog:
    """Writes down every AI request of one case. It never stores the content."""

    def __init__(self, db, case_id=None):
        self.db, self.case_id = db, case_id

    def call(self, job, model, prompt_version, seconds, outcome, files, answer):
        self._add(job=job, model=model, prompt_version=prompt_version, seconds=seconds,
                  outcome=outcome, files=files, tokens_in=answer.tokens_in,
                  tokens_out=answer.tokens_out, cost=answer.cost)

    def cache_hit(self, files, why=""):
        """why is the reason that no AI could read them, or empty if none had to."""
        self._add(job="read_documents", outcome="from cache" + (why and f": {why}"), files=files)

    def guardrail(self, problems):
        self._add(job="guardrail", outcome="held back: " + "; ".join(problems))

    def dropped(self, document, field, reason):
        self._add(job="value_dropped", outcome=f"{document}, {field}: {reason}")

    def _add(self, **values):
        values = {"case_id": self.case_id, "at": now(), **values}
        columns = ", ".join(values)
        marks = ", ".join(f":{name}" for name in values)
        with self.db:
            self.db.execute(f"INSERT INTO ai_calls ({columns}) VALUES ({marks})", values)


def reading(db, case_id, since, version):
    """Where the document values of a submission came from. since is when it was sent.

    source is "now" if the AI read files for it, "this_case" if every file was already read in
    this case, "saved" if a reading from an older case was used, or None if nothing was read.
    """
    found = {"source": None, "model": None, "at": None, "seconds": 0, "files_now": 0,
             "files_before": 0, "files_saved": 0, "why_saved": ""}
    for row in db.execute("SELECT * FROM ai_calls WHERE case_id = ? AND job = 'read_documents' "
                          "AND at >= ? ORDER BY id", (case_id, since)):
        if row["outcome"] == "ok":
            found.update(source="now", model=row["model"], at=row["at"], files_now=row["files"],
                         seconds=row["seconds"], files_saved=0, why_saved="")
        elif row["outcome"] == "from cache" and version == 1:
            found.update(source="saved", files_saved=row["files"])
        elif row["outcome"] == "from cache":
            found.update(source=found["source"] or "this_case", files_before=row["files"])
        elif row["outcome"].startswith("from cache: "):
            found.update(source="saved", files_saved=row["files"],
                         why_saved=row["outcome"].removeprefix("from cache: "))
    return found


def measures(db):
    """How well onboarding works, from saved times. Bank changes are not onboarding, so they
    are left out everywhere, and the two waiting times add up to the whole.

    A vendor counts as complete on the first try if its first version had nothing to ask for.
    Waiting on the vendor runs from the request to the form, and from a sent message to the
    reply. All other time until a case ends is ours.
    """
    first = db.execute("""
        SELECT COUNT(*) AS sent, COUNT(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM check_results r
            WHERE r.submission_id = s.id AND r.outcome = 'failed' AND r.action = 'ask_vendor'))
            AS complete
        FROM submissions s JOIN cases c ON c.id = s.case_id
        WHERE s.version = 1 AND json_extract(c.request, '$.type') = 'new_vendor'
        AND EXISTS (SELECT 1 FROM check_results r WHERE r.submission_id = s.id
                    AND r.check_number = 1)""").fetchone()

    def seconds(start, end):
        return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()

    to_active, vendor_time, our_time, ended = [], 0, 0, 0
    for case in db.execute("SELECT c.id, c.created_at, c.status, c.request, (SELECT MAX(at) FROM "
                           "history WHERE case_id = c.id AND what LIKE 'Approved the%') AS "
                           "approved_at FROM cases c WHERE "
                           "json_extract(c.request, '$.type') = 'new_vendor'").fetchall():
        sent = db.execute("SELECT s.created_at, m.sent_at FROM submissions s LEFT JOIN messages m ON m.submission_id = s.id "
                          "WHERE s.case_id = ? ORDER BY s.version", (case["id"],)).fetchall()
        if case["status"] != "approved" or not case["approved_at"] or not sent:
            continue
        ended += 1
        total = seconds(case["created_at"], case["approved_at"])
        waited = seconds(case["created_at"], sent[0]["created_at"])
        for before, after in zip(sent, sent[1:]):
            if before["sent_at"]:
                waited += seconds(before["sent_at"], after["created_at"])
        vendor_time += waited
        our_time += total - waited
        to_active.append(total)
    return {"first_try": {"complete": first["complete"], "of": first["sent"]},
            "to_active_seconds": sum(to_active) / len(to_active) if to_active else None,
            "approved": ended,
            "vendor_seconds": vendor_time / ended if ended else None,
            "our_seconds": our_time / ended if ended else None}


def ai_summary(db):
    """The totals for the monitoring page."""
    calls = "job NOT IN ('guardrail', 'value_dropped') AND outcome NOT LIKE 'from cache%'"
    row = db.execute(f"""
        SELECT COUNT(*) FILTER (WHERE {calls}) AS requests,
               COUNT(*) FILTER (WHERE {calls} AND outcome != 'ok') AS failed,
               COALESCE(SUM(files) FILTER (WHERE outcome LIKE 'from cache%'), 0) AS files_from_cache,
               COALESCE(SUM(files) FILTER (WHERE {calls} AND outcome = 'ok'), 0) AS files_read,
               COUNT(*) FILTER (WHERE job = 'guardrail') AS held_back,
               COUNT(*) FILTER (WHERE job = 'value_dropped') AS values_dropped,
               COALESCE(ROUND(AVG(seconds) FILTER (WHERE {calls}), 1), 0) AS average_seconds,
               COALESCE(SUM(tokens_in + tokens_out), 0) AS tokens,
               COALESCE(SUM(cost), 0) AS cost
        FROM ai_calls""").fetchone()
    return dict(row)


def _log(db, case_id, who, what):
    db.execute("INSERT INTO history (case_id, at, who, what) VALUES (?, ?, ?, ?)",
               (case_id, now(), who, what))
