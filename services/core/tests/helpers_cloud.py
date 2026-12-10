"""Shared builders for the cloud API tests."""

from collections.abc import Callable

import httpx
import pytest
from fakes import FakeAnonymizer, FakeOllama, HostRouter
from fastapi.testclient import TestClient

from llw_core.cloud.context import ContextProvider
from llw_core.main import create_app
from llw_core.rag.service import RetrievalProvider
from llw_core.settings import Settings

NAME = "Ottorino Bergamaschi"
CF = "BRGTRN80A01H501Z"

Handler = Callable[[httpx.Request], httpx.Response]


def make_app(
    settings: Settings,
    anon: FakeAnonymizer,
    litellm: Handler | None = None,
    context: ContextProvider | None = None,
    retrieval: RetrievalProvider | None = None,
) -> tuple[TestClient, HostRouter]:
    def blocked(request: httpx.Request) -> httpx.Response:
        pytest.fail("chiamata a litellm non prevista")

    router = HostRouter(
        {
            "anonymizer": anon,
            "litellm": litellm if litellm is not None else blocked,
            "ollama": FakeOllama(),
        }
    )
    app = create_app(settings, router.factory, context, start_rag_worker=False, retrieval=retrieval)
    return TestClient(app, raise_server_exceptions=False), router


def headers(
    auth: dict[str, str],
    *,
    user: str = "u-test",
    chat: str | None = "chat-1",
    role: str = "user",
) -> dict[str, str]:
    out = {k: v for k, v in auth.items() if k != "X-OpenWebUI-User-Id"}
    out["X-OpenWebUI-User-Id"] = user
    out["X-OpenWebUI-User-Role"] = role
    out["X-OpenWebUI-User-Name"] = "Collaboratore%20Prova"
    if chat:
        out["X-OpenWebUI-Chat-Id"] = chat
    return out


def chat_body(text: str = f"Scrivi a {NAME} cf {CF}", stream: bool = False) -> dict[str, object]:
    return {
        "model": "studio-cloud-anonimizzato",
        "stream": stream,
        "messages": [{"role": "user", "content": text}],
    }
