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
    entity = {
        "type": "CF",
        "start": START,
        "end": END,
        "value": MARKER,
        "variant": "plain",
    }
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
        return [
            Prediction("CF", START, END),
            Prediction("CF", 0, 2),
            Prediction("CF", 17, 19),
        ]

    _make_baseline(directory, noisy)
    assert run([], noisy, directory, TYPES) == 1


def test_changed_corpus_fails(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"])
    _make_baseline(directory)
    baseline = json.loads((directory / "baseline.json").read_text(encoding="utf-8"))
    baseline["dev"]["corpus_digest"] = "0" * 64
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


def _write_schema2(directory: Path, digest: str | None) -> None:
    section = {
        "gated_types": ["CF"],
        "recall_floor": {},
        "precision_floor": 0.0,
        "recall_tolerance": 0.0,
    }
    raw: dict[str, object] = {
        "schema_version": 2,
        "sets": {"dev": section, "holdout": section},
    }
    if digest is not None:
        raw["holdout_digest"] = digest
    (directory / "thresholds.json").write_text(json.dumps(raw), encoding="utf-8")


def test_altered_holdout_digest_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    directory = _setup(tmp_path, ["CF"])
    holdout = tmp_path / "holdout_entities.json"
    holdout.write_text((tmp_path / "gold_entities.json").read_text(encoding="utf-8"), "utf-8")
    from llw_eval_anon.baseline import corpus_digest

    _write_schema2(directory, corpus_digest(holdout))
    _make_baseline(directory)
    assert run([], _good, directory, TYPES) == 0
    _write_schema2(directory, "0" * 64)
    assert run([], _good, directory, TYPES) == 1
    assert "set tenuto da parte modificato" in capsys.readouterr().out


def _write_v2_thresholds(directory: Path, digest: str, floor: float) -> None:
    section = {
        "gated_types": ["CF"],
        "recall_floor": {"CF": floor},
        "precision_floor": 0.0,
        "recall_tolerance": 0.0,
    }
    raw = {
        "schema_version": 2,
        "sets": {"dev": section, "holdout_v2": section},
        "holdout_v2_digest": digest,
    }
    (directory / "thresholds.json").write_text(json.dumps(raw), encoding="utf-8")


def test_holdout_v2_is_gated_on_the_floors_without_a_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from llw_eval_anon.baseline import corpus_digest

    directory = _setup(tmp_path, ["CF"])
    held = tmp_path / "holdout_v2_entities.json"
    held.write_text((tmp_path / "gold_entities.json").read_text(encoding="utf-8"), "utf-8")
    _write_v2_thresholds(directory, corpus_digest(held), 0.99)
    _make_baseline_for(directory, "dev")  # only the dev section: v2 has no baseline
    assert run([], _good, directory, TYPES) == 0
    assert run([], _bad, directory, TYPES) == 1
    assert "[holdout_v2]" in capsys.readouterr().out
    _write_v2_thresholds(directory, "0" * 64, 0.99)
    assert run([], _good, directory, TYPES) == 1
    assert "set tenuto da parte modificato" in capsys.readouterr().out


def _make_baseline_for(directory: Path, name: str) -> None:
    assert run(["--update-baseline", "--set", name], _good, directory, TYPES) == 0


def test_schema1_baseline_migrates_to_dev_section(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"])
    _make_baseline(directory)
    new = json.loads((directory / "baseline.json").read_text(encoding="utf-8"))
    assert new["schema_version"] == 2
    old = {"schema_version": 1, "plan": "005", **new["dev"]}
    (directory / "baseline.json").write_text(json.dumps(old), encoding="utf-8")
    assert run([], _good, directory, TYPES) == 0
    assert run(["--update-baseline"], _good, directory, TYPES) == 0
    assert (
        json.loads((directory / "baseline.json").read_text(encoding="utf-8"))["schema_version"] == 2
    )


def test_holdout_json_has_no_locations(tmp_path: Path) -> None:
    directory = _setup(tmp_path, ["CF"])
    holdout = tmp_path / "holdout_entities.json"
    holdout.write_text((tmp_path / "gold_entities.json").read_text(encoding="utf-8"), "utf-8")
    from llw_eval_anon.baseline import corpus_digest

    _write_schema2(directory, corpus_digest(holdout))
    _make_baseline(directory)
    out = tmp_path / "r.json"
    run(["--json", str(out)], _bad, directory, TYPES)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["holdout"]["false_negatives"] == []
    assert data["dev"]["false_negatives"] != []
    assert "per_variant" in data["dev"]
    if MARKER in out.read_text(encoding="utf-8"):
        pytest.fail("valori del gold nell'output")


REPO_EVAL = Path(__file__).resolve().parents[1]


def test_probe_set_is_evaluated_with_dev_floors() -> None:
    """Plan 006, D4: the probe set loads, is part of the dev side and has the dev floors."""
    from llw_eval_anon.baseline import load_threshold_set
    from llw_eval_anon.cli import DEV_SIDE, SETS
    from llw_eval_anon.gold import load_gold

    assert "probe" in SETS and "probe" in DEV_SIDE
    probe = load_gold(REPO_EVAL / "probe" / "probe_entities.json")
    assert probe.synthetic and len(probe.documents) >= 20
    thresholds = load_threshold_set(REPO_EVAL / "thresholds.json").sets
    dev, probe_t = thresholds["dev"], thresholds["probe"]
    assert probe_t.recall_floor == dev.recall_floor
    assert probe_t.precision_floor == dev.precision_floor
    assert probe_t.recall_tolerance == dev.recall_tolerance
    for type_ in ("CF", "PIVA", "IBAN", "TELEFONO", "DATA_NASCITA"):
        assert type_ in probe_t.gated_types


def test_probe2_set_is_evaluated_with_dev_floors() -> None:
    """Owner decision of 2026-11-14: the second probe set is dev side with the dev floors."""
    from llw_eval_anon.baseline import load_threshold_set
    from llw_eval_anon.cli import DEV_SIDE, SETS
    from llw_eval_anon.gold import load_gold

    assert "probe2" in SETS and "probe2" in DEV_SIDE
    probe2 = load_gold(REPO_EVAL / "probe2" / "probe2_entities.json")
    assert probe2.synthetic and len(probe2.documents) >= 30
    thresholds = load_threshold_set(REPO_EVAL / "thresholds.json").sets
    assert thresholds["probe2"] == thresholds["dev"]


# Last measured recall of holdout v1 (commit b9a90c8, plan 006 log), per type.
_HOLDOUT_V1_LAST_MEASURED = {
    "CF": 1.0,
    "PIVA": 1.0,
    "IBAN": 0.9565,
    "EMAIL": 1.0,
    "TELEFONO": 0.9032,
    "RG": 0.9524,
    "TARGA": 0.9524,
    "DATA_NASCITA": 0.9444,
    "PERSONA": 0.9487,
    "SOCIETA": 0.7674,
    "INDIRIZZO": 0.8851,
}


def test_holdout_v1_is_a_non_regression_set() -> None:
    """Owner decision of 2026-11-14: v1 must not drop below the last measurement (b9a90c8)."""
    from llw_eval_anon.baseline import load_threshold_set

    holdout = load_threshold_set(REPO_EVAL / "thresholds.json").sets["holdout"]
    for type_, measured in _HOLDOUT_V1_LAST_MEASURED.items():
        assert type_ in holdout.gated_types
        floor = holdout.recall_floor[type_]
        # The floor is the measurement rounded down to 3 decimals: less than one document.
        assert measured - 0.001 <= floor <= measured, type_


def test_per_type_precision_floor_overrides_the_flat_one() -> None:
    from llw_eval_anon.baseline import Thresholds, check_floors
    from llw_eval_anon.metrics import Report, TypeMetrics

    thresholds = Thresholds(
        gated_types=["CF"], precision_floor=0.5, precision_floor_by_type={"CF": 0.97}
    )
    assert thresholds.precision_minimum("CF") == 0.97
    assert thresholds.precision_minimum("PIVA") == 0.5
    report = Report(per_type={"CF": TypeMetrics(support=10, tp=10, fn=0, fp=1, predictions=11)})
    assert check_floors(report, thresholds) == ["precision sotto il minimo (0.97): CF"]
