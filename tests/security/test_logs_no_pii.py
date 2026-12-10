"""INV-5: no plaintext (here a unique marker) reaches logs, stdout or stderr.

Unit mode: both FastAPI apps are driven with the marker in a valid body, an invalid body, the
query string, a header, a non-existent path and a route that raises. Runtime mode (marker
`docker`): the same marker is sent to the running containers and their logs are searched.
"""

import base64
import io
import json
import logging
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from _compose import containers, docker
from _webui_probe import new_user_id, run_in_webui
from fastapi import FastAPI
from fastapi.testclient import TestClient
from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.logging_json import JsonFormatter as AnonFormatter
from llw_anonymizer.main import create_app as create_anonymizer
from llw_anonymizer.ner import NerBackend, NerError
from llw_anonymizer.settings import Settings as AnonSettings
from llw_core.chat.prompt import SYSTEM_PROMPT
from llw_core.logging_json import JsonFormatter as CoreFormatter
from llw_core.main import create_app as create_core
from llw_core.settings import Settings

BUSYBOX = "busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"


def _marker() -> str:
    return f"MARKER-PII-{uuid.uuid4()}"


def _core_settings(tmp_path: Path) -> Settings:
    (tmp_path / "litellm_master_key").write_text(secrets.token_hex(24), encoding="utf-8")
    (tmp_path / "core_internal_key").write_text(secrets.token_hex(32), encoding="utf-8")
    (tmp_path / "audit_db_key").write_text(
        base64.b64encode(secrets.token_bytes(32)).decode(), encoding="utf-8"
    )
    return Settings(  # type: ignore[call-arg]
        _secrets_dir=tmp_path,
        audit_db_key_file=tmp_path / "audit_db_key",
        core_db_path=tmp_path / "llw.db",
        local_model="test-model:1b",
    )


def _fake_clients(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200)), timeout=timeout
    )


def _attach(stream: io.StringIO, formatter: logging.Formatter) -> None:
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)
    logging.getLogger().addHandler(handler)


def _drive(
    app: FastAPI,
    marker: str,
    extra: Callable[[TestClient], list[Any]],
    lifespan: bool = False,
) -> list[Any]:
    def boom_with_marker() -> None:
        raise RuntimeError(marker)

    app.add_api_route("/boom", boom_with_marker)

    def run(client: TestClient) -> list[Any]:
        responses = [
            client.get(f"/health?q={marker}"),
            client.get("/health", headers={"X-Test": marker}),
            client.get(f"/nonexistent/{marker}"),
            client.get("/boom"),
            client.post("/health", content=marker),
        ]
        return responses + extra(client)

    if lifespan:
        # The anonymizer loads its (fake) model in the lifespan (plan 006).
        with TestClient(app, raise_server_exceptions=False) as client:
            return run(client)
    return run(TestClient(app, raise_server_exceptions=False))


def _check(
    stream: io.StringIO,
    capsys: pytest.CaptureFixture[str],
    marker: str,
    responses: list[Any],
) -> None:
    captured = capsys.readouterr()
    if marker in stream.getvalue() or marker in captured.out or marker in captured.err:
        pytest.fail("marker presente nei log o in stdout/stderr")
    for response in responses:
        if response.status_code in (404, 405, 413, 422, 500, 503, 504) and marker in response.text:
            pytest.fail("marker presente nel corpo di una risposta di errore")


class _MarkerBackend:
    """Fake NER backend: marks every occurrence of the given value as a person."""

    def __init__(self, value: str) -> None:
        self.value = value

    def predict(self, text: str) -> list[Span]:
        spans = []
        start = text.find(self.value)
        while start >= 0:
            spans.append(Span(EntityType.PERSONA, start, start + len(self.value), 0.9, "model"))
            start = text.find(self.value, start + 1)
        return spans


class _FailingBackend:
    def predict(self, text: str) -> list[Span]:
        raise NerError()


def _anonymizer(backend: NerBackend) -> FastAPI:
    return create_anonymizer(
        settings=AnonSettings(model_dir="unused"),
        backend_loader=lambda _: backend,
        load_in_background=False,
    )


def test_anonymizer_logs_contain_no_marker(capsys: pytest.CaptureFixture[str]) -> None:
    # Was: analyze_rejected (501). Now analyze_done (200) and analyze_failed (errors).
    marker = _marker()
    stream = io.StringIO()
    app = _anonymizer(_MarkerBackend(marker))
    _attach(stream, AnonFormatter("anonymizer"))

    def extra(client: TestClient) -> list[Any]:
        valid = {
            "text": f"ieri {marker} ha firmato",
            "conversation_id": "c1",
            "known_entities": [{"type": "PERSONA", "value": marker, "pseudonym": "[PERSONA_1]"}],
        }
        invalid = {"text": marker, "conversation_id": 5}
        return [client.post("/analyze", json=valid), client.post("/analyze", json=invalid)]

    responses = _drive(app, marker, extra, lifespan=True)
    assert [r.status_code for r in responses[-2:]] == [200, 422]
    _check(stream, capsys, marker, responses)
    done = responses[-2].json()
    if marker in done["pseudonymized_text"]:
        pytest.fail("marker nel testo pseudonimizzato")
    assert [m["value"] for m in done["proposed_mapping"]] == [marker]
    assert "analyze_done" in stream.getvalue()

    failing = _anonymizer(_FailingBackend())
    _attach(stream, AnonFormatter("anonymizer"))  # create_app resets the root handlers
    with TestClient(failing, raise_server_exceptions=False) as client:
        error = client.post("/analyze", json={"text": marker, "conversation_id": "c"})
    assert error.status_code == 500 and marker not in error.text
    _check(stream, capsys, marker, [error])
    assert "analyze_failed" in stream.getvalue()


def test_anonymizer_rules_and_endpoint_log_no_values(capsys: pytest.CaptureFixture[str]) -> None:
    """The marker next to valid synthetic entities, through /analyze and through the library."""
    from llw_anonymizer.pseudonymize import pseudonymize
    from llw_anonymizer.rules import detect
    from llw_eval_anon import synth_codes

    marker = _marker()
    cf = synth_codes.codice_fiscale("Verdi", "Luca", 1990, 5, 17, False, "F205")
    iban = synth_codes.iban_it("99001", "00100", "000012345678")
    piva = synth_codes.partita_iva(1234567, 100)
    text = f"{marker} cf {cf} iban {iban} P.IVA {piva} mail a.b@example.com tel. 333 1234567"
    stream = io.StringIO()
    app = _anonymizer(_MarkerBackend(marker))
    _attach(stream, AnonFormatter("anonymizer"))
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/analyze", json={"text": text, "conversation_id": "c1"})
    assert response.status_code == 200
    body = response.json()
    pseudonymize(text, detect(text))
    captured = capsys.readouterr()
    secrets_ = (marker, cf, iban, piva, "a.b@example.com", "333 1234567")
    for secret in secrets_:
        if secret in stream.getvalue() or secret in captured.out or secret in captured.err:
            pytest.fail("un valore compare nei log o in stdout/stderr")
        # In a 200 the values appear only in proposed_mapping (the contract towards the core).
        if secret in body["pseudonymized_text"] or secret in json.dumps(body["entities"]):
            pytest.fail("un valore compare fuori da proposed_mapping")
    assert "analyze_done" in stream.getvalue()


def test_core_logs_contain_no_marker(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    marker = _marker()
    stream = io.StringIO()
    app = create_core(_core_settings(tmp_path), _fake_clients)
    _attach(stream, CoreFormatter("core"))

    def extra(client: TestClient) -> list[Any]:
        return [client.get("/ready"), client.get(f"/ready?q={marker}")]

    responses = _drive(app, marker, extra)
    assert responses[-1].status_code == 200
    _check(stream, capsys, marker, responses)
    assert '"event": "request"' in stream.getvalue()


# --- /v1 endpoints (unit) --------------------------------------------------------------


def _ollama(marker: str, mode: str) -> Callable[[httpx.Request], httpx.Response]:
    """Fake Ollama that echoes the marker in every way it can: content, errors, mid-stream."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "ollama":
            pytest.fail("chiamata a host non previsto")
        stream = json.loads(request.content)["stream"]
        if mode == "http500":
            return httpx.Response(500, text=marker)
        if mode == "timeout":
            raise httpx.ReadTimeout(marker)
        if mode == "midstream" and stream:
            lines = [{"message": {"content": marker}, "done": False}, {"error": marker}]
            return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines) + "\n")
        if stream:
            lines = [
                {"message": {"content": marker}, "done": False},
                {"message": {"content": ""}, "done": True, "done_reason": "stop"},
            ]
            return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines) + "\n")
        body = {"message": {"content": marker}, "done": True, "done_reason": "stop"}
        return httpx.Response(200, json=body)

    return handler


def _v1_responses(app: FastAPI, key: str, marker: str, mode: str) -> list[Any]:
    user_headers = {
        "Authorization": f"Bearer {key}",
        "X-OpenWebUI-User-Id": "u-pii",
        "X-OpenWebUI-User-Name": quote(marker),
        "X-OpenWebUI-User-Email": f"{marker}@example.invalid",
    }
    client = TestClient(app, raise_server_exceptions=False)
    messages = [
        {"role": "system", "content": marker},
        {"role": "user", "content": marker},
        {"role": "user", "content": [{"type": "text", "text": marker}]},
    ]
    responses: list[Any] = []
    for model in ("studio-locale", "archivio-locale", "studio-cloud-anonimizzato"):
        for stream in (False, True):
            body = {"model": model, "messages": messages, "stream": stream}
            responses.append(client.post("/v1/chat/completions", json=body, headers=user_headers))
    unknown = {"model": marker, "messages": messages}
    responses.append(client.post("/v1/chat/completions", json=unknown, headers=user_headers))
    invalid = {"model": "studio-locale", "messages": marker}
    responses.append(client.post("/v1/chat/completions", json=invalid, headers=user_headers))
    wrong = {**user_headers, "Authorization": f"Bearer {marker}"}
    responses.append(client.post("/v1/chat/completions", json=unknown, headers=wrong))
    responses.append(client.get("/v1/models", headers=user_headers))
    return responses


@pytest.mark.parametrize("mode", ["ok", "http500", "timeout", "midstream"])
def test_v1_logs_contain_no_marker(
    mode: str, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    marker = _marker()
    settings = _core_settings(tmp_path)

    def factory(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(_ollama(marker, mode)), timeout=timeout
        )

    app = create_core(settings, factory)
    stream = io.StringIO()
    _attach(stream, CoreFormatter("core"))
    key = settings.core_internal_key.get_secret_value()
    responses = _v1_responses(app, key, marker, mode)
    captured = capsys.readouterr()
    if marker in stream.getvalue() or marker in captured.out or marker in captured.err:
        pytest.fail("marker presente nei log o in stdout/stderr")
    everything = stream.getvalue() + captured.out + captured.err
    if SYSTEM_PROMPT in everything or SYSTEM_PROMPT[:40] in everything:
        pytest.fail("prompt di sistema presente nei log o in stdout/stderr")
    for response in responses:
        if response.status_code >= 400 and marker in response.text:
            pytest.fail("marker presente nel corpo di una risposta di errore")
    events = [json.loads(line) for line in stream.getvalue().splitlines() if line.startswith("{")]
    chat = [e for e in events if e["event"] == "chat_completion"]
    if not chat or not all(e.get("user_id") == "u-pii" for e in chat):
        pytest.fail("evento chat_completion o user_id assente: la cattura non funziona")


# --- runtime -----------------------------------------------------------------------------


@pytest.mark.docker
def test_runtime_logs_contain_no_marker() -> None:
    found = containers()
    for needed in ("core", "anonymizer"):
        if needed not in found:
            pytest.fail(f"container {needed} non in esecuzione")
    marker = _marker()
    # 5 s of margin: host and VM clocks differ by sub-second amounts (the marker is unique).
    since = (datetime.now(UTC) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = f'{{"text":"{marker}","conversation_id":"c"}}'
    net = f"container:{found['core']}"
    # With the model ready /analyze answers 200 (plan 006); the probe is confirmed through the
    # analyze_done event in the logs below.
    docker(
        "run", "--rm", "--network", net, BUSYBOX, "wget", "-q", "-O-",
        "--post-data", body, "--header", "Content-Type: application/json",
        "http://anonymizer:8000/analyze",
    )  # fmt: skip
    health = docker(
        "run", "--rm", "--network", net, BUSYBOX, "wget", "-q", "-O-",
        f"http://127.0.0.1:8000/health?q={marker}",
    )  # fmt: skip
    if health.returncode != 0:
        pytest.fail("sonda non eseguita")
    logs = {}
    for svc, cid in found.items():
        result = docker("logs", "--since", since, cid)
        logs[svc] = (result.stdout + result.stderr).decode("utf-8", errors="replace")
    if "analyze_done" not in logs["anonymizer"]:
        pytest.fail("sonda non eseguita")
    if '"event": "request"' not in logs["core"]:
        pytest.fail("sonda non eseguita")
    for svc, text in logs.items():
        if marker in text:
            pytest.fail(f"marker presente nei log del container {svc}")


@pytest.mark.docker
def test_runtime_v1_logs_contain_no_marker() -> None:
    found = containers()
    for needed in ("core", "webui", "anonymizer", "litellm", "ollama"):
        if needed not in found:
            pytest.fail(f"container {needed} non in esecuzione")
    marker = _marker()
    since = (datetime.now(UTC) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    user = new_user_id()
    headers = {
        "X-OpenWebUI-User-Id": user,
        "X-OpenWebUI-User-Name": quote(marker),
        "X-OpenWebUI-User-Email": f"{marker}@example.invalid",
    }
    body = {
        "model": "studio-locale",
        "stream": True,
        "max_tokens": 8,
        "messages": [{"role": "user", "content": f"Rispondi OK. {marker}"}],
    }
    # 200, or 503 local_model_missing when the model is not downloaded: both are fine here.
    ok = run_in_webui("POST", "/v1/chat/completions", body=body, headers=headers)
    if ok["status"] not in (200, 503):
        pytest.fail("sonda: esito inatteso")
    bad = run_in_webui("POST", "/v1/chat/completions", body=body, headers=headers, key=marker)
    if bad["status"] != 401:
        pytest.fail("sonda: chiave errata non rifiutata")
    for svc, cid in found.items():
        result = docker("logs", "--since", since, cid)
        text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        if marker in text:
            pytest.fail(f"marker presente nei log del container {svc}")
        if SYSTEM_PROMPT[:40] in text:
            pytest.fail(f"prompt di sistema presente nei log del container {svc}")
        if svc == "core" and f'"user_id": "{user}"' not in text:
            pytest.fail("sonda non eseguita: user_id assente nei log del core")


@pytest.mark.docker
def test_runtime_source_labels_pass_through_the_real_anonymizer() -> None:
    """Plan 009, R10: `[S1]` and `[S12]` are not entities and come back unchanged."""
    found = containers()
    if "core" not in found or "anonymizer" not in found:
        pytest.fail("container core o anonymizer non in esecuzione")
    body = json.dumps({"text": "Come da [S1] e da [S12], il canone e di mille euro.",
                       "conversation_id": "c-labels"})  # fmt: skip
    result = docker(
        "run", "--rm", "--network", f"container:{found['core']}", BUSYBOX, "wget", "-q", "-O-",
        "--post-data", body, "--header", "Content-Type: application/json",
        "http://anonymizer:8000/analyze",
    )  # fmt: skip
    assert result.returncode == 0, "sonda non eseguita"
    data = json.loads(result.stdout.decode("utf-8"))
    assert "[S1]" in data["pseudonymized_text"] and "[S12]" in data["pseudonymized_text"]
    assert data["entities"] == []
