"""CF, P.IVA and IBAN rules: positives, negatives, variants and the D1 decisions."""

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules import detect

CF = "RSSMRA85T10A562S"
CF_BAD = "RSSMRA85T10A562T"
IBAN = "IT60X0542811101000000123456"
IBAN_SPACED = "IT60 X054 2811 1010 0000 0123 456"
IBAN_BAD = "IT60X0542811101000000123457"
PIVA = "12345678903"
PIVA_BAD = "12345678904"


def _found(text: str) -> list[tuple[str, str, float]]:
    return [(s.type.value, text[s.start : s.end], s.score) for s in detect(text)]


def test_cf_variants() -> None:
    assert _found(f"C.F.:{CF}.") == [("CF", CF, 1.0)]
    assert _found(f"cf {CF.lower()} ok") == [("CF", CF.lower(), 1.0)]
    assert _found("RSSMRA85T10A56NH") == [("CF", "RSSMRA85T10A56NH", 1.0)]
    assert _found(CF) == [("CF", CF, 1.0)]
    assert _found(f"({CF})") == [("CF", CF, 1.0)]


def test_cf_wrong_checksum_is_masked_with_lower_score() -> None:
    assert _found(f"codice {CF_BAD}") == [("CF", CF_BAD, 0.6)]


def test_cf_inside_a_longer_word_is_ignored() -> None:
    assert _found(f"X{CF}") == []
    assert _found(f"{CF}7") == []
    assert _found("RSSMRA85T10A562") == []


def test_cf_with_impossible_month_or_day_is_ignored() -> None:
    assert _found("RSSMRA85Z10A562S") == []
    assert _found("RSSMRA85T99A562S") == []


def test_piva_with_valid_checksum_always() -> None:
    assert _found(f"P.IVA {PIVA}") == [("PIVA", PIVA, 1.0)]
    assert _found(f"numero {PIVA}.") == [("PIVA", PIVA, 1.0)]
    assert _found(f"C.F./P.IVA {PIVA}") == [("PIVA", PIVA, 1.0)]


def test_piva_wrong_checksum_needs_a_keyword() -> None:
    assert _found(f"P.IVA {PIVA_BAD}") == [("PIVA", PIVA_BAD, 0.9)]
    assert _found(f"partita IVA {PIVA_BAD}") == [("PIVA", PIVA_BAD, 0.9)]
    assert _found(f"P. IVA {PIVA_BAD}") == [("PIVA", PIVA_BAD, 0.9)]
    assert _found(f"codice fiscale {PIVA_BAD}") == [("PIVA", PIVA_BAD, 0.9)]
    assert _found(f"prot. n. {PIVA_BAD}") == []
    assert _found(f"riferimento {PIVA_BAD}") == []


def test_piva_keyword_too_far_is_ignored() -> None:
    assert _found("P.IVA della societa indicata sopra e " + PIVA_BAD) == []


def test_piva_boundaries() -> None:
    assert _found(f"1{PIVA}") == []
    assert _found(f"{PIVA}1") == []
    assert _found("00000000000") == []


def test_iban_variants() -> None:
    assert _found(f"IBAN {IBAN}") == [("IBAN", IBAN, 1.0)]
    assert _found(f"IBAN {IBAN_SPACED}.") == [("IBAN", IBAN_SPACED, 1.0)]
    assert _found(f"iban {IBAN.lower()}") == [("IBAN", IBAN.lower(), 1.0)]
    assert _found("conto DE89370400440532013000") == [("IBAN", "DE89370400440532013000", 1.0)]
    assert _found("GB82 WEST 1234 5698 7654 32") == [("IBAN", "GB82 WEST 1234 5698 7654 32", 1.0)]


def test_iban_followed_by_a_number_is_not_extended() -> None:
    assert _found(f"{IBAN_SPACED} 2025") == [("IBAN", IBAN_SPACED, 1.0)]


def test_iban_wrong_checksum_only_for_strict_italian_structure() -> None:
    assert _found(f"IBAN {IBAN_BAD}") == [("IBAN", IBAN_BAD, 0.6)]
    assert _found("DE89370400440532013001") == []


def test_iban_wrong_length_is_ignored() -> None:
    assert _found("IT60X054281110100000012345") == []
    assert _found(f"{IBAN}9") == []


def test_piva_inside_an_iban_loses_against_the_iban() -> None:
    text = f"conto {IBAN}"
    assert [s.type for s in detect(text)] == [EntityType.IBAN]


def test_detect_is_deterministic() -> None:
    text = f"{CF} {PIVA} {IBAN_SPACED}"
    assert detect(text) == detect(text)
    assert [s.type.value for s in detect(text)] == ["CF", "PIVA", "IBAN"]


def test_spans_are_sorted_and_free_of_value() -> None:
    spans = detect(f"{IBAN} e {CF}")
    assert spans == sorted(spans, key=lambda s: s.start)
    assert all(isinstance(s, Span) for s in spans)


def test_iban_split_by_a_line_break() -> None:
    split = "IT60 X054 2811\n1010 0000 0123 456"
    assert _found(f"IBAN {split} fine") == [("IBAN", split, 1.0)]
    crlf = split.replace("\n", "\r\n")
    assert _found(f"IBAN {crlf} fine") == [("IBAN", crlf, 1.0)]
    assert _found("IT60 X054 281\n11010") == []
