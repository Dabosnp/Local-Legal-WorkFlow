"""eval_cli measurement (plan 008, step 16) on a tiny synthetic index: metrics and report."""

import json
from pathlib import Path

from fakes import make_passage

from llw_core.rag.chunking import Chunk
from llw_core.rag.eval_cli import _measure
from llw_core.rag.index import ChunkIndex, IndexSpec
from llw_core.rag.state import StateDB

SPEC = IndexSpec("bge-m3:567m", "sha256:" + "ab" * 32, 1024, "c1")
SNIP_A = "Il canone mensile e di mille euro."
SNIP_B = "La parte convenuta e condannata alle spese."


class FakeEmbed:
    """Question i maps to axis i, so the right chunk is the nearest one."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * 1024
            v[0 if "canone" in t else 1] = 1.0
            out.append(v)
        return out


def _chunk(doc_id: int, text: str, page: int) -> Chunk:
    return Chunk(
        chunk_id=f"c{doc_id}", doc_id=doc_id, ordinal=0, text=text, body=text, page_start=page,
        page_end=page, section=None, paragraph=None, paragraph_end=None, section_title="",
        token_count=5,
    )  # fmt: skip


def test_measure_reports_metrics_and_no_content(tmp_path: Path) -> None:
    state = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    index = ChunkIndex.open(tmp_path, state, SPEC)
    manifest = {"files": [], "schema_version": 1}
    for rel, snip, page, axis in (("A/a.pdf", SNIP_A, 2, 0), ("B/b.pdf", SNIP_B, 1, 1)):
        doc = state.add_document(
            rel_path=rel, cliente=rel[0], fascicolo="F", size=1, mtime_ns=1, sha256="0" * 64,
            file_type="pdf",
        )  # fmt: skip
        state.transition(doc.doc_id, "processing")
        state.transition(doc.doc_id, "indexed")
        vector = [0.0] * 1024
        vector[axis] = 1.0
        index.replace_document(
            doc_id=doc.doc_id, rel_path=rel, cliente=rel[0], fascicolo="F", file_type="pdf",
            ocr=False, chunks=[_chunk(doc.doc_id, snip, page)], vectors=[vector],
        )  # fmt: skip
        manifest["files"].append(  # type: ignore[attr-defined]
            {"path": rel, "type": "pdf-text", "low_text": False, "split": "dev", "in_schema": True}
        )
    gold = {
        "questions": [
            {"id": "q1", "kind": "answerable", "question": "Qual e il canone?",
             "expected": [{"path": "A/a.pdf", "page": 2, "snippet": SNIP_A, "section": None,
                           "paragraph": None}]},
            {"id": "q2", "kind": "answerable", "question": "Chi paga le spese?",
             "expected": [{"path": "B/b.pdf", "page": 1, "snippet": SNIP_B, "section": None,
                           "paragraph": None}]},
            {"id": "q3", "kind": "unanswerable", "question": "Altro?", "expected": []},
        ]
    }  # fmt: skip
    index.ensure_fts_index()
    report = _measure("dev", gold, manifest, state, index, FakeEmbed())  # type: ignore[arg-type]
    assert report["metrics"]["chunk_coverage"] == 1.0
    assert report["metrics"]["page_accuracy"] == 1.0
    assert report["metrics"]["recall_at_5"] == 1.0 and report["metrics"]["mrr"] == 1.0
    assert report["metrics"]["low_text_flagged"] == 1.0
    assert report["counts"]["questions"] == 2 and report["counts"]["indexed"] == 2
    dumped = json.dumps(report)
    for text in (SNIP_A, SNIP_B, "A/a.pdf", "canone"):
        assert text not in dumped


class StubRetriever:
    """Answers "ok" with one passage for questions about the rent, "not_found" otherwise."""

    async def retrieve(self, user: object, question: str, filters: dict[str, str]) -> object:
        from llw_core.rag.retrieve import RetrievalResult

        if "canone" not in question:
            return RetrievalResult("not_found", [], 0, 0, 3)
        passage = make_passage("S1", SNIP_A, rel_path="A/a.pdf", page_start=2, page_end=2)
        return RetrievalResult("ok", [passage], 1, 1, 5)


def test_retrieval_pass_reports_not_found_and_latency_without_generation() -> None:
    import asyncio

    from llw_core.rag.eval_cli import _retrieval_pass

    gold = {
        "questions": [
            {"id": "q1", "kind": "answerable", "question": "Qual e il canone?",
             "expected": [{"path": "A/a.pdf", "page": 2, "snippet": SNIP_A, "section": None,
                           "paragraph": None}]},
            {"id": "q2", "kind": "unanswerable", "question": "Altro?", "expected": []},
        ]
    }  # fmt: skip
    metrics, latency = asyncio.run(
        _retrieval_pass(gold, StubRetriever(), None, None, "", "dev_v2", False)  # type: ignore[arg-type]
    )
    assert metrics["not_found_accuracy"] == 1.0
    assert metrics["false_not_found_rate"] == 0.0
    assert metrics["hybrid_recall_at_5"] == 1.0
    assert "citation_validity" not in metrics  # only with --generate
    assert set(latency) == {"retrieval_ms_p50_dev_v2", "retrieval_ms_p95_dev_v2"}
