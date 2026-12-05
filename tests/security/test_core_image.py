"""Runtime checks of the core image (plan 008, step 7): OCR data, offline imports, ownership.

Marked ``docker``: they need the image (``llw-core:local``, or ``LLW_CORE_IMAGE``) but start
throw-away containers without any network, never the owner's stack.
"""

import os
import subprocess

import pytest

IMAGE = os.environ.get("LLW_CORE_IMAGE", "llw-core:local")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "run", "--rm", "--network", "none", IMAGE, *args],
        capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip


@pytest.mark.docker
def test_tesseract_has_italian() -> None:
    result = _run("tesseract", "--list-langs")
    assert result.returncode == 0
    assert "ita" in result.stdout.split()


@pytest.mark.docker
def test_docling_and_lancedb_import_without_network() -> None:
    result = _run("/app/.venv/bin/python", "-c", "import docling, lancedb, pyarrow")
    assert result.returncode == 0


@pytest.mark.docker
def test_user_is_not_root_and_models_are_read_only_root_files() -> None:
    uid = _run("id", "-u")
    assert uid.stdout.strip() == "10001"
    listing = _run("find", "/app/models", "-type", "f", "-not", "-user", "root")
    assert listing.stdout.strip() == ""
    probe = _run("sh", "-c", "touch /app/models/x")
    assert probe.returncode != 0
