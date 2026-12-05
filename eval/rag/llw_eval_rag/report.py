"""Evaluation report (only IDs, counts and metrics) and comparison with the baseline."""

from __future__ import annotations

from typing import Any

SCHEMA_VERSION = 1
COUNT_KEYS = {
    "documents", "questions", "chunks", "indexed", "failed", "skipped", "low_text",
    "scanned_questions",
}  # fmt: skip


def build_report(
    split: str, counts: dict[str, int], metrics: dict[str, float]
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


def compare(
    report: dict[str, Any], baseline: dict[str, Any] | None, thresholds: dict[str, Any]
) -> int:
    """0 ok, 1 gate below threshold or regression, 3 no baseline (never 0 without one)."""
    if baseline is None:
        return 3
    tolerance = float(thresholds.get("tolerance", 0.0))
    status = 0
    for name, floor in thresholds["gates"].items():
        value = report["metrics"].get(name)
        before = baseline["metrics"].get(name)
        if (
            value is None
            or value < float(floor)
            or before is not None
            and value < float(before) - tolerance
        ):
            status = 1
    return status
