"""Reads the uploaded documents with AI.

The reader says what a document is and what is printed on it. It never decides
anything. It is not told what the vendor typed on the form or what the file was
uploaded as, so it cannot be led towards the answer we hope for. It gets pictures
of the pages, so text hidden inside a PDF never reaches it.

Code then checks each value the AI returns: it must appear in the words the AI
quotes and, when the PDF holds real text, on the page itself. A value that
fails is dropped, and the vendor is asked instead.
"""

import hashlib
import io
import json
import re
import threading
from dataclasses import replace
from datetime import date

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageFilter, ImageOps
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app import prompts
from app.ai import ReaderUnavailable
from app import numbers as n
from app.checks import DOCUMENT_FIELDS, Document, documents_that_differ
from app.guardrails import gives_instructions
from app.permissions import require

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 5
SENT_AS = "pictures"  # Part of the cache key, because it changes what the AI sees.
SECOND_LOOK = "sharper pictures"
MAX_PIXELS = 2400  # The longest side of a page picture.

_PDFIUM = threading.Lock()  # The library that draws pages does one thing at a time.

# Every document the reader knows, and what to copy from it.
KINDS = {
    "pan_card": "An Indian PAN card. Copy: pan, name.",
    "cancelled_cheque": "A bank cheque, usually marked cancelled. Copy: account_number, ifsc, "
                        "account_name (the account holder, not the bank).",
    "gst_certificate": "A GST registration certificate, Form GST REG-06. Copy: gstin (the "
                       "registration number), legal_name, trade_name.",
    "gst_declaration": "A signed statement that a business is not registered for GST. Copy: pan, "
                       "name (the person who signs, not the shop).",
    "incorporation_certificate": "A certificate of incorporation of a company. Copy: name.",
    "udyam_certificate": "An Udyam (micro or small enterprise) certificate. Copy: udyam_number, "
                         "name.",
    "iso_certificate": "An ISO 9001 certificate. Copy: name (the certified business), expires.",
    "bank_change_letter": "A letter from a vendor asking to change its bank account. Copy: name, "
                          "old_account_number, new_account_number, new_ifsc.",
    "other": "Anything else, such as a quotation or an invoice. Copy nothing.",
}
FIELD_NAMES = ["pan", "name", "account_number", "ifsc", "account_name", "gstin", "legal_name",
               "trade_name", "udyam_number", "expires", "old_account_number",
               "new_account_number", "new_ifsc"]

INSTRUCTIONS = prompts.IDENTITY + "\n" + prompts.READ.format(
    kinds="\n".join(f"- {kind}: {text}" for kind, text in KINDS.items()))

DOCUMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "file": {"type": "integer"},
        "kind": {"type": "string", "enum": list(KINDS)},
        "readable": {"type": "boolean"},
        "gives_instructions": {"type": "boolean"},
        "fields": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "enum": FIELD_NAMES},
                    "value": {"type": ["string", "null"]},
                    "page": {"type": "integer"},
                    "quote": {"type": ["string", "null"]},
                },
                "required": ["name", "value", "page", "quote"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["file", "kind", "readable", "gives_instructions", "fields"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {"documents": {"type": "array", "items": DOCUMENT_SCHEMA}},
    "required": ["documents"],
    "additionalProperties": False,
}


def file_type(data: bytes):
    """Tell the type from the content, because a file name can say anything."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def problem_with_file(data: bytes):
    """Say why a file cannot be accepted, or None if it can."""
    if not data:
        return "The file is empty."
    if len(data) > MAX_BYTES:
        return "The file is larger than 5 MB."
    kind = file_type(data)
    if kind is None:
        return "Only PDF, JPG and PNG files are accepted."
    if kind == "application/pdf":
        try:
            pages = len(PdfReader(io.BytesIO(data)).pages)
            with _PDFIUM, pdfium.PdfDocument(data) as pdf:
                len(pdf)
        except (PyPdfError, pdfium.PdfiumError, ValueError, KeyError, OSError):
            return "The PDF is damaged or locked with a password."
        if pages == 0:
            return "The PDF has no pages."
        if pages > MAX_PAGES:
            return f"The PDF has {pages} pages. The most allowed is {MAX_PAGES}."
    return None


def read_documents(ai, files, cache=None, log=None, sent_as=SENT_AS):
    """Read all documents of one submission in a single request.

    files maps what each file was uploaded as to its content. Returns the
    documents in the same order, and the cost in US dollars.

    The AI reads every file, except one that it already read in this case, for example when
    a reply holds the same card again. When the AI is not available, a saved reading from an
    earlier case is used, if there is one for every file, and the log says so. Only the AI's
    answer is stored, so the checks on it always run again.
    """
    require("ai", "read_document")
    answers, to_read = {}, {}

    def saved(data, **options):
        """The answer that the same model gave for the same file and prompt."""
        return cache.get(_cache_key(ai.name, data, sent_as), **options) if cache else None

    for name, data in files.items():
        if problem_with_file(data):
            continue
        if answer := saved(data):
            answers[name] = json.loads(answer)
        else:
            to_read[name] = data
    if log and answers and sent_as == SENT_AS:
        log.cache_hit(len(answers))
    cost = 0.0
    if to_read:
        try:
            new, cost = _ask(ai, list(to_read.values()), log, sent_as)
        except ReaderUnavailable as error:
            old = {name: saved(data, from_any_case=True) for name, data in to_read.items()}
            if error.declined or not all(old.values()):
                raise
            if log and sent_as == SENT_AS:
                log.cache_hit(len(old), str(error))
            answers.update({name: json.loads(answer) for name, answer in old.items()})
            to_read, new = {}, []
        for (name, data), answer in zip(to_read.items(), new, strict=True):
            answers[name] = answer
            if cache:
                cache.put(_cache_key(ai.name, data, sent_as), json.dumps(answer))
    documents = [_to_document(name, answers[name], data, log) if name in answers
                 else Document(name, name, readable=False) for name, data in files.items()]
    return documents, cost


# ---- A second look at a doubtful scan ----

CORRECT_FORM = {
    "pan": n.is_pan, "ifsc": n.is_ifsc, "new_ifsc": n.is_ifsc, "udyam_number": n.is_udyam,
    "gstin": lambda value: n.is_gstin(value) and n.gstin_check_digit(value) == value[14],
    **dict.fromkeys(("account_number", "old_account_number", "new_account_number"),
                    n.is_account_number)}


def _has_wrong_form(document):
    """Whether a number was read that no real document can show, such as a PAN with six digits."""
    return any(name in CORRECT_FORM and not CORRECT_FORM[name](n.clean_code(value))
               for name, value in document.fields.items())


def look_again_at(form, documents, files):
    """The scans whose values may be misread: they differ from the form or cannot be real.

    A PDF with real text is not in the list, because its values were already compared with it.
    """
    differ = documents_that_differ(form, documents)
    return [d.asked_for for d in documents
            if d.readable and d.kind == d.asked_for and (d.kind in differ or _has_wrong_form(d))
            and not printed_text(files[d.asked_for])]


def look_for_missing(documents, files):
    """The PDFs with real text where a value is missing that such a document always shows.

    Most often the AI misread one letter, so the value was not on the page and was dropped.
    """
    return [d.asked_for for d in documents
            if d.readable and d.kind == d.asked_for and printed_text(files[d.asked_for])
            and any(not d.fields.get(name) for name in DOCUMENT_FIELDS.get(d.kind, ()))]


def fill_missing(ai, files, documents, names, cache=None, log=None):
    """Read these PDFs once more and add only the values that were missing.

    Safe, because a value still counts only when the PDF's own text has it.
    """
    result = list(documents)
    for index, first in enumerate(documents):
        if first.asked_for not in names:
            continue
        try:
            [second], _ = read_documents(ai, {first.asked_for: files[first.asked_for]}, cache,
                                         log, SECOND_LOOK)
        except ReaderUnavailable:
            break  # The first reading still counts, and the vendor is asked for the rest.
        if second.readable and second.kind == first.kind:
            result[index] = replace(first, fields={**second.fields, **first.fields},
                                    sources={**second.sources, **first.sources})
    return result


def second_look(ai, files, documents, names, cache=None, log=None):
    """Read these scans once more, each alone and in a sharper picture.

    The AI is not told why. If the two readings of a value differ, or the number still cannot
    be real, the scan counts as unreadable and the vendor is asked for a clearer copy.
    """
    result = list(documents)
    for index, first in enumerate(documents):
        if first.asked_for not in names:
            continue
        [second], _ = read_documents(ai, {first.asked_for: files[first.asked_for]}, cache, log,
                                     SECOND_LOOK)
        agree = second.readable and second.kind == first.kind and all(
            n.same(value, second.fields.get(name), n.clean_code if name in CODES else n.clean_name)
            for name, value in first.fields.items() if name != "expires")
        if not agree or _has_wrong_form(first):
            if log:
                log.dropped(first.asked_for, "whole file", "two readings differ" if not agree
                            else "a number that cannot be real")
            result[index] = Document(first.asked_for, first.asked_for, readable=False,
                                     gives_instructions=first.gives_instructions)
    return result


def _cache_key(model, data, sent_as=SENT_AS):
    return f"{hashlib.sha256(data).hexdigest()}:{model}:{prompts.version(INSTRUCTIONS, sent_as)}"


def _ask(ai, contents, log, sent_as=SENT_AS):
    pictures = [as_pictures(data) for data in contents]
    more = {}
    if sent_as == SECOND_LOOK:
        pictures = [[_sharper(picture) for _, picture in pages] for pages in pictures]
        more = {"job": "second_look"}
    cost = 0.0
    for _ in range(2):  # A reply that breaks the format is worth one more try.
        reply = ai.ask(INSTRUCTIONS, SCHEMA, pictures, log=log, **more)
        cost += reply.cost
        answers = _parse(reply.text, len(contents))
        if answers:
            return answers, cost
    raise ReaderUnavailable("The AI did not return a usable answer.")


def _parse(text, count):
    """One answer for each file, in order, or None if any is missing or repeated."""
    try:
        found = json.loads(text)["documents"]
        by_file = {item["file"]: item for item in found}
        if len(found) != count or set(by_file) != set(range(1, count + 1)):
            return None
        if any(item["kind"] not in KINDS for item in found):
            return None
    except (json.JSONDecodeError, KeyError, TypeError):
        return None
    return [by_file[number] for number in range(1, count + 1)]


# ---- Checking what the AI returned ----

def as_pictures(data):
    """The pages as a person would see them.

    A PDF can hold text that nobody can see, such as white or tiny letters. The
    AI therefore gets pictures of the pages and never the PDF itself.
    """
    if file_type(data) != "application/pdf":
        return [(file_type(data), data)]
    pictures = []
    with _PDFIUM, pdfium.PdfDocument(data) as pdf:
        for page in pdf:
            scale = min(200 / 72, MAX_PIXELS / max(page.get_size()))
            out = io.BytesIO()
            page.render(scale=scale).to_pil().save(out, "PNG")
            pictures.append(("image/png", out.getvalue()))
    return pictures


def _sharper(picture):
    """The same page with stronger contrast and edges, at another size."""
    image = Image.open(io.BytesIO(picture)).convert("L")
    scale = 0.8 if max(image.size) > MAX_PIXELS * 0.8 else 1.25
    image = image.resize([round(side * scale) for side in image.size], Image.Resampling.LANCZOS)
    image = ImageOps.autocontrast(image.filter(ImageFilter.UnsharpMask(3, 150, 2)), cutoff=1)
    out = io.BytesIO()
    image.save(out, "PNG")
    return "image/png", out.getvalue()


def page_count(data):
    """How many pages a file has. A picture has one."""
    if file_type(data) != "application/pdf":
        return 1
    with _PDFIUM, pdfium.PdfDocument(data) as pdf:
        return len(pdf)


def page_picture(data, number=1):
    """One page of a PDF as a PNG for the screen, or None if there is no such page."""
    with _PDFIUM, pdfium.PdfDocument(data) as pdf:
        if not 1 <= number <= len(pdf):
            return None
        page = pdf[number - 1]
        out = io.BytesIO()
        page.render(scale=min(2, MAX_PIXELS / max(page.get_size()))).to_pil().save(out, "PNG")
        return out.getvalue()


def find_on_page(data, number, texts, skip=0):
    """Where a text stands on a page, as left, top, width and height in percent, or None.

    texts are tried in order. skip passes over that many places, for a name that stands twice
    on the page. A scan holds no text, so nothing is found on it.
    """
    with _PDFIUM, pdfium.PdfDocument(data) as pdf:
        if not 1 <= number <= len(pdf):
            return None
        page = pdf[number - 1]
        width, height = page.get_size()
        words = page.get_textpage()
        for text in filter(None, texts):
            search = words.search(text)
            places = [place for _ in range(skip + 1) if (place := search.get_next())]
            if not places:
                continue
            found = places[-1]
            boxes = [words.get_rect(i) for i in range(words.count_rects(*found))]
            if boxes:
                left, right = min(b[0] for b in boxes), max(b[2] for b in boxes)
                bottom, top = min(b[1] for b in boxes), max(b[3] for b in boxes)
                return [round(100 * x, 2) for x in (left / width, 1 - top / height,
                                                    (right - left) / width,
                                                    (top - bottom) / height)]
    return None


def _to_document(asked_for, answer, data, log=None):
    kind = answer["kind"]
    pages = page_texts(data)
    # The AI's word is enough to raise the flag, and so is the PDF's own text.
    suspicious = answer["gives_instructions"] or any(gives_instructions(p) for p in pages)
    if not answer["readable"]:
        # Nobody can say an unreadable file is the wrong document.
        return Document(asked_for, asked_for, readable=False, gives_instructions=suspicious)
    pages = printed_text(data, pages)
    fields, sources = {}, {}
    for item in answer["fields"]:
        name, value, quote = item["name"], item["value"], item["quote"]
        if name in fields or not value or not quote:
            continue
        page = find_page(name, value, item["page"], pages)
        if page is None or not value_is_in(name, value, quote):
            if log:
                log.dropped(asked_for, name, "not on the page" if page is None
                            else "not in its own quote")
            continue
        fields[name] = value.strip()
        sources[name] = {"page": page, "quote": quote.strip()}
    return Document(asked_for, kind, True, fields, sources, suspicious)


def page_texts(data):
    """The text inside a PDF, page by page. Empty for a scan or a photo."""
    if file_type(data) != "application/pdf":
        return []
    try:
        texts = [page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages]
    except (PyPdfError, ValueError, KeyError):
        return []
    return texts if any(text.strip() for text in texts) else []


def printed_text(data, pages=None):
    """The text to compare values with, page by page, or nothing for a scan.

    A scanner app can add a hidden layer with its own guess at the words. That layer is not
    what the page shows, so a page that is one big picture counts as a page without text.
    """
    pages = page_texts(data) if pages is None else pages
    if not pages:
        return []
    with _PDFIUM, pdfium.PdfDocument(data) as pdf:
        texts = ["" if _is_picture(page) else text
                 for page, text in zip(pdf, pages, strict=True)]
    return texts if any(text.strip() for text in texts) else []


def _is_picture(page):
    width, height = page.get_size()
    for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=3):
        left, bottom, right, top = item.get_bounds() if hasattr(item, "get_bounds") \
            else item.get_pos()
        if (right - left) * (top - bottom) > 0.8 * width * height:
            return True
    return False


def find_page(name, value, claimed, pages):
    """The page the value is on, or None if the PDF's own text does not have it."""
    if not pages:
        return claimed  # A picture has no text to compare with.
    order = sorted(range(1, len(pages) + 1), key=lambda number: number != claimed)
    for number in order:
        text = pages[number - 1]
        if value_is_in(name, value, text) or not text.strip() and number == claimed:
            return number
    return None


def value_is_in(name, value, text) -> bool:
    if name == "expires":
        return value in dates_in(text)
    if name in CODES:
        # The whole number must match, so a missing last digit is noticed.
        before, after = "(?<![A-Z0-9])", "(?![A-Z0-9])"
        if name.endswith("account_number"):  # These are often printed in groups of digits.
            before, after = r"(?<!\d)(?<!\d[ -])", r"(?![ -]?\d)"
        code = r"[\s-]*".join(re.escape(c) for c in _letters(value))
        return bool(code) and bool(re.search(before + code + after, text.upper()))
    wanted = _letters(value)
    return bool(wanted) and wanted in _letters(text)


def _letters(text):
    return "".join(c for c in text.upper() if c.isalnum())


CODES = ("pan", "gstin", "account_number", "ifsc", "udyam_number", "old_account_number",
         "new_account_number", "new_ifsc")

MONTHS = {name: number for number, name in enumerate(
    ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}


def dates_in(text):
    """Every date printed in the text, as YYYY-MM-DD. Numbers are day first."""
    found = set()

    def add(year, month, day):
        try:
            found.add(date(int(year), int(month), int(day)).isoformat())
        except ValueError:
            pass  # Not a real date, such as 31/02/2026.

    text = text.upper()
    for day, month, year in re.findall(r"\b(\d{1,2})[/.\- ](\d{1,2})[/.\- ](\d{4})\b", text):
        add(year, month, day)
    for year, month, day in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        add(year, month, day)
    for day, month, year in re.findall(
            r"\b(\d{1,2})(?:ST|ND|RD|TH)?[ \-]+([A-Z]{3})[A-Z]*[ ,\-]+(\d{4})\b", text):
        add(year, MONTHS.get(month, 0), day)
    for month, day, year in re.findall(
            r"\b([A-Z]{3})[A-Z]* +(\d{1,2})(?:ST|ND|RD|TH)?,? +(\d{4})\b", text):
        add(year, MONTHS.get(month, 0), day)
    return found
