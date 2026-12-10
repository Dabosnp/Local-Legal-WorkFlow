import json
from collections.abc import Callable

import httpx
import pytest
from fakes import FakeOllama
from fastapi.testclient import TestClient

Make = Callable[[FakeOllama], TestClient]
USER = {"role": "user", "content": "ciao"}


def _body(model: str = "studio-locale", **extra: object) -> dict[str, object]:
    return {"model": model, "messages": [USER], **extra}


def test_non_streaming_ok(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    r = make_client(fake_ollama).post("/v1/chat/completions", json=_body(), headers=auth_headers)
    assert r.status_code == 200
    data = r.json()
    assert data["object"] == "chat.completion"
    assert data["model"] == "studio-locale"
    assert data["choices"][0]["message"] == {"role": "assistant", "content": "Ciao"}
    assert data["choices"][0]["finish_reason"] == "stop"
    assert data["usage"] == {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}
    assert [x.url.path for x in fake_ollama.requests] == ["/api/chat"]
    sent = json.loads(fake_ollama.requests[0].content)
    assert sent["model"] == "test-model:1b"
    assert sent["stream"] is False


def test_parameters_are_translated(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    body = _body(temperature=0.3, max_tokens=16, stop="x", seed=1, unknown_field={"a": 1})
    r = make_client(fake_ollama).post("/v1/chat/completions", json=body, headers=auth_headers)
    assert r.status_code == 200
    sent = json.loads(fake_ollama.requests[0].content)
    assert sent["options"] == {"temperature": 0.3, "num_predict": 16, "stop": ["x"], "seed": 1}
    assert "unknown_field" not in sent


def test_content_parts_are_concatenated(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    parts = [
        {"type": "text", "text": "uno "},
        {"type": "image_url", "image_url": {"url": "data:,x"}},
        {"type": "text", "text": "due"},
    ]
    body = {"model": "studio-locale", "messages": [{"role": "user", "content": parts}]}
    r = make_client(fake_ollama).post("/v1/chat/completions", json=body, headers=auth_headers)
    assert r.status_code == 200
    assert json.loads(fake_ollama.requests[0].content)["messages"][1]["content"] == "uno due"


@pytest.mark.parametrize("model", ["archivio-locale"])
@pytest.mark.parametrize("stream", [False, True])
def test_archive_without_an_index_makes_no_calls(
    model: str,
    stream: bool,
    fake_ollama: FakeOllama,
    make_client: Make,
    auth_headers: dict[str, str],
) -> None:
    # Plan 009: `archivio-locale` is real. With nothing indexed the answer is an explicit error
    # and the model is never called (no answer from memory).
    r = make_client(fake_ollama).post(
        "/v1/chat/completions", json=_body(model, stream=stream), headers=auth_headers
    )
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "rag_index_missing"
    assert "non è ancora stato indicizzato" in r.text
    assert fake_ollama.requests == []


def test_unknown_model_is_404_without_calls(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    r = make_client(fake_ollama).post(
        "/v1/chat/completions", json=_body("gpt-x"), headers=auth_headers
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "model_not_found"
    assert "gpt-x" not in r.text
    assert fake_ollama.requests == []


def test_missing_identity_is_400_before_any_call(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    headers = {k: v for k, v in auth_headers.items() if k != "X-OpenWebUI-User-Id"}
    r = make_client(fake_ollama).post("/v1/chat/completions", json=_body(), headers=headers)
    assert r.status_code == 400
    assert fake_ollama.requests == []


def test_invalid_body_is_422(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    r = make_client(fake_ollama).post(
        "/v1/chat/completions",
        json={"model": "studio-locale", "messages": []},
        headers=auth_headers,
    )
    assert r.status_code == 422


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("exc", "status", "code"),
    [
        (httpx.ConnectError("x"), 503, "local_model_unavailable"),
        (httpx.ReadTimeout("x"), 504, "local_model_timeout"),
    ],
)
def test_transport_errors_before_stream(
    stream: bool,
    exc: Exception,
    status: int,
    code: str,
    make_client: Make,
    auth_headers: dict[str, str],
) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise exc

    r = make_client(FakeOllama(boom)).post(
        "/v1/chat/completions", json=_body(stream=stream), headers=auth_headers
    )
    assert r.status_code == status
    assert r.json()["error"]["code"] == code


@pytest.mark.parametrize("stream", [False, True])
def test_model_missing_404_maps_to_503(
    stream: bool, make_client: Make, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(lambda request: httpx.Response(404, json={"error": "model not found"}))
    r = make_client(fake).post(
        "/v1/chat/completions", json=_body(stream=stream), headers=auth_headers
    )
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "local_model_missing"


def test_local_mode_never_calls_litellm_or_anonymizer(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    client = make_client(fake_ollama)
    for stream in (False, True):
        client.post("/v1/chat/completions", json=_body(stream=stream), headers=auth_headers)
    assert {x.url.host for x in fake_ollama.requests} == {"ollama"}


def test_system_prompt_is_first_and_client_system_messages_follow(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    from llw_core.chat.prompt import SYSTEM_PROMPT

    body = {
        "model": "studio-locale",
        "messages": [
            {"role": "system", "content": "del client"},
            {"role": "user", "content": "ciao"},
        ],
    }
    r = make_client(fake_ollama).post("/v1/chat/completions", json=body, headers=auth_headers)
    assert r.status_code == 200
    sent = json.loads(fake_ollama.requests[0].content)["messages"]
    assert sent[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert sent[1:] == [
        {"role": "system", "content": "del client"},
        {"role": "user", "content": "ciao"},
    ]
    for word in ("OpenAI", "GPT", "Claude"):
        if word.lower() in SYSTEM_PROMPT.lower():
            pytest.fail("il prompt di sistema cita un modello")


def test_archive_does_not_carry_the_local_system_prompt_without_an_index(
    fake_ollama: FakeOllama, make_client: Make, auth_headers: dict[str, str]
) -> None:
    r = make_client(fake_ollama).post(
        "/v1/chat/completions", json=_body("archivio-locale"), headers=auth_headers
    )
    assert r.status_code == 503
    assert fake_ollama.requests == []
