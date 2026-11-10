"""Metrics on hand-built cases."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import write_toy_gold
from llw_eval_anon.gold import load_gold
from llw_eval_anon.metrics import Prediction, Report, evaluate

MARKER = "SYNTHVALUE-0042"
TEXT = f"Alfa {MARKER} beta."
START, END = 5, 5 + len(MARKER)


def _run(
    tmp_path: Path,
    predictions: Sequence[Prediction],
    decoys: list[dict[str, object]] | None = None,
    types: tuple[str, ...] = ("CF", "IBAN"),
) -> Report:
    entity = {"type": "CF", "start": START, "end": END, "value": MARKER, "variant": "plain"}
    gold = load_gold(write_toy_gold(tmp_path, TEXT, [entity], decoys))
    return evaluate(gold, lambda _t: predictions, types)


def test_exact_cover(tmp_path: Path) -> None:
    report = _run(tmp_path, [Prediction("CF", START, END)])
    cf = report.per_type["CF"]
    assert (cf.support, cf.tp, cf.fn, cf.fp) == (1, 1, 0, 0)
    assert cf.recall == 1.0 and cf.precision == 1.0
    assert report.docs_with_leak_all == 0


def test_wider_prediction_is_true_positive(tmp_path: Path) -> None:
    report = _run(tmp_path, [Prediction("CF", START - 2, END + 1)])
    assert report.per_type["CF"].fn == 0 and report.per_type["CF"].tp == 1


def test_partial_prediction_is_fn_and_leak(tmp_path: Path) -> None:
    report = _run(tmp_path, [Prediction("CF", START, END - 3)])
    assert report.per_type["CF"].fn == 1
    assert report.docs_with_leak_evaluated == 1
    assert report.leaks == [f"toy:{START}-{END}:CF"]


def test_wrong_type_covering_is_fn_but_no_leak(tmp_path: Path) -> None:
    report = _run(tmp_path, [Prediction("IBAN", START, END)])
    assert report.per_type["CF"].fn == 1
    assert report.per_type["IBAN"].fp == 1
    assert report.docs_with_leak_all == 0


def test_fp_on_decoy(tmp_path: Path) -> None:
    decoys: list[dict[str, object]] = [{"kind": "norm", "start": 0, "end": 4}]
    report = _run(tmp_path, [Prediction("CF", START, END), Prediction("IBAN", 0, 4)], decoys)
    assert report.per_type["IBAN"].fp_on_decoys == 1
    assert report.per_type["IBAN"].precision == 0.0


def test_support_zero_gives_none(tmp_path: Path) -> None:
    report = _run(tmp_path, [Prediction("CF", START, END)])
    assert report.per_type["IBAN"].recall is None
    assert report.per_type["IBAN"].precision is None


def test_untyped_predictions_do_not_leak_when_type_not_evaluated(tmp_path: Path) -> None:
    report = _run(tmp_path, [], types=("IBAN",))
    assert report.docs_with_leak_all == 1
    assert report.docs_with_leak_evaluated == 0


def test_report_json_has_no_values(tmp_path: Path) -> None:
    report = _run(tmp_path, [Prediction("CF", START, END - 3)])
    dumped = json.dumps(report.to_json())
    if MARKER in dumped or TEXT in dumped:
        pytest.fail("il report contiene valori del gold")
