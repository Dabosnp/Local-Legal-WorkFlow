"""Chunking with provenance (plan 008, step 9; D8, groundwork of INV-9)."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from llw_eval_rag.metrics import normalize

from llw_core.rag.chunking import CHUNKER_VERSION, Chunk, DocChunker, chunk_id
from llw_core.rag.convert import ParsedDocument, convert_file
from llw_core.rag.settings import RagSettings

REPO = Path(__file__).resolve().parents[3]
MANIFEST: dict[str, Any] = json.loads(
    (REPO / "eval/rag/corpus.manifest.json").read_text(encoding="utf-8")
)
GOLD: dict[str, Any] = json.loads(
    (REPO / "eval/rag/gold_questions.json").read_text(encoding="utf-8")
)
BY_PATH = {e["path"]: e for e in MANIFEST["files"]}


@pytest.fixture(scope="module")
def chunker(docling_models: Path) -> DocChunker:
    return DocChunker(docling_models / "BAAI--bge-m3", max_tokens=512)


def sample_paths(file_type: str, count: int) -> list[str]:
    seen: list[str] = []
    for q in GOLD["questions"]:
        for e in q["expected"]:
            if BY_PATH[e["path"]]["type"] == file_type and e["path"] not in seen:
                seen.append(e["path"])
    return seen[:count]


@pytest.fixture(scope="module")
def parsed_pdf(rag_corpus: Path, docling_models: Path) -> dict[str, ParsedDocument]:
    settings = RagSettings()
    return {
        p: convert_file(rag_corpus / p, settings, ocr_enabled=False)
        for p in sample_paths("pdf-text", 4)
    }


@pytest.fixture(scope="module")
def parsed_docx(rag_corpus: Path, docling_models: Path) -> dict[str, ParsedDocument]:
    settings = RagSettings()
    return {
        p: convert_file(rag_corpus / p, settings, ocr_enabled=False)
        for p in sample_paths("docx", 3)
    }


def sha(path: str) -> str:
    return str(BY_PATH[path]["sha256"])


def test_chunk_id_is_stable_and_versioned() -> None:
    expected = hashlib.sha256(f"7:abc:{CHUNKER_VERSION}:3".encode()).hexdigest()
    assert chunk_id(7, "abc", CHUNKER_VERSION, 3) == expected
    assert chunk_id(7, "abc", "other", 3) != expected
    assert chunk_id(7, "abc", CHUNKER_VERSION, 4) != expected


def test_chunk_id_differs_between_documents_with_identical_content() -> None:
    # Identical copies in different folders are distinct documents: ids must not collide.
    assert chunk_id(1, "abc", CHUNKER_VERSION, 0) != chunk_id(2, "abc", CHUNKER_VERSION, 0)
    assert chunk_id(1, "abc", CHUNKER_VERSION, 0) == chunk_id(1, "abc", CHUNKER_VERSION, 0)


def test_same_input_same_ids_and_version_changes_ids(
    chunker: DocChunker, parsed_pdf: dict[str, ParsedDocument]
) -> None:
    path, parsed = next(iter(parsed_pdf.items()))
    first = chunker.chunk(parsed, sha(path), doc_id=1)
    second = chunker.chunk(parsed, sha(path), doc_id=1)
    assert [c.chunk_id for c in first] == [c.chunk_id for c in second]
    assert len({c.chunk_id for c in first}) == len(first)
    other = DocChunker(chunker.tokenizer_dir, max_tokens=512, version="test-other")
    assert {c.chunk_id for c in other.chunk(parsed, sha(path), doc_id=1)}.isdisjoint(
        {c.chunk_id for c in first}
    )


def test_every_pdf_chunk_has_provenance_and_respects_the_limit(
    chunker: DocChunker, parsed_pdf: dict[str, ParsedDocument]
) -> None:
    for path, parsed in parsed_pdf.items():
        chunks = chunker.chunk(parsed, sha(path), doc_id=7)
        assert chunks
        for c in chunks:
            assert c.doc_id == 7 and c.text.strip()
            assert c.page_start is not None and c.page_end is not None
            assert 1 <= c.page_start <= c.page_end <= (parsed.pages or 0)
            assert c.token_count <= 512 and c.token_count > 0
            assert c.section is None and c.paragraph is None


def test_section_title_is_prepended_but_provenance_is_the_body(
    chunker: DocChunker, parsed_pdf: dict[str, ParsedDocument]
) -> None:
    path, parsed = next(iter(parsed_pdf.items()))
    titled = [c for c in chunker.chunk(parsed, sha(path), doc_id=1) if c.section_title]
    assert titled
    for c in titled:
        assert c.text.startswith(c.section_title)
        assert c.body and c.body in c.text


def test_small_blocks_are_merged(
    chunker: DocChunker, parsed_pdf: dict[str, ParsedDocument]
) -> None:
    for path, parsed in parsed_pdf.items():
        chunks = chunker.chunk(parsed, sha(path), doc_id=1)
        paragraphs = [b for b in parsed.blocks if b.kind == "paragraph"]
        assert len(chunks) < len(paragraphs)


def test_some_chunk_crosses_a_page(
    chunker: DocChunker, parsed_pdf: dict[str, ParsedDocument]
) -> None:
    crossing = 0
    for path, parsed in parsed_pdf.items():
        crossing += sum(
            c.page_start != c.page_end for c in chunker.chunk(parsed, sha(path), doc_id=1)
        )
    assert crossing >= 1


def test_repeated_headers_and_footers_have_no_chunks(
    chunker: DocChunker, parsed_pdf: dict[str, ParsedDocument]
) -> None:
    for path, parsed in parsed_pdf.items():
        for c in chunker.chunk(parsed, sha(path), doc_id=1):
            assert "Studio Legale Esempio" not in c.text
            assert not normalize(c.body).startswith("Pagina ")


def test_docx_chunks_carry_section_and_paragraph_range(
    chunker: DocChunker, parsed_docx: dict[str, ParsedDocument]
) -> None:
    for path, parsed in parsed_docx.items():
        chunks = chunker.chunk(parsed, sha(path), doc_id=2)
        assert chunks
        for c in chunks:
            assert c.page_start is None and c.page_end is None
            body_paragraphs = c.paragraph is not None and c.paragraph_end is not None
            if not body_paragraphs:
                assert c.section_title  # only heading-only content may lack paragraphs
                continue
            assert c.section is not None and c.paragraph_end >= c.paragraph  # type: ignore[operator]
    exps = [e for q in GOLD["questions"] for e in q["expected"] if e["path"] in parsed_docx]
    for e in exps:
        chunks = chunker.chunk(parsed_docx[e["path"]], sha(e["path"]), doc_id=2)
        hits = [
            c
            for c in chunks
            if normalize(e["snippet"]) in normalize(c.body)
            and c.section == e["section"]
            and c.paragraph is not None
            and c.paragraph_end is not None
            and c.paragraph <= e["paragraph"] <= c.paragraph_end
        ]
        assert hits


def test_chunk_repr_has_no_text() -> None:
    chunk = Chunk(
        chunk_id="x", doc_id=1, ordinal=0, text="MARKER-PII-aa", body="MARKER-PII-aa",
        page_start=1, page_end=1, section=None, paragraph=None, paragraph_end=None,
        section_title="", token_count=3,
    )  # fmt: skip
    if "MARKER-PII" in repr(chunk) + str(chunk):
        pytest.fail("text in repr")
