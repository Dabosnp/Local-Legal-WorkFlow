"""Lazy, tolerant construction of the retriever for the API process (plan 009, step 11; D13, D14).

The API starts even when nothing is indexed yet: the local chat keeps working. The reader is
opened at the first question (and again after a failure), never creates folders, tables or meta,
and the persisted meta is checked at every search (``ChunkReader``).
"""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from llw_core.auth import UserContext
from llw_core.rag.access import AccessFilter, AllowAllFilter
from llw_core.rag.catalog import CatalogCache, FolderCatalog
from llw_core.rag.chunking import CHUNKER_VERSION
from llw_core.rag.errors import IndexUnavailableError, RetrievalUnavailableError
from llw_core.rag.index import ChunkReader, IndexSpec
from llw_core.rag.practice import PracticeMatcher
from llw_core.rag.query_embed import EMBED_DIM, QueryEmbedder
from llw_core.rag.relevance import FileNameMatcher
from llw_core.rag.retrieve import RetrievalResult, RetrievalScope, Retriever
from llw_core.rag.settings import RagSettings, warn_deprecated
from llw_core.rag.state import StateDB


@dataclass(frozen=True)
class PracticeContext:
    """What the chat needs to recognise a practice and match file names (plan 010)."""

    matcher: PracticeMatcher = field(repr=False)
    files: FileNameMatcher = field(repr=False)


class RetrievalProvider(Protocol):
    async def retrieve(
        self,
        user: UserContext | None,
        question: str,
        filters: Mapping[str, str],
        scope: RetrievalScope | None = None,
    ) -> RetrievalResult: ...

    async def practice_context(self) -> PracticeContext:
        """The names of the indexed archive; raises a ``RetrievalError`` when unavailable."""
        ...


class LazyRetrieval:
    def __init__(
        self,
        settings: RagSettings | None,
        client_factory: Callable[[float | httpx.Timeout], httpx.AsyncClient],
        access: AccessFilter | None = None,
        read_only: bool = False,
    ) -> None:
        self._settings = settings
        self._read_only = read_only  # private measurement: state.db opened immutable
        self._client_factory = client_factory
        self._access: AccessFilter = access or AllowAllFilter()
        self._retriever: Retriever | None = None
        self._catalog: CatalogCache | None = None
        self._context: tuple[FolderCatalog, PracticeContext] | None = None
        self._max_nodes = 20_000
        self._embedder: QueryEmbedder | None = None
        self._lock = asyncio.Lock()

    async def aclose(self) -> None:
        if self._embedder is not None:
            await self._embedder.aclose()

    async def _ready(self) -> Retriever:
        retriever = self._retriever
        if retriever is None:
            async with self._lock:
                if self._retriever is None:
                    self._retriever = await self._open()
                retriever = self._retriever
        return retriever

    async def retrieve(
        self,
        user: UserContext | None,
        question: str,
        filters: Mapping[str, str],
        scope: RetrievalScope | None = None,
    ) -> RetrievalResult:
        retriever = await self._ready()
        return await retriever.retrieve(user, question, filters, scope)

    async def practice_context(self) -> PracticeContext:
        await self._ready()
        cache = self._catalog
        if cache is None:
            raise IndexUnavailableError
        catalog = await asyncio.to_thread(cache.get)  # own read-only connection, off the loop
        current = self._context
        if current is None or current[0] is not catalog:
            built = await asyncio.to_thread(self._build_context, catalog)
            self._context = current = (catalog, built)
        return current[1]

    def _build_context(self, catalog: FolderCatalog) -> PracticeContext:
        return PracticeContext(PracticeMatcher(catalog, self._max_nodes), FileNameMatcher(catalog))

    async def _open(self) -> Retriever:
        try:
            settings = self._settings or RagSettings()
            warn_deprecated(settings)
        except ValueError:
            raise RetrievalUnavailableError from None
        reader, state = await asyncio.to_thread(self._open_reader, settings, self._read_only)
        self._catalog = CatalogCache(state, settings.practice_catalog_ttl_s)
        self._max_nodes = settings.practice_max_nodes
        self._embedder = QueryEmbedder(
            settings,
            self._client_factory(httpx.Timeout(settings.query_embed_timeout_s, connect=5.0)),
        )
        return Retriever(settings, reader, self._embedder, self._access)

    @staticmethod
    def _open_reader(settings: RagSettings, read_only: bool = False) -> tuple[ChunkReader, StateDB]:
        index_dir = settings.index_dir
        if not ChunkReader.exists(index_dir) or not (index_dir / "state.db").is_file():
            raise IndexUnavailableError  # nothing was indexed yet: create nothing
        state = StateDB(index_dir / "state.db", index_dir=index_dir, read_only=read_only)
        spec = IndexSpec(
            settings.embed_model, settings.embed_model_digest, EMBED_DIM, CHUNKER_VERSION
        )
        return ChunkReader.open(index_dir, state, spec), state
