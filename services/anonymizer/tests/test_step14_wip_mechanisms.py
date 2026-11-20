"""Plan 006, step 14 follow-ups: closing periods, particles, foreign forms, bodies by keyword,
hyphenated names and company pieces (synthetic text)."""

from __future__ import annotations

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.ner.labels import LabelMap
from llw_anonymizer.ner.postprocess import TokenPrediction, to_spans
from llw_anonymizer.pipeline import (
    _complete_hyphenation,
    _extend_people,
    _merge_company_pieces,
)
from llw_anonymizer.rules import companies

LABELS = LabelMap.from_lock({"ORG": "SOCIETA", "FULLNAME": "PERSONA"}, ())


def _model(text: str, value: str, label: str) -> list[TokenPrediction]:
    start = text.index(value)
    return [TokenPrediction(start, start + len(value), f"B-{label}", 0.99)]


def _post(text: str, value: str, label: str) -> list[tuple[str, str]]:
    return [
        (s.type.value, text[s.start : s.end])
        for s in to_spans(text, _model(text, value, label), LABELS)
    ]


def _firms(text: str) -> list[str]:
    return [text[s.start : s.end] for s in companies.find(text)]


def _model_span(text: str, value: str, type_: EntityType) -> Span:
    start = text.index(value)
    return Span(type_, start, start + len(value), 0.95, "model")


# -- post-processing -----------------------------------------------------------------------------
def test_closing_period_is_not_part_of_the_span() -> None:
    text = "Ha scritto Crippa & Vergani. Poi altro."
    assert _post(text, "Crippa & Vergani.", "ORG") == [("SOCIETA", "Crippa & Vergani")]


def test_period_of_an_abbreviation_stays_in_the_span() -> None:
    assert _post("la Alfa S.p.A. paga", "Alfa S.p.A.", "ORG") == [("SOCIETA", "Alfa S.p.A.")]
    assert _post("la Alfa Inc. paga", "Alfa Inc.", "ORG") == [("SOCIETA", "Alfa Inc.")]
    assert _post("il sig. Rossi M. paga", "Rossi M.", "FULLNAME") == [("PERSONA", "Rossi M.")]


def test_period_after_a_dotless_legal_form_closes_the_sentence() -> None:
    assert _post("Contratto con Alfa Beta srl.", "Alfa Beta srl.", "ORG") == [
        ("SOCIETA", "Alfa Beta srl")
    ]


def test_particles_alone_are_not_a_person() -> None:
    assert _post("la casa del Rossi", "del", "FULLNAME") == []
    assert _post("la casa del Rossi", "Rossi", "FULLNAME") == [("PERSONA", "Rossi")]


def test_tiny_lowercase_company_noise_is_dropped() -> None:
    assert _post("il Sig. Un. paga", "Un.", "ORG") == []
    assert _post("la RAI paga", "RAI", "ORG") == [("SOCIETA", "RAI")]


def test_more_public_bodies_are_not_companies() -> None:
    for body in ("Azienda Sanitaria Locale", "Consorzio di Bonifica Alfa", "Squadra Mobile"):
        text = f"Intervenne la {body} ieri."
        assert _post(text, body, "ORG") == []


# -- company rules -------------------------------------------------------------------------------
def test_foreign_legal_forms() -> None:
    assert _firms("la Alfa Beta GmbH paga") == ["Alfa Beta GmbH"]
    assert _firms("con Gamma Holdings Ltd. e altri") == ["Gamma Holdings Ltd."]
    assert _firms("la Delta Foods Inc. di Boston") == ["Delta Foods Inc."]
    assert _firms("Epsilon Technologies B.V. ha") == ["Epsilon Technologies B.V."]


def test_status_of_a_company_in_liquidation_stays_in_the_name() -> None:
    assert _firms("la Alfa Beta S.p.A. in liquidazione giudiziale paga") == [
        "Alfa Beta S.p.A. in liquidazione giudiziale"
    ]
    assert _firms("la Gamma S.r.l. in liquidazione volontaria paga") == [
        "Gamma S.r.l. in liquidazione volontaria"
    ]


def test_dotless_form_before_the_closing_period() -> None:
    assert _firms("Contratto con Alfa Beta srl. Poi altro.") == ["Alfa Beta srl"]


def test_lowercase_ditta_is_not_part_of_the_name() -> None:
    assert _firms("la ditta Edilponteggi di Vezzoli Fulvio ha lavorato") == [
        "Edilponteggi di Vezzoli Fulvio"
    ]
    assert _firms("Ditta Alfa Beta ha lavorato") == ["Ditta Alfa Beta"]


def test_private_bodies_named_by_a_keyword() -> None:
    assert _firms("la Cooperativa Sociale Alfa Beta ha") == ["Cooperativa Sociale Alfa Beta"]
    assert _firms("presso la Tenuta Gamma Delta, in zona") == ["Tenuta Gamma Delta"]
    assert _firms("il Condominio Prova 3 ha") == ["Condominio Prova 3"]
    assert _firms("la Fondazione Via Roma e") == []  # an address, not a body
    assert _firms("il Consorzio di bonifica") == []


def test_public_bodies_by_keyword_are_left_alone() -> None:
    assert _firms("il Consorzio Comune di Prova paga") == []


# -- pipeline ------------------------------------------------------------------------------------
def test_hyphenated_initials_join_the_person() -> None:
    text = "Ieri Lemaire J.-B. ha firmato."
    span = _model_span(text, "Lemaire", EntityType.PERSONA)
    out = _extend_people(text, [span])
    assert text[out[0].start : out[0].end] == "Lemaire J.-B."


def test_name_split_at_a_line_break_is_one_entity() -> None:
    text = "Il sig. Pasqui-\nelli Marco paga."
    first = _model_span(text, "Pasqui", EntityType.PERSONA)
    out = _complete_hyphenation(text, [first])
    assert text[out[0].start : out[0].end] == "Pasqui-\nelli"
    second = _model_span(text, "elli", EntityType.PERSONA)
    out = _complete_hyphenation(text, [second])
    assert text[out[0].start : out[0].end] == "Pasqui-\nelli"


def test_hyphenation_does_not_touch_other_types() -> None:
    text = "con Pasqui-\nelli paga"
    span = _model_span(text, "Pasqui", EntityType.RG)
    assert _complete_hyphenation(text, [span]) == [span]


def test_company_pieces_typed_differently_are_one_company() -> None:
    text = "la Gioielleria Ferro & Figli vende"
    spans = [
        _model_span(text, "Gioielleria", EntityType.SOCIETA),
        _model_span(text, "Ferro", EntityType.PERSONA),
        _model_span(text, "& Figli", EntityType.SOCIETA),
    ]
    out = _merge_company_pieces(text, spans)
    assert [(s.type, text[s.start : s.end]) for s in out] == [
        (EntityType.SOCIETA, "Gioielleria Ferro & Figli")
    ]


def test_owner_after_di_joins_the_company() -> None:
    text = "la Ferramenta di Lo Bue Settimo vende"
    spans = [
        _model_span(text, "Ferramenta di Lo Bue", EntityType.SOCIETA),
        _model_span(text, "Settimo", EntityType.PERSONA),
    ]
    out = _merge_company_pieces(text, spans)
    assert [text[s.start : s.end] for s in out] == ["Ferramenta di Lo Bue Settimo"]


def test_unrelated_company_and_person_stay_apart() -> None:
    text = "la Alfa Beta Rossi Mario vende"
    spans = [
        _model_span(text, "Alfa Beta", EntityType.SOCIETA),
        _model_span(text, "Rossi Mario", EntityType.PERSONA),
    ]
    assert _merge_company_pieces(text, spans) == spans
