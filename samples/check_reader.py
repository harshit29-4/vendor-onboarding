"""Read the sample documents with the real AI and compare with the right answers.

With a Gemini key this is free, but only a few requests a minute are allowed, so
the script waits when it has to. With a Claude key it uses credit.

Run:  python samples/check_reader.py            the four demo vendors
      python samples/check_reader.py --all      all 19 vendors
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app import ai  # noqa: E402
from app import numbers as n  # noqa: E402
from app.reader import fill_missing, look_for_missing, read_documents  # noqa: E402
from documents import draw  # noqa: E402
from readings import reading  # noqa: E402
from vendors import build_cases  # noqa: E402


def with_replies(cases):
    """Each set of documents that is sent together."""
    for v in cases:
        yield v["id"], v
        if v["reply"]:
            reply = v["reply"]
            yield v["id"] + " (reply)", {**v, "form": reply["form"],
                                         "bank_branch": reply["bank_branch"],
                                         "documents": reply["documents"]}


def differences(v, document):
    """What the AI got wrong on one document."""
    kind, readable, fields = reading(v, document.asked_for)
    kind = "other" if kind == "quotation" else kind
    if not readable:
        return [] if not document.readable else [f"should be unreadable, read {document.fields}"]
    if not document.readable:
        return ["called unreadable"]
    wrong = [] if document.kind == kind else [f"called {document.kind}, should be {kind}"]
    for name, right in fields.items():
        clean = n.clean_name if name.endswith("name") else str
        got = document.fields.get(name)
        if clean(got) != clean(right):
            wrong.append(f"{name}: got {got}, should be {right}")
    return wrong


def read_with_waiting(reader, files):
    """Wait and try again when the limit for this minute is used up."""
    for attempt in range(4):
        try:
            return read_documents(reader, files)
        except ai.ReaderUnavailable as error:
            if not error.can_retry or attempt == 3:
                raise
            wait = error.wait_seconds or 10
            print(f"  {error} Waiting {wait} s.", flush=True)
            time.sleep(wait)


def main():
    cases = [v for v in build_cases() if "--all" in sys.argv or v["group"] == "demo"]
    count = mistakes = 0
    cost = 0.0
    try:
        reader = ai.choose()
        print(f"Reading with {reader.name}")
        for title, v in with_replies(cases):
            start = time.monotonic()
            files = {name: draw(v, name) for name in v["documents"]}
            documents, price = read_with_waiting(reader, files)
            cost += price
            if missing := look_for_missing(documents, files):  # The app does this too.
                print(f"  Looking again at {', '.join(missing)}")
                documents = fill_missing(reader, files, documents, missing)
            print(f"{title}: {len(documents)} documents in {time.monotonic() - start:.0f} s",
                  flush=True)
            for document in documents:
                count += 1
                for wrong in differences(v, document):
                    mistakes += 1
                    print(f"  WRONG  {document.asked_for}: {wrong}")
    except ai.ReaderUnavailable as error:
        print(f"Stopped: {error}")
        return 1
    finally:
        print(f"\n{count} documents read, {mistakes} mistakes, cost ${cost:.2f}")
    return 1 if mistakes else 0


if __name__ == "__main__":
    sys.exit(main())
