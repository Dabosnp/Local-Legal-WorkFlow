"""Validators checked against hand-computed vectors and against the independent generator."""

from pathlib import Path

import pytest
from llw_eval_anon.gold import load_gold

from llw_anonymizer.rules.checksums import (
    cf_check_char,
    cf_is_valid,
    cf_is_well_formed,
    iban_is_valid,
    piva_is_valid,
)

GOLD = Path(__file__).resolve().parents[3] / "eval" / "anonymization" / "gold_entities.json"


def test_cf_hand_computed() -> None:
    # MRT MTT 91 D 08 F205 + check: odd M,T,T,9,D,8,2,5 -> 18+14+14+21+7+19+5+13 = 111;
    # even R,M,T,1,0,F,0 -> 17+12+19+1+0+5+0 = 54; 165 mod 26 = 9 -> 'J'.
    assert cf_check_char("MRTMTT91D08F205") == "J"
    assert cf_is_valid("MRTMTT91D08F205J")
    assert cf_is_valid("mrtmtt91d08f205j")
    assert not cf_is_valid("MRTMTT91D08F205K")


def test_cf_homocode() -> None:
    # Digits replaced by LMNPQRSTUV change the check character, which is computed as written.
    assert cf_is_valid("RSSMRA85T10A56NH")
    assert cf_is_valid("RSSMRA85T10A5SNT")
    assert cf_is_well_formed("RSSMRA85T10A5SNX")
    assert not cf_is_valid("RSSMRA85T10A5SNX")


def test_cf_structure_rejections() -> None:
    assert not cf_is_well_formed("MRTMTT91D08F205")  # 15 characters
    assert not cf_is_well_formed("MRTMTT91Z08F205J")  # invalid month letter
    assert not cf_is_well_formed("MRTMTT91D00F205J")  # day 0
    assert not cf_is_well_formed("MRTMTT91D32F205J")  # day 32
    assert cf_is_well_formed("MRTMTT91D48F205J")  # female day 48 -> 8


def test_piva_hand_computed() -> None:
    # 98765432103: odd 9+7+5+3+1 = 25; even doubled 7+3+8+4+0 = 22; check = (10 - 47 mod 10) = 3.
    assert piva_is_valid("98765432103")
    assert not piva_is_valid("98765432104")
    assert not piva_is_valid("00000000000")
    assert piva_is_valid("12345678903")


def test_iban_published_examples() -> None:
    # Examples of the SWIFT IBAN registry.
    assert iban_is_valid("IT60X0542811101000000123456")
    assert iban_is_valid("IT60 X054 2811 1010 0000 0123 456")
    assert iban_is_valid("it60x0542811101000000123456")
    assert iban_is_valid("DE89370400440532013000")
    assert iban_is_valid("GB82WEST12345698765432")
    assert iban_is_valid("FR7630006000011234567890189")
    assert not iban_is_valid("IT60X0542811101000000123457")
    assert not iban_is_valid("DE89370400440532013001")


def test_iban_wrong_length_or_country() -> None:
    assert not iban_is_valid("IT60X054281110100000012345")
    assert not iban_is_valid("XX89370400440532013000")


@pytest.mark.parametrize(
    "value", ["", " ", "A" * 5000, "ÀÈÌ" * 6, "\x00" * 16, "1" * 11 + "\n", "ß" * 16]
)
def test_validators_never_raise(value: str) -> None:
    assert cf_is_valid(value) is False
    assert cf_is_well_formed(value) is False
    assert piva_is_valid(value) is False
    assert iban_is_valid(value) is False


def test_validators_agree_with_the_gold_set() -> None:
    gold = load_gold(GOLD)
    checked = 0
    for doc in gold.documents:
        for e in doc.entities:
            if e.type == "CF":
                ok = cf_is_valid(e.value)
            elif e.type == "PIVA":
                ok = piva_is_valid(e.value)
            elif e.type == "IBAN":
                ok = iban_is_valid(e.value)
            else:
                continue
            checked += 1
            if ok == (e.variant == "checksum_invalid"):
                pytest.fail(f"validatore in disaccordo con il gold: {doc.doc_id}")
    assert checked > 400


def test_iban_validator_accepts_line_breaks_between_groups() -> None:
    assert iban_is_valid("IT60 X054 2811\n1010 0000 0123 456")
