"""Finds the policy sections that matter for a case or a question (the "R" in RAG).

The policy is short, so SQLite's built-in text search is enough. There is no
separate vector database to run or explain.
"""

import re
import sqlite3
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

POLICY_FILE = Path(__file__).parents[1] / "policy" / "vendor_policy.md"

# Words that appear in most questions and say nothing about the topic.
COMMON = set("""a an and any are be been but by can case could did do does for from had has have how
i if in is it its me my no not of on or our please say should so tell than that the their them
then there these they this to us vendor was we were what when where which who why will with would
you your need needs number""".split())

# Everyday words for things the policy calls something else.
SAME_AS = {
    "cheque": "cancelled", "check": "check", "frozen": "freeze", "freeze": "frozen",
    "gstin": "gst", "money": "payment", "paid": "payment", "pay": "payment",
    "phone": "call", "photo": "jpg", "proprietor": "trader", "proprietorship": "trader",
    "owner": "sole", "scan": "file", "blurry": "clear", "duplicate": "already",
    "msme": "udyam",
}


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    checks: tuple
    text: str


@lru_cache
def sections():
    found = []
    pattern = r"^## (P\d+)\. ([^\n]+)\nChecks:([^\n]*)\n(.+?)(?=\n## |\Z)"
    for match in re.finditer(pattern, POLICY_FILE.read_text(encoding="utf-8"), re.M | re.S):
        code, title, checks, text = match.groups()
        numbers = tuple(int(n) for n in re.findall(r"\d+", checks))
        found.append(Section(code, title.strip(), numbers, " ".join(text.split())))
    return tuple(found)


def for_checks(numbers):
    """The sections linked to these checks. No search is needed for these."""
    return [s for s in sections() if set(s.checks) & set(numbers)]


def search(question, limit=3):
    """The sections that best match a question, best first."""
    words = [w for w in re.findall(r"[a-z0-9]+", question.lower()) if w not in COMMON]
    words += [SAME_AS[w] for w in words if w in SAME_AS]
    if not words:
        return []
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE VIRTUAL TABLE policy USING fts5(id UNINDEXED, title, text, "
                   "tokenize='porter')")
        db.executemany("INSERT INTO policy VALUES (?, ?, ?)",
                       [(s.id, s.title, s.text) for s in sections()])
        query = " OR ".join(f'"{word}"' for word in dict.fromkeys(words))
        rows = db.execute("SELECT id FROM policy WHERE policy MATCH ? "
                          "ORDER BY bm25(policy, 0, 3, 1) LIMIT ?", (query, limit)).fetchall()
    finally:
        db.close()
    by_id = {s.id: s for s in sections()}
    return [by_id[row[0]] for row in rows]
