"""Local media + metrics routes (replace GCS signed URLs and Prometheus).

* `GET /api/alan/media/{path}` — serves files under `properties.media_dir`.
  URLs returned by `MediaService.signed()` point here and carry
  `?exp=<unix>&sig=<hmac>` (roadmap B6). Like a GCS signed URL they need no
  bearer header (an `<audio>`/`<video>`/`<img>` element can't send one).
  When auth is enabled (`ALAN_AUTH_DISABLED=false`) the signature is required:
  unsigned, tampered or expired → 403. Challenge icons (`icon/...`) are public
  assets (the hosted public bucket) and are never checked. With auth disabled
  (the local default) any URL is served, signed or not. Path traversal is
  refused by `MediaService.resolve_path`.
* `GET /api/alan/_metrics` — `alan.metrics.snapshot()` (JSON).
* `GET /metrics` — the same metrics in Prometheus text format (P5.4).
"""
from __future__ import annotations

import mimetypes
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse

from alan import metrics
from alan.api._services import service
from alan.api.common import respond_raw
from alan.config import get_properties
from alan.errors import BadRequestError, ForbiddenError, NotFoundError
from alan.security import verify_media_signature

router = APIRouter(prefix="/api", tags=["Alan Local"])
prometheus_router = APIRouter(tags=["Alan Local"])

_EXTRA_TYPES = {".webm": "video/webm", ".m4a": "audio/mp4", ".wav": "audio/wav", ".mp3": "audio/mpeg"}
PUBLIC_MEDIA_PREFIXES = ("icon/",)


@router.get("/alan/media/{path:path}")
def get_alan_media(path: str, exp: Optional[str] = Query(default=None), sig: Optional[str] = Query(default=None)):
    if not get_properties().auth_disabled and not path.lstrip("/").startswith(PUBLIC_MEDIA_PREFIXES):
        if not verify_media_signature(path, exp, sig):
            raise ForbiddenError("Media URL signature missing, invalid or expired")
    try:
        target = service("MediaService").resolve_path(path)
    except ValueError as err:
        raise BadRequestError("Invalid media path") from err
    if not target.is_file():
        raise NotFoundError("Media file not found")
    media_type = _EXTRA_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0]
    return FileResponse(target, media_type=media_type or "application/octet-stream")


def _require_metrics_access(request: Request) -> None:
    """Local fix: with auth on, metrics need an admin token or the scrape token
    (`ALAN_METRICS_TOKEN`, header `x-metrics-token`); with auth off (local,
    loopback only) they stay open."""
    import hmac
    import os

    if get_properties().auth_disabled:
        return
    scrape = os.environ.get("ALAN_METRICS_TOKEN", "")
    given = request.headers.get("x-metrics-token") or ""
    if scrape and given and hmac.compare_digest(scrape, given):
        return
    from alan.api.auth import get_optional_user

    user = get_optional_user(request)
    if not (user and user.get("admin")):
        raise ForbiddenError("Metrics need an admin token or the metrics scrape token")


@router.get("/alan/_metrics")
def get_alan_metrics(request: Request):
    _require_metrics_access(request)
    return respond_raw(metrics.snapshot())


@prometheus_router.get("/metrics", include_in_schema=False)
def get_prometheus_metrics(request: Request):
    """Prometheus scrape endpoint (P5.4). With auth on it needs the scrape token
    (`ALAN_METRICS_TOKEN`) or an admin token."""
    _require_metrics_access(request)
    return PlainTextResponse(metrics.prometheus_text(), media_type="text/plain; version=0.0.4; charset=utf-8")
