"""Résumé and job description uploads: PDF, Word .docx, text, Markdown.

The .docx files are built here with `zipfile` (a .docx is a zip with
`word/document.xml` inside), so no Word library is needed to test the reader.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def docx(body_xml: str, *, extra: dict[str, str] | None = None, prolog: str = "") -> bytes:
    xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>{prolog}'
        f'<w:document xmlns:w="{W}" xmlns:mc="{MC}"><w:body>{body_xml}</w:body></w:document>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
        for name, content in (extra or {}).items():
            z.writestr(name, content)
    return out.getvalue()


def p(*runs: str) -> str:
    return "<w:p>" + "".join(f"<w:r><w:t>{r}</w:t></w:r>" for r in runs) + "</w:p>"


def pdf(text: str) -> bytes:
    """A minimal one-page PDF with `text` on it (offsets computed, so it is valid)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1) + b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


# ── .docx reader ─────────────────────────────────────────────────────────────
def test_docx_paragraphs_runs_tabs_and_breaks():
    from buddy.api.document_text import docx_text

    body = (
        p("Priya ", "Raman")
        + "<w:p><w:r><w:t>Skills:</w:t><w:tab/><w:t>Kafka</w:t><w:br/><w:t>Postgres</w:t></w:r></w:p>"
        + "<w:p/>"
        + p("Razorpay, 2019 to 2024")
    )
    assert docx_text(docx(body)) == "Priya Raman\nSkills:\tKafka\nPostgres\n\nRazorpay, 2019 to 2024"


def test_docx_tables_text_boxes_and_tracked_deletions():
    from buddy.api.document_text import docx_text

    table = (
        "<w:tbl><w:tr><w:tc>" + p("Kafka") + "</w:tc><w:tc>" + p("6 years") + "</w:tc></w:tr></w:tbl>"
    )
    # A text box is stored twice: once for current Word and once, under
    # mc:Fallback, for old readers. It must be read once.
    box = (
        "<w:p><w:r><mc:AlternateContent>"
        "<mc:Choice><w:txbxContent>" + p("Sidebar: Bengaluru") + "</w:txbxContent></mc:Choice>"
        "<mc:Fallback><w:txbxContent>" + p("Sidebar: Bengaluru") + "</w:txbxContent></mc:Fallback>"
        "</mc:AlternateContent></w:r><w:r><w:t>Summary</w:t></w:r></w:p>"
    )
    deleted = "<w:p><w:r><w:t>kept</w:t></w:r><w:del><w:r><w:delText>removed</w:delText></w:r></w:del></w:p>"
    text = docx_text(docx(table + box + deleted))
    assert text.splitlines() == ["Kafka", "6 years", "Sidebar: Bengaluru", "Summary", "kept"]


def test_docx_reader_refuses_what_it_should():
    from buddy.api.document_text import MAX_DOCX_XML_BYTES, docx_text

    with pytest.raises(ValueError, match="not a Word .docx file"):
        docx_text(b"plain text, not a zip")
    not_word = io.BytesIO()
    with zipfile.ZipFile(not_word, "w") as z:
        z.writestr("xl/workbook.xml", "<x/>")
    with pytest.raises(ValueError, match="no document body"):
        docx_text(not_word.getvalue())
    # A DTD is how XML entity-expansion attacks are written; Word never emits one.
    bomb = docx(p("&a;"), prolog='<!DOCTYPE d [<!ENTITY a "aaaaaaaaaa">]>')
    with pytest.raises(ValueError, match="DTD"):
        docx_text(bomb)
    # A zip that unpacks to more than the cap is refused before it is unpacked.
    big = docx(p("x") + "<!--" + " " * (MAX_DOCX_XML_BYTES + 10) + "-->")
    assert len(big) < 1024 * 1024  # tiny on the wire
    with pytest.raises(ValueError, match="too large"):
        docx_text(big)


def test_extract_document_text_by_type():
    from buddy.api.document_text import DOCX_MIME, extract_document_text

    word = docx(p("Senior Backend Engineer") + p("7+ years with Kafka"))
    assert extract_document_text("jd.docx", None, word) == "Senior Backend Engineer\n7+ years with Kafka"
    # Recognised by content type or by what is inside, not only by the name.
    assert extract_document_text("upload", DOCX_MIME, word).startswith("Senior Backend")
    assert extract_document_text("upload.bin", "application/octet-stream", word).startswith("Senior Backend")
    assert extract_document_text("jd.txt", "text/plain", "﻿Line one  \n\n\n\nLine two\n".encode()) == (
        "Line one\n\nLine two"
    )
    assert "Staff Engineer at Initech" in extract_document_text("cv.pdf", None, pdf("Staff Engineer at Initech"))


class _Upload:
    def __init__(self, filename: str, content: bytes, content_type: str | None = None) -> None:
        self.filename = filename
        self.content_type = content_type
        self.file = io.BytesIO(content)


def test_read_document_upload_rules():
    from buddy.api.document_text import MAX_DOCUMENT_BYTES, read_document_upload
    from buddy.errors import BadRequestError

    name, raw, text = read_document_upload(_Upload("../../etc/cv.docx", docx(p("Hello"))), "resume")
    assert name == "cv.docx" and text == "Hello" and raw[:2] == b"PK"

    def refused(upload, what="resume"):
        with pytest.raises(BadRequestError) as err:
            read_document_upload(upload, what)
        return str(getattr(err.value, "message", err.value))

    assert "empty" in refused(_Upload("cv.txt", b""))
    assert "larger than 10 MB" in refused(_Upload("cv.txt", b"x" * (MAX_DOCUMENT_BYTES + 1)))
    # Old Word files: by name, by content type, and by what the bytes are.
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
    for upload in (
        _Upload("cv.doc", b"anything"),
        _Upload("cv", b"anything", "application/msword"),
        _Upload("cv.docx", ole),
    ):
        assert "save it as .docx or PDF" in refused(upload)
    assert "Only .pdf, .docx, .txt and .md files are supported" in refused(_Upload("photo.png", b"\x89PNG", "image/png"))
    assert "Could not read job description" in refused(_Upload("jd.docx", b"not a zip"), "job description")
    assert "No text could be extracted" in refused(_Upload("cv.docx", docx("<w:p/>")))


# ── API (subprocess, throwaway database) ─────────────────────────────────────
API_SCRIPT = textwrap.dedent(
    r'''
    import sys
    sys.path.insert(0, "tests")
    from test_document_text import docx, p, pdf

    from buddy.db import init_db
    init_db()
    from scripts.seed import DEMO_USER_ID, seed
    seed()
    from fastapi.testclient import TestClient
    from buddy.config import get_properties
    from buddy.main import app

    DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    with TestClient(app) as client:
        token = client.post("/api/local/login", json={"userId": DEMO_USER_ID}).json()["data"]["token"]
        h = {"Authorization": f"Bearer {token}"}

        cv = docx(p("Priya Raman") + p("Razorpay: settlement pipeline on Kafka and Postgres, 2019 to 2024"))
        r = client.post(f"/api/local/candidates/{DEMO_USER_ID}/resume", headers=h, files={"file": ("priya cv.docx", cv, DOCX)})
        assert r.status_code == 200, r.text
        cand = r.json()["data"]
        assert cand["resumeText"] == "Priya Raman\nRazorpay: settlement pipeline on Kafka and Postgres, 2019 to 2024", cand["resumeText"]
        # The original file is kept next to the extracted text.
        kept = get_properties().media_dir / "resumes" / str(DEMO_USER_ID) / "priya cv.docx"
        assert kept.read_bytes() == cv

        r = client.post(f"/api/local/candidates/{DEMO_USER_ID}/resume", headers=h, files={"file": ("cv.pdf", pdf("Staff Engineer at Initech"), "application/pdf")})
        assert r.status_code == 200 and "Initech" in r.json()["data"]["resumeText"], r.text

        r = client.post(f"/api/local/candidates/{DEMO_USER_ID}/resume", headers=h, files={"file": ("cv.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1old", "application/msword")})
        assert r.status_code == 400 and "save it as .docx or PDF" in r.text, r.text
        r = client.post(f"/api/local/candidates/{DEMO_USER_ID}/resume", headers=h, files={"file": ("cv.txt", b"x" * (10 * 1024 * 1024 + 1), "text/plain")})
        assert r.status_code == 400 and "larger than 10 MB" in r.text, r.text
        # A refused upload leaves the stored résumé as it was.
        again = client.get(f"/api/local/candidates/{DEMO_USER_ID}", headers=h).json()["data"]
        assert "Initech" in again["resumeText"]

        # Job description: text comes back, nothing is stored.
        jd = docx(p("Senior Backend Engineer") + p("7+ years building data platforms with Kafka."))
        r = client.post("/api/local/documents/extract_text", headers=h, files={"file": ("JD.docx", jd, DOCX)})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data == {"filename": "JD.docx", "text": "Senior Backend Engineer\n7+ years building data platforms with Kafka.", "chars": 68}, data
        r = client.post("/api/local/documents/extract_text", headers=h, files={"file": ("jd.md", b"# Role\n\nOwn the ledger.\n", "text/markdown")})
        assert r.status_code == 200 and r.json()["data"]["text"] == "# Role\n\nOwn the ledger.", r.text
        r = client.post("/api/local/documents/extract_text", headers=h, files={"file": ("jd.png", b"\x89PNG", "image/png")})
        assert r.status_code == 400 and "Only .pdf, .docx, .txt and .md files are supported" in r.text, r.text
        r = client.post("/api/local/documents/extract_text", headers=h)
        assert r.status_code in (400, 422), r.status_code

        # The loaded text saves through the normal challenge form.
        r = client.post("/api/local/challenges", headers=h, json={"challengeName": "From file", "jobTitle": "Backend", "jobDescription": data["text"]})
        assert r.status_code == 200 and r.json()["data"]["jobDescription"] == data["text"], r.text
    print("DOCUMENT_API_OK")
    '''
)


def test_resume_and_job_description_upload_api(tmp_path):
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'docs.db'}"
    env["BUDDY_DATA_DIR"] = str(tmp_path)
    env["BUDDY_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
    env["BUDDY_AUTH_DISABLED"] = "true"
    env["BUDDY_DISABLE_SWEEPER"] = "true"
    env["BUDDY_DISABLE_JOB_RECOVERY"] = "true"
    env["BUDDY_DISABLE_JOB_WORKERS"] = "true"
    proc = subprocess.run(
        [sys.executable, "-c", API_SCRIPT],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert "DOCUMENT_API_OK" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-6000:]
