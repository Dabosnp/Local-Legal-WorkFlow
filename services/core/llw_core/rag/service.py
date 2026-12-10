"""Lazy, tolerant construction of the retriever for the API process (plan 009, step 11; D13, D14).

The API starts even when nothing is indexed yet: the local chat keeps working. The reader is
opened at the first question (and again after a failure), never creates folders, tables or meta,
and the persisted meta is checked at every search (``ChunkReader``).
"""

import asyncio
from collections.abc import Callable, Mapping
from typing import Protocol

import httpx

from llw_core.auth import UserContext
from llw_core.rag.access import AccessFilter, AllowAllFilter
from llw_core.rag.chunking import CHUNKER_VERSION
from llw_core.rag.errors import IndexUnavailableError, RetrievalUnavailableError
from llw_core.rag.index import ChunkReader, IndexSpec
from llw_core.rag.query_embed import EMBED_DIM, QueryEmbedder
from llw_core.rag.retrieve import RetrievalResult, Retriever
from llw_core.rag.settings import RagSettings, warn_deprecated
from llw_core.rag.state import StateDB


class RetrievalProvider(Protocol):
    async def retrieve(
        self, user: UserContext | None, question: str, filters: Mapping[str, str]
    ) -> RetrievalResult: ...


class LazyRetrieval:
    def __init__(
        self,
        settings: RagSettings | None,
        client_factory: Callable[[float | httpx.Timeout], httpx.AsyncClient],
        access: AccessFilter | None = None,
    ) -> None:
        self._settings = settings
        self._client_factory = client_factory
        self._access: AccessFilter = access or AllowAllFilter()
        self._retriever: Retriever | None = None
        self._embedder: QueryEmbedder | None = None
        self._lock = asyncio.Lock()

    async def aclose(self) -> None:
        if self._embedder is not None:
            await self._embedder.aclose()

    async def retrieve(
        self, user: UserContext | None, question: str, filters: Mapping[str, str]
    ) -> RetrievalResult:
        retriever = self._retriever
        if retriever is None:
            async with self._lock:
                if self._retriever is None:
                    self._retriever = await self._open()
                retriever = self._retriever
        return await retriever.retrieve(user, question, filters)

    async def _open(self) -> Retriever:
        try:
            settings = self._settings or RagSettings()
            warn_deprecated(settings)
        except ValueError:
            raise RetrievalUnavailableError from None
        reader = await asyncio.to_thread(self._open_reader, settings)
        self._embedder = QueryEmbedder(
            settings,
            self._client_factory(httpx.Timeout(settings.query_embed_timeout_s, connect=5.0)),
        )
        return Retriever(settings, reader, self._embedder, self._access)

    @staticmethod
    def _open_reader(settings: RagSettings) -> ChunkReader:
        index_dir = settings.index_dir
        if not ChunkReader.exists(index_dir) or not (index_dir / "state.db").is_file():
            raise IndexUnavailableError  # nothing was indexed yet: create nothing
        state = StateDB(index_dir / "state.db", index_dir=index_dir)
        spec = IndexSpec(
            settings.embed_model, settings.embed_model_digest, EMBED_DIM, CHUNKER_VERSION
        )
        return ChunkReader.open(index_dir, state, spec)
