"""Stable pseudonymization within a text."""

import pytest

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.pseudonymize import (
    PseudonymizationError,
    normalize,
    pseudonymize,
)
from llw_anonymizer.rules import detect

CF = "RSSMRA85T10A562S"
IBAN = "IT60X0542811101000000123456"
IBAN_SPACED = "IT60 X054 2811 1010 0000 0123 456"
IBAN_OTHER = "DE89370400440532013000"


def _run(text: str) -> str:
    return pseudonymize(text, detect(text)).text


def test_same_cf_in_different_case_gets_the_same_pseudonym() -> None:
    assert _run(f"A {CF} B {CF.lower()} C") == "A [CF_1] B [CF_1] C"


def test_different_ibans_get_different_pseudonyms() -> None:
    assert _run(f"{IBAN} e {IBAN_OTHER}") == "[IBAN_1] e [IBAN_2]"


def test_same_iban_with_and_without_spaces() -> None:
    assert _run(f"{IBAN} poi {IBAN_SPACED}") == "[IBAN_1] poi [IBAN_1]"


def test_numbering_is_per_type_in_order_of_appearance() -> None:
    other_cf = "MRTMTT91D08F205J"
    assert _run(f"{other_cf} {IBAN} {CF}") == "[CF_1] [IBAN_1] [CF_2]"


def test_existing_tokens_do_not_collide() -> None:
    assert _run(f"come [CF_3] ma {CF}") == "come [CF_3] ma [CF_4]"


def test_output_is_deterministic() -> None:
    text = f"{CF} {IBAN} {CF.lower()}"
    assert _run(text) == _run(text)


def test_masked_text_contains_no_value() -> None:
    text = f"cf {CF} iban {IBAN} fine"
    out = _run(text)
    for value in (CF, IBAN):
        if value in out:
            pytest.fail("valore in chiaro nel testo pseudonimizzato")


def test_mapping_has_one_entry_per_pseudonym() -> None:
    text = f"{CF} {CF.lower()} {IBAN}"
    result = pseudonymize(text, detect(text))
    assert [(m.pseudonym, m.type, m.value) for m in result.mapping] == [
        ("[CF_1]", "CF", CF),
        ("[IBAN_1]", "IBAN", IBAN),
    ]


def test_inconsistent_spans_raise_without_message() -> None:
    for spans in (
        [Span(EntityType.CF, 0, 99, 1.0)],
        [Span(EntityType.CF, 0, 5, 1.0), Span(EntityType.IBAN, 3, 8, 1.0)],
        [Span(EntityType.CF, 4, 4, 1.0)],
    ):
        with pytest.raises(PseudonymizationError) as info:
            pseudonymize("abcdefghij", spans)
        assert str(info.value) == "" and info.value.__cause__ is None


def test_empty_spans_leave_the_text_unchanged() -> None:
    assert pseudonymize("nulla da fare", []).text == "nulla da fare"


def test_normalization_rules() -> None:
    assert normalize(EntityType.CF, "rss mra-85t10a562s") == CF
    assert normalize(EntityType.PIVA, "123 456.78903") == "12345678903"
    assert normalize(EntityType.EMAIL, "Mario@Example.COM") == "mario@example.com"
    assert normalize(EntityType.TELEFONO, "+39 333 1234567") == "3331234567"
    assert normalize(EntityType.TELEFONO, "0039 333-1234567") == "3331234567"
    assert normalize(EntityType.TELEFONO, "00 39 333 1234567") == "3331234567"
    assert normalize(EntityType.RG, "1234/25") == "1234/2025"
    assert normalize(EntityType.RG, "1234/85") == "1234/1985"
    assert normalize(EntityType.DATA_NASCITA, "1° gennaio 1975") == "1975-01-01"
    assert normalize(EntityType.DATA_NASCITA, "01/01/1975") == "1975-01-01"
    assert normalize(EntityType.TARGA, "ab 123 cd") == "AB123CD"


# -- plan 006, step 10: known entities and reduced forms -----------------------------------------
def test_reduced_form_before_the_full_name_maps_to_the_full_value() -> None:
    text = "M. Rossi e poi Mario Rossi"
    spans = [Span(EntityType.PERSONA, 0, 8, 0.9), Span(EntityType.PERSONA, 15, 26, 0.9)]
    result = pseudonymize(text, spans)
    assert result.text == "[PERSONA_1] e poi [PERSONA_1]"
    assert [(m.pseudonym, m.value) for m in result.mapping] == [("[PERSONA_1]", "Mario Rossi")]


def test_known_entities_are_reused_with_their_known_value() -> None:
    from llw_anonymizer.models import KnownEntity

    known = [KnownEntity(type=EntityType.CF, value=CF, pseudonym="[CF_4]")]
    text = f"di nuovo {CF.lower()}"
    result = pseudonymize(text, detect(text), known)
    assert result.text == "di nuovo [CF_4]"
    assert [(m.pseudonym, m.value) for m in result.mapping] == [("[CF_4]", CF)]


def test_company_without_legal_form_links_only_when_unique() -> None:
    text = "Alfa S.r.l. e poi Alfa"
    spans = [Span(EntityType.SOCIETA, 0, 11, 0.9), Span(EntityType.SOCIETA, 18, 22, 0.9)]
    assert pseudonymize(text, spans).text == "[SOCIETA_1] e poi [SOCIETA_1]"
    text = "Alfa S.r.l., Alfa S.p.A. e Alfa"
    spans = [
        Span(EntityType.SOCIETA, 0, 11, 0.9),
        Span(EntityType.SOCIETA, 13, 24, 0.9),
        Span(EntityType.SOCIETA, 27, 31, 0.9),
    ]
    assert pseudonymize(text, spans).text == "[SOCIETA_1], [SOCIETA_2] e [SOCIETA_3]"
