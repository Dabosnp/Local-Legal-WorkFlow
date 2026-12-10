"""Practice recognition from folder names (plan 010, step 3; D2, D3, D4, D6, INV-5)."""

import time

import pytest

from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.practice import (
    GENERIC_WORDS,
    MAX_AMBIGUOUS,
    WARNING_CATALOG_TOO_BIG,
    PracticeMatcher,
    edit_distance,
    is_reset,
    normalize,
    parse_choice,
    select_candidate,
    words,
)


def catalog(*folders: str) -> FolderCatalog:
    """A catalog with one file in each given folder path."""
    return FolderCatalog.from_paths([(i, f"{p}/doc.pdf") for i, p in enumerate(folders, start=1)])


def paths(match_candidates: tuple[object, ...]) -> list[str]:
    return sorted(n.path for n in match_candidates)  # type: ignore[attr-defined]


def test_normalize_lowercases_strips_accents_and_punctuation() -> None:
    assert normalize("Società  Rossi_Verdi-S.r.l. (2024)") == "societa rossi verdi s r l 2024"
    assert normalize("Perché?") == "perche"


def test_words_drop_generic_words_and_single_letters() -> None:
    assert words("La pratica di Rossi contro S.r.l. Bianchi Avv. Verdi") == [
        "rossi", "bianchi", "verdi",
    ]  # fmt: skip
    assert {"pratica", "fascicolo", "cliente", "causa", "contro", "srl", "spa", "snc", "sas"} <= (
        GENERIC_WORDS
    )
    assert {"avv", "dott", "il", "di", "della"} <= GENERIC_WORDS


@pytest.mark.parametrize(
    ("a", "b", "distance"),
    [("bianchi", "bianchii", 1), ("rossi", "rosis", 1), ("rossi", "rosis", 1), ("ab", "ba", 1)],
)
def test_edit_distance_counts_a_transposition_as_one(a: str, b: str, distance: int) -> None:
    assert edit_distance(a, b, 3) == distance


def test_matches_a_folder_by_name_at_any_level() -> None:
    cat = catalog("Alfa Srl/Contratti/2024", "Beta/Altro")
    m = PracticeMatcher(cat).match("pratica Alfa")
    assert (m.kind, m.node.path if m.node else None) == ("match", "Alfa Srl")
    assert m.terms == frozenset({"alfa"})
    deep = PracticeMatcher(cat).match("cosa dice il contratto di Alfa 2024?")
    assert deep.node is not None and deep.node.path == "Alfa Srl/Contratti/2024"


def test_none_when_nothing_matches() -> None:
    m = PracticeMatcher(catalog("Alfa", "Beta")).match("qual e' il termine di prescrizione?")
    assert m.kind == "none" and m.node is None and m.candidates == ()


def test_generic_words_alone_never_match() -> None:
    m = PracticeMatcher(catalog("Pratica Beta", "Causa Gamma")).match("pratica causa contro")
    assert m.kind == "none"


def test_words_common_to_many_folders_weigh_less() -> None:
    names = ["Alfa", "Bruno", "Cesare", "Dionigi", "Ettore", "Fabrizio", "Giacomo", "Ilario"]
    folders = [f"{n}/Decreti 2024" for n in names] + ["Zeta"]
    matcher = PracticeMatcher(catalog(*folders))
    assert matcher.match("quali decreti 2024 ci sono?").kind == "none"
    m = matcher.match("decreti 2024 di cesare")
    assert m.node is not None and m.node.path == "Cesare/Decreti 2024"


def test_typo_tolerance_follows_the_word_length() -> None:
    cat = catalog("Rossi", "Bianchi", "Anno 2023", "Costruzioni Edilizie Generali")
    matcher = PracticeMatcher(cat)
    assert matcher.match("Rosi").kind == "none"  # 4 characters: exact only
    assert matcher.match("bianchii").node is not None  # distance 1 from 7 characters
    assert matcher.match("bianci").node is not None  # deletion
    assert matcher.match("2024").kind == "none"  # numbers are exact
    assert matcher.match("2023").node is not None
    assert matcher.match("costruzzioni edilizi").node is not None  # long words, distance 2


def test_deeper_folder_wins_over_its_ancestor_with_the_same_words() -> None:
    cat = catalog("Rossi Mario/Rossi contro Bianchi", "Verdi")
    m = PracticeMatcher(cat).match("pratica Rossi")
    assert m.kind == "match" and m.node is not None and m.node.path.endswith("Bianchi")


def test_a_more_specific_question_selects_the_subfolder() -> None:
    cat = catalog("Rossi/2023", "Rossi/2024", "Bianchi/2023")
    matcher = PracticeMatcher(cat)
    assert matcher.match("Rossi 2023").node is not None
    assert matcher.match("Rossi 2023").node.path == "Rossi/2023"  # type: ignore[union-attr]
    plain = matcher.match("pratica Rossi")
    assert plain.node is not None and plain.node.path == "Rossi"


def test_different_branches_with_the_same_score_are_ambiguous() -> None:
    m = PracticeMatcher(catalog("Rossi Mario", "Rossi Luigi", "Verdi")).match("pratica Rossi")
    assert m.kind == "ambiguous" and m.node is None
    assert paths(m.candidates) == ["Rossi Luigi", "Rossi Mario"]


def test_more_than_eight_candidates_ask_to_be_more_specific() -> None:
    names = [f"Rossi {n}" for n in "Alfa Beta Gamma Delta Epsilon Zeta Eta Theta Iota".split()]
    m = PracticeMatcher(catalog(*names)).match("Rossi")
    assert MAX_AMBIGUOUS == 8
    assert m.kind == "too_many" and len(m.candidates) == 0
    eight = PracticeMatcher(catalog(*names[:8])).match("Rossi")
    assert eight.kind == "ambiguous" and len(eight.candidates) == 8


def test_match_is_deterministic_and_candidates_sorted() -> None:
    cat = catalog("Rossi Beta", "Rossi Alfa", "Rossi Gamma")
    first = PracticeMatcher(cat).match("Rossi")
    assert [n.path for n in first.candidates] == ["Rossi Alfa", "Rossi Beta", "Rossi Gamma"]


def test_a_catalog_over_the_node_limit_gives_none_with_a_warning() -> None:
    cat = catalog(*[f"Cartella{n}" for n in range(30)])
    m = PracticeMatcher(cat, max_nodes=10).match("Cartella5")
    assert m.kind == "none" and m.warning == WARNING_CATALOG_TOO_BIG


def test_reset_phrase_with_either_apostrophe() -> None:
    assert is_reset("cerca in tutto l'archivio")
    assert is_reset("Tutto L\u2019archivio")
    assert not is_reset("tutto l'archiviatore")
    assert not is_reset("cerca il contratto")


@pytest.mark.parametrize(
    ("text", "number"),
    [("2", 2), (" 3 ", 3), ("la 4", 4), ("il 1", 1), ("n. 5", 5), ("numero 6.", 6), ("2)", 2)],
)
def test_choice_is_a_number_alone(text: str, number: int) -> None:
    assert parse_choice(text) == number


@pytest.mark.parametrize("text", ["", "2024 contratti", "la pratica 2", "quale 2?", "100"])
def test_choice_rejects_anything_else(text: str) -> None:
    assert parse_choice(text) is None


def test_select_candidate_out_of_range_is_none() -> None:
    cat = catalog("A1", "A2")
    options = tuple(cat.nodes)
    assert select_candidate(2, options) == options[1]
    assert select_candidate(3, options) is None
    assert select_candidate(0, options) is None


def test_matching_is_fast_on_a_big_catalog() -> None:
    folders = [
        f"Cliente{n:04d} Mario{n % 97}/Fascicolo{n % 13} anno {2000 + n % 25}" for n in range(2500)
    ]
    matcher = PracticeMatcher(catalog(*folders), max_nodes=20_000)
    assert len(matcher.catalog.nodes) >= 5000
    question = " ".join(f"parola{n} contratto sentenza" for n in range(120))[:2000]
    started = time.perf_counter()
    matcher.match(question)
    assert time.perf_counter() - started < 0.05
