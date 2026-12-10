"""Builders for the core-side cloud security tests (plan 007, step 13). No real network."""

import base64
import secrets
import uuid
from pathlib import Path
from typing import Any

from fakes import FakeAnonymizer, FakeLiteLLM, HostRouter
from fastapi.testclient import TestClient
from helpers_cloud import headers, make_app
from llw_core.cloud.context import Passage
from llw_core.settings import Settings


def marker() -> str:
    return f"MARKER-PII-{uuid.uuid4()}"


def new_value(prefix: str = "Zq") -> str:
    """A unique, synthetic, single-word value usable as a 'real' name."""
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def settings_in(tmp_path: Path, **extra: Any) -> Settings:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "litellm_master_key").write_text(
        secrets.token_hex(24), encoding="utf-8"
    )
    (tmp_path / "core_internal_key").write_text(secrets.token_hex(32), encoding="utf-8")
    (tmp_path / "audit_db_key").write_text(
        base64.b64encode(secrets.token_bytes(32)).decode(), encoding="utf-8"
    )
    return Settings(  # type: ignore[call-arg]
        _secrets_dir=tmp_path,
        audit_db_key_file=tmp_path / "audit_db_key",
        core_db_path=tmp_path / "llw.db",
        local_model="test-model:1b",
        **extra,
    )


def auth_for(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.core_internal_key.get_secret_value()}"}


class Env:
    """An app with fake anonymizer and gateway plus the helpers to drive it."""

    def __init__(
        self,
        tmp_path: Path,
        values: dict[str, str],
        *,
        lite: FakeLiteLLM | None = None,
        anon_status: int = 200,
        context: Any = None,
        retrieval: Any = None,
        **settings_extra: Any,
    ) -> None:
        if retrieval is not None and "cloud_archive_allowlist_file" not in settings_extra:
            # Archive tests: the practices enabled for the cloud (plan 010, D18).
            enabled = tmp_path / "pratiche-abilitate.txt"
            tmp_path.mkdir(parents=True, exist_ok=True)
            enabled.write_text(f"{ARCHIVE_FOLDER}\n", encoding="utf-8")
            settings_extra["cloud_archive_allowlist_file"] = enabled
        self.settings = settings_in(tmp_path, **settings_extra)
        self.auth = auth_for(self.settings)
        self.anon = FakeAnonymizer(values, status=anon_status)
        self.lite = lite or FakeLiteLLM()
        self.client, self.router = make_app(
            self.settings, self.anon, self.lite, context, retrieval
        )
        self.db_path = self.settings.core_db_path

    def h(self, **kw: Any) -> dict[str, str]:
        return headers(self.auth, **kw)

    def chat(
        self, text: str, stream: bool = False, model: str = "studio-cloud-anonimizzato", **kw: Any
    ) -> Any:
        body = {
            "model": model,
            "stream": stream,
            "messages": [{"role": "user", "content": text}],
        }
        return self.client.post("/v1/chat/completions", json=body, headers=self.h(**kw))

    def current(self, **kw: Any) -> dict[str, Any]:
        r = self.client.get("/drafts/current", headers=self.h(**kw))
        assert r.status_code == 200
        data: dict[str, Any] = r.json()
        return data

    def approve(self, draft: dict[str, Any], sha: str | None = None, **kw: Any) -> Any:
        return self.client.post(
            f"/drafts/{draft['draft_id']}/approve",
            json={"draft_sha256": sha or draft["payload_sha256"]},
            headers=self.h(**kw),
        )

    @property
    def conn(self) -> Any:
        return self.client.app.state.store.db.connection  # type: ignore[attr-defined]

    def audit_rows(self, event: str | None = None) -> int:
        if event is None:
            return int(
                self.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
            )
        return int(
            self.conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE event=?", (event,)
            ).fetchone()[0]
        )


ARCHIVE_FOLDER = "ClienteMARKERFOLDER"
ARCHIVE_FILE = "attoMARKERFILE"
ARCHIVE_PATH = f"{ARCHIVE_FOLDER}/F1/{ARCHIVE_FILE}.pdf"


OUTSIDE_FOLDER = "FuoriElencoMARKERFOLDER"


def archive_retrieval(tmp_path: Path, passage_text: str, outside_text: str | None = None) -> Any:
    """Real LanceDB index with the real reader and retriever (plan 009, INV-11).

    One passage in the listed folder; with ``outside_text`` a second one in a folder that is NOT
    in the list of the practices enabled for the cloud and is nearer to the question vector. With
    one candidate only, a post-filter would lose the listed passage: the list is a pre-filter.
    """
    from llw_core.rag.access import AllowAllFilter
    from llw_core.rag.chunking import Chunk
    from llw_core.rag.index import ChunkIndex, ChunkReader, IndexSpec
    from llw_core.rag.retrieve import Retriever
    from llw_core.rag.settings import RagSettings
    from llw_core.rag.state import StateDB

    index_dir = tmp_path / "rag-index"
    spec = IndexSpec("bge-m3:567m", "sha256:" + "ab" * 32, 1024, "c1")
    state = StateDB(index_dir / "state.db", index_dir=index_dir)
    index = ChunkIndex.open(index_dir, state, spec)
    vector = [1.0] + [0.0] * 1023
    listed_vector = [0.8, 0.6] + [0.0] * 1022 if outside_text is not None else vector
    chunk = Chunk(
        chunk_id="c1", doc_id=1, ordinal=0, text=passage_text, body=passage_text, page_start=2,
        page_end=2, section=None, paragraph=None, paragraph_end=None, section_title="",
        token_count=8,
    )  # fmt: skip
    index.replace_document(
        doc_id=1, rel_path=ARCHIVE_PATH, cliente=ARCHIVE_FOLDER, fascicolo="F1", file_type="pdf",
        ocr=False, chunks=[chunk], vectors=[listed_vector],
    )  # fmt: skip
    for doc_id, rel in ((1, ARCHIVE_PATH), (2, f"{OUTSIDE_FOLDER}/F1/fuori.pdf")):
        record = state.add_document(
            rel_path=rel, cliente=rel.split("/")[0], fascicolo="F1", size=1, mtime_ns=1,
            sha256="0" * 64, file_type="pdf",
        )  # fmt: skip
        state.connection.execute(
            "UPDATE documents SET state='indexed' WHERE doc_id=?", (record.doc_id,)
        )
        if outside_text is None:
            break
    if outside_text is not None:
        outside = Chunk(
            chunk_id="c2", doc_id=2, ordinal=0, text=outside_text, body=outside_text,
            page_start=1, page_end=1, section=None, paragraph=None, paragraph_end=None,
            section_title="", token_count=8,
        )  # fmt: skip
        index.replace_document(
            doc_id=2, rel_path=f"{OUTSIDE_FOLDER}/F1/fuori.pdf", cliente=OUTSIDE_FOLDER,
            fascicolo="F1", file_type="pdf", ocr=False, chunks=[outside], vectors=[vector],
        )  # fmt: skip
    index.ensure_fts_index()

    class Embedder:
        async def embed(self, text: str) -> list[float]:
            return vector

    settings = RagSettings(
        index_dir=index_dir, embed_model_digest=spec.embed_digest,
        retrieval_candidates=1 if outside_text is not None else 6,
        top_k=1 if outside_text is not None else 6,
    )  # fmt: skip
    reader = ChunkReader.open(index_dir, state, spec)
    return ArchiveProvider(Retriever(settings, reader, Embedder(), AllowAllFilter()), state)


class ArchiveProvider:
    """The real retriever plus the practice context of the real state (plan 010)."""

    def __init__(self, retriever: Any, state: Any) -> None:
        self._retriever = retriever
        self._state = state

    async def retrieve(self, user: Any, question: str, filters: Any, scope: Any = None) -> Any:
        return await self._retriever.retrieve(user, question, filters, scope)

    async def practice_context(self) -> Any:
        from llw_core.rag.catalog import FolderCatalog
        from llw_core.rag.practice import PracticeMatcher
        from llw_core.rag.relevance import FileNameMatcher
        from llw_core.rag.service import PracticeContext

        catalog = FolderCatalog.load(self._state)
        return PracticeContext(PracticeMatcher(catalog), FileNameMatcher(catalog))


__all__ = ["Env", "HostRouter", "Passage", "TestClient", "marker", "new_value"]
