"""The AI layer: every request to an AI goes through here.

Gemini is used when its key is in .env, because it has a free tier. Otherwise Claude
is used. Each has one small class that turns our request into its format, and both get
the same instructions and answer format. A server error is tried again after a moment.
Free tiers allow only a few requests a minute, so all documents of one submission go in
a single request.
"""

import base64
import random
import threading
import time
from dataclasses import dataclass
from datetime import date

from app import settings
from app.prompts import version

# It read all the sample documents without a mistake, and its free tier allows far more
# requests a day than gemini-3.8-flash. GEMINI_MODEL in .env overrides it.
DEFAULT_GEMINI = "gemini-3.5-flash-lite"
MAX_OUTPUT_TOKENS = 16000
TIMEOUT_SECONDS = 90
TRIES = 3  # For a server error, which is often gone a moment later.


class ReaderUnavailable(Exception):
    """The AI failed, which says nothing about the documents.

    The case must wait and be tried again. The vendor must not be asked for
    better files, because nothing is known to be wrong with these.
    """

    def __init__(self, message, can_retry=True, wait_seconds=None, declined=False):
        super().__init__(message)
        self.declined = declined  # The AI will not read this, so nothing may stand in for it.
        self.can_retry = can_retry
        self.wait_seconds = wait_seconds  # Set when the service said how long to wait.


@dataclass
class Answer:
    text: str        # Empty if the AI did not finish a usable answer.
    cost: float      # In US dollars.
    tokens_in: int = 0
    tokens_out: int = 0


def choose():
    """The AI whose key is set."""
    if key := settings.get("GEMINI_API_KEY"):
        return Gemini(key, settings.get("GEMINI_MODEL", DEFAULT_GEMINI))
    if key := settings.get("ANTHROPIC_API_KEY"):
        return Claude(key)
    raise ReaderUnavailable("No API key is set. Add a Gemini key to the .env file.",
                            can_retry=False)


class Service:
    """What both services share: every request is timed and written to the log."""

    name = ""

    def ask(self, *args, **options) -> Answer:
        for left in reversed(range(TRIES)):
            try:
                return self._ask_once(*args, **options)
            except ServerError:
                if not left:
                    raise
                time.sleep(random.uniform(0.5, 1.5) * (TRIES - left))

    def _ask_once(self, instructions, schema, files, text="Read these files.", log=None,
                  job="read_documents") -> Answer:
        start = time.monotonic()
        answer, outcome = None, "failed"
        try:
            answer = self._send(instructions, schema, files, text)
            outcome = "ok" if answer.text else "unfinished"
            return answer
        except ReaderUnavailable as error:
            outcome = str(error)
            raise
        finally:
            if log:
                log.call(job=job, model=self.name, prompt_version=version(instructions),
                         seconds=round(time.monotonic() - start, 2), outcome=outcome,
                         files=len(files), answer=answer or Answer("", 0.0))


class ServerError(ReaderUnavailable):
    """The service answered that something went wrong on its side."""


class Gemini(Service):
    # The pages of a free-tier request may be used by Google to improve its
    # products, so only made-up documents belong here.
    def __init__(self, key, model=DEFAULT_GEMINI, client_args=None):
        from google import genai
        from google.genai import types

        self.name = model
        self._types = types
        self._client = genai.Client(api_key=key, http_options=types.HttpOptions(
            timeout=TIMEOUT_SECONDS * 1000,
            client_args=client_args,
            # Trying again is decided in one place, Service.ask.
            retry_options=types.HttpRetryOptions(attempts=1)))

    def _send(self, instructions, schema, files, text) -> Answer:
        import httpx2
        from google.genai import errors

        types = self._types
        parts = []
        for number, pages in enumerate(files, 1):
            for page, (kind, data) in enumerate(pages, 1):
                parts += [types.Part.from_text(text=f"File {number}, page {page}:"),
                          types.Part.from_bytes(data=data, mime_type=kind)]
        parts.append(types.Part.from_text(text=text))
        try:
            response = self._client.models.generate_content(
                model=self.name,
                contents=[types.Content(role="user", parts=parts)],
                config=types.GenerateContentConfig(
                    system_instruction=instructions,
                    response_mime_type="application/json",
                    response_json_schema=schema,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                    thinking_config=types.ThinkingConfig(thinking_level="low")))
        except errors.APIError as error:
            raise self._explain(error) from error
        except httpx2.TimeoutException as error:
            raise ReaderUnavailable("The AI took too long to answer.") from error
        except httpx2.HTTPError as error:
            raise ReaderUnavailable("The AI could not be reached.") from error

        if not response.candidates:
            raise ReaderUnavailable("The AI declined to read these documents. A person should "
                                    "look at them.", can_retry=False, declined=True)
        reason = response.candidates[0].finish_reason
        if reason in (types.FinishReason.SAFETY, types.FinishReason.PROHIBITED_CONTENT,
                      types.FinishReason.BLOCKLIST, types.FinishReason.SPII):
            raise ReaderUnavailable("The AI declined to read these documents. A person should "
                                    "look at them.", can_retry=False, declined=True)
        finished = reason == types.FinishReason.STOP
        used = response.usage_metadata
        return Answer((response.text or "") if finished else "", 0.0,
                      (used and used.prompt_token_count) or 0,
                      (used and (used.candidates_token_count or 0)
                       + (used.thoughts_token_count or 0)) or 0)

    @staticmethod
    def _explain(error):
        body = error.details if isinstance(error.details, dict) else {}
        details = (body.get("error") or {}).get("details") or []
        text = str(details)
        if "API_KEY_INVALID" in text or error.code == 401:
            return ReaderUnavailable("The Gemini API key was not accepted.", False)
        if error.code in (403, 404):
            return ReaderUnavailable("The Gemini API key is not allowed to use this model.",
                                     False)
        if error.code == 429:
            if "PerDay" in text:
                return ReaderUnavailable("Today's free Gemini limit is used up. It resets at "
                                         "midnight Pacific time.", False)
            wait = next((d["retryDelay"] for d in details if "retryDelay" in d), "60s")
            try:
                seconds = int(float(wait.rstrip("s"))) + 1
            except ValueError:
                seconds = 60
            return ReaderUnavailable("The free Gemini limit for this minute is used up. Try "
                                     f"again in {seconds} seconds.", True, seconds)
        if error.code >= 500:
            return ServerError("The AI service has a problem. Try again later.")
        return ReaderUnavailable(f"The AI refused the request: {error.message}", False)


class Claude(Service):
    name = "claude-opus-5-6"
    PRICE = {"input": 4.00, "output": 20.00}  # US dollars per million tokens.

    def __init__(self, key, http_client=None):
        import anthropic

        self._sdk = anthropic
        self._client = anthropic.Anthropic(api_key=key, timeout=TIMEOUT_SECONDS,
                                           max_retries=0, http_client=http_client)

    def _send(self, instructions, schema, files, text) -> Answer:
        sdk = self._sdk
        content = []
        for number, pages in enumerate(files, 1):
            for page, (kind, data) in enumerate(pages, 1):
                content += [
                    {"type": "text", "text": f"File {number}, page {page}:"},
                    {"type": "image",
                     "source": {"type": "base64", "media_type": kind,
                                "data": base64.standard_b64encode(data).decode("ascii")}}]
        content.append({"type": "text", "text": text})
        try:
            response = self._client.messages.create(
                model=self.name,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=instructions,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": "medium",
                               "format": {"type": "json_schema", "schema": schema}})
        except sdk.AuthenticationError as error:
            raise ReaderUnavailable("The Claude API key was not accepted.", False) from error
        except (sdk.PermissionDeniedError, sdk.NotFoundError) as error:
            raise ReaderUnavailable("The Claude API key is not allowed to use this model.",
                                    False) from error
        except sdk.RateLimitError as error:
            raise ReaderUnavailable("Too many requests to the AI. Try again in a minute.",
                                    True, 60) from error
        except sdk.APITimeoutError as error:
            raise ReaderUnavailable("The AI took too long to answer.") from error
        except sdk.APIConnectionError as error:
            raise ReaderUnavailable("The AI could not be reached.") from error
        except sdk.APIStatusError as error:
            if error.status_code >= 500:
                raise ServerError("The AI service has a problem. Try again later.") from error
            raise ReaderUnavailable(f"The AI refused the request: {error.message}",
                                    False) from error

        if response.stop_reason == "refusal":
            raise ReaderUnavailable("The AI declined to read these documents. A person should "
                                    "look at them.", can_retry=False, declined=True)
        cost = (response.usage.input_tokens * self.PRICE["input"]
                + response.usage.output_tokens * self.PRICE["output"]) / 1_000_000
        answer = ""
        if response.stop_reason == "end_turn":
            answer = next((b.text for b in reversed(response.content) if b.type == "text"), "")
        return Answer(answer, cost, response.usage.input_tokens, response.usage.output_tokens)


def daily_limit(choose, most):
    """Wrap choose so that a public link cannot use up the free limit for everyone.

    The count is kept in memory, so it also starts again when the app restarts.
    """
    lock, used = threading.Lock(), {}

    class Limited:
        def __init__(self, service):
            self.service, self.name = service, service.name

        def ask(self, *args, **options):
            with lock:
                today = date.today()
                if used.get(today, 0) >= most:
                    raise ReaderUnavailable("This demo has reached its AI limit for today. "
                                            "Please try again tomorrow.", False)
                used[today] = used.get(today, 0) + 1
            return self.service.ask(*args, **options)

    return lambda: Limited(choose())
