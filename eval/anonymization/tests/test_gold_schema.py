"""Gold set loader: every inconsistency is rejected with a message that carries no content."""

from pathlib import Path

import pytest
from conftest import write_toy_gold
from llw_eval_anon.gold import GoldEntity, GoldError, load_gold

MARKER = "SYNTHVALUE-0042"
TEXT = f"Alfa {MARKER} beta."


def _entity(start: int = 5, end: int = 5 + len(MARKER), type_: str = "CF") -> dict[str, object]:
    return {"type": type_, "start": start, "end": end, "value": MARKER, "variant": "plain"}


def test_valid_gold_loads(tmp_path: Path) -> None:
    gold = load_gold(write_toy_gold(tmp_path, TEXT, [_entity()]))
    assert len(gold.documents) == 1
    assert gold.documents[0].entities[0].type == "CF"


def test_wrong_sha_is_rejected(tmp_path: Path) -> None:
    path = write_toy_gold(tmp_path, TEXT, [_entity()], sha_override="0" * 64)
    with pytest.raises(GoldError) as info:
        load_gold(path)
    assert str(info.value) == "corpus alterato: toy"


def test_value_text_mismatch_is_rejected(tmp_path: Path) -> None:
    path = write_toy_gold(tmp_path, TEXT, [_entity(start=6, end=6 + len(MARKER))])
    with pytest.raises(GoldError):
        load_gold(path)


def test_overlap_is_rejected(tmp_path: Path) -> None:
    second = {"type": "IBAN", "start": 8, "end": 12, "value": TEXT[8:12], "variant": "plain"}
    path = write_toy_gold(tmp_path, TEXT, [_entity(), second])
    with pytest.raises(GoldError):
        load_gold(path)


def test_not_synthetic_is_rejected(tmp_path: Path) -> None:
    path = write_toy_gold(tmp_path, TEXT, [_entity()], synthetic=False)
    with pytest.raises(GoldError):
        load_gold(path)


def test_unknown_type_is_rejected(tmp_path: Path) -> None:
    path = write_toy_gold(tmp_path, TEXT, [_entity(type_="NOPE")])
    with pytest.raises(GoldError):
        load_gold(path)


def test_span_outside_text_is_rejected(tmp_path: Path) -> None:
    bad = {"type": "CF", "start": 0, "end": 999, "value": TEXT, "variant": "plain"}
    with pytest.raises(GoldError):
        load_gold(write_toy_gold(tmp_path, TEXT, [bad]))


def test_repr_does_not_contain_value() -> None:
    entity = GoldEntity(type="CF", start=0, end=3, value=MARKER, variant="plain")
    if MARKER in repr(entity) or MARKER in str(entity):
        pytest.fail("il valore compare nel repr di GoldEntity")
