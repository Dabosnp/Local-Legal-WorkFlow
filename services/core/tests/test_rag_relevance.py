"""Size-independent relevance: term coverage and file-name matching (plan 010, step 6; D8, D10)."""

import pytest

from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.relevance import FileNameMatcher, content_terms, coverage


@pytest.mark.parametrize(
    "question",
    [
        "Parlami della pratica Rossi",
        "Fammi un resoconto complessivo dei contenuti della pratica Rossi",
        "Fammi un resoconto complessivo dei conmtenuti della pratica Rossi",
        "riassumi la pratica Rossi",
        "panoramica pratica Rossi",
        "dammi una panoramica generale",
        "Puoi dirmi tutto quello che sai sulla pratica Rossi, per favore?",
        "descrivimi i documenti della pratica Rossi",
        "raccontami la situazione della pratica Rossi",
    ],
)
def test_overview_requests_have_no_content_terms(question: str) -> None:
    assert content_terms(question, frozenset({"rossi"})) == ()


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("canone della pratica Rossi", ("canone",)),
        ("riassumi il canone della pratica Rossi", ("canone",)),
        ("parlami del contenzioso della pratica Rossi", ("contenzioso",)),
        ("parlami del contratto della pratica Rossi", ("contratto",)),
        ("fammi un resoconto della sentenza 2026", ("sentenza", "2026")),
        ("panorama assicurativo", ("panorama", "assicurativo")),
    ],
)
def test_real_content_terms_survive_the_request_words(
    question: str, expected: tuple[str, ...]
) -> None:
    assert content_terms(question, frozenset({"rossi"})) == expected


def test_content_terms_drop_stopwords_generic_words_and_practice_terms() -> None:
    question = "Qual è il canone della pratica Rossi per la locazione del 2026?"
    assert content_terms(question, frozenset({"rossi"})) == ("canone", "locazione", "2026")
    assert content_terms("pratica Rossi", frozenset({"rossi"})) == ()
    assert content_terms("canone canone canone") == ("canone",)


def test_coverage_is_the_fraction_of_terms_found_in_the_text() -> None:
    terms = ("canone", "locazione", "2026", "recesso")
    text = "Il canone di locazione annuo e' di 12.000 euro."
    assert coverage(terms, text) == pytest.approx(0.5)
    assert coverage(("canone",), text) == 1.0
    assert coverage(("recesso",), text) == 0.0
    assert coverage((), text) == 0.0


def test_coverage_stems_long_words_and_keeps_short_words_and_numbers_exact() -> None:
    assert coverage(("contratto",), "i contratti conclusi") == 1.0  # shared stem
    assert coverage(("locazione",), "il locatore") == 0.0
    assert coverage(("controllo",), "il contratto") == 0.0  # same first five letters only
    assert coverage(("art",), "articolo 5") == 0.0  # below five characters: exact word
    assert coverage(("2026",), "anno 20261") == 0.0  # numbers exact
    assert coverage(("2026",), "anno 2026") == 1.0
    assert coverage(("perche",), "Perché") == 1.0  # accents folded


def test_coverage_does_not_depend_on_the_size_of_the_index() -> None:
    """The value is a function of the terms and of one passage: nothing else can change it."""
    terms = ("canone", "locazione")
    text = "canone di locazione"
    alone = coverage(terms, text)
    unrelated = [f"altro documento numero {n}" for n in range(10_000)]
    assert [coverage(terms, t) for t in unrelated[:10]] == [0.0] * 10
    assert coverage(terms, text) == alone == 1.0


def files(*rel: str) -> FolderCatalog:
    return FolderCatalog.from_paths([(i, r) for i, r in enumerate(rel, start=1)])


def test_file_name_matcher_finds_files_by_their_name() -> None:
    cat = files(
        "A/Contratto di locazione ufficio.pdf",
        "A/Verbale assemblea condominio.docx",
        "B/Atto di citazione.pdf",
    )
    m = FileNameMatcher(cat)
    assert m.match(("locazione", "ufficio")) == (1,)
    assert m.match(("citazione",)) == (3,)
    assert m.match(("prescrizione",)) == ()
    assert m.match(()) == ()


def test_file_name_matcher_tolerates_typos_like_the_practice_rules() -> None:
    m = FileNameMatcher(files("A/Verbale assemblea condominio.docx", "B/Altro.pdf"))
    assert m.match(("asemblea",)) == (1,)
    assert m.match(("asm",)) == ()


def test_file_name_matcher_respects_the_scope_prefixes() -> None:
    cat = files("A/Contratto.pdf", "B/Contratto.pdf", "AB/Contratto.pdf")
    m = FileNameMatcher(cat)
    assert m.match(("contratto",)) == (1, 2, 3)
    assert m.match(("contratto",), rel_prefix="A") == (1,)
    assert m.match(("contratto",), rel_prefixes_any=("A", "B")) == (1, 2)


def test_file_name_matcher_limits_the_number_of_documents() -> None:
    cat = files(*[f"A/Alfa Beta Gamma {n}.pdf" for n in range(300)])
    assert len(FileNameMatcher(cat).match(("alfa", "beta", "gamma"))) == 200


def test_words_found_in_many_file_names_are_not_a_match_on_their_own() -> None:
    cat = files(*[f"A/Documento Rossi{n}.pdf" for n in range(12)], "A/Unico.pdf")
    m = FileNameMatcher(cat)
    assert m.match(("rossi3",)) != ()
    many = FileNameMatcher(files(*[f"A/Verbale Alfa{n}.pdf" for n in range(12)]))
    assert many.match(("verbale",)) == ()
