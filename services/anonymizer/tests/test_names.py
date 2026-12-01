"""Canonical keys of persons, companies and addresses (plan 006, D8)."""

from llw_anonymizer.entities import EntityType
from llw_anonymizer.names import (
    address_key,
    company_key,
    company_name,
    is_reduced_person,
    link_reduced,
    person_key,
)
from llw_anonymizer.pseudonymize import normalize


def test_person_variants_share_a_key() -> None:
    forms = ["Mario Rossi", "ROSSI MARIO", "Avv. Mario Rossi", "Rossi Mario", "rossi, mario"]
    assert len({person_key(f) for f in forms}) == 1


def test_person_accents_and_final_apostrophe() -> None:
    assert person_key("Nicolò Zappalà") == person_key("Nicolo' Zappala'")
    assert person_key("NICOLÒ ZAPPALÀ") == person_key("Nicolò Zappalà")
    assert person_key("Dott.ssa Anna D'Avanzo") == person_key("D'AVANZO ANNA")


def test_different_people_have_different_keys() -> None:
    assert person_key("Mario Rossi") != person_key("Marco Rossi")
    assert person_key("Mario Rossi") != person_key("Mario Rossini")


def test_company_legal_forms_are_normalized() -> None:
    forms = ["Alfa Costruzioni S.r.l.", "ALFA COSTRUZIONI SRL", "Alfa Costruzioni s.r.l"]
    assert len({company_key(f) for f in forms}) == 1
    assert company_key("Alfa S.r.l.") != company_key("Alfa S.p.A.")
    assert company_key("Rossi Mario & C. S.n.c.") == company_key("ROSSI MARIO & C. SNC")
    assert company_name("Alfa Costruzioni S.r.l.") == "alfa costruzioni"


def test_address_abbreviations_are_expanded() -> None:
    assert address_key("V.le Europa 3, Bari") == address_key("Viale Europa 3, Bari")
    assert address_key("P.zza Dante n. 4") == address_key("Piazza Dante 4")
    assert address_key("C.da Valle Scura snc") == address_key("Contrada Valle Scura snc")
    assert address_key("Via Roma 1") != address_key("Via Roma 11")


def test_pseudonymizer_uses_the_keys() -> None:
    assert normalize(EntityType.PERSONA, "Rossi Mario") == normalize(
        EntityType.PERSONA, "Avv. Mario Rossi"
    )
    assert normalize(EntityType.SOCIETA, "Alfa SRL") == normalize(EntityType.SOCIETA, "Alfa S.r.l.")
    assert normalize(EntityType.INDIRIZZO, "V.le Europa 3") == normalize(
        EntityType.INDIRIZZO, "Viale Europa 3"
    )


# -- linking of reduced forms (D8) ---------------------------------------------------------------
def test_unique_reduced_forms_are_linked() -> None:
    full = ["Mario Rossi", "Luca Bianchi"]
    assert link_reduced("M. Rossi", full) == person_key("Mario Rossi")
    assert link_reduced("Rossi M.", full) == person_key("Mario Rossi")
    assert link_reduced("Rossi", full) == person_key("Mario Rossi")
    assert link_reduced("Avv. Rossi", full) == person_key("Mario Rossi")


def test_ambiguous_or_incompatible_reduced_forms_are_not_linked() -> None:
    assert link_reduced("M. Rossi", ["Mario Rossi", "Marco Rossi"]) is None
    assert link_reduced("Rossi", ["Mario Rossi", "Marco Rossi"]) is None
    assert link_reduced("L. Rossi", ["Mario Rossi"]) is None
    assert link_reduced("Verdi", ["Mario Rossi"]) is None
    assert link_reduced("Rossi", ["Mario Rossi", "ROSSI MARIO"]) == person_key("Mario Rossi")


def test_reduced_forms_are_recognized() -> None:
    assert is_reduced_person("Rossi") and is_reduced_person("M. Rossi")
    assert is_reduced_person("Rossi M.") and is_reduced_person("Dott. Rossi")
    assert not is_reduced_person("Mario Rossi") and not is_reduced_person("De Luca Anna")
