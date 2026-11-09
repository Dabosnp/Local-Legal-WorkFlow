"""INV-5: no plaintext (here a unique marker) reaches logs, stdout or stderr.

Unit mode: both FastAPI apps are driven with the marker in a valid body, an invalid body, the
query string, a header, a non-existent path and a route that raises. Runtime mode (marker
`docker`): the same marker is sent to the running containers and their logs are searched.
"""

import base64
import io
import logging
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from _compose import containers, docker
from fastapi import FastAPI
from fastapi.testclient import TestClient
from llw_anonymizer.logging_json import JsonFormatter as AnonFormatter
from llw_anonymizer.main import create_app as create_anonymizer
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


def _drive(app: FastAPI, marker: str, extra: Callable[[TestClient], list[Any]]) -> list[Any]:
    def boom_with_marker() -> None:
        raise RuntimeError(marker)

    app.add_api_route("/boom", boom_with_marker)
    client = TestClient(app, raise_server_exceptions=False)
    responses = [
        client.get(f"/health?q={marker}"),
        client.get("/health", headers={"X-Test": marker}),
        client.get(f"/nonexistent/{marker}"),
        client.get("/boom"),
        client.post("/health", content=marker),
    ]
    responses += extra(client)
    return responses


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
        if response.status_code in (404, 405, 422, 500, 501) and marker in response.text:
            pytest.fail("marker presente nel corpo di una risposta di errore")


def test_anonymizer_logs_contain_no_marker(capsys: pytest.CaptureFixture[str]) -> None:
    marker = _marker()
    stream = io.StringIO()
    app = create_anonymizer()
    _attach(stream, AnonFormatter("anonymizer"))

    def extra(client: TestClient) -> list[Any]:
        valid = {
            "text": marker,
            "conversation_id": "c1",
            "known_entities": [{"type": "PERSON", "value": marker, "pseudonym": "P1"}],
        }
        invalid = {"text": marker, "conversation_id": 5}
        return [client.post("/analyze", json=valid), client.post("/analyze", json=invalid)]

    responses = _drive(app, marker, extra)
    assert {r.status_code for r in responses[-2:]} == {501, 422}
    _check(stream, capsys, marker, responses)
    assert "analyze_rejected" in stream.getvalue()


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
    # The 501 of /analyze makes wget exit non-zero, so only `docker run` itself is checked
    # through the container logs below (probe really sent = event present in the logs).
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
    if "analyze_rejected" not in logs["anonymizer"]:
        pytest.fail("sonda non eseguita")
    if '"event": "request"' not in logs["core"]:
        pytest.fail("sonda non eseguita")
    for svc, text in logs.items():
        if marker in text:
            pytest.fail(f"marker presente nei log del container {svc}")
