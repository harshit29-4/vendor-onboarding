"""Make the past runs that the app starts with, by really running the samples.

A free host forgets everything when it sleeps, so the app loads these runs again each time
it starts. Every result, message and AI request in them comes from the real AI.

The new vendors shown in the demo are only read, not kept as cases. That way they are
still new when someone tries them, and their saved readings work even if the AI is down.

Run:  python samples/make_seed.py       about 30 requests, writes the folder seed/
"""

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import ai  # noqa: E402
from app.web import create_app  # noqa: E402
from run_app import first_submission, send_reply  # noqa: E402
from run_evals import Patient  # noqa: E402
from vendors import build_cases  # noqa: E402

PERSON = {"name": "Harini Rao"}
SECOND_PERSON = {"name": "Vivek Nair"}  # Whoever accepted a finding may not approve.


def act(client, case, action, **body):
    client.post(f"/api/cases/{case['id']}/{action}", json={**PERSON, **body}).raise_for_status()


def see(client, case_id):
    return client.get(f"/api/cases/{case_id}").json()


def run(client, v):
    case = see(client, first_submission(client, v))
    if case["status"] != v["expected"]["status"]:
        raise SystemExit(f"{v['id']} ended as {case['status']}, not {v['expected']['status']}. "
                         "Nothing was saved.")
    print(f"{v['id']}: {case['status']}", flush=True)
    return case


def main(choose_ai=ai.choose, target=ROOT / "seed"):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        folder = Path(folder)
        app = create_app(folder, choose_ai=lambda: Patient(choose_ai()), pause=0,
                         in_background=False, seed=folder / "none")
        with TestClient(app) as client:
            for v in [v for v in build_cases() if v["group"] == "demo"]:
                case = run(client, v)
                if v["reply"]:
                    send_reply(client, v, case)
            client.post("/api/reset").raise_for_status()  # Keeps the readings.

            kept = [v for v in build_cases() if v["group"] != "demo"]
            # A bank change can be sent again at any time, so this one can stay.
            kept += [v for v in build_cases() if v["request"]["type"] == "bank_change"]
            for v in kept:
                case = run(client, v)
                name = v["id"][3:]
                if name in ("kestrel-instruments",):
                    act(client, case, "approve")
                elif name in ("orchid-stationers", "vertex-precision-tools"):
                    act(client, case, "send", subject=case["message"]["subject"],
                        body=case["message"]["body"])
                elif name == "deccan-paper-mills":
                    act(client, case, "answer", check=case["questions"][0],
                        reason="A second state registration of the same company")
                    act(client, case, "approve", **SECOND_PERSON)
        if target.exists():
            shutil.rmtree(target)
        target.mkdir()
        shutil.copy(folder / "app.db", target / "app.db")
        shutil.copytree(folder / "files", target / "files")
    print(f"\nSaved in {target}")


if __name__ == "__main__":
    main()
