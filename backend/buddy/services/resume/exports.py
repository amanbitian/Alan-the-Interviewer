"""Single-column exports, with an extraction round trip before download."""
from __future__ import annotations

import io
import os
import re
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from buddy.services.resume.assessment import normalized, spans_for
from buddy.services.resume.documents import extract

TEMPLATES = {"classic", "compact"}
MIME = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
_FONT_LOCK = Lock()


def _word(text: str, template: str) -> bytes:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Inches(8.27), Inches(11.69)
    section.left_margin = section.right_margin = Inches(0.65 if template == "compact" else 0.78)
    section.top_margin = section.bottom_margin = Inches(0.65)
    styles = document.styles
    for name, size, color in (("Normal", 10, "18212F"), ("Title", 23, "18212F"),
                              ("Heading 1", 12, "18364D"), ("List Bullet", 10, "18212F")):
        style = styles[name]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.font.bold = name in {"Title", "Heading 1"}
        style.paragraph_format.space_after = Pt(3 if template == "compact" else 6)
        style.paragraph_format.space_before = Pt(8 if name == "Heading 1" else 0)
        if name in {"Title", "Heading 1"}:
            style.paragraph_format.keep_with_next = True
        properties = style.element.get_or_add_pPr()
        border = properties.find(qn("w:pBdr"))
        if border is not None:
            properties.remove(border)
    for index, span in enumerate(spans_for(text)):
        style = "Title" if index == 0 and span["section"] == "intro" else "Heading 1" if span["heading"] else "Normal"
        original = span["text"]
        if span["bullet"] and span["section"] in {"experience", "projects", "research"}:
            style = "List Bullet"
        document.add_paragraph(original, style)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    custom = os.getenv("BUDDY_RESUME_PDF_FONT")
    candidates = [(Path(custom), Path(custom))] if custom else []
    candidates.extend([
        (Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/arial.ttf", Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/arialbd.ttf"),
        (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
        (Path("/System/Library/Fonts/Supplemental/Arial.ttf"), Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")),
    ])
    with _FONT_LOCK:
        if "BuddyResume" in pdfmetrics.getRegisteredFontNames():
            return "BuddyResume", "BuddyResumeBold"
        for basic, bold in candidates:
            if basic.is_file():
                pdfmetrics.registerFont(TTFont("BuddyResumeBold", str(bold if bold.is_file() else basic)))
                pdfmetrics.registerFont(TTFont("BuddyResume", str(basic)))
                return "BuddyResume", "BuddyResumeBold"
    return "Helvetica", "Helvetica-Bold"


def _pdf(text: str, template: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    font, strong = _fonts()
    compact = template == "compact"
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=44, bottomMargin=46,
                            title="Resume", author="")
    body = ParagraphStyle("body", fontName=font, fontSize=10, leading=14, spaceAfter=3 if compact else 6,
                          textColor=colors.HexColor("#18212f"))
    heading = ParagraphStyle("section", parent=body, fontName=strong, fontSize=12, leading=16,
                             textColor=colors.HexColor("#18364d"), spaceBefore=8, keepWithNext=True)
    title = ParagraphStyle("name", parent=heading, fontSize=23, leading=29, spaceBefore=0, spaceAfter=7)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=13, firstLineIndent=-9)
    flow = []
    for index, span in enumerate(spans_for(text)):
        style = title if index == 0 and span["section"] == "intro" else heading if span["heading"] else body
        use_bullet = span["bullet"] and span["section"] in {"experience", "projects", "research"}
        flow.append(Paragraph(("•  " if use_bullet else "") + escape(span["text"]), bullet if use_bullet else style))
    doc.build(flow)
    return output.getvalue()


def export(text: str, fmt: str, template: str) -> bytes:
    if fmt not in MIME or template not in TEMPLATES:
        raise ValueError("Choose a supported export format and template.")
    if not spans_for(text):
        raise ValueError("Add resume content before exporting.")
    file = _pdf(text, template) if fmt == "pdf" else _word(text, template)
    # Extraction failure blocks delivery, including glyphs missing from the
    # chosen PDF font, truncation, omission, or a changed paragraph order.
    extracted = extract(file, fmt)["text"]
    tokenized = lambda value: re.findall(r"[^\s•◦▪]+", normalized(value))
    source = "\n".join(span["text"] for span in spans_for(text))
    if tokenized(source) != tokenized(extracted):
        raise ValueError("Export did not preserve all text. Choose DOCX or configure a font that covers the document.")
    return file
