"""What the vendor sent stays open to look at, in every version."""

from fastapi.testclient import TestClient

from app import store
from app.ai import ReaderUnavailable
from app.web import create_app
from test_web import (CASES, NO_SEED, client, run, send_reply,  # noqa: F401
                      waiting_for_reply)


def test_files_show_every_version_and_what_is_new(client):
    case = send_reply(client, waiting_for_reply(client))
    first, reply = client.get(f"/api/cases/{case['id']}/files").json()
    assert [f["asked_for"] for f in first["files"]] == ["pan_card", "cancelled_cheque",
                                                       "gst_certificate"]
    assert not any(f["new"] for f in first["files"])
    assert "incorporation_certificate" in {f["asked_for"] for f in reply["files"] if f["new"]}
    assert not next(f for f in reply["files"] if f["asked_for"] == "pan_card")["new"]
    assert all(f["read"] and f["fields"] and f["pages"] == 1 for f in reply["files"])
    assert (first["version"], reply["version"]) == (1, 2)


def test_an_earlier_version_of_a_file_can_be_opened(client):
    case = send_reply(client, waiting_for_reply(client))
    base = f"/api/cases/{case['id']}/files/incorporation_certificate"
    assert client.get(f"{base}?version=1").status_code == 404
    assert client.get(f"{base}/page/1?version=2").status_code == 200
    assert client.get(base).content == client.get(f"{base}?version=2").content
    assert client.get(f"{base}/marks?version=2").json()
    assert client.get(f"{base}?version=9").status_code == 404


def test_files_of_an_unknown_case_or_one_without_a_form(client):
    assert client.get("/api/cases/999/files").status_code == 404
    v = CASES["Mahua"]
    body = {"vendor_name": v["form"]["trade_name"], **v["request"]}
    new = client.post("/api/cases", json=body).json()
    assert client.get(f"/api/cases/{new['id']}/files").json() == []


def test_results_are_there_as_soon_as_their_stage_ends(client, monkeypatch):
    seen = {}
    show = store.set_stage

    def spy(db, submission_id, number, title, state, result=""):
        show(db, submission_id, number, title, state, result)
        if state not in ("waiting", "running"):
            seen[number] = {f.check for f in store.findings(db, submission_id)}

    monkeypatch.setattr(store, "set_stage", spy)
    run(client, CASES["Mahua"])
    assert {10, 11} <= seen[2]
    assert {1, 14} <= seen[4] and {2, 3, 4, 5} <= seen[5] and {6, 7, 8, 9} <= seen[6]


def test_no_questions_while_the_documents_are_unread(tmp_path):
    def no_ai():
        raise ReaderUnavailable("The AI is busy.")

    app = create_app(tmp_path, choose_ai=no_ai, pause=0, in_background=False, seed=NO_SEED)
    with TestClient(app) as connection:
        case = run(connection, CASES["Mahua"])
        assert case["status"] == "not_read" and len(case["checks"]) == 3
        answer = connection.post(f"/api/cases/{case['id']}/ask", json={"question": "Is it safe?"})
        assert answer.status_code == 409
