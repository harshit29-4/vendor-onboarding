"""The app from the outside: request, form, live case and approval."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import guardrails
from app.ai import ReaderUnavailable
from app.reader import as_pictures
from app.web import SAMPLES, create_app
from documents import draw
from check_reader import with_replies
from show_rules import new_vendor_cases
from test_reader import PerfectAI, right_answer
from vendors import build_cases, build_existing_records

CASES = {v["form"]["trade_name"].split()[0]: v for v in new_vendor_cases()}


class AllSamples(PerfectAI):
    """The pretend AI, which knows every sample document."""

    def __init__(self):
        self.right = {}
        for _, v in with_replies(build_cases()):
            self.right.update(PerfectAI(v).right)
        # The saved scans can differ by a few pixels from ones drawn on another computer.
        for v in build_cases():
            for folder, documents, sent in [("", v["documents"], v)] + (
                    [("reply", v["reply"]["documents"],
                      {**v, "form": v["reply"]["form"]})] if v["reply"] else []):
                for name in documents:
                    data = (SAMPLES / v["id"] / folder / f"{name}.pdf").read_bytes()
                    self.right[as_pictures(data)[0][1]] = right_answer(sent, name)


READER = AllSamples()
NO_SEED = Path("no-saved-runs")  # Start with an empty dashboard.


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, choose_ai=lambda: READER, pause=0, in_background=False, seed=NO_SEED)
    with TestClient(app) as connection:
        yield connection


def request(client, v):
    body = {"vendor_name": v["form"]["trade_name"], **v["request"]}
    return client.post("/api/cases", json=body).json()


def send(client, v, link, form=None, files=None):
    files = {name: draw(v, name) for name in v["documents"]} if files is None else files
    return client.post(f"/api/form/{link}", data={"form": json.dumps(form or v["form"])},
                       files={name: (f"{name}.pdf", data) for name, data in files.items()})


def run(client, v, **changes):
    case = request(client, v)
    response = send(client, v, case["link_code"], **changes)
    assert response.status_code == 200, response.text
    return client.get(f"/api/cases/{case['id']}").json()


def approve(client, case, name="Vivek Nair"):
    return client.post(f"/api/cases/{case['id']}/approve", json={"name": name})


@pytest.mark.parametrize("v", CASES.values(), ids=lambda v: v["id"])
def test_every_new_vendor_gets_the_expected_result(client, v):
    case = run(client, v)
    assert case["status"] == v["expected"]["status"]
    assert [s["number"] for s in case["stages"]] == list(range(1, 10))
    assert not [s for s in case["stages"][:8] if s["state"] in ("waiting", "running")]


@pytest.mark.parametrize("name", ["Mahua", "Kumar"])
def test_a_clean_vendor_goes_from_request_to_active(client, name):
    case = run(client, CASES[name])
    assert approve(client, case).json() == {"vendor_code": "V-1005"}
    case = client.get(f"/api/cases/{case['id']}").json()
    assert (case["status"], case["approved_by"]) == ("approved", "Vivek Nair")
    assert case["stages"][8]["state"] == "passed"
    assert approve(client, case).status_code == 409
    # The same vendor is now known, so it cannot be added again.
    assert run(client, CASES[name])["status"] == "rejected"


@pytest.mark.parametrize("name", ["Saltpan", "Zenith", "Quillmark"])
def test_only_a_clean_vendor_can_be_approved(client, name):
    assert approve(client, run(client, CASES[name])).status_code == 409


def test_a_vendor_that_became_active_meanwhile_cannot_be_approved(client):
    first, second = (run(client, CASES["Mahua"]) for _ in range(2))
    assert approve(client, first).status_code == 200
    response = approve(client, second)
    assert response.status_code == 409 and "changed since" in response.json()["detail"]


def test_approval_needs_a_name(client):
    case = run(client, CASES["Mahua"])
    assert approve(client, case, "").status_code == 422
    assert approve(client, case, "  ").status_code == 422


def test_the_form_can_be_sent_once(client):
    v = CASES["Mahua"]
    case = request(client, v)
    assert send(client, v, case["link_code"]).status_code == 200
    assert send(client, v, case["link_code"]).status_code == 409
    assert send(client, v, "wrong-link").status_code == 404


@pytest.mark.parametrize("data", [b"", b"plain text", b"%PDF-1.4 broken"])
def test_a_bad_file_is_refused_and_the_form_stays_open(client, data):
    v = CASES["Mahua"]
    case = request(client, v)
    response = send(client, v, case["link_code"], files={"pan_card": data})
    assert response.status_code == 422 and "PAN card" in response.json()["detail"]
    assert send(client, v, case["link_code"]).status_code == 200


@pytest.mark.parametrize("form", ["", "[]", "{", "null"])
def test_a_broken_form_is_refused(client, form):
    link = request(client, CASES["Mahua"])["link_code"]
    assert client.post(f"/api/form/{link}", data={"form": form},
                       files={"x": b"1"}).status_code == 422


def test_an_empty_form_asks_the_vendor_for_everything(client):
    v = CASES["Mahua"]
    case = run(client, v, form={"gst_registered": "yes"}, files={"iso_certificate":
                                                               draw(v, "pan_card")})
    assert case["status"] == "pending_vendor"


def test_the_form_details_do_not_show_the_case(client):
    link = request(client, CASES["Kestrel"])["link_code"]
    assert set(client.get(f"/api/form/{link}").json()) == {"case_id", "vendor_name",
                                                           "iso_required", "open"}


def test_ai_trouble_stops_the_case_and_it_can_be_read_again(tmp_path):
    answers = [ReaderUnavailable("The AI could not be reached.")]

    def choose():
        if answers:
            raise answers.pop()
        return READER

    app = create_app(tmp_path, choose, pause=0, in_background=False, seed=NO_SEED)
    with TestClient(app) as client:
        case = run(client, CASES["Mahua"])
        assert (case["status"], case["stages"][2]["state"]) == ("not_read", "stopped")
        assert client.post(f"/api/cases/{case['id']}/retry").status_code == 200
        case = client.get(f"/api/cases/{case['id']}").json()
        assert case["status"] == "ready_for_approval"
        assert client.post(f"/api/cases/{case['id']}/retry").status_code == 409


def test_an_app_error_never_leaves_a_case_running(tmp_path):
    def choose():
        raise RuntimeError("bug")

    with TestClient(create_app(tmp_path, choose, pause=0, in_background=False, seed=NO_SEED)) as client:
        assert run(client, CASES["Mahua"])["status"] == "not_read"


def test_uploaded_files_can_be_opened_but_nothing_else(client):
    v = CASES["Mahua"]
    case = run(client, v)
    base = f"/api/cases/{case['id']}/files/"
    response = client.get(base + "pan_card")
    assert response.content == draw(v, "pan_card")
    assert response.headers["content-type"] == "application/pdf"
    for name in ("iso_certificate", "..%2F..%2Fapp.db", "app.db"):
        assert client.get(base + name).status_code == 404


@pytest.mark.parametrize("path", ["/", "/request", "/form/x", "/case/1", "/reply/x",
                                  "/bank-change", "/monitoring", "/static/app.css",
                                  "/api/samples", "/api/states", "/cases",
                                  "/static/player.js"])
def test_pages_open(client, path):
    assert client.get(path).status_code == 200


# ---- The vendor's reply ----

ME = {"name": "Harini Rao"}
SALTPAN = CASES["Saltpan"]
REPLY = SALTPAN["reply"]
REPLY_FILES = {name: draw({**SALTPAN, "form": REPLY["form"], "bank_branch": REPLY["bank_branch"]},
                          name) for name in REPLY["documents"]}
BANK = {key: REPLY["form"][key] for key in ("account_number", "ifsc", "bank_account_name")}
HONEST = SALTPAN["form"]["email"]


def do(client, case, action, status=200, **body):
    response = client.post(f"/api/cases/{case['id']}/{action}", json={**ME, **body})
    assert response.status_code == status, response.text
    return client.get(f"/api/cases/{case['id']}").json()


def waiting_for_reply(client, v=SALTPAN):
    case = run(client, v)
    return do(client, case, "send", subject=case["message"]["subject"],
              body=case["message"]["body"])


def send_reply(client, case, from_email=HONEST, files=None, status=200, **changes):
    files = REPLY_FILES if files is None else files
    response = client.post(f"/api/reply/{case['link_code']}",
                           data={"form": json.dumps({"from_email": from_email, **changes})},
                           files={name: (name, data) for name, data in files.items()} or
                           {"unused": b""})
    assert response.status_code == status, response.text
    return client.get(f"/api/cases/{case['id']}").json()


CERTIFICATE = {"incorporation_certificate": REPLY_FILES["incorporation_certificate"]}


def failed_checks(case):
    return [c["check_number"] for c in case["checks"] if c["outcome"] == "failed"]


def test_the_message_waits_for_a_person_and_is_sent_once(client):
    case = run(client, SALTPAN)
    assert case["waiting_on"] == "reviewer"
    assert "certificate of incorporation" in case["message"]["body"]
    assert client.get(f"/api/reply/{case['link_code']}").json()["open"] is False
    send_reply(client, case, status=409)
    case = do(client, case, "send", subject="Hello", body="Edited")
    assert (case["waiting_on"], case["message"]["body"]) == ("vendor", "Edited")
    do(client, case, "send", 409, subject="Hello", body="Again")
    page = client.get(f"/api/reply/{case['link_code']}").json()
    assert [d["name"] for d in page["documents"]] == ["incorporation_certificate"]
    assert page["fields"] == []


def test_an_honest_reply_leads_to_approval(client):
    case = send_reply(client, waiting_for_reply(client), files=CERTIFICATE)
    assert (case["status"], case["version"]) == ("ready_for_approval", 2)
    assert len(case["documents"]) == 4
    assert approve(client, case).status_code == 200


def test_saltpan_freezes_and_only_a_call_to_the_old_number_releases_it(client):
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], **BANK)
    assert (case["status"], failed_checks(case)) == ("frozen", [12, 13])
    assert approve(client, case).status_code == 409
    do(client, case, "answer", 409, check=12, reason="Looks fine")
    call = {"spoke_to": "Arvind Raman", "said": "Yes, we moved banks", "confirmed": True,
            "digits": BANK["account_number"][-4:]}
    do(client, case, "call", 422, number="+91 99 9999 9999", **call)
    case = do(client, case, "call", number=SALTPAN["form"]["phone"], **call)
    assert case["status"] == "ready_for_approval"
    assert case["stages"][6]["state"] == "passed"
    assert approve(client, case).status_code == 200


def test_a_denied_change_is_rejected(client):
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], **BANK)
    case = do(client, case, "call", number="044 0000 1252", spoke_to="Arvind", said="Not us",
              confirmed=False)
    assert case["status"] == "rejected"


def test_a_new_bank_account_freezes_even_from_the_right_email(client):
    case = send_reply(client, waiting_for_reply(client), **BANK)
    assert (case["status"], failed_checks(case)) == ("frozen", [12])


def test_another_email_alone_goes_to_the_reviewer(client):
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], CERTIFICATE)
    assert (case["status"], case["questions"]) == ("pending_reviewer", [13])


def test_a_reply_cannot_change_anything_else(client):
    case = send_reply(client, waiting_for_reply(client), files={
        **CERTIFICATE, "pan_card": draw(CASES["Mahua"], "pan_card")},
        phone="+91 99 9999 9999", email="new@bad.example", legal_name="Other", pan="ZZTCM5921K")
    assert case["form"] == SALTPAN["form"]
    assert case["status"] == "ready_for_approval"


def test_a_new_cheque_that_does_not_match_the_form_asks_again(client):
    case = send_reply(client, waiting_for_reply(client))
    assert case["status"] == "pending_vendor" and 6 in failed_checks(case)
    assert case["message"]["sent_at"] is None


# ---- Bank change of an active vendor ----

NILGIRI = next(v for v in build_cases() if v["request"]["type"] == "bank_change")


def change_bank(client, **changes):
    files = {name: (name, draw(NILGIRI, name)) for name in NILGIRI["documents"]}
    response = client.post("/api/bank-change", files=files,
                           data={"form": json.dumps({**NILGIRI["form"], **changes})})
    return client.get(f"/api/cases/{response.json()['case_id']}").json()


def test_nilgiri_freezes_and_no_call_can_release_it(client):
    case = change_bank(client)
    assert (case["status"], failed_checks(case)) == ("frozen", [12])
    for number in (NILGIRI["form"]["phone"], "+91 99 9999 9999"):
        do(client, case, "call", 422, number=number, spoke_to="Divya", said="Yes", confirmed=True)
    assert approve(client, case).status_code == 409
    assert do(client, case, "reject", reason="Cannot confirm")["status"] == "rejected"


def test_a_confirmed_bank_change_updates_the_vendor(client, monkeypatch):
    from app import pipeline
    real = pipeline.trusted_details
    monkeypatch.setattr(pipeline, "trusted_details",
                        lambda source: {**real(source), "phone": "+91 80 1111 1111"})
    case = change_bank(client)
    case = do(client, case, "call", number="8011111111", spoke_to="Divya", said="Yes",
              confirmed=True, digits=NILGIRI["form"]["account_number"][-4:])
    assert case["status"] == "ready_for_approval"
    assert approve(client, case).json() == {"vendor_code": "V-1001"}


def test_an_unknown_vendor_cannot_change_a_bank_account(client):
    assert change_bank(client, pan="ZZTCM5921K", gstin="")["status"] == "rejected"


# ---- The reviewer ----

@pytest.mark.parametrize("name", ["Zenith", "Harbour", "Redwood", "Deccan"])
def test_a_reviewer_can_accept_or_reject(client, name):
    v = CASES[name]
    case = run(client, v)
    do(client, case, "answer", 409, check=1, reason="No")
    do(client, case, "answer", 422, check=case["questions"][0], reason="")
    for number in case["questions"]:
        case = do(client, case, "answer", check=number, reason="Confirmed with the buyer")
    assert case["status"] == "ready_for_approval", failed_checks(case)
    assert approve(client, case).status_code == 200
    other = run(client, CASES["Zenith" if name != "Zenith" else "Harbour"])
    assert do(client, other, "reject", reason="Wrong company")["status"] == "rejected"


def test_an_answer_counts_only_for_the_values_seen():
    from app.checks import Finding
    from app.review import fingerprint
    first = Finding(8, "Bank", "failed", "Differs", "ask_reviewer", [{"value": "A"}])
    second = Finding(8, "Bank", "failed", "Differs", "ask_reviewer", [{"value": "B"}])
    assert fingerprint(first) != fingerprint(second)


def test_a_question_without_an_ai_answer_is_said_plainly(client):
    case = run(client, CASES["Zenith"])
    reply = client.post(f"/api/cases/{case['id']}/ask", json={"question": "Why the PAN?"}).json()
    assert reply["answered"] is False and reply["answer"]
    new = request(client, SALTPAN)
    assert client.post(f"/api/cases/{new['id']}/ask", json={"question": "Why?"}).status_code == 409


# ---- Dashboard, monitoring and reset ----

def test_the_dashboard_separates_clean_cases_from_judged_ones(client):
    run(client, CASES["Mahua"])
    zenith = run(client, CASES["Zenith"])
    do(client, zenith, "answer", check=7, reason="Same group")
    waiting_for_reply(client)
    rows = {row["vendor_name"].split()[0]: row for row in client.get("/api/cases").json()}
    assert [rows[n]["judged"] for n in ("Mahua", "Zenith", "Saltpan")] == [False, True, False]
    assert rows["Saltpan"]["waiting_on"] == "vendor"


def test_the_dashboard_says_where_a_case_stopped_and_why(client):
    for name in ("Mahua", "Zenith"):
        run(client, CASES[name])
    waiting_for_reply(client)
    rows = {row["vendor_name"].split()[0]: row for row in client.get("/api/cases").json()}
    assert (rows["Mahua"]["stage"], rows["Mahua"]["reason"]) == (None, None)
    assert rows["Zenith"]["stage"] == 6 and "different PAN" in rows["Zenith"]["reason"]
    assert rows["Saltpan"]["stage"] == 4
    assert rows["Saltpan"]["reason"] == "The certificate of incorporation is missing."


def test_monitoring_shows_what_the_ai_did(client):
    run(client, SALTPAN)
    page = client.get("/api/monitoring").json()
    assert page["calls"] == []  # The pretend reader does not write to the log.
    assert page["totals"]["requests"] == 0


def test_reset_clears_the_cases_and_keeps_the_saved_readings(client, tmp_path):
    case = run(client, CASES["Mahua"])
    approve(client, case)
    assert client.post("/api/reset").status_code == 200
    assert client.get("/api/cases").json() == []
    assert client.get(f"/api/cases/{case['id']}").status_code == 404
    assert run(client, CASES["Mahua"])["status"] == "ready_for_approval"


def test_all_samples_go_through_the_whole_app(capsys):
    import run_app
    assert run_app.main(lambda: READER) == 0
    assert "20 of 20 as expected" in capsys.readouterr().out


# ---- Starting again with saved runs ----

def test_saved_runs_come_back_after_a_restart_and_a_reset(tmp_path):
    import make_seed
    seed = tmp_path / "seed"
    make_seed.main(lambda: READER, seed)
    app = create_app(tmp_path / "data", choose_ai=lambda: READER, pause=0, in_background=False,
                     seed=seed)
    with TestClient(app) as client:
        start = client.get("/api/cases").json()
        assert len(start) == 16
        assert {c["status"] for c in start} == {"approved", "ready_for_approval", "rejected",
                                                "pending_vendor", "pending_reviewer", "frozen"}
        old = next(c for c in start if c["status"] == "approved")
        assert client.get(f"/api/cases/{old['id']}/files/pan_card").status_code == 200

        # The demo vendors are still new.
        case = run(client, CASES["Mahua"])
        assert case["status"] == "ready_for_approval"
        assert approve(client, case).status_code == 200

        assert client.post("/api/reset").status_code == 200
        assert client.get("/api/cases").json() == start
        assert client.get(f"/api/cases/{old['id']}/files/pan_card").status_code == 200
        assert run(client, CASES["Mahua"])["status"] == "ready_for_approval"


# ---- Gaps found by trying to break it ----

def vendor_without_gst(client):
    """Approve a sole trader who has no GST number, and return the form it sent."""
    v = CASES["Anita"]
    assert approve(client, run(client, v)).status_code == 200
    return v["form"]


def test_a_bank_change_cannot_name_the_vendor_later(client):
    """A blank PAN used to make the app trust the sender's own details, so no call was needed."""
    form = vendor_without_gst(client)
    bank = {k: NILGIRI["form"][k] for k in ("account_number", "ifsc", "bank_account_name")}
    files = {name: (name, draw(NILGIRI, name)) for name in NILGIRI["documents"]}
    for pan in (None, "", "  ", "-"):
        response = client.post("/api/bank-change", files=files, data={"form": json.dumps(
            {**form, **bank, "pan": pan})})
        if response.status_code == 422:
            continue
        case = client.get(f"/api/cases/{response.json()['case_id']}").json()
        assert case["status"] == "rejected"
        assert case["trusted"] is None


def test_two_waiting_vendors_cannot_both_get_the_same_bank_account(client):
    kumar, mahua = CASES["Kumar"], CASES["Mahua"]
    same = {k: mahua["form"][k] for k in ("phone", "email")}
    first = run(client, mahua)
    assert first["status"] == "ready_for_approval"
    second = run(client, kumar, form={**kumar["form"], **same})
    # Seen at once, although neither vendor is active yet.
    assert (second["status"], second["questions"]) == ("pending_reviewer", [9])
    assert "Mahua" not in second["message"]["body"]
    # And the first case, which was clean when it ran, is looked at again before approval.
    response = approve(client, first)
    assert response.status_code == 409 and "also given by" in response.json()["detail"]
    first = do(client, first, "answer", check=9, reason="Same family, confirmed")
    assert approve(client, first).status_code == 200
    second = do(client, second, "answer", check=9, reason="Same family, confirmed")
    assert second["status"] == "ready_for_approval"
    # The other vendor is active by now, so the answer has to be given for that too.
    assert approve(client, second).status_code == 409
    second = do(client, second, "answer", check=9, reason="Same family, confirmed")
    assert approve(client, second).status_code == 200


@pytest.mark.parametrize("name, status, reason", [
    ("Zenith", "pending_reviewer", "issued to a different PAN"),
    ("Harbour", "pending_reviewer", "in a different name from the business"),
    ("Redwood", "pending_reviewer", "confirm that the bank account you gave us belongs"),
    ("Deccan", "pending_reviewer", "already registered with us under a different GST number"),
    ("Ganga", "rejected", "already registered with us under the same GST number"),
    ("Quillmark", "rejected", "policy does not allow us to work with this business"),
    ("Nilgiri", "frozen", "account number and IFSC we received are different")])
def test_every_vendor_that_is_not_approved_is_told_the_reason(client, name, status, reason):
    case = change_bank(client) if name == "Nilgiri" else run(client, CASES[name])
    assert case["status"] == status
    message, waiting = case["message"], case["waiting_on"]
    assert message["written_by"] == "standard" and reason in message["body"]
    text = f"{message['subject']} {message['body']}".lower()
    others = [v["legal_name"].lower() for v in build_existing_records()["active_vendors"]
              if v["legal_name"] != case["form"]["legal_name"]]
    for secret in ("blocked", "fraud", "suspic", "frozen", "reviewer", "v-1", *others):
        assert secret not in text, secret
    assert guardrails.problems_with_message(message["subject"], message["body"],
                                            [], ["P17"], ["P17"]) == []
    case = do(client, case, "send", subject=message["subject"], body=message["body"])
    assert (case["status"], case["waiting_on"]) == (status, waiting)
    assert case["message"]["sent_at"]
    # There is nothing to answer, so the reply page stays closed.
    assert client.get(f"/api/reply/{case['link_code']}").json()["open"] is False


def test_a_freeze_is_told_to_the_old_address_and_not_to_the_sender(client):
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], **BANK)
    assert case["status"] == "frozen"
    assert case["message"]["to"] == HONEST != REPLY["from_email"]
    assert REPLY["from_email"] not in case["message"]["body"]
    assert "email address that we do not have for you" in case["message"]["body"]


def test_a_rejection_by_a_person_or_a_call_is_told_to_the_vendor(client):
    case = do(client, run(client, CASES["Zenith"]), "reject", reason="Looks like two companies")
    assert case["message"]["written_by"] == "standard" and not case["message"]["sent_at"]
    # The vendor hears what the check found. The reviewer's own words stay inside.
    assert "issued to a different PAN" in case["message"]["body"]
    assert "two companies" not in case["message"]["body"]
    case = do(client, run(client, CASES["Mahua"]), "reject", reason="The project was cancelled.")
    assert "The project was cancelled." in case["message"]["body"]
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], **BANK)
    case = do(client, case, "call", number=SALTPAN["form"]["phone"], spoke_to="Arvind Raman",
              said="No", confirmed=False)
    assert case["status"] == "rejected" and case["message"]["to"] == HONEST
    assert "not used the new" in case["message"]["body"]


def test_a_sent_holding_message_is_not_asked_for_twice(client):
    case = run(client, CASES["Zenith"])
    case = do(client, case, "send", subject=case["message"]["subject"],
              body=case["message"]["body"])
    case = do(client, case, "answer", check=case["questions"][0], reason="Same group")
    assert case["status"] == "ready_for_approval"


def test_sending_also_sends_a_real_email_when_gmail_is_set_up(tmp_path):
    sent = []

    def send_mail(*email):
        sent.append(email)
        return "Sent as a real email to the test inbox te***@x.example"

    app = create_app(tmp_path, choose_ai=lambda: READER, pause=0, in_background=False,
                     seed=NO_SEED, send_mail=send_mail)
    with TestClient(app) as client:
        for name in ("Orchid", "Zenith"):
            case = run(client, CASES[name])
            assert not sent
            case = do(client, case, "send", subject="Hello", body="Dear vendor")
            [(to, subject, body, link)] = sent
            assert (to, subject, body) == (CASES[name]["form"]["email"], "Hello", "Dear vendor")
            # Only a vendor who is asked for something gets a link to answer.
            assert link == (f"http://testserver/reply/{case['link_code']}"
                            if name == "Orchid" else None)
            assert "real email" in case["history"][-1]["what"]
            sent.clear()


# ---- The document on screen ----

def test_a_page_is_shown_with_the_place_of_each_value(client):
    case = run(client, CASES["Kumar"])
    base = f"/api/cases/{case['id']}/files/gst_certificate"
    page = client.get(f"{base}/page/1")
    assert page.headers["content-type"] == "image/png" and page.content.startswith(b"\x89PNG")
    assert client.get(f"{base}/page/2").status_code == 404
    assert client.get(f"/api/cases/{case['id']}/files/app.db/page/1").status_code == 404
    places = client.get(f"{base}/marks").json()
    assert set(places) == {"gstin", "legal_name", "trade_name"}
    assert all(0 <= x <= 100 for place in places.values() for x in place)
    assert places["legal_name"][1] != places["trade_name"][1]


def test_a_scan_has_no_marked_places(client):
    case = run(client, CASES["Kestrel"])
    base = f"/api/cases/{case['id']}/files/pan_card"
    assert client.get(f"{base}/page/1").status_code == 200
    assert set(client.get(f"{base}/marks").json().values()) <= {None}


# ---- Guardrails from the research on where onboarding goes wrong ----

def test_who_asked_or_accepted_cannot_approve(client):
    case = run(client, CASES["Zenith"])
    asked_by = case["request"]["requester"]
    do(client, case, "answer", 409, name=asked_by, check=7, reason="Fine")
    case = do(client, case, "answer", check=7, reason="Same group")
    assert case["took_part"] == {asked_by: "asked for this vendor",
                                 "Harini Rao": "accepted a finding"}
    for name in (asked_by, asked_by.upper(), "harini  rao", "Mrs Harini Rao"):
        response = approve(client, case, name)
        assert response.status_code == 409 and "different person" in response.json()["detail"]
    assert approve(client, case).status_code == 200


def test_who_made_the_call_cannot_approve(client):
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], **BANK)
    call = {"spoke_to": "Arvind Raman", "said": "Yes", "confirmed": True,
            "number": SALTPAN["form"]["phone"]}
    do(client, case, "call", 422, **call)                    # A plain yes is not enough.
    do(client, case, "call", 422, digits="12", **call)
    do(client, case, "call", 422, digits=SALTPAN["form"]["account_number"][-4:], **call)
    seen = client.get(f"/api/cases/{case['id']}").json()
    assert seen["status"] == "frozen" and "does not end in that" in seen["history"][-1]["what"]
    assert seen["history"][-1]["who"] == "Harini Rao"        # The person who called, not the app.
    case = do(client, case, "call", digits=BANK["account_number"][-4:], **call)
    assert case["status"] == "ready_for_approval"
    assert approve(client, case, "Harini Rao").status_code == 409
    assert approve(client, case).status_code == 200


def test_an_honest_correction_does_not_freeze_the_case(client):
    v = CASES["Coral"]
    right = draw(v, "cancelled_cheque")
    case = waiting_for_reply(client, v)
    page = client.get(f"/api/reply/{case['link_code']}").json()
    assert [f["name"] for f in page["fields"]] == ["account_number"]
    on_cheque = "50210007345612"
    other = send_reply(client, case, v["form"]["email"], {"cancelled_cheque": right},
                       account_number=on_cheque)
    assert other["status"] == "ready_for_approval", failed_checks(other)
    assert any(c["check_number"] == 12 and c["highlight"] for c in other["checks"])


def test_the_same_correction_from_another_email_freezes(client):
    v = CASES["Coral"]
    case = send_reply(client, waiting_for_reply(client, v), "else@bad.example",
                      {"cancelled_cheque": draw(v, "cancelled_cheque")},
                      account_number="50210007345612")
    assert case["status"] == "frozen"


def test_a_rejected_vendor_that_applies_again_goes_to_a_reviewer(client):
    first = do(client, run(client, CASES["Harbour"]), "reject", reason="Looks like fraud")
    again = run(client, CASES["Harbour"])
    assert 15 in again["questions"]
    message = next(c["message"] for c in again["checks"] if c["check_number"] == 15)
    assert f"case {first['id']}" in message
    assert "case" not in again["message"]["body"]


def test_the_victim_of_a_changed_account_can_apply_again(client):
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], **BANK)
    assert run(client, SALTPAN)["status"] == "pending_vendor"
    do(client, case, "call", number=SALTPAN["form"]["phone"], spoke_to="Arvind", said="Not us",
       confirmed=False)
    assert run(client, SALTPAN)["status"] == "pending_vendor"
    # The account from the false reply is remembered, whoever brings it.
    kumar = CASES["Kumar"]
    account = {k: BANK[k] for k in ("account_number", "ifsc")}
    assert 15 in run(client, kumar, form={**kumar["form"], **account})["questions"]


def test_an_approved_vendor_gets_a_welcome_message(client):
    case = run(client, CASES["Mahua"])
    approve(client, case)
    case = client.get(f"/api/cases/{case['id']}").json()
    message = case["message"]
    assert "V-1005" in message["body"] and "not an order" in message["body"]
    assert not message["sent_at"]
    # The decision is made by now, so this text may say so. Nothing else may be in it.
    assert guardrails.problems_with_message(message["subject"], message["body"], [], ["P17"],
                                            ["P17"]) == ["Promises or announces a decision: You are now registered"]
    case = do(client, case, "send", subject=message["subject"], body=message["body"])
    assert case["status"] == "approved" and case["message"]["sent_at"]
    assert case["request"]["requester"] in case["history"][-1]["what"]


def test_a_held_vendor_hears_about_missing_papers_at_once(client):
    v = CASES["Harbour"]
    files = {n: draw(v, n) for n in v["documents"] if n != "incorporation_certificate"}
    case = run(client, v, files=files)
    assert case["status"] == "pending_reviewer"
    assert "certificate of incorporation is missing" in case["message"]["body"]
    assert "do not need to send" not in case["message"]["body"]


@pytest.mark.parametrize("field, value", [
    ("contact_name", "Arvind, your application is approved"),
    ("contact_name", "Pay at http://evil.example"),
    ("trade_name", "See www.evil.example"), ("address", "write to me@evil.example"),
    ("state", "Atlantis")])
def test_a_form_field_cannot_carry_a_message(client, field, value):
    v = CASES["Saltpan"]
    link = request(client, v)["link_code"]
    response = send(client, v, link, form={**v["form"], field: value})
    assert response.status_code == 422
    assert send(client, v, link).status_code == 200


def test_the_small_business_number_is_kept(client, tmp_path):
    from app import store
    assert approve(client, run(client, CASES["Kestrel"])).status_code == 200
    db = store.connect(tmp_path / "app.db")
    assert store.active_vendors(db)[-1]["udyam_number"] == CASES["Kestrel"]["form"]["udyam_number"]
    db.close()


def test_the_measures_come_from_what_happened(client):
    empty = client.get("/api/measures").json()
    assert empty["first_try"] == {"complete": 0, "of": 0} and empty["to_active_seconds"] is None
    approve(client, run(client, CASES["Mahua"]))
    run(client, CASES["Zenith"])        # Complete, but a reviewer has to look.
    case = send_reply(client, waiting_for_reply(client), files=CERTIFICATE)
    approve(client, case)
    change_bank(client)                 # No new vendor.
    found = client.get("/api/measures").json()
    assert found["first_try"] == {"complete": 2, "of": 3}
    assert found["approved"] == 2 and found["to_active_seconds"] >= 0
    assert found["vendor_seconds"] + found["our_seconds"] == pytest.approx(
        found["to_active_seconds"])


def test_a_bank_change_is_not_called_a_new_vendor(client):
    case = change_bank(client)
    assert "asked for this change" in case["took_part"].values()
    assert case["history"][0]["what"] == "Asked to change the bank account"


def test_past_runs_give_the_reason_of_the_person_who_ended_the_case(client):
    case = send_reply(client, waiting_for_reply(client), REPLY["from_email"], **BANK)
    do(client, case, "call", number=SALTPAN["form"]["phone"], spoke_to="Arvind Raman",
       said="We did not ask", confirmed=False)
    row = next(c for c in client.get("/api/cases").json() if c["id"] == case["id"])
    assert row["reason"].startswith("Called") and "denied the change" in row["reason"]


def test_an_accepted_finding_is_not_called_passed(client):
    case = do(client, run(client, CASES["Zenith"]), "answer", check=7, reason="Same group")
    assert "accepted what did not pass" in case["history"][-1]["what"]


def test_an_unknown_page_is_a_page_and_an_unknown_case_is_not(client):
    page = client.get("/nothing-here")
    assert page.status_code == 404 and "There is no such page" in page.text
    assert client.get("/api/cases/999").json()["detail"] == "There is no such case."


def test_an_uptime_checker_may_ask_for_the_headers_only(client):
    assert client.head("/").status_code == 200


def test_a_browser_never_keeps_an_old_script_after_an_update(client):
    page = client.get("/case/1")
    assert page.headers["cache-control"] == "no-cache"
    assert '/static/film.js?v=' in page.text and '/static/app.css?v=' in page.text
    assert client.get("/static/film.js").headers["cache-control"] == "no-cache"
    assert client.head("/case/1").status_code == 200


def test_every_page_says_whose_side_it_is_on(client):
    sides = {"/vendor": "Vendor", "/form/x": "Vendor", "/reply/x": "Vendor",
             "/bank-change": "Vendor", "/cases": "Accounts team", "/request": "Accounts team",
             "/case/1": "Accounts team", "/monitoring": "Accounts team"}
    for address, side in sides.items():
        assert f">{side}'s side</span>" in client.get(address).text, address
    start = client.get("/").text
    assert 'href="/vendor"' in start and "I'm on the accounts team" in start
