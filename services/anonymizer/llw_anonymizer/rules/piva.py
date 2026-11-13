"""Partita IVA rule (also the numeric codice fiscale of companies)."""

import re

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules.checksums import piva_is_valid
from llw_anonymizer.rules.tables import column_header

# Eleven digits. A letter right before is accepted only for the "IT" country prefix
# ("VAT IT81690240502") or a keyword glued to the number ("P.IVA78000080875"): see _prefix_ok.
_CANDIDATE = re.compile(r"(?<![0-9])[0-9]{11}(?![A-Za-z0-9])")
# Digits in groups split by single spaces or by a line break (with an optional hyphen):
# "870 6134 0730", "724999\n80620", "2913204-\n0345". Exactly 11 digits are checked in code.
_GROUPED = re.compile(r"(?<![0-9A-Za-z+])[0-9]{2,8}(?:(?: |-?\n)[0-9]{1,8}){1,4}(?![0-9A-Za-z])")
_DIGITS = re.compile(r"[0-9]+")
_KEYWORD = re.compile(
    r"p\.?\s?iva|partita\s+i\.?\s?v\.?\s?a|p\.\s?i\.|i\.\s?v\.\s?a\.|codice\s+fiscale"
    r"|(?<![A-Za-z])vat(?![A-Za-z])",
    re.IGNORECASE,
)
_GLUED = re.compile(r"(?:(?<![A-Za-z])IT|IVA)$", re.IGNORECASE)
_WINDOW = 20

SCORE_VALID = 1.0
SCORE_KEYWORD = 0.9
SCORE_GROUPED = 0.9


def _has_keyword(text: str, start: int) -> bool:
    if _KEYWORD.search(text, max(0, start - _WINDOW), start) is not None:
        return True
    header = column_header(text, start)
    return header is not None and _KEYWORD.search(header) is not None


def _prefix_ok(text: str, start: int) -> bool:
    if start == 0 or not text[start - 1].isalpha():
        return True
    return _GLUED.search(text, max(0, start - 4), start) is not None


def _grouped(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _GROUPED.finditer(text):
        # The first groups that add up to exactly 11 digits (a following line may start with
        # digits: "820 623 807 02\n10) ...").
        digits = ""
        end = match.start()
        for group in _DIGITS.finditer(match.group()):
            digits += group.group()
            end = match.start() + group.end()
            if len(digits) >= 11:
                break
        if len(digits) != 11 or end == match.start() + len(digits) or not piva_is_valid(digits):
            continue
        value = text[match.start() : end]
        keyword = _has_keyword(text, match.start())
        # Without a keyword only on one line and not shaped like a phone number (0..., 3...).
        if not keyword and ("\n" in value or digits[0] in "03"):
            continue
        spans.append(Span(EntityType.PIVA, match.start(), end, SCORE_GROUPED))
    return spans


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _CANDIDATE.finditer(text):
        if not _prefix_ok(text, match.start()):
            continue
        if piva_is_valid(match.group()):
            spans.append(Span(EntityType.PIVA, match.start(), match.end(), SCORE_VALID))
        elif _has_keyword(text, match.start()):
            # D1: a wrong checksum is masked only when a keyword says it is a tax number.
            spans.append(Span(EntityType.PIVA, match.start(), match.end(), SCORE_KEYWORD))
    spans.extend(_grouped(text))
    return spans
