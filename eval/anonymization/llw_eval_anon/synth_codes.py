"""Independent computation of synthetic tax codes and IBANs (no dependency on the rules).

The generator must not import ``llw_anonymizer``: an error shared by rules and generator would
go unnoticed. Both sides share only hand-computed test vectors (see the tests).
"""

from __future__ import annotations

_VOWELS = "AEIOU"
_MONTH_LETTERS = "ABCDEHLMPRST"
_HOMOCODE_DIGITS = "LMNPQRSTUV"
# Positions (0-based) of the digits that homocode replaces, from right to left.
_HOMOCODE_POSITIONS = (14, 13, 12, 10, 9, 7, 6)

# Value of the characters in odd positions (1st, 3rd, ...): A-Z, with 0-9 behaving as A-J.
_ODD_VALUES = (
    1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 2, 4, 18, 20, 11, 3, 6, 8, 12, 14, 16, 10, 22, 25, 24, 23,
)  # fmt: skip

PIVA_OFFICES = (1, 2, 3, 10, 25, 50, 75, 99, 100, 120, 121, 888, 999)


def _odd_value(ch: str) -> int:
    return _ODD_VALUES[int(ch)] if ch.isdigit() else _ODD_VALUES[ord(ch) - 65]


def _even_value(ch: str) -> int:
    return int(ch) if ch.isdigit() else ord(ch) - 65


def _alnum_check_letter(chars: str) -> str:
    total = 0
    for index, ch in enumerate(chars):
        total += _odd_value(ch) if index % 2 == 0 else _even_value(ch)
    return chr(65 + total % 26)


def cf_check_char(first15: str) -> str:
    """Check character of an Italian codice fiscale (first 15 characters, uppercase)."""
    return _alnum_check_letter(first15)


def _surname_code(surname: str) -> str:
    letters = [c for c in surname.upper() if c.isalpha()]
    consonants = [c for c in letters if c not in _VOWELS]
    vowels = [c for c in letters if c in _VOWELS]
    return "".join(consonants + vowels + ["X", "X", "X"])[:3]


def _name_code(name: str) -> str:
    letters = [c for c in name.upper() if c.isalpha()]
    consonants = [c for c in letters if c not in _VOWELS]
    vowels = [c for c in letters if c in _VOWELS]
    if len(consonants) >= 4:
        consonants = [consonants[0], consonants[2], consonants[3]]
    return "".join(consonants + vowels + ["X", "X", "X"])[:3]


def codice_fiscale(
    surname: str,
    name: str,
    year: int,
    month: int,
    day: int,
    female: bool,
    cadastral: str,
    homocode_level: int = 0,
) -> str:
    """Build a codice fiscale; ``homocode_level`` replaces that many digits from the right."""
    body = (
        _surname_code(surname)
        + _name_code(name)
        + f"{year % 100:02d}"
        + _MONTH_LETTERS[month - 1]
        + f"{day + (40 if female else 0):02d}"
        + cadastral
    )
    chars = list(body)
    for position in _HOMOCODE_POSITIONS[:homocode_level]:
        chars[position] = _HOMOCODE_DIGITS[int(chars[position])]
    first15 = "".join(chars)
    return first15 + cf_check_char(first15)


def cf_from_body(first15: str, homocode_level: int = 0) -> str:
    """Complete a 15-character body (optionally applying homocode) with its check character."""
    chars = list(first15)
    for position in _HOMOCODE_POSITIONS[:homocode_level]:
        chars[position] = _HOMOCODE_DIGITS[int(chars[position])]
    body = "".join(chars)
    return body + cf_check_char(body)


def piva_check_digit(first10: str) -> str:
    """Check digit of an Italian partita IVA (Luhn variant, first 10 digits)."""
    total = 0
    for index, ch in enumerate(first10):
        digit = int(ch)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return str((10 - total % 10) % 10)


def partita_iva(serial: int, office: int) -> str:
    """Build a partita IVA from a 7-digit serial number and a 3-digit office code."""
    first10 = f"{serial:07d}{office:03d}"
    return first10 + piva_check_digit(first10)


def _iban_numeric(text: str) -> int:
    return int("".join(str(int(c, 36)) for c in text))


def iban_check_digits(country: str, bban: str) -> str:
    return f"{98 - _iban_numeric(bban + country + '00') % 97:02d}"


def iban_it(abi: str, cab: str, account: str) -> str:
    """Build an Italian IBAN (27 characters) with CIN and ISO 7064 mod 97-10 check digits."""
    cin = _alnum_check_letter(abi + cab + account)
    bban = cin + abi + cab + account
    return "IT" + iban_check_digits("IT", bban) + bban


def corrupt_cf(cf: str) -> str:
    """Same structure, wrong check character."""
    last = chr((ord(cf[-1].upper()) - 65 + 1) % 26 + 65)
    return cf[:-1] + last


def corrupt_piva(piva: str) -> str:
    return piva[:-1] + str((int(piva[-1]) + 1) % 10)


def corrupt_iban(iban: str) -> str:
    """Change the last digit, keeping the old check digits (the IBAN must end in a digit)."""
    assert iban[-1].isdigit()
    return iban[:-1] + str((int(iban[-1]) + 1) % 10)


def group4(iban: str) -> str:
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
