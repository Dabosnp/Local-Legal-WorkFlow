"""Stable pseudonymization inside a single text (F-14 limited to one text).

No logging, no printing, no content in exception messages (INV-4, INV-5).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.models import MappingEntry
from llw_anonymizer.names import address_key, company_key, person_key
from llw_anonymizer.rules.dates import to_iso

_TOKEN = re.compile(r"\[(" + "|".join(t.value for t in EntityType) + r")_([0-9]{1,9})\]")
# Fixed pivot, so the result never depends on the day the code runs.
_YEAR_PIVOT = 70


class PseudonymizationError(Exception):
    """Inconsistent input. Never carries a message or a cause."""


@dataclass(frozen=True, repr=False)
class PseudonymizationResult:
    text: str = field(repr=False)
    spans: tuple[Span, ...]
    pseudonyms: tuple[str, ...] = field(repr=False)
    mapping: tuple[MappingEntry, ...] = field(repr=False)

    def __repr__(self) -> str:
        return f"PseudonymizationResult(spans={len(self.spans)}, mapping={len(self.mapping)})"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return format(repr(self), spec)


def _strip_phone_prefix(value: str) -> str:
    stripped = value.strip()
    return re.sub(r"^(?:\(\+39\)|\+39|00\s?39)", "", stripped)


def _normalize_case_number(value: str) -> str:
    number, _, year = value.partition("/")
    if len(year) == 2 and year.isdigit():
        year = ("20" if int(year) < _YEAR_PIVOT else "19") + year
    return f"{number.strip().lstrip('0') or '0'}/{year.strip()}"


def normalize(type_: EntityType, value: str) -> str:
    """Canonical form of a value: two spellings of the same thing give the same string."""
    if type_ in (EntityType.CF, EntityType.IBAN, EntityType.TARGA):
        return re.sub(r"[\s-]", "", value).upper()
    if type_ is EntityType.PIVA:
        return re.sub(r"[^0-9]", "", value)
    if type_ is EntityType.EMAIL:
        return value.strip().lower()
    if type_ is EntityType.TELEFONO:
        return re.sub(r"[^0-9]", "", _strip_phone_prefix(value))
    if type_ is EntityType.RG:
        return _normalize_case_number(value)
    if type_ is EntityType.DATA_NASCITA:
        return to_iso(value) or " ".join(value.casefold().split())
    if type_ is EntityType.PERSONA:
        return person_key(value)
    if type_ is EntityType.SOCIETA:
        return company_key(value)
    if type_ is EntityType.INDIRIZZO:
        return address_key(value)
    return " ".join(value.casefold().split())


def _existing_maxima(text: str) -> dict[str, int]:
    maxima: dict[str, int] = {}
    for match in _TOKEN.finditer(text):
        kind, number = match.group(1), int(match.group(2))
        maxima[kind] = max(maxima.get(kind, 0), number)
    return maxima


def pseudonymize(text: str, spans: Sequence[Span]) -> PseudonymizationResult:
    """Replace each span with ``[TYPE_n]``; the spans refer to the original ``text``."""
    ordered = sorted(spans, key=lambda s: (s.start, s.end))
    previous_end = 0
    for span in ordered:
        if not 0 <= span.start < span.end <= len(text) or span.start < previous_end:
            raise PseudonymizationError() from None
        previous_end = span.end

    counters = _existing_maxima(text)
    seen: dict[tuple[EntityType, str], str] = {}
    pseudonyms: list[str] = []
    mapping: list[MappingEntry] = []
    for span in ordered:
        raw = text[span.start : span.end]
        key = (span.type, normalize(span.type, raw))
        token = seen.get(key)
        if token is None:
            counters[span.type.value] = counters.get(span.type.value, 0) + 1
            token = f"[{span.type.value}_{counters[span.type.value]}]"
            seen[key] = token
            mapping.append(MappingEntry(pseudonym=token, type=span.type.value, value=raw))
        pseudonyms.append(token)

    pieces: list[str] = []
    cursor = len(text)
    for span, token in zip(reversed(ordered), reversed(pseudonyms), strict=True):
        pieces.append(text[span.end : cursor])
        pieces.append(token)
        cursor = span.start
    pieces.append(text[:cursor])
    return PseudonymizationResult(
        text="".join(reversed(pieces)),
        spans=tuple(ordered),
        pseudonyms=tuple(pseudonyms),
        mapping=tuple(mapping),
    )
