"""Tests with the real weights (plan 006, D16): run by eval-anon and by the CI job eval-anon.

They never skip: if the weights are missing they fail with the instruction to fetch them. The
model is loaded once per session, with every network connection blocked.
"""

from __future__ import annotations

import os
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from llw_anonymizer.ner import NerBackend

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MODEL_DIR = ROOT / ".cache" / "llw-models" / "current"
FETCH_HINT = (
    "pesi del modello assenti: eseguire "
    "'uv run --directory services/anonymizer python scripts/fetch_model.py "
    "--dest ../../.cache/llw-models/current'"
)


class NetworkBlocked(Exception):
    pass


def _blocked(*_: Any, **__: Any) -> None:
    raise NetworkBlocked()


@pytest.fixture(scope="session")
def model_dir() -> Path:
    directory = Path(os.environ.get("ANON_MODEL_DIR") or DEFAULT_MODEL_DIR)
    if not (directory / "model.safetensors").is_file():
        pytest.fail(FETCH_HINT)
    return directory


@pytest.fixture(scope="session")
def no_network() -> Iterator[None]:
    patcher = pytest.MonkeyPatch()
    patcher.setattr(socket.socket, "connect", _blocked)
    patcher.setattr(socket.socket, "connect_ex", _blocked)
    patcher.setattr(socket, "create_connection", _blocked)
    try:
        yield
    finally:
        patcher.undo()


@pytest.fixture(scope="session")
def backend(model_dir: Path, no_network: None) -> NerBackend:
    from llw_anonymizer.ner.hf_backend import load

    return load(model_dir, num_threads=int(os.environ.get("ANON_NUM_THREADS", "4")))
