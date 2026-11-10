"""Client of the native Ollama `/api/chat` endpoint (not the /v1 compatible one).

Errors are mapped onto the Italian catalogue. The bodies of upstream error responses are
never read, logged or propagated: they may contain the prompt (INV-5).
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from llw_core.errors import CoreError, ErrorCode

_log = logging.getLogger("llw_core.ollama")


@dataclass(frozen=True)
class OllamaResult:
    content: str
    done_reason: str | None
    prompt_eval_count: int
    eval_count: int


@dataclass(frozen=True)
class OllamaChunk:
    content: str
    done: bool
    done_reason: str | None = None
    prompt_eval_count: int = 0
    eval_count: int = 0


def build_options(
    *,
    temperature: float | None = None,
    top_p: float | None = None,
    max_tokens: int | None = None,
    stop: str | Sequence[str] | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """Translate OpenAI sampling parameters; anything unknown is simply not forwarded."""
    options: dict[str, Any] = {}
    if temperature is not None:
        options["temperature"] = temperature
    if top_p is not None:
        options["top_p"] = top_p
    if max_tokens is not None:
        options["num_predict"] = max_tokens
    if stop is not None:
        options["stop"] = [stop] if isinstance(stop, str) else list(stop)
    if seed is not None:
        options["seed"] = seed
    return options


def _map_http_error(exc: httpx.HTTPError) -> CoreError:
    if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
        return CoreError(ErrorCode.LOCAL_MODEL_UNAVAILABLE)
    if isinstance(exc, httpx.TimeoutException):
        return CoreError(ErrorCode.LOCAL_MODEL_TIMEOUT)
    return CoreError(ErrorCode.LOCAL_MODEL_ERROR)


def _check_status(response: httpx.Response) -> None:
    if response.status_code == 404:
        raise CoreError(ErrorCode.LOCAL_MODEL_MISSING)
    if response.status_code >= 400:
        raise CoreError(ErrorCode.LOCAL_MODEL_ERROR)


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


class OllamaClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/api/chat"

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _payload(
        model: str,
        messages: Sequence[Mapping[str, str]],
        options: Mapping[str, Any],
        think: bool,
        stream: bool,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [dict(m) for m in messages],
            "stream": stream,
            "think": think,
        }
        if options:
            payload["options"] = dict(options)
        return payload

    @asynccontextmanager
    async def _logged(self, stream: bool) -> AsyncIterator[dict[str, bool]]:
        start = time.perf_counter()
        outcome, error_type = "ok", None
        state = {"done": False}
        try:
            yield state
        except CoreError as exc:
            outcome, error_type = "error", exc.code.value
            raise
        except (GeneratorExit, asyncio.CancelledError):
            # Closing after the final `done` chunk is a normal completion, not a disconnect.
            outcome = "ok" if state["done"] else "client_disconnected"
            raise
        finally:
            _log.info(
                "ollama_call",
                extra={
                    "outcome": outcome,
                    "error_type": error_type,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                    "check": "stream" if stream else "single",
                },
            )

    async def chat(
        self,
        model: str,
        messages: Sequence[Mapping[str, str]],
        options: Mapping[str, Any],
        think: bool,
    ) -> OllamaResult:
        payload = self._payload(model, messages, options, think, stream=False)
        async with self._logged(stream=False):
            try:
                response = await self._client.post(self._url, json=payload)
            except httpx.HTTPError as exc:
                raise _map_http_error(exc) from None
            _check_status(response)
            try:
                data = response.json()
                if not isinstance(data, dict) or "error" in data:
                    raise ValueError
                message = data.get("message") or {}
                content = message.get("content") or ""
                if not isinstance(content, str):
                    raise ValueError
            except (ValueError, AttributeError):
                raise CoreError(ErrorCode.LOCAL_MODEL_ERROR) from None
            return OllamaResult(
                content=content,
                done_reason=data.get("done_reason"),
                prompt_eval_count=_int(data.get("prompt_eval_count")),
                eval_count=_int(data.get("eval_count")),
            )

    async def chat_stream(
        self,
        model: str,
        messages: Sequence[Mapping[str, str]],
        options: Mapping[str, Any],
        think: bool,
    ) -> AsyncGenerator[OllamaChunk]:
        """Yield chunks. Connection and status errors are raised before the first element.

        Callers must close the generator (``contextlib.aclosing``) so the upstream stream is
        released when the client disconnects.
        """
        payload = self._payload(model, messages, options, think, stream=True)
        async with self._logged(stream=True) as state:
            try:
                async with self._client.stream("POST", self._url, json=payload) as response:
                    _check_status(response)
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                            if not isinstance(data, dict):
                                raise ValueError
                        except ValueError:
                            raise CoreError(ErrorCode.LOCAL_MODEL_ERROR) from None
                        if "error" in data:
                            raise CoreError(ErrorCode.LOCAL_MODEL_ERROR)
                        message = data.get("message")
                        content = message.get("content") if isinstance(message, dict) else ""
                        done = data.get("done") is True
                        state["done"] = done
                        yield OllamaChunk(
                            content=content if isinstance(content, str) else "",
                            done=done,
                            done_reason=data.get("done_reason") if done else None,
                            prompt_eval_count=_int(data.get("prompt_eval_count")),
                            eval_count=_int(data.get("eval_count")),
                        )
                        if done:
                            return
            except httpx.HTTPError as exc:
                raise _map_http_error(exc) from None
