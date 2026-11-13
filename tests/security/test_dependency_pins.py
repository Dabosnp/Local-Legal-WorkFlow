"""Static checks on the anonymizer dependencies (plan 006, step 6): PyTorch CPU only, pins, hashes.

Runs in the core environment and reads the files as text/TOML: torch is never imported here.
"""

from __future__ import annotations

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
