"""Validators for Italian tax codes and IBANs. Pure functions: ``bool`` for any ``str`` input."""

import re

_CF_RE = re.compile(
    r"[A-Z]{6}[0-9LMNPQRSTUV]{2}[ABCDEHLMPRST][0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{3}[A-Z]"
)
_HOMOCODE = {letter: str(digit) for digit, letter in enumerate("LMNPQRSTUV")}
_DIGIT_POSITIONS = (6, 7, 9, 10, 12, 13, 14)
_ODD = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        [
            1,
            0,
            5,
            7,
            9,
            13,
            15,
            17,
            19,
            21,
            2,
            4,
            18,
            20,
            11,
            3,
            6,
            8,
            12,
            14,
            16,
            10,
            22,
            25,
            24,
            23,
        ],
        strict=True,
    )
)

IBAN_LENGTHS = {
    "IT": 27,
    "SM": 27,
    "VA": 22,
    "DE": 22,
    "FR": 27,
    "ES": 24,
    "AT": 20,
    "CH": 21,
    "GB": 22,
    "NL": 18,
    "BE": 16,
}


def _odd(ch: str) -> int:
    return _ODD["ABCDEFGHIJ"[int(ch)]] if ch.isdigit() else _ODD[ch]


def _even(ch: str) -> int:
    return int(ch) if ch.isdigit() else ord(ch) - ord("A")


def cf_is_well_formed(s: str) -> bool:
    """Structure of a codice fiscale (homocode letters allowed), without the check character."""
    if len(s) != 16 or not s.isascii():
        return False
    upper = s.upper()
    if _CF_RE.fullmatch(upper) is None:
        return False
    chars = list(upper)
    for position in _DIGIT_POSITIONS:
        chars[position] = _HOMOCODE.get(chars[position], chars[position])
    day = int("".join(chars[9:11]))
    return 1 <= day <= 31 or 41 <= day <= 71


def cf_check_char(s15: str) -> str:
    """Check character computed on the first 15 characters as they appear (homocode included)."""
    total = 0
    for index, ch in enumerate(s15.upper()):
        total += _odd(ch) if index % 2 == 0 else _even(ch)
    return chr(ord("A") + total % 26)


def cf_is_valid(s: str) -> bool:
    if not cf_is_well_formed(s):
        return False
    upper = s.upper()
    return cf_check_char(upper[:15]) == upper[15]


def piva_is_valid(s: str) -> bool:
    if len(s) != 11 or not s.isascii() or not s.isdigit() or s == "0" * 11:
        return False
    total = 0
    for index, ch in enumerate(reversed(s)):
        digit = int(ch)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def iban_is_valid(s: str) -> bool:
    if len(s) > 60 or not s.isascii():
        return False
    iban = s.replace(" ", "").upper()
    expected = IBAN_LENGTHS.get(iban[:2])
    if expected is None or len(iban) != expected:
        return False
    if not iban[2:4].isdigit() or not iban.isalnum():
        return False
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(ch, 36)) for ch in rearranged)) % 97 == 1
