"""Deterministic rendering of the synthetic documents: text PDF, scanned PDF, DOCX.

Determinism: ReportLab with ``invariant=1`` (fixed dates and document id), DOCX re-zipped with
fixed timestamps, scan noise from a seeded NumPy generator.
"""

from __future__ import annotations

import datetime as dt
import io
import random
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape

import numpy as np
import pypdfium2 as pdfium  # type: ignore[import-untyped]
from docx import Document  # type: ignore[import-untyped]
from PIL import Image
from reportlab.lib import colors  # type: ignore[import-untyped]
from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
from reportlab.lib.pdfencrypt import StandardEncryption  # type: ignore[import-untyped]
from reportlab.lib.styles import ParagraphStyle  # type: ignore[import-untyped]
from reportlab.lib.units import cm  # type: ignore[import-untyped]
from reportlab.lib.utils import ImageReader  # type: ignore[import-untyped]
from reportlab.pdfgen import canvas as rl_canvas  # type: ignore[import-untyped]
from reportlab.platypus import (  # type: ignore[import-untyped]
    CondPageBreak,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from llw_eval_rag.templates import DocContent

HEADER_TEXT = "Studio Legale Esempio - documento riservato"
FIXED_DATE = dt.datetime(2026, 1, 1, 0, 0, 0)
SCAN_DPI = 200


@dataclass
class RenderedPdf:
    data: bytes
    pages: int
    fact_pages: dict[str, int]
    page_texts: list[str]


@dataclass
class RenderedDocx:
    data: bytes
    # fact id -> (section title, paragraph number counted over the body paragraphs)
    fact_positions: dict[str, tuple[str, int]]
    # (section title, paragraph number, text) of every body paragraph
    paragraphs: list[tuple[str, int, str]]


class _Doc(SimpleDocTemplate):  # type: ignore[misc]
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.fact_pages: dict[str, int] = {}

    def afterFlowable(self, flowable: object) -> None:
        fact = getattr(flowable, "_llw_fact", "")
        if fact:
            self.fact_pages[fact] = self.page


def _page_decor(canv: rl_canvas.Canvas, doc: _Doc) -> None:
    canv.saveState()
    canv.setFont("Helvetica", 8)
    canv.drawString(2 * cm, A4[1] - 1.2 * cm, HEADER_TEXT)
    canv.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Pagina {doc.page}")
    canv.restoreState()


def render_pdf(
    content: DocContent, encrypt: bool = False, short: bool = False
) -> RenderedPdf:
    """Render a text PDF. ``short`` keeps only the first lines (used for the low-text scans)."""
    buffer = io.BytesIO()
    kwargs: dict[str, object] = {}
    if encrypt:
        kwargs["encrypt"] = StandardEncryption("userpw-sintetica", canPrint=0)
    doc = _Doc(
        buffer, pagesize=A4, invariant=1, title=content.title,
        author="Generatore sintetico", leftMargin=2 * cm, rightMargin=2 * cm,
        topMargin=2 * cm, bottomMargin=2 * cm, **kwargs,
    )  # fmt: skip
    body = ParagraphStyle(
        "body", fontName="Helvetica", fontSize=10.5, leading=14, spaceAfter=7
    )
    head = ParagraphStyle(
        "head", fontName="Helvetica-Bold", fontSize=12, leading=16, spaceBefore=8, spaceAfter=6,
    )  # fmt: skip
    title = ParagraphStyle(
        "title", fontName="Helvetica-Bold", fontSize=15, leading=19, spaceAfter=10
    )
    story: list[object] = [Paragraph(escape(content.title), title)]
    blocks = content.blocks[:2] if short else content.blocks
    for block in blocks:
        if block.kind == "heading":
            story.extend([CondPageBreak(3 * cm), Paragraph(escape(block.text), head)])
        elif block.kind == "table":
            table = Table([list(row) for row in block.rows], hAlign="LEFT")
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, -1), 10),
                    ]
                )
            )
            story.extend([table, Spacer(1, 8)])
        else:
            paragraph = Paragraph(escape(block.text), body)
            paragraph._llw_fact = block.fact  # type: ignore[attr-defined]
            wrapper = KeepTogether([paragraph])  # a paragraph never crosses a page
            wrapper._llw_fact = block.fact  # type: ignore[attr-defined]
            story.append(wrapper)
    doc.build(story, onFirstPage=_page_decor, onLaterPages=_page_decor)
    data = buffer.getvalue()
    texts: list[str] = []
    if not encrypt:
        texts = [p.get_textpage().get_text_range() for p in pdfium.PdfDocument(data)]
    return RenderedPdf(data, len(texts), dict(doc.fact_pages), texts)


def render_scan(content: DocContent, seed: str, low_text: bool = False) -> RenderedPdf:
    """Rasterise the text PDF (200 dpi), rotate slightly, add noise, re-embed as images."""
    text_pdf = render_pdf(content, short=low_text)
    rng = random.Random(seed)
    np_rng = np.random.RandomState(rng.randrange(2**31))
    pdf = pdfium.PdfDocument(text_pdf.data)
    buffer = io.BytesIO()
    canv = rl_canvas.Canvas(buffer, pagesize=A4, invariant=1)
    for index in range(len(pdf)):
        image = pdf[index].render(scale=SCAN_DPI / 72).to_pil().convert("L")
        if low_text:
            image = Image.new("L", image.size, 255)
        angle = rng.uniform(-1.2, 1.2)
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
        array = np.asarray(image, dtype=np.float32)
        array = array + np_rng.normal(0.0, 7.0, array.shape)
        noisy = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), mode="L")
        jpeg = io.BytesIO()
        noisy.save(jpeg, format="JPEG", quality=70)
        jpeg.seek(0)
        canv.drawImage(ImageReader(jpeg), 0, 0, width=A4[0], height=A4[1])
        canv.showPage()
    canv.save()
    return RenderedPdf(
        buffer.getvalue(), len(pdf), dict(text_pdf.fact_pages), text_pdf.page_texts
    )


def _fixed_zip(data: bytes) -> bytes:
    """Rewrite a ZIP with sorted entries and a fixed timestamp (python-docx stamps the time)."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as src,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst,
    ):
        for name in sorted(src.namelist()):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            dst.writestr(info, src.read(name))
    return out.getvalue()


def render_docx(content: DocContent) -> RenderedDocx:
    document = Document()
    props = document.core_properties
    props.author = "Generatore sintetico"
    props.last_modified_by = "Generatore sintetico"
    props.title = content.title
    props.created = FIXED_DATE
    props.modified = FIXED_DATE
    props.revision = 1
    document.sections[0].header.paragraphs[0].text = HEADER_TEXT
    document.add_heading(content.title, level=0)
    positions: dict[str, tuple[str, int]] = {}
    section, counter = "", 0
    paragraphs: list[tuple[str, int, str]] = []
    for block in content.blocks:
        if block.kind == "heading":
            document.add_heading(block.text, level=1)
            section = block.text
        elif block.kind == "table":
            table = document.add_table(rows=len(block.rows), cols=len(block.rows[0]))
            table.style = "Table Grid"
            for r, row in enumerate(block.rows):
                for c, cell in enumerate(row):
                    table.cell(r, c).text = cell
        else:
            document.add_paragraph(block.text)
            counter += 1
            paragraphs.append((section, counter, block.text))
            if block.fact:
                positions[block.fact] = (section, counter)
    buffer = io.BytesIO()
    document.save(buffer)
    return RenderedDocx(_fixed_zip(buffer.getvalue()), positions, paragraphs)
