"""Supervision of the ingestion worker from the core ``lifespan`` (plan 008, step 13; D3, D19).

The worker is a child process (``python -m llw_core.rag.worker``) restarted with exponential
backoff when it dies; its death never touches the API (``/health`` and ``/ready`` do not depend
on it). The child inherits stdout and stderr: it logs through the JSON formatter only.
"""

import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence

_log = logging.getLogger("llw_core.rag.supervisor")


class WorkerSupervisor:
    def __init__(
        self,
        command: Sequence[str] | None = None,
        *,
        backoff_base_s: float = 1.0,
        backoff_max_s: float = 300.0,
        stable_after_s: float = 60.0,
        terminate_wait_s: float = 15.0,
        popen: Callable[..., "subprocess.Popen[bytes]"] = subprocess.Popen,
    ) -> None:
        self._command = list(command or [sys.executable, "-m", "llw_core.rag.worker"])
        self._base = backoff_base_s
        self._max = backoff_max_s
        self._stable = stable_after_s
        self._terminate_wait = terminate_wait_s
        self._popen = popen
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self.starts = 0
        self.delays: list[float] = []

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="rag-supervisor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=self._terminate_wait + 10)
        self._terminate()

    def _terminate(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()  # SIGTERM: the worker finishes the current step and exits
        try:
            proc.wait(timeout=self._terminate_wait)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)

    def _loop(self) -> None:
        delay = self._base
        while not self._stop.is_set():
            try:
                self._proc = self._popen(self._command)
            except OSError as exc:  # e.g. out of memory or descriptors: back off and retry
                delay = min(delay * 2 if self.delays else delay, self._max)
                self.delays.append(delay)
                _log.error(
                    "rag_worker", extra={"outcome": "start_failed",
                                         "error_type": type(exc).__name__}
                )  # fmt: skip
                self._stop.wait(delay)
                continue
            outcome = "restarted" if self.starts else "started"
            self.starts += 1
            _log.info("rag_worker", extra={"outcome": outcome})
            began = time.monotonic()
            while not self._stop.is_set() and self._proc.poll() is None:
                self._stop.wait(0.2)
            if self._stop.is_set():
                self._terminate()
                break
            delay = (
                self._base
                if time.monotonic() - began >= self._stable
                else min(delay * 2 if self.delays else delay, self._max)
            )
            self.delays.append(delay)
            _log.warning("rag_worker", extra={"outcome": "died", "count": self._proc.returncode})
            self._stop.wait(delay)
        _log.info("rag_worker", extra={"outcome": "stopped"})
