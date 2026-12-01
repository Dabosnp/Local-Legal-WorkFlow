"""Birth dates (D2 = A): a valid date is masked only when the context says it is a birth date."""

import re
from datetime import date

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules.tables import column_header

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
# Months in the other languages of the studio's documents (English, French, German): "22 March
# 1966", "22 mars 1966", "22. März 1966". Same numbers as the Italian names.
_FOREIGN_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11,
    "décembre": 12, "decembre": 12,
    "januar": 1, "februar": 2, "märz": 3, "marz": 3, "juni": 6, "juli": 7, "oktober": 10,
    "dezember": 12,
}  # fmt: skip
_ALL_MONTHS = {**_MONTHS, **_FOREIGN_MONTHS}
_MONTH_NAMES = (
    "|".join(sorted(_ALL_MONTHS, key=len, reverse=True))
    + "|gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic"
)
_ABBREVIATIONS = {name[:3]: number for name, number in _MONTHS.items()}

_NUMERIC = re.compile(
    r"(?<![0-9/.-])(?P<d>[0-9]{1,2})(?P<sep>[/.-])(?P<m>[0-9]{1,2})(?P=sep)"
    r"(?P<y>[0-9]{4}|[0-9]{2})(?![0-9])"
)
# "12 (dodici) maggio 1968": the day may be repeated in words between parentheses (deeds).
_TEXTUAL = re.compile(
    rf"(?<![0-9])(?P<d>[0-9]{{1,2}})\s?[°º.]?(?:\s+\([A-Za-zà-ù]{{3,20}}\))?\s+"
    rf"(?P<m>{_MONTH_NAMES})\.?\s+(?P<y>[0-9]{{4}})(?![0-9])",
    re.IGNORECASE,
)
_CONTEXT = re.compile(
    r"(?<![A-Za-z])nat[oai](?![A-Za-z])|data\s+di\s+nascita|(?<![A-Za-z])d\.\s?n\."
    r"|(?<![A-Za-z])n\.\s?(?:a\s+[A-Za-z]+(?:\s+[A-Za-z]+){0,3}\s+)?il\s*$"
    r"|(?<![A-Za-z])born(?![A-Za-z])|(?<![A-Za-z])compleanno(?![A-Za-z])"
    r"|(?<![A-Za-z])geboren(?![A-Za-z])|(?<![A-Za-z])geb\.|(?<![A-Za-z])né[e]?(?![A-Za-z])"
    r"|(?<![A-Za-z])nacid[oa](?![A-Za-z])",
    re.IGNORECASE,
)
# A sentence boundary hides the context that comes before it: a newline, a semicolon, or a
# period followed by a capital letter, unless the period ends an abbreviation (S. Giovanni).
# A hyphen before the newline is a word split across two lines (OCR), not a boundary.
_BOUNDARY = re.compile(r"[.]\s+(?=[A-Z])|;|(?<!-)\n")
_ABBREVIATIONS_BEFORE_PERIOD = frozenset(
    {"prov", "sig", "ra", "ssa", "dott", "avv", "ing", "geom", "loc", "fraz", "ss", "cav", "prof"}
    # Three-letter abbreviations of place names (plan 006, D13): Monte, Santa, Santo, Borgo.
    | {"mte", "sta", "sto", "bgo"}
)
# "(n. 12/03/1975)", "Rossi, n. 2.4.1972": "n." right before a date means "nato/a", unless a
# document word says that it is a number label ("fattura n.", "prot. n.").
_BORN_ABBREVIATION = re.compile(r"(?<![A-Za-z.])n\.\s?$")
_DOCUMENT_NUMBER = re.compile(
    r"(?<![A-Za-z])(?:fattur\w*|prot\w*|pratic\w*|verbal\w*|sentenz\w*|decret\w*|ordinanz\w*"
    r"|art|atto|contratto|repertorio|raccolta|doc\w*|ricevut\w*|ordine)\.?\s+n\.\s?$",
    re.IGNORECASE,
)
# Header cell of a table column with birth dates ("Data di nascita", "data_nascita", "Nato il").
_BIRTH_HEADER = re.compile(r"nat[oai]|nascita|d\.\s?n\.|born|birth", re.IGNORECASE)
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
    if _CONTEXT.search(window, cut) is not None:
        return True
    if _BORN_ABBREVIATION.search(window) and not _DOCUMENT_NUMBER.search(window):
        return True
    header = column_header(text, start)
    return header is not None and _BIRTH_HEADER.search(header) is not None


def _month_number(name: str) -> int:
    lowered = name.lower()
    return _ALL_MONTHS.get(lowered) or _ABBREVIATIONS[lowered[:3]]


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
