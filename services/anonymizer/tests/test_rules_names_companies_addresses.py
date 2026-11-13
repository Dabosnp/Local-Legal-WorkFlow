"""Support rules for PERSONA, SOCIETA and INDIRIZZO (plan 006, step 9, D17)."""

from llw_anonymizer.entities import EntityType
from llw_anonymizer.rules import addresses, companies, detect, names
from llw_anonymizer.rules.overlap import PRIORITY


def _found(text: str) -> list[tuple[str, str]]:
    return [(s.type.value, text[s.start : s.end]) for s in detect(text)]


def _only(module_find: object, text: str) -> list[str]:
    assert callable(module_find)
    return [text[s.start : s.end] for s in module_find(text)]


# -- persons ------------------------------------------------------------------------------------
def test_title_followed_by_a_name_title_out_of_the_span() -> None:
    assert _only(names.find, "l'Avv. Mario Rossi ha detto") == ["Mario Rossi"]
    assert _only(names.find, "la Dott.ssa Anna De Luca") == ["Anna De Luca"]
    assert _only(names.find, "Sig.ra GIULIA VERDI") == ["GIULIA VERDI"]
    assert _only(names.find, "avv Paolo Neri") == ["Paolo Neri"]
    assert _only(names.find, "Avv. Prof. Luca Bianchi") == ["Luca Bianchi"]
    assert _only(names.find, "Sig. M. Rossi") == ["M. Rossi"]
    assert _only(names.find, "il Sig. Rossi") == ["Rossi"]
    assert _only(names.find, "Gent.mo Sig. Dell'Ara Marco") == ["Dell'Ara Marco"]
    assert _only(names.find, "Notaio Niccolò Zappalà") == ["Niccolò Zappalà"]


def test_name_stops_at_sentence_words_and_never_takes_offices() -> None:
    assert _only(names.find, "Avv. Mario Rossi Il giorno dopo") == ["Mario Rossi"]
    assert _only(names.find, "Cons. Stato n. 1234/2021") == []
    assert _only(names.find, "Giudice di Pace di Milano") == []
    assert _only(names.find, "il Sig. Presidente") == []
    assert _only(names.find, "avvocato difensore") == []


def test_no_title_no_person() -> None:
    assert _only(names.find, "Mario Rossi ha firmato") == []
    assert _only(names.find, "Ingrid Rossi") == []


# -- companies ----------------------------------------------------------------------------------
def test_company_with_legal_form_in_the_span() -> None:
    assert _only(companies.find, "contro Alfa Costruzioni S.r.l., con sede") == [
        "Alfa Costruzioni S.r.l."
    ]
    assert _only(companies.find, "ROSSI MARIO & C. S.N.C.") == ["ROSSI MARIO & C. S.N.C."]
    assert _only(companies.find, "la Beta Servizi soc. coop. ha") == ["Beta Servizi soc. coop."]
    assert _only(companies.find, "Gamma srl") == ["Gamma srl"]
    assert _only(companies.find, "Delta Impianti S.r.l.s.") == ["Delta Impianti S.r.l.s."]
    assert _only(companies.find, "Omega Logistica S.c.a.r.l.") == ["Omega Logistica S.c.a.r.l."]
    assert _only(companies.find, "Vega S.p.A. e Nova S.a.s.") == ["Vega S.p.A.", "Nova S.a.s."]


def test_firms_and_professional_studios() -> None:
    assert _only(companies.find, "la Ditta individuale Ferri Marco") == [
        "Ditta individuale Ferri Marco"
    ]
    assert _only(companies.find, "Studio Legale Galli & Verdi") == ["Studio Legale Galli & Verdi"]
    assert _only(companies.find, "Studio Associato Conti Neri") == ["Studio Associato Conti Neri"]


def test_leading_sentence_words_are_not_part_of_the_name() -> None:
    assert _only(companies.find, "Contro Alfa S.r.l.") == ["Alfa S.r.l."]
    assert _only(companies.find, "Con la Alfa S.r.l.") == ["Alfa S.r.l."]


def test_no_legal_form_no_company() -> None:
    assert _only(companies.find, "Alfa Costruzioni ha vinto") == []
    assert _only(companies.find, "il Tribunale di Milano") == []


# -- addresses ----------------------------------------------------------------------------------
def test_full_address_with_postcode_city_and_province() -> None:
    text = "residente in Via Garibaldi 12, 00100 Roma (RM)."
    assert _only(addresses.find, text) == ["Via Garibaldi 12, 00100 Roma (RM)"]


def test_abbreviated_rural_and_snc_addresses() -> None:
    assert _only(addresses.find, "in V.le dei Tigli 7/A, Bari") == ["V.le dei Tigli 7/A, Bari"]
    assert _only(addresses.find, "Loc. Poggio Alto snc, 30100 Venezia (VE)") == [
        "Loc. Poggio Alto snc, 30100 Venezia (VE)"
    ]
    assert _only(addresses.find, "C.so Italia n. 45") == ["C.so Italia n. 45"]
    assert _only(addresses.find, "Via XX Settembre 3") == ["Via XX Settembre 3"]
    assert _only(addresses.find, "Via 4 Novembre 12b") == ["Via 4 Novembre 12b"]
    assert _only(addresses.find, "VIA ROMA 12") == ["VIA ROMA 12"]
    assert _only(addresses.find, "via Roma 123, scala B, interno 12, CAP") == [
        "via Roma 123, scala B, interno 12"
    ]


def test_a_city_or_a_street_without_number_is_not_an_address() -> None:
    assert _only(addresses.find, "nato a Roma il 12/03/1980") == []
    assert _only(addresses.find, "abita in Via Roma, vicino alla stazione") == []
    assert _only(addresses.find, "inviato via pec n. 3") == []
    assert _only(addresses.find, "inviata via email il 12") == []


def test_sentence_word_after_the_number_is_not_a_city() -> None:
    assert _only(addresses.find, "Via Roma 12, Il giorno dopo") == ["Via Roma 12"]


# -- integration --------------------------------------------------------------------------------
def test_detect_returns_the_new_types_after_the_rule_types() -> None:
    assert PRIORITY[-3:] == (EntityType.PERSONA, EntityType.SOCIETA, EntityType.INDIRIZZO)
    text = "L'Avv. Mario Rossi (C.F. RSSMRA85T10A562S) per Alfa S.r.l., Via Roma 1, Bari."
    assert _found(text) == [
        ("PERSONA", "Mario Rossi"),
        ("CF", "RSSMRA85T10A562S"),
        ("SOCIETA", "Alfa S.r.l."),
        ("INDIRIZZO", "Via Roma 1, Bari"),
    ]


def test_banks_are_companies() -> None:
    assert _only(companies.find, "presso Banca Esempio.") == ["Banca Esempio"]
    assert _only(companies.find, "presso Cassa di Risparmio Fittizia") == [
        "Cassa di Risparmio Fittizia"
    ]
    assert _only(companies.find, "la Cassa Rurale di Prova") == ["Cassa Rurale di Prova"]
    assert _only(companies.find, "Istituto di Credito Generico") == ["Istituto di Credito Generico"]
    assert _only(companies.find, "una banca tedesca") == []


def test_lowercase_prepositions_are_not_particles() -> None:
    assert _only(names.find, "l'Avv. Nives Ortalli del Foro di Parma") == ["Nives Ortalli"]
    assert _only(names.find, "la Dott.ssa Anna Di Stefano") == ["Anna Di Stefano"]


def test_sole_proprietorship_with_the_owner_name() -> None:
    assert _only(companies.find, "Fornitore: Grafiche Benacensi di Tonoli Rino, partita IVA") == [
        "Grafiche Benacensi di Tonoli Rino"
    ]
    assert _only(companies.find, "il Tribunale Ordinario di Milano Sezione") == []
    assert _only(companies.find, "la Camera Arbitrale di Roma Capitale") == []
