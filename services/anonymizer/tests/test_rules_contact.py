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
    # An address, never a phone (since plan 006 the address support rule finds it).
    assert _found("via Roma 12, 00100 Roma") == [("INDIRIZZO", "via Roma 12, 00100 Roma", 0.9)]


def test_valid_piva_wins_over_phone() -> None:
    assert _found("P.IVA 01234567897") == [("PIVA", "01234567897", 1.0)]


def test_phone_boundaries() -> None:
    assert _found("A333 1234567") == []
    assert _found("333 12345678") == []


def test_foreign_numbers_only_with_keyword() -> None:
    assert _found("tel. +41 79 123 45 67 (cellulare svizzero)") == [
        ("TELEFONO", "+41 79 123 45 67", 1.0)
    ]
    assert _found("cell. 0044 20 7946 0958") == [("TELEFONO", "0044 20 7946 0958", 1.0)]
    assert _found("chiamare +41 79 123 45 67") == []
    assert _found("riferimento 0044 20 7946 0958") == []


def test_tel_inside_longer_words_is_not_a_keyword() -> None:
    assert _found("il fascicolo telematico 0612345678") == []
    assert _found("il deposito telematico n. 06 1234567") == []
    assert _found("recapito telefonico 3471234567") == [("TELEFONO", "3471234567", 1.0)]
    assert _found("telefono 0612345678") == [("TELEFONO", "0612345678", 1.0)]


def test_number_label_does_not_hide_a_phone_with_a_keyword() -> None:
    assert _found("Tel. n. 06 1234567") == [("TELEFONO", "06 1234567", 1.0)]
    assert _found("cellulare n. 333 1234567") == [("TELEFONO", "333 1234567", 1.0)]
    assert _found("cell. n. 338 1234567") == [("TELEFONO", "338 1234567", 1.0)]
    assert _found("telefono n. 3331234567") == [("TELEFONO", "3331234567", 1.0)]
    assert _found("utenza telefonica n. 06 44556677") == [("TELEFONO", "06 44556677", 1.0)]
    assert _found("utenza cellulare n. 347 1122334") == [("TELEFONO", "347 1122334", 1.0)]
    assert _found("utenza n. 3381234567") == [("TELEFONO", "3381234567", 1.0)]


def test_number_label_without_keyword_still_excludes() -> None:
    assert _found("prot. n. 0612345678") == []
    assert _found("fattura n. 3331234567") == []
    assert _found("pratica nr. 3331234567") == []
    assert _found("tel. 06 1234567, prot. n. 0612345678") == [("TELEFONO", "06 1234567", 1.0)]


def test_prefix_with_an_inner_space() -> None:
    assert _found("tel. 00 39 06 1234567") == [("TELEFONO", "00 39 06 1234567", 1.0)]
