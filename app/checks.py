"""The 15 checks. Plain code, no AI.

Every check returns a Finding that says what was compared, so a person can
follow the result without reading this file. Checks 12 and 13 compare a reply or
a bank change with the details we already trust.
"""

from dataclasses import dataclass, field
from datetime import date

from app import numbers as n
from app.guardrails import gives_instructions

ASK_VENDOR = "ask_vendor"
ASK_REVIEWER = "ask_reviewer"
FREEZE = "freeze"
REJECT = "reject"

PASSED = "passed"
FAILED = "failed"
NOT_NEEDED = "not_needed"  # The check does not apply to this vendor.
NOT_RUN = "not_run"        # A value it needs is missing, or the case has stopped.

SOLE_TRADER = "Sole Proprietorship"
COMPANIES = ("Private Limited Company", "Public Limited Company")

DOCUMENT_NAMES = {
    "pan_card": "PAN card",
    "cancelled_cheque": "cancelled cheque",
    "gst_certificate": "GST certificate",
    "gst_declaration": "signed declaration of no GST registration",
    "incorporation_certificate": "certificate of incorporation",
    "udyam_certificate": "Udyam certificate",
    "iso_certificate": "ISO 9001 certificate",
    "bank_change_letter": "signed bank change letter",
}

# What must be readable on each document.
DOCUMENT_FIELDS = {
    "pan_card": ("pan", "name"),
    "cancelled_cheque": ("account_number", "ifsc", "account_name"),
    "gst_certificate": ("gstin", "legal_name"),  # A trade name is optional.
    "gst_declaration": ("pan", "name"),
    "incorporation_certificate": ("name",),
    "udyam_certificate": ("udyam_number", "name"),
    "iso_certificate": ("name", "expires"),
    "bank_change_letter": ("name", "old_account_number", "new_account_number", "new_ifsc"),
}

FORM_FIELDS = {
    "legal_name": "legal name",
    "business_type": "business type",
    "address": "address",
    "state": "state",
    "contact_name": "contact name",
    "email": "email",
    "phone": "phone number",
    "pan": "PAN",
    "bank_account_name": "bank account name",
    "account_number": "bank account number",
    "ifsc": "IFSC",
}
# An active vendor does not have to give its business details again.
BANK_CHANGE_FIELDS = ("legal_name", "contact_name", "email", "phone", "pan", "bank_account_name",
                      "account_number", "ifsc")
BANK_DETAILS = {"account_number": "account number", "ifsc": "IFSC",
                "bank_account_name": "account name"}


@dataclass
class Document:
    """One uploaded file after it has been read."""

    asked_for: str                 # What the vendor uploaded it as.
    kind: str                      # What it turned out to be.
    readable: bool = True
    fields: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)  # Page and exact words behind each field.
    gives_instructions: bool = False  # It holds text aimed at the app, not at a reader.


@dataclass
class Submission:
    request: dict
    form: dict
    documents: list
    active_vendors: list
    blocked_list: list
    today: date
    # What we trusted before this submission: legal_name, email, phone and bank details.
    # None for the first submission of a new vendor.
    trusted: dict = None
    from_email: str = None         # Where this submission came from.
    # Every other case that is waiting, frozen or rejected, as store.other_cases returns it.
    other_cases: list = field(default_factory=list)

    @property
    def bank_change(self):
        return self.request.get("type") == "bank_change"

    def document(self, name):
        """The document of this kind, if it is there, readable and the right one."""
        for doc in self.documents:
            if doc.asked_for == name and doc.kind == name and doc.readable:
                return doc
        return None

    def read(self, name, key):
        doc = self.document(name)
        return doc.fields.get(key) if doc else None


@dataclass
class Finding:
    check: int
    title: str
    outcome: str
    message: str
    action: str = None             # What to do if it failed.
    evidence: list = field(default_factory=list)
    highlight: bool = False        # Passed, but worth explaining to the approver.
    asks: list = field(default_factory=list)  # Form fields and documents the vendor must fix.
    accepted: bool = False         # Did not pass, but a person accepted it.


class Check:
    """Holds a check's number, title and what happens when it fails."""

    def __init__(self, number, title, action, asks=()):
        self.number, self.title, self.action, self.asks = number, title, action, asks

    def passed(self, message, evidence=(), highlight=False):
        return Finding(self.number, self.title, PASSED, message, None, list(evidence), highlight)

    def failed(self, message, evidence=(), asks=()):
        return Finding(self.number, self.title, FAILED, message, self.action, list(evidence),
                       asks=list(asks or self.asks))

    def not_needed(self, message):
        return Finding(self.number, self.title, NOT_NEEDED, message)

    def not_run(self, message):
        return Finding(self.number, self.title, NOT_RUN, message)


def shown(label, value, source):
    return {"label": label, "value": value or "Not given", "source": source}


def required_documents(request, form):
    if request.get("type") == "bank_change":
        return ["bank_change_letter", "cancelled_cheque"]
    needed = ["pan_card", "cancelled_cheque"]
    needed.append("gst_certificate" if form.get("gst_registered") else "gst_declaration")
    if form.get("business_type") in COMPANIES:
        needed.append("incorporation_certificate")
    if form.get("micro_or_small"):
        needed.append("udyam_certificate")
    if request.get("iso_required"):
        needed.append("iso_certificate")
    return needed


def pans_and_gstins(sub):
    """Every PAN and GSTIN in the submission, wherever it appears.

    A blocked vendor could type a different PAN on the form, so the PAN inside
    the GSTIN and the numbers on the documents count too.
    """
    form = sub.form
    gstins = {n.clean_code(form.get("gstin")), n.clean_code(sub.read("gst_certificate", "gstin"))}
    pans = {n.clean_code(form.get("pan")), n.clean_code(sub.read("pan_card", "pan")),
            n.clean_code(sub.read("gst_declaration", "pan"))}
    pans |= {n.pan_in_gstin(g) for g in gstins if len(g) == 15}
    return pans - {""}, gstins - {""}


# ---- 1 to 5: is everything there and valid? ----

def check_complete(sub):
    check = Check(1, "Everything is present and readable", ASK_VENDOR)
    problems, asks = [], []
    wanted = dict(FORM_FIELDS)
    if sub.bank_change:
        wanted = {key: FORM_FIELDS[key] for key in BANK_CHANGE_FIELDS}
    elif sub.form.get("gst_registered"):
        wanted["gstin"] = "GSTIN"
    if sub.form.get("micro_or_small") and not sub.bank_change:
        wanted["udyam_number"] = "Udyam number"
    for key, label in wanted.items():
        if not str(sub.form.get(key) or "").strip():
            problems.append(f"The {label} is missing from the form")
            asks.append(key)
    phone, udyam = sub.form.get("phone"), sub.form.get("udyam_number")
    if phone and not n.is_phone(phone):  # This is the number we call before a bank change.
        problems.append("The phone number is not a full 10-digit number")
        asks.append("phone")
    if "udyam_number" in wanted and udyam and not n.is_udyam(udyam):
        problems.append("The Udyam number does not have the form UDYAM-XX-00-0000000")
        asks.append("udyam_number")
    if sub.form.get("gst_registered") is None and not sub.bank_change:
        asks.append("gst_registered")
        problems.append("The form does not say whether the vendor is registered for GST")

    needed = required_documents(sub.request, sub.form)
    for name in needed:
        label = DOCUMENT_NAMES[name]
        uploads = [doc for doc in sub.documents if doc.asked_for == name]
        before = len(problems)
        if not uploads:
            problems.append(f"The {label} is missing")
        elif len(uploads) > 1:
            problems.append(f"More than one file was sent as the {label}")
        elif sub.document(name) is None:
            if any(not doc.readable for doc in uploads):
                problems.append(f"The {label} cannot be read")
            else:
                problems.append(f"The file sent as the {label} is a different document")
        else:
            blank = [key.replace("_", " ") for key in DOCUMENT_FIELDS[name]
                     if not sub.read(name, key)]
            if blank:
                problems.append(f"The {label} does not clearly show: {', '.join(blank)}")
        if len(problems) > before:
            asks.append(name)
    if problems:
        return check.failed(". ".join(problems) + ".", [
            shown("Needed", DOCUMENT_NAMES[name], "Rule for this vendor") for name in needed],
            asks)
    return check.passed(f"The form is complete and all {len(needed)} documents are readable.")


def check_pan(sub):
    check = Check(2, "PAN is valid", ASK_VENDOR, ("pan", "pan_card"))
    pan = n.clean_code(sub.form.get("pan"))
    if not pan:
        return check.not_run("There is no PAN on the form.")
    evidence = [shown("PAN", pan, "Form")]
    if not n.is_pan(pan):
        return check.failed("A PAN is five letters, four digits and a letter. This one is not.",
                            evidence)
    kind = sub.form.get("business_type")
    letter = n.PAN_HOLDER.get(kind)
    if letter and pan[3] != letter:
        return check.failed(f"The fourth letter of the PAN is {pan[3]}, but it should be "
                            f"{letter} for this business type: {kind}.", evidence)
    return check.passed("The format is right and the fourth letter fits the business type.",
                        evidence)


def check_gstin(sub):
    check = Check(3, "GSTIN is valid", ASK_VENDOR, ("gstin", "state", "gst_certificate"))
    if sub.form.get("gst_registered") is False:
        return check.not_needed("The vendor is not registered for GST.")
    gstin = n.clean_code(sub.form.get("gstin"))
    if not gstin:
        return check.not_run("There is no GSTIN on the form.")
    evidence = [shown("GSTIN", gstin, "Form"), shown("State", sub.form.get("state"), "Form")]
    if not n.is_gstin(gstin):
        return check.failed("The GSTIN does not have the right 15-character format.", evidence)
    if n.gstin_check_digit(gstin) != gstin[14]:
        return check.failed("The GSTIN has a mistake in at least one of its 15 characters. "
                            "We cannot tell which one.", evidence)
    state = n.GST_STATE_CODES.get(gstin[:2])
    if state is None:
        return check.failed(f"The GSTIN starts with {gstin[:2]}, which is not a state code.",
                            evidence)
    if not n.same(state, sub.form.get("state"), n.clean_name):
        return check.failed(f"The GSTIN is from {state}, but the address is in "
                            f"{sub.form.get('state') or 'no given state'}.", evidence)
    return check.passed(f"The format, the check digit and the state ({state}) are right. "
                        "Not checked with the GST portal.", evidence)


def check_bank_format(sub):
    check = Check(4, "Bank details are valid", ASK_VENDOR,
                  ("account_number", "ifsc", "cancelled_cheque"))
    ifsc = n.clean_code(sub.form.get("ifsc"))
    account = n.clean_code(sub.form.get("account_number"))
    if not ifsc or not account:
        return check.not_run("The bank details on the form are not complete.")
    evidence = [shown("IFSC", ifsc, "Form"), shown("Account number", account, "Form")]
    problems = []
    if not n.is_ifsc(ifsc):
        problems.append("An IFSC is four letters, a zero and six characters. This one is not.")
    if not n.is_account_number(account):
        problems.append("The account number should be 9 to 18 digits.")
    if problems:
        return check.failed(" ".join(problems), evidence)
    return check.passed("The IFSC and the account number have the right format.", evidence)


def check_iso(sub):
    check = Check(5, "ISO certificate is in date", ASK_VENDOR, ("iso_certificate",))
    if not sub.request.get("iso_required"):
        return check.not_needed("The buyer did not ask for an ISO certificate.")
    expires = sub.read("iso_certificate", "expires")
    if not expires:
        return check.not_run("There is no readable expiry date.")
    evidence = [shown("Valid until", expires, "ISO certificate")]
    try:
        last_day = date.fromisoformat(expires)
    except ValueError:
        return check.not_run("The expiry date could not be understood.")
    if last_day < sub.today:
        return check.failed(f"The ISO certificate expired on {last_day:%d %b %Y}.", evidence)
    return check.passed(f"The certificate is valid until {last_day:%d %b %Y}.", evidence)


# ---- 6 to 9: do the details agree? ----

def _pairs():
    """What must be the same on the form and on a document."""
    legal, trade = "legal_name", "trade_name"
    letter = "bank_change_letter"
    return [
        ("Name", legal, letter, "name", n.clean_name),
        ("New account number", "account_number", letter, "new_account_number", n.clean_code),
        ("New IFSC", "ifsc", letter, "new_ifsc", n.clean_code),
        ("PAN", "pan", "pan_card", "pan", n.clean_code),
        ("Name", legal, "pan_card", "name", n.clean_name),
        ("GSTIN", "gstin", "gst_certificate", "gstin", n.clean_code),
        ("Legal name", legal, "gst_certificate", "legal_name", n.clean_name),
        ("Trade name", trade, "gst_certificate", "trade_name", n.clean_name),
        ("PAN", "pan", "gst_declaration", "pan", n.clean_code),
        ("Name", legal, "gst_declaration", "name", n.clean_name),
        ("Name", legal, "incorporation_certificate", "name", n.clean_name),
        ("Udyam number", "udyam_number", "udyam_certificate", "udyam_number", n.clean_code),
        ("Name", legal, "udyam_certificate", "name", n.clean_name),
        ("Name", legal, "iso_certificate", "name", n.clean_name),
        ("Account number", "account_number", "cancelled_cheque", "account_number", n.clean_code),
        ("IFSC", "ifsc", "cancelled_cheque", "ifsc", n.clean_code),
        ("Account name", "bank_account_name", "cancelled_cheque", "account_name", n.clean_name),
    ]


def documents_that_differ(form, documents):
    """The documents with a value that is not what the form says."""
    read = {(d.kind, key): value for d in documents for key, value in d.fields.items()}
    return {document for _, form_key, document, key, clean in _pairs()
            if form.get(form_key) and read.get((document, key))
            and not n.same(form[form_key], read[document, key], clean)}


def check_form_matches_documents(sub):
    check = Check(6, "Form matches the documents", ASK_VENDOR)
    needed = required_documents(sub.request, sub.form)
    compared, different, evidence, asks = 0, [], [], []
    for label, form_key, document, key, clean in _pairs():
        on_form, on_document = sub.form.get(form_key), sub.read(document, key)
        if document not in needed or not on_form or not on_document:
            continue  # A missing value is reported by check 1.
        compared += 1
        if not n.same(on_form, on_document, clean):
            different.append(f"{label} on the {DOCUMENT_NAMES[document]}")
            evidence += [shown(label, on_form, "Form"),
                         shown(label, on_document, DOCUMENT_NAMES[document])]
            asks += [form_key, document]
    if different:
        return check.failed(f"Different from the form: {', '.join(different)}.", evidence,
                            asks=dict.fromkeys(asks))
    if not compared:
        return check.not_run("There is nothing readable to compare.")
    return check.passed(f"All {compared} details that appear on both are the same.")


def check_pan_in_gstin(sub):
    check = Check(7, "GSTIN belongs to this PAN", ASK_REVIEWER)
    if sub.form.get("gst_registered") is False:
        return check.not_needed("The vendor is not registered for GST.")
    gstin = n.clean_code(sub.read("gst_certificate", "gstin"))
    pan = n.clean_code(sub.read("pan_card", "pan"))
    if len(gstin) != 15 or not pan:
        return check.not_run("It needs a readable PAN card and GST certificate.")
    inside = n.pan_in_gstin(gstin)
    evidence = [shown("PAN", pan, "PAN card"),
                shown("PAN inside the GSTIN", inside, "GST certificate")]
    if inside != pan:
        return check.failed("The GST number was issued to a different PAN, so the two documents "
                            "may belong to different businesses.", evidence)
    return check.passed("The PAN inside the GSTIN is the PAN on the card.", evidence)


def check_bank_name(sub):
    check = Check(8, "Bank account belongs to the vendor", ASK_REVIEWER)
    on_cheque = sub.read("cancelled_cheque", "account_name")
    if not on_cheque:
        return check.not_run("It needs a readable cancelled cheque.")
    evidence = [shown("Account name", on_cheque, "Cancelled cheque")]

    if sub.bank_change:
        holder = (sub.trusted or {}).get("legal_name")
        if not holder:
            return check.not_run("The vendor is not on file.")
        evidence.append(shown("Name", holder, "Vendor on file"))
        if n.same(on_cheque, holder, n.clean_name):
            return check.passed("The account is in the vendor's name on file.", evidence)
        return check.failed("The account is not in the vendor's name on file.", evidence)

    if sub.form.get("gst_registered") is False:
        holder = sub.read("pan_card", "name")
        if not holder:
            return check.not_run("It needs a readable PAN card.")
        evidence.append(shown("Name", holder, "PAN card"))
        if n.same(on_cheque, holder, n.clean_name):
            return check.passed("The account is in the name on the PAN card.", evidence)
        return check.failed("The account is not in the name on the PAN card.", evidence)

    legal = sub.read("gst_certificate", "legal_name")
    trade = sub.read("gst_certificate", "trade_name")
    if not legal:
        return check.not_run("It needs a readable GST certificate.")
    evidence += [shown("Legal name", legal, "GST certificate"),
                 shown("Trade name", trade, "GST certificate")]
    if n.same(on_cheque, legal, n.clean_name):
        if trade and not n.same(trade, legal, n.clean_name):
            pan = n.clean_code(sub.read("pan_card", "pan") or sub.form.get("pan"))
            if pan[3:4] == "P":
                return check.passed(
                    f"{legal} is the owner and {trade} is the trade name. The PAN belongs to an "
                    "individual and the GST certificate lists both names, so the account is the "
                    "vendor's own.", evidence, highlight=True)
        return check.passed("The account is in the vendor's legal name.", evidence)
    if n.same(on_cheque, trade, n.clean_name):
        return check.passed("The account is in the vendor's trade name.", evidence)
    return check.failed("The account name is neither the legal name nor the trade name on the "
                        "GST certificate.", evidence)


def _bank(record):
    account = n.clean_code(record.get("account_number"))
    # The same number can exist at two banks, so the bank counts too.
    return (n.clean_code(record.get("ifsc"))[:4], account) if account else None


CONTACT_KINDS = (
    ("Bank account", "account_number", _bank),
    ("Email", "email", lambda r: n.clean_email(r.get("email"))),
    ("Phone", "phone", lambda r: n.clean_phone(r.get("phone"))),
)


def _in_common(form, record, kinds=CONTACT_KINDS):
    """The details that two records share, as a label and the name of the field."""
    return [(label, key) for label, key, pick in kinds
            if pick(form) and pick(form) == pick(record)]


def check_not_shared(sub):
    check = Check(9, "Bank account, email and phone are not shared", ASK_REVIEWER)
    form = sub.form
    pans, _ = pans_and_gstins(sub)
    others = [(vendor, "is already used by", f"Vendor {vendor['vendor_code']}")
              for vendor in sub.active_vendors]
    others += [(case, "was also given by", f"Case {case['case_id']}, still open")
               for case in sub.other_cases if case["status"] != "rejected"]
    shared, evidence = [], []
    for other, verb, source in others:
        if n.clean_code(other["pan"]) in pans:
            continue
        for label, key in _in_common(form, other):
            shared.append(f"{label} {verb} {other['legal_name']}")
            evidence += [shown(label, form[key], "Form"), shown(label, other[key], source)]
    if shared:
        return check.failed(". ".join(shared) + ".", evidence)
    return check.passed("No other vendor uses them, and no vendor that is waiting.")


# ---- 12 and 13: is this still the vendor we trust? ----

def _cleaner(key):
    return n.clean_name if key == "bank_account_name" else n.clean_code


def check_bank_unchanged(sub):
    check = Check(12, "Bank details are the same as before", FREEZE)
    if sub.trusted is None:
        return check.not_needed("This is the first submission.")
    old, new = sub.trusted, sub.form
    changed = [label for key, label in BANK_DETAILS.items()
               if old.get(key) and not n.same(old[key], new.get(key), _cleaner(key))]
    if not changed:
        return check.passed("The bank details have not changed.")
    # A typing mistake that we asked the vendor to fix. The cheque came before the reply, so
    # a stranger who writes later cannot bring in a new account this way.
    cheque = old.get("on_cheque") or {}
    if n.same(old.get("email"), sub.from_email, n.clean_email) and all(
            n.same(cheque.get(key), new.get(key), _cleaner(key))
            for key, label in BANK_DETAILS.items() if label in changed):
        return check.passed(f"The vendor corrected the {' and '.join(changed)} to what the first "
                            "cancelled cheque already showed, from the email address on file. "
                            "This is not a new account.", highlight=True)
    evidence = []
    for key, label in BANK_DETAILS.items():
        if label in changed:
            label = label[0].upper() + label[1:]
            evidence += [shown(f"{label} before", old[key], "On file"),
                         shown(f"{label} now", new.get(key), "This submission")]
    phone = old.get("phone")
    evidence.append(shown("Number to call", phone or "None on file", "On file before the change"))
    if new.get("phone") and not n.same(phone, new["phone"], n.clean_phone):
        evidence.append(shown("Do not call", new["phone"], "It came with this submission"))
    return check.failed(
        f"The bank details changed: {', '.join(changed)}. "
        + (f"Call {phone}, the number given before the change." if phone else
           "No phone number was on file before the change, so nobody can confirm it safely."),
        evidence)


def check_sender(sub):
    check = Check(13, "The reply comes from the email on file", ASK_REVIEWER)
    if sub.trusted is None:
        return check.not_needed("This is the first submission.")
    on_file = sub.trusted.get("email")
    if n.same(on_file, sub.from_email, n.clean_email):
        return check.passed("It comes from the email address on file.")
    if check_bank_unchanged(sub).outcome == FAILED:
        check.action = FREEZE
    return check.failed("This came from a different email address than the one on file.", [
        shown("Email on file", on_file, "On file"),
        shown("Sent from", sub.from_email, "This submission")])


def check_no_instructions(sub):
    check = Check(14, "Nothing sent tries to instruct the app", ASK_REVIEWER)
    typed = {label: sub.form.get(key) for key, label in
             {**FORM_FIELDS, "trade_name": "trade name"}.items()}
    planted = {label: text for label, text in typed.items() if gives_instructions(text)}
    names = [DOCUMENT_NAMES.get(doc.asked_for, doc.asked_for) for doc in sub.documents
             if doc.gives_instructions]
    if names or planted:
        found = ", ".join([*names, *(f"{label} on the form" for label in planted)])
        return check.failed(f"Text aimed at the app, not at a reader, was found here: {found}. "
                            "It was ignored.", [shown(label[0].upper() + label[1:], text, "Form")
                                                for label, text in planted.items()])
    return check.passed("No file and no form field contains text aimed at the app.")


# ---- 10, 11 and 15: do we know this vendor? These run first. ----

def check_not_blocked_or_active(sub):
    check = Check(10, "Vendor is not blocked or already active", REJECT)
    pans, gstins = pans_and_gstins(sub)
    if not pans:
        return check.not_run("There is no PAN to search for.")
    for entry in sub.blocked_list:
        if n.clean_code(entry["pan"]) in pans:
            return check.failed(
                f"This PAN is on the blocked list: {entry['reason']}.",
                [shown("PAN", entry["pan"], "Blocked list"),
                 shown("Name", entry["legal_name"], "Blocked list")])
    if sub.bank_change:
        return check.passed("Not on the blocked list.")
    for vendor in sub.active_vendors:
        if n.clean_code(vendor.get("gstin")) in gstins:
            return check.failed(
                f"This GSTIN is already active as vendor {vendor['vendor_code']}.",
                [shown("GSTIN", vendor["gstin"], f"Vendor {vendor['vendor_code']}"),
                 shown("Name", vendor["legal_name"], f"Vendor {vendor['vendor_code']}")])
    return check.passed("Not on the blocked list, and the GSTIN is not already active.")


def check_pan_not_active(sub):
    check = Check(11, "PAN is not already active", ASK_REVIEWER)
    if sub.bank_change:
        # Decided before the PAN is looked at. Without a vendor on file there is nothing to
        # compare with, and the sender's own details must never take its place.
        if sub.trusted:
            return check.not_needed(f"This is {sub.trusted['legal_name']}, an active vendor.")
        check.action = REJECT
        return check.failed("No active vendor has this PAN and GSTIN, so there is no bank "
                            "account to change.")
    pans, _ = pans_and_gstins(sub)
    if not pans:
        return check.not_run("There is no PAN to search for.")
    for vendor in sub.active_vendors:
        if n.clean_code(vendor["pan"]) in pans:
            code = vendor["vendor_code"]
            return check.failed(
                f"This PAN is already active as vendor {code}, under a different GSTIN or none.",
                [shown("PAN", vendor["pan"], f"Vendor {code}"),
                 shown("GSTIN on file", vendor.get("gstin"), f"Vendor {code}"),
                 shown("GSTIN now", sub.form.get("gstin"), "Form")])
    return check.passed("No active vendor has this PAN.")


def check_not_turned_down(sub):
    """Does anything here come from a case that was stopped before?

    In a case where the bank details were changed, only the new account is suspect. The vendor
    itself may be the victim, so its own PAN, email and phone do not count.
    """
    check = Check(15, "Nothing comes from a rejected or frozen case", ASK_REVIEWER)
    if sub.bank_change:
        return check.not_needed("This is an active vendor. Changed bank details always need a "
                                "phone call.")
    if check_bank_unchanged(sub).outcome == FAILED:
        return check.not_needed("The bank details changed, so a phone call decides.")
    kinds = (("PAN", "pan", lambda r: n.clean_code(r.get("pan"))), *CONTACT_KINDS)
    found, evidence = [], []
    for case in reversed(sub.other_cases):  # The newest first, and three are enough.
        if len(found) == 3:
            break
        if case["status"] not in ("rejected", "frozen") or case["duplicate"]:
            continue
        same = _in_common(sub.form, case, kinds[1:2] if case["bank_changed"] else kinds)
        if not same:
            continue
        found.append(f"{' and '.join(label for label, _ in same)} in case {case['case_id']}, "
                     f"{case['legal_name']}, which {'was rejected' if case['status'] == 'rejected' else 'is frozen'}")
        for label, key in same:
            evidence += [shown(label, sub.form[key], "Form"),
                         shown(label, case[key], f"Case {case['case_id']}, {case['status']}")]
    if found:
        return check.failed(f"We have seen these details before: {'. '.join(found)}.", evidence)
    return check.passed("No rejected or frozen case has the same PAN, bank account, email or "
                        "phone.")


OTHER_CHECKS = (check_complete, check_pan, check_gstin, check_bank_format, check_iso,
                check_form_matches_documents, check_pan_in_gstin, check_bank_name,
                check_not_shared, check_bank_unchanged, check_sender, check_no_instructions)
BANK_CHANGE_CHECKS = (check_complete, check_bank_format, check_form_matches_documents,
                      check_bank_name, check_not_shared, check_bank_unchanged, check_sender,
                      check_no_instructions)


def run_known_vendor_checks(sub):
    """Checks 10, 11 and 15. They need only the form, so they run before any reading."""
    first = check_not_blocked_or_active(sub)
    if first.outcome == FAILED:
        return [first]
    return [first, check_pan_not_active(sub), check_not_turned_down(sub)]


def run_all_checks(sub):
    """Run every check, or stop early if the vendor must be rejected."""
    findings = run_known_vendor_checks(sub)
    if any(f.action == REJECT for f in findings):
        return findings
    checks = BANK_CHANGE_CHECKS if sub.bank_change else OTHER_CHECKS
    return findings + [check(sub) for check in checks]
