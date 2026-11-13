"""Stable pseudonymization inside a single text (F-14 limited to one text).

No logging, no printing, no content in exception messages (INV-4, INV-5).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.models import MappingEntry
from llw_anonymizer.names import (
    address_key,
    company_key,
    company_name,
    is_reduced_person,
    link_reduced,
    person_key,
)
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


class Known(Protocol):
    """An entity already pseudonymized in the conversation (``models.KnownEntity``)."""

    @property
    def type(self) -> EntityType: ...

    @property
    def value(self) -> str: ...

    @property
    def pseudonym(self) -> str: ...


def _keys(
    text: str, ordered: Sequence[Span], known: Sequence[Known]
) -> list[tuple[EntityType, str]]:
    """Canonical key of every span; reduced names and bare company names are linked (D8)."""
    full_people = [
        text[s.start : s.end]
        for s in ordered
        if s.type is EntityType.PERSONA and not is_reduced_person(text[s.start : s.end])
    ] + [k.value for k in known if k.type is EntityType.PERSONA and not is_reduced_person(k.value)]
    companies = [text[s.start : s.end] for s in ordered if s.type is EntityType.SOCIETA] + [
        k.value for k in known if k.type is EntityType.SOCIETA
    ]
    # A reduced form that is itself a known entity keeps the known pseudonym.
    known_reduced = {
        person_key(k.value)
        for k in known
        if k.type is EntityType.PERSONA and is_reduced_person(k.value)
    }
    keys: list[tuple[EntityType, str]] = []
    for span in ordered:
        raw = text[span.start : span.end]
        key = normalize(span.type, raw)
        if span.type is EntityType.PERSONA and is_reduced_person(raw) and key not in known_reduced:
            linked = link_reduced(raw, full_people)
            key = linked if linked is not None else "reduced:" + key
        elif span.type is EntityType.SOCIETA and company_name(raw) == key:
            # A company named without its legal form: linked only if unique.
            full = {
                company_key(c)
                for c in companies
                if company_name(c) == key and company_key(c) != key
            }
            if len(full) == 1:
                key = next(iter(full))
        keys.append((span.type, key))
    return keys


def pseudonymize(
    text: str, spans: Sequence[Span], known: Sequence[Known] = ()
) -> PseudonymizationResult:
    """Replace each span with ``[TYPE_n]``; the spans refer to the original ``text``.

    ``known`` entities keep their pseudonym; new numbers start after the highest number found in
    the text and among the known pseudonyms, so they never collide (F-14, D9). The mapping lists
    every pseudonym used in the text once, with the first full form found (for a known entity,
    its known value).
    """
    ordered = sorted(spans, key=lambda s: (s.start, s.end))
    previous_end = 0
    for span in ordered:
        if not 0 <= span.start < span.end <= len(text) or span.start < previous_end:
            raise PseudonymizationError() from None
        previous_end = span.end

    counters = _existing_maxima(text)
    seen: dict[tuple[EntityType, str], str] = {}
    known_values: dict[str, str] = {}
    for entity in known:
        match = _TOKEN.fullmatch(entity.pseudonym)
        if match is None or match.group(1) != entity.type.value:
            raise PseudonymizationError() from None
        kind, number = match.group(1), int(match.group(2))
        counters[kind] = max(counters.get(kind, 0), number)
        seen.setdefault((entity.type, normalize(entity.type, entity.value)), entity.pseudonym)
        known_values.setdefault(entity.pseudonym, entity.value)

    pseudonyms: list[str] = []
    first_value: dict[str, str] = {}
    full_value: dict[str, str] = {}
    for span, key in zip(ordered, _keys(text, ordered, known), strict=True):
        raw = text[span.start : span.end]
        token = seen.get(key)
        if token is None:
            counters[span.type.value] = counters.get(span.type.value, 0) + 1
            token = f"[{span.type.value}_{counters[span.type.value]}]"
            seen[key] = token
        pseudonyms.append(token)
        first_value.setdefault(token, raw)
        if not (span.type is EntityType.PERSONA and is_reduced_person(raw)):
            full_value.setdefault(token, raw)
    mapping: list[MappingEntry] = []
    for span, token in zip(ordered, pseudonyms, strict=True):
        if any(m.pseudonym == token for m in mapping):
            continue
        value = known_values.get(token) or full_value.get(token) or first_value[token]
        mapping.append(MappingEntry(pseudonym=token, type=span.type.value, value=value))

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
