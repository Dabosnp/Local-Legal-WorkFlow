"""Generic fixes driven by the second probe set (plan 006, step 14 follow-up, synthetic text)."""

from llw_anonymizer.ner.labels import LabelMap
from llw_anonymizer.ner.postprocess import TokenPrediction, to_spans
from llw_anonymizer.rules import addresses, contact, overlap

LABELS = LabelMap.from_lock({"ORG": "SOCIETA", "FULLNAME": "PERSONA"}, ())


def _addr(text: str) -> list[str]:
    return [text[s.start : s.end] for s in addresses.find(text)]


def _phones(text: str) -> list[str]:
    spans = overlap.resolve(contact.find_phones(text))
    return [text[s.start : s.end] for s in spans]


def test_rural_chains_of_components() -> None:
    assert _addr("sede in Cascina Alfa snc, fraz. Beta, 12345 Gamma Delta (XX).") == [
        "Cascina Alfa snc, fraz. Beta, 12345 Gamma Delta (XX)"
    ]
    assert _addr("presso Podere Le Prove, SS 417 km 34,200, 12345 Gamma") == [
        "Podere Le Prove, SS 417 km 34,200, 12345 Gamma"
    ]
    assert _addr("in Strada Provinciale 394 km 12+300, 12345 Alfa Beta") == [
        "Strada Provinciale 394 km 12+300, 12345 Alfa Beta"
    ]
    assert _addr("Località Alfa Beta, Zona Artigianale 3, 12345 Gamma (XX)") == [
        "Località Alfa Beta, Zona Artigianale 3, 12345 Gamma (XX)"
    ]
    assert _addr("zona industriale Alfa, lotto 9, 12345 Beta d'Gamma") == [
        "zona industriale Alfa, lotto 9, 12345 Beta d'Gamma"
    ]


def test_place_names_without_number_are_not_addresses() -> None:
    assert _addr("la località Alfa Beta e la zona industriale Gamma") == []
    assert _addr("in via Roma, Milano") == []


def test_address_names_split_by_a_hyphenated_line_break() -> None:
    assert _addr("P.zza Matte-\notti 22, 06121 Perugia") == ["P.zza Matte-\notti 22, 06121 Perugia"]


def test_foreign_addresses_end_at_the_country() -> None:
    assert _addr("a 12 rue des Prove, 69002 Lyon, France.") == [
        "12 rue des Prove, 69002 Lyon, France"
    ]
    assert _addr("Prova Strasse 12, 28217 Bremen, Deutschland") == [
        "Prova Strasse 12, 28217 Bremen, Deutschland"
    ] or _addr("Provastrasse 12, 28217 Bremen, Deutschland") == [
        "Provastrasse 12, 28217 Bremen, Deutschland"
    ]
    assert _addr("Flat 4, 27 Prova Road, Leeds LS12 1DR, United Kingdom") == [
        "Flat 4, 27 Prova Road, Leeds LS12 1DR, United Kingdom"
    ]
    assert _addr("Via Prova 14, 47891 Dogana, Repubblica di San Marino") == [
        "Via Prova 14, 47891 Dogana, Repubblica di San Marino"
    ]


def test_foreign_phone_keywords_in_other_languages() -> None:
    assert _phones("Contact: Prova, +46 8 555 123 40, mail") == ["+46 8 555 123 40"]
    assert _phones("il consulente, al +43 512 588 401.") == ["+43 512 588 401"]
    assert _phones("comptable au +33 4 67 55 12 90.") == ["+33 4 67 55 12 90"]
    assert _phones("chiamare +41 79 123 45 67") == []


def _spans(text: str, piece: str, label: str) -> list[str]:
    start = text.index(piece)
    tokens = [TokenPrediction(start, start + len(piece), label, 0.99)]
    return [text[s.start : s.end] for s in to_spans(text, tokens, LABELS)]


def test_company_period_after_a_dotless_legal_form_is_not_part_of_it() -> None:
    assert _spans("la Alfa Beta srl. ha pagato", "Alfa Beta srl", "B-ORG") == ["Alfa Beta srl"]
    assert _spans("la Alfa Beta & C. s.d.f.. Poi", "Alfa Beta & C. s.d.f.", "B-ORG") == [
        "Alfa Beta & C. s.d.f."
    ]


def test_hyphenated_line_break_is_one_word() -> None:
    text = "la Ri-\nstorazione Alfa Srl"
    assert _spans(text, "Ri", "B-ORG") == ["Ri-\nstorazione"]
