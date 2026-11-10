"""Test doubles: a fake Ollama behind an httpx MockTransport."""

import json
from collections.abc import Callable

import httpx
import pytest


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
