"""PDF and DOCX conversion with Docling (plan 008, step 8; D1, D2, D7, D11).

``convert_file`` runs in-process and is used inside the conversion child (``convert_child``);
``ConverterProcess`` runs it in a long-lived child with a timeout, so that a hostile or huge file
can be killed without taking the worker down (R4). Errors are catalogued codes only; paths, text
and exception messages are never logged (INV-5). Files are opened read-only by the libraries.
"""

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llw_core.rag.errors import DocError, DocProcessingError
from llw_core.rag.quiet_logs import silence_third_party
from llw_core.rag.settings import RagSettings

_log = logging.getLogger("llw_core.rag.convert")
TEXT_LABELS = frozenset({"text", "list_item", "paragraph", "caption", "footnote"})
HEADING_LABELS = frozenset({"title", "section_header"})


@dataclass(frozen=True)
class Block:
    kind: str  # "title" | "heading" | "paragraph" | "list_item" | "table"
    text: str
    page: int | None  # PDF page, 1-based
    section: str | None  # nearest preceding heading
    paragraph: int | None  # DOCX: progressive number of the body paragraph (D7)
    ref: str  # self_ref of the Docling item


@dataclass
class ParsedDocument:
    file_type: str
    pages: int | None
    blocks: list[Block]
    ocr: bool
    low_text: bool
    document_json: str  # DoclingDocument serialised: the chunker rebuilds the object


def _kind(label: str) -> str:
    if label == "title":
        return "title"
    if label == "section_header":
        return "heading"
    if label == "list_item":
        return "list_item"
    if label == "table":
        return "table"
    return "paragraph"


def blocks_from_document(document: Any, file_type: str) -> list[Block]:
    blocks: list[Block] = []
    section: str | None = None
    paragraph = 0
    for item, _level in document.iterate_items():
        label = str(getattr(item, "label", "")).split(".")[-1].lower()
        text = (getattr(item, "text", "") or "").strip()
        if label == "table":
            text = text or "[tabella]"
        if not text:
            continue
        prov = getattr(item, "prov", None) or []
        page = int(prov[0].page_no) if prov else None
        number: int | None = None
        if label in HEADING_LABELS:
            section = text
        elif file_type == "docx" and label in TEXT_LABELS:
            paragraph += 1
            number = paragraph
        blocks.append(
            Block(_kind(label), text, page, section, number, str(getattr(item, "self_ref", "")))
        )
    return blocks


_converters: dict[tuple[bool, bool, str], Any] = {}


def _build_converter(settings: RagSettings, ocr: bool) -> Any:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        artifacts_path=None,  # DOCLING_ARTIFACTS_PATH (offline, models in the image)
        do_ocr=ocr,
        do_table_structure=settings.table_structure,
    )
    if ocr:
        options.ocr_options = TesseractCliOcrOptions(lang=["ita"])
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def _converter(settings: RagSettings, ocr: bool) -> Any:
    key = (ocr, settings.table_structure, str(settings.max_pages))
    if key not in _converters:
        _converters[key] = _build_converter(settings, ocr)
    return _converters[key]


def _precheck_pdf(path: Path, settings: RagSettings) -> list[int]:
    """Open only the PDF structure: pages, encryption, corruption. Returns chars per page."""
    import pypdfium2 as pdfium
    from pypdfium2 import PdfiumError

    try:
        pdf = pdfium.PdfDocument(str(path))
    except PdfiumError as exc:
        raise DocProcessingError(
            DocError.ENCRYPTED if "assword" in str(exc) else DocError.CORRUPTED
        ) from None
    try:
        if len(pdf) > settings.max_pages:
            raise DocProcessingError(DocError.TOO_MANY_PAGES)
        counts: list[int] = []
        for index in range(len(pdf)):
            page = pdf[index]
            counts.append(int(page.get_textpage().count_chars()))
        return counts
    except PdfiumError:
        raise DocProcessingError(DocError.CORRUPTED) from None
    finally:
        pdf.close()


def convert_file(path: Path, settings: RagSettings, ocr_enabled: bool = True) -> ParsedDocument:
    """Convert one PDF or DOCX. Raises ``DocProcessingError`` with a catalogued code."""
    silence_third_party()
    suffix = path.suffix.lower()
    if path.stat().st_size > settings.max_file_mb * 1024 * 1024:
        raise DocProcessingError(DocError.TOO_LARGE)
    chars_per_page: list[int] = []
    if suffix == ".pdf":
        chars_per_page = _precheck_pdf(path, settings)
    elif suffix == ".docx":
        if not zipfile.is_zipfile(path):
            raise DocProcessingError(DocError.CORRUPTED)
    else:
        raise DocProcessingError(DocError.UNSUPPORTED)
    needs_ocr = suffix == ".pdf" and any(
        count < settings.low_text_chars_per_page for count in chars_per_page
    )
    use_ocr = ocr_enabled and needs_ocr
    try:
        converter = _converter(settings, use_ocr) if suffix == ".pdf" else _docx_converter()
        result = converter.convert(str(path), raises_on_error=False)
    except Exception:
        raise DocProcessingError(
            DocError.OCR_FAILED if use_ocr else DocError.CONVERSION_FAILED
        ) from None
    if str(result.status).split(".")[-1].upper() != "SUCCESS":
        raise DocProcessingError(DocError.OCR_FAILED if use_ocr else DocError.CONVERSION_FAILED)
    document = result.document
    file_type = suffix.lstrip(".")
    blocks = blocks_from_document(document, file_type)
    pages = len(chars_per_page) if suffix == ".pdf" else None
    total_chars = sum(len(b.text) for b in blocks if b.kind != "title")
    per_page = total_chars / pages if pages else total_chars
    return ParsedDocument(
        file_type=file_type,
        pages=pages,
        blocks=blocks,
        ocr=use_ocr,
        low_text=per_page < settings.low_text_chars_per_page,
        document_json=document.model_dump_json(),
    )


_docx: list[Any] = []


def _docx_converter() -> Any:
    if not _docx:
        from docling.document_converter import DocumentConverter

        _docx.append(DocumentConverter())
    return _docx[0]


# --- conversion child process ---------------------------------------------------------------


def _child_env() -> dict[str, str]:
    """Environment of the conversion child: it must import this package whatever the cwd is."""
    package_parent = str(Path(__file__).resolve().parents[2])
    existing = os.environ.get("PYTHONPATH")
    path = package_parent if not existing else package_parent + os.pathsep + existing
    return {**os.environ, "PYTHONPATH": path}


class ConverterProcess:
    """A long-lived child that converts documents; killed on timeout and restarted lazily."""

    def __init__(self, settings: RagSettings, ocr_enabled: bool = True) -> None:
        self._settings = settings
        self._ocr = ocr_enabled
        self._proc: subprocess.Popen[bytes] | None = None
        self._lines: queue.Queue[bytes | None] = queue.Queue()
        # Called every ``heartbeat_every_s`` while waiting for a conversion (worker liveness).
        self.heartbeat: Callable[[], None] | None = None
        self.heartbeat_every_s = 30.0

    def _start(self) -> subprocess.Popen[bytes]:
        env_args = ["--no-ocr"] if not self._ocr else []
        proc = subprocess.Popen(
            [sys.executable, "-m", "llw_core.rag.convert_child", *env_args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=_child_env(),
        )
        self._lines = queue.Queue()
        threading.Thread(target=self._pump, args=(proc, self._lines), daemon=True).start()
        self._proc = proc
        return proc

    @staticmethod
    def _pump(proc: subprocess.Popen[bytes], lines: "queue.Queue[bytes | None]") -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    def _wait_for_reply(self) -> bytes | None:
        deadline = time.monotonic() + self._settings.doc_timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.close()
                raise DocProcessingError(DocError.TIMEOUT)
            try:
                return self._lines.get(timeout=min(remaining, self.heartbeat_every_s))
            except queue.Empty:
                if self.heartbeat is not None:
                    try:
                        self.heartbeat()
                    except Exception as exc:  # best effort: liveness must not break conversion
                        _log.warning(
                            "rag_convert", extra={"outcome": "heartbeat_failed",
                                                  "error_type": type(exc).__name__}
                        )  # fmt: skip

    def convert(self, path: Path) -> ParsedDocument:
        proc = self._proc if self._proc and self._proc.poll() is None else self._start()
        assert proc.stdin is not None
        request = json.dumps({"path": str(path)}) + "\n"
        try:
            proc.stdin.write(request.encode("utf-8"))
            proc.stdin.flush()
        except OSError:
            self.close()
            raise DocProcessingError(DocError.CONVERSION_FAILED) from None
        try:
            line = self._wait_for_reply()
        except BaseException:
            # Never leave a reply pending: the next document would receive this one's answer.
            self.close()
            raise
        if line is None:
            self.close()
            raise DocProcessingError(DocError.CONVERSION_FAILED)
        reply = json.loads(line)
        if reply["status"] != "ok":
            raise DocProcessingError(DocError(reply["code"]))
        return ParsedDocument(
            file_type=reply["file_type"],
            pages=reply["pages"],
            blocks=[Block(**b) for b in reply["blocks"]],
            ocr=reply["ocr"],
            low_text=reply["low_text"],
            document_json=reply["document_json"],
        )
