"""Every run is read by the AI. A saved reading only stands in when the AI is not available."""

from fastapi.testclient import TestClient

from app import ai, store
from app.ai import ReaderUnavailable
from app.web import create_app
from run_app import first_submission, send_reply
from test_reader import CASES
from test_web import NO_SEED, AllSamples


class AllSamplesService(AllSamples, ai.Service):
    """The pretend AI that knows every sample, timed and logged like a real one."""
    name = "main"
    down = False

    def ask(self, *args, **options):
        return ai.Service.ask(self, *args, **options)

    def _send(self, *args):
        if self.down:
            raise ReaderUnavailable("it is busy", True, 30)
        return AllSamples.ask(self, *args)


def test_every_run_is_read_again_and_a_saved_reading_only_stands_in(tmp_path):
    service = AllSamplesService()
    v = CASES["Saltpan"]
    app = create_app(tmp_path, lambda: service, pause=0, in_background=False, seed=NO_SEED)

    def reading(case_id):
        case = client.get(f"/api/cases/{case_id}").json()
        return case, case["reading"]

    with TestClient(app) as client:
        first_submission(client, v)
        # Pretend that the first case was yesterday, so its reading belongs to an older case.
        with store.connect(tmp_path / "app.db") as db:
            db.execute("UPDATE reading_cache SET created_at = '2026-01-01T00:00:00+00:00'")
        case, found = reading(first_submission(client, v))
        assert (found["source"], found["files_now"], found["files_before"]) == ("now", 3, 0)

        # The reply adds files. The ones that this case already had are not sent again.
        send_reply(client, v, case)
        with store.connect(tmp_path / "app.db") as db:
            rows = [(r["outcome"], r["files"]) for r in db.execute(
                "SELECT outcome, files FROM ai_calls WHERE case_id = ? AND "
                "job = 'read_documents' ORDER BY id", (case["id"],))]
        assert ("from cache", 2) in rows

        with store.connect(tmp_path / "app.db") as db:
            db.execute("UPDATE reading_cache SET created_at = '2026-01-01T00:00:00+00:00'")
        service.down = True
        case, found = reading(first_submission(client, v))
        assert case["status"] == "pending_vendor" and found["source"] == "saved"
        assert "The AI was not available" in case["stages"][2]["result"]

        # Without a reading of every file, nothing is guessed.
        case, found = reading(first_submission(client, CASES["Kumar"]))
        assert case["status"] == "not_read" and found["source"] is None
