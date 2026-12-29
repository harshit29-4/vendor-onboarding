"""Run the sample vendors through the rules and print the results.

Run:  python samples/show_rules.py
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.checks import Document, Submission, run_all_checks  # noqa: E402
from app.decide import decide  # noqa: E402
from readings import reading  # noqa: E402
from vendors import build_cases, build_existing_records  # noqa: E402

TODAY = date(2026, 12, 26)  # Fixed, so the results do not change with the calendar.


def submission(v, records):
    documents = []
    for name in v["documents"]:
        kind, readable, fields = reading(v, name)
        documents.append(Document(name, kind, readable, fields))
    return Submission(v["request"], v["form"], documents, records["active_vendors"],
                      records["blocked_list"], TODAY)


def new_vendor_cases():
    """All sample vendors except the bank change, which needs checks 12 and 13."""
    return [v for v in build_cases() if v["request"]["type"] == "new_vendor"]


def main():
    records = build_existing_records()
    cases = new_vendor_cases()
    right = 0
    for v in cases:
        decision = decide(run_all_checks(submission(v, records)))
        ok = decision.status == v["expected"]["status"]
        right += ok
        print(f"{'OK   ' if ok else 'WRONG'} {v['id']:<28} {decision.status}")
        for reason in decision.reasons:
            print(f"      {reason}")
    print(f"\n{right} of {len(cases)} as expected")


if __name__ == "__main__":
    main()
