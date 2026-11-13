"""Analysis pipeline (TRD 2.2, plan 006 step 10): rules + model + known entities.

1. deterministic rules; 2. NER model; 3. literal occurrences of the known entities (rule spans,
score 1.0); 4. overlap resolution (D6: rule spans stay whole); 5. propagation: every person,
company or address value found (at least 4 characters) masks all its other occurrences;
6. pseudonymization with the keys of D8 and the known pseudonyms.

Every failure becomes ``AnalysisError()`` without message or cause. No logging, no printing.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from llw_anonymizer import rules
from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.models import MappingEntry
from llw_anonymizer.ner import NerBackend
from llw_anonymizer.pseudonymize import Known, pseudonymize
from llw_anonymizer.rules import overlap

PROPAGATED_TYPES = (EntityType.PERSONA, EntityType.SOCIETA, EntityType.INDIRIZZO)
MIN_PROPAGATED_CHARS = 4


class AnalysisError(Exception):
    """The analysis failed: the caller answers with an explicit error (fail-closed, INV-1)."""


@dataclass(frozen=True, repr=False)
class AnalysisResult:
    spans: tuple[Span, ...]
    pseudonymized_text: str = field(repr=False)
    mapping: tuple[MappingEntry, ...] = field(repr=False)
    model_ms: float = 0.0

    def __repr__(self) -> str:
        return f"AnalysisResult(spans={len(self.spans)}, mapping={len(self.mapping)})"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return format(repr(self), spec)


def _literal(value: str) -> re.Pattern[str] | None:
    words = value.split()
    if not words:
        return None
    body = r"\s+".join(re.escape(w) for w in words)
    return re.compile(rf"(?<!\w){body}(?!\w)", re.IGNORECASE)


def _known_spans(text: str, known: Sequence[Known]) -> list[Span]:
    spans: list[Span] = []
    for entity in known:
        pattern = _literal(entity.value)
        if pattern is None:
            continue
        for match in pattern.finditer(text):
            spans.append(Span(entity.type, match.start(), match.end(), 1.0, "rule"))
    return spans


def _propagate(text: str, spans: list[Span]) -> list[Span]:
    """Other occurrences of the values found, not yet covered, as spans of the same type."""
    covered = bytearray(len(text))
    for span in spans:
        covered[span.start : span.end] = b"\x01" * (span.end - span.start)
    extra: list[Span] = []
    values: dict[tuple[EntityType, str], Span] = {}
    for span in spans:
        if span.type not in PROPAGATED_TYPES:
            continue
        value = text[span.start : span.end].strip()
        if len(value) < MIN_PROPAGATED_CHARS:
            continue
        values.setdefault((span.type, " ".join(value.casefold().split())), span)
    for (_, value), origin in values.items():
        pattern = _literal(value)
        if pattern is None:
            continue
        for match in pattern.finditer(text):
            if all(covered[match.start() : match.end()]):
                continue
            extra.append(Span(origin.type, match.start(), match.end(), origin.score, origin.source))
    return extra


def _checked(text: str, spans: Sequence[Span]) -> list[Span]:
    result: list[Span] = []
    for span in spans:
        if not (isinstance(span, Span) and 0 <= span.start < span.end <= len(text)):
            raise AnalysisError()
        result.append(Span(span.type, span.start, span.end, span.score, "model"))
    return result


def analyze(text: str, known: Sequence[Known], backend: NerBackend) -> AnalysisResult:
    try:
        rule_spans = rules.detect(text)
        started = time.perf_counter()
        model_spans = _checked(text, backend.predict(text))
        model_ms = (time.perf_counter() - started) * 1000
        spans = overlap.resolve([*rule_spans, *model_spans, *_known_spans(text, known)], text)
        spans = overlap.resolve([*spans, *_propagate(text, spans)], text)
        result = pseudonymize(text, spans, known)
        return AnalysisResult(
            spans=result.spans,
            pseudonymized_text=result.text,
            mapping=result.mapping,
            model_ms=round(model_ms, 2),
        )
    except Exception:
        raise AnalysisError() from None
