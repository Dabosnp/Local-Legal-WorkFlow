"""Italian vehicle plates."""

import re

from llw_anonymizer.entities import EntityType, Span

# Current car format: letters I, O, Q, U are never used (D4).
_L = "[A-HJ-NPR-TV-Za-hj-npr-tv-z]"
_STANDARD = re.compile(rf"(?<![A-Za-z0-9]){_L}{{2}}[ ]?[0-9]{{3}}[ ]?{_L}{{2}}(?![A-Za-z0-9])")
# Other formats (motorcycles, mopeds, old provincial plates): only next to a keyword.
_OTHER = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]{2}[ ]?(?:[0-9]{5,6}|[0-9]{3}[ ]?[A-Za-z]{2})(?![A-Za-z0-9])"
)
_KEYWORD = re.compile(r"(?<![A-Za-z])(?:targa|targato|targata|tg\.)\s*$", re.IGNORECASE)
_WINDOW = 20

SCORE_STANDARD = 1.0
SCORE_KEYWORD = 0.9


def find(text: str) -> list[Span]:
    spans = [
        Span(EntityType.TARGA, m.start(), m.end(), SCORE_STANDARD) for m in _STANDARD.finditer(text)
    ]
    for match in _OTHER.finditer(text):
        window = text[max(0, match.start() - _WINDOW) : match.start()]
        if _KEYWORD.search(window):
            spans.append(Span(EntityType.TARGA, match.start(), match.end(), SCORE_KEYWORD))
    return spans
