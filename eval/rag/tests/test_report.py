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


# --- gold set v2 gates (plan 009, step 14) -------------------------------------------------------

V2 = {
    **THRESHOLDS,
    "gates_v2": {"not_found_accuracy": 0.8},
    "ceilings_v2": {"false_not_found_rate": 0.05},
    "gates_v2_generated": {"citation_validity": 1.0},
}
GOOD_V2 = {"not_found_accuracy": 0.9, "false_not_found_rate": 0.02, "hybrid_mrr": 0.5}


def make_v2(metrics: dict[str, float]) -> dict[str, object]:
    return r.build_report("dev", {"questions": 5}, metrics, gold="v2")


def test_v2_report_has_its_own_baseline_key_and_v1_keeps_its_shape() -> None:
    assert r.baseline_key(make_v2(GOOD_V2)) == "dev_v2"
    assert r.baseline_key(make(GOOD)) == "dev"
    assert "gold" not in make(GOOD)


def test_v2_floor_and_ceiling_gates() -> None:
    assert r.compare(make_v2(GOOD_V2), make_v2(GOOD_V2), V2) == 0
    assert r.compare(make_v2(dict(GOOD_V2, not_found_accuracy=0.5)), make_v2(GOOD_V2), V2) == 1
    assert r.compare(make_v2(dict(GOOD_V2, false_not_found_rate=0.2)), make_v2(GOOD_V2), V2) == 1


def test_v2_generated_gate_applies_only_when_the_metric_exists() -> None:
    assert r.compare(make_v2(GOOD_V2), make_v2(GOOD_V2), V2) == 0
    bad = dict(GOOD_V2, citation_validity=0.9)
    assert r.compare(make_v2(bad), make_v2(GOOD_V2), V2) == 1
    ok = dict(GOOD_V2, citation_validity=1.0)
    assert r.compare(make_v2(ok), make_v2(GOOD_V2), V2) == 0


def test_gate_lines_name_every_gate_and_its_outcome() -> None:
    lines = r.gate_lines(make_v2(dict(GOOD_V2, false_not_found_rate=0.2)), make_v2(GOOD_V2), V2)
    assert len(lines) == 2
    assert any("false_not_found_rate" in line and "ROSSO" in line for line in lines)
    assert any("not_found_accuracy" in line and "OK" in line for line in lines)
    assert r.compare(make_v2(GOOD_V2), None, V2) == 3


def test_tolerance_is_one_question_when_configured() -> None:
    thresholds = {**V2, "tolerance_questions": 1, "gates_v2": {"hybrid_recall_at_5": 0.0}}
    base = make_v2({**GOOD_V2, "hybrid_recall_at_5": 0.6})
    one_less = make_v2({**GOOD_V2, "hybrid_recall_at_5": 0.6 - 1 / 5})  # 5 questions
    two_less = make_v2({**GOOD_V2, "hybrid_recall_at_5": 0.6 - 2 / 5})
    assert r.compare(one_less, base, thresholds) == 0
    assert r.compare(two_less, base, thresholds) == 1


def test_v3_reports_are_informative_with_their_own_baseline_key() -> None:
    report = r.build_report("dev", {"questions": 10}, {"practice_accuracy": 0.5}, gold="v3")
    assert r.baseline_key(report) == "dev_v3" and report["gold"] == "v3"
    assert r.gate_lines(report, None, V2) == []
    assert r.compare(report, None, V2) == 0  # no baseline, no gate: never blocks
    with pytest.raises(ValueError):
        r.build_report("dev", {"questions": 1}, {"practice_accuracy": 0.5}, gold="v4")
