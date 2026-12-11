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
    body, _, sources = out.partition("\n\nFonti verificate dal sistema:\n")
    assert body == "Vale [1] e anche [2], ancora [1]."
    assert sources.splitlines() == ["[1] C/F/d2.pdf, pag. 3", "[2] C/F/d1.pdf, pag. 3"]
    assert (f.valid, f.removed) == (3, 0)


def test_group_forms() -> None:
    out = run(make_filter(), ["a [S1, S2] b [S1][S3] c"])
    body = out.split("\n\nFonti verificate dal sistema:")[0]
    assert body == "a [1][2] b [1][3] c"


def test_not_provided_and_numeric_forms_are_removed_and_counted() -> None:
    f = make_filter(2)
    out = run(f, ["x [S99] y [S0] z [S1, S7] w [3]."])
    body = out.split("\n\nFonti verificate dal sistema:")[0]
    assert body.startswith("x  y  z [1] w .")
    assert (f.valid, f.removed) == (1, 4)
    assert removed_warning(4) in out


def test_unrecognised_forms_stay_as_text_and_are_not_citations() -> None:
    f = make_filter()
    out = run(f, ["vedi (S1) oppure S1 oppure [Sx] oppure [S]"])
    assert out.startswith("vedi (S1) oppure S1 oppure [Sx] oppure [S]")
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
    assert out == "testo "  # a valid-looking prefix is held, never emitted raw
    assert f.held_chars <= CitationFilter.MAX_HELD
    out = f.feed("x" * 100)  # it cannot become a marker any more: flushed as text
    assert out.startswith("[S1, ") and f.held_chars == 0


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
    body, sep, tail = out.partition("\n\nFonti verificate dal sistema:\n")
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


# --- review round 1 (plan 009): one grammar for every citation marker ------------------------
# Any bracket group (ASCII or full width) made only of digits, S, ^, spaces and the separators
# `,;-–` is a citation marker: valid labels are renumbered, everything else is removed and
# counted. Streaming one character at a time must give exactly the same text and counts.

HOSTILE = [
    "[1, 1]",
    "[2-3]",
    "[1,2]",
    "[ 3 ]",
    "[3 ]",
    "[^3]",
    "\uff3b3\uff3d",
    "[2–3]",
    "[1;2]",
    "[S7, S8, S9, S10, S11, S12, S13, S14]",
    "[S1-S3]",
    "[S 1]",
    "[^S1]",
    "\uff3bS1\uff3d",
    "[S1, S2, S3, S1, S2, S3, S1, S2, S3, S1, S2, S3, S1, S2, S3]",
    "[" + ", ".join(f"S{i}" for i in range(1, 400)) + "]",
]
MARKER = re.compile(r"[\[\uff3b][\dS^\s,;\-–]*\d[\dS^\s,;\-–]*[\]\uff3d]")


def outcome(f: CitationFilter, chunks: list[str]) -> tuple[str, int, int, list[str]]:
    return run(f, chunks), f.valid, f.removed, f.shown_labels


@pytest.mark.parametrize("marker", HOSTILE)
def test_blocks_and_one_character_streams_are_equivalent_on_hostile_markers(marker: str) -> None:
    text = f"Inizio {marker} fine. Poi [S1] e [S2, S3]."
    block = outcome(make_filter(), [text])
    streamed = outcome(make_filter(), list(text))
    assert block == streamed
    body = block[0].split("\n\nFonti")[0]
    assert marker not in body  # never shown raw
    assert re.findall(r"\[(\d+)\]", body) != []  # the genuine citations are still there


@pytest.mark.parametrize("marker", [h for h in HOSTILE if "S" not in h or "S1-" in h])
def test_a_numeric_or_malformed_group_is_removed_and_counted(marker: str) -> None:
    f = make_filter()
    out = run(f, [f"a {marker} b"])
    body = out.split("\n\nFonti")[0].split("\n\n")[0]
    assert body == "a  b" and f.valid == 0 and f.removed == 1
    assert "1 citazione non verificabile è stata rimossa." in out
    assert not MARKER.search(body)


def test_a_long_group_of_valid_labels_is_renumbered_in_every_mode() -> None:
    marker = "[" + ", ".join(["S1", "S2", "S3"] * 8) + "]"
    assert len(marker) > CitationFilter.MAX_HELD or len(marker) > 32
    for chunks in ([f"x {marker} y"], list(f"x {marker} y")):
        f = make_filter()
        out = run(f, chunks)
        assert out.split("\n\n")[0] == "x " + "[1][2][3]" * 8 + " y"
        assert f.valid == 24 and f.removed == 0


def test_a_long_valid_prefix_is_never_emitted_raw_while_streaming() -> None:
    f = make_filter()
    emitted = ""
    for ch in "[S1, S2, S3, S1, S2, S3, S1, S2, S3, S1":  # still open: nothing may leave
        emitted += f.feed(ch)
    assert emitted == ""
    emitted += f.feed("]")
    assert emitted == "[1][2][3][1][2][3][1][2][3][1]"


def test_a_group_that_is_not_a_marker_is_plain_text() -> None:
    f = make_filter()
    out = run(f, ["vedi [art. 5] e [abc] e [ ] e [,] e (S1)"])
    assert out.startswith("vedi [art. 5] e [abc] e [ ] e [,] e (S1)")
    assert f.removed == 0


def test_contains_marker_and_neutralize_follow_the_same_grammar() -> None:
    from llw_core.rag.citations import contains_marker, neutralize_markers

    for marker in HOSTILE:
        assert contains_marker(f"x {marker} y"), marker
        assert not MARKER.search(neutralize_markers(f"x {marker} y")), marker
    assert not contains_marker("vedi [art. 5] e (S1) e S2")
    assert neutralize_markers("art. 5 [abc] senza marcatori") == "art. 5 [abc] senza marcatori"


def test_the_context_message_carries_no_marker_inside_the_passages() -> None:
    texts = ["come [S1] e [S9, S2]", "vedi [2-3] e ［3］"]
    passages = [passage(f"S{i}", text=t) for i, t in enumerate(texts, start=1)]
    message = build_context_message(passages)
    assert len(MARKER.findall(message)) == 2  # only the two labels written by the core
    assert "come" in message and "vedi" in message  # the text itself is kept


def test_the_sources_header_cannot_be_imitated_by_a_plain_label() -> None:
    from llw_core.rag.citations import SOURCES_HEADER

    assert SOURCES_HEADER == "\n\nFonti verificate dal sistema:\n"


# --- review round 3 (plan 009): linear scanner, invisible characters, dashes, backslashes ----

SUBTLE = [
    "[\u200b3]",
    "[3\u00ad]",
    "[\u20603]",
    "[1\ufeff]",
    "[2\u20103]",
    "[2\u20143]",
    "[2\u22123]",
    "[2\u20113]",
    "\\[3\\]",
    "\\[3]",
    "[3\\]",
    "[\u00b3]",
    "[\u00b9]",
    "[\u2460]",
]


@pytest.mark.parametrize("marker", SUBTLE)
def test_invisible_characters_dashes_and_backslashes_are_part_of_the_marker(marker: str) -> None:
    from llw_core.rag.citations import contains_marker, neutralize_markers, strip_labels

    text = f"a {marker} b"
    assert contains_marker(text)
    assert not contains_marker(neutralize_markers(text)), marker
    assert strip_labels(text) == "a  b", marker
    block = outcome(make_filter(), [text + " [S1]."])
    streamed = outcome(make_filter(), list(text + " [S1]."))
    assert block == streamed
    assert block[2] == 1 and block[1] == 1  # removed once, the genuine citation stays
    assert marker not in block[0].split("\n\n")[0]


@pytest.mark.parametrize("text", ["[**3**]", "[1 e 2]", "[3, p. 4]", "[S1, pag. 3]", "&#91;3&#93;"])
def test_forms_left_to_the_debt_stay_plain_text(text: str) -> None:
    # Markdown, HTML entities and Italian words inside the brackets: DEBT T-48 (not markers).
    f = make_filter()
    assert run(f, [f"a {text} b"]).startswith(f"a {text} b") and f.removed == 0


@pytest.mark.parametrize("tail", ["(http://x)", " (http://x)", "(x"])
def test_a_citation_is_never_followed_directly_by_a_parenthesis(tail: str) -> None:
    text = f"vedi [S1]{tail} e [S2][3]{tail}"
    block = outcome(make_filter(), [text])
    assert block == outcome(make_filter(), list(text))
    assert "](" not in block[0]  # no Markdown link made of a verified number
    assert "[1] (" in block[0]


def test_a_citation_followed_by_a_parenthesis_split_across_chunks() -> None:
    f = make_filter()
    out = f.feed("vedi [S1]") + f.feed("(http://x)") + f.finish()
    assert out.startswith("vedi [1] (http://x)")


@pytest.mark.parametrize(
    "text",
    ["[" * 200_000, "[1 " * 70_000, "[" + "1 " * 100_000, "\\[" * 100_000, "[1" + " " * 4100 + "]"],
)
def test_scanning_is_linear_on_pathological_input(text: str) -> None:
    import time

    from llw_core.rag.citations import contains_marker, neutralize_markers, strip_labels

    for fn in (contains_marker, neutralize_markers, strip_labels):
        started = time.perf_counter()
        fn(text)
        assert time.perf_counter() - started < 1.0, fn.__name__
    started = time.perf_counter()
    run(make_filter(), [text])
    assert time.perf_counter() - started < 1.0


# --- diagnostics and prompt of plan 010, step 10 (D13, T-49) -------------------------------------


def test_the_filter_counts_the_forms_without_changing_the_output() -> None:
    f = make_filter(2)
    text = "A [S1]. B [3]. C [S9]. D S2 e (S1) ancora [1, 1]."
    out = run(f, [text])
    assert (f.valid, f.removed) == (1, 3)
    assert (f.removed_numeric, f.removed_unknown_label) == (2, 1)
    assert f.bare_labels == 2
    reference = make_filter(2)
    assert out == run(reference, [text[i : i + 1] for i in range(len(text))])
    assert "S2 e (S1)" in out  # bare labels stay plain text, never a citation


def test_the_counts_do_not_depend_on_chunking() -> None:
    text = "x S1 y [S1] z (S2) [7] [S8] fine"
    whole, pieces = make_filter(2), make_filter(2)
    run(whole, [text])
    run(pieces, list(text))
    got = [(f.removed_numeric, f.removed_unknown_label, f.bare_labels) for f in (whole, pieces)]
    assert got[0] == got[1] == (1, 1, 2)


def test_words_that_only_contain_s_and_digits_are_not_bare_labels() -> None:
    f = make_filter(1)
    run(f, ["La sentenza S1000 e il codice AS1 e MS2 non sono etichette; neppure S12345."])
    assert f.bare_labels == 0


def test_the_prompt_has_a_fixed_example_and_a_fixed_reminder() -> None:
    from llw_core.rag.archive_prompt import QUESTION_REMINDER

    assert "[S1]" in ARCHIVE_SYSTEM_PROMPT and "[S2]" in ARCHIVE_SYSTEM_PROMPT
    assert "Esempio" in ARCHIVE_SYSTEM_PROMPT
    assert "{" not in QUESTION_REMINDER and "[S1]" in QUESTION_REMINDER
    assert isinstance(QUESTION_REMINDER, str)
