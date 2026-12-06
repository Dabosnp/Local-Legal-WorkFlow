"""Structural chunking with provenance (plan 008, step 9; D8, INV-9 groundwork).

The chunker is Docling's ``HybridChunker`` with the bge-m3 tokenizer shipped in the image. Every
chunk carries its provenance: pages for PDFs, section and paragraph range for DOCX (D7). The
section title is prepended to the indexed text; provenance stays that of the body.
Chunk identifiers are stable: SHA-256 of (document id, file hash, chunker version, ordinal).
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llw_core.rag.convert import Block, ParsedDocument

# hybrid-2: chunk ids now include the document id (bump forces a full rebuild of the index)
CHUNKER_VERSION = "hybrid-2"


def chunk_id(doc_id: int, file_sha256: str, version: str, ordinal: int) -> str:
    """Stable per document; identical copies in other folders are other documents."""
    return hashlib.sha256(f"{doc_id}:{file_sha256}:{version}:{ordinal}".encode()).hexdigest()


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: int
    ordinal: int
    text: str = field(repr=False)  # section title + body: what is embedded and indexed
    body: str = field(repr=False)
    page_start: int | None
    page_end: int | None
    section: str | None = field(repr=False)
    paragraph: int | None
    paragraph_end: int | None
    section_title: str = field(repr=False)
    token_count: int


class DocChunker:
    def __init__(
        self, tokenizer_dir: Path, max_tokens: int = 512, version: str = CHUNKER_VERSION
    ) -> None:
        from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
        from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
        from transformers import AutoTokenizer

        self.tokenizer_dir = tokenizer_dir
        self.version = version
        self._tokenizer = AutoTokenizer.from_pretrained(str(tokenizer_dir), local_files_only=True)
        self._chunker = HybridChunker(
            tokenizer=HuggingFaceTokenizer(tokenizer=self._tokenizer, max_tokens=max_tokens),
            merge_peers=True,
        )

    def count_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False))

    def chunk(self, parsed: ParsedDocument, file_sha256: str, doc_id: int) -> list[Chunk]:
        from docling_core.types.doc.document import DoclingDocument

        document = DoclingDocument.model_validate_json(parsed.document_json)
        by_ref: dict[str, Block] = {b.ref: b for b in parsed.blocks}
        out: list[Chunk] = []
        for raw in self._chunker.chunk(document):
            meta: Any = raw.meta
            items: list[Any] = list(meta.doc_items)
            refs = [str(it.self_ref) for it in items]
            pages = sorted({int(p.page_no) for it in items for p in it.prov})
            numbers = sorted(
                n for r in refs if (n := (by_ref[r].paragraph if r in by_ref else None)) is not None
            )
            headings = list(meta.headings or [])
            title = str(headings[-1]) if headings else ""
            section = by_ref[refs[0]].section if refs and refs[0] in by_ref else None
            if numbers:
                section = by_ref[
                    next(r for r in refs if r in by_ref and by_ref[r].paragraph)
                ].section
            text = self._chunker.contextualize(raw)
            ordinal = len(out)
            out.append(
                Chunk(
                    chunk_id=chunk_id(doc_id, file_sha256, self.version, ordinal),
                    doc_id=doc_id,
                    ordinal=ordinal,
                    text=text,
                    body=str(raw.text),
                    page_start=pages[0] if pages and parsed.file_type == "pdf" else None,
                    page_end=pages[-1] if pages and parsed.file_type == "pdf" else None,
                    section=section if parsed.file_type == "docx" else None,
                    paragraph=numbers[0] if numbers else None,
                    paragraph_end=numbers[-1] if numbers else None,
                    section_title=title,
                    token_count=self.count_tokens(text),
                )
            )
        return out
