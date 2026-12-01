"""POST /analyze with fake backends: 200 only with model + rules; fixed errors otherwise."""

from __future__ import annotations

import threading
import time

import pytest
from fakes import FailingBackend, FakeBackend, OutOfTextBackend, SlowBackend, make_app
from fastapi.testclient import TestClient

from llw_anonymizer.entities import EntityType

CF = "RSSMRA85T10A562S"
NAME = "Gualtiero Brusaferri"


def _post(client: TestClient, text: str, **extra: object) -> tuple[int, dict[str, object]]:
    response = client.post("/analyze", json={"text": text, "conversation_id": "c1", **extra})
    return response.status_code, response.json()


def test_full_contract_on_success() -> None:
    backend = FakeBackend({NAME: EntityType.PERSONA})
    text = f"Ieri {NAME} ha firmato, C.F. {CF}."
    with TestClient(make_app(backend)) as client:
        status, body = _post(client, text)
    assert status == 200
    assert body["pseudonymized_text"] == "Ieri [PERSONA_1] ha firmato, C.F. [CF_1]."
    p, c = text.index(NAME), text.index(CF)
    assert body["entities"] == [
        {"type": "PERSONA", "start": p, "end": p + len(NAME), "score": 0.95, "source": "model"},
        {"type": "CF", "start": c, "end": c + len(CF), "score": 1.0, "source": "rule"},
    ]
    assert body["proposed_mapping"] == [
        {"pseudonym": "[PERSONA_1]", "type": "PERSONA", "value": NAME},
        {"pseudonym": "[CF_1]", "type": "CF", "value": CF},
    ]
    assert backend.calls == 1


def test_known_entities_are_used() -> None:
    known = [{"type": "PERSONA", "value": NAME, "pseudonym": "[PERSONA_5]"}]
    with TestClient(make_app(FakeBackend())) as client:
        status, body = _post(client, f"ancora {NAME} e Avv. Luca Neri", known_entities=known)
    assert status == 200
    assert body["pseudonymized_text"] == "ancora [PERSONA_5] e Avv. [PERSONA_6]"


def test_text_too_large_is_413() -> None:
    with TestClient(make_app(FakeBackend(), max_chars=100)) as client:
        status, body = _post(client, "a" * 101)
    assert (status, body) == (413, {"error": "text_too_large"})


def test_model_not_loaded_is_503() -> None:
    with TestClient(make_app(None)) as client:
        status, body = _post(client, f"C.F. {CF}")
    assert (status, body) == (503, {"error": "model_unavailable"})


def test_backend_error_is_500_without_values() -> None:
    with TestClient(make_app(FailingBackend())) as client:
        response = client.post("/analyze", json={"text": f"{NAME} {CF}", "conversation_id": "c"})
    assert (response.status_code, response.json()) == (500, {"error": "analysis_failed"})
    if NAME in response.text or CF in response.text:
        pytest.fail("valore nel corpo d'errore")


def test_spans_outside_the_text_are_500() -> None:
    with TestClient(make_app(OutOfTextBackend())) as client:
        status, body = _post(client, NAME)
    assert (status, body) == (500, {"error": "analysis_failed"})


def test_slow_backend_is_504_and_keeps_the_slot_busy() -> None:
    backend = SlowBackend()
    app = make_app(backend, timeout_s=0.5)
    try:
        with TestClient(app) as client:
            status, body = _post(client, NAME)
            assert (status, body) == (504, {"error": "timeout"})
            # The first inference is still running: the next request cannot get the slot.
            status, body = _post(client, NAME)
            assert (status, body) == (503, {"error": "busy"})
            backend.release.set()
            # The slot is freed by a callback of the worker thread: poll instead of sleeping.
            deadline = time.monotonic() + 5.0
            status = 0
            while time.monotonic() < deadline:
                status, _ = _post(client, NAME)
                if status == 200:
                    break
                time.sleep(0.05)
            assert status == 200
    finally:
        backend.release.set()


def test_concurrent_requests_queue_on_one_slot() -> None:
    backend = SlowBackend()
    app = make_app(backend, timeout_s=10.0)
    results: list[int] = []
    timer = threading.Timer(0.3, backend.release.set)
    try:
        with TestClient(app) as client:

            def first() -> None:
                results.append(_post(client, NAME)[0])

            thread = threading.Thread(target=first)
            thread.start()
            assert backend.started.wait(timeout=5)
            timer.start()
            results.append(_post(client, NAME)[0])
            thread.join(timeout=15)
    finally:
        timer.cancel()
        backend.release.set()
    assert sorted(results) == [200, 200]


def test_leak_check_blocks_an_inconsistent_result(monkeypatch: pytest.MonkeyPatch) -> None:
    from llw_anonymizer import pipeline

    # Both propagations off: the second occurrence stays in clear and the check must catch it.
    monkeypatch.setattr(pipeline, "_propagate", lambda text, spans: [])
    monkeypatch.setattr(pipeline, "_name_parts", lambda text, spans, known: [])

    class FirstOnly:
        def predict(self, text: str) -> list[object]:
            from llw_anonymizer.entities import Span

            start = text.index(NAME)
            return [Span(EntityType.PERSONA, start, start + len(NAME), 0.9, "model")]

    with TestClient(make_app(FirstOnly())) as client:  # type: ignore[arg-type]
        response = client.post(
            "/analyze", json={"text": f"{NAME} e poi {NAME}", "conversation_id": "c"}
        )
    assert (response.status_code, response.json()) == (500, {"error": "analysis_failed"})
    assert NAME not in response.text


def test_importing_main_does_not_load_torch_even_when_installed() -> None:
    import subprocess
    import sys
    from pathlib import Path

    root = str(Path(__file__).resolve().parents[1])
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import llw_anonymizer.main; "
        "import torch.version; "  # installed here: the check below must still see no torch
        "sys.exit(0)"
    )
    assert subprocess.run([sys.executable, "-c", code, root], check=False).returncode == 0
    check = (
        "import sys; sys.path.insert(0, sys.argv[1]); import llw_anonymizer.main; "
        "sys.exit(1 if 'torch' in sys.modules or 'transformers' in sys.modules else 0)"
    )
    assert subprocess.run([sys.executable, "-c", check, root], check=False).returncode == 0
