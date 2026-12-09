"""Embedding client for Ollama /api/embed (plan 008, step 11): pin check, batches, retries."""

import json
import logging
import math
from collections.abc import Callable

import httpx
import pytest

from llw_core.rag.embed import EmbedClient, OllamaUnavailableError
from llw_core.rag.errors import DocError, DocProcessingError
from llw_core.rag.settings import RagSettings

DIGEST = "sha256:" + "ab" * 32
MODEL = "bge-m3:567m"


def settings(**kw: object) -> RagSettings:
    return RagSettings(embed_model_digest=DIGEST, **kw)  # type: ignore[arg-type]


def make(
    handler: Callable[[httpx.Request], httpx.Response], **kw: object
) -> tuple[EmbedClient, list[float]]:
    sleeps: list[float] = []
    transport = httpx.MockTransport(handler)
    client = EmbedClient(
        settings(**kw), client_factory=lambda: httpx.Client(transport=transport, base_url="http://ollama:11434"),
        sleep=sleeps.append,
    )  # fmt: skip
    return client, sleeps


def tags(name: str = MODEL, digest: str = DIGEST.removeprefix("sha256:")) -> httpx.Response:
    return httpx.Response(200, json={"models": [{"name": name, "digest": digest}]})


def vectors(n: int, dim: int = 1024) -> httpx.Response:
    return httpx.Response(200, json={"embeddings": [[0.5] * dim for _ in range(n)]})


def test_check_model_ok() -> None:
    client, _ = make(lambda r: tags())
    assert client.check_model() == "ok"


def test_check_model_missing_and_mismatch() -> None:
    client, _ = make(lambda r: tags(name="other:1b"))
    assert client.check_model() == "embed_model_missing"
    client, _ = make(lambda r: tags(digest="cd" * 32))
    assert client.check_model() == "embed_model_mismatch"
    unpinned = EmbedClient(
        RagSettings(embed_model_digest=""),
        client_factory=lambda: httpx.Client(
            transport=httpx.MockTransport(lambda r: tags()), base_url="http://ollama:11434"
        ),
    )
    assert unpinned.check_model() == "embed_model_mismatch"


def test_check_model_ollama_down() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client, _ = make(down)
    assert client.check_model() == "ollama_unavailable"


def test_embedding_is_refused_when_the_pin_does_not_match() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return tags(digest="cd" * 32) if request.url.path == "/api/tags" else vectors(1)

    client, _ = make(handler)
    with pytest.raises(DocProcessingError) as exc:
        client.embed(["testo"])
    assert exc.value.code is DocError.EMBED_FAILED
    assert "/api/embed" not in calls


def test_batches_and_dimension() -> None:
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return tags()
        body = json.loads(request.content)
        assert body["model"] == MODEL
        sizes.append(len(body["input"]))
        return vectors(len(body["input"]))

    client, _ = make(handler, embed_batch_size=4)
    result = client.embed([f"t{i}" for i in range(10)])
    assert sizes == [4, 4, 2] and len(result) == 10
    assert all(len(v) == 1024 and all(math.isfinite(x) for x in v) for v in result)
    assert client.embed([]) == []


@pytest.mark.parametrize("bad", ["dim", "nan"])
def test_wrong_dimension_or_non_finite_is_embed_failed(bad: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return tags()
        if bad == "dim":
            return vectors(1, dim=512)
        return httpx.Response(200, content=b'{"embeddings": [[NaN, 1.0]]}')

    client, _ = make(handler)
    with pytest.raises(DocProcessingError) as exc:
        client.embed(["x"])
    assert exc.value.code is DocError.EMBED_FAILED


def test_5xx_is_retried_three_times_with_backoff_then_fails() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path == "/api/tags":
            return tags()
        attempts += 1
        return httpx.Response(503, content=b"MARKER-PII-body")

    client, sleeps = make(handler)
    with pytest.raises(DocProcessingError) as exc:
        client.embed(["x"])
    assert exc.value.code is DocError.EMBED_FAILED
    assert attempts == 3 and len(sleeps) == 2 and sleeps[1] > sleeps[0]


def test_timeout_then_success_recovers() -> None:
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return tags()
        state["n"] += 1
        if state["n"] == 1:
            raise httpx.ReadTimeout("slow")
        return vectors(1)

    client, _ = make(handler)
    assert len(client.embed(["x"])) == 1


def test_connect_error_means_ollama_unavailable_without_document_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return tags()
        raise httpx.ConnectError("refused")

    client, _ = make(handler)
    with pytest.raises(OllamaUnavailableError):
        client.embed(["x"])


def test_bodies_never_reach_logs_or_exceptions(caplog: pytest.LogCaptureFixture) -> None:
    marker = "MARKER-PII-5e5e"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return tags()
        return httpx.Response(500, json={"error": f"bad input {marker}"})

    client, _ = make(handler)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(DocProcessingError) as exc:
            client.embed([f"testo {marker}"])
    text = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    text += (
        repr(exc.value) + str(exc.value) + repr(exc.value.__cause__) + str(exc.value.__context__)
    )
    if marker in text:
        pytest.fail("marker leaked from request or response bodies")
