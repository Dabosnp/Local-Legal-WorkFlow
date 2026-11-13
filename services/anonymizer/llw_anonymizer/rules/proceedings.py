"""Case numbers (R.G. and similar). Only the number and the year are masked, not the register."""

import re

from llw_anonymizer.entities import EntityType, Span

_NUMBER = re.compile(r"(?<![A-Za-z0-9/])[0-9]{1,6}/(?:[0-9]{4}|[0-9]{2})(?![0-9/])")

# Register abbreviations (D3), longest alternatives first.
_REGISTER = (
    r"(?:R\.?\s?G\.?\s?N\.?\s?R\.?|R\.?\s?G\.?\s?(?:A\.?\s?C|E|L)\.?|N\.?\s?R\.?\s?G\.?"
    r"|R\.?\s?G\.?(?:\s?G\.?\s?[IU]\.?\s?P\.?)?|Reg\.?\s?Gen\.?|ruolo\s+generale"
    r"|p\.\s?p\.?|proc(?:edimento)?\.?(?:\s?pen(?:ale|\.)?)?|D\.\s?I\.?"
    r"|decreto\s+ingiuntivo)"
)
# "R.G. n. 1234/2025 e n. 1235/2025": a number chained to an accepted one by "e" or a comma.
_CHAINED = re.compile(
    r"([0-9]{1,6}/(?:[0-9]{4}|[0-9]{2}))\s*(?:,|e|ed)\s*(?:nn?\.?\s*)?$", re.IGNORECASE
)
_NUMBER_LABEL = r"(?:\s*(?:n\.?|nr\.?|n°|numero))?\s*"
_BEFORE = re.compile(rf"(?<![A-Za-z]){_REGISTER}{_NUMBER_LABEL}$", re.IGNORECASE)
# "1234/2025 R.G." and "numero 1234/2025 del ruolo generale" (plan 006, D13).
_AFTER = re.compile(rf"\s*(?:del\s+)?{_REGISTER}(?![A-Za-z])", re.IGNORECASE)
# Citations and legal references that must never be masked (D3).
_EXCLUDED = re.compile(
    r"(?<![A-Za-z.])(?:Cass\.?|Cons\.?\s?Stato|Corte\s+cost\.?|C\.?\s?App\.?|L\.|D\.?\s?Lgs\.?"
    r"|D\.?L\.|D\.?P\.?R\.?|Reg\.\s?\(UE\)|Dir\.|art\.|artt\.|sent\.)",
    re.IGNORECASE,
)
_BEFORE_WINDOW = 40
_AFTER_WINDOW = 24

SCORE = 0.9


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    accepted: set[int] = set()
    for match in _NUMBER.finditer(text):
        window_start = max(0, match.start() - _BEFORE_WINDOW)
        before = text[window_start : match.start()]
        after = text[match.end() : match.end() + _AFTER_WINDOW]
        adjacent_before = _BEFORE.search(before) is not None
        adjacent_after = _AFTER.match(after) is not None
        chained = _CHAINED.search(before)
        if chained is not None and window_start + chained.start(1) in accepted:
            adjacent_before = True
        if not (adjacent_before or adjacent_after):
            continue
        if not adjacent_before and _EXCLUDED.search(before) is not None:
            continue
        accepted.add(match.start())
        spans.append(Span(EntityType.RG, match.start(), match.end(), SCORE))
    return spans
