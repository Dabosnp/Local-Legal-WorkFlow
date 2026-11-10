"""Client disconnection: the upstream generator is closed and the outcome is logged."""

import asyncio
import io
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import cast

from fakes import FakeOllama

from llw_core.auth import UserContext
from llw_core.chat import local
from llw_core.chat.schemas import ChatCompletionRequest, ChatMessage
from llw_core.llm.ollama import OllamaChunk, OllamaClient
from llw_core.logging_json import JsonFormatter

MSGS = [{"role": "user", "content": "ciao"}]


def _capture() -> tuple[io.StringIO, logging.Handler]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    return stream, handler


def _events(stream: io.StringIO, name: str) -> list[dict[str, object]]:
    rows = [json.loads(x) for x in stream.getvalue().splitlines() if x.startswith("{")]
    return [r for r in rows if r["event"] == name]


def test_ollama_call_logs_client_disconnected() -> None:
    fake = FakeOllama()
    client = OllamaClient(fake.factory(5.0), "http://ollama:11434")
    stream, handler = _capture()

    async def run() -> bool:
        gen = client.chat_stream("m", MSGS, {}, False)
        await anext(gen)
        await gen.aclose()
        return await anext(gen, None) is None

    try:
        exhausted = asyncio.run(run())
    finally:
        logging.getLogger().removeHandler(handler)
    assert exhausted  # generator is closed
    calls = _events(stream, "ollama_call")
    assert [c["outcome"] for c in calls] == ["client_disconnected"]


def test_ollama_call_logs_client_disconnected_on_cancel() -> None:
    client = OllamaClient(FakeOllama().factory(5.0), "http://ollama:11434")
    stream, handler = _capture()

    async def run() -> None:
        gate = asyncio.Event()

        async def consume() -> None:
            async with aclosing(client.chat_stream("m", MSGS, {}, False)) as gen:
                await anext(gen)
                gate.set()
                await asyncio.sleep(60)

        task = asyncio.create_task(consume())
        await gate.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    try:
        asyncio.run(run())
    finally:
        logging.getLogger().removeHandler(handler)
    assert [c["outcome"] for c in _events(stream, "ollama_call")] == ["client_disconnected"]


def test_local_stream_closed_by_client() -> None:
    closed: list[bool] = []

    async def upstream() -> AsyncGenerator[OllamaChunk]:
        try:
            yield OllamaChunk(content="a", done=False)
            yield OllamaChunk(content="b", done=False)
        finally:
            closed.append(True)

    req = ChatCompletionRequest(
        model="studio-locale", messages=[ChatMessage(role="user", content="x")], stream=True
    )
    user = UserContext(user_id="u-1")
    stream, handler = _capture()

    async def run() -> None:
        gen = upstream()
        first = await anext(gen)
        body = cast(AsyncGenerator[bytes], local._stream(req, user, gen, first, 0.0, 1.0, 1))
        await anext(body)  # role chunk
        await anext(body)  # first content chunk
        await body.aclose()

    try:
        asyncio.run(run())
    finally:
        logging.getLogger().removeHandler(handler)
    assert closed == [True]
    chat = _events(stream, "chat_completion")
    assert [c["outcome"] for c in chat] == ["client_disconnected"]


def test_ollama_call_completed_stream_logs_ok_even_if_closed_after_done() -> None:
    client = OllamaClient(FakeOllama().factory(5.0), "http://ollama:11434")
    stream, handler = _capture()

    async def run() -> None:
        async with aclosing(client.chat_stream("m", MSGS, {}, False)) as gen:
            async for chunk in gen:
                if chunk.done:
                    break  # the consumer stops at `done` and the generator is closed after

    try:
        asyncio.run(run())
    finally:
        logging.getLogger().removeHandler(handler)
    assert [c["outcome"] for c in _events(stream, "ollama_call")] == ["ok"]
