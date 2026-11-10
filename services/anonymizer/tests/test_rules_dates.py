"""Birth date rule (D2 = A): other dates stay readable."""

from llw_anonymizer.rules import detect


def _found(text: str) -> list[tuple[str, str]]:
    return [(s.type.value, text[s.start : s.end]) for s in detect(text)]


def test_birth_dates_with_context() -> None:
    assert _found("nato a Roma il 12/03/1980") == [("DATA_NASCITA", "12/03/1980")]
    assert _found("nata il 1° gennaio 1975") == [("DATA_NASCITA", "1° gennaio 1975")]
    assert _found("data di nascita: 03.04.1990") == [("DATA_NASCITA", "03.04.1990")]
    assert _found("nato/a a Milano il 5 maggio 1975.") == [("DATA_NASCITA", "5 maggio 1975")]
    assert _found("nata a Napoli il 3-4-85") == [("DATA_NASCITA", "3-4-85")]
    assert _found("nato il 1 gen. 1975") == [("DATA_NASCITA", "1 gen. 1975")]
    assert _found("d.n. 12/03/1980") == [("DATA_NASCITA", "12/03/1980")]


def test_other_dates_are_left_alone() -> None:
    assert _found("udienza del 15/11/2025") == []
    assert _found("stipulato in data 3 marzo 2024") == []
    assert _found("scadenza 30.06.2026") == []
    assert _found("entro il 1° gennaio 2026") == []


def test_impossible_dates_are_ignored() -> None:
    assert _found("nato il 31/02/1980") == []
    assert _found("nato il 12/13/1980") == []
    assert _found("nato il 29/02/1981") == []


def test_context_too_far_or_after_a_sentence_boundary() -> None:
    assert _found("nato a Roma. Udienza del 15/11/2025") == []
    assert _found("nato a Roma\nil contratto scade il 15/11/2025") == []
    far = "nato a Roma e residente in una citta molto lontana dal luogo indicato il 12/03/1980"
    assert _found(far) == []


def test_date_inside_other_entities_does_not_split_them() -> None:
    types = [t for t, _ in _found("nato il 12/03/1980 RG 1234/2025 tel. 333 1234567")]
    assert types == ["DATA_NASCITA", "RG", "TELEFONO"]


def test_abbreviations_in_place_names_do_not_end_the_sentence() -> None:
    assert _found("nato a S. Giovanni Rotondo il 12/03/1980") == [("DATA_NASCITA", "12/03/1980")]
    assert _found("nata a Sesto S. Giovanni (MI) il 1° gennaio 1975") == [
        ("DATA_NASCITA", "1° gennaio 1975")
    ]
    assert _found("nato a S. Maria Capua Vetere il 01/02/1970") == [("DATA_NASCITA", "01/02/1970")]
    assert _found("nato a Pisa, Prov. PI il 01/02/1970") == [("DATA_NASCITA", "01/02/1970")]


def test_a_real_sentence_end_after_a_word_still_hides_the_context() -> None:
    assert _found("nato a Roma. Udienza del 15/11/2025") == []


def test_semicolon_closes_the_birth_context() -> None:
    assert _found("nata il 12/05/1980; udienza fissata il 10/06/2025") == [
        ("DATA_NASCITA", "12/05/1980")
    ]


def test_abbreviated_birth_form() -> None:
    assert _found("n. il 03/04/90 a Roma") == [("DATA_NASCITA", "03/04/90")]
    assert _found("n. a Roma il 03/04/1990") == [("DATA_NASCITA", "03/04/1990")]
    assert _found("il contratto n. 5 del 03/04/1990") == []
