"""Port of `server/services/alan/MediaService.ts`.

T016 — thin Buddy-facing media store.

Hosted build: a wrapper over `MediaStorageService` (GCS) returning v4 signed
URLs. Local build: objects are files under `properties.media_dir`, addressed
by the same relative "object key" the hosted build used as a GCS path, and
signed URLs are `/api/buddy/media/<path>?exp=&sig=` URLs (HMAC with the JWT
secret, roadmap B6) served by the API layer (`GET /api/buddy/media/{path:path}`).

Object keys locally drop the hosted `buddy/` prefix so every session's media
sits in `media_dir/<sessionId>/...` (tts/, recording/, utterances/,
face_snapshots/).
"""
from __future__ import annotations

import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import IO, Any, BinaryIO, Iterable, Optional, Union

from buddy.config import get_properties
from buddy.security import sign_media_path, sign_media_url

logger = logging.getLogger("buddy.media_service")

MEDIA_URL_PREFIX = "/api/buddy/media/"
LOCAL_BUCKET_NAME = "local"

_EXTENSION_BY_MIME = {
    "audio/webm": "webm",
    "video/webm": "webm",
    "audio/mp4": "m4a",
    "video/mp4": "mp4",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/ogg": "ogg",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


class MediaService:
    DEFAULT_SIGNED_URL_TTL_SECONDS = 60 * 60

    def __init__(self) -> None:
        self.properties = get_properties()

    def _bucket(self) -> str:
        return LOCAL_BUCKET_NAME

    def bucket_name(self) -> str:
        """Bucket Buddy media objects are addressed in — for callers that persist
        the bucket alongside the object key (e.g. `alan_media_artifacts`).
        Locally always "local"."""
        return self._bucket()

    # ── local helpers ────────────────────────────────────────────────────────

    def root(self) -> Path:
        return Path(self.properties.media_dir).resolve()

    def resolve_path(self, path: str) -> Path:
        """Object key → absolute file path, refusing anything that escapes the
        media root (`..`, absolute paths). Used by the media-serving route."""
        root = self.root()
        cleaned = path.lstrip("/")
        target = (root / cleaned).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"media path escapes the media root: {path}")
        return target

    def url_for(self, path: str) -> str:
        return MEDIA_URL_PREFIX + path.lstrip("/")

    def exists(self, path: str) -> bool:
        try:
            return self.resolve_path(path).is_file()
        except ValueError:
            return False

    # ── ported API ───────────────────────────────────────────────────────────

    def upload_stream(
        self,
        path: str,
        readable: Union[bytes, bytearray, IO[bytes], Iterable[bytes]],
        content_type: str,
    ) -> None:
        """Writes a byte stream straight to the store — no buffering. Accepts
        bytes, a binary file object, or an iterable of byte chunks (the Python
        stand-in for a Node Readable)."""
        target = self.resolve_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
        try:
            with open(tmp, "wb") as out:
                if isinstance(readable, (bytes, bytearray, memoryview)):
                    out.write(readable)
                elif hasattr(readable, "read"):
                    shutil.copyfileobj(readable, out)  # type: ignore[arg-type]
                else:
                    for chunk in readable:  # type: ignore[union-attr]
                        if chunk:
                            out.write(chunk if isinstance(chunk, (bytes, bytearray)) else bytes(chunk))
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        logger.debug("[BuddyMedia] stored %s (%s)", path, content_type)

    def upload_buffer(self, path: str, buffer: bytes, content_type: str) -> dict:
        """Stores an in-memory buffer and returns `{gcsPath, signedUrl}`."""
        self.upload_stream(path, bytes(buffer), content_type)
        signed = self.signed(path)
        return {"gcsPath": path, "signedUrl": signed}

    def signed(self, path: str, ttl_seconds: Optional[int] = None) -> Optional[str]:
        """Read URL for an existing object: `/api/buddy/media/<key>?exp=&sig=`,
        HMAC-signed with the JWT secret (B6) and valid for `ttl_seconds`
        (default `BUDDY_MEDIA_URL_TTL_SECONDS`). The media route verifies the
        signature when auth is enabled. Returns None when the object does not
        exist, like a failed signature in the hosted build."""
        try:
            if not self.exists(path):
                raise FileNotFoundError(path)
            return self.signed_url_for(path, ttl_seconds)
        except Exception as err:  # noqa: BLE001
            logger.warning("[BuddyMedia] failed to sign URL %s", {"error": str(err), "path": path})
            return None

    def signed_url_for(self, path: str, ttl_seconds: Optional[int] = None) -> str:
        """Signed media URL without the existence check (the caller just wrote
        the object)."""
        return sign_media_path(path, ttl_seconds)

    @staticmethod
    def sign_url(url: Optional[str], ttl_seconds: Optional[int] = None) -> Optional[str]:
        """Signs a stored `/api/buddy/media/...` URL; other URLs pass through."""
        return sign_media_url(url, ttl_seconds)

    def download(self, path: str) -> BinaryIO:
        """Opens an object for reading (used by post-session passes that need
        the raw recording / audio bytes). Caller closes the file."""
        return open(self.resolve_path(path), "rb")

    # ── local recording uploads (replaces Dyte cloud recording) ─────────────

    def upload_recording(
        self,
        session_id: str,
        buffer: bytes,
        mime_type: str,
        filename: Optional[str] = None,
        append: bool = False,
    ) -> dict:
        """Stores the browser's MediaRecorder output under
        `<sessionId>/recording/`. With `filename` + `append=True` successive
        chunks are appended to the same file (chunked upload). Returns
        `{gcsPath, signedUrl, sizeBytes}`."""
        if not filename:
            filename = f"{int(time.time() * 1000)}-{uuid.uuid4()}.{extension_for_mime(mime_type, 'webm')}"
        filename = os.path.basename(filename)
        path = f"{session_id}/recording/{filename}"
        if append:
            target = self.resolve_path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "ab") as out:
                out.write(buffer)
        else:
            self.upload_stream(path, bytes(buffer), mime_type)
        size = self.resolve_path(path).stat().st_size
        return {"gcsPath": path, "signedUrl": self.signed_url_for(path), "sizeBytes": size}

    def list_recordings(self, session_id: str) -> list[dict]:
        """Recording files stored for a session (oldest first)."""
        directory = self.resolve_path(f"{session_id}/recording")
        if not directory.is_dir():
            return []
        out: list[dict[str, Any]] = []
        for f in sorted(directory.iterdir(), key=lambda p: p.stat().st_mtime):
            if f.is_file() and not f.name.startswith("."):
                rel = f"{session_id}/recording/{f.name}"
                out.append({"gcsPath": rel, "url": self.signed_url_for(rel), "sizeBytes": f.stat().st_size})
        return out


def extension_for_mime(mime_type: str, default: str = "bin") -> str:
    base = (mime_type or "").split(";")[0].strip().lower()
    return _EXTENSION_BY_MIME.get(base, default)
