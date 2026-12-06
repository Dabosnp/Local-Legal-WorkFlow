"""Docling conversion (plan 008, step 8): provenance, limits, timeout, offline, quiet logs.

OCR itself needs the Tesseract binary of the image: those checks are in
``tests/security/test_core_image.py`` and ``eval-rag`` (docker). Here ``ocr_enabled=False``.
"""

import hashlib
import json
import logging
import queue
import socket
import tempfile
import threading
from pathlib import Path
from typing import Any

import pytest
from llw_eval_rag.metrics import normalize

from llw_core.rag.convert import ConverterProcess, ParsedDocument, convert_file
from llw_core.rag.errors import DocError, DocProcessingError
from llw_core.rag.quiet_logs import NOISY_LOGGERS, silence_third_party
from llw_core.rag.settings import RagSettings

REPO = Path(__file__).resolve().parents[3]
MANIFEST: dict[str, Any] = json.loads(
    (REPO / "eval/rag/corpus.manifest.json").read_text(encoding="utf-8")
)
GOLD: dict[str, Any] = json.loads(
    (REPO / "eval/rag/gold_questions.json").read_text(encoding="utf-8")
)
BY_PATH = {e["path"]: e for e in MANIFEST["files"]}


@pytest.fixture
def settings() -> RagSettings:
    return RagSettings()


def convert(corpus: Path, rel: str, settings: RagSettings) -> ParsedDocument:
    return convert_file(corpus / rel, settings, ocr_enabled=False)


def expectations(file_type: str) -> list[dict[str, Any]]:
    return [
        e
        for q in GOLD["questions"]
        for e in q["expected"]
        if BY_PATH[e["path"]]["type"] == file_type
    ]


def test_pdf_text_pages_and_snippets(
    rag_corpus: Path, docling_models: Path, settings: RagSettings
) -> None:
    checked = 0
    cache: dict[str, ParsedDocument] = {}
    for exp in expectations("pdf-text")[:6]:
        parsed = cache.setdefault(exp["path"], convert(rag_corpus, exp["path"], settings))
        assert parsed.pages == BY_PATH[exp["path"]]["pages"]
        on_page = " ".join(b.text for b in parsed.blocks if b.page == exp["page"])
        assert normalize(exp["snippet"]) in normalize(on_page)
        assert parsed.file_type == "pdf" and not parsed.ocr
        assert all(b.page is not None and b.page >= 1 for b in parsed.blocks)
        checked += 1
    assert checked == 6


def test_docx_has_section_and_progressive_paragraph(
    rag_corpus: Path, docling_models: Path, settings: RagSettings
) -> None:
    exps = expectations("docx")[:4]
    assert exps
    for exp in exps:
        parsed = convert(rag_corpus, exp["path"], settings)
        assert parsed.pages is None and parsed.file_type == "docx"
        hit = [b for b in parsed.blocks if b.paragraph == exp["paragraph"]]
        assert len(hit) == 1
        assert hit[0].page is None and hit[0].section == exp["section"]
        assert normalize(exp["snippet"]) in normalize(hit[0].text)


def test_scanned_pdf_without_ocr_has_little_text_and_needs_ocr(
    rag_corpus: Path, docling_models: Path, settings: RagSettings
) -> None:
    rel = next(
        e["path"] for e in MANIFEST["files"] if e["type"] == "pdf-scan" and not e["low_text"]
    )
    parsed = convert(rag_corpus, rel, settings)
    assert parsed.pages == BY_PATH[rel]["pages"]
    assert parsed.low_text is True and parsed.ocr is False


def test_limits_do_not_convert(
    rag_corpus: Path, docling_models: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big = tmp_path / "big.pdf"
    big.write_bytes(b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10))
    with pytest.raises(DocProcessingError) as exc:
        convert_file(big, RagSettings(max_file_mb=1), ocr_enabled=False)
    assert exc.value.code is DocError.TOO_LARGE
    text_pdf = next(e["path"] for e in MANIFEST["files"] if e["type"] == "pdf-text")
    with pytest.raises(DocProcessingError) as exc2:
        convert_file(rag_corpus / text_pdf, RagSettings(max_pages=1), ocr_enabled=False)
    assert exc2.value.code is DocError.TOO_MANY_PAGES


@pytest.mark.parametrize(
    ("kind", "code"),
    [("pdf-encrypted", DocError.ENCRYPTED), ("pdf-corrupt", DocError.CORRUPTED)],
)
def test_encrypted_and_corrupted_pdf(
    rag_corpus: Path, docling_models: Path, settings: RagSettings, kind: str, code: DocError
) -> None:
    rel = next(e["path"] for e in MANIFEST["files"] if e["type"] == kind)
    with pytest.raises(DocProcessingError) as exc:
        convert(rag_corpus, rel, settings)
    assert exc.value.code is code


def test_corrupted_docx_and_unsupported(
    docling_models: Path, tmp_path: Path, settings: RagSettings
) -> None:
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(DocProcessingError) as exc:
        convert_file(bad, settings, ocr_enabled=False)
    assert exc.value.code is DocError.CORRUPTED
    old = tmp_path / "old.doc"
    old.write_bytes(b"x")
    with pytest.raises(DocProcessingError) as exc2:
        convert_file(old, settings, ocr_enabled=False)
    assert exc2.value.code is DocError.UNSUPPORTED


def test_conversion_works_with_sockets_blocked(
    rag_corpus: Path, docling_models: Path, settings: RagSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError("network blocked by test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    rel = next(e["path"] for e in MANIFEST["files"] if e["type"] == "docx")
    assert convert(rag_corpus, rel, settings).blocks
    rel_pdf = next(e["path"] for e in MANIFEST["files"] if e["type"] == "pdf-text")
    assert convert(rag_corpus, rel_pdf, settings).blocks


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        digest.update(
            f"{path.relative_to(root)}:{path.stat().st_size}:{path.stat().st_mtime_ns}".encode()
        )
    return digest.hexdigest()


def test_nothing_is_written_to_the_archive_or_cwd(
    rag_corpus: Path, docling_models: Path, settings: RagSettings, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    before_archive = _tree_digest(rag_corpus)
    here = Path.cwd()
    before_cwd = sorted(p.name for p in here.iterdir())
    rel = next(e["path"] for e in MANIFEST["files"] if e["type"] == "pdf-text")
    convert(rag_corpus, rel, settings)
    assert _tree_digest(rag_corpus) == before_archive
    assert sorted(p.name for p in here.iterdir()) == before_cwd


def test_third_party_loggers_are_silenced() -> None:
    silence_third_party()
    for name in NOISY_LOGGERS:
        logger = logging.getLogger(name)
        assert logger.level >= logging.CRITICAL and logger.propagate is False


def test_failure_leaves_no_marker_in_logs_or_output(
    rag_corpus: Path, docling_models: Path, settings: RagSettings, tmp_path: Path,
    caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    marker = "MARKER-PII-7c1d9e"
    bad = tmp_path / f"{marker}.pdf"
    bad.write_bytes(b"%PDF-1.4\n" + marker.encode() + b"\ngarbage trailer\n")
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(DocProcessingError):
            convert_file(bad, settings, ocr_enabled=False)
        proc = ConverterProcess(settings, ocr_enabled=False)
        try:
            with pytest.raises(DocProcessingError):
                proc.convert(bad)
        finally:
            proc.close()
    out, err = capfd.readouterr()
    everything = out + err + " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    if marker in everything:
        pytest.fail("marker leaked into logs or output")


def test_child_process_converts_and_timeout_kills_it(
    rag_corpus: Path, docling_models: Path, settings: RagSettings
) -> None:
    rel = next(e["path"] for e in MANIFEST["files"] if e["type"] == "pdf-text")
    proc = ConverterProcess(RagSettings(doc_timeout_s=1), ocr_enabled=False)
    try:
        with pytest.raises(DocProcessingError) as exc:
            proc.convert(rag_corpus / rel)  # model loading alone takes longer than 1 s
        assert exc.value.code is DocError.TIMEOUT
        assert proc._proc is None  # killed; the next call starts a fresh child
    finally:
        proc.close()
    healthy = ConverterProcess(settings, ocr_enabled=False)
    try:
        parsed = healthy.convert(rag_corpus / rel)
        assert parsed.pages == BY_PATH[rel]["pages"] and parsed.blocks
    finally:
        healthy.close()


def test_waiting_for_a_conversion_beats_the_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeStdin:
        def write(self, data: bytes) -> None: ...

        def flush(self) -> None: ...

    class FakeProc:
        stdin = FakeStdin()

        def poll(self) -> None:
            return None

    proc = ConverterProcess(RagSettings(doc_timeout_s=5), ocr_enabled=False)
    proc._proc = FakeProc()  # type: ignore[assignment]
    proc.heartbeat_every_s = 0.05
    beats: list[int] = []
    proc.heartbeat = lambda: beats.append(1)
    reply = {
        "status": "ok", "file_type": "pdf", "pages": 1, "blocks": [], "ocr": False,
        "low_text": False, "document_json": "{}",
    }  # fmt: skip
    timer = threading.Timer(0.4, lambda: proc._lines.put(json.dumps(reply).encode()))
    timer.start()
    parsed = proc.convert(Path("x.pdf"))
    assert parsed.pages == 1 and len(beats) >= 3


def test_conversion_timeout_still_applies_with_a_heartbeat() -> None:
    class FakeStdin:
        def write(self, data: bytes) -> None: ...

        def flush(self) -> None: ...

    class FakeProc:
        stdin = FakeStdin()

        def poll(self) -> None:
            return None

        def kill(self) -> None: ...

        def wait(self, timeout: float) -> None: ...

    proc = ConverterProcess(RagSettings(doc_timeout_s=1), ocr_enabled=False)
    proc._proc = FakeProc()  # type: ignore[assignment]
    proc.heartbeat_every_s = 0.2
    with pytest.raises(DocProcessingError) as exc:
        proc.convert(Path("x.pdf"))
    assert exc.value.code is DocError.TIMEOUT


def _fake_proc() -> Any:
    class FakeStdin:
        def write(self, data: bytes) -> None: ...

        def flush(self) -> None: ...

    class FakeProc:
        stdin = FakeStdin()
        killed = False

        def poll(self) -> int | None:
            return 1 if self.killed else None

        def kill(self) -> None:
            self.killed = True

        def wait(self, timeout: float) -> None: ...

    return FakeProc()


def _ok_reply(pages: int) -> bytes:
    reply = {
        "status": "ok", "file_type": "pdf", "pages": pages, "blocks": [], "ocr": False,
        "low_text": False, "document_json": "{}",
    }  # fmt: skip
    return json.dumps(reply).encode()


def test_a_failing_heartbeat_does_not_interrupt_the_conversion() -> None:
    proc = ConverterProcess(RagSettings(doc_timeout_s=5), ocr_enabled=False)
    proc._proc = _fake_proc()
    proc.heartbeat_every_s = 0.05

    def broken_beat() -> None:
        raise RuntimeError("sqlite is locked")

    proc.heartbeat = broken_beat
    timer = threading.Timer(0.3, lambda: proc._lines.put(_ok_reply(1)))
    timer.start()
    assert proc.convert(Path("x.pdf")).pages == 1


def test_an_exception_while_waiting_closes_the_child_and_never_leaks_the_reply() -> None:
    first = _fake_proc()
    proc = ConverterProcess(RagSettings(doc_timeout_s=5), ocr_enabled=False)
    proc._proc = first
    real_wait = proc._wait_for_reply

    def interrupted() -> bytes | None:
        raise KeyboardInterrupt

    proc._wait_for_reply = interrupted  # type: ignore[method-assign]
    with pytest.raises(KeyboardInterrupt):
        proc.convert(Path("a.pdf"))
    assert first.killed and proc._proc is None  # child closed: no pending reply can survive
    # A late reply for A sits in the old queue; the next convert(B) starts a fresh child and queue.
    proc._lines.put(_ok_reply(111))
    proc._wait_for_reply = real_wait  # type: ignore[method-assign]
    started: list[Any] = []

    def fake_start() -> Any:
        child = _fake_proc()
        proc._lines = queue.Queue()
        proc._proc = child
        started.append(child)
        threading.Timer(0.1, lambda: proc._lines.put(_ok_reply(222))).start()
        return child

    proc._start = fake_start  # type: ignore[method-assign]
    assert proc.convert(Path("b.pdf")).pages == 222 and started
