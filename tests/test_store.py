import sqlite3

import pytest

from app import store
from app.checks import run_all_checks
from app.decide import decide
from show_rules import new_vendor_cases, submission
from vendors import build_existing_records


@pytest.fixture
def db(tmp_path):
    connection = store.connect(tmp_path / "app.db")
    store.reset(connection, build_existing_records())
    yield connection
    connection.close()


def save(db, v):
    records = {"active_vendors": store.active_vendors(db), "blocked_list": store.blocked_list(db)}
    sub = submission(v, records)
    case_id = store.create_case(db, v["form"]["trade_name"], v["request"])
    submission_id = store.add_submission(db, case_id, v["form"], v["form"]["email"],
                                         len(sub.documents))
    store.save_documents(db, submission_id, sub.documents)
    findings = run_all_checks(sub)
    store.save_decision(db, submission_id, findings, decide(findings))
    return case_id, submission_id


def test_every_sample_vendor_can_be_saved_and_read_back(db):
    for v in new_vendor_cases():
        case_id, _ = save(db, v)
        row = db.execute("SELECT status FROM cases WHERE id = ?", (case_id,)).fetchone()
        assert row["status"] == v["expected"]["status"]
        assert len(store.history(db, case_id)) == 3


def test_a_second_submission_keeps_the_first(db):
    v = new_vendor_cases()[0]
    case_id, first = save(db, v)
    store.add_submission(db, case_id, {**v["form"], "phone": "new"}, v["form"]["email"], 0)
    rows = db.execute("SELECT version, form FROM submissions WHERE case_id = ? ORDER BY version",
                      (case_id,)).fetchall()
    assert [r["version"] for r in rows] == [1, 2]
    assert v["form"]["phone"] in rows[0]["form"]


@pytest.mark.parametrize("table, column", [("submissions", "form"), ("history", "what")])
def test_past_records_cannot_be_changed(db, table, column):
    save(db, new_vendor_cases()[0])
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(f"UPDATE {table} SET {column} = 'x'")


def test_reset_returns_to_the_starting_records(db):
    save(db, new_vendor_cases()[0])
    store.reset(db, build_existing_records())
    assert db.execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0
    assert len(store.active_vendors(db)) == 4
    assert len(store.blocked_list(db)) == 2
