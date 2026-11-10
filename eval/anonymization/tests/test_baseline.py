"""Gate, baseline and update rules of eval-anon, on a toy gold set."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from conftest import write_toy_gold
from llw_eval_anon.cli import Predictor, run
from llw_eval_anon.metrics import Prediction

MARKER = "SYNTHVALUE-0042"
TEXT = f"Alfa {MARKER} beta."
START, END = 5, 5 + len(MARKER)
TYPES = ("CF", "IBAN")


def _setup(
    tmp_path: Path,
    gated: list[str],
    floor: dict[str, float] | None = None,
    precision_floor: float = 0.0,
) -> Path:
    entity = {"type": "CF", "start": START, "end": END, "value": MARKER, "variant": "plain"}
    write_toy_gold(tmp_path, TEXT, [entity])
    (tmp_path / "thresholds.json").write_text(
        json.dumps(
            {
                "gated_types": gated,
                "recall_floor": floor or {},
                "precision_floor": precision_floor,
                "recall_tolerance": 0.0,
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


def _good(_text: str) -> Sequence[Prediction]:
    return [Prediction("CF", START, END)]


def _bad(_text: str) -> Sequence[Prediction]:
    return []


def _make_baseline(directory: Path, predict: Predictor = _good) -> None:
    code = run(["--update-baseline"], predict, directory, TYPES)
    assert code == 0


def test_recall_drop_on_gated_type_fails(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"])
    _make_baseline(directory)
    assert run([], _bad, directory, TYPES) == 1


def test_recall_drop_on_non_gated_type_only_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = _setup(tmp_path, [])
    _make_baseline(directory)
    assert run([], _bad, directory, TYPES) == 0
    assert "avviso" in capsys.readouterr().out


def test_floor_not_met_fails(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"], floor={"CF": 0.99})
    _make_baseline(directory, _bad)
    assert run([], _bad, directory, TYPES) == 1


def test_precision_floor_not_met_fails(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"], precision_floor=0.9)

    def noisy(_text: str) -> Sequence[Prediction]:
        return [Prediction("CF", START, END), Prediction("CF", 0, 2), Prediction("CF", 17, 19)]

    _make_baseline(directory, noisy)
    assert run([], noisy, directory, TYPES) == 1


def test_changed_corpus_fails(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"])
    _make_baseline(directory)
    baseline = json.loads((directory / "baseline.json").read_text(encoding="utf-8"))
    baseline["corpus_digest"] = "0" * 64
    (directory / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    assert run([], _good, directory, TYPES) == 1


def test_good_run_passes(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"], floor={"CF": 0.99}, precision_floor=0.85)
    _make_baseline(directory)
    assert run([], _good, directory, TYPES) == 0


def test_update_baseline_refuses_a_recall_drop(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"])
    _make_baseline(directory)
    before = (directory / "baseline.json").read_bytes()
    assert run(["--update-baseline"], _bad, directory, TYPES) == 1
    assert (directory / "baseline.json").read_bytes() == before


def test_output_and_json_contain_no_gold_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = _setup(tmp_path, ["CF"])
    _make_baseline(directory)
    out_json = tmp_path / "report.json"
    run(["--json", str(out_json), "--verbose"], _bad, directory, TYPES)
    printed = capsys.readouterr().out
    if MARKER in printed or MARKER in out_json.read_text(encoding="utf-8"):
        pytest.fail("valori del gold nell'output")


def test_update_baseline_refuses_when_stability_fails(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"])
    _make_baseline(directory)
    before = (directory / "baseline.json").read_bytes()
    code = run(["--update-baseline"], _good, directory, TYPES, stability=lambda _gold: ["toy"])
    assert code == 1
    assert (directory / "baseline.json").read_bytes() == before
