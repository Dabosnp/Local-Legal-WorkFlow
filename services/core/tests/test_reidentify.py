from llw_core.cloud.reidentify import reidentify
from llw_core.cloud.store import MappingRow

MAPPING = [
    MappingRow("[PERSONA_1]", "PERSONA", "Ottorino Bergamaschi"),
    MappingRow("[CF_1]", "CF", "BRGTRN80A01H501Z"),
]


def test_known_tokens_are_replaced_in_one_pass() -> None:
    mapping = [*MAPPING, MappingRow("[PERSONA_2]", "PERSONA", "[PERSONA_1]")]
    result = reidentify("A [PERSONA_1] cf [CF_1] e [PERSONA_2]", mapping)
    assert result.text == "A Ottorino Bergamaschi cf BRGTRN80A01H501Z e [PERSONA_1]"
    assert result.warnings == []


def test_unknown_tokens_stay_and_are_listed() -> None:
    result = reidentify("[PERSONA_1] e [PERSONA_99] e [PERSONA_99] e [SOCIETA_3]", MAPPING)
    assert result.text == "Ottorino Bergamaschi e [PERSONA_99] e [PERSONA_99] e [SOCIETA_3]"
    assert len(result.warnings) == 1
    assert "[PERSONA_99], [SOCIETA_3]" in result.warnings[0]
    assert "Ottorino" not in result.warnings[0]


def test_altered_forms_are_warned_not_replaced() -> None:
    for altered in ("PERSONA_1", "[Persona 1]", "[PERSONA_01]"):
        result = reidentify(f"vedi {altered}", MAPPING)
        assert altered in result.text and "Ottorino" not in result.text
        assert result.warnings, altered
    assert any("non riconosciuto" in w for w in reidentify("vedi PERSONA_1", MAPPING).warnings)


def test_plain_text_has_no_warnings() -> None:
    result = reidentify("Nessun segnaposto qui [1] e [A_1]", MAPPING)
    assert result.text == "Nessun segnaposto qui [1] e [A_1]" and result.warnings == []


def test_removed_values_are_not_tokens_and_untouched() -> None:
    # F-12 "remove": the real value is already in the payload, so the mapping has no entry.
    result = reidentify("Rossi Mario ha scritto", [])
    assert result.text == "Rossi Mario ha scritto" and result.warnings == []
