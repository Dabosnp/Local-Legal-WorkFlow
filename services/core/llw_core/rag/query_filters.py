"""Client and case filters written in the message (plan 009, step 8; F-47, D6, ADR 005).

Syntax: ``[cliente=...]`` and ``[fascicolo=...]`` anywhere in the message. The values are
matched later by case-insensitive substring inside the pre-filtered query (``rag/index.py`` makes
``%``, ``_`` and quotes harmless). Warnings are fixed Italian texts: neither the values nor the
question ever reach a log or a warning (INV-5).
"""

import re
from dataclasses import dataclass, field

WARNING_UNKNOWN_FILTER = (
    "Filtro non riconosciuto: sono ammessi solo [cliente=...] e [fascicolo=...]."
)
WARNING_BAD_VALUE = "Valore del filtro non valido (vuoto, troppo lungo o con caratteri di controllo): filtro ignorato."  # noqa: E501
EMPTY_QUESTION_MESSAGE = "Scrivere una domanda oltre ai filtri."
MAX_VALUE_CHARS = 200
KNOWN = ("cliente", "fascicolo")

_FILTER = re.compile(r"\[\s*([A-Za-z]+)\s*=([^\]]*)\]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_DROPPED = re.compile(r"[\x00-\x1f\x7f\\]")  # what the index removes from a value


@dataclass(frozen=True)
class ParsedQuestion:
    question: str
    filters: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def parse_question(text: str) -> ParsedQuestion:
    filters: dict[str, str] = {}
    warnings: list[str] = []

    def take(match: re.Match[str]) -> str:
        name = match.group(1).lower()
        if name not in KNOWN:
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
        filters[name] = value
        return " "

    remaining = _FILTER.sub(take, text)
    return ParsedQuestion(re.sub(r"\s+", " ", remaining).strip(), filters, warnings)
