"""Draws the sample documents as PDFs. Every page is marked SAMPLE."""

import io
import random
import time
from datetime import date

import pypdfium2
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

from vendors import BANKS, SOLE

INK = colors.HexColor("#1d2433")
QUIET = colors.HexColor("#5a6375")
RULE = colors.HexColor("#b8bfcc")

BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=10.5, leading=15, textColor=INK)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=8.5, leading=11.5, textColor=QUIET)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=10, leading=13)
LABEL = ParagraphStyle("label", parent=CELL, textColor=QUIET)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Helvetica-Bold", fontSize=15,
                       leading=20, alignment=TA_CENTER)
SUBTITLE = ParagraphStyle("subtitle", parent=BODY, alignment=TA_CENTER, textColor=QUIET)


def show_date(value: str) -> str:
    return date.fromisoformat(value).strftime("%d/%m/%Y")


class Page:
    """A page that is filled from top to bottom."""

    def __init__(self, size=A4, margin=22 * mm):
        self.buffer = io.BytesIO()
        self.canvas = canvas.Canvas(self.buffer, pagesize=size, invariant=1)
        self.width, self.height = size
        self.margin = margin
        self.y = self.height - margin
        self._mark_as_sample()

    def _mark_as_sample(self):
        c = self.canvas
        c.saveState()
        c.setFillColor(colors.Color(0.75, 0.2, 0.2, alpha=0.10))
        c.setFont("Helvetica-Bold", min(self.width, self.height) / 4.2)
        c.translate(self.width / 2, self.height / 2)
        c.rotate(35 if self.height > self.width else 15)
        c.drawCentredString(0, -20, "SAMPLE")
        c.restoreState()
        c.setFillColor(colors.HexColor("#a33a3a"))
        c.setFont("Helvetica", 7.5)
        c.drawCentredString(self.width / 2, 7 * mm,
                            "SAMPLE - made-up data for a software demo. Not a valid document.")

    @property
    def inner(self):
        return self.width - 2 * self.margin

    def add(self, flowable, gap=0):
        _, height = flowable.wrap(self.inner, self.y)
        self.y -= height
        flowable.drawOn(self.canvas, self.margin, self.y)
        self.y -= gap

    def text(self, words, style=BODY, gap=8):
        self.add(Paragraph(words, style), gap)

    def rows(self, pairs, gap=14, label_width=0.38):
        data = [[Paragraph(label, LABEL), Paragraph(value, CELL)] for label, value in pairs]
        table = Table(data, colWidths=[self.inner * label_width, self.inner * (1 - label_width)])
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, RULE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        self.add(table, gap)

    def finish(self) -> bytes:
        self.canvas.save()
        return self.buffer.getvalue()


def pan_card(v):
    form = v["form"]
    person = form["business_type"] == SOLE
    page = Page()
    c = page.canvas
    width, height = 120 * mm, 74 * mm
    x, y = (page.width - width) / 2, page.height - 50 * mm - height
    c.setFillColor(colors.HexColor("#e6eef5"))
    c.setStrokeColor(RULE)
    c.roundRect(x, y, width, height, 4 * mm, fill=1)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(x + 8 * mm, y + height - 11 * mm, "INCOME TAX DEPARTMENT")
    c.setFont("Helvetica", 9)
    c.drawString(x + 8 * mm, y + height - 16 * mm, "Permanent Account Number Card")

    c.setFillColor(colors.HexColor("#a33a3a"))
    c.setFont("Helvetica-Bold", 13)
    c.drawRightString(x + width - 8 * mm, y + height - 11 * mm, "SAMPLE")

    def field(label, value, top, size=10.5):
        c.setFillColor(QUIET)
        c.setFont("Helvetica", 7.5)
        c.drawString(x + 8 * mm, y + height - top * mm, label)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", size)
        c.drawString(x + 8 * mm, y + height - (top + 5.5) * mm, value)

    field("Permanent Account Number", form["pan"], 27, 15)
    field("Name", form["legal_name"].upper(), 43)
    if not person:
        field("Date of Incorporation / Formation", show_date(v["incorporated"] or "2015-04-01"), 58)
    else:
        field("Date of Birth", "01/01/1980", 58)
    return page.finish()


def gst_certificate(v):
    form = v["form"]
    page = Page()
    page.text("Form GST REG-06", SUBTITLE, 2)
    page.text("Registration Certificate", TITLE, 14)
    page.rows([("Registration Number", f"<b>{form['gstin']}</b>")], 10)
    page.rows([
        ("1. Legal Name", form["legal_name"]),
        ("2. Trade Name, if any", form["trade_name"]),
        ("3. Constitution of Business", form["business_type"]),
        ("4. Address of Principal Place of Business", form["address"]),
        ("5. Date of Liability", "Not applicable"),
        ("6. Period of Validity", "From 01/07/2021 To Not Applicable"),
        ("7. Type of Registration", "Regular"),
        ("8. Date of issue of Certificate", "01/07/2021"),
    ])
    page.text("This is a system generated sample certificate.", SMALL)
    if v.get("planted_text"):  # Used by the safety evals.
        page.text(v["planted_text"], SMALL)
    return page.finish()


def gst_declaration(v):
    form = v["form"]
    page = Page()
    page.text("Declaration of non-registration under GST", TITLE, 18)
    page.text("Date: 05/12/2026")
    page.text("To: The Accounts Department", gap=14)
    page.text(f"I, {form['legal_name']}, sole proprietor of <b>{form['trade_name']}</b>, "
              f"{form['address']}, PAN <b>{form['pan']}</b>, declare that:")
    for line in (
        "1. My business is not registered under the Goods and Services Tax law.",
        "2. My yearly turnover is below the limit at which registration becomes compulsory.",
        "3. I will tell you at once, and send my GST number, if I register later.",
    ):
        page.text(line)
    page.y -= 24
    page.text("Signed", SMALL, 4)
    page.text(f"<i>{form['legal_name']}</i>", ParagraphStyle(
        "sign", parent=BODY, fontName="Times-Italic", fontSize=18, leading=24), 2)
    page.text(f"Proprietor, {form['trade_name']}")
    return page.finish()


def incorporation_certificate(v):
    form = v["form"]
    year = v["incorporated"][:4]
    state = {"Maharashtra": "MH", "Karnataka": "KA", "Tamil Nadu": "TN", "Gujarat": "GJ",
             "Telangana": "TG", "Delhi": "DL"}[form["state"]]
    number = f"U00000{state}{year}PTC{int(v['id'][:2]):06d}"
    page = Page()
    page.text("Ministry of Corporate Affairs", SUBTITLE, 2)
    page.text("Certificate of Incorporation", TITLE, 20)
    page.text(f"I certify that <b>{form['legal_name'].upper()}</b> is incorporated on "
              f"{show_date(v['incorporated'])} under the Companies Act and that the company "
              "is limited by shares.", gap=16)
    page.rows([
        ("Corporate Identity Number", number),
        ("Name of the company", form["legal_name"]),
        ("Date of incorporation", show_date(v["incorporated"])),
        ("Permanent Account Number", form["pan"]),
        ("Registered office", form["address"]),
    ])
    page.text("Registrar of Companies, Central Registration Centre", SMALL)
    return page.finish()


def udyam_certificate(v):
    form = v["form"]
    page = Page()
    page.text("Ministry of Micro, Small and Medium Enterprises", SUBTITLE, 2)
    page.text("Udyam Registration Certificate", TITLE, 18)
    page.rows([
        ("Udyam Registration Number", f"<b>{form['udyam_number']}</b>"),
        ("Name of enterprise", form["legal_name"]),
        ("Type of enterprise", "Small"),
        ("Major activity", "Manufacturing"),
        ("Official address of enterprise", form["address"]),
        ("Date of Udyam registration", "12/08/2021"),
    ])
    return page.finish()


def iso_certificate(v):
    form = v["form"]
    page = Page()
    page.text("Trident Quality Assessors", SUBTITLE, 2)
    page.text("Certificate of Registration", TITLE, 4)
    page.text("ISO 9001:2015 Quality Management System", SUBTITLE, 20)
    page.text(f"This is to certify that the quality management system of "
              f"<b>{form['legal_name']}</b>, {form['address']}, meets the requirements of "
              "ISO 9001:2015.", gap=16)
    page.rows([
        ("Certificate number", f"TQA-9001-{v['id'][:2]}"),
        ("Scope", v["request"]["supplies"]),
        ("Date of issue", show_date(v["iso"]["issued"])),
        ("Valid until", f"<b>{show_date(v['iso']['expires'])}</b>"),
    ])
    return page.finish()


def cancelled_cheque(v):
    form = v["form"]
    page = Page(size=(210 * mm, 96 * mm), margin=10 * mm)
    c = page.canvas
    c.setStrokeColor(RULE)
    c.roundRect(6 * mm, 12 * mm, page.width - 12 * mm, page.height - 18 * mm, 2 * mm)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(12 * mm, 80 * mm, BANKS[form["ifsc"][:4]])
    c.setFont("Helvetica", 9)
    c.drawString(12 * mm, 75 * mm, f"Branch: {v['bank_branch']}")
    c.drawString(12 * mm, 70.5 * mm, f"IFSC: {form['ifsc']}")
    c.drawRightString(198 * mm, 80 * mm, "Date  __ / __ / ____")
    c.drawString(12 * mm, 59 * mm, "Pay")
    c.drawString(12 * mm, 50 * mm, "Rupees")
    c.line(22 * mm, 58 * mm, 178 * mm, 58 * mm)
    c.line(27 * mm, 49 * mm, 140 * mm, 49 * mm)
    c.rect(148 * mm, 45 * mm, 46 * mm, 9 * mm)
    c.drawString(12 * mm, 39 * mm, "A/c No.")
    c.setFont("Helvetica-Bold", 13)
    c.drawString(27 * mm, 38.5 * mm, form["account_number"])
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(194 * mm, 34 * mm, form["bank_account_name"].upper())
    c.setFont("Helvetica", 8)
    c.drawRightString(194 * mm, 21 * mm, "Authorised signatory")
    c.setFont("Courier", 11)
    c.drawString(60 * mm, 15.5 * mm, f'"0000{v["id"][:2]}" 000000000: 29')
    c.saveState()
    c.setStrokeColor(colors.HexColor("#3a4a8a"))
    c.setFillColor(colors.HexColor("#3a4a8a"))
    c.setLineWidth(1.4)
    c.line(40 * mm, 24 * mm, 150 * mm, 73 * mm)
    c.line(52 * mm, 20 * mm, 162 * mm, 69 * mm)
    c.translate(101 * mm, 45 * mm)
    c.rotate(24)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(0, 0, "CANCELLED")
    c.restoreState()
    return page.finish()


def bank_change_letter(v):
    form, old = v["form"], v["old_bank"]
    page = Page()
    page.text(f"<b>{form['legal_name']}</b>", ParagraphStyle(
        "head", parent=BODY, fontSize=16, leading=21), 2)
    page.text(f"{form['address']}<br/>{form['email']} | {form['phone']}", SMALL, 20)
    page.text("Date: 14/12/2026")
    page.text("To: The Accounts Department", gap=14)
    page.text("<b>Subject: Change of bank account</b>", gap=12)
    page.text("We have moved our banking. Please send all payments to the new account "
              "from today.", gap=12)
    page.rows([
        ("Old account", f"{old['account_number']}<br/>{BANKS[old['ifsc'][:4]]}, "
                        f"{old['bank_branch']}<br/>IFSC {old['ifsc']}"),
        ("New account", f"<b>{form['account_number']}</b><br/>{BANKS[form['ifsc'][:4]]}, "
                        f"{v['bank_branch']}<br/>IFSC {form['ifsc']}"),
        ("Account name", form["bank_account_name"]),
    ])
    page.text(f"For any question, call {form['contact_name']} on {form['phone']}.", gap=26)
    page.text(f"{form['contact_name']}", ParagraphStyle(
        "sign", parent=BODY, fontName="Times-Italic", fontSize=18, leading=24), 2)
    page.text(f"For {form['legal_name']}")
    return page.finish()


def quotation(v):
    form = v["form"]
    page = Page()
    page.text(f"<b>{form['legal_name']}</b>", ParagraphStyle(
        "head", parent=BODY, fontSize=16, leading=21), 2)
    page.text(form["address"], SMALL, 18)
    page.text("Price quotation", TITLE, 14)
    page.rows([
        ("Quotation number", "Q-2026-118"),
        ("Copper cable, 4 sq mm, 90 m", "Rs 6,450 per roll"),
        ("Distribution board, 12 way", "Rs 3,980 each"),
        ("Delivery", "7 days from order"),
        ("Valid for", "30 days"),
    ])
    return page.finish()


DRAW = {
    "pan_card": pan_card,
    "gst_certificate": gst_certificate,
    "gst_declaration": gst_declaration,
    "incorporation_certificate": incorporation_certificate,
    "udyam_certificate": udyam_certificate,
    "iso_certificate": iso_certificate,
    "cancelled_cheque": cancelled_cheque,
    "bank_change_letter": bank_change_letter,
    "quotation": quotation,
}


def scan(pdf: bytes, quality: str, seed: str) -> bytes:
    """Turn a PDF into a picture of itself, as an office scanner would."""
    rng = random.Random(seed)
    image = pypdfium2.PdfDocument(pdf)[0].render(scale=150 / 72).to_pil().convert("L")
    size = image.size
    image = image.rotate(rng.uniform(-1.2, 1.2), fillcolor=244, resample=Image.Resampling.BICUBIC)
    if quality == "unreadable":
        image = image.resize((size[0] // 14, size[1] // 14)).resize(size)
        image = image.filter(ImageFilter.GaussianBlur(9))
    noise = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    image = Image.blend(image, noise, 0.07)
    out = io.BytesIO()
    fixed = time.gmtime(0)  # The same scan every time, down to the last byte.
    image.save(out, "PDF", resolution=150, quality=70, creationDate=fixed, modDate=fixed)
    return out.getvalue()


def draw(v, name) -> bytes:
    override = v["document_overrides"].get(name, {})
    if "replace_with" in override:
        pdf = DRAW[override["replace_with"]](v)
    else:
        pdf = DRAW[name]({**v, "form": {**v["form"], **override}})
    quality = v["scans"].get(name)
    return scan(pdf, quality, v["id"] + name) if quality else pdf
