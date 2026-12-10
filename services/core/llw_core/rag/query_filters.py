"""Client, case and practice filters written in the message (plan 009 step 8, plan 010 step 3).

Syntax: ``[cliente=...]``, ``[fascicolo=...]`` and ``[pratica=...]`` anywhere in the message. The
first two are matched later by case-insensitive substring inside the pre-filtered query
(``rag/index.py`` makes ``%``, ``_`` and quotes harmless); the practice value is matched against
the folder names by ``rag/practice.py``. ``[pratica=tutte]`` and the phrase "tutto l'archivio"
reset the practice (D2). Warnings are fixed Italian texts: neither the values nor the question
ever reach a log or a warning (INV-5).
"""

import re
from dataclasses import dataclass, field

WARNING_UNKNOWN_FILTER = (
    "Filtro non riconosciuto: sono ammessi solo [cliente=...], [fascicolo=...] e [pratica=...]."
)
WARNING_BAD_VALUE = "Valore del filtro non valido (vuoto, troppo lungo o con caratteri di controllo): filtro ignorato."  # noqa: E501
EMPTY_QUESTION_MESSAGE = "Scrivere una domanda oltre ai filtri."
MAX_VALUE_CHARS = 200
KNOWN = ("cliente", "fascicolo")
PRACTICE_KEY = "pratica"
_RESET_VALUES = frozenset({"tutte", "tutto", "tutti"})

_FILTER = re.compile(r"\[\s*([A-Za-z]+)\s*=([^\]]*)\]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_DROPPED = re.compile(r"[\x00-\x1f\x7f\\]")  # what the index removes from a value
# "tutto l'archivio" with a straight, typographic or no apostrophe.
RESET_PHRASE = re.compile(r"\btutto\s+l\s*['\u2019\u2018`\u00b4]?\s*archivio\b", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedQuestion:
    question: str
    filters: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    practice: str | None = field(default=None, repr=False)
    reset: bool = False


def parse_question(text: str) -> ParsedQuestion:
    filters: dict[str, str] = {}
    warnings: list[str] = []
    practice: list[str | None] = [None]
    reset = [False]

    def take(match: re.Match[str]) -> str:
        name = match.group(1).lower()
        if name not in KNOWN and name != PRACTICE_KEY:
            if WARNING_UNKNOWN_FILTER not in warnings:
                warnings.append(WARNING_UNKNOWN_FILTER)
            return match.group(0)  # not ours: it stays in the question
        raw = match.group(2)
        value = raw.strip()
        cleaned = _DROPPED.sub("", value).strip()
        # A value that is empty once cleaned (`[cliente=\]`) would match everything: refused.
        if not cleaned or len(value) > MAX_VALUE_CHARS or _CONTROL.search(raw):
            if WARNING_BAD_VALUE not in warnings:
                warnings.append(WARNING_BAD_VALUE)
            return " "
        if name == PRACTICE_KEY:
            if cleaned.lower() in _RESET_VALUES:
                reset[0], practice[0] = True, None
            else:
                practice[0], reset[0] = cleaned, False
            return " "
        filters[name] = value
        return " "

    remaining = _FILTER.sub(take, text)
    if RESET_PHRASE.search(remaining):
        reset[0], practice[0] = True, None
        remaining = RESET_PHRASE.sub(" ", remaining)
    return ParsedQuestion(
        re.sub(r"\s+", " ", remaining).strip(), filters, warnings, practice[0], reset[0]
    )
