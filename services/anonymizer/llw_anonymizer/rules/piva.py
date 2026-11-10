"""Partita IVA rule (also the numeric codice fiscale of companies)."""

import re

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules.checksums import piva_is_valid

_CANDIDATE = re.compile(r"(?<![A-Za-z0-9])[0-9]{11}(?![A-Za-z0-9])")
_KEYWORD = re.compile(r"p\.?\s?iva|partita\s+iva|p\.\s?i\.|codice\s+fiscale", re.IGNORECASE)
_WINDOW = 20

SCORE_VALID = 1.0
SCORE_KEYWORD = 0.9


def _has_keyword(text: str, start: int) -> bool:
    return _KEYWORD.search(text, max(0, start - _WINDOW), start) is not None


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _CANDIDATE.finditer(text):
        if piva_is_valid(match.group()):
            spans.append(Span(EntityType.PIVA, match.start(), match.end(), SCORE_VALID))
        elif _has_keyword(text, match.start()):
            # D1: a wrong checksum is masked only when a keyword says it is a tax number.
            spans.append(Span(EntityType.PIVA, match.start(), match.end(), SCORE_KEYWORD))
    return spans
