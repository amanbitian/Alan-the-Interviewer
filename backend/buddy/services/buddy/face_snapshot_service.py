"""Port of `server/services/alan/FaceSnapshotService.ts`.

VE-5037 — face snapshots for identity verification, and (M5 v4, Nov 2026)
screen snapshots for the screen-recording analysis. Both are per-session
image artifacts in `alan_media_artifacts`, in the same store as the
interview voice notes (`MediaService`), with the capture timestamp encoded
in the object key (epoch ms) and the row's `created_at` as ingest time.

Face snapshots: the candidate UI captures one full webcam frame on every
liveness check — the ~60 s periodic presence check during the interview
plus the identity check on the consent screen — so a reviewer can see the
frame behind each "face visible" claim and the Tier 4 face / background
checks have frames to read. `<sessionId>/face_snapshots/` (hosted:
`buddy/<sessionId>/face_snapshots/` in GCS). `liveness_result_id` points back
at the check the frame belongs to when the client had an id to send.

Screen snapshots: as soon as the candidate shares their screen, the UI
captures the whole shared screen every 10 s for two minutes (12 frames),
which the Tier 4 screen-recording analysis reads instead of the full
interview recording. `<sessionId>/screen_snapshots/` (hosted:
`buddy/<sessionId>/screen_snapshots/`).

Snapshots are signals only — nothing here feeds a verdict directly.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import calendar
import uuid
from datetime import datetime
from typing import Optional, TypedDict

from sqlalchemy import func, select

from buddy.container import Container
from buddy.db import db_session
from buddy.errors import BadRequestError
from buddy.models.buddy.buddy_media_artifact import BuddyMediaArtifact
from buddy.services.buddy.media_service import MediaService
from buddy.services.buddy.types.enums import MediaArtifactType


class FaceSnapshotUpload(TypedDict, total=False):
    buffer: bytes
    mimeType: str
    # Client wallclock when the frame was grabbed (naive UTC). Defaults to now.
    capturedAt: Optional[datetime]
    # `alan_liveness_results.id` of the check this frame was captured for.
    # Omitted when the liveness POST on the same tick failed (or was never
    # made) — the snapshot is still stored, just unlinked.
    livenessResultId: Optional[str]


class ScreenSnapshotUpload(TypedDict, total=False):
    buffer: bytes
    mimeType: str
    # Client wallclock when the frame was grabbed (naive UTC). Defaults to now.
    capturedAt: Optional[datetime]
    # 1-based position in the capture schedule; defaults to the next slot.
    sequenceNum: Optional[int]


EXTENSION_BY_MIME = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


def _epoch_ms(dt: datetime) -> int:
    if dt.tzinfo is not None:
        return int(dt.timestamp() * 1000)
    return calendar.timegm(dt.utctimetuple()) * 1000 + dt.microsecond // 1000


class FaceSnapshotService:
    # Hard per-session ceiling for face snapshots. At the liveness cadence
    # (one frame per ~60 s check) a long interview produces roughly one shot
    # per minute, so the old 20 would silently truncate anything past ~20
    # min. 120 covers a two-hour session — far beyond any real interview —
    # while still stopping a misbehaving client from filling the store.
    # Frames past the ceiling are rejected with 400; the client treats that
    # as "skip this shot".
    MAX_SNAPSHOTS_PER_SESSION = 120
    # 12 scheduled screen frames plus headroom for a screen-share restart.
    MAX_SCREEN_SNAPSHOTS_PER_SESSION = 20

    def __init__(self) -> None:
        self.media = Container.get(MediaService)

    def _count_by_type(self, session_id: str, artifact_type: str) -> int:
        with db_session() as s:
            return int(
                s.execute(
                    select(func.count())
                    .select_from(BuddyMediaArtifact)
                    .where(BuddyMediaArtifact.session_id == session_id, BuddyMediaArtifact.type == artifact_type)
                ).scalar_one()
            )

    def record_snapshot(self, session_id: str, upload: dict) -> BuddyMediaArtifact:
        return self._store(
            session_id,
            {
                "type": MediaArtifactType.SNAPSHOT,
                "folder": "face_snapshots",
                "limit": FaceSnapshotService.MAX_SNAPSHOTS_PER_SESSION,
                "limitMessage": "Face snapshot limit reached for this session",
                "buffer": upload["buffer"],
                "mimeType": upload.get("mimeType"),
                "capturedAt": upload.get("capturedAt"),
                "sequenceNum": None,
                "livenessResultId": upload.get("livenessResultId"),
            },
        )

    def record_screen_snapshot(self, session_id: str, upload: dict) -> BuddyMediaArtifact:
        return self._store(
            session_id,
            {
                "type": MediaArtifactType.SCREEN_SNAPSHOT,
                "folder": "screen_snapshots",
                "limit": FaceSnapshotService.MAX_SCREEN_SNAPSHOTS_PER_SESSION,
                "limitMessage": "Screen snapshot limit reached for this session",
                "buffer": upload["buffer"],
                "mimeType": upload.get("mimeType"),
                "capturedAt": upload.get("capturedAt"),
                "sequenceNum": upload.get("sequenceNum"),
                "livenessResultId": None,
            },
        )

    def _store(self, session_id: str, args: dict) -> BuddyMediaArtifact:
        """`args` = `{type, folder, limit, limitMessage, buffer, mimeType,
        capturedAt, sequenceNum, livenessResultId}` (the TS options object)."""
        mime_type = args.get("mimeType")
        extension = EXTENSION_BY_MIME.get(mime_type or "")
        if not extension:
            raise BadRequestError(f"Unsupported snapshot mime type: {mime_type}")

        artifact_type = args["type"]
        type_value = artifact_type.value if isinstance(artifact_type, MediaArtifactType) else artifact_type
        existing = self._count_by_type(session_id, type_value)
        if existing >= args["limit"]:
            raise BadRequestError(args["limitMessage"])

        buffer: bytes = args["buffer"]
        # `args.capturedAt ?? new Date()`
        captured_at = args.get("capturedAt")
        if captured_at is None:
            captured_at = utc_now()
        # Hosted key: `buddy/<sessionId>/<folder>/...`; the local media dir is
        # already Buddy-only, so the `buddy/` bucket prefix is dropped (same as
        # every other local media path).
        gcs_path = f"{session_id}/{args['folder']}/{_epoch_ms(captured_at)}-{uuid.uuid4()}.{extension}"
        self.media.upload_stream(gcs_path, buffer, mime_type)

        # `args.sequenceNum ?? existing + 1`
        sequence_num = args.get("sequenceNum")
        if sequence_num is None:
            sequence_num = existing + 1
        entity = BuddyMediaArtifact(
            id=str(uuid.uuid4()),
            session_id=session_id,
            type=type_value,
            gcs_bucket=self.media.bucket_name(),
            gcs_path=gcs_path,
            mime_type=mime_type,
            size_bytes=len(buffer),
            sequence_num=sequence_num,
            liveness_result_id=args.get("livenessResultId"),
        )
        with db_session() as s:
            s.add(entity)
        return entity
