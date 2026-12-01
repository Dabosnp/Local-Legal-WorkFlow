"""The anonymizer image with the NER model (plan 006, step 13; INV-2, INV-6, R3).

Runtime tests (marker ``docker``, stack running): offline variables, weights verified against
the lock, no pickle or code among the weights, weights not writable by the service user,
readiness reached, PyTorch without CUDA. Output of the commands holds names and counts only.
"""

from __future__ import annotations

import json

import pytest
from _compose import containers, docker

ALLOWED = (".safetensors", ".json", ".txt", ".model")
PY = "/app/.venv/bin/python"


def _anonymizer() -> str:
    found = containers()
    if "anonymizer" not in found:
        pytest.fail("container anonymizer non in esecuzione")
    return found["anonymizer"]


def _exec(*args: str) -> tuple[int, str]:
    result = docker("exec", _anonymizer(), *args, timeout=300)
    return result.returncode, (result.stdout + result.stderr).decode("utf-8", errors="replace")


def _last(out: str) -> str:
    lines = out.strip().splitlines()
    return lines[-1].strip() if lines else ""


@pytest.mark.docker
def test_offline_variables_are_set() -> None:
    code, out = _exec(PY, "-c", "import json, os; print(json.dumps(dict(os.environ)))")
    assert code == 0
    env = json.loads(_last(out))
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY"):
        assert env.get(name) == "1", name
    assert env.get("ANON_MODEL_DIR") == "/app/model"


@pytest.mark.docker
def test_weights_match_the_lock() -> None:
    code, _ = _exec(PY, "/app/scripts/fetch_model.py", "--verify-only", "--dest", "/app/model")
    assert code == 0


@pytest.mark.docker
def test_no_forbidden_file_among_the_weights() -> None:
    code, out = _exec(PY, "-c", "import json, os; print(json.dumps(os.listdir('/app/model')))")
    assert code == 0
    names = json.loads(_last(out))
    assert names, "nessun file nella cartella del modello"
    for name in names:
        if not str(name).endswith(ALLOWED):
            pytest.fail(f"file non ammesso tra i pesi: {name}")


@pytest.mark.docker
def test_weights_are_read_only_for_the_service_user() -> None:
    code, out = _exec("id", "-u")
    assert code == 0 and _last(out) == "10001"
    probe = (
        "import os; print(os.access('/app/model', os.W_OK), "
        "os.access('/app/model/config.json', os.W_OK))"
    )
    code, out = _exec(PY, "-c", probe)
    assert code == 0 and _last(out) == "False False"


@pytest.mark.docker
def test_ready_and_cpu_only() -> None:
    health = (
        "import urllib.request; "
        "print(urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5).status)"
    )
    code, out = _exec(PY, "-c", health)
    assert code == 0 and _last(out) == "200"
    code, out = _exec(PY, "-c", "import torch; print(torch.version.cuda)")
    assert code == 0 and _last(out) == "None"
