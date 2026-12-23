"""Port of server/services/alan/brain/tier4/MediaSource.ts.

Where Tier 4 gets its media from — the in-process twin of the brain's
`_ve_shared.py`, which calls `POST /api/developers/challenge_submissions`
once per session and caches the answer for all four pipelines.

Hosted build: `DeveloperChallengeSubmissionsService.getBuddySessionMedia`
answers with 24 h signed GCS URLs and the images are fetched with axios.
Local build: `buddy.services.buddy.buddy_session_media.get_buddy_session_media`
answers with `/api/buddy/media/<path>` URLs for files under
`properties.media_dir`, and the bytes are read straight from disk (no HTTP
round trip to this same process); a real http(s) URL — e.g. an external
avatar — is still fetched over the network, with httpx.

Scoped to the SESSION rather than to "the developer's latest attempt at the
Buddy challenge": a rescore of an older session must look at that session's
own snapshots and recording, not at a later attempt's.

One instance per Tier 4 run (not a process-wide cache): the brain's
QC_REPORT lists their process-global `_CACHE[dev_id]` as a prod blocker
because two concurrent sessions of one developer could read each other's
media.
"""
from __future__ import annotations

import logging
import mimetypes
import threading
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import unquote

import httpx

from buddy.container import Container
from buddy.services.buddy.brain.brain_llm_content import image_media_type_from_path, normalise_image_media_type
from buddy.old_names import current_media_url
from buddy.services.buddy.media_service import MEDIA_URL_PREFIX, MediaService

logger = logging.getLogger("buddy.tier4.media_source")

DOWNLOAD_TIMEOUT_MS = 30_000
# Webcam snapshots are tens of KB; a profile picture at most a few MB.
MAX_IMAGE_BYTES = 25 * 1024 * 1024


class DownloadedImage(dict):
    """`{bytes: bytes, mediaType: BrainImageMediaType}` — a plain dict with the
    TS keys (PORTING.md rule 5); the two read-only properties are a local
    convenience so `image.bytes` / `image.mediaType` also work."""

    @property
    def bytes(self) -> bytes:  # type: ignore[override]
        return self["bytes"]

    @property
    def mediaType(self) -> str:  # noqa: N802 (TS key)
        return self["mediaType"]


class MediaTooLargeError(Exception):
    """A download past the size cap (axios `maxContentLength exceeded`)."""


def _local_media_path(url: str) -> Optional[Path]:
    """The file a local media reference points at, or None when `url` is a
    real http(s) URL. Understands the three forms the local build produces:
    a `/api/buddy/media/<key>` URL, a bare media key (`<sid>/face_snapshots/…`)
    and an absolute path that already lies inside the media root. Raises
    `ValueError` for anything that escapes the media root."""
    lowered = url.lower()
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return None
    media = Container.get(MediaService)
    clean = current_media_url(url.split("?")[0].split("#")[0])
    if clean.startswith("file://"):
        clean = clean[len("file://") :]
    if clean.startswith(MEDIA_URL_PREFIX):
        key = clean[len(MEDIA_URL_PREFIX) :]
    else:
        root = media.root()
        as_path = Path(clean)
        if as_path.is_absolute():
            resolved = as_path.resolve()
            if resolved != root and root not in resolved.parents:
                raise ValueError(f"media path escapes the media root: {url}")
            return resolved
        key = clean
    target = media.resolve_path(key)
    if not target.is_file() and "%" in key:
        # A percent-encoded key (a URL built by a client rather than `url_for`).
        decoded = media.resolve_path(unquote(key))
        if decoded.is_file():
            return decoded
    return target


def fetch_media_bytes(
    url: str, max_bytes: int = MAX_IMAGE_BYTES, timeout_ms: int = DOWNLOAD_TIMEOUT_MS
) -> Tuple[bytes, str]:
    """Bytes + content type behind a media URL — local disk for local
    URLs / keys / paths, httpx for real http(s) URLs. Raises on a missing
    file, a non-2xx answer, a transport error or a body past `max_bytes`
    (as `axios.get` does); the caller decides what a failure means.

    Local helper with no TS twin (the hosted build inlines `axios.get`); the
    audio pipeline's clip download can share it."""
    path = _local_media_path(url)
    if path is not None:
        if not path.is_file():
            raise FileNotFoundError(f"media file not found: {url}")
        size = path.stat().st_size
        if size > max_bytes:
            raise MediaTooLargeError(f"maxContentLength size of {max_bytes} exceeded")
        # What the media route would answer with for this file.
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return path.read_bytes(), content_type

    with httpx.Client(follow_redirects=True, timeout=timeout_ms / 1000) as client:
        with client.stream("GET", url) as response:
            if response.status_code < 200 or response.status_code >= 300:
                raise httpx.HTTPStatusError(
                    f"Request failed with status code {response.status_code}",
                    request=response.request,
                    response=response,
                )
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise MediaTooLargeError(f"maxContentLength size of {max_bytes} exceeded")
                chunks.append(chunk)
            return b"".join(chunks), str(response.headers.get("content-type") or "")


class Tier4MediaSource:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.logger = logger
        self._lock = threading.Lock()
        self._loaded = False
        self._media: Optional[dict] = None
        self._error: Optional[BaseException] = None

    def load(self) -> Optional[dict]:
        """The session's media descriptor (`BuddySessionMedia`), fetched once and
        shared by every pipeline. A failed lookup is logged once and re-raised
        to every caller, like the memoised rejected promise upstream."""
        with self._lock:
            if not self._loaded:
                try:
                    from buddy.services.buddy.buddy_session_media import get_buddy_session_media

                    self._media = get_buddy_session_media(self.session_id)
                except Exception as err:  # noqa: BLE001
                    self.logger.warning(
                        "[tier4/MediaSource] session media lookup failed %s",
                        {"sessionId": self.session_id, "error": str(err)},
                    )
                    self._error = err
                self._loaded = True
            if self._error is not None:
                raise self._error
            return self._media

    def download_image(self, url: Optional[str], label: str) -> Optional[DownloadedImage]:
        """Fetch one image through its URL. Returns None (never throws) on a
        failed or empty download — the pipelines turn that into their own
        INSUFFICIENT_DATA error, as the reference's `download()` → False does."""
        if not url:
            return None
        try:
            data, header_type = fetch_media_bytes(url, MAX_IMAGE_BYTES, DOWNLOAD_TIMEOUT_MS)
            if len(data) == 0:
                return None
            media_type = (
                normalise_image_media_type(header_type)
                if header_type.startswith("image/")
                else image_media_type_from_path(url) or "image/jpeg"
            )
            return DownloadedImage(bytes=data, mediaType=media_type)
        except Exception as err:  # noqa: BLE001
            self.logger.warning(
                "[tier4/MediaSource] image download failed %s",
                {"sessionId": self.session_id, "label": label, "error": str(err)},
            )
            return None
