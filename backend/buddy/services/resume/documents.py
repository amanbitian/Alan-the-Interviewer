"""Bounded, local document extraction for the resume workspace."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree

MAX_BYTES = 8 * 1024 * 1024
MAX_CHARS = 48_000
MAX_PAGES = 16
FORMATS = {"pdf", "docx", "txt", "md"}
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def _docx(raw: bytes) -> tuple[list[str], dict]:
    from buddy.api.document_text import docx_text

    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > 1024 or sum(item.file_size for item in entries) > 48 * 1024 * 1024:
            raise ValueError("Expanded Word document exceeds the extraction limit.")
        data = archive.read("word/document.xml")
        if len(data) > 4 * 1024 * 1024 or re.search(rb"<!\s*(DOCTYPE|ENTITY)", data.replace(b"\x00", b""), re.I):
            raise ValueError("The Word document contains unsupported XML.")
        root = ElementTree.fromstring(data)
        body = root.find(f"{WORD}body")
        if body is None:
            raise ValueError("The Word document has no body.")
        extra_parts = [item for item in entries if re.fullmatch(r"word/(header|footer)\d*\.xml", item.filename)]
        extras = []
        for item in extra_parts:
            part = archive.read(item)
            if len(part) > 512_000 or re.search(rb"<!\s*(DOCTYPE|ENTITY)", part.replace(b"\x00", b""), re.I):
                raise ValueError("A Word header or footer contains unsupported XML.")
            extras.extend(node.text for node in ElementTree.fromstring(part).iter(f"{WORD}t") if node.text)
        direct = ["".join(node.text or "" for node in paragraph.iter(f"{WORD}t")) for paragraph in body.findall(f"{WORD}p")]
        columns = any(int(node.get(f"{WORD}num", "1")) > 1 or len(node) > 1 for node in root.iter(f"{WORD}cols"))
        return [docx_text(raw)], {
            "parser": "Word XML", "comparisonParser": "Body paragraphs", "alternate": "\n".join(direct),
            "columns": columns, "tables": root.find(f".//{WORD}tbl") is not None,
            "textBoxes": root.find(f".//{WORD}txbxContent") is not None, "headerFooter": bool(extras),
            "headerFooterText": "\n".join(extras)[:4000], "pageLocations": False,
        }


def _ocr(pdf: bytes, page_numbers: list[int]) -> dict[int, str]:
    if os.getenv("BUDDY_RESUME_OCR", "true").lower() in {"0", "false", "off"}:
        return {}
    tesseract = shutil.which("tesseract")
    if not tesseract and os.name == "nt":
        candidate = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR/tesseract.exe"
        tesseract = str(candidate) if candidate.is_file() else None
    if not tesseract:
        return {}
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return {}
    language = os.getenv("BUDDY_RESUME_OCR_LANGUAGE", "eng")
    if not re.fullmatch(r"[a-zA-Z0-9_+]+", language):
        language = "eng"
    output = {}
    with pdfium.PdfDocument(pdf) as source, tempfile.TemporaryDirectory(prefix="buddy-resume-ocr-") as directory:
        for index in page_numbers[:4]:
            with closing(source[index]) as page:
                width, height = page.get_size()
                scale = min(2.5, 2600 / max(width, height, 1))
                with closing(page.render(scale=scale)) as bitmap:
                    image = Path(directory) / "page.png"
                    bitmap.to_pil().save(image)
            try:
                run = subprocess.run([tesseract, str(image), "stdout", "-l", language], capture_output=True, timeout=9)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if run.returncode == 0:
                output[index] = run.stdout.decode("utf-8", errors="replace")
    return output


def _pdf(raw: bytes) -> tuple[list[str], dict]:
    from pypdf import PdfReader

    if not raw.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF header.")
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        raise ValueError("Unlock the PDF before uploading it.")
    if not 1 <= len(reader.pages) <= MAX_PAGES:
        raise ValueError(f"PDFs must have 1 to {MAX_PAGES} pages.")
    pages = []
    columns = False
    for page in reader.pages:
        plain = page.extract_text() or ""
        pages.append(plain)
        try:
            layout = page.extract_text(extraction_mode="layout") or ""
            columns |= sum(bool(re.search(r"\S {7,}\S", line)) for line in layout.splitlines()) >= 4
        except (ValueError, TypeError, KeyError):
            continue
    comparison = ""
    comparison_parser = None
    try:
        import pypdfium2 as pdfium

        with pdfium.PdfDocument(raw) as source:
            other_pages = []
            for page in source:
                with closing(page), closing(page.get_textpage()) as textpage:
                    other_pages.append(textpage.get_text_range())
        comparison = "\n".join(other_pages)
        comparison_parser = "PDFium"
        if len(pages) == len(other_pages):
            pages = [primary if len(primary.strip()) > 12 else fallback for primary, fallback in zip(pages, other_pages)]
    except ImportError:
        pass
    except (RuntimeError, ValueError, OSError):
        pass
    missing = [index for index, page in enumerate(pages) if len(page.strip()) < 12]
    ocr_pages = _ocr(raw, missing) if missing else {}
    for index, ocr_text in ocr_pages.items():
        if ocr_text.strip():
            pages[index] = ocr_text
    return pages, {
        "parser": "pypdf", "comparisonParser": comparison_parser, "alternate": comparison,
        "columns": columns, "tables": None, "textBoxes": None, "headerFooter": None,
        "ocrPages": [index + 1 for index, page in ocr_pages.items() if page.strip()],
        "unreadablePages": [index + 1 for index, page in enumerate(pages) if len(page.strip()) < 12],
        "pageLocations": True,
    }


def extract(raw: bytes, fmt: str) -> dict:
    if not raw or len(raw) > MAX_BYTES or fmt not in FORMATS:
        raise ValueError("Upload a supported file of up to 8 MB.")
    if fmt == "pdf":
        pages, metadata = _pdf(raw)
    elif fmt == "docx":
        pages, metadata = _docx(raw)
    else:
        pages, metadata = [raw.decode("utf-8-sig")], {"parser": "UTF-8 text", "pageLocations": False}
    pages = [clean_text(page) for page in pages]
    text = "\n\n".join(pages).strip()
    if len(text) > MAX_CHARS:
        raise ValueError(f"Extracted text exceeds {MAX_CHARS:,} characters.")
    metadata["alternate"] = clean_text(metadata.get("alternate", ""))[:MAX_CHARS]
    return {"text": text, "pages": pages, "format": fmt, "metadata": metadata}


def parse_upload(raw: bytes, fmt: str) -> dict:
    """Run untrusted document parsing in a separate, time-limited process."""
    if fmt in {"txt", "md"}:
        return extract(raw, fmt)
    # Use the application's Python and source, rather than executing PDF actions,
    # resolving Word relationships, or invoking an Office application.
    backend = Path(__file__).resolve().parents[3]
    try:
        result = subprocess.run([sys.executable, "-m", __name__, fmt], cwd=backend, input=raw,
                                capture_output=True, timeout=50)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Document extraction timed out. Try a smaller text-based file.") from error
    if result.returncode != 0:
        raise ValueError("The document could not be read in the local parser.")
    response = json.loads(result.stdout)
    if "error" in response:
        raise ValueError(response["error"])
    return response


if __name__ == "__main__":
    try:
        result = extract(sys.stdin.buffer.read(MAX_BYTES + 1), sys.argv[1])
    except (ValueError, UnicodeError) as error:
        result = {"error": str(error) if type(error) is ValueError else "The text encoding is unsupported."}
    except Exception:
        result = {"error": "This file is damaged or contains unsupported document structures."}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=True).encode("ascii"))
