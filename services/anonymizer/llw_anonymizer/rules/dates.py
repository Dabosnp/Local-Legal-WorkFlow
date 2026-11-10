"""Birth dates (D2 = A): a valid date is masked only when the context says it is a birth date."""

import re
from datetime import date

from llw_anonymizer.entities import EntityType, Span

_MONTHS = {
    "gennaio": 1,
    "febbraio": 2,
    "marzo": 3,
    "aprile": 4,
    "maggio": 5,
    "giugno": 6,
    "luglio": 7,
    "agosto": 8,
    "settembre": 9,
    "ottobre": 10,
    "novembre": 11,
    "dicembre": 12,
}
_MONTH_NAMES = "|".join(_MONTHS) + "|gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic"
_ABBREVIATIONS = {name[:3]: number for name, number in _MONTHS.items()}

_NUMERIC = re.compile(
    r"(?<![0-9/.-])(?P<d>[0-9]{1,2})(?P<sep>[/.-])(?P<m>[0-9]{1,2})(?P=sep)"
    r"(?P<y>[0-9]{4}|[0-9]{2})(?![0-9])"
)
_TEXTUAL = re.compile(
    rf"(?<![0-9])(?P<d>[0-9]{{1,2}})\s?[°º]?\s+(?P<m>{_MONTH_NAMES})\.?\s+(?P<y>[0-9]{{4}})(?![0-9])",
    re.IGNORECASE,
)
_CONTEXT = re.compile(
    r"(?<![A-Za-z])nat[oai](?![A-Za-z])|data\s+di\s+nascita|(?<![A-Za-z])d\.\s?n\."
    r"|(?<![A-Za-z])n\.\s?(?:a\s+[A-Za-z]+(?:\s+[A-Za-z]+){0,3}\s+)?il\s*$",
    re.IGNORECASE,
)
# A sentence boundary hides the context that comes before it: a newline, a semicolon, or a
# period followed by a capital letter, unless the period ends an abbreviation (S. Giovanni).
_BOUNDARY = re.compile(r"[.]\s+(?=[A-Z])|;|\n")
_ABBREVIATIONS_BEFORE_PERIOD = frozenset(
    {"prov", "sig", "ra", "ssa", "dott", "avv", "ing", "geom", "loc", "fraz", "ss", "cav", "prof"}
)
_LAST_WORD = re.compile(r"[A-Za-z]+$")
_WINDOW = 60

SCORE = 1.0


def _valid(day: str, month: int, year: str) -> bool:
    y = int(year)
    if len(year) == 2:
        y += 2000 if y < 70 else 1900
    try:
        date(y, month, int(day))
    except ValueError:
        return False
    return True


def _is_abbreviation_period(window: str, period_index: int) -> bool:
    word = _LAST_WORD.search(window, 0, period_index)
    if word is None:
        return False
    token = word.group().lower()
    return len(token) <= 2 or token in _ABBREVIATIONS_BEFORE_PERIOD


def _has_birth_context(text: str, start: int) -> bool:
    window = text[max(0, start - _WINDOW) : start]
    cut = 0
    for boundary in _BOUNDARY.finditer(window):
        if boundary.group()[0] == "." and _is_abbreviation_period(window, boundary.start()):
            continue
        cut = boundary.end()
    return _CONTEXT.search(window, cut) is not None


def _month_number(name: str) -> int:
    lowered = name.lower()
    return _MONTHS.get(lowered) or _ABBREVIATIONS[lowered[:3]]


def to_iso(value: str) -> str | None:
    """Normalize a recognized date expression to ``yyyy-mm-dd`` (``None`` if not parseable)."""
    for pattern in (_NUMERIC, _TEXTUAL):
        match = pattern.fullmatch(value.strip())
        if match is None:
            continue
        month = int(match["m"]) if pattern is _NUMERIC else _month_number(match["m"])
        year = int(match["y"])
        if len(match["y"]) == 2:
            year += 2000 if year < 70 else 1900
        try:
            return date(year, month, int(match["d"])).isoformat()
        except ValueError:
            return None
    return None


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _NUMERIC.finditer(text):
        if _valid(match["d"], int(match["m"]), match["y"]) and _has_birth_context(
            text, match.start()
        ):
            spans.append(Span(EntityType.DATA_NASCITA, match.start(), match.end(), SCORE))
    for match in _TEXTUAL.finditer(text):
        if _valid(match["d"], _month_number(match["m"]), match["y"]) and _has_birth_context(
            text, match.start()
        ):
            spans.append(Span(EntityType.DATA_NASCITA, match.start(), match.end(), SCORE))
    return spans
