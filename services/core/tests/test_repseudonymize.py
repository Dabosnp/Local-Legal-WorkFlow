from llw_core.cloud.masking import repseudonymize
from llw_core.cloud.store import MappingRow

ROWS = [MappingRow("[PERSONA_1]", "PERSONA", "Mario Rossi")]


def test_unmasked_value_is_remasked() -> None:
    out = repseudonymize("Ciao Mario Rossi, ok", ROWS, ["Mario Rossi"])
    assert out == "Ciao [PERSONA_1], ok"


def test_value_glued_to_word_characters_is_remasked() -> None:
    # Review round 2: no word boundaries, over-masking is harmless.
    out = repseudonymize("Mario Rossiano e xMario Rossi", ROWS, ["Mario Rossi"])
    if "Mario Rossi" in out:
        raise AssertionError("valore non ri-mascherato")


def test_values_not_unmasked_are_untouched() -> None:
    assert repseudonymize("Mario Rossi", ROWS, []) == "Mario Rossi"
