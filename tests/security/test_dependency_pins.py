"""Static checks on the anonymizer dependencies (plan 006, step 6): PyTorch CPU only, pins, hashes.

Runs in the core environment and reads the files as text/TOML: torch is never imported here.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ANON = ROOT / "services" / "anonymizer"
CPU_INDEX = "https://download.pytorch.org/whl/cpu"
WHEEL_HOSTS = (CPU_INDEX + "/", "https://download-r2.pytorch.org/whl/cpu/")
FORBIDDEN_PREFIXES = ("nvidia-", "triton", "cuda")


def _lock() -> dict[str, Any]:
    return tomllib.loads((ANON / "uv.lock").read_text(encoding="utf-8"))


def _pyproject() -> dict[str, Any]:
    return tomllib.loads((ANON / "pyproject.toml").read_text(encoding="utf-8"))


def test_torch_comes_only_from_the_cpu_index() -> None:
    torches = [p for p in _lock()["package"] if p["name"] == "torch"]
    assert torches, "torch assente da uv.lock"
    for package in torches:
        assert package["source"].get("registry") == CPU_INDEX
        for wheel in package.get("wheels", []):
            # The CPU index serves its files from the PyTorch CDN (download-r2.pytorch.org).
            if not wheel["url"].startswith(WHEEL_HOSTS):
                pytest.fail("wheel di torch fuori dall'indice CPU")
            if "+cu" in wheel["url"] or "%2Bcu" in wheel["url"]:
                pytest.fail("wheel CUDA di torch")


def test_no_cuda_packages_in_the_lock() -> None:
    for package in _lock()["package"]:
        name = package["name"].lower()
        if name.startswith(FORBIDDEN_PREFIXES):
            pytest.fail(f"pacchetto GPU nel lock: {name}")


def test_every_locked_package_has_a_hash() -> None:
    for package in _lock()["package"]:
        source = package.get("source", {})
        if source.get("virtual") or source.get("editable"):
            continue
        artifacts = list(package.get("wheels", []))
        if "sdist" in package:
            artifacts.append(package["sdist"])
        assert artifacts, f"nessun artefatto: {package['name']}"
        for artifact in artifacts:
            if not str(artifact.get("hash", "")).startswith("sha256:"):
                pytest.fail(f"hash mancante: {package['name']}")


def test_torch_and_transformers_are_pinned_exactly() -> None:
    project = _pyproject()
    deps = project["project"]["dependencies"]
    for name in ("torch", "transformers"):
        pinned = [d for d in deps if d.split("==")[0].strip() == name]
        assert len(pinned) == 1 and "==" in pinned[0], f"{name} non fissato"
    assert project["tool"]["uv"]["sources"]["torch"] == {"index": "pytorch-cpu"}
    indexes = {i["name"]: i for i in project["tool"]["uv"]["index"]}
    assert indexes["pytorch-cpu"]["url"] == CPU_INDEX
    assert indexes["pytorch-cpu"]["explicit"] is True


ALLOWED_WEIGHT_SUFFIXES = (".safetensors", ".json", ".txt", ".model")


def test_model_lock_pins_revision_and_hashes() -> None:
    lock = json.loads((ANON / "model.lock.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{40}", lock["revision"]), "revisione non fissata"
    assert lock["files"], "nessun file nel lock dei pesi"
    for item in lock["files"]:
        assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"]), "sha256 non valido"
        assert item["path"].endswith(ALLOWED_WEIGHT_SUFFIXES), "estensione non ammessa"
        assert ".." not in item["path"] and not item["path"].startswith("/")
        assert int(item["size"]) > 0


def test_dockerfile_fetches_weights_from_the_lock_at_build_time() -> None:
    dockerfile = (ANON / "Dockerfile").read_text(encoding="utf-8")
    assert "model.lock.json" in dockerfile
    assert "fetch_model.py --dest /model" in dockerfile
    assert "latest" not in dockerfile.lower()
    for variable in ("HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1", "HF_HUB_DISABLE_TELEMETRY=1"):
        assert variable in dockerfile, variable
