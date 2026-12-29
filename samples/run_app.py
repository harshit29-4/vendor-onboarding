"""Send all 19 sample vendors through the whole app with the real AI.

This uses the same pages' API that a browser uses: request, form, vendor reply and bank
change. It works in a temporary folder, so the cases on your dashboard are not touched.
It needs about 35 requests, and waits when the limit for a minute is used up.

Run:  python samples/run_app.py
"""

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import ai  # noqa: E402
from app.web import SAMPLES, create_app  # noqa: E402
from run_evals import Patient  # noqa: E402
from vendors import build_cases  # noqa: E402


def post(client, path, form, files):
    answer = client.post(path, data={"form": json.dumps(form)},
                         files={name: (f"{name}.pdf", data) for name, data in files.items()})
    answer.raise_for_status()
    return answer.json()


def files_in(folder, names):
    """The same files that the pages offer, so a reading saved here is found again there."""
    return {name: next(folder.glob(f"{name}.*")).read_bytes() for name in names}


def first_submission(client, v):
    """Send the form, or the bank change. Returns the case id."""
    files = files_in(SAMPLES / v["id"], v["documents"])
    if v["request"]["type"] == "bank_change":
        return post(client, "/api/bank-change", v["form"], files)["case_id"]
    case = client.post("/api/cases", json={"vendor_name": v["form"]["trade_name"],
                                           **v["request"]}).json()
    post(client, f"/api/form/{case['link_code']}", v["form"], files)
    return case["id"]


def send_reply(client, v, case):
    """Send Mira's message, and answer it as the sample vendor does."""
    client.post(f"/api/cases/{case['id']}/send", json={
        "name": "Harini Rao", "subject": case["message"]["subject"],
        "body": case["message"]["body"]}).raise_for_status()
    reply = v["reply"]
    form = {"from_email": reply["from_email"],
            **{key: reply["form"][key] for key in ("account_number", "ifsc",
                                                   "bank_account_name")}}
    post(client, f"/api/reply/{case['link_code']}", form,
         files_in(SAMPLES / v["id"] / "reply", reply["documents"]))


def show(client, title, case_id, expected, seconds):
    """Print one result. Returns the case and whether it is what we expected."""
    case = client.get(f"/api/cases/{case_id}").json()
    failed = [c["check_number"] for c in case["checks"] if c["outcome"] == "failed"]
    right = (case["status"], failed) == (expected["status"], expected["failed_checks"])
    print(f"{'OK   ' if right else 'WRONG'} {title:<32} {case['status']:<19} "
          f"checks {failed or 'all fine'}  {seconds:.0f} s", flush=True)
    if not right:
        print(f"      expected {expected['status']}, checks {expected['failed_checks']}")
        for stage in case["stages"]:
            print(f"      {stage['title']}: {stage['state']}. {stage['result']}")
    if case.get("message") and case["message"]["written_by"] == "template":
        print("      The message came from the template, not from Mira")
    return case, right


def main(choose_ai=ai.choose):
    results = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        app = create_app(Path(folder), choose_ai=lambda: Patient(choose_ai()), pause=0,
                         in_background=False, seed=Path(folder) / "none")
        with TestClient(app) as client:
            for v in build_cases():
                start = time.monotonic()
                case_id = first_submission(client, v)
                case, right = show(client, v["id"], case_id, v["expected"],
                                   time.monotonic() - start)
                results.append(right)
                if v["reply"] and right:
                    start = time.monotonic()
                    send_reply(client, v, case)
                    results.append(show(client, v["id"] + " (reply)", case_id,
                                        v["reply"]["expected"], time.monotonic() - start)[1])
    print(f"\n{sum(results)} of {len(results)} as expected")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
