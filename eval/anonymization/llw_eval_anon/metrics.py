"""Precision and recall per entity type. Reports hold IDs, types, offsets and counts only."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from typing import Any

from llw_eval_anon.gold import GoldDocument, GoldSet


@dataclass(frozen=True)
class Prediction:
    type: str
    start: int
    end: int


@dataclass
class TypeMetrics:
    support: int = 0
    tp: int = 0
    fn: int = 0
    fp: int = 0
    fp_on_decoys: int = 0
    predictions: int = 0

    @property
    def recall(self) -> float | None:
        return None if self.support == 0 else (self.support - self.fn) / self.support

    @property
    def precision(self) -> float | None:
        return None if self.predictions == 0 else self.tp / self.predictions


@dataclass
class VariantMetrics:
    support: int = 0
    tp: int = 0

    @property
    def recall(self) -> float | None:
        return None if self.support == 0 else self.tp / self.support


@dataclass
class Report:
    per_type: dict[str, TypeMetrics] = field(default_factory=dict)
    # Keyed "TYPE/variant": counts only, never values.
    per_variant: dict[str, VariantMetrics] = field(default_factory=dict)
    documents: int = 0
    docs_with_leak_evaluated: int = 0
    docs_with_leak_all: int = 0
    # "doc_id:start-end:type" locations, never values.
    false_negatives: list[str] = field(default_factory=list)
    false_positives: list[str] = field(default_factory=list)
    leaks: list[str] = field(default_factory=list)

    @property
    def leak_pct_evaluated(self) -> float:
        return 100.0 * self.docs_with_leak_evaluated / self.documents if self.documents else 0.0

    @property
    def leak_pct_all(self) -> float:
        return 100.0 * self.docs_with_leak_all / self.documents if self.documents else 0.0

    def to_json(self) -> dict[str, Any]:
        return {
            "documents": self.documents,
            "docs_with_leak_evaluated_pct": round(self.leak_pct_evaluated, 4),
            "docs_with_leak_all_pct": round(self.leak_pct_all, 4),
            "per_type": {
                t: {
                    "support": m.support,
                    "tp": m.tp,
                    "fn": m.fn,
                    "fp": m.fp,
                    "fp_on_decoys": m.fp_on_decoys,
                    "precision": m.precision,
                    "recall": m.recall,
                }
                for t, m in sorted(self.per_type.items())
            },
            "per_variant": {
                k: {"support": v.support, "tp": v.tp, "recall": v.recall}
                for k, v in sorted(self.per_variant.items())
            },
            "false_negatives": list(self.false_negatives),
            "false_positives": list(self.false_positives),
            "leaks": list(self.leaks),
        }


def _evaluate_document(
    doc: GoldDocument,
    predictions: Sequence[Prediction],
    types: Collection[str],
    report: Report,
) -> None:
    covered = bytearray(len(doc.text))
    for p in predictions:
        for i in range(max(p.start, 0), min(p.end, len(doc.text))):
            covered[i] = 1
    leak_eval = False
    leak_all = False
    for g in doc.entities:
        leaked = any(not covered[i] for i in range(g.start, g.end))
        if leaked:
            leak_all = True
            if g.type in types:
                leak_eval = True
                report.leaks.append(f"{doc.doc_id}:{g.start}-{g.end}:{g.type}")
        if g.type not in types:
            continue
        metrics = report.per_type[g.type]
        metrics.support += 1
        found = any(p.type == g.type and p.start <= g.start and p.end >= g.end for p in predictions)
        variant = report.per_variant.setdefault(f"{g.type}/{g.variant}", VariantMetrics())
        variant.support += 1
        variant.tp += int(found)
        if not found:
            metrics.fn += 1
            report.false_negatives.append(f"{doc.doc_id}:{g.start}-{g.end}:{g.type}")
    for p in predictions:
        if p.type not in types:
            continue
        metrics = report.per_type[p.type]
        metrics.predictions += 1
        overlaps_gold = any(
            g.type == p.type and g.start < p.end and p.start < g.end for g in doc.entities
        )
        if overlaps_gold:
            metrics.tp += 1
        else:
            metrics.fp += 1
            report.false_positives.append(f"{doc.doc_id}:{p.start}-{p.end}:{p.type}")
            if any(d.start < p.end and p.start < d.end for d in doc.decoys):
                metrics.fp_on_decoys += 1
    report.documents += 1
    report.docs_with_leak_evaluated += int(leak_eval)
    report.docs_with_leak_all += int(leak_all)


def evaluate(
    gold: GoldSet,
    predict: Callable[[str], Sequence[Prediction]],
    types: Collection[str],
) -> Report:
    report = Report(per_type={t: TypeMetrics() for t in types})
    for doc in gold.documents:
        _evaluate_document(doc, predict(doc.text), types, report)
    return report
