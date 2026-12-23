"""Local equivalent of `DeveloperChallengeSubmissionsService.getBuddySessionMedia`
(server/services/developer/ChallengeSubmissionsService/index.ts, M5 v4).

The media one Buddy session produced, resolved for ONE session by id — what
the post-session M5 v4 fraud stack (Tier 4 deep-media checks) reads
in-process. Session-scoped on purpose: the hosted per-developer endpoint
picks the developer's LATEST active attempt at the challenge, which on a
rescore of an older session would be a different interview's snapshots and
recording.

Hosted build: everything is a 24 h v4 signed GCS URL. Local build: the same
`BuddySessionMedia` dict, with every URL a `/api/buddy/media/<path>` URL for a
file under `properties.media_dir` (`MediaService.signed`, which returns None
for an object that is not on disk — the local twin of "signing failed"):

    {
      "sessionId": str,
      "developerId": int,
      "profilePicUrl": str | None,      # developer_detail.avatar
      "videoRecordingUrl": str | None,  # the session's recording
      "alanInterview": {
        "sessionId": str,
        "faceSnapshots":   [{"imageUrl", "capturedAt"}],                  # capture order
        "candidateAudio":  [{"sequenceNum", "audioUrl", "audioFormat"}],  # turn order
        "screenSnapshots": [{"imageUrl", "capturedAt", "timestampSec"}],  # capture order
      },
    }

Selection and ordering rules are upstream's: artifacts by ingest time
(`created_at` ascending, the repository's order), candidate turns with a
stored recording by `sequence_num`, `capturedAt` recovered from the leading
epoch-ms segment of the object key, and screen-snapshot offsets from the
first frame's capture epoch (falling back to the client sequence number).
"""
from __future__ import annotations

import logging
import math
import re
from typing import Any, List, Optional, Sequence, TypedDict

from sqlalchemy import select

from buddy.container import Container
from buddy.db import db_session
from buddy.old_names import current_media_url
from buddy.services.buddy.media_service import MEDIA_URL_PREFIX, MediaService
from buddy.services.buddy.types.enums import MediaArtifactType, TurnRole

logger = logging.getLogger("buddy.buddy_session_media")

# Every URL the hosted endpoint signs (video, avatar, snapshots, utterance audio).
SIGNED_URL_TTL_SECONDS = 24 * 60 * 60

# Screen-snapshot schedule step (seconds) — what the candidate UI captures at.
SCREEN_SNAPSHOT_INTERVAL_SEC = 10

_JS_MAX_DATE_MS = 8_640_000_000_000_000


class DeveloperBuddyFaceSnapshot(TypedDict):
    imageUrl: Optional[str]
    # Client wallclock at capture, recovered from the object key. None for legacy keys.
    capturedAt: Optional[str]


class DeveloperBuddyCandidateAudio(TypedDict):
    sequenceNum: int
    audioUrl: Optional[str]
    # File extension of the stored audio object (e.g. `webm`).
    audioFormat: Optional[str]


class DeveloperBuddyScreenSnapshot(TypedDict):
    imageUrl: Optional[str]
    capturedAt: Optional[str]
    # Seconds from the first screen snapshot (0, 10, … 110).
    timestampSec: int


class DeveloperBuddyInterviewData(TypedDict):
    sessionId: str
    faceSnapshots: List[DeveloperBuddyFaceSnapshot]
    # Candidate turns that have a stored recording, in turn order.
    candidateAudio: List[DeveloperBuddyCandidateAudio]
    # Shared-screen frames in capture order; empty when screen share never started.
    screenSnapshots: List[DeveloperBuddyScreenSnapshot]


class BuddySessionMedia(TypedDict):
    sessionId: str
    developerId: int
    profilePicUrl: Optional[str]
    videoRecordingUrl: Optional[str]
    alanInterview: DeveloperBuddyInterviewData


def get_buddy_session_media(session_id: str) -> Optional[dict]:
    """The session's media descriptor (`BuddySessionMedia`); None when the
    session does not exist."""
    from buddy.models.platform import DeveloperDetail, VideoRecording, VideoRecordingType
    from buddy.repositories.buddy.buddy_interview_session_repository import BuddyInterviewSessionRepository
    from buddy.repositories.buddy.buddy_interview_turn_repository import BuddyInterviewTurnRepository
    from buddy.repositories.buddy.buddy_media_artifact_repository import BuddyMediaArtifactRepository

    with db_session() as db:
        session = BuddyInterviewSessionRepository().find_by_id(db, session_id)
        if session is None:
            return None

        detail = db.scalars(select(DeveloperDetail).where(DeveloperDetail.user_id == session.user_id).limit(1)).first()
        artifacts = BuddyMediaArtifactRepository()
        snapshots = artifacts.find_by_sessions(db, [session.id], MediaArtifactType.SNAPSHOT)
        screen_snapshots = artifacts.find_by_sessions(db, [session.id], MediaArtifactType.SCREEN_SNAPSHOT)
        turns = BuddyInterviewTurnRepository().find_by_sessions(db, [session.id])
        # The recording row is keyed exactly as the reviewer page keys it
        # (`ReviewerService.get_recording`: type ALAN_INTERVIEW + reference =
        # the session's own track challenge).
        recording = (
            db.scalars(
                select(VideoRecording)
                .where(
                    VideoRecording.type == VideoRecordingType.BUDDY_INTERVIEW.value,
                    VideoRecording.reference == session.track_challenge_id,
                )
                .limit(1)
            ).first()
            if session.track_challenge_id is not None
            else None
        )

    media = Container.get(MediaService)
    # `developer_detail.avatar` — the local model may not carry the column
    # (then every candidate reads "no profile picture" → NO_REFERENCE).
    avatar = getattr(detail, "avatar", None) if detail is not None else None
    return {
        "sessionId": session.id,
        "developerId": session.user_id,
        "profilePicUrl": _sign_profile_pic_url(media, avatar),
        "videoRecordingUrl": _sign_video_recording_url(
            media, recording.recording_url if recording is not None else None, session
        ),
        "alanInterview": build_buddy_interview_data(session, snapshots, turns, screen_snapshots, media=media),
    }


def build_buddy_interview_data(
    session: Any,
    snapshots: Sequence[Any],
    turns: Sequence[Any],
    screen_snapshots: Sequence[Any] = (),
    media: Optional[MediaService] = None,
) -> dict:
    """`buildBuddyInterviewData` — the `alanInterview` block."""
    media = media or Container.get(MediaService)
    face_snapshots = [
        {
            "imageUrl": media.signed(artifact.gcs_path, SIGNED_URL_TTL_SECONDS),
            "capturedAt": captured_at_from_gcs_path(artifact.gcs_path),
        }
        for artifact in snapshots
    ]

    candidate_audio = [
        {
            "sequenceNum": turn.sequence_num,
            "audioUrl": media.signed(turn.audio_gcs_path, SIGNED_URL_TTL_SECONDS),
            "audioFormat": extension_of(turn.audio_gcs_path),
        }
        for turn in turns
        if turn.role == TurnRole.CANDIDATE.value and turn.audio_gcs_path
    ]

    # M5 v4 — the shared-screen frames, in capture order, with their offset
    # from the first frame (the schedule is t = 0, 10, … 110 s; the offset is
    # recovered from the capture epoch in the object key, and from the
    # client's sequence number for a legacy key without one).
    offsets = screen_snapshot_offsets_sec(screen_snapshots)
    screen_snapshot_entries = [
        {
            "imageUrl": media.signed(artifact.gcs_path, SIGNED_URL_TTL_SECONDS),
            "capturedAt": captured_at_from_gcs_path(artifact.gcs_path),
            "timestampSec": offsets[i],
        }
        for i, artifact in enumerate(screen_snapshots)
    ]

    return {
        "sessionId": session.id,
        "faceSnapshots": face_snapshots,
        "candidateAudio": candidate_audio,
        "screenSnapshots": screen_snapshot_entries,
    }


def _sign_profile_pic_url(media: MediaService, avatar: Optional[str]) -> Optional[str]:
    """`signProfilePicUrl`, local form. Hosted: `developer_detail.avatar` is a
    bare file name under `avatar/` in the developers bucket (a value that
    already carries a folder is used as-is) and absolute URLs that are not
    ours pass through unchanged. Local: an absolute http(s) URL or an existing
    `/api/buddy/media/...` URL passes through; anything else is a media key
    (`avatar/<file>` for a bare name) under `media_dir`."""
    value = (avatar or "").strip()
    if not value:
        return None
    if re.match(r"^https?://", value, re.IGNORECASE):
        return value
    value = current_media_url(value)
    if value.startswith(MEDIA_URL_PREFIX):
        # Buddy Tech (B6): a stored media URL is re-signed like every other one.
        return MediaService.sign_url(value, SIGNED_URL_TTL_SECONDS)
    object_key = value if "/" in value else f"avatar/{value}"
    try:
        return media.signed(object_key, SIGNED_URL_TTL_SECONDS) or None
    except Exception as error:  # noqa: BLE001
        logger.warning(
            "[DeveloperChallengeSubmissions] failed to sign profile picture URL %s",
            {"objectKey": object_key, "error": str(error)},
        )
        return None


def _sign_video_recording_url(media: MediaService, url: Optional[str], session: Any) -> Optional[str]:
    """`signVideoRecordingUrl`, local form: the `vetting_video_recording` row's
    URL when it has one (resolved like the reviewer page does: absolute /
    already-routed URLs unchanged, a bare media key through the media route);
    else the browser MediaRecorder upload under `<sessionId>/recording/`
    (`MediaService.upload_recording`) — the newest non-empty file when a
    reconnect left more than one. None until an upload has landed."""
    try:
        if url:
            if url.startswith("http://") or url.startswith("https://") or url.startswith("/"):
                return url
            return media.signed(url, SIGNED_URL_TTL_SECONDS) or None
        recordings = [r for r in media.list_recordings(session.id) if r.get("sizeBytes")]
        return recordings[-1]["url"] if recordings else None
    except Exception as error:  # noqa: BLE001
        logger.warning(
            "[DeveloperChallengeSubmissions] failed to sign recording URL %s",
            {"submitId": getattr(session, "submit_id", None), "error": str(error)},
        )
        return None


def extension_of(gcs_path: str) -> Optional[str]:
    """`<sid>/utterances/<ms>-<uuid>.webm` → `webm`; None when the key has no extension."""
    basename = gcs_path.split("/")[-1]
    dot = basename.rfind(".")
    return basename[dot + 1 :].lower() if dot > 0 else None


def captured_at_from_gcs_path(gcs_path: str) -> Optional[str]:
    """Snapshot keys embed the capture wallclock as a leading epoch-ms segment
    (`<sid>/face_snapshots/<ms>-<uuid>.jpg`) — same parse as
    `ReviewerService._captured_at_from_gcs_path`."""
    epoch_ms = capture_epoch_ms_from_gcs_path(gcs_path)
    return None if epoch_ms is None else _js_iso_from_epoch_ms(epoch_ms)


_CAPTURE_EPOCH_RE = re.compile(r"^([0-9]{10,17})-")


def capture_epoch_ms_from_gcs_path(gcs_path: str) -> Optional[float]:
    basename = (gcs_path or "").split("/")[-1]
    match = _CAPTURE_EPOCH_RE.match(basename)
    if not match:
        return None
    # `Number(match[1])` — a double: 17 digits can exceed 2**53 and round.
    epoch_ms = float(int(match.group(1)))
    return epoch_ms if math.isfinite(epoch_ms) else None


def _js_round(x: float) -> float:
    """`Math.round` — halves round toward +∞."""
    floor = math.floor(x)
    return floor + 1 if x - floor >= 0.5 else floor


def _artifact_field(artifact: Any, ts_key: str, column: str) -> Any:
    """Reads an ORM row (`gcs_path`) or a TS-shaped dict (`gcsPath`)."""
    if isinstance(artifact, dict):
        return artifact.get(ts_key)
    return getattr(artifact, column, None)


def screen_snapshot_offsets_sec(artifacts: Sequence[Any]) -> List[int]:
    """Seconds from the first screen snapshot for each artifact (capture order).
    Read off the capture epoch in the object key; an artifact without one
    falls back to its client sequence number (1 → 0 s, 2 → 10 s, …), else its
    position. Accepts `BuddyMediaArtifact` rows or `{gcsPath, sequenceNum}` dicts."""
    epochs = [capture_epoch_ms_from_gcs_path(_artifact_field(a, "gcsPath", "gcs_path")) for a in artifacts]
    first = next((e for e in epochs if e is not None), None)
    out: List[int] = []
    for i, artifact in enumerate(artifacts):
        epoch = epochs[i]
        if first is not None and epoch is not None:
            out.append(int(max(0, _js_round((epoch - first) / 1000))))
            continue
        sequence_num = _artifact_field(artifact, "sequenceNum", "sequence_num")
        slot = sequence_num - 1 if sequence_num is not None and sequence_num > 0 else i
        out.append(slot * SCREEN_SNAPSHOT_INTERVAL_SEC)
    return out


def _js_iso_from_epoch_ms(epoch_ms: float) -> str:
    """`new Date(epochMs).toISOString()` for any integer ms, including years
    past 9999 (JS uses the expanded `+YYYYYY` form) — and the RangeError JS
    throws for an Invalid Date (|ms| > 8.64e15)."""
    if abs(epoch_ms) > _JS_MAX_DATE_MS:
        raise ValueError("Invalid time value")
    days, ms_of_day = divmod(int(epoch_ms), 86_400_000)
    # civil_from_days (Howard Hinnant), proleptic Gregorian.
    z = days + 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    if m <= 2:
        y += 1
    hh, rem = divmod(ms_of_day, 3_600_000)
    mi, rem = divmod(rem, 60_000)
    ss, ms = divmod(rem, 1000)
    year = f"{y:04d}" if 0 <= y <= 9999 else (f"+{y:06d}" if y > 0 else f"-{-y:06d}")
    return f"{year}-{m:02d}-{d:02d}T{hh:02d}:{mi:02d}:{ss:02d}.{ms:03d}Z"
