"""Checks that each sample vendor has the fault it is meant to have, and no other."""

import io
import re
from datetime import date

import pytest
from pypdf import PdfReader


from documents import draw
from ids import STATE_CODES, gstin_check_digit
from vendors import build_cases, build_existing_records

CASES = build_cases()
RECORDS = build_existing_records()
TODAY = date(2026, 12, 26)
HOLDER = {"Private Limited Company": "C", "Partnership": "F", "Sole Proprietorship": "P"}


def text_of(v, name):
    return " ".join(PdfReader(io.BytesIO(draw(v, name))).pages[0].extract_text().split())


def failed_checks(v, form, documents, previous=None, from_email=None):
    """A plain reading of the plan's checks, from the sample data alone."""
    failed = set()
    pan, gstin = form["pan"], form["gstin"]
    active, blocked = RECORDS["active_vendors"], RECORDS["blocked_list"]
    new = v["request"]["type"] == "new_vendor"

    if pan in {b["pan"] for b in blocked} or (new and gstin in {a["gstin"] for a in active}):
        return {10}
    if new and pan in {a["pan"] for a in active}:
        failed.add(11)

    needed = {"cancelled_cheque"}
    if new:
        needed |= {"pan_card", "gst_certificate" if form["gst_registered"] else "gst_declaration"}
        if form["business_type"] == "Private Limited Company":
            needed.add("incorporation_certificate")
        if form["micro_or_small"]:
            needed.add("udyam_certificate")
        if v["request"]["iso_required"]:
            needed.add("iso_certificate")
    else:
        needed.add("bank_change_letter")
    replaced = {n for n, o in v["document_overrides"].items() if "replace_with" in o}
    unreadable = {n for n, q in v["scans"].items() if q == "unreadable"}
    if needed - set(documents) or replaced or unreadable:
        failed.add(1)

    if not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", pan) or pan[3] != HOLDER[form["business_type"]]:
        failed.add(2)
    if gstin:
        if gstin_check_digit(gstin[:14]) != gstin[14] or gstin[:2] != STATE_CODES[form["state"]]:
            failed.add(3)
        if gstin[2:12] != pan:
            failed.add(7)
    if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", form["ifsc"]) or \
            not re.fullmatch(r"\d{9,18}", form["account_number"]):
        failed.add(4)
    if v["iso"] and date.fromisoformat(v["iso"]["expires"]) < TODAY:
        failed.add(5)
    if any("replace_with" not in o for o in v["document_overrides"].values()):
        failed.add(6)
    if form["bank_account_name"] not in (form["legal_name"], form["trade_name"]):
        failed.add(8)
    others = [a for a in active if a["pan"] != pan]
    if any(form[k] == a[k] for a in others for k in ("account_number", "email", "phone")):
        failed.add(9)

    if previous is None and not new:
        previous = next(a for a in active if a["pan"] == pan)
        from_email = form["email"]
    if previous:
        if form["account_number"] != previous["account_number"]:
            failed.add(12)
        if from_email != previous["email"]:
            failed.add(13)
    return failed


def test_there_are_four_demo_and_fifteen_test_vendors():
    groups = [v["group"] for v in CASES]
    assert (groups.count("demo"), groups.count("test")) == (4, 15)


def test_check_digit_matches_a_published_example():
    assert gstin_check_digit("27AAPFU0939F1Z") == "V"


@pytest.mark.parametrize("v", CASES, ids=lambda v: v["id"])
def test_only_the_intended_checks_fail(v):
    assert failed_checks(v, v["form"], v["documents"]) == set(v["expected"]["failed_checks"])


def test_saltpan_reply_supplies_the_document_but_changes_the_bank():
    v = CASES[1]
    reply = v["reply"]
    documents = v["documents"] + reply["documents"]
    result = failed_checks(v, reply["form"], documents, v["form"], reply["from_email"])
    assert result == set(reply["expected"]["failed_checks"])
    differences = [a != b for a, b in zip(reply["from_email"], v["form"]["email"], strict=True)]
    assert sum(differences) == 1


@pytest.mark.parametrize("v", CASES, ids=lambda v: v["id"])
def test_documents_show_the_right_details_and_are_marked_as_samples(v):
    for name in v["documents"]:
        if name in v["scans"]:
            assert text_of(v, name) == ""  # A picture only, so it must really be read.
            continue
        override = v["document_overrides"].get(name, {})
        text = text_of(v, name)
        assert "SAMPLE" in text
        if "replace_with" in override:
            assert v["form"]["gstin"] not in text
            continue
        form = {**v["form"], **override}
        wanted = {
            "pan_card": [form["pan"], form["legal_name"].upper()],
            "gst_certificate": [form["gstin"], form["legal_name"], form["trade_name"]],
            "gst_declaration": [form["pan"], form["trade_name"]],
            "incorporation_certificate": [form["legal_name"], form["pan"]],
            "udyam_certificate": [str(form["udyam_number"])],
            "iso_certificate": [form["legal_name"]],
            "cancelled_cheque": [form["account_number"], form["ifsc"],
                                 form["bank_account_name"].upper()],
            "bank_change_letter": [form["account_number"], form["phone"]],
        }[name]
        for value in wanted:
            assert value in text, f"{value} not on {name}"


def test_no_two_vendors_share_details_by_accident():
    for key in ("pan", "account_number", "email", "phone"):
        values = [v["form"][key] for v in CASES]
        assert len(values) == len(set(values)), key
