"""Synthetic code generators checked against hand-computed vectors."""

import re

from llw_eval_anon import synth_codes


def test_cf_hand_computed_plain() -> None:
    # RSS MRA 85 T 10 A562: odd positions R,S,R,8,T,0,5,2 -> 8+12+8+19+14+1+13+5 = 80;
    # even positions S,M,A,5,1,A,6 -> 18+12+0+5+1+0+6 = 42; 122 mod 26 = 18 -> 'S'.
    cf = synth_codes.codice_fiscale("Rossi", "Mario", 1985, 12, 10, False, "A562")
    assert cf == "RSSMRA85T10A562S"


def test_cf_hand_computed_homocode_level_1() -> None:
    # Last digit 2 -> 'N' (odd value 20 instead of 5): 95 + 42 = 137; 137 mod 26 = 7 -> 'H'.
    cf = synth_codes.codice_fiscale("Rossi", "Mario", 1985, 12, 10, False, "A562", 1)
    assert cf == "RSSMRA85T10A56NH"


def test_cf_hand_computed_homocode_level_2() -> None:
    # Also digit 6 -> 'S' (even value 18 instead of 6): odd 95, even 54; 149 mod 26 = 19 -> 'T'.
    cf = synth_codes.codice_fiscale("Rossi", "Mario", 1985, 12, 10, False, "A562", 2)
    assert cf == "RSSMRA85T10A5SNT"


def test_cf_female_day_offset_and_short_names() -> None:
    cf = synth_codes.codice_fiscale("Fo", "Al", 2000, 1, 5, True, "H501")
    # Missing consonants are padded with X: surname FOX, name LAX; day 5 + 40 = 45.
    assert cf.startswith("FOXLAX00A45H501")
    assert len(cf) == 16


def test_piva_hand_computed() -> None:
    # 1234567890: odd positions 1+3+5+7+9 = 25; even doubled 4+8+3+7+0 = 22; 47 -> check 3.
    assert synth_codes.piva_check_digit("1234567890") == "3"
    # 0123456789: 0+2+4+6+8 = 20; 2+6+1+5+9 = 23; 43 -> check 7.
    assert synth_codes.piva_check_digit("0123456789") == "7"
    # 1000000000: 1; check 9.
    assert synth_codes.piva_check_digit("1000000000") == "9"
    assert synth_codes.partita_iva(1234567, 890) == "12345678903"


def test_iban_matches_published_italian_example() -> None:
    # Example of the SWIFT IBAN registry for Italy.
    assert synth_codes.iban_it("05428", "11101", "000000123456") == "IT60X0542811101000000123456"
    assert synth_codes.group4("IT60X0542811101000000123456") == "IT60 X054 2811 1010 0000 0123 456"


def test_generated_structures() -> None:
    iban = synth_codes.iban_it("99001", "00100", "000012345678")
    assert re.fullmatch(r"IT\d{2}[A-Z]\d{10}\d{12}", iban)
    assert re.fullmatch(r"\d{11}", synth_codes.partita_iva(42, 100))


def test_corrupted_variants_fail_their_own_checksum() -> None:
    cf = "RSSMRA85T10A562S"
    bad = synth_codes.corrupt_cf(cf)
    assert bad != cf and bad[:15] == cf[:15]
    assert synth_codes.cf_check_char(bad[:15]) != bad[15]
    piva = "12345678903"
    bad_piva = synth_codes.corrupt_piva(piva)
    assert synth_codes.piva_check_digit(bad_piva[:10]) != bad_piva[10]
    iban = "IT60X0542811101000000123456"
    bad_iban = synth_codes.corrupt_iban(iban)
    numeric = int("".join(str(int(c, 36)) for c in bad_iban[4:] + bad_iban[:4]))
    assert numeric % 97 != 1
