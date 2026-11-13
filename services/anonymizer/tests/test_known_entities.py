"""Known entities of the conversation (F-14, plan 006 D9): reuse without collisions."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.models import MAX_KNOWN_ENTITIES, AnalyzeRequest, KnownEntity
from llw_anonymizer.pipeline import analyze
from llw_anonymizer.pseudonymize import PseudonymizationError, pseudonymize


class NoModel:
    def predict(self, text: str) -> list[Span]:
        return []


def _known(type_: EntityType, value: str, pseudonym: str) -> KnownEntity:
    return KnownEntity(type=type_, value=value, pseudonym=pseudonym)


def test_known_pseudonym_is_reused_and_new_names_do_not_collide() -> None:
    known = [_known(EntityType.PERSONA, "Mario Rossi", "[PERSONA_3]")]
    text = "Ieri Mario Rossi ha incontrato l'Avv. Luca Bianchi."
    result = analyze(text, known, NoModel())
    assert result.pseudonymized_text == "Ieri [PERSONA_3] ha incontrato l'Avv. [PERSONA_4]."
    mapping = {m.pseudonym: m.value for m in result.mapping}
    assert mapping == {"[PERSONA_3]": "Mario Rossi", "[PERSONA_4]": "Luca Bianchi"}


def test_known_values_are_found_case_and_space_insensitive() -> None:
    known = [_known(EntityType.SOCIETA, "Alfa Costruzioni", "[SOCIETA_2]")]
    text = "la ALFA   costruzioni ha pagato; alfa costruzioni conferma"
    result = analyze(text, known, NoModel())
    assert result.pseudonymized_text == "la [SOCIETA_2] ha pagato; [SOCIETA_2] conferma"


def test_known_values_respect_word_boundaries() -> None:
    known = [_known(EntityType.PERSONA, "Neri", "[PERSONA_1]")]
    result = analyze("i Neri e i Nerini", known, NoModel())
    assert result.pseudonymized_text == "i [PERSONA_1] e i Nerini"


def test_reduced_form_links_to_a_known_full_name() -> None:
    known = [_known(EntityType.PERSONA, "Mario Rossi", "[PERSONA_7]")]
    result = analyze("Ha parlato il Sig. M. Rossi.", known, NoModel())
    assert result.pseudonymized_text == "Ha parlato il Sig. [PERSONA_7]."


def test_numbering_starts_after_text_tokens_and_known_ones() -> None:
    known = [_known(EntityType.CF, "RSSMRA85T10A562S", "[CF_2]")]
    text = "gia [CF_5] e nuovo MRTMTT91D08F205J"
    result = analyze(text, known, NoModel())
    assert result.pseudonymized_text == "gia [CF_5] e nuovo [CF_6]"


def test_known_entity_validation() -> None:
    with pytest.raises(ValidationError):
        KnownEntity.model_validate({"type": "PERSON", "value": "x", "pseudonym": "[PERSONA_1]"})
    with pytest.raises(ValidationError):
        KnownEntity.model_validate({"type": "PERSONA", "value": "x", "pseudonym": "[CF_1]"})
    with pytest.raises(ValidationError):
        KnownEntity.model_validate({"type": "PERSONA", "value": "x", "pseudonym": "PERSONA_1"})
    with pytest.raises(ValidationError):
        KnownEntity.model_validate(
            {"type": "PERSONA", "value": "x" * 301, "pseudonym": "[PERSONA_1]"}
        )
    with pytest.raises(ValidationError):
        KnownEntity.model_validate({"type": "PERSONA", "value": "", "pseudonym": "[PERSONA_1]"})
    ok = KnownEntity.model_validate({"type": "PERSONA", "value": "x", "pseudonym": "[PERSONA_12]"})
    assert ok.type is EntityType.PERSONA


def test_too_many_known_entities() -> None:
    item = {"type": "CF", "value": "x", "pseudonym": "[CF_1]"}
    with pytest.raises(ValidationError):
        AnalyzeRequest.model_validate(
            {
                "text": "t",
                "conversation_id": "c",
                "known_entities": [item] * (MAX_KNOWN_ENTITIES + 1),
            }
        )


def test_pseudonymizer_rejects_inconsistent_known_pseudonyms() -> None:
    class Raw:
        type = EntityType.PERSONA
        value = "Mario Rossi"
        pseudonym = "[CF_1]"

    with pytest.raises(PseudonymizationError):
        pseudonymize("Mario Rossi", [], [Raw()])


def test_known_entity_repr_has_no_value() -> None:
    entity = _known(EntityType.PERSONA, "Valore Segreto", "[PERSONA_1]")
    if "Valore Segreto" in repr(entity) or "Valore Segreto" in str(entity):
        pytest.fail("valore nel repr")
