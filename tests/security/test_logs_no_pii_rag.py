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
from collections.abc import Iterator
from pathlib import Path
from typing import Any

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
        if marker in logs:
            pytest.fail("marker in log")
        if marker in captured.out or marker in captured.err:
            pytest.fail("marker in stdout/stderr")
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
    if M_FOLDER in repr(doc) or M_FILE in repr(doc):
        pytest.fail("path in the repr of the record")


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
        if marker in out:
            pytest.fail("marker in the image output")


# --- retrieval and citations (plan 009, step 11; INV-5, D24) -------------------------------------


def _retrieval_client(tmp_path: Path) -> tuple[Any, dict[str, str]]:
    """App with a real index; markers in folder, file name and passage text."""
    import httpx
    from _cloud_harness import auth_for, settings_in
    from fakes import FakeOllama
    from fastapi.testclient import TestClient
    from llw_core.main import create_app
    from llw_core.rag.access import AllowAllFilter
    from llw_core.rag.chunking import Chunk
    from llw_core.rag.index import ChunkReader
    from llw_core.rag.retrieve import Retriever

    index_dir = tmp_path / "rag-index"
    spec = IndexSpec("bge-m3:567m", "sha256:" + "ab" * 32, 1024, "c1")
    state = StateDB(index_dir / "state.db", index_dir=index_dir)
    index = ChunkIndex.open(index_dir, state, spec)
    text = f"Il canone e di mille euro. {M_TEXT}"
    vector = [1.0] + [0.0] * 1023
    chunk = Chunk(
        chunk_id="c1", doc_id=1, ordinal=0, text=text, body=text, page_start=1, page_end=1,
        section=None, paragraph=None, paragraph_end=None, section_title="", token_count=8,
    )  # fmt: skip
    index.replace_document(
        doc_id=1, rel_path=f"{M_FOLDER}/Fascicolo/{M_FILE}.pdf", cliente=M_FOLDER,
        fascicolo="Fascicolo", file_type="pdf", ocr=False, chunks=[chunk], vectors=[vector],
    )  # fmt: skip
    index.ensure_fts_index()
    rag = RagSettings(index_dir=index_dir, embed_model_digest=spec.embed_digest)

    class Embedder:
        async def embed(self, question: str) -> list[float]:
            return vector

    reader = ChunkReader.open(index_dir, state, spec)
    retriever = Retriever(rag, reader, Embedder(), AllowAllFilter())

    def answer(request: httpx.Request) -> httpx.Response:
        content = "Il canone e di mille euro [S1] [S7]."
        if not json.loads(request.content)["stream"]:
            return httpx.Response(200, json={"message": {"content": content}, "done": True})
        lines = [
            {"message": {"content": content}, "done": False},
            {"message": {"content": ""}, "done": True},
        ]
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())

    settings = settings_in(tmp_path / "secrets")
    app = create_app(
        settings, FakeOllama(answer).factory, retrieval=retriever, start_rag_worker=False
    )
    return TestClient(app), {**auth_for(settings), "X-OpenWebUI-User-Id": "u-1"}


@pytest.mark.parametrize("stream", [False, True])
def test_retrieval_and_citations_leave_no_marker_in_logs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], stream: bool
) -> None:
    client, headers = _retrieval_client(tmp_path)
    marker_q, marker_f = "MARKERQUESTION", "MARKERFILTERVALUE"

    def ask(text: str) -> Any:
        body = {"model": "archivio-locale", "stream": stream,
                "messages": [{"role": "user", "content": text}]}  # fmt: skip
        return client.post("/v1/chat/completions", headers=headers, json=body)

    found = ask(f"[cliente={M_FOLDER}] {marker_q}")  # answered with sources
    nothing = ask(f"[cliente={marker_f}] {marker_q}")  # filter matching nothing: "not found"
    assert found.status_code == 200 and nothing.status_code == 200
    logs = capsys.readouterr().out
    for marker in (M_FOLDER, M_FILE, M_TEXT, marker_q, marker_f):
        if marker in logs:
            pytest.fail("marker in the retrieval logs")
    events = [json.loads(x) for x in logs.splitlines() if x.startswith("{")]
    chat = [e for e in events if e["event"] == "chat_completion"]
    assert [e["outcome"] for e in chat] == ["ok", "not_found"]  # positive control: both ran
    assert (chat[0]["citations_valid"], chat[0]["citations_removed"]) == (1, 1)
    fixed = {"ts", "level", "service", "event"}
    for event in events:
        assert set(event) <= fixed | set(ALLOWED_FIELDS), event
    for marker in (marker_q, marker_f):
        if marker in nothing.text:
            pytest.fail("question or filter echoed in the response")
