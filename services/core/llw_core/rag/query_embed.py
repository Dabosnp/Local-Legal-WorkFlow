"""Embedding of the user's question for the retrieval (plan 009, step 7; D13, INV-5).

Async client of Ollama ``/api/embed``. The digest of the embedding model is checked on
``/api/tags`` and the positive answer is cached for a short time, so a question does not pay for
an extra round trip but a model swap is noticed. The question, the request body and the response
body never reach a log or an exception (they carry the user's text).
"""

import logging
import math
import time
from collections.abc import Callable
from typing import Any

import httpx

from llw_core.rag.errors import EmbedModelNotReadyError, RetrievalUnavailableError
from llw_core.rag.settings import RagSettings

_log = logging.getLogger("llw_core.rag.query_embed")
EMBED_DIM = 1024
DIGEST_TTL_S = 60.0


class QueryEmbedder:
    def __init__(
        self,
        settings: RagSettings,
        client: httpx.AsyncClient,
        clock: Callable[[], float] = time.monotonic,
        digest_ttl_s: float = DIGEST_TTL_S,
    ) -> None:
        self._s = settings
        self._client = client
        self._clock = clock
        self._ttl = digest_ttl_s
        self._checked_at: float | None = None

    async def aclose(self) -> None:
        await self._client.aclose()

    async def embed(self, text: str) -> list[float]:
        """Vector of ``text`` (cut at ``query_max_chars``).

        Raises ``EmbedModelNotReadyError`` (model absent or not the pinned one) or
        ``RetrievalUnavailableError`` (Ollama unreachable, too slow, or an unusable answer).
        """
        if len(text) > self._s.query_max_chars:
            _log.info("rag_query_truncated", extra={"count": len(text)})
            text = text[: self._s.query_max_chars]
        await self._check_model()
        return await self._embed(text)

    async def _check_model(self) -> None:
        now = self._clock()
        if self._checked_at is not None and now - self._checked_at < self._ttl:
            return
        try:
            response = await self._client.get(
                f"{self._s.ollama_url}/api/tags", timeout=self._s.query_embed_timeout_s
            )
            response.raise_for_status()
            models: list[dict[str, Any]] = response.json().get("models", [])
        except (httpx.HTTPError, ValueError, AttributeError):
            raise RetrievalUnavailableError from None
        found = [m for m in models if m.get("name") == self._s.embed_model]
        expected = self._s.embed_model_digest.removeprefix("sha256:")
        if not found or not expected:
            raise EmbedModelNotReadyError
        if str(found[0].get("digest", "")).removeprefix("sha256:") != expected:
            raise EmbedModelNotReadyError
        self._checked_at = now

    async def _embed(self, text: str) -> list[float]:
        payload = {"model": self._s.embed_model, "input": [text]}
        response: httpx.Response | None = None
        for _ in range(2):  # one retry at most, and only for a refused connection or a 5xx
            try:
                response = await self._client.post(
                    f"{self._s.ollama_url}/api/embed", json=payload,
                    timeout=self._s.query_embed_timeout_s,
                )  # fmt: skip
            except httpx.TimeoutException:
                raise RetrievalUnavailableError from None  # a slow answer is not repeated
            except httpx.HTTPError:
                response = None
            if response is not None and response.status_code < 500:
                break
            response = None
        if response is None or response.status_code != 200:
            raise RetrievalUnavailableError
        try:
            vectors: list[list[float]] = response.json()["embeddings"]
        except (ValueError, KeyError, TypeError):
            raise RetrievalUnavailableError from None
        if len(vectors) != 1 or len(vectors[0]) != EMBED_DIM:
            raise RetrievalUnavailableError
        vector = [float(x) for x in vectors[0]]
        if not all(math.isfinite(x) for x in vector):
            raise RetrievalUnavailableError
        return vector
