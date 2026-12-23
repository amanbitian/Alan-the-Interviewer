"""Smaller and cached responses: the built UI (`frontend/dist`) and gzip for text.

* Files in `/assets` have a content hash in their name, so a browser may keep
  them for good. Everything else (index.html, the models) is checked on each
  use and answered with 304 when it has not changed.
* Only the text types below are compressed. Audio, recordings, downloads and
  the network speed test (`application/octet-stream`) go out byte for byte.
"""
from __future__ import annotations

import zlib
from pathlib import Path

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

COMPRESSED_TYPES = frozenset({
    "application/json", "application/javascript", "text/javascript", "text/css", "text/html", "image/svg+xml",
})
MIN_BYTES = 1000


def serve_file(request: Request, path: Path, *, immutable: bool) -> Response:
    """`path` with caching headers, or 304 when the browser already has it."""
    response = FileResponse(
        path,
        stat_result=path.stat(),
        headers={"Cache-Control": "public, max-age=31536000, immutable" if immutable else "no-cache"},
    )
    known = [tag.strip().removeprefix("W/") for tag in request.headers.get("if-none-match", "").split(",")]
    if response.headers["etag"] in known:
        return Response(status_code=304, headers={k: response.headers[k] for k in ("etag", "cache-control")})
    return response


def _accepts_gzip(headers: Headers) -> bool:
    for part in headers.get("accept-encoding", "").lower().split(","):
        name, _, q = part.partition(";")
        if name.strip() == "gzip":
            return q.replace(" ", "") not in ("q=0", "q=0.0")
    return False


class CompressTextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "HEAD":
            await self.app(scope, receive, send)
            return
        accepted = _accepts_gzip(Headers(scope=scope))
        compressor = None

        async def send_compressed(message: Message) -> None:
            nonlocal compressor
            if message["type"] == "http.response.start":
                headers = MutableHeaders(raw=message["headers"])
                kind = headers.get("content-type", "").partition(";")[0].strip().lower()
                # No length = a stream; 206 = a byte range of the original file.
                if (kind in COMPRESSED_TYPES and message["status"] == 200 and "content-encoding" not in headers
                        and int(headers.get("content-length", 0)) >= MIN_BYTES):
                    headers.add_vary_header("Accept-Encoding")
                    if accepted:
                        compressor = zlib.compressobj(6, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
                        headers["Content-Encoding"] = "gzip"
                        del headers["Content-Length"]
                        del headers["Accept-Ranges"]
                        if etag := headers.get("etag"):  # same content, other bytes
                            headers["ETag"] = "W/" + etag.removeprefix("W/")
                    message = {**message, "headers": headers.raw}
            elif message["type"] == "http.response.body" and compressor is not None:
                data = compressor.compress(message.get("body", b""))
                if not message.get("more_body", False):
                    data += compressor.flush()
                message = {**message, "body": data}
            await send(message)

        await self.app(scope, receive, send_compressed)
