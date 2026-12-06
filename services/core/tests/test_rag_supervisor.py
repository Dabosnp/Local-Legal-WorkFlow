"""Supervisor of the ingestion worker (plan 008, step 13): restart, backoff, shutdown, D19."""

import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from llw_core.main import create_app
from llw_core.rag.supervisor import WorkerSupervisor
from llw_core.settings import Settings

SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]
DIES = [sys.executable, "-c", "raise SystemExit(3)"]


def wait_for(condition: Callable[[], bool], timeout: float = 15.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_starts_and_stops_the_child() -> None:
    sup = WorkerSupervisor(SLEEPER, backoff_base_s=0.05, terminate_wait_s=5)
    sup.start()
    assert wait_for(lambda: sup.running)
    proc = sup._proc
    assert proc is not None
    sup.stop()
    assert proc.poll() is not None and not sup.running


def test_restarts_when_the_child_dies() -> None:
    sup = WorkerSupervisor(SLEEPER, backoff_base_s=0.05, terminate_wait_s=5)
    sup.start()
    assert wait_for(lambda: sup.running)
    first = sup._proc
    assert first is not None
    first.kill()
    assert wait_for(lambda: sup.starts >= 2 and sup.running)
    sup.stop()


def test_backoff_grows_and_is_capped() -> None:
    sup = WorkerSupervisor(
        DIES, backoff_base_s=0.05, backoff_max_s=0.2, stable_after_s=60, terminate_wait_s=5
    )
    sup.start()
    assert wait_for(lambda: len(sup.delays) >= 4)
    sup.stop()
    assert sup.delays[0] == pytest.approx(0.05)
    assert sup.delays == sorted(sup.delays) and max(sup.delays) <= 0.2


def test_worker_death_does_not_change_health_and_ready(settings: Settings) -> None:
    sup = WorkerSupervisor(DIES, backoff_base_s=0.05, terminate_wait_s=5)
    app = create_app(settings, start_rag_worker=True, rag_supervisor=sup)
    with TestClient(app) as client:
        assert wait_for(lambda: sup.starts >= 2)
        assert client.get("/health").status_code == 200
    assert not sup.running


def test_worker_can_be_disabled_only_through_the_parameter(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("START_RAG_WORKER", "0")  # an environment variable must not switch it off
    sup = WorkerSupervisor(SLEEPER, backoff_base_s=0.05, terminate_wait_s=5)
    with TestClient(create_app(settings, start_rag_worker=True, rag_supervisor=sup)):
        assert wait_for(lambda: sup.running)
    with TestClient(create_app(settings, start_rag_worker=False)) as client:
        assert client.get("/health").status_code == 200


def test_popen_failure_does_not_kill_the_supervisor(caplog: pytest.LogCaptureFixture) -> None:
    attempts: list[int] = []

    def flaky_popen(command: list[str]) -> "subprocess.Popen[bytes]":
        attempts.append(1)
        if len(attempts) < 3:
            raise OSError(12, "secret-marker")
        return subprocess.Popen(command)

    with caplog.at_level("WARNING"):
        sup = WorkerSupervisor(SLEEPER, backoff_base_s=0.05, terminate_wait_s=5, popen=flaky_popen)
        sup.start()
        assert wait_for(lambda: sup.running)
        sup.stop()
    assert len(attempts) >= 3 and sup.delays[:2] == [0.05, 0.1]
    assert "secret-marker" not in caplog.text
    assert any(getattr(r, "error_type", None) == "OSError" for r in caplog.records)
