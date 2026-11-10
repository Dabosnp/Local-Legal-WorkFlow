import io
import json
import logging
import uuid
from collections.abc import Callable

import httpx
import pytest
from fakes import FakeOllama
from fastapi.testclient import TestClient

from llw_core.logging_json import JsonFormatter

Make = Callable[[FakeOllama], TestClient]


def _body(**extra: object) -> dict[str, object]:
    return {
        "model": "studio-locale",
        "messages": [{"role": "user", "content": "ciao"}],
        "stream": True,
        **extra,
    }


def _events(text: str) -> list[str]:
    return [line[6:] for line in text.split("\n") if line.startswith("data: ")]


def test_stream_sequence(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    r = make_client(fake_ollama).post("/v1/chat/completions", json=_body(), headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = _events(r.text)
    assert events[-1] == "[DONE]"
    chunks = [json.loads(e) for e in events[:-1]]
    assert {c["object"] for c in chunks} == {"chat.completion.chunk"}
    assert len({c["id"] for c in chunks}) == 1
    assert {c["model"] for c in chunks} == {"studio-locale"}
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks)
    assert text == "Ciao"
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    assert all("usage" not in c for c in chunks)
    assert len(fake_ollama.requests) == 1


def test_include_usage_chunk(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    body = _body(stream_options={"include_usage": True})
    r = make_client(fake_ollama).post("/v1/chat/completions", json=body, headers=auth_headers)
    last = json.loads(_events(r.text)[-2])
    assert last["choices"] == []
    assert last["usage"] == {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}


def test_error_mid_stream_emits_error_event_then_done(
    make_client: Make, auth_headers: dict[str, str]
) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    lines = [{"message": {"content": "a"}, "done": False}, {"error": marker}]
    content = ("\n".join(json.dumps(x) for x in lines) + "\n").encode()
    fake = FakeOllama(lambda request: httpx.Response(200, content=content))
    r = make_client(fake).post("/v1/chat/completions", json=_body(), headers=auth_headers)
    assert r.status_code == 200
    events = _events(r.text)
    assert events[-1] == "[DONE]"
    err = json.loads(events[-2])["error"]
    assert err["code"] == "local_model_error"
    assert "Errore del modello locale" in err["message"]
    if marker in r.text:
        pytest.fail("contenuto upstream propagato")


def test_chat_log_has_user_and_no_text(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    client = make_client(fake_ollama)  # create_app resets the root handlers
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    logging.getLogger().addHandler(handler)
    try:
        body = _body()
        body["messages"] = [{"role": "user", "content": marker}]
        client.post("/v1/chat/completions", json=body, headers=auth_headers)
    finally:
        logging.getLogger().removeHandler(handler)
    out = stream.getvalue()
    if marker in out:
        pytest.fail("testo del prompt presente nei log")
    events = [json.loads(line) for line in out.splitlines()]
    chat = [e for e in events if e["event"] == "chat_completion"]
    assert len(chat) == 1
    assert chat[0]["user_id"] == "u-test"
    assert chat[0]["outcome"] == "ok"
    assert chat[0]["model"] == "studio-locale"
    assert chat[0]["count"] == 1
    assert chat[0]["prompt_chars"] == len(marker)
    assert chat[0]["completion_chars"] == 4
