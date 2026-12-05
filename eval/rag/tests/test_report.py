"""Report and baseline comparison (plan 008, step 3): exit codes and no content in the report."""

import json
from pathlib import Path

import pytest
from llw_eval_rag import report as r

THRESHOLDS = {
    "gates": {"page_accuracy": 1.0, "chunk_coverage": 0.95, "low_text_flagged": 1.0},
    "informative": ["ocr_snippet_recall", "recall_at_5", "mrr"],
    "tolerance": 0.0,
}
GOOD = {
    "page_accuracy": 1.0, "chunk_coverage": 0.97, "low_text_flagged": 1.0,
    "ocr_snippet_recall": 0.8, "recall_at_5": 0.5, "mrr": 0.3,
}  # fmt: skip


def make(metrics: dict[str, float]) -> dict[str, object]:
    return r.build_report("dev", {"documents": 10, "questions": 5}, metrics)


def test_report_only_ids_counts_metrics() -> None:
    rep = make(GOOD)
    assert set(rep) == {"schema_version", "split", "counts", "metrics"}
    r.assert_no_content(rep)


def test_report_rejects_text() -> None:
    bad = make(GOOD)
    bad["counts"] = {"documents": "un testo qualsiasi"}  # type: ignore[assignment]
    with pytest.raises(ValueError):
        r.assert_no_content(bad)
    with pytest.raises(ValueError):
        r.build_report("dev", {"question": 1}, GOOD)


def test_missing_baseline_is_exit_3() -> None:
    assert r.compare(make(GOOD), None, THRESHOLDS) == 3


def test_below_threshold_is_exit_1() -> None:
    low = dict(GOOD, chunk_coverage=0.5)
    assert r.compare(make(low), make(GOOD), THRESHOLDS) == 1


def test_regression_against_baseline_is_exit_1() -> None:
    base = dict(GOOD, chunk_coverage=0.99)
    now = dict(GOOD, chunk_coverage=0.96)
    assert r.compare(make(now), make(base), THRESHOLDS) == 1


def test_informative_metrics_do_not_fail() -> None:
    now = dict(GOOD, recall_at_5=0.1, mrr=0.0, ocr_snippet_recall=0.0)
    assert r.compare(make(now), make(GOOD), THRESHOLDS) == 0


def test_ok_is_zero() -> None:
    assert r.compare(make(GOOD), make(GOOD), THRESHOLDS) == 0


def test_run_eval_without_report_is_exit_2(tmp_path: Path) -> None:
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[1] / "run_eval.py"
    out = subprocess.run(
        [sys.executable, str(script), "--report", str(tmp_path / "none.json")],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert out.returncode == 2
    assert "Misura della pipeline non ancora disponibile" in out.stdout


def test_run_eval_missing_baseline_is_exit_3(tmp_path: Path) -> None:
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[1] / "run_eval.py"
    rep = tmp_path / "r.json"
    rep.write_text(json.dumps(make(GOOD)))
    out = subprocess.run(
        [sys.executable, str(script), "--report", str(rep), "--baseline", str(tmp_path / "b.json")],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert out.returncode == 3
