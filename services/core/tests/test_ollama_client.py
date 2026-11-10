import asyncio
import io
import json
import logging
import uuid
from collections.abc import Callable
from contextlib import aclosing

import httpx
import pytest

from llw_core.errors import CoreError, ErrorCode
from llw_core.llm.ollama import OllamaChunk, OllamaClient, build_options
from llw_core.logging_json import JsonFormatter

Handler = Callable[[httpx.Request], httpx.Response]
MSGS = [{"role": "user", "content": "ciao"}]


def _client(handler: Handler) -> OllamaClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaClient(http, "http://ollama:11434")


def _ndjson(*objs: object) -> bytes:
    return ("\n".join(json.dumps(o) for o in objs) + "\n").encode()


def _chat(client: OllamaClient) -> object:
    return asyncio.run(client.chat("m", MSGS, {}, False))


async def _collect(client: OllamaClient) -> list[str]:
    out: list[str] = []
    async with aclosing(client.chat_stream("m", MSGS, {}, False)) as gen:
        async for chunk in gen:
            out.append(chunk.content)
    return out


def test_payload_and_option_mapping() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={"message": {"content": "ok"}, "done": True})

    options = build_options(temperature=0.2, top_p=0.9, max_tokens=32, stop="x", seed=7)
    asyncio.run(_client(handler).chat("qwen", MSGS, options, False))
    assert seen[0] == {
        "model": "qwen",
        "messages": MSGS,
        "stream": False,
        "think": False,
        "options": {
            "temperature": 0.2,
            "top_p": 0.9,
            "num_predict": 32,
            "stop": ["x"],
            "seed": 7,
        },
    }


def test_build_options_empty_and_stop_list() -> None:
    assert build_options() == {}
    assert build_options(stop=["a", "b"])["stop"] == ["a", "b"]


def test_non_streaming_result() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {"content": "Ciao", "thinking": "SEGRETO"},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 5,
                "eval_count": 2,
            },
        )

    result = asyncio.run(_client(handler).chat("m", MSGS, {}, False))
    assert (result.content, result.done_reason) == ("Ciao", "stop")
    assert (result.prompt_eval_count, result.eval_count) == (5, 2)


def test_streaming_multi_line_with_blank_line() -> None:
    body = (
        _ndjson({"message": {"content": "Ci"}, "done": False})
        + b"\n"
        + _ndjson(
            {"message": {"content": "ao"}, "done": False},
            {
                "message": {"content": ""},
                "done": True,
                "done_reason": "length",
                "prompt_eval_count": 4,
                "eval_count": 3,
            },
        )
    )
    client = _client(lambda r: httpx.Response(200, content=body))

    async def run() -> list[OllamaChunk]:
        chunks = []
        async with aclosing(client.chat_stream("m", MSGS, {}, False)) as gen:
            async for c in gen:
                chunks.append(c)
        return chunks

    chunks = asyncio.run(run())
    assert [c.content for c in chunks] == ["Ci", "ao", ""]
    last = chunks[-1]
    assert last.done and last.done_reason == "length"
    assert (last.prompt_eval_count, last.eval_count) == (4, 3)


def test_error_in_the_middle_of_the_stream() -> None:
    body = _ndjson({"message": {"content": "a"}, "done": False}, {"error": "boom"})
    client = _client(lambda r: httpx.Response(200, content=body))
    with pytest.raises(CoreError) as info:
        asyncio.run(_collect(client))
    assert info.value.code is ErrorCode.LOCAL_MODEL_ERROR


def test_invalid_json_line_is_error() -> None:
    client = _client(lambda r: httpx.Response(200, content=b"not json\n"))
    with pytest.raises(CoreError) as info:
        asyncio.run(_collect(client))
    assert info.value.code is ErrorCode.LOCAL_MODEL_ERROR


def _raiser(exc_type: type[httpx.TransportError]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc_type("x", request=request)

    return handler


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (httpx.ConnectError, ErrorCode.LOCAL_MODEL_UNAVAILABLE),
        (httpx.ConnectTimeout, ErrorCode.LOCAL_MODEL_UNAVAILABLE),
        (httpx.ReadTimeout, ErrorCode.LOCAL_MODEL_TIMEOUT),
        (httpx.PoolTimeout, ErrorCode.LOCAL_MODEL_TIMEOUT),
        (httpx.ReadError, ErrorCode.LOCAL_MODEL_ERROR),
    ],
)
def test_transport_errors_mapped(exc: type[httpx.TransportError], code: ErrorCode) -> None:
    client = _client(_raiser(exc))
    with pytest.raises(CoreError) as single:
        _chat(client)
    assert single.value.code is code
    with pytest.raises(CoreError) as streamed:
        asyncio.run(_collect(client))
    assert streamed.value.code is code


def test_404_is_model_missing() -> None:
    client = _client(lambda r: httpx.Response(404, json={"error": "model not found"}))
    with pytest.raises(CoreError) as single:
        _chat(client)
    assert single.value.code is ErrorCode.LOCAL_MODEL_MISSING
    with pytest.raises(CoreError) as streamed:
        asyncio.run(_collect(client))
    assert streamed.value.code is ErrorCode.LOCAL_MODEL_MISSING


def test_500_with_marker_is_error_and_not_logged() -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    client = _client(lambda r: httpx.Response(500, text=marker))
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        with pytest.raises(CoreError) as info:
            _chat(client)
    finally:
        root.removeHandler(handler)
    assert info.value.code is ErrorCode.LOCAL_MODEL_ERROR
    if marker in stream.getvalue() or marker in str(info.value):
        pytest.fail("marker presente nei log o nell'errore")
    assert '"event": "ollama_call"' in stream.getvalue()
