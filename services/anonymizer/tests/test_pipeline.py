"""Analysis pipeline with a fake NER backend (plan 006, step 10)."""

from __future__ import annotations

import re

import pytest

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.pipeline import AnalysisError, AnalysisResult, analyze

CF = "RSSMRA85T10A562S"


class FakeBackend:
    """Marks the given literal values with the given type (first occurrence only)."""

    def __init__(self, values: dict[str, EntityType] | None = None, fail: bool = False) -> None:
        self.values = values or {}
        self.fail = fail
        self.calls = 0

    def predict(self, text: str) -> list[Span]:
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        spans = []
        for value, type_ in self.values.items():
            match = re.search(re.escape(value), text)
            if match:
                spans.append(Span(type_, match.start(), match.end(), 0.95, "model"))
        return spans


class BadBackend:
    def predict(self, text: str) -> list[Span]:
        return [Span(EntityType.PERSONA, 0, len(text) + 5, 0.9, "model")]


def _tokens(result: AnalysisResult) -> list[str]:
    return re.findall(r"\[[A-Z_]+_[0-9]+\]", result.pseudonymized_text)


def test_name_variants_share_one_pseudonym() -> None:
    text = (
        "Mario Rossi conferma. ROSSI MARIO firma. L'Avv. Mario Rossi assiste. "
        "Rossi Mario paga. M. Rossi conclude."
    )
    backend = FakeBackend(
        {
            "Mario Rossi": EntityType.PERSONA,  # the titled occurrence comes from the rules
            "ROSSI MARIO": EntityType.PERSONA,
            "Rossi Mario": EntityType.PERSONA,
            "M. Rossi": EntityType.PERSONA,
        }
    )
    result = analyze(text, [], backend)
    persons = [t for t in _tokens(result) if t.startswith("[PERSONA")]
    assert len(persons) == 5 and set(persons) == {"[PERSONA_1]"}
    assert [(m.pseudonym, m.value) for m in result.mapping if m.type == "PERSONA"] == [
        ("[PERSONA_1]", "Mario Rossi")
    ]


def test_ambiguous_reduced_form_gets_its_own_pseudonym() -> None:
    text = "Mario Rossi e Marco Rossi. Poi M. Rossi."
    backend = FakeBackend(
        {
            "Mario Rossi": EntityType.PERSONA,
            "Marco Rossi": EntityType.PERSONA,
            "M. Rossi": EntityType.PERSONA,
        }
    )
    result = analyze(text, [], backend)
    assert result.pseudonymized_text == "[PERSONA_1] e [PERSONA_2]. Poi [PERSONA_3]."


def test_cf_inside_a_model_span_stays_a_cf() -> None:
    text = f"Il sig. Mario {CF} Rossi."
    backend = FakeBackend({f"Mario {CF} Rossi": EntityType.PERSONA})
    result = analyze(text, [], backend)
    types = [(s.type, s.source) for s in result.spans]
    assert (EntityType.CF, "rule") in types
    assert result.pseudonymized_text.count("[CF_1]") == 1


def test_propagation_masks_occurrences_the_model_missed() -> None:
    text = "Bianchi Luca ha firmato. Il giorno dopo Bianchi Luca e tornato."
    backend = FakeBackend({"Bianchi Luca": EntityType.PERSONA})  # first occurrence only
    result = analyze(text, [], backend)
    assert "Bianchi" not in result.pseudonymized_text
    assert _tokens(result) == ["[PERSONA_1]", "[PERSONA_1]"]


def test_short_values_are_not_propagated() -> None:
    text = "Rai e poi Rai ancora"
    backend = FakeBackend({"Rai": EntityType.SOCIETA})
    result = analyze(text, [], backend)
    assert result.pseudonymized_text == "[SOCIETA_1] e poi Rai ancora"


def test_rules_and_model_are_both_called() -> None:
    backend = FakeBackend()
    result = analyze(f"codice {CF}", [], backend)
    assert backend.calls == 1
    assert result.pseudonymized_text == "codice [CF_1]"
    assert result.model_ms >= 0


def test_backend_failure_becomes_an_analysis_error_without_message() -> None:
    with pytest.raises(AnalysisError) as info:
        analyze("Mario Rossi", [], FakeBackend(fail=True))
    assert str(info.value) == ""
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_spans_outside_the_text_are_an_error() -> None:
    with pytest.raises(AnalysisError):
        analyze("Mario Rossi", [], BadBackend())


def test_rules_failure_becomes_an_analysis_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from llw_anonymizer import rules

    def broken(text: str) -> list[Span]:
        raise rules.RulesError()

    monkeypatch.setattr(rules, "detect", broken)
    with pytest.raises(AnalysisError):
        analyze("Mario Rossi", [], FakeBackend())


def test_model_spans_are_marked_as_model() -> None:
    text = "Alfa Costruzioni ha vinto"
    result = analyze(text, [], FakeBackend({"Alfa Costruzioni": EntityType.SOCIETA}))
    assert [(s.type, s.source) for s in result.spans] == [(EntityType.SOCIETA, "model")]


def test_repr_has_no_values() -> None:
    text = "Mario Rossi"
    result = analyze(text, [], FakeBackend({"Mario Rossi": EntityType.PERSONA}))
    for rendered in (repr(result), str(result), f"{result}"):
        if "Mario" in rendered or "Rossi" in rendered:
            pytest.fail("valore nel repr del risultato")


# -- step 14: reduced forms, name parts, adjacent pieces ------------------------------------------
def test_surname_typed_as_company_becomes_a_person() -> None:
    text = "Mario Coppola ha firmato. Poi la Coppola ha parlato."

    class CompanyCoppola:
        def predict(self, text: str) -> list[Span]:
            last = text.rindex("Coppola")
            return [
                Span(EntityType.PERSONA, 0, 13, 0.9, "model"),
                Span(EntityType.SOCIETA, last, last + 7, 0.9, "model"),
            ]

    result = analyze(text, [], CompanyCoppola())
    assert result.pseudonymized_text == "[PERSONA_1] ha firmato. Poi la [PERSONA_1] ha parlato."


def test_company_shaped_value_is_not_retyped() -> None:
    from llw_anonymizer.pipeline import _retype_reduced_people

    text = "Mario Rossi e Rossi S.r.l."
    spans = [
        Span(EntityType.PERSONA, 0, 11, 0.9, "model"),
        Span(EntityType.SOCIETA, 14, 26, 0.9, "model"),
    ]
    assert _retype_reduced_people(text, spans, [])[1].type is EntityType.SOCIETA
    lone = [
        Span(EntityType.PERSONA, 0, 11, 0.9, "model"),
        Span(EntityType.SOCIETA, 14, 19, 0.9, "model"),
    ]
    assert _retype_reduced_people(text, lone, [])[1].type is EntityType.PERSONA


def test_initials_and_particles_join_the_person() -> None:
    text = "Ieri Giulia Di Bartolo. Oggi G. Di Bartolo e Bartolo G. firmano."
    result = analyze(text, [], FakeBackend({"Giulia Di Bartolo": EntityType.PERSONA}))
    assert result.pseudonymized_text == "Ieri [PERSONA_1]. Oggi [PERSONA_1] e [PERSONA_1] firmano."


def test_name_parts_need_a_capital_letter() -> None:
    text = "Luca Ferro paga. Il cancello in ferro e di Ferro."
    result = analyze(text, [], FakeBackend({"Luca Ferro": EntityType.PERSONA}))
    assert result.pseudonymized_text == "[PERSONA_1] paga. Il cancello in ferro e di [PERSONA_1]."


def test_adjacent_rule_and_model_pieces_are_one_person() -> None:
    text = "Il sig. Alessia Gentile ha firmato."
    result = analyze(text, [], FakeBackend({"Gentile": EntityType.PERSONA}))
    assert result.pseudonymized_text == "Il sig. [PERSONA_1] ha firmato."
    assert [m.value for m in result.mapping] == ["Alessia Gentile"]
