"""Email and telephone rules."""

from llw_anonymizer.rules import detect


def _found(text: str) -> list[tuple[str, str, float]]:
    return [(s.type.value, text[s.start : s.end], s.score) for s in detect(text)]


def test_emails() -> None:
    assert _found("a mario.rossi@studio.example.") == [("EMAIL", "mario.rossi@studio.example", 1.0)]
    assert _found("m.rossi+pratiche@mail.test,") == [("EMAIL", "m.rossi+pratiche@mail.test", 1.0)]
    assert _found("studio-legale@pec.example.com") == [
        ("EMAIL", "studio-legale@pec.example.com", 1.0)
    ]
    assert _found("<info@example.org>") == [("EMAIL", "info@example.org", 1.0)]


def test_not_emails() -> None:
    assert _found("chiocciola @ sola") == []
    assert _found("utente@localhost") == []
    assert _found("@example.com") == []


def test_phone_with_keyword() -> None:
    assert _found("Tel. +39 06 1234567") == [("TELEFONO", "+39 06 1234567", 1.0)]
    assert _found("cell. 0039 333 1234567") == [("TELEFONO", "0039 333 1234567", 1.0)]
    assert _found("fax 06/1234567") == [("TELEFONO", "06/1234567", 1.0)]
    assert _found("telefono 061234567.") == [("TELEFONO", "061234567", 1.0)]
    assert _found("recapito (+39) 333 1234567") == [("TELEFONO", "(+39) 333 1234567", 1.0)]


def test_phone_typical_forms_without_keyword() -> None:
    assert _found("chiamare il 333-1234567 domani") == [("TELEFONO", "333-1234567", 0.9)]
    assert _found("chiamare il 333.123.4567") == [("TELEFONO", "333.123.4567", 0.9)]
    assert _found("numero 06 1234567") == [("TELEFONO", "06 1234567", 0.9)]
    assert _found("numero +39 02 87654321") == [("TELEFONO", "+39 02 87654321", 0.9)]


def test_untypical_forms_need_a_keyword() -> None:
    assert _found("numero 061234567") == []
    assert _found("numero 333123456") == []
    assert _found("tel. 333123456") == [("TELEFONO", "333123456", 1.0)]


def test_amounts_protocols_and_dates_are_not_phones() -> None:
    assert _found("importo € 1.234.567") == []
    assert _found("importo € 3.331.234") == []
    assert _found("prot. n. 3331234567") == []
    assert _found("art. 3331234") == []
    # A birth date is masked as DATA_NASCITA (step 8), never as a phone number.
    assert _found("nato il 03.04.1990") == [("DATA_NASCITA", "03.04.1990", 1.0)]
    assert _found("scadenza 30.06.2026") == []
    assert _found("udienza del 05/06/2024") == []
    assert _found("via Roma 12, 00100 Roma") == []


def test_valid_piva_wins_over_phone() -> None:
    assert _found("P.IVA 01234567897") == [("PIVA", "01234567897", 1.0)]


def test_phone_boundaries() -> None:
    assert _found("A333 1234567") == []
    assert _found("333 12345678") == []
