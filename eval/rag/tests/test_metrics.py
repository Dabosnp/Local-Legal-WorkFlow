"""Pure metric functions (plan 008, step 3), on invented data."""

from llw_eval_rag import metrics as m

SNIPPET = "la somma di euro 1.000,00 oltre interessi"


def chunk(text: str, **kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "rel_path": "a/b.pdf", "text": text, "page_start": 1, "page_end": 1,
        "section": None, "paragraph": None, "paragraph_end": None,
    }  # fmt: skip
    base.update(kw)
    return base


def expected(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "path": "a/b.pdf", "page": 1, "section": None, "paragraph": None, "snippet": SNIPPET,
    }  # fmt: skip
    base.update(kw)
    return base


def test_normalize_joins_hyphenated_line_breaks() -> None:
    assert m.normalize("la som-\nma  di\neuro") == "la somma di euro"


def test_page_accuracy_pdf() -> None:
    chunks = {"a/b.pdf": [chunk(f"Testo: {SNIPPET}.", page_start=2, page_end=3)]}
    assert m.page_accuracy([expected(page=3)], chunks) == 1.0
    assert m.page_accuracy([expected(page=4)], chunks) == 0.0
    assert m.page_accuracy([expected(page=1)], chunks) == 0.0


def test_page_accuracy_docx_uses_section_and_paragraph() -> None:
    exp = expected(page=None, section="Art. 3", paragraph=7)
    ok = {
        "a/b.pdf": [
            chunk(
                SNIPPET,
                page_start=None,
                page_end=None,
                section="Art. 3",
                paragraph=6,
                paragraph_end=8,
            )
        ]
    }
    wrong = {"a/b.pdf": [chunk(SNIPPET, page_start=None, section="Art. 2", paragraph=6,
                               paragraph_end=8)]}  # fmt: skip
    assert m.page_accuracy([exp], ok) == 1.0
    assert m.page_accuracy([exp], wrong) == 0.0


def test_no_chunks_means_zero() -> None:
    assert m.page_accuracy([expected()], {}) == 0.0
    assert m.chunk_coverage([expected()], {}) == 0.0
    assert m.page_accuracy([], {}) == 0.0


def test_chunk_coverage_needs_one_chunk() -> None:
    half_a, half_b = "la somma di euro", "1.000,00 oltre interessi"
    split = {"a/b.pdf": [chunk(half_a), chunk(half_b)]}
    whole = {"a/b.pdf": [chunk(f"x {SNIPPET} y")]}
    assert m.chunk_coverage([expected()], split) == 0.0
    assert m.chunk_coverage([expected()], whole) == 1.0


def test_ocr_snippet_recall_tolerates_ocr_noise() -> None:
    noisy = chunk("la s0mma di euro 1.000,00 oitre interessi")
    assert m.ocr_snippet_recall([expected()], {"a/b.pdf": [noisy]}, threshold=0.9) == 1.0
    assert m.ocr_snippet_recall([expected()], {"a/b.pdf": [chunk("testo diverso")]}, 0.9) == 0.0
    assert m.ocr_snippet_recall([], {}, 0.9) == 0.0


def test_recall_at_k_and_mrr() -> None:
    ranked = [
        [chunk("altro"), chunk(SNIPPET)],  # hit at rank 2
        [chunk("altro"), chunk("altro ancora")],  # miss
        [chunk(SNIPPET)],  # hit at rank 1
    ]
    exps = [expected(), expected(), expected()]
    assert m.recall_at_k(ranked, exps, 5) == 2 / 3
    assert m.recall_at_k(ranked, exps, 1) == 1 / 3
    assert m.mrr(ranked, exps) == (0.5 + 0.0 + 1.0) / 3
    assert m.recall_at_k([], [], 5) == 0.0


def test_low_text_flagged() -> None:
    assert m.low_text_flagged({"a", "b", "c"}, {"a", "b"}) == 1.0
    assert m.low_text_flagged({"a"}, {"a", "b"}) == 0.5
    assert m.low_text_flagged(set(), set()) == 1.0
    assert m.low_text_flagged({"x"}, set()) == 1.0  # nothing expected: no gate to fail


# --- plan 009, step 14: "not found" and citations -------------------------------------------

KINDS = ["answerable", "answerable", "unanswerable", "unanswerable", "unanswerable"]


def test_not_found_accuracy_counts_only_unanswerable_questions() -> None:
    outcomes = ["ok", "not_found", "not_found", "ok", "not_found"]
    assert m.not_found_accuracy(KINDS, outcomes) == 2 / 3
    assert m.not_found_accuracy(["answerable"], ["ok"]) == 0.0  # nothing to find: no credit
    assert m.not_found_accuracy([], []) == 0.0


def test_false_not_found_rate_counts_only_answerable_questions() -> None:
    outcomes = ["ok", "not_found", "not_found", "ok", "not_found"]
    assert m.false_not_found_rate(KINDS, outcomes) == 0.5
    assert m.false_not_found_rate(["unanswerable"], ["not_found"]) == 0.0
    assert m.false_not_found_rate([], []) == 0.0


def test_citation_validity_is_shown_and_retrieved_over_shown() -> None:
    shown = [["a", "b"], [], ["c"]]
    retrieved = [{"a", "b", "x"}, {"y"}, {"d"}]
    assert m.citation_validity(shown, retrieved) == 2 / 3
    assert m.citation_validity([[], []], [set(), set()]) == 1.0  # nothing shown, nothing invalid
    assert m.citation_validity([["a"]], [{"a"}]) == 1.0


def test_answer_has_citation_is_the_share_of_answers_with_a_shown_citation() -> None:
    assert m.answer_has_citation([["a"], [], ["b", "c"], []]) == 0.5
    assert m.answer_has_citation([]) == 0.0


def test_citation_accuracy_needs_the_expected_document_and_position() -> None:
    exp = [expected(page=3)]
    right = [chunk("t", page_start=2, page_end=3)]
    other_page = [chunk("t", page_start=5, page_end=5)]
    other_doc = [chunk("t", rel_path="x/y.pdf", page_start=3, page_end=3)]
    docx = [chunk("t", page_start=None, page_end=None, section="Art. 3", paragraph=7,
                  paragraph_end=8)]  # fmt: skip
    docx_exp = [expected(page=None, section="Art. 3", paragraph=7)]
    assert m.citation_accuracy([exp, exp, exp], [right, other_page, other_doc]) == 1 / 3
    assert m.citation_accuracy([docx_exp], [docx]) == 1.0
    assert m.citation_accuracy([exp], [[]]) == 0.0  # no citation shown
    assert m.citation_accuracy([], []) == 0.0


def test_practice_accuracy_and_wrong_restriction() -> None:
    expected = ["A/x", None, "ambiguous", "B/y", None]
    got = ["A/x", None, "ambiguous", "C/z", "D/w"]
    assert m.practice_accuracy(expected, got) == 3 / 5
    assert m.practice_wrong_restriction(expected, got) == 2.0  # C/z instead of B/y, D/w instead of none
    assert m.practice_wrong_restriction(["A"], ["ambiguous"]) == 0.0
    assert m.practice_accuracy([], []) == 0.0
