"""Async embedding of the question (plan 009, step 7): pinned digest, errors, no content leaks."""

import json
import logging

import httpx
import pytest

from llw_core.rag.errors import EmbedModelNotReadyError, RetrievalUnavailableError
from llw_core.rag.query_embed import QueryEmbedder
from llw_core.rag.settings import RagSettings

DIGEST = "sha256:" + "ab" * 32
MODEL = "bge-m3:567m"
MARKER = "MARKER-PII-5e77"

pytestmark = pytest.mark.anyio


class Calls:
    def __init__(self) -> None:
        self.tags = 0
        self.embed = 0
        self.bodies: list[dict[str, object]] = []


def make(
    handler_embed: object = None,
    *,
    tags: httpx.Response | Exception | None = None,
    now: list[float] | None = None,
    **kw: object,
) -> tuple[QueryEmbedder, Calls]:
    calls = Calls()
    tag_response = tags or httpx.Response(
        200, json={"models": [{"name": MODEL, "digest": DIGEST.removeprefix("sha256:")}]}
    )

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            calls.tags += 1
            if isinstance(tag_response, Exception):
                raise tag_response
            return tag_response
        calls.embed += 1
        calls.bodies.append(json.loads(request.content))
        if callable(handler_embed):
            result = handler_embed(request, calls.embed)
            if isinstance(result, Exception):
                raise result
            assert isinstance(result, httpx.Response)
            return result
        return httpx.Response(200, json={"embeddings": [[0.25] * 1024]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    clock = now if now is not None else [0.0]
    settings = RagSettings(embed_model_digest=DIGEST, **kw)  # type: ignore[arg-type]
    return QueryEmbedder(settings, client, clock=lambda: clock[0]), calls


async def test_embed_returns_a_1024_vector_with_the_pinned_model() -> None:
    embedder, calls = make()
    vector = await embedder.embed("quale e' l'importo?")
    assert len(vector) == 1024 and all(isinstance(x, float) for x in vector)
    assert calls.bodies[0]["model"] == MODEL and calls.bodies[0]["input"] == ["quale e' l'importo?"]


async def test_digest_check_is_cached_for_a_limited_time() -> None:
    now = [0.0]
    embedder, calls = make(now=now)
    await embedder.embed("a")
    await embedder.embed("b")
    assert calls.tags == 1 and calls.embed == 2  # not checked at every question
    now[0] += 3600.0
    await embedder.embed("c")
    assert calls.tags == 2


@pytest.mark.parametrize(
    "tags",
    [
        httpx.Response(200, json={"models": [{"name": "other:1b", "digest": "ab" * 32}]}),
        httpx.Response(200, json={"models": [{"name": MODEL, "digest": "cd" * 32}]}),
        httpx.Response(200, json={"models": []}),
    ],
)
async def test_missing_or_different_model_is_not_ready(tags: httpx.Response) -> None:
    embedder, calls = make(tags=tags)
    with pytest.raises(EmbedModelNotReadyError):
        await embedder.embed("domanda")
    assert calls.embed == 0  # nothing embedded with the wrong model


async def test_a_failed_check_is_not_cached() -> None:
    embedder, calls = make(tags=httpx.Response(200, json={"models": []}))
    for _ in range(2):
        with pytest.raises(EmbedModelNotReadyError):
            await embedder.embed("domanda")
    assert calls.tags == 2


@pytest.mark.parametrize(
    "tags",
    [
        httpx.ConnectError("x"),
        httpx.ReadTimeout("x"),
        httpx.Response(503),
        httpx.Response(200, text="no json"),
    ],
)
async def test_unreachable_ollama_on_the_check_is_unavailable(
    tags: httpx.Response | Exception,
) -> None:
    embedder, _ = make(tags=tags)
    with pytest.raises(RetrievalUnavailableError):
        await embedder.embed("domanda")


async def test_timeout_is_unavailable_without_retry() -> None:
    embedder, calls = make(lambda r, n: httpx.ReadTimeout("slow"))
    with pytest.raises(RetrievalUnavailableError):
        await embedder.embed("domanda")
    assert calls.embed == 1  # a timeout is not repeated: it would double the wait


async def test_one_retry_at_most_on_connection_errors_and_5xx() -> None:
    def flaky(request: httpx.Request, n: int) -> httpx.Response | Exception:
        if n == 1:
            return httpx.ConnectError("down")
        return httpx.Response(200, json={"embeddings": [[0.1] * 1024]})

    embedder, calls = make(flaky)
    assert len(await embedder.embed("domanda")) == 1024 and calls.embed == 2
    embedder, calls = make(lambda r, n: httpx.Response(500))
    with pytest.raises(RetrievalUnavailableError):
        await embedder.embed("domanda")
    assert calls.embed == 2  # one retry, never more


@pytest.mark.parametrize(
    "body",
    [
        {"embeddings": []},
        {"embeddings": [[0.1] * 10]},
        {"embeddings": [[float("nan")] + [0.1] * 1023]},
        {"embeddings": [[0.1] * 1024, [0.1] * 1024]},
        {"other": 1},
    ],
)
async def test_malformed_answers_are_unavailable(body: dict[str, object]) -> None:
    embedder, _ = make(lambda r, n: httpx.Response(200, content=json.dumps(body)))
    with pytest.raises(RetrievalUnavailableError):
        await embedder.embed("domanda")


async def test_long_text_is_truncated_and_only_the_count_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    embedder, calls = make(query_max_chars=50)
    with caplog.at_level(logging.INFO):
        await embedder.embed(MARKER + "x" * 500)
    sent = calls.bodies[0]["input"]
    assert isinstance(sent, list) and len(sent[0]) == 50
    events = [r for r in caplog.records if r.getMessage() == "rag_query_truncated"]
    assert len(events) == 1 and events[0].__dict__["count"] == 500 + len(MARKER)
    assert MARKER not in " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


async def test_bodies_never_reach_logs_or_exceptions(caplog: pytest.LogCaptureFixture) -> None:
    for handler in (
        lambda r, n: httpx.Response(500, text=f"boom {MARKER}"),
        lambda r, n: httpx.ConnectError(MARKER),
        lambda r, n: httpx.Response(200, text=MARKER),
    ):
        embedder, _ = make(handler)
        with caplog.at_level(logging.DEBUG):
            with pytest.raises(RetrievalUnavailableError) as info:
                await embedder.embed(f"domanda {MARKER}")
        if MARKER in str(info.value) or MARKER in repr(info.value):
            pytest.fail("content in the exception")
        assert info.value.__cause__ is None
    if MARKER in " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records):
        pytest.fail("content in the logs")
