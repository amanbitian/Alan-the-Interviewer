"""Local-only: text out of an uploaded résumé or job description.

Formats: PDF (pypdf), Word `.docx`, plain text and Markdown.

`.docx` is read with the standard library only. A .docx file is a zip archive
whose `word/document.xml` holds the body as paragraphs (`w:p`) of text runs
(`w:t`); that is all a résumé or a job description needs, so no Word library is
installed for it. The old binary `.doc` format is a different thing entirely and
is refused with a message that says what to do instead.

Nothing here trusts the file: the upload size and the unpacked XML size are
capped, and XML that declares a DTD or entities is refused.
"""
from __future__ import annotations

import io
import os
import re
import zipfile
from typing import Any, Optional
from xml.etree import ElementTree

from buddy.errors import BadRequestError

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
# `word/document.xml` unpacked. A long CV is well under 1 MB; this only stops a
# zip built to expand into gigabytes.
MAX_DOCX_XML_BYTES = 30 * 1024 * 1024

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOC_MIME = "application/msword"
SUPPORTED_MIMES = {"application/pdf", "text/plain", "text/markdown", DOCX_MIME}
SUPPORTED_SUFFIX_RE = re.compile(r"\.(pdf|docx|txt|md|markdown)$", re.I)
SUPPORTED_LABEL = ".pdf, .docx, .txt and .md"

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # legacy .doc / .xls / .ppt container
_ZIP_MAGIC = b"PK\x03\x04"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _base_mime(content_type: Optional[str]) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def is_legacy_doc(filename: str, content_type: Optional[str], content: bytes) -> bool:
    return (
        (filename or "").lower().endswith(".doc")
        or _base_mime(content_type) == DOC_MIME
        or content[:8] == _OLE_MAGIC
    )


def is_supported(filename: str, content_type: Optional[str]) -> bool:
    return bool(SUPPORTED_SUFFIX_RE.search(filename or "")) or _base_mime(content_type) in SUPPORTED_MIMES


def _is_docx(filename: str, content_type: Optional[str], content: bytes) -> bool:
    if (filename or "").lower().endswith(".docx") or _base_mime(content_type) == DOCX_MIME:
        return True
    if content[:4] != _ZIP_MAGIC:
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            return "word/document.xml" in archive.namelist()
    except zipfile.BadZipFile:
        return False


def _collect(element: Any, paragraphs: list[str], current: Optional[list[str]]) -> None:
    """Depth-first walk. Every `w:p` becomes one line; a paragraph inside a text
    box or a table cell is a line of its own."""
    for child in element:
        tag = child.tag
        if tag == _MC_FALLBACK:
            # The same text box again, in an older drawing format, for readers
            # that do not understand the first copy.
            continue
        if tag == _W + "p":
            line: list[str] = []
            _collect(child, paragraphs, line)
            paragraphs.append("".join(line))
        elif tag == _W + "t":
            if current is not None and child.text:
                current.append(child.text)
        elif tag == _W + "tab":
            if current is not None:
                current.append("\t")
        elif tag in (_W + "br", _W + "cr"):
            if current is not None:
                current.append("\n")
        else:
            _collect(child, paragraphs, current)


def docx_text(content: bytes) -> str:
    """The body text of a .docx file, one paragraph per line."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as err:
        raise ValueError("not a Word .docx file") from err
    with archive:
        try:
            info = archive.getinfo("word/document.xml")
        except KeyError as err:
            raise ValueError("not a Word .docx file (no document body inside)") from err
        if info.file_size > MAX_DOCX_XML_BYTES:
            raise ValueError("the document is too large to read")
        with archive.open(info) as fh:
            xml = fh.read(MAX_DOCX_XML_BYTES + 1)
    if len(xml) > MAX_DOCX_XML_BYTES:
        raise ValueError("the document is too large to read")
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        raise ValueError("the document contains a DTD, which Word files never need")
    root = ElementTree.fromstring(xml)
    paragraphs: list[str] = []
    _collect(root, paragraphs, None)
    return "\n".join(paragraphs)


def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    pages = [(page.extract_text() or "") for page in reader.pages]
    return "\n\n".join(p.strip() for p in pages if p and p.strip())


def extract_document_text(filename: str, content_type: Optional[str], content: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith(".pdf") or _base_mime(content_type) == "application/pdf" or content[:5] == b"%PDF-":
        text = _pdf_text(content)
    elif _is_docx(filename, content_type, content):
        text = docx_text(content)
    else:
        text = content.decode("utf-8-sig", errors="replace")
    # Collapse runs of blank lines / trailing spaces left by extraction.
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def read_document_upload(file: Any, what: str) -> tuple[str, bytes, str]:
    """Validates and reads one uploaded document. Returns `(filename, raw bytes,
    extracted text)`; every problem is a 400 that says what to do about it.
    `what` names the document in messages ("resume", "job description")."""
    filename = os.path.basename(file.filename or f"{what}.txt")
    content = file.file.read(MAX_DOCUMENT_BYTES + 1)
    if not content:
        raise BadRequestError(f"{what} file is empty")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise BadRequestError(f"The {what} file is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB")
    if is_legacy_doc(filename, file.content_type, content):
        raise BadRequestError(
            "Old Word .doc files cannot be read. Open the file in Word and save it as .docx or PDF, then upload that"
        )
    if not is_supported(filename, file.content_type):
        raise BadRequestError(f"Only {SUPPORTED_LABEL} files are supported")
    try:
        text = extract_document_text(filename, file.content_type, content)
    except Exception as err:  # noqa: BLE001
        raise BadRequestError(f"Could not read {what}: {err}") from err
    if not text:
        raise BadRequestError(f"No text could be extracted from the {what} (a scanned document?)")
    return filename, content, text
