"""Baseline, thresholds and the regression gate of eval-anon."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llw_eval_anon.metrics import Report

BASELINE_SCHEMA = 2
PLAN = "006"
_EPS = 1e-9


@dataclass
class Thresholds:
    gated_types: list[str] = field(default_factory=list)
    recall_floor: dict[str, float] = field(default_factory=dict)
    precision_floor: float = 0.0
    recall_tolerance: float = 0.0
    # Per-type tolerance overrides (model types: platform numeric noise, plan 006 R13).
    type_tolerance: dict[str, float] = field(default_factory=dict)
    # Optional per-type precision floors (non-regression sets); fall back to ``precision_floor``.
    precision_floor_by_type: dict[str, float] = field(default_factory=dict)

    def precision_minimum(self, type_: str) -> float:
        return self.precision_floor_by_type.get(type_, self.precision_floor)

    def tolerance(self, type_: str) -> float:
        return self.type_tolerance.get(type_, self.recall_tolerance)


@dataclass
class ThresholdSet:
    """Thresholds of every evaluated set plus the pinned digest of the held-out set."""

    sets: dict[str, Thresholds]
    holdout_digest: str | None = None
    holdout_v2_digest: str | None = None


def _thresholds(raw: dict[str, Any]) -> Thresholds:
    return Thresholds(
        gated_types=list(raw["gated_types"]),
        recall_floor={k: float(v) for k, v in raw["recall_floor"].items()},
        precision_floor=float(raw["precision_floor"]),
        recall_tolerance=float(raw["recall_tolerance"]),
        type_tolerance={k: float(v) for k, v in raw.get("type_tolerance", {}).items()},
        precision_floor_by_type={
            k: float(v) for k, v in raw.get("precision_floor_by_type", {}).items()
        },
    )


def load_threshold_set(path: Path) -> ThresholdSet:
    """Schema 2 (``sets``) or the flat schema 1, which describes the dev set only."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if "sets" not in raw:
        return ThresholdSet(sets={"dev": _thresholds(raw)})
    return ThresholdSet(
        sets={name: _thresholds(value) for name, value in raw["sets"].items()},
        holdout_digest=raw.get("holdout_digest"),
        holdout_v2_digest=raw.get("holdout_v2_digest"),
    )


def load_thresholds(path: Path) -> Thresholds:
    return load_threshold_set(path).sets["dev"]


def corpus_digest(gold_path: Path) -> str:
    """SHA-256 over the gold file and the corpus files it lists (names and bytes)."""
    raw = json.loads(gold_path.read_bytes())
    digest = hashlib.sha256(gold_path.read_bytes())
    for doc in sorted(raw["documents"], key=lambda d: str(d["file"])):
        digest.update(str(doc["file"]).encode("utf-8"))
        digest.update((gold_path.parent / doc["file"]).read_bytes())
    return digest.hexdigest()


def section_from_report(report: Report, digest: str) -> dict[str, Any]:
    return {
        "corpus_digest": digest,
        "types": {
            t: {"support": m.support, "recall": m.recall, "precision": m.precision}
            for t, m in sorted(report.per_type.items())
        },
        "docs_with_leak_evaluated_pct": round(report.leak_pct_evaluated, 4),
    }


def baseline_from_sections(sections: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"schema_version": BASELINE_SCHEMA, "plan": PLAN, **sections}


def load_baseline(path: Path) -> dict[str, dict[str, Any]] | None:
    """Return ``{set_name: section}``; a schema 1 file becomes its ``dev`` section."""
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if int(data.get("schema_version", 1)) == 1:
        return {"dev": {k: v for k, v in data.items() if k not in ("schema_version", "plan")}}
    return {
        k: v for k, v in data.items() if k in ("dev", "probe", "probe2", "holdout", "holdout_v2")
    }


@dataclass
class GateResult:
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def recall_drops(
    report: Report,
    section: dict[str, Any],
    thresholds: Thresholds,
    only: list[str] | None,
) -> list[str]:
    """Types whose recall is lower than the baseline (optionally restricted to ``only``)."""
    dropped: list[str] = []
    for type_, metrics in sorted(report.per_type.items()):
        if only is not None and type_ not in only:
            continue
        base = section["types"].get(type_, {}).get("recall")
        current = metrics.recall
        if base is None or current is None:
            continue
        if current < float(base) - thresholds.tolerance(type_) - _EPS:
            dropped.append(type_)
    return dropped


def check_gate(
    report: Report, section: dict[str, Any], thresholds: Thresholds, digest: str
) -> GateResult:
    result = GateResult()
    if section.get("corpus_digest") != digest:
        result.failures.append(
            "corpus cambiato: rigenerare la baseline con --update-baseline e motivarlo nel piano"
        )
        return result
    for type_ in recall_drops(report, section, thresholds, thresholds.gated_types):
        result.failures.append(f"recall in calo rispetto alla baseline: {type_}")
    for type_ in recall_drops(report, section, thresholds, None):
        if type_ not in thresholds.gated_types:
            result.warnings.append(
                f"avviso: recall in calo su un tipo non soggetto a gate: {type_}"
            )
    result.failures.extend(check_floors(report, thresholds))
    return result


def check_floors(report: Report, thresholds: Thresholds) -> list[str]:
    """Recall and precision minimums of the gated types (no baseline needed)."""
    failures: list[str] = []
    for type_ in thresholds.gated_types:
        metrics = report.per_type.get(type_)
        if metrics is None:
            continue
        floor = thresholds.recall_floor.get(type_)
        if floor is not None and metrics.recall is not None and metrics.recall < floor - _EPS:
            failures.append(f"recall sotto il minimo ({floor}): {type_}")
        precision = metrics.precision
        minimum = thresholds.precision_minimum(type_)
        if precision is not None and precision < minimum - _EPS:
            failures.append(f"precision sotto il minimo ({minimum}): {type_}")
    return failures
