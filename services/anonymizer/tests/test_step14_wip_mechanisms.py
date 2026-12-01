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


# -- second group of follow-ups ------------------------------------------------------------------
def test_surname_with_initials_typed_as_company_is_a_person() -> None:
    assert _post("il preposto Vezzoli F. era", "Vezzoli F.", "ORG") == [("PERSONA", "Vezzoli F.")]
    assert _post("l'assicurato Moroni A.C. ha", "Moroni A.C.", "ORG") == [
        ("PERSONA", "Moroni A.C.")
    ]
    assert _post("la Rossi & C. paga", "Rossi & C.", "ORG") == [("SOCIETA", "Rossi & C.")]


def test_double_period_after_initials_closes_the_sentence() -> None:
    assert _post("assicurato Moroni A.C..", "Moroni A.C..", "FULLNAME") == [
        ("PERSONA", "Moroni A.C.")
    ]


def test_trade_names_ending_in_eria_or_ificio() -> None:
    assert _firms("pagamento a Gioielleria Ferro & Figli di Vicenza") == [
        "Gioielleria Ferro & Figli di Vicenza"
    ] or _firms("pagamento a Gioielleria Ferro & Figli di Vicenza") == ["Gioielleria Ferro & Figli"]
    assert _firms("la Segheria Valle Brembana consegna") == ["Segheria Valle Brembana"]
    assert _firms("il Panificio Alfa Beta chiude") == ["Panificio Alfa Beta"]
    assert _firms("la Cancelleria Fallimentare del Tribunale") == []
    assert _firms("una gioielleria in centro") == []


def test_keywords_in_other_languages_and_connectors() -> None:
    assert _firms("la Kanzlei Mitterhofer Pichler ha") == ["Kanzlei Mitterhofer Pichler"]
    assert _firms("presso la Caisse Mutuelle des Garrigues pour") == [
        "Caisse Mutuelle des Garrigues"
    ]
    assert _firms("au nom de la société Domaine des Trois Chênes SCEA, dont") == [
        "Domaine des Trois Chênes SCEA"
    ]


def test_company_name_split_at_a_line_break() -> None:
    assert _firms("era della Agri-\ncola Delta Po soc. coop. e") == [
        "Agri-\ncola Delta Po soc. coop."
    ]


def test_police_units_are_not_companies() -> None:
    assert _firms("sentito dalla Squadra Mobile di Reggio Calabria") == []


def test_birth_dates_with_foreign_month_names_and_contexts() -> None:
    from llw_anonymizer.rules import detect

    def dates(text: str) -> list[str]:
        return [text[s.start : s.end] for s in detect(text) if s.type.value == "DATA_NASCITA"]

    assert dates("born in Sanremo on 22 March 1966, tax") == ["22 March 1966"]
    assert dates("nato a Parigi il 22 mars 1966") == ["22 mars 1966"]
    assert dates("geboren am 22. März 1966 in Bozen") == ["22. März 1966"]
    assert dates("ne ha parlato il 22 March 1966") == []
    assert dates("la riunione del 22 March 1966") == []


def test_particle_after_a_title_is_not_a_name() -> None:
    from llw_anonymizer.rules import names

    text = "GIUDICE DI PACE DI LECCE"
    assert names.find(text) == []
    text = "Avv. Di Bartolo firma"
    assert [text[s.start : s.end] for s in names.find(text)] == ["Di Bartolo"]


def test_two_word_company_sharing_a_surname_with_a_person_is_the_same_person() -> None:
    from llw_anonymizer.pipeline import _retype_reduced_people

    text = "Pedrali F. e Pedrali Faustino. La Alfa Beta."
    spans = [
        Span(EntityType.PERSONA, 0, 10, 0.9, "model"),
        Span(EntityType.SOCIETA, 13, 28, 0.9, "model"),
        Span(EntityType.SOCIETA, 33, 42, 0.9, "model"),
    ]
    out = _retype_reduced_people(text, spans, [])
    assert [s.type for s in out] == [EntityType.PERSONA, EntityType.PERSONA, EntityType.SOCIETA]


INFORMAL = (
    "ciao ivana, ho sentito gianpaolo rossi e dice che le chiavi le ha ancora il marino, "
    "quello della ditta di sotto. non so se ci sono ancora i soldi per pagare la cena di sabato.\n"
    "il vino lo porta ugo, ovviamente, poi vediamo che cosa serve ancora per la serata di domani\n"
    "ugo\n--\nugo.riva@example.net"
)


def test_lower_case_names_are_marked_in_informal_text() -> None:
    from llw_anonymizer.pipeline import _is_informal, _name_parts

    assert _is_informal(INFORMAL)
    start = INFORMAL.index("gianpaolo")
    spans = [Span(EntityType.PERSONA, start, start + 15, 0.9, "model")]
    marked = {INFORMAL[s.start : s.end] for s in _name_parts(INFORMAL, spans, [])}
    assert "rossi" in marked  # a name of the person found in full, in lower case
    assert "ugo" in marked  # a part of the address "ugo.riva@"
    assert "marino" not in marked


def test_lower_case_names_are_not_marked_in_normal_text() -> None:
    from llw_anonymizer.pipeline import _is_informal, _name_parts

    text = "Il sig. Mario Ferro ha comprato un cancello in ferro. Il Ferro ha pagato. " * 6
    assert not _is_informal(text)
    spans = [Span(EntityType.PERSONA, 8, 19, 0.9, "model")]
    found = {text[s.start : s.end] for s in _name_parts(text, spans, [])}
    assert "ferro" not in found
    assert "Ferro" in found


def test_owner_after_a_company_rule_span_joins_it() -> None:
    text = "la Lucana Ferramenta di Lo Bue Settimo vende"
    rule = Span(EntityType.SOCIETA, 3, 30, 0.9, "rule")
    person = Span(EntityType.PERSONA, 30, 38, 0.9, "model")
    out = _merge_company_pieces(text, [rule, person])
    assert [text[s.start : s.end] for s in out] == ["Lucana Ferramenta di Lo Bue Settimo"]


def test_pipeline_helpers_stay_linear_on_pathological_text() -> None:
    import time

    from llw_anonymizer.pipeline import _initialed_people, _is_informal, _name_parts

    for text in (
        "a.b@" * 25_000,
        "ab " * 33_000,
        "Ab-\n" * 25_000,
        "x" * 100_000,
        "ciao " * 20_000,
        "chiedi a " * 11_000,
        "ps, " * 25_000,
        "ciao" + " " * 100_000,
        "ditta " * 16_000,
        "fratello di " * 8_000,
        "ditta " + "a " * 50_000,
        "zia " + "x" * 100_000,
        "ditta di " * 11_000,
        "Rossi D. " * 11_000,
        "Rossi\nD. " * 11_000,
        "D. De " * 16_000,
        "Alfa " * 20_000 + "Associati",
        "(Alfa Beta Gamma Delta Epsilon " * 3_000,
        " (A" + " B" * 50_000,
    ):
        started = time.perf_counter()
        _is_informal(text)
        _name_parts(text, [], [])
        _initialed_people(text, [])
        assert time.perf_counter() - started < 2.0


def test_iban_holder_and_firm_tail_stay_linear_on_pathological_text() -> None:
    import time

    from llw_anonymizer.pipeline import _iban_holders

    started = time.perf_counter()
    unit = "IT60 (Alfa Beta Gamma Delta) "
    text = unit * 3_000
    ibans = [
        Span(EntityType.IBAN, i * len(unit), i * len(unit) + 4, 1.0, "rule") for i in range(3_000)
    ]
    assert len(_iban_holders(text, ibans)) == 3_000
    firms = [Span(EntityType.SOCIETA, i * 6, i * 6 + 4, 0.9, "model") for i in range(16_000)]
    _complete_hyphenation("Alfa " * 16_000 + "Associati", firms)
    assert time.perf_counter() - started < 2.0


# -- last tuning round (owner decision of 2026-11-20) --------------------------------------------
def test_trade_words_make_a_two_word_person_a_company() -> None:
    assert _post("l'impresa Edil Basile ha", "Edil Basile", "FULLNAME") == [
        ("SOCIETA", "Edil Basile")
    ]
    assert _post("la cantina Abbate Vini e", "Abbate Vini", "FULLNAME") == [
        ("SOCIETA", "Abbate Vini")
    ]
    assert _post("il sig. Mario Basile ha", "Mario Basile", "FULLNAME") == [
        ("PERSONA", "Mario Basile")
    ]
    assert _post("il sig. Basile ha", "Basile", "FULLNAME") == [("PERSONA", "Basile")]


def test_foreign_registers_are_not_people() -> None:
    assert (
        _post("registered with the Kamer van Koophandel under", "Kamer van Koophandel", "FULLNAME")
        == []
    )


def test_greeting_and_address_cues_mark_lower_case_names_in_informal_text() -> None:
    from llw_anonymizer.pipeline import _name_parts

    text = (
        "ciao ivana, ho sentito il tuo amico e dice che le chiavi le ha ancora in ufficio, "
        "quello della ditta di sotto. non so se ci sono ancora i soldi per pagare la cena.\n"
        "ps giuseppe della banca non sa niente, chiedi a ottone se serve altro per domani. "
        "ciao a tutti e grazie mille per tutto quello che fate ogni giorno qui da noi"
    )
    spans = [Span(EntityType.PERSONA, 0, 1, 0.9, "model")]
    marked = {text[s.start : s.end] for s in _name_parts(text, spans, [])}
    assert {"ivana", "giuseppe", "ottone"} <= marked
    assert "tutti" not in marked


def test_trade_word_company_is_not_retyped_as_the_person_who_owns_it() -> None:
    from llw_anonymizer.pipeline import _retype_reduced_people

    text = "Il sig. Basile Donato, titolare della Edil Basile, e Il Basile Alfa."
    spans = [
        _model_span(text, "Basile Donato", EntityType.PERSONA),
        _model_span(text, "Edil Basile", EntityType.SOCIETA),
    ]
    assert _retype_reduced_people(text, spans, [])[1].type is EntityType.SOCIETA


def test_person_name_inside_a_longer_company_does_not_split_it() -> None:
    from llw_anonymizer.pipeline import _name_parts

    text = "Il sig. Basile Donato e titolare della Edil Basile; Basile paga."
    spans = [
        Span(EntityType.PERSONA, 8, 21, 1.0, "rule"),
        _model_span(text, "Edil Basile", EntityType.SOCIETA),
    ]
    inside = text.index("Edil Basile")
    marked = [(s.start, s.end) for s in _name_parts(text, spans, [])]
    assert (text.index("Basile paga"), text.index("Basile paga") + 6) in marked
    assert all(not (inside <= a and b <= inside + 11) for a, b in marked)


def test_model_address_that_repeats_a_person_name_is_that_person() -> None:
    from llw_anonymizer.pipeline import _retype_reduced_people

    text = "De Simoni Ilario e Di Gregorio Iolanda in De Simoni, stessa residenza."
    last = text.rindex("De Simoni")
    spans = [
        Span(EntityType.PERSONA, 0, 16, 0.9, "model"),
        Span(EntityType.INDIRIZZO, last, last + 9, 0.6, "model"),
    ]
    assert _retype_reduced_people(text, spans, [])[1].type is EntityType.PERSONA
    street = "Via Simoni 3, 20100 Milano e De Simoni Ilario"
    spans = [
        Span(EntityType.PERSONA, 31, 47, 0.9, "model"),
        Span(EntityType.INDIRIZZO, 0, 28, 0.9, "model"),
    ]
    assert _retype_reduced_people(street, spans, [])[1].type is EntityType.INDIRIZZO


def test_associates_close_a_firm_name_even_split_at_a_line_break() -> None:
    text = "Studio Mantegazza & Righini Avvocati As-\nsociati - Milano; Rossi & Verdi Associati."
    firm = _model_span(text, "Studio Mantegazza & Righini Avvocati", EntityType.SOCIETA)
    second = _model_span(text, "Rossi & Verdi", EntityType.SOCIETA)
    out = _complete_hyphenation(text, [firm, second])
    assert [text[s.start : s.end] for s in out] == [
        "Studio Mantegazza & Righini Avvocati As-\nsociati",
        "Rossi & Verdi Associati",
    ]


def test_name_in_brackets_after_an_iban_is_its_holder() -> None:
    from llw_anonymizer.pipeline import _iban_holders

    ibans = ("DE21 2905 0101 0001 2345 67", "IT60 X 05428 11101", "BE65 9990 0123 4596")
    holders = ("(Seeberger)", "(Konto Alfa SLB)", "(BIC TESTBEBB)")
    text = " o ".join(f"{i} {h}" for i, h in zip(ibans, holders, strict=True))
    spans = [_model_span(text, i, EntityType.IBAN) for i in ibans]
    found = [text[s.start : s.end] for s in _iban_holders(text, spans)]
    assert found == ["Seeberger", "Alfa SLB"]
    taken = [*spans, _model_span(text, "Seeberger", EntityType.PERSONA)]
    assert [text[s.start : s.end] for s in _iban_holders(text, taken)] == ["Alfa SLB"]


def test_surname_with_an_initial_is_a_person_but_saints_and_articles_are_not() -> None:
    from llw_anonymizer.pipeline import _initialed_people

    text = "Manodopera Furlanetto D. | firma C. Lo Bue | nato a Monte S. Savino, Articolo C. 5"
    found = [text[s.start : s.end] for s in _initialed_people(text, [])]
    assert found == ["Furlanetto D.", "C. Lo Bue"]
    covered = [_model_span(text, "Furlanetto D.", EntityType.PERSONA)]
    assert [text[s.start : s.end] for s in _initialed_people(text, covered)] == ["C. Lo Bue"]


def test_owner_and_kinship_cues_mark_lower_case_names_in_informal_text() -> None:
    from llw_anonymizer.pipeline import _name_parts

    base = INFORMAL.replace("il marino", "qualcuno")
    text = base + "\nla ditta dei gelati di ferretti e il fratello di bianchi.\n"
    text += "la cantina di fazio.\n"
    spans = [Span(EntityType.PERSONA, 0, 1, 0.9, "model")]
    marked = {text[s.start : s.end] for s in _name_parts(text, spans, [])}
    assert {"ferretti", "bianchi"} <= marked
    assert "fazio" not in marked
