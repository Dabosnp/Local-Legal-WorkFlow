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


@pytest.mark.docker
def test_ocr_reads_a_synthetic_scan_inside_the_image() -> None:
    """Tesseract (ita) through Docling on one scanned page of the synthetic corpus."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    corpus = root / ".cache" / "llw-rag-eval" / "corpus"
    manifest = json.loads((root / "eval/rag/corpus.manifest.json").read_text(encoding="utf-8"))
    gold = json.loads((root / "eval/rag/gold_questions.json").read_text(encoding="utf-8"))
    scans = {e["path"] for e in manifest["files"] if e["type"] == "pdf-scan"}
    exp = next(e for q in gold["questions"] for e in q["expected"] if e["path"] in scans)
    script = (
        "import json,sys\n"
        "from pathlib import Path\n"
        "from llw_core.rag.convert import convert_file\n"
        "from llw_core.rag.settings import RagSettings\n"
        "p=convert_file(Path('/archive')/sys.argv[1], RagSettings())\n"
        "print(json.dumps({'ocr':p.ocr,'low':p.low_text,'pages':p.pages,"
        "'text':' '.join(b.text for b in p.blocks if b.page==int(sys.argv[2]))}))\n"
    )
    result = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
         "--user", "10001:10001", "-v", f"{corpus}:/archive:ro", IMAGE,
         "/app/.venv/bin/python", "-c", script, exp["path"], str(exp["page"])],
        capture_output=True, text=True, timeout=900, check=False,
    )  # fmt: skip
    assert result.returncode == 0
    reply = json.loads(result.stdout.strip().splitlines()[-1])
    assert reply["ocr"] is True and reply["low"] is False
    words = set(exp["snippet"].lower().split())
    found = set(reply["text"].lower().split())
    assert len(words & found) / len(words) >= 0.7
