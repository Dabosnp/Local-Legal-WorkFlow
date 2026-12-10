"""Citations: fixed prompt, incremental filter, numbering and sources (plan 009, step 10).

Pure functions, synthetic texts only. INV-9: every citation shown corresponds to a passage
retrieved for that question.
"""

import random
import re
from typing import Any

import pytest

from llw_core.rag.archive_prompt import (
    ARCHIVE_SYSTEM_PROMPT,
    CONTEXT_PART_HEADER,
    build_context_message,
)
from llw_core.rag.citations import (
    WARNING_NO_VALID_CITATION,
    CitationFilter,
    SourceRef,
    format_source,
    lexical_overlap,
    removed_warning,
)
from llw_core.rag.retrieve import RetrievedPassage


def passage(
    label: str, rel_path: str = "C/F/a.pdf", file_type: str = "pdf", **kw: Any
) -> RetrievedPassage:
    base: dict[str, Any] = {
        "label": label, "chunk_id": f"id-{label}", "doc_id": 1, "rel_path": rel_path,
        "file_type": file_type, "page_start": 3, "page_end": 3, "section": None,
        "paragraph": None, "paragraph_end": None, "section_title": "", "text": f"testo {label}",
    }  # fmt: skip
    base.update(kw)
    return RetrievedPassage(**base)


def make_filter(n: int = 3, **kw: Any) -> CitationFilter:
    refs = {
        f"S{i}": SourceRef.from_passage(passage(f"S{i}", f"C/F/d{i}.pdf")) for i in range(1, n + 1)
    }
    return CitationFilter(refs)


def run(f: CitationFilter, chunks: list[str]) -> str:
    return "".join(f.feed(c) for c in chunks) + f.finish()


# --- prompt -------------------------------------------------------------------------------------


def test_system_prompt_is_a_plain_constant_without_paths() -> None:
    assert isinstance(ARCHIVE_SYSTEM_PROMPT, str)
    for forbidden in ("{", "}", "%"):
        assert forbidden not in ARCHIVE_SYSTEM_PROMPT
    assert "[S1]" in ARCHIVE_SYSTEM_PROMPT and "italiano" in ARCHIVE_SYSTEM_PROMPT
    assert "non bastano" in ARCHIVE_SYSTEM_PROMPT.lower() or "non sono sufficienti" in (
        ARCHIVE_SYSTEM_PROMPT.lower()
    )


def test_context_message_has_fixed_headers_and_no_path() -> None:
    items = [passage("S1", "Rossi/2026/atto.pdf", text="uno"), passage("S2", text="due")]
    text = build_context_message(items)
    assert text.startswith(CONTEXT_PART_HEADER)
    assert "[S1]\nuno" in text and "[S2]\ndue" in text
    assert "Rossi" not in text and ".pdf" not in text and "atto" not in text


# --- source lines -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        ({"page_start": 3, "page_end": 3}, "C/F/a.pdf, pag. 3"),
        ({"page_start": 3, "page_end": 4}, "C/F/a.pdf, pagg. 3-4"),
        (
            {"file_type": "docx", "rel_path": "C/F/a.docx", "page_start": None, "page_end": None,
             "section_title": "Premesse", "paragraph": 12, "paragraph_end": 12},
            "C/F/a.docx, sezione «Premesse», par. 12",
        ),
        (
            {"file_type": "docx", "rel_path": "C/F/a.docx", "page_start": None, "page_end": None,
             "section_title": "Premesse", "paragraph": 12, "paragraph_end": 14},
            "C/F/a.docx, sezione «Premesse», parr. 12-14",
        ),
        (
            {"file_type": "docx", "rel_path": "C/F/a.docx", "page_start": None, "page_end": None,
             "section_title": "", "paragraph": 2, "paragraph_end": 2},
            "C/F/a.docx, par. 2",
        ),
        ({"page_start": None, "page_end": None}, "C/F/a.pdf"),
    ],
)  # fmt: skip
def test_source_line_format(kw: dict[str, Any], expected: str) -> None:
    assert format_source(SourceRef.from_passage(passage("S1", **kw))) == expected


# --- filter: recognition ------------------------------------------------------------------------


def test_valid_citations_are_numbered_in_order_of_first_appearance() -> None:
    f = make_filter()
    out = run(f, ["Vale [S2] e anche [S1], ancora [S2]."])
    body, _, sources = out.partition("\n\nFonti:\n")
    assert body == "Vale [1] e anche [2], ancora [1]."
    assert sources.splitlines() == ["[1] C/F/d2.pdf, pag. 3", "[2] C/F/d1.pdf, pag. 3"]
    assert (f.valid, f.removed) == (3, 0)


def test_group_forms() -> None:
    out = run(make_filter(), ["a [S1, S2] b [S1][S3] c"])
    body = out.split("\n\nFonti:")[0]
    assert body == "a [1][2] b [1][3] c"


def test_not_provided_and_numeric_forms_are_removed_and_counted() -> None:
    f = make_filter(2)
    out = run(f, ["x [S99] y [S0] z [S1, S7] w [3]."])
    body = out.split("\n\nFonti:")[0]
    assert body.startswith("x  y  z [1] w .")
    assert (f.valid, f.removed) == (1, 4)
    assert removed_warning(4) in out


def test_unrecognised_forms_stay_as_text_and_are_not_citations() -> None:
    f = make_filter()
    out = run(f, ["vedi (S1) oppure S1 oppure [Sx] oppure [S] oppure [ S1 ]"])
    assert out.startswith("vedi (S1) oppure S1 oppure [Sx] oppure [S] oppure [ S1 ]")
    assert "Fonti" not in out
    assert (f.valid, f.removed) == (0, 0)
    assert WARNING_NO_VALID_CITATION in out  # passages existed and nothing valid was cited


def test_no_passages_no_warning_when_nothing_is_cited() -> None:
    f = CitationFilter({})
    assert run(f, ["niente"]) == "niente"


def test_with_passages_and_no_citation_there_is_the_warning() -> None:
    out = run(make_filter(), ["risposta senza fonti"])
    assert out == "risposta senza fonti\n\n" + WARNING_NO_VALID_CITATION


def test_only_removed_citations_give_both_warnings() -> None:
    out = run(make_filter(), ["dato [S9]"])
    assert removed_warning(1) in out and WARNING_NO_VALID_CITATION in out
    assert "Fonti" not in out


def test_uncited_passage_is_not_among_the_sources() -> None:
    out = run(make_filter(3), ["solo [S3]"])
    assert "d3.pdf" in out and "d1.pdf" not in out and "d2.pdf" not in out


def test_warning_wording() -> None:
    assert removed_warning(1) == "1 citazione non verificabile è stata rimossa."
    assert removed_warning(3) == "3 citazioni non verificabili sono state rimosse."
    assert WARNING_NO_VALID_CITATION == (
        "La risposta non contiene citazioni verificabili: controllarla sui documenti."
    )


# --- filter: streaming --------------------------------------------------------------------------


def test_identifier_split_between_chunks_is_recomposed() -> None:
    f = make_filter()
    emitted = [f.feed(c) for c in ["valore [", "S", "1", "]", " fine"]]
    assert "".join(emitted) == "valore [1] fine"
    assert emitted[0] == "valore "  # the open bracket is held back


@pytest.mark.parametrize("size", [1, 2, 3, 5])
def test_any_chunking_gives_the_same_output(size: int) -> None:
    text = "a [S1, S2] b [S9] c [S3][S1] d [S d [ e (S1) f [S2"
    whole = run(make_filter(), [text])
    pieces = [text[i : i + size] for i in range(0, len(text), size)]
    assert run(make_filter(), pieces) == whole


def test_the_held_buffer_is_bounded_and_a_stray_bracket_is_flushed() -> None:
    f = make_filter()
    out = f.feed("testo [" + "S1, " * 40)
    assert out.startswith("testo [")  # not a citation: flushed as text once it cannot become one
    assert f.held_chars <= CitationFilter.MAX_HELD
    f.feed("x" * 100)
    assert f.held_chars <= CitationFilter.MAX_HELD


def test_an_unfinished_bracket_at_the_end_is_flushed_as_text() -> None:
    out = run(make_filter(), ["fine [S1"])
    assert out.startswith("fine [S1")


# --- overlap (informative) ----------------------------------------------------------------------


def test_lexical_overlap_is_a_number_and_never_removes() -> None:
    assert lexical_overlap("il canone mensile è di mille euro", "canone mensile mille euro") > 0.5
    assert lexical_overlap("nulla in comune", "altro testo diverso") == 0.0
    assert lexical_overlap("", "x") == 0.0
    f = CitationFilter({"S1": SourceRef.from_passage(passage("S1", text="canone mensile"))})
    out = run(f, ["parole del tutto diverse dal brano [S1]"])
    assert "[1]" in out  # low overlap does not remove (D8)
    assert len(f.overlaps) == 1 and 0.0 <= f.overlaps[0] <= 1.0


# --- INV-9 property -----------------------------------------------------------------------------

PIECES = [
    "[S1]", "[S2]", "[S3]", "[S9]", "[S0]", "[S1, S2]", "[S2, S8]", "[1]", "[2]", "[7]", "(S1)",
    "S2", "[S", "S1]", "]", "[", " testo ", "ancora ", ".", "\n", "[S1][S3]", "[S 1]", "[s1]",
]  # fmt: skip
SOURCE_ROW = re.compile(r"^\[(\d+)\] (.+)$")


@pytest.mark.parametrize("seed", range(60))
def test_inv9_every_emitted_citation_has_a_source_of_a_retrieved_passage(seed: int) -> None:
    rng = random.Random(seed)
    f = make_filter(3)
    text = "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 25)))
    chunks: list[str] = []
    i = 0
    while i < len(text):
        step = rng.randint(1, 6)
        chunks.append(text[i : i + step])
        i += step
    out = run(f, chunks)
    body, sep, tail = out.partition("\n\nFonti:\n")
    rows: dict[int, str] = {}
    if sep:
        lines = tail.split("\n\n")[0].splitlines()
        for line in lines:
            m = SOURCE_ROW.match(line)
            assert m, "source row malformed"
            rows[int(m.group(1))] = m.group(2)
    shown = {int(n) for n in re.findall(r"\[(\d+)\]", body)}
    assert shown <= set(rows), "citation without a source row"
    assert set(rows) == set(range(1, len(rows) + 1))
    assert set(rows) <= shown, "source row without a citation"
    allowed = {
        format_source(SourceRef.from_passage(passage(f"S{i}", f"C/F/d{i}.pdf"))) for i in (1, 2, 3)
    }
    assert set(rows.values()) <= allowed
    if not sep:
        assert not shown, "citation shown without sources"
