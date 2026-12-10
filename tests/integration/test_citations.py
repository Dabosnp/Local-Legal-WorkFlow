"""INV-9: no citation is shown without the retrieved passage it points to (plan 009, step 11).

In-process, no Docker: a real LanceDB index on ``tmp_path`` with synthetic passages and
deterministic vectors, the real reader and retriever, the full app, a fake Ollama that writes
answers with valid, invented, malformed and split citations. Every citation shown through
``POST /v1/chat/completions`` (``archivio-locale``, streaming and not) must correspond to a
passage retrieved for that question, with the right file and page or section.
"""

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from _cloud_harness import auth_for, settings_in
from fakes import FakeOllama
from fastapi.testclient import TestClient
from llw_core.auth import UserContext
from llw_core.main import create_app
from llw_core.rag.access import AllowAllFilter
from llw_core.rag.chunking import Chunk
from llw_core.rag.citations import SourceRef, format_source
from llw_core.rag.index import ChunkIndex, ChunkReader, IndexSpec
from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.practice import PracticeMatcher
from llw_core.rag.relevance import FileNameMatcher
from llw_core.rag.retrieve import RetrievalResult, RetrievalScope, Retriever
from llw_core.rag.service import PracticeContext
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import StateDB

DIGEST = "sha256:" + "ab" * 32
SPEC = IndexSpec("bge-m3:567m", DIGEST, 1024, "c1")
SOURCES = "\n\nFonti verificate dal sistema:\n"


def _vector(*weights: tuple[int, float]) -> list[float]:
    v = [0.0] * 1024
    for i, w in weights:
        v[i] = w
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v]


def _chunk(doc_id: int, text: str, **kw: Any) -> Chunk:
    base: dict[str, Any] = {
        "chunk_id": f"c{doc_id}", "doc_id": doc_id, "ordinal": 0, "text": text, "body": text,
        "page_start": None, "page_end": None, "section": None, "paragraph": None,
        "paragraph_end": None, "section_title": "", "token_count": 8,
    }  # fmt: skip
    base.update(kw)
    return Chunk(**base)


def build_index(index_dir: Path) -> None:
    state = StateDB(index_dir / "state.db", index_dir=index_dir)
    index = ChunkIndex.open(index_dir, state, SPEC)
    docs = [
        (1, "Rossi", "2026-014", "pdf", "Il canone mensile di locazione e pari a mille euro.",
         {"page_start": 2, "page_end": 3}, _vector((0, 1.0))),
        (2, "Bianchi", "2026-021", "docx", "L'assemblea ha approvato il bilancio dell'esercizio.",
         {"section": "1", "paragraph": 4, "paragraph_end": 5, "section_title": "Premesse"},
         _vector((0, 1.0), (1, 1.0))),
        (3, "Rossi", "2026-014", "pdf", "La sentenza condanna la parte al pagamento delle spese.",
         {"page_start": 7, "page_end": 7}, _vector((0, 1.0), (2, 1.0))),
    ]  # fmt: skip
    for doc_id, cliente, fascicolo, file_type, text, where, vector in docs:
        index.replace_document(
            doc_id=doc_id, rel_path=f"{cliente}/{fascicolo}/atto{doc_id}.{file_type}",
            cliente=cliente, fascicolo=fascicolo, file_type=file_type, ocr=False,
            chunks=[_chunk(doc_id, text, **where)], vectors=[vector],
        )  # fmt: skip
        record = state.add_document(
            rel_path=f"{cliente}/{fascicolo}/atto{doc_id}.{file_type}", cliente=cliente,
            fascicolo=fascicolo, size=1, mtime_ns=1, sha256="0" * 64, file_type=file_type,
        )  # fmt: skip
        state.connection.execute(
            "UPDATE documents SET state='indexed' WHERE doc_id=?", (record.doc_id,)
        )
    index.ensure_fts_index()


class FixedEmbedder:
    async def embed(self, text: str) -> list[float]:
        return _vector((0, 1.0))


class Recording:
    """The real retriever, remembering the passages of the last question."""

    def __init__(self, inner: Retriever, state: StateDB) -> None:
        self.inner = inner
        self.state = state
        self.last: RetrievalResult | None = None

    async def retrieve(
        self,
        user: UserContext | None,
        question: str,
        filters: Mapping[str, str],
        scope: RetrievalScope | None = None,
    ) -> RetrievalResult:
        self.last = await self.inner.retrieve(user, question, filters, scope)
        return self.last

    async def practice_context(self) -> PracticeContext:
        catalog = FolderCatalog.load(self.state)
        return PracticeContext(PracticeMatcher(catalog), FileNameMatcher(catalog))


class Env:
    def __init__(self, tmp_path: Path) -> None:
        index_dir = tmp_path / "rag-index"
        build_index(index_dir)
        rag = RagSettings(
            index_dir=index_dir, embed_model_digest=DIGEST, relevance_min_similarity=0.5
        )
        state = StateDB(index_dir / "state.db", index_dir)
        reader = ChunkReader.open(index_dir, state, SPEC)
        self.recording = Recording(
            Retriever(rag, reader, FixedEmbedder(), AllowAllFilter()), state
        )
        self.script: list[str] = []
        self.ollama = FakeOllama(self._generate)
        self.settings = settings_in(tmp_path / "secrets")
        self.client = TestClient(
            create_app(
                self.settings,
                self.ollama.factory,
                retrieval=self.recording,
                start_rag_worker=False,
            )
        )
        self.headers = {**auth_for(self.settings), "X-OpenWebUI-User-Id": "u-1"}

    def _generate(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        fragments = self.script
        if not body["stream"]:
            return httpx.Response(
                200,
                json={
                    "message": {"content": "".join(fragments)},
                    "done": True,
                    "done_reason": "stop",
                },
            )
        lines = [{"message": {"content": f}, "done": False} for f in fragments]
        lines.append({"message": {"content": ""}, "done": True, "done_reason": "stop"})
        return httpx.Response(
            200, content=("\n".join(json.dumps(x) for x in lines) + "\n").encode()
        )

    def ask(self, question: str, script: list[str], stream: bool) -> str:
        self.script = script
        body = {
            "model": "archivio-locale", "stream": stream,
            "messages": [{"role": "user", "content": question}],
        }  # fmt: skip
        r = self.client.post("/v1/chat/completions", json=body, headers=self.headers)
        assert r.status_code == 200
        if not stream:
            return str(r.json()["choices"][0]["message"]["content"])
        events = [x[6:] for x in r.text.split("\n") if x.startswith("data: ")]
        assert events[-1] == "[DONE]"
        parts = [json.loads(e) for e in events[:-1]]
        return "".join(
            p["choices"][0]["delta"].get("content", "") for p in parts if p["choices"]
        )

    def expected_sources(self) -> dict[str, str]:
        """label -> source line, for the passages retrieved for the last question."""
        assert self.recording.last is not None
        return {
            p.label: format_source(SourceRef.from_passage(p))
            for p in self.recording.last.passages
        }


HEADER = re.compile(r"\A\*\*(?:Ricerca su tutto l'archivio\.|Pratica in uso:\*\* [^\n]*)\*?\*?\n\n")


def split_answer(text: str) -> tuple[str, dict[int, str], str]:
    """Body, source rows and the rest; the local header line (plan 010, D9) is dropped first."""
    header = HEADER.match(text)
    assert header, "every answer from the archive starts with the practice header"
    body, sep, tail = text[header.end() :].partition(SOURCES)
    rows: dict[int, str] = {}
    rest = tail
    if sep:
        block, _, rest = tail.partition("\n\n")
        for line in block.splitlines():
            m = re.fullmatch(r"\[(\d+)\] (.+)", line)
            assert m, "malformed source row"
            rows[int(m.group(1))] = m.group(2)
    return body, rows, rest


def assert_inv9(env: Env, text: str, expected_numbers: list[str]) -> None:
    body, rows, _ = split_answer(text)
    allowed = set(env.expected_sources().values())
    assert set(rows.values()) <= allowed, "source without a retrieved passage"
    shown = [int(n) for n in re.findall(r"\[(\d+)\]", body)]
    assert set(shown) <= set(rows), "citation without a source row"
    assert set(rows) == set(shown), "source row without a citation"
    assert [rows[n] for n in dict.fromkeys(shown)] == expected_numbers


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


@pytest.mark.parametrize("stream", [False, True])
def test_valid_citations_point_to_the_right_file_and_page_or_section(
    env: Env, stream: bool
) -> None:
    text = env.ask(
        "canone mensile locazione",
        ["Il canone [", "S", "1] e l'assemblea [S", "2, S3]."],
        stream,
    )
    sources = env.expected_sources()
    assert set(sources) == {"S1", "S2", "S3"}
    labels = {
        line: label for label, line in sources.items()
    }  # source line -> label of this question
    body, rows, _ = split_answer(text)
    assert body == "Il canone [1] e l'assemblea [2][3]."
    assert [labels[rows[n]] for n in (1, 2, 3)] == ["S1", "S2", "S3"]
    # the retrieved passages carry the true provenance (file and page, or section and paragraph)
    assert "Rossi/2026-014/atto1.pdf, pagg. 2-3" in sources.values()
    assert (
        "Bianchi/2026-021/atto2.docx, sezione «Premesse», parr. 4-5" in sources.values()
    )
    assert "Rossi/2026-014/atto3.pdf, pag. 7" in sources.values()


@pytest.mark.parametrize("stream", [False, True])
def test_invented_and_malformed_citations_are_not_shown_and_are_reported(
    env: Env, stream: bool
) -> None:
    script = ["Vale [S9] e [S0] e [3] e (S1) e S2 e [S1", "] e [", "S7", "]."]
    text = env.ask("canone mensile locazione", script, stream)
    body, rows, rest = split_answer(text)
    sources = env.expected_sources()
    assert rows == {1: sources["S1"]}
    assert "(S1)" in body and " S2 " in body  # unrecognised forms stay as plain text
    assert re.findall(r"\[(\d+)\]", body) == ["1"]
    assert "4 citazioni non verificabili sono state rimosse." in rest
    assert_inv9(env, text, [sources["S1"]])


@pytest.mark.parametrize("stream", [False, True])
def test_no_valid_citation_gives_the_warning_and_no_sources(
    env: Env, stream: bool
) -> None:
    text = env.ask("canone mensile locazione", ["Risposta con [S9] soltanto."], stream)
    body, rows, rest = split_answer(text)
    assert rows == {} and SOURCES not in text
    assert re.findall(r"\[(\d+)\]", body) == []
    assert "La risposta non contiene citazioni verificabili" in text
    assert rest == ""


@pytest.mark.parametrize("stream", [False, True])
def test_labels_are_valid_only_for_the_passages_of_that_question(
    env: Env, stream: bool
) -> None:
    # [cliente=Bianchi]: a single passage (S1, the DOCX); S2 was never supplied for this question.
    text = env.ask(
        "[cliente=Bianchi] assemblea bilancio", ["Bilancio [S1], altro [S2]."], stream
    )
    sources = env.expected_sources()
    assert len(sources) == 1
    body, rows, rest = split_answer(text)
    assert body.startswith("Bilancio [1], altro .")
    assert rows == {1: "Bianchi/2026-021/atto2.docx, sezione «Premesse», parr. 4-5"}
    assert "1 citazione non verificabile è stata rimossa." in rest
    assert_inv9(env, text, list(rows.values()))
    # the next question has its own passages and its own numbering
    again = env.ask("canone mensile locazione", ["Canone [S1]."], stream)
    assert_inv9(env, again, [env.expected_sources()["S1"]])


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "marker",
    ["[1, 1]", "[2-3]", "[1,2]", "[ 3 ]", "[^3]", "\uff3b3\uff3d", "[2\u20143]", "[3\u00ad]", "[\u200b3]", "\\[3\\]", "[S7, S8, S9, S10, S11, S12, S13, S14]"],
)
def test_numeric_and_grouped_forms_are_never_shown_as_citations(
    env: Env, stream: bool, marker: str
) -> None:
    text = env.ask("canone mensile locazione", [f"Canone {marker} e [S1]."], stream)
    body, rows, rest = split_answer(text)
    sources = env.expected_sources()
    assert marker not in body
    assert rows == {1: sources["S1"]}
    assert re.findall(r"\[(\d+)\]", body) == ["1"]
    assert "citazion" in rest and "rimoss" in rest
    assert_inv9(env, text, [sources["S1"]])


@pytest.mark.parametrize("stream", [False, True])
def test_with_a_practice_the_sources_are_only_in_its_subtree(env: Env, stream: bool) -> None:
    text = env.ask(
        "pratica Bianchi canone mensile locazione assemblea bilancio sentenza",
        ["Vale [S1], [S2] e [S3]."],
        stream,
    )
    assert text.startswith("**Pratica in uso:** Bianchi (sottocartelle comprese)\n\n")
    sources = env.expected_sources()
    assert len(sources) == 1 and all(v.startswith("Bianchi/") for v in sources.values())
    body, rows, rest = split_answer(text)
    assert list(rows.values()) == list(sources.values())
    assert "2 citazioni non verificabili sono state rimosse." in rest
    assert_inv9(env, text, list(rows.values()))
