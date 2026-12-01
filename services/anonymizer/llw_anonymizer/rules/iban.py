"""IBAN rule: optional space or line break between groups of four; linear scan, no backtracking."""

import re

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules.checksums import IBAN_LENGTHS, iban_is_valid

_START = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}[0-9]{2}")
_STRICT_IT = re.compile(r"IT[0-9]{2}[A-Z][0-9]{10}[0-9A-Z]{12}")

# Boundaries of the Italian IBAN parts: country + check digits | CIN | ABI | CAB | account.
_IT_PARTS = frozenset({4, 5, 10, 15})
_KEYWORD = re.compile(r"iban|conto|c/c|bonifico|coordinate", re.IGNORECASE)
_KEYWORD_WINDOW = 40

SCORE_VALID = 1.0
SCORE_BAD_CHECKSUM = 0.6  # D1 = A, only for the strict Italian structure


def _scan(text: str, start: int, expected: int, components: bool = False) -> int | None:
    """End index of an IBAN of ``expected`` characters starting at ``start``, else ``None``.

    ``components``: Italian and San Marino IBANs may also be written by their parts, check
    digits, CIN, ABI, CAB and account ("IT48 K 99004 83910 000000215560").
    """
    collected = 0
    i = start
    n = len(text)
    while i < n and collected < expected:
        ch = text[i]
        if ch.isascii() and ch.isalnum():
            collected += 1
            i += 1
        elif (
            ch == " "
            and collected > 0
            and (collected % 4 == 0 or (components and collected in _IT_PARTS))
        ):
            i += 1
        # A line break may split the code anywhere (OCR, narrow columns), with an optional
        # hyphen; spaces stay allowed only between groups of four (D13).
        elif collected > 0 and ch == "\n":
            i += 1
        elif collected > 0 and text[i : i + 2] in ("\r\n", "-\n"):
            i += 2
        elif collected > 0 and text[i : i + 3] == "-\r\n":
            i += 3
        else:
            return None
    if collected != expected:
        return None
    if i < n and text[i].isascii() and text[i].isalnum():
        return None
    return i


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _START.finditer(text):
        expected = IBAN_LENGTHS.get(match.group()[:2].upper())
        if expected is None:
            continue
        country = match.group()[:2].upper()
        end = _scan(text, match.start(), expected, components=country in ("IT", "SM"))
        if end is None:
            continue
        candidate = "".join(text[match.start() : end].split())
        candidate = candidate.replace("-", "")
        if iban_is_valid(candidate):
            spans.append(Span(EntityType.IBAN, match.start(), end, SCORE_VALID))
        elif _STRICT_IT.fullmatch(candidate.upper()):
            spans.append(Span(EntityType.IBAN, match.start(), end, SCORE_BAD_CHECKSUM))
        elif _KEYWORD.search(text, max(0, match.start() - _KEYWORD_WINDOW), match.start()):
            # Foreign IBAN with a wrong check (D1 = A): masked only next to a bank keyword.
            spans.append(Span(EntityType.IBAN, match.start(), end, SCORE_BAD_CHECKSUM))
    return spans
