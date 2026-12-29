"""Tests the real Gemini and Claude libraries against pretend servers."""

import base64
import json

import anthropic
import httpx2
import pytest

from app import ai, settings
from app.reader import INSTRUCTIONS, SCHEMA

FILES = [[("image/png", b"one")], [("image/jpeg", b"\xff\xd8\xfftwo")]]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(ai.time, "sleep", lambda _: None)


def server(response, seen):
    def handle(request):
        seen.append(json.loads(request.content))
        if isinstance(response, Exception):
            raise response
        return response
    return httpx2.MockTransport(handle)


def gemini(response, seen=None):
    transport = server(response, [] if seen is None else seen)
    return ai.Gemini("test", client_args={"transport": transport})


def claude(response, seen=None):
    transport = server(response, [] if seen is None else seen)
    return ai.Claude("test", http_client=anthropic.DefaultHttpxClient(transport=transport))


def gemini_says(text="", reason="STOP"):
    return httpx2.Response(200, json={
        "candidates": [{"content": {"role": "model", "parts": [{"text": text}]},
                        "finishReason": reason}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}})


def claude_says(text="", reason="end_turn"):
    return httpx2.Response(200, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": ai.Claude.name,
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": reason, "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 500}})


def gemini_error(code, *details):
    return httpx2.Response(code, json={
        "error": {"code": code, "message": "detail", "status": "ERROR", "details": details}})


def claude_error(code):
    return httpx2.Response(code, json={
        "type": "error", "error": {"type": "error", "message": "detail"}})


def test_gemini_request():
    seen = []
    assert gemini(gemini_says("{}"), seen).ask(INSTRUCTIONS, SCHEMA, FILES) == \
        ai.Answer("{}", 0, 10, 5)
    first, one, second, two, last = seen[0]["contents"][0]["parts"]
    assert (first["text"], second["text"]) == ("File 1, page 1:", "File 2, page 1:")
    assert base64.urlsafe_b64decode(one["inlineData"]["data"]) == b"one"
    assert "image/jpeg" in two["inlineData"].values()
    config = seen[0]["generationConfig"]
    assert config["responseJsonSchema"] == SCHEMA
    assert config["responseMimeType"] == "application/json"


def test_claude_request():
    seen = []
    answer = claude(claude_says("{}"), seen).ask(INSTRUCTIONS, SCHEMA, FILES)
    assert answer.text == "{}"
    assert answer.cost == pytest.approx((1000 * 4 + 500 * 20) / 1_000_000)
    _, one, _, two, _ = seen[0]["messages"][0]["content"]
    assert (one["type"], two["type"]) == ("image", "image")
    assert seen[0]["output_config"]["format"]["schema"] == SCHEMA


RETRY = {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "31.5s"}
PER_DAY = {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
           "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}
BAD_KEY = {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID"}


@pytest.mark.parametrize("service, words, can_retry, wait", [
    (gemini(gemini_error(400, BAD_KEY)), "key was not accepted", False, None),
    (gemini(gemini_error(403)), "not allowed", False, None),
    (gemini(gemini_error(400)), "detail", False, None),
    (gemini(gemini_error(429, RETRY)), "in 32 seconds", True, 32),
    (gemini(gemini_error(429)), "in 61 seconds", True, 61),
    (gemini(gemini_error(429, PER_DAY, RETRY)), "Today's free", False, None),
    (gemini(gemini_error(503)), "has a problem", True, None),
    (gemini(httpx2.ReadTimeout("slow")), "too long", True, None),
    (gemini(httpx2.ConnectError("down")), "could not be reached", True, None),
    (gemini(gemini_says(reason="SAFETY")), "declined", False, None),
    (gemini(httpx2.Response(200, json={"promptFeedback": {"blockReason": "OTHER"}})),
     "declined", False, None),
    (claude(claude_error(401)), "key was not accepted", False, None),
    (claude(claude_error(403)), "not allowed", False, None),
    (claude(claude_error(400)), "detail", False, None),
    (claude(claude_error(429)), "Too many requests", True, 60),
    (claude(claude_error(529)), "has a problem", True, None),
    (claude(httpx2.ReadTimeout("slow")), "too long", True, None),
    (claude(httpx2.ConnectError("down")), "could not be reached", True, None),
    (claude(claude_says(reason="refusal")), "declined", False, None),
])
def test_failures_are_explained(service, words, can_retry, wait):
    with pytest.raises(ai.ReaderUnavailable, match=words) as caught:
        service.ask(INSTRUCTIONS, SCHEMA, FILES)
    assert (caught.value.can_retry, caught.value.wait_seconds) == (can_retry, wait)


@pytest.mark.parametrize("service", [
    gemini(gemini_says('{"documents": [', "MAX_TOKENS")),
    claude(claude_says('{"documents": [', "max_tokens")),
    claude(claude_says("", "schema_enforcement_failed")),
])
def test_an_unfinished_answer_is_not_used(service):
    assert service.ask(INSTRUCTIONS, SCHEMA, FILES).text == ""


def test_the_key_in_the_file_decides_which_ai_is_used(monkeypatch, tmp_path):
    for name in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    monkeypatch.setattr(settings, "ENV_FILE", env)
    with pytest.raises(ai.ReaderUnavailable, match="No API key"):
        ai.choose()
    env.write_text("# note\nGEMINI_API_KEY=\nANTHROPIC_API_KEY=abc\n")
    assert isinstance(ai.choose(), ai.Claude)
    # Notepad can add a hidden mark at the start of a file.
    env.write_text("GEMINI_API_KEY= abc \nANTHROPIC_API_KEY=abc\n", encoding="utf-8-sig")
    assert isinstance(ai.choose(), ai.Gemini)
    assert ai.choose().name == "gemini-3.5-flash-lite"


def test_the_daily_limit_stops_requests():
    class Always(ai.Service):
        name = "test"

        def ask(self, *_, **__):
            return "answer"

    choose = ai.daily_limit(Always, 2)
    assert [choose().ask(), choose().ask()] == ["answer", "answer"]
    with pytest.raises(ai.ReaderUnavailable, match="AI limit for today"):
        choose().ask()


def test_a_server_error_is_tried_again_and_other_failures_are_not():
    class Script(ai.Service):
        name = "test"

        def __init__(self, *steps):
            self.steps, self.asked = list(steps), 0

        def _send(self, *_):
            self.asked += 1
            step = self.steps.pop(0)
            if isinstance(step, Exception):
                raise step
            return step

    oops, fine = ai.ServerError("oops"), ai.Answer("fine", 0.0)
    service = Script(oops, oops, fine)
    assert service.ask("", {}, []).text == "fine" and service.asked == 3
    service = Script(oops, oops, oops, fine)
    with pytest.raises(ai.ServerError):
        service.ask("", {}, [])
    assert service.asked == 3
    service = Script(ai.ReaderUnavailable("busy", True, 30), fine)
    with pytest.raises(ai.ReaderUnavailable, match="busy"):
        service.ask("", {}, [])
    assert service.asked == 1
