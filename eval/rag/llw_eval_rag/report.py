"""Evaluation report (only IDs, counts and metrics) and comparison with the baseline."""

from __future__ import annotations

from typing import Any

SCHEMA_VERSION = 1
COUNT_KEYS = {
    "documents", "questions", "chunks", "indexed", "failed", "skipped", "low_text",
    "scanned_questions",
}  # fmt: skip


def build_report(
    split: str, counts: dict[str, int], metrics: dict[str, float], gold: str = "v1"
) -> dict[str, Any]:
    unknown = set(counts) - COUNT_KEYS
    if unknown:
        raise ValueError("chiavi di conteggio non ammesse")
    report = {
        "schema_version": SCHEMA_VERSION,
        "split": split,
        "counts": dict(counts),
        "metrics": {k: round(float(v), 4) for k, v in metrics.items()},
    }
    if gold != "v1":  # v1 reports keep their exact shape (plan 009, D18)
        report["gold"] = gold
    assert_no_content(report)
    return report


def assert_no_content(report: dict[str, Any]) -> None:
    """The report may hold only numbers (counts, metrics) plus the split name."""
    for section in ("counts", "metrics"):
        for key, value in report[section].items():
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError(f"valore non numerico in {section}")  # noqa: TRY004
            if not key.replace("_", "").isalnum():
                raise ValueError(f"chiave non ammessa in {section}")
    if report["split"] not in ("dev", "holdout"):
        raise ValueError("split non valido")
    if report.get("gold", "v1") not in ("v1", "v2", "v3"):
        raise ValueError("gold non valido")


def baseline_key(report: dict[str, Any]) -> str:
    """Key of the baseline of a report: the split, with `_v2` for the second gold set."""
    gold = report.get("gold", "v1")
    return report["split"] if gold == "v1" else f"{report['split']}_{gold}"


def _evaluate(
    report: dict[str, Any], baseline: dict[str, Any] | None, thresholds: dict[str, Any]
) -> list[tuple[str, float | None, float, str, bool]]:
    """(metric, value, limit, kind, ok) for every gate that applies to the report.

    v1 reports use `gates`; v2 reports use `gates_v2` (floors), `ceilings_v2` (upper limits)
    and `gates_v2_generated` (floors that apply only when the answers were generated).
    """
    if report.get("gold", "v1") == "v3":
        return []  # plan 010, D17: practice recognition is informative, no gate yet
    tolerance = float(thresholds.get("tolerance", 0.0))
    questions = int(report.get("counts", {}).get("questions", 0))
    if questions and thresholds.get("tolerance_questions"):
        # ADR 007: a regression of up to N questions is tolerated (N / number of questions).
        tolerance = max(tolerance, float(thresholds["tolerance_questions"]) / questions)
    v2 = report.get("gold", "v1") != "v1"
    metrics = report["metrics"]
    before_all = {} if baseline is None else baseline["metrics"]
    out: list[tuple[str, float | None, float, str, bool]] = []
    floors = dict(thresholds.get("gates_v2" if v2 else "gates", {}))
    if v2:
        floors.update(
            {k: v for k, v in thresholds.get("gates_v2_generated", {}).items() if k in metrics}
        )
    for name, floor in floors.items():
        value = metrics.get(name)
        before = before_all.get(name)
        ok = value is not None and value >= float(floor)
        ok = ok and (before is None or value >= float(before) - tolerance)
        out.append((name, value, float(floor), "min", ok))
    for name, ceiling in (thresholds.get("ceilings_v2", {}) if v2 else {}).items():
        value = metrics.get(name)
        before = before_all.get(name)
        ok = value is not None and value <= float(ceiling)
        ok = ok and (before is None or value <= float(before) + tolerance)
        out.append((name, value, float(ceiling), "max", ok))
    return out


def gate_lines(
    report: dict[str, Any], baseline: dict[str, Any] | None, thresholds: dict[str, Any]
) -> list[str]:
    """One line per gate with its outcome: metric names and numbers only (plan 009, D20)."""
    return [
        f"gate {name}: {value} ({'min' if kind == 'min' else 'max'} {limit}) "
        f"{'OK' if ok else 'ROSSO'}"
        for name, value, limit, kind, ok in _evaluate(report, baseline, thresholds)
    ]


def compare(
    report: dict[str, Any], baseline: dict[str, Any] | None, thresholds: dict[str, Any]
) -> int:
    """0 ok, 1 gate below threshold or regression, 3 no baseline (never 0 without one)."""
    if report.get("gold", "v1") == "v3":
        return 0  # informative rows: no baseline and no gate
    if baseline is None:
        return 3
    return 0 if all(ok for *_, ok in _evaluate(report, baseline, thresholds)) else 1
