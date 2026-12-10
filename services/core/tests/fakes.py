"""Test doubles: a fake Ollama behind an httpx MockTransport."""

import json
from collections.abc import Callable, Mapping
from typing import Any

import httpx
import pytest

from llw_core.auth import UserContext
from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.practice import PracticeMatcher
from llw_core.rag.relevance import FileNameMatcher
from llw_core.rag.retrieve import RetrievalResult, RetrievalScope, RetrievedPassage
from llw_core.rag.service import PracticeContext


class FakeOllama:
    """MockTransport handler: answers on ollama:11434, fails on any other host."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = handler or self._default

    @staticmethod
    def _default(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["stream"]:
            lines = [
                {"message": {"content": "Cia"}, "done": False},
                {"message": {"content": "o"}, "done": False},
                {
                    "message": {"content": ""},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 7,
                    "eval_count": 2,
                },
            ]
            text = "\n".join(json.dumps(x) for x in lines) + "\n\n"
            return httpx.Response(200, content=text.encode())
        return httpx.Response(
            200,
            json={
                "message": {"content": "Ciao"},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 7,
                "eval_count": 2,
            },
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host != "ollama":
            pytest.fail("chiamata a host non previsto")
        return self.handler(request)

    def factory(self, timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self), timeout=timeout)


class FakeAnonymizer:
    """MockTransport handler for POST anonymizer:8000/analyze with a fixed list of values.

    `values` maps a real value to its entity type. Pseudonyms are `[TYPE_n]`, stable across
    calls through `known_entities` (as the real service does). Any other host fails.
    """

    def __init__(self, values: dict[str, str], *, status: int = 200) -> None:
        self.values = values
        self.status = status
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict[str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host != "anonymizer":
            pytest.fail("chiamata a host non previsto")
        if self.status != 200:
            return httpx.Response(self.status, json={"error": "x"})
        body = json.loads(request.content)
        self.bodies.append(body)
        text: str = body["text"]
        known = {k["value"]: k["pseudonym"] for k in body["known_entities"]}
        counters: dict[str, int] = {}
        for pseudonym in known.values():
            kind, _, num = pseudonym[1:-1].rpartition("_")
            counters[kind] = max(counters.get(kind, 0), int(num))
        mapping: list[dict[str, str]] = []
        entities: list[dict[str, object]] = []
        for value, kind in sorted(self.values.items(), key=lambda kv: -len(kv[0])):
            if value not in text:
                continue
            if value not in known:
                counters[kind] = counters.get(kind, 0) + 1
                known[value] = f"[{kind}_{counters[kind]}]"
            text = text.replace(value, known[value])
            mapping.append({"pseudonym": known[value], "type": kind, "value": value})
            entities.append({"type": kind, "start": 0, "end": 1, "score": 0.9, "source": "rule"})
        return httpx.Response(
            200,
            json={"entities": entities, "pseudonymized_text": text, "proposed_mapping": mapping},
        )

    def client(self, timeout: float = 5.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self), timeout=timeout)


class HostRouter:
    """One MockTransport for the whole app: dispatches by host, spies on every request."""

    def __init__(self, handlers: dict[str, Callable[[httpx.Request], httpx.Response]]) -> None:
        self.handlers = handlers
        self.hosts: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        self.hosts.append(host)
        handler = self.handlers.get(host)
        if handler is None:
            pytest.fail(f"chiamata a host non previsto: {host}")
        return handler(request)

    def count(self, host: str) -> int:
        return self.hosts.count(host)

    def factory(self, timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self), timeout=timeout)


class FakeLiteLLM:
    """Gateway double: records requests, answers an OpenAI-shaped completion."""

    def __init__(
        self,
        content: str = "Risposta per [PERSONA_1]",
        *,
        status: int = 200,
        raises: Exception | None = None,
    ) -> None:
        self.content = content
        self.status = status
        self.raises = raises
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "x"}})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": self.content}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 5},
            },
            headers={"x-litellm-response-cost": "0.0042"},
        )


def make_passage(label: str, text: str, **kw: Any) -> RetrievedPassage:
    """A retrieved passage with synthetic provenance (plan 009)."""
    base: dict[str, Any] = {
        "label": label, "chunk_id": f"id-{label}", "doc_id": 1, "rel_path": f"C/F/{label}.pdf",
        "file_type": "pdf", "page_start": 3, "page_end": 3, "section": None, "paragraph": None,
        "paragraph_end": None, "section_title": "", "text": text,
    }  # fmt: skip
    base.update(kw)
    return RetrievedPassage(**base)


class FakeRetrieval:
    """Retriever double: a fixed result or a fixed error, and a record of the calls.

    ``catalog`` (folder paths with one file each) gives the practice recognition something to
    match; without it the archive has no folders and every answer is "whole archive".
    """

    def __init__(
        self,
        result: RetrievalResult,
        error: Exception | None = None,
        catalog: FolderCatalog | None = None,
        context_error: Exception | None = None,
    ) -> None:
        self.result, self.error = result, error
        self.catalog = catalog or FolderCatalog.from_paths([])
        self.context_error = context_error
        self.calls: list[tuple[UserContext | None, str, dict[str, str]]] = []
        self.scopes: list[RetrievalScope | None] = []
        self.context_calls = 0

    async def retrieve(
        self,
        user: UserContext | None,
        question: str,
        filters: Mapping[str, str],
        scope: RetrievalScope | None = None,
    ) -> RetrievalResult:
        self.calls.append((user, question, dict(filters)))
        self.scopes.append(scope)
        if self.error:
            raise self.error
        return self.result

    async def practice_context(self) -> PracticeContext:
        self.context_calls += 1
        if self.context_error:
            raise self.context_error
        return PracticeContext(PracticeMatcher(self.catalog), FileNameMatcher(self.catalog))
