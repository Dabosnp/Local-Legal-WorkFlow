"""Smoke test of the local chat on the real stack (plan 004, step 7).

Requests are sent from inside the `webui` container, exactly like Open WebUI does. Only
metadata is read back; the prompt marker must never appear in any container log (INV-5).
"""

import json
import subprocess
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from _compose import containers, docker  # type: ignore[import-not-found]
from _webui_probe import new_user_id, run_in_webui  # type: ignore[import-not-found]

SERVICES = ("webui", "core", "anonymizer", "ollama", "litellm")
MODELS = ["studio-locale", "archivio-locale", "studio-cloud-anonimizzato"]


def _check_preconditions() -> None:
    found = containers()
    for svc in SERVICES:
        if svc not in found:
            pytest.fail(f"container {svc} non in esecuzione: eseguire .\\run.ps1 up")
    model = docker("exec", found["core"], "printenv", "LOCAL_MODEL").stdout.decode().strip()
    listing = docker("exec", found["ollama"], "ollama", "list").stdout.decode()
    if not model or model not in listing:
        pytest.fail("modello non scaricato: eseguire .\\run.ps1 models-pull")
    state = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Health.Status}}", found["core"]],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if state != "healthy":
        pytest.fail("core non healthy")


@pytest.mark.docker
def test_local_chat_smoke() -> None:
    _check_preconditions()
    marker = f"MARKER-PII-{uuid.uuid4()}"
    user = new_user_id()
    headers = {"X-OpenWebUI-User-Id": user, "X-OpenWebUI-User-Role": "user"}
    since = (datetime.now(UTC) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    models = run_in_webui("GET", "/v1/models", headers=headers)
    assert models["status"] == 200
    assert models["models"] == MODELS

    prompt = f"Rispondi solo con la parola OK. {marker}"
    body = {
        "model": "studio-locale",
        "stream": True,
        "max_tokens": 32,
        "messages": [{"role": "user", "content": prompt}],
    }
    streamed = run_in_webui("POST", "/v1/chat/completions", body=body, headers=headers)
    assert streamed["status"] == 200
    assert streamed["content_type"].startswith("text/event-stream")
    assert streamed["chunks"] >= 1
    assert streamed["chars"] > 0
    assert streamed["done"] is True

    plain = run_in_webui(
        "POST", "/v1/chat/completions", body={**body, "stream": False}, headers=headers
    )
    assert plain["status"] == 200
    assert plain["chars"] > 0

    archive = run_in_webui(
        "POST", "/v1/chat/completions", body={**body, "model": "archivio-locale"}, headers=headers
    )
    assert archive["status"] == 200
    assert archive["chars"] > 0

    found = containers()
    for svc, cid in found.items():
        result = docker("logs", "--since", since, cid)
        text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        if marker in text:
            pytest.fail(f"prompt presente nei log del container {svc}")
        if svc == "core":
            events = [json.loads(x) for x in text.splitlines() if x.startswith("{")]
            ok = [
                e
                for e in events
                if e.get("event") == "chat_completion"
                and e.get("outcome") == "ok"
                and e.get("user_id") == user
            ]
            if not ok:
                pytest.fail("evento chat_completion ok con user_id atteso assente nei log del core")
