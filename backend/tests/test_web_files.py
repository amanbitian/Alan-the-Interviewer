"""Caching of the built UI and gzip for text (buddy/web_files.py)."""
from __future__ import annotations

import gzip

import pytest
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.testclient import TestClient

from buddy.web_files import CompressTextMiddleware

SCRIPT = b"export const answer = 42;\n" * 8000  # over 64 KB: FileResponse sends it in parts
GZIP = {"Accept-Encoding": "gzip"}
PLAIN = {"Accept-Encoding": "identity"}


@pytest.fixture
def ui(tmp_path, monkeypatch):
    import buddy.main as main

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html>" + "<p>Buddy</p>" * 200)
    (tmp_path / "assets" / "index-abc123.js").write_bytes(SCRIPT)
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "face.task").write_bytes(b"\x00\x01" * 2000)
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)
    return TestClient(main.app)  # no lifespan: only files are served here


def test_hashed_files_are_kept_and_the_page_is_checked(ui):
    js = ui.get("/assets/index-abc123.js", headers=PLAIN)
    assert js.content == SCRIPT and "content-encoding" not in js.headers
    assert js.headers["cache-control"] == "public, max-age=31536000, immutable"
    # A page address and a missing script both get index.html, which must never be kept for good.
    for path in ("/", "/practice/arrays", "/assets/gone-999.js"):
        r = ui.get(path)
        assert r.status_code == 200 and "Buddy" in r.text and r.headers["cache-control"] == "no-cache", path
    assert ui.get("/api/nothing-here").status_code == 404


@pytest.mark.parametrize("encoding", [GZIP, PLAIN])
@pytest.mark.parametrize("path", ["/", "/assets/index-abc123.js", "/models/face.task"])
def test_an_unchanged_file_is_not_sent_again(ui, tmp_path, path, encoding):
    first = ui.get(path, headers=encoding)
    again = ui.get(path, headers={**encoding, "If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    assert again.headers["cache-control"] == first.headers["cache-control"]
    if path == "/":
        (tmp_path / "index.html").write_text("a new build")
        changed = ui.get(path, headers={**encoding, "If-None-Match": first.headers["etag"]})
        assert changed.status_code == 200 and changed.text == "a new build"


def test_scripts_are_compressed(ui):
    with ui.stream("GET", "/assets/index-abc123.js", headers=GZIP) as r:
        raw = b"".join(r.iter_raw())
    assert r.headers["content-encoding"] == "gzip" and "accept-encoding" in r.headers["vary"].lower()
    assert "content-length" not in r.headers and "accept-ranges" not in r.headers
    assert gzip.decompress(raw) == SCRIPT and len(raw) < len(SCRIPT) / 10
    # A part of a file is a part of the original bytes.
    part = ui.get("/assets/index-abc123.js", headers={**GZIP, "Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == SCRIPT[:10] and "content-encoding" not in part.headers
    assert "content-encoding" not in ui.get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip;q=0"}).headers


def test_only_text_is_compressed(tmp_path):
    app = FastAPI()
    app.add_middleware(CompressTextMiddleware)
    data, big = b"\x00" * 5000, {"text": "word " * 1000}
    (tmp_path / "a.wav").write_bytes(data)
    app.get("/json")(lambda: JSONResponse(big))
    app.get("/small")(lambda: JSONResponse({"ok": True}))
    app.get("/error")(lambda: JSONResponse(big, status_code=500))
    app.get("/probe")(lambda: Response(data, media_type="application/octet-stream"))
    app.get("/audio")(lambda: FileResponse(tmp_path / "a.wav", media_type="audio/wav"))
    app.get("/live")(lambda: StreamingResponse(iter([data, data]), media_type="audio/wav"))
    c = TestClient(app)
    r = c.get("/json", headers=GZIP)
    assert r.headers["content-encoding"] == "gzip" and r.json() == big
    for path, body in (("/small", None), ("/error", None), ("/probe", data), ("/audio", data), ("/live", data * 2)):
        r = c.get(path, headers=GZIP)
        assert "content-encoding" not in r.headers, path
        assert body is None or r.content == body
