"""Codice fiscale rule."""

import re

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules.checksums import cf_is_valid, cf_is_well_formed

_HC = "0-9LMNPQRSTUVlmnpqrstuv"
_CANDIDATE = re.compile(
    rf"(?<![A-Za-z0-9])[A-Za-z]{{6}}[{_HC}]{{2}}[A-Za-z][{_HC}]{{2}}[A-Za-z][{_HC}]{{3}}[A-Za-z]"
    r"(?![A-Za-z0-9])"
)

SCORE_VALID = 1.0
SCORE_BAD_CHECKSUM = 0.6  # D1 = A: masked anyway, a typo still identifies the person


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _CANDIDATE.finditer(text):
        candidate = match.group()
        if not cf_is_well_formed(candidate):
            continue
        score = SCORE_VALID if cf_is_valid(candidate) else SCORE_BAD_CHECKSUM
        spans.append(Span(EntityType.CF, match.start(), match.end(), score))
    return spans
