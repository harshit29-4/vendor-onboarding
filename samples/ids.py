"""Helpers for made-up Indian business numbers."""

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

STATE_CODES = {
    "Delhi": "07",
    "Gujarat": "24",
    "Maharashtra": "27",
    "Karnataka": "29",
    "Tamil Nadu": "33",
    "Telangana": "36",
}


def gstin_check_digit(first_14: str) -> str:
    """Return the 15th character of a GSTIN from its first 14."""
    total = 0
    for position, char in enumerate(first_14):
        product = ALPHABET.index(char) * (1 if position % 2 == 0 else 2)
        total += product // 36 + product % 36
    return ALPHABET[(36 - total % 36) % 36]


def make_gstin(state: str, pan: str) -> str:
    first_14 = f"{STATE_CODES[state]}{pan}1Z"
    return first_14 + gstin_check_digit(first_14)
