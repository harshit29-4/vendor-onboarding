"""Create every sample form and document.

Run:  python samples/generate.py
"""

import json
from html import escape
from pathlib import Path

from documents import draw
from vendors import build_cases, build_existing_records

OUT = Path(__file__).parent / "files"

STATUS = {
    "ready_for_approval": "Ready for approval",
    "pending_vendor": "Pending: ask the vendor",
    "pending_reviewer": "Pending: ask the reviewer",
    "frozen": "Frozen until a call is recorded",
    "rejected": "Rejected",
}


LABELS = {"pan": "PAN", "gst": "GST", "iso": "ISO", "gstin": "GSTIN", "ifsc": "IFSC"}


def label(name):
    words = [LABELS.get(word, word) for word in name.split("_")]
    text = " ".join(words)
    return text[0].upper() + text[1:]


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def write_submission(folder, v, extra=None):
    """Write one form and its documents, and return the file names."""
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for name in v["documents"]:
        (folder / f"{name}.pdf").write_bytes(draw(v, name))
        names.append(f"{name}.pdf")
    write_json(folder / "form.json", {**(extra or {}), "request": v["request"],
                                      "form": v["form"], "documents": names})
    return names


def table(form):
    rows = "".join(
        f"<tr><th>{escape(label(key))}</th><td>{escape(show(value))}</td></tr>"
        for key, value in form.items())
    return f"<table>{rows}</table>"


def show(value):
    if value is None:
        return "Not given"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def links(folder, names):
    return "".join(
        f'<li><a href="{folder}/{name}" target="_blank" rel="noopener">'
        f'{escape(label(name[:-4]))}</a></li>' for name in names)


def expected(result):
    checks = ", ".join(str(n) for n in result["failed_checks"])
    text = f"<strong>{STATUS[result['status']]}</strong>"
    if checks:
        word = "checks" if len(result["failed_checks"]) > 1 else "check"
        text += f" ({word} {checks})"
    if result["note"]:
        text += f"<br>{escape(result['note'])}"
    return f'<p class="result">{text}</p>'


def review_page(cases, files):
    parts = []
    for v in cases:
        first = files[v["id"]]
        body = (f"<h2>{v['id'][:2]}. {escape(v['form']['trade_name'])}</h2>"
                f"<p>{escape(v['situation'])}.</p>{expected(v['expected'])}"
                f"<ul>{links(v['id'], first['documents'])}</ul>"
                f"<details><summary>Form</summary>{table(v['request'])}{table(v['form'])}</details>")
        if v["reply"]:
            reply = v["reply"]
            changed = {k: x for k, x in reply["form"].items() if x != v["form"][k]}
            body += (f"<h3>The vendor's reply</h3><p>From {escape(reply['from_email'])}</p>"
                     f"<p>{escape(reply['message'])}</p>{expected(reply['expected'])}"
                     f"<ul>{links(v['id'] + '/reply', first['reply'])}</ul>"
                     f"<details><summary>What changed on the form</summary>{table(changed)}</details>")
        parts.append((v["group"], f"<section>{body}</section>"))
    demo = "".join(p for g, p in parts if g == "demo")
    test = "".join(p for g, p in parts if g == "test")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Sample vendors</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body {{ font: 16px/1.5 system-ui, sans-serif; color: #1d2433; max-width: 760px; margin: 40px auto; padding: 0 20px; }}
h1 {{ font-size: 28px; margin-bottom: 4px; }}
h2 {{ font-size: 19px; margin: 0 0 4px; }}
h3 {{ font-size: 16px; margin: 20px 0 4px; }}
.group {{ font-size: 22px; margin: 40px 0 8px; }}
section {{ border-top: 1px solid #d5d9e2; padding: 20px 0; }}
p {{ margin: 4px 0; }}
.result {{ background: #f1f3f8; padding: 8px 12px; margin: 10px 0; }}
ul {{ margin: 8px 0; padding-left: 20px; }}
a {{ color: #1f56b5; }}
table {{ border-collapse: collapse; margin: 10px 0; width: 100%; }}
th, td {{ text-align: left; vertical-align: top; padding: 4px 8px; border-bottom: 1px solid #e6e9ef; font-size: 14px; }}
th {{ width: 38%; font-weight: 500; color: #5a6375; }}
summary {{ cursor: pointer; }}
</style></head><body>
<h1>Sample vendors</h1>
<p>All names and numbers are made up. The grey box is the result the app should give. Check numbers refer to app/checks.py.</p>
<h1 class="group">For the demo</h1>{demo}
<h1 class="group">For testing</h1>{test}
</body></html>
"""


def main():
    OUT.mkdir(exist_ok=True)
    cases = build_cases()
    files, results = {}, {}
    for v in cases:
        folder = OUT / v["id"]
        files[v["id"]] = {"documents": write_submission(folder, v)}
        results[v["id"]] = {"situation": v["situation"], "expected": v["expected"]}
        if v["reply"]:
            reply = v["reply"]
            files[v["id"]]["reply"] = write_submission(
                folder / "reply",
                {**v, "form": reply["form"], "bank_branch": reply["bank_branch"],
                 "documents": reply["documents"]},
                {"from_email": reply["from_email"], "message": reply["message"]})
            results[v["id"]]["expected_after_reply"] = reply["expected"]
    write_json(OUT / "existing_records.json", build_existing_records())
    write_json(OUT / "expected_results.json", results)
    (OUT / "review.html").write_text(review_page(cases, files), encoding="utf-8")
    pdfs = len(list(OUT.rglob("*.pdf")))
    print(f"{len(cases)} vendors, {pdfs} documents written to {OUT}")


if __name__ == "__main__":
    main()
