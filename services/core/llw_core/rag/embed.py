"""Embedding client for Ollama ``/api/embed`` (plan 008, step 11; D9, INV-5, INV-6).

The model must be present with the digest pinned in ``config/ollama/models.lock.json``: with a
different digest nothing is embedded. Request and response bodies are never logged or kept in
exceptions (they contain document text).
"""

import logging
import math
import time
from collections.abc import Callable
from typing import Any

import httpx

from llw_core.rag.errors import DocError, DocProcessingError
from llw_core.rag.settings import RagSettings

_log = logging.getLogger("llw_core.rag.embed")
EMBED_DIM = 1024
MAX_ATTEMPTS = 3
BACKOFF_S = 0.5


class OllamaUnavailableError(Exception):
    """Ollama cannot be reached: the worker waits, no document attempt is consumed."""


class EmbedClient:
    def __init__(
        self,
        settings: RagSettings,
        client_factory: Callable[[], httpx.Client] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._sleep = sleep
        self._factory = client_factory or (
            lambda: httpx.Client(
                base_url=settings.ollama_url, timeout=httpx.Timeout(120.0, connect=5.0)
            )
        )

    def check_model(self) -> str:
        """``ok``, ``embed_model_missing``, ``embed_model_mismatch`` or ``ollama_unavailable``."""
        try:
            with self._factory() as client:
                response = client.get("/api/tags")
                response.raise_for_status()
                models: list[dict[str, Any]] = response.json().get("models", [])
        except httpx.TransportError:
            return "ollama_unavailable"
        except (httpx.HTTPStatusError, ValueError):
            return "ollama_unavailable"
        found = [m for m in models if m.get("name") == self._settings.embed_model]
        if not found:
            return "embed_model_missing"
        expected = self._settings.embed_model_digest.removeprefix("sha256:")
        if not expected or str(found[0].get("digest", "")).removeprefix("sha256:") != expected:
            return "embed_model_mismatch"
        return "ok"

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed ``texts`` in batches. Raises ``DocProcessingError(EMBED_FAILED)`` or
        ``OllamaUnavailableError``."""
        if not texts:
            return []
        status = self.check_model()
        if status == "ollama_unavailable":
            raise OllamaUnavailableError
        if status != "ok":
            raise DocProcessingError(DocError.EMBED_FAILED)
        out: list[list[float]] = []
        size = self._settings.embed_batch_size
        with self._factory() as client:
            for start in range(0, len(texts), size):
                out.extend(self._batch(client, texts[start : start + size]))
        return out

    def _batch(self, client: httpx.Client, batch: list[str]) -> list[list[float]]:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = client.post(
                    "/api/embed", json={"model": self._settings.embed_model, "input": batch}
                )
            except httpx.ConnectError:
                raise OllamaUnavailableError from None
            except httpx.TransportError:
                response = None
            if response is not None and response.status_code < 500:
                return self._parse(response, len(batch))
            if attempt < MAX_ATTEMPTS:
                self._sleep(BACKOFF_S * 2 ** (attempt - 1))
        raise DocProcessingError(DocError.EMBED_FAILED)

    @staticmethod
    def _parse(response: httpx.Response, expected: int) -> list[list[float]]:
        if response.status_code != 200:
            raise DocProcessingError(DocError.EMBED_FAILED)
        try:
            vectors: list[list[float]] = response.json()["embeddings"]
        except (ValueError, KeyError, TypeError):
            raise DocProcessingError(DocError.EMBED_FAILED) from None
        if len(vectors) != expected:
            raise DocProcessingError(DocError.EMBED_FAILED)
        for vector in vectors:
            if len(vector) != EMBED_DIM or not all(math.isfinite(x) for x in vector):
                raise DocProcessingError(DocError.EMBED_FAILED)
        return vectors
