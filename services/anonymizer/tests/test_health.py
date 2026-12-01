"""GET /health is the readiness of the model (plan 006, D10)."""

import threading

from fakes import FakeBackend, make_app
from fastapi.testclient import TestClient

from llw_anonymizer.main import create_app
from llw_anonymizer.ner import NerBackend
from llw_anonymizer.settings import Settings


def test_health_ok_only_with_the_model_ready() -> None:
    with TestClient(make_app(FakeBackend())) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_unavailable_after_a_load_error() -> None:
    with TestClient(make_app(None)) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_health_starting_while_loading() -> None:
    gate = threading.Event()

    def slow_loader(_: Settings) -> NerBackend:
        gate.wait(timeout=10)
        return FakeBackend()

    app = create_app(settings=Settings(model_dir="unused"), backend_loader=slow_loader)
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 503
        assert response.json() == {"status": "starting"}
        analyze = client.post("/analyze", json={"text": "x", "conversation_id": "c"})
        assert (analyze.status_code, analyze.json()) == (503, {"error": "model_unavailable"})
        gate.set()


def test_health_without_lifespan_is_not_ready() -> None:
    response = TestClient(make_app(FakeBackend())).get("/health")
    assert response.status_code == 503
