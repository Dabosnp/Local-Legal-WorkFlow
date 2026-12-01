"""Plan 006, step 5: follow-ups of plan 005 (D13) and the fixes driven by the probe set (D4)."""

import time

import pytest

from llw_anonymizer.rules import detect
from llw_anonymizer.rules.dates import to_iso
from llw_anonymizer.rules.tables import column_header

IBAN = "IT60X0542811101000000123456"
PIVA = "12345678903"  # valid
PIVA_ZERO = "01234567897"  # valid, starts with 0


def _found(text: str) -> list[tuple[str, str]]:
    return [(s.type.value, text[s.start : s.end]) for s in detect(text)]


# -- D13 ----------------------------------------------------------------------------------------
def test_number_of_the_general_role_in_words() -> None:
    assert _found("iscritta al numero 1234/2025 del ruolo generale") == [("RG", "1234/2025")]
    assert _found("la connessa al n. 567/2024 del ruolo generale.") == [("RG", "567/2024")]
    assert _found("pratica 1234/2025 del cliente") == []


def test_dashed_plates_but_not_dashed_product_codes() -> None:
    assert _found("l'auto targata AB-123-CD urtava") == [("TARGA", "AB-123-CD")]
    assert _found("il furgone FX-482-KT.") == [("TARGA", "FX-482-KT")]
    assert _found("codice BX-456-KT-9") == []
    assert _found("codice 7-BX-456-KT") == []


def test_three_letter_place_abbreviations_keep_the_birth_context() -> None:
    assert _found("nato a Mte. San Savino il 14/02/1971") == [("DATA_NASCITA", "14/02/1971")]
    assert _found("nata a Sta. Maria Capua Vetere il 02/08/1969") == [
        ("DATA_NASCITA", "02/08/1969")
    ]
    assert _found("nato a Roma. Udienza del 15/11/2025") == []


def test_notarial_dates_with_the_day_in_words() -> None:
    text = "nato a Monte S. Savino (Mte.) il 12 (dodici) maggio 1968, dispone"
    assert _found(text) == [("DATA_NASCITA", "12 (dodici) maggio 1968")]
    assert to_iso("12 (dodici) maggio 1968") == "1968-05-12"
    assert _found("stipulato il 12 (dodici) maggio 2024") == []


def test_utility_contracts_are_not_phones() -> None:
    assert _found("L'utenza elettrica POD n. 0451234567 e attiva") == []
    assert _found("l'utenza gas PDR n. 0298765432") == []
    assert _found("utenza acqua n. 0612345678") == []
    assert _found("utenza n. 3381234567") == [("TELEFONO", "3381234567")]
    assert _found("utenza telefonica n. 06 44556677") == [("TELEFONO", "06 44556677")]


# -- D4: TELEFONO -------------------------------------------------------------------------------
def test_serial_and_record_labels_are_not_phones() -> None:
    assert _found("un macchinario (matricola 3471209855) per") == []
    assert _found("matricola contatore 3394012876.") == []
    assert _found("la matricola del dispositivo e 3471234567 e") == []
    assert _found("il n. di protocollo della segnalazione e 02 1234 5678.") == []
    assert _found("matricola 12, tel. 3471209855") == [("TELEFONO", "3471209855")]


def test_dates_and_numbers_with_a_year_are_not_phones() -> None:
    assert _found("Inviato: 30/10/2026 17:50") == []
    assert _found('causale "PF 0033/2026".') == []
    assert _found("chiamato il 03/04/2020 alle 10") == []


def test_phone_keywords_and_split_lines() -> None:
    assert _found("tel. 049 87\n51 220 - fax") == [("TELEFONO", "049 87\n51 220")]
    assert _found("cell. 339 12\n04 556\nGarante") == [("TELEFONO", "339 12\n04 556")]
    assert _found("riferimento 339 12\n04 556") == []
    assert _found("telefonato al convenuto al numero 0341 368 112.") == [
        ("TELEFONO", "0341 368 112")
    ]
    assert _found("dal numero 049 9123 456 e") == [("TELEFONO", "049 9123 456")]
    assert _found("Recapiti: abit. 0545 2 33 019") == [("TELEFONO", "0545 2 33 019")]


def test_foreign_phones_with_more_keywords_and_chains() -> None:
    assert _found("office +44 20 7946 0321, mobile +44 7700 900123") == [
        ("TELEFONO", "+44 20 7946 0321"),
        ("TELEFONO", "+44 7700 900123"),
    ]
    assert _found("portable +33 6 12 34 56 78.") == [("TELEFONO", "+33 6 12 34 56 78")]
    assert _found("tel. +49 40 3346 1020, per il 3 +41 44 211 33 90.") == [
        ("TELEFONO", "+49 40 3346 1020"),
        ("TELEFONO", "+41 44 211 33 90"),
    ]
    assert _found("risponde al 0049 89 2190 4471, quello svizzero al 0041 91 922 30 15.") == [
        ("TELEFONO", "0049 89 2190 4471"),
        ("TELEFONO", "0041 91 922 30 15"),
    ]
    # D5 unchanged: without a keyword a foreign number stays readable.
    assert _found("chiamare +41 79 123 45 67") == []


def test_phone_column_of_a_table() -> None:
    table = (
        "| Ragione sociale | Telefono      |\n"
        "|-----------------|---------------|\n"
        "| Alfa S.r.l.     | 0431 70 22 18 |\n"
    )
    assert ("TELEFONO", "0431 70 22 18") in _found(table)
    other = "| Voce | Codice |\n| A | 0431 70 22 18 |\n"
    assert _found(other) == []


# -- D4: DATA_NASCITA ---------------------------------------------------------------------------
def test_hyphenated_line_break_keeps_the_birth_context() -> None:
    assert _found("nata a Cittadel-\nla il 09/11/1964 ingiunge") == [("DATA_NASCITA", "09/11/1964")]
    assert _found("nato a Roma\nil contratto scade il 15/11/2025") == []


def test_abbreviated_born_before_the_date() -> None:
    assert _found("Teste Mario Gialli (n. 12/03/1975): ") == [("DATA_NASCITA", "12/03/1975")]
    assert _found("Garante: Lucia Viola, n. 2.4.1972, P.IVA") == [("DATA_NASCITA", "2.4.1972")]
    assert _found("fattura n. 12.03.2024") == []
    assert _found("prot. n. 12/03/2024") == []


def test_english_birth_context_and_birthday() -> None:
    assert _found("represented by Mr Smith, born on 03/07/1974, tel.") == [
        ("DATA_NASCITA", "03/07/1974")
    ]
    assert _found("born in Como on 21.01.1960") == [("DATA_NASCITA", "21.01.1960")]
    assert _found("il compleanno di tua figlia e il 15/09/2014 giusto?") == [
        ("DATA_NASCITA", "15/09/2014")
    ]


def test_birth_date_columns_of_tables_and_exports() -> None:
    table = (
        "Nominativo        | Luogo di nascita | Data di nascita | Carica\n"
        "------------------+------------------+-----------------+-------\n"
        "GIALLI MARIO      | Mantova          | 22/08/1961      | Socio\n"
    )
    assert _found(table) == [("DATA_NASCITA", "22/08/1961")]
    csv = "cognome;nome;data_nascita;telefono\nGialli;Mario;6/6/66;\n"
    assert _found(csv) == [("DATA_NASCITA", "6/6/66")]
    other = "Voce | Data | Importo\nCanone | 22/08/2026 | 100\n"
    assert _found(other) == []


def test_new_contexts_stay_fast_on_pathological_input() -> None:
    rows = {
        "table": "| 12/03/1980 | 3331234567 | 123 4567 8903 |\n",
        "csv": "a;12/03/1980;0612345678;\n",
        "hyphen_breaks": "12-\n",
        "labels": "matricola 3331234567 ",
        "born_abbreviation": "(n. 12/03/1975) ",
    }
    for name, row in rows.items():
        text = (row * (100_000 // len(row) + 1))[:100_000]
        start = time.perf_counter()
        detect(text)
        if time.perf_counter() - start > 2.0:
            pytest.fail(f"troppo lento: {name}")


def test_column_header_helper() -> None:
    text = "a;b;c\n1;2;3\n"
    assert column_header(text, text.index("3")) == "c"
    assert column_header("solo testo 3", 11) is None
    assert column_header("x" * 600 + "|a|b|", 3) is None


# -- D4: PIVA -----------------------------------------------------------------------------------
def test_piva_after_country_prefix_or_glued_keyword() -> None:
    assert _found(f"VAT IT{PIVA}\n") == [("PIVA", PIVA)]
    assert _found(f"P.IVA{PIVA}  Cod.") == [("PIVA", PIVA)]
    assert _found(f"AIT{PIVA}") == []
    assert _found(f"X{PIVA}") == []


def test_piva_split_in_groups_or_lines() -> None:
    assert _found("P. IVA 123 4567 8903\n") == [("PIVA", "123 4567 8903")]
    assert _found("P.IVA 12345 678903") == [("PIVA", "12345 678903")]
    assert _found("P.IVA 123 456 789 03\n10) Fornitore") == [("PIVA", "123 456 789 03")]
    assert _found("P. IVA 123456\n78903\n") == [("PIVA", "123456\n78903")]
    assert _found("P.IVA 1234567-\n8903 (ditta") == [("PIVA", "1234567-\n8903")]
    # Without a keyword: only on one line and not starting like a phone number.
    assert _found("| Alfa | 1234 5678 903 |") == [("PIVA", "1234 5678 903")]
    assert _found("riferimento 012 3456 7897") == []
    assert _found("riferimento 123456\n78903") == []
    # A wrong checksum is never accepted in groups.
    assert _found("P.IVA 123 4567 8904") == []


def test_piva_keyword_with_dotted_iva() -> None:
    assert _found("partita I.V.A. 12345678904") == [("PIVA", "12345678904")]
    assert _found(f"P.IVA {PIVA_ZERO}") == [("PIVA", PIVA_ZERO)]


# -- D4: IBAN -----------------------------------------------------------------------------------
def test_iban_split_by_a_hyphenated_line_break_anywhere() -> None:
    split = IBAN[:14] + "-\n" + IBAN[14:]
    assert _found(f"conto: {split}\nPadova") == [("IBAN", split)]
    plain_break = IBAN[:10] + "\n" + IBAN[10:]
    assert _found(f"IBAN {plain_break} fine") == [("IBAN", plain_break)]


def test_foreign_iban_with_wrong_check_only_next_to_a_bank_keyword() -> None:
    bad = "DE89370400440532013001"
    assert _found(f"il conto estero di appoggio era {bad} (errato)") == [("IBAN", bad)]
    assert _found(bad) == []


# -- owner decision 2026-11-14 (probe set 2): IBAN ------------------------------------------------
def test_italian_iban_written_by_its_parts() -> None:
    parts = "IT60 X 05428 11101 000000123456"
    assert _found(f"IBAN {parts}.") == [("IBAN", parts)]
    assert _found(f"iban {parts.lower()}") == [("IBAN", parts.lower())]
    # Spaces in other places are still not accepted (D13).
    assert _found("IT60 X0 5428 11101 000000123456") == []


def test_iban_of_every_registry_country() -> None:
    from llw_eval_anon import synth_codes

    for country, bban in (("LU", "0019400644750000"), ("PT", "000201231234567890154")):
        value = country + synth_codes.iban_check_digits(country, bban) + bban
        assert _found(f"conto {value} fine") == [("IBAN", value)]
    assert _found("LU280019400644750001") == []  # wrong check digits, no keyword
