"""Case number and plate rules (D3, D4)."""

from llw_anonymizer.rules import detect


def _found(text: str) -> list[tuple[str, str]]:
    return [(s.type.value, text[s.start : s.end]) for s in detect(text)]


def test_register_variants_mask_only_number_and_year() -> None:
    assert _found("R.G. n. 1234/2025") == [("RG", "1234/2025")]
    assert _found("RG 1234/2025") == [("RG", "1234/2025")]
    assert _found("n. 1234/2025 R.G.") == [("RG", "1234/2025")]
    assert _found("R.G.N.R. n. 5678/2024") == [("RG", "5678/2024")]
    assert _found("N. 12/2025 R.G.E.") == [("RG", "12/2025")]
    assert _found("R.G.L. n. 345/2023") == [("RG", "345/2023")]
    assert _found("Reg. Gen. n. 99/2025") == [("RG", "99/2025")]
    assert _found("proc. n. 1234/2025") == [("RG", "1234/2025")]
    assert _found("D.I. n. 567/2025") == [("RG", "567/2025")]
    assert _found("ruolo generale n. 7/2024") == [("RG", "7/2024")]
    assert _found("RG 123/25") == [("RG", "123/25")]
    assert _found("ns. rif. RG 1234/2025.") == [("RG", "1234/2025")]


def test_citations_and_norms_are_never_masked() -> None:
    assert _found("L. 241/1990") == []
    assert _found("D.Lgs. n. 196/2003") == []
    assert _found("Reg. (UE) 2016/679") == []
    assert _found("Cass. civ., sez. III, n. 12345/2020") == []
    assert _found("Cons. Stato n. 1234/2021") == []
    assert _found("Corte cost. n. 12/2019") == []
    assert _found("art. 1453 c.c.") == []
    assert _found("sent. n. 1234/2025 del Tribunale") == []


def test_a_nearer_exclusion_cancels_the_register() -> None:
    assert _found("R.G. n. 10/2025 e Cass. n. 12345/2020") == [("RG", "10/2025")]


def test_number_without_register_is_ignored() -> None:
    assert _found("pratica 1234/2025") == []
    assert _found("rata 12/2025") == []


def test_dates_are_not_case_numbers() -> None:
    assert _found("RG 12/03/1980") == []


def test_standard_plates() -> None:
    assert _found("targa AB123CD") == [("TARGA", "AB123CD")]
    assert _found("veicolo AB 123 CD.") == [("TARGA", "AB 123 CD")]
    assert _found("veicolo ab123cd") == [("TARGA", "ab123cd")]


def test_other_formats_need_the_keyword() -> None:
    assert _found("motociclo targa AA 12345") == [("TARGA", "AA 12345")]
    assert _found("tg. RM 123456") == [("TARGA", "RM 123456")]
    assert _found("riferimento AA 12345") == []


def test_not_plates() -> None:
    assert _found("codice articolo UO123QI") == []
    assert _found("XAB123CD") == []
    assert _found("AB123CDE") == []
