"""HTML -> PDF through headless Chrome, with a second pass for table-of-contents
page numbers, a bookmark tree built from our own heading list, and metadata."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pymupdf

CHROME_CANDIDATES = [
    os.environ.get("CHROME_BIN", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "google-chrome", "chromium", "chrome",
]


def chrome() -> str:
    for c in CHROME_CANDIDATES:
        if c and (Path(c).is_file() or shutil.which(c)):
            return c
    raise RuntimeError("Chrome or Edge not found; set CHROME_BIN")


def print_pdf(html_path: Path, pdf_path: Path) -> None:
    pdf_path.unlink(missing_ok=True)
    cmd = [chrome(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
           "--allow-file-access-from-files", "--virtual-time-budget=20000",
           f"--print-to-pdf={pdf_path.resolve()}", html_path.resolve().as_uri()]
    subprocess.run(cmd, check=False, capture_output=True, timeout=900)
    if not pdf_path.is_file():
        raise RuntimeError(f"Chrome did not write {pdf_path}")


def named_dests(pdf_path: Path) -> dict[str, dict]:
    doc = pymupdf.open(pdf_path)
    names = doc.resolve_names()
    doc.close()
    return names


def build(html_text: str, html_path: Path, pdf_path: Path, title: str,
          outline: list[tuple[int, str, str]] | None = None) -> dict[str, int]:
    """Render twice: the first pass finds where each anchor landed, the second fills
    `<span class="pn" data-for="ID">` placeholders. Returns id -> 1-based page."""
    html_path.write_text(html_text, encoding="utf-8")
    print_pdf(html_path, pdf_path)
    names = named_dests(pdf_path)
    if 'class="pn"' in html_text:
        def fill(m):
            n = names.get(m.group(1))
            return f'<span class="pn" data-for="{m.group(1)}">{n["page"] + 1 if n else ""}</span>'
        html2 = re.sub(r'<span class="pn" data-for="([^"]+)">[^<]*</span>', fill, html_text)
        html_path.write_text(html2, encoding="utf-8")
        print_pdf(html_path, pdf_path)
        names = named_dests(pdf_path)
    finalize(pdf_path, title, outline or [], names)
    return {k: v["page"] + 1 for k, v in names.items()}


def finalize(pdf_path: Path, title: str, outline: list[tuple[int, str, str]], names: dict) -> None:
    doc = pymupdf.open(pdf_path)
    toc, last = [], 0
    for lvl, text, hid in outline:
        n = names.get(hid)
        if not n:
            continue
        lvl = max(1, min(lvl, last + 1))
        to = n.get("to") or (0, 0)
        page = n["page"]
        y = doc[page].rect.height - to[1] if to else 0  # PDF y-up -> MuPDF y-down
        toc.append([lvl, re.sub(r"\s+", " ", text).strip(), page + 1,
                    {"kind": pymupdf.LINK_GOTO, "page": page, "to": pymupdf.Point(0, max(0, y)), "zoom": 0}])
        last = lvl
    doc.set_toc(toc)
    doc.set_metadata({"title": title, "author": "Generated from the Alan repository (docs/masterclass/source)",
                      "subject": "Alan engineering masterclass", "creator": "build.py + headless Chrome",
                      "producer": "PyMuPDF"})
    tmp = pdf_path.with_suffix(".tmp.pdf")
    doc.save(tmp, garbage=3, deflate=True)
    doc.close()
    os.replace(tmp, pdf_path)


def fix_cross_links(pdf_path: Path, target_pdf: Path) -> int:
    """Rewrite links that Chrome resolved to an absolute file path (…/Target.pdf#dest) into
    relative go-to-remote links that open the sibling PDF at the destination's page."""
    target_names = named_dests(target_pdf)
    doc = pymupdf.open(pdf_path)
    fixed = 0
    for page in doc:
        for link in page.get_links():
            ref = link.get("file") or link.get("uri") or ""
            if target_pdf.name not in ref or "#" not in ref:
                continue
            dest = ref.split("#", 1)[1]
            n = target_names.get(dest)
            if not n:
                continue
            tpage = n["page"]
            new = {"kind": pymupdf.LINK_GOTOR, "from": link["from"], "file": target_pdf.name,
                   "page": tpage, "to": pymupdf.Point(0, 0), "zoom": 0, "xref": link["xref"]}
            page.update_link(new)
            fixed += 1
    tmp = pdf_path.with_suffix(".tmp.pdf")
    doc.save(tmp, garbage=3, deflate=True)
    doc.close()
    os.replace(tmp, pdf_path)
    return fixed
