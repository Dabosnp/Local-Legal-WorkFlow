"""Italian vehicle plates."""

import re

from llw_anonymizer.entities import EntityType, Span

# Current car format: letters I, O, Q, U are never used (D4).
_L = "[A-HJ-NPR-TV-Za-hj-npr-tv-z]"
_STANDARD = re.compile(rf"(?<![A-Za-z0-9]){_L}{{2}}[ ]?[0-9]{{3}}[ ]?{_L}{{2}}(?![A-Za-z0-9])")
# "AB-123-CD" (plan 006, D13); never inside a longer dashed code such as "BX-456-KT-9".
_DASHED = re.compile(rf"(?<![-A-Za-z0-9]){_L}{{2}}-[0-9]{{3}}-{_L}{{2}}(?![-A-Za-z0-9])")
# Other formats (motorcycles, mopeds, old provincial plates): only next to a keyword.
_OTHER = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]{2}[ ]?(?:[0-9]{5,6}|[0-9]{3}[ ]?[A-Za-z]{2})(?![A-Za-z0-9])"
)
_KEYWORD = re.compile(r"(?<![A-Za-z])(?:targa|targato|targata|tg\.)\s*$", re.IGNORECASE)
_WINDOW = 20
# Common words and units: a lowercase or spaced candidate containing one of them as a letter
# pair ("da 101 al", "da 100 km") is prose, not a plate. A keyword nearby overrides this.
_COMMON_PAIRS = frozenset(
    {"da", "al", "ad", "di", "in", "il", "un", "lo", "la", "le", "ma", "se", "su", "ed", "ex"}
    | {"km", "kg", "ml", "cm", "mm", "mq", "mc", "hl", "dl", "mg", "nr", "pp", "pg"}
)

SCORE_STANDARD = 1.0
SCORE_KEYWORD = 0.9


def _looks_like_prose(candidate: str) -> bool:
    if candidate.isupper() and " " not in candidate:
        return False
    letters = [c for c in candidate if c.isalpha()]
    pairs = ("".join(letters[:2]).lower(), "".join(letters[2:]).lower())
    return any(pair in _COMMON_PAIRS for pair in pairs)


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for m in _STANDARD.finditer(text):
        window = text[max(0, m.start() - _WINDOW) : m.start()]
        if _looks_like_prose(m.group()) and not _KEYWORD.search(window):
            continue
        spans.append(Span(EntityType.TARGA, m.start(), m.end(), SCORE_STANDARD))
    for m in _DASHED.finditer(text):
        spans.append(Span(EntityType.TARGA, m.start(), m.end(), SCORE_STANDARD))
    for match in _OTHER.finditer(text):
        window = text[max(0, match.start() - _WINDOW) : match.start()]
        if _KEYWORD.search(window):
            spans.append(Span(EntityType.TARGA, match.start(), match.end(), SCORE_KEYWORD))
    return spans
