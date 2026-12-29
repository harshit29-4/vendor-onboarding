"""Formats of Indian business numbers, and how to compare names.

The sample generator has its own copy of the GSTIN check digit, on purpose: if
both used this one, a mistake here would not show up in the tests.
"""

import re

GST_STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan",
    "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh",
    "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh",
    "38": "Ladakh",
}

# The fourth letter of a PAN says what kind of holder it belongs to.
PAN_HOLDER = {
    "Private Limited Company": "C",
    "Public Limited Company": "C",
    "Partnership": "F",
    "Limited Liability Partnership": "F",
    "Sole Proprietorship": "P",
}

_BASE_36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_PAN = re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]")
_GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
_IFSC = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
_ACCOUNT = re.compile(r"[0-9]{9,18}")
_UDYAM = re.compile(r"UDYAM[A-Z]{2}[0-9]{9}")


def clean_code(value) -> str:
    """Remove spaces and hyphens, and use capital letters."""
    return re.sub(r"[\s-]", "", str(value or "")).upper()


def clean_phone(value) -> str:
    """The last ten digits, so +91 and a leading zero do not matter."""
    return re.sub(r"\D", "", str(value or ""))[-10:]


def clean_email(value) -> str:
    return str(value or "").strip().lower()


def clean_name(value) -> str:
    """Make two spellings of the same business name equal."""
    words = re.sub(r"[^A-Z0-9 ]", " ", str(value or "").upper().replace("&", " AND ")).split()
    if words[:2] == ["M", "S"]:
        words = words[2:]
    if len(words) > 2 and words[0] in ("MR", "MRS"):
        words = words[1:]
    short = {"PVT": "PRIVATE", "LTD": "LIMITED", "CO": "COMPANY"}
    name = " ".join(short.get(word, word) for word in words)
    # "(P) Ltd" and "LLP" are the short forms of these legal endings.
    name = re.sub(r"\bP LIMITED$", "PRIVATE LIMITED", name)
    return re.sub(r"\bLIMITED LIABILITY PARTNERSHIP$", "LLP", name)


def same(first, second, clean) -> bool:
    """Compare two values after cleaning. Two empty values are never the same."""
    first, second = clean(first), clean(second)
    return bool(first) and first == second


def is_pan(value: str) -> bool:
    return bool(_PAN.fullmatch(value))


def is_ifsc(value: str) -> bool:
    return bool(_IFSC.fullmatch(value))


def is_account_number(value: str) -> bool:
    return bool(_ACCOUNT.fullmatch(value))


def is_gstin(value: str) -> bool:
    return bool(_GSTIN.fullmatch(value))


def is_udyam(value: str) -> bool:
    return bool(_UDYAM.fullmatch(clean_code(value)))


def is_phone(value) -> bool:
    """A full Indian number: ten digits, with or without +91 or a leading zero."""
    return bool(re.fullmatch(r"(0|91|091)?[1-9][0-9]{9}", re.sub(r"[^0-9]", "", str(value or ""))))


def gstin_check_digit(value: str) -> str:
    """The 15th character that the first 14 lead to."""
    total = 0
    for index, character in enumerate(value[:14]):
        quotient, remainder = divmod(_BASE_36.index(character) * (index % 2 + 1), 36)
        total += quotient + remainder
    return _BASE_36[-total % 36]


def pan_in_gstin(gstin: str) -> str:
    return gstin[2:12]
