"""INV-5 for the RAG ingestion (plan 008, step 15): no folder name, file name or content in logs.

Real Docling conversion and chunking (OCR off on the host, see the docker variant below), a fake
embedding client, the real LanceDB index. Markers sit in the client folder name, in the file name,
in the text of a PDF and of a DOCX, and in a file that fails on purpose.
"""

import importlib.util
import io
import json
import logging
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from llw_core.logging_json import ALLOWED_FIELDS, JsonFormatter
from llw_core.rag.chunking import DocChunker
from llw_core.rag.convert import ConverterProcess
from llw_core.rag.index import ChunkIndex, IndexSpec
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import StateDB
from llw_core.rag.worker import Worker

ROOT = Path(__file__).resolve().parents[2]
CACHE_MODELS = ROOT / ".cache" / "llw-docling-models"
M_FOLDER, M_FILE, M_TEXT, M_DOCX, M_BAD = (
    "MARKERCLIENTEFOLDER", "MARKERFILENAME", "MARKERPDFCONTENT", "MARKERDOCXCONTENT", "MARKERBADFILE",
)  # fmt: skip
MARKERS = (M_FOLDER, M_FILE, M_TEXT, M_DOCX, M_BAD)


class FakeEmbedder:
    def check_model(self) -> str:
        return "ok"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 1024 for _ in texts]


def _build_archive(root: Path) -> None:
    from docx import Document
    from reportlab.pdfgen import canvas

    folder = root / M_FOLDER / "Fascicolo"
    folder.mkdir(parents=True)
    pdf = canvas.Canvas(str(folder / f"{M_FILE}.pdf"))
    for i, line in enumerate(
        [f"Contratto di locazione tra le parti, riferimento {M_TEXT}.",
         "Il canone mensile e stabilito in euro mille, da versare entro il cinque."]
    ):  # fmt: skip
        pdf.drawString(72, 760 - 20 * i, line)
    pdf.save()
    doc = Document()
    doc.add_heading("Verbale", level=1)
    doc.add_paragraph(f"Le parti convengono quanto segue {M_DOCX}.")
    doc.save(str(folder / f"{M_FILE}.docx"))
    (folder / f"{M_BAD}.pdf").write_bytes(b"%PDF-1.4 not really a pdf " + M_BAD.encode())


def _worker(tmp_path: Path) -> tuple[Worker, ConverterProcess, StateDB]:
    archive = tmp_path / "archive"
    _build_archive(archive)
    settings = RagSettings(
        archive_root=archive, index_dir=tmp_path / "idx", stability_window_s=0,
        embed_model_digest="sha256:" + "ab" * 32, doc_timeout_s=300,
    )  # fmt: skip
    old = os.stat(archive).st_mtime - 3600
    for path in archive.rglob("*"):
        os.utime(path, (old, old))
    state = StateDB(tmp_path / "idx" / "state.db", index_dir=tmp_path / "idx")
    chunker = DocChunker(CACHE_MODELS / "BAAI--bge-m3", max_tokens=settings.chunk_max_tokens)
    spec = IndexSpec(settings.embed_model, settings.embed_model_digest, 1024, chunker.version)
    index = ChunkIndex.open(tmp_path / "idx", state, spec, archive)
    converter = ConverterProcess(settings, ocr_enabled=False)
    return Worker(settings, state, converter, chunker, FakeEmbedder(), index), converter, state


@pytest.fixture(scope="module")
def docling_models() -> Iterator[Path]:
    """Docling models from docling.lock.json (verified download, cached under .cache)."""
    script = ROOT / "services" / "core" / "scripts" / "fetch_docling_models.py"
    spec = importlib.util.spec_from_file_location("fetch_docling_models", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--dest", str(CACHE_MODELS)]) == 0
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DOCLING_ARTIFACTS_PATH", str(CACHE_MODELS))
        patch.setenv("HF_HUB_OFFLINE", "1")
        patch.setenv("TRANSFORMERS_OFFLINE", "1")
        yield CACHE_MODELS


def test_worker_logs_contain_no_folder_file_or_content(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    docling_models: Path,
) -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    root = logging.getLogger()
    previous = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    worker, converter, state = _worker(tmp_path)
    try:
        worker.run_once()
    finally:
        converter.close()
        root.removeHandler(handler)
        root.setLevel(previous)
    captured = capsys.readouterr()
    logs = stream.getvalue()
    for marker in MARKERS:
        assert marker not in logs, "marker in log"
        assert marker not in captured.out and marker not in captured.err, "marker in stdout/stderr"
    # positive control: the work really happened and the events carry the allowed fields only
    docs = {d.rel_path: d for d in state.all_documents()}
    assert sum(d.state == "indexed" for d in docs.values()) == 2
    assert sum(d.state == "failed" for d in docs.values()) == 1
    events = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
    names = {e["event"] for e in events}
    assert {"rag_scan", "rag_doc"} <= names
    fixed = {"ts", "level", "service", "event"}
    for event in events:
        assert set(event) <= fixed | set(ALLOWED_FIELDS), event
    doc_events = [e for e in events if e["event"] == "rag_doc"]
    assert sorted(e["outcome"] for e in doc_events) == ["failed", "indexed", "indexed"]
    assert all("doc_id" in e and "duration_ms" in e for e in doc_events)


def test_state_repr_hides_paths(tmp_path: Path) -> None:
    state = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    doc = state.add_document(
        rel_path=f"{M_FOLDER}/x/{M_FILE}.pdf", cliente=M_FOLDER, fascicolo="x", size=1,
        mtime_ns=1, sha256="0" * 64, file_type="pdf",
    )  # fmt: skip
    assert M_FOLDER not in repr(doc) and M_FILE not in repr(doc)


def _docker_available() -> bool:
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def test_ocr_content_never_reaches_the_logs_in_the_image(tmp_path: Path) -> None:
    """Scan with the marker inside the page image, converted with the image's Tesseract."""
    if not _docker_available():
        pytest.skip("docker not available")
    image = os.environ.get("LLW_CORE_IMAGE", "llw-core:local")
    probe = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "tesseract", image, "--version"],
        capture_output=True, timeout=120,
    )  # fmt: skip
    if probe.returncode != 0:
        pytest.skip("core image without Tesseract (rebuild llw-core)")
    sys.path.insert(0, str(ROOT / "eval" / "rag"))  # llw_eval_rag lives outside the package
    from llw_eval_rag.generator import build_corpus  # noqa: F401
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    img = Image.new("L", (1654, 2339), 255)
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=60)
    draw.text((120, 200), "CONTRATTO DI LOCAZIONE", fill=0, font=font)
    draw.text((120, 320), "MARKEROCRCONTENT", fill=0, font=font)
    work = tmp_path / "work"
    (work / "MARKERCLIENTEFOLDER" / "F").mkdir(parents=True)
    png = work / "p.png"
    img.save(png)
    pdf = canvas.Canvas(str(work / "MARKERCLIENTEFOLDER" / "F" / "MARKERFILENAME.pdf"), pagesize=A4)
    pdf.drawImage(str(png), 0, 0, width=A4[0], height=A4[1])
    pdf.save()
    png.unlink()
    script = (
        "import logging,sys,json\n"
        "from llw_core.logging_json import configure_logging\n"
        "from llw_core.rag.convert import convert_file\n"
        "from llw_core.rag.settings import RagSettings\n"
        "from pathlib import Path\n"
        "configure_logging()\n"
        "s=RagSettings()\n"
        "p=convert_file(Path('/work/MARKERCLIENTEFOLDER/F/MARKERFILENAME.pdf'),s,ocr_enabled=True)\n"
        "found=any('MARKEROCR' in b.text.upper().replace(' ','') for b in p.blocks)\n"
        "logging.getLogger('llw_core').info('ocr_done',extra={'count':len(p.blocks),'outcome':'ok' if found else 'ocr_marker_missing'})\n"
    )  # fmt: skip
    run = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
         "-v", f"{work}:/work:ro", "--entrypoint", "/app/.venv/bin/python", image, "-c", script],
        capture_output=True, timeout=600,
    )  # fmt: skip
    out = (run.stdout + run.stderr).decode("utf-8", "replace")
    assert run.returncode == 0, "conversion in the image failed"
    assert '"outcome": "ok"' in out, "positive control: the marker was not read by OCR"
    for marker in (*MARKERS, "MARKEROCRCONTENT"):
        assert marker not in out
