"""Local stand-ins for the hosted Vetting Engine platform helpers that the
`buddy_interview` use cases call. None of these are Buddy modules (they live in
server/domain/repositories, server/services/acc/helpers, server/services/helpers,
server/services/video, server/services/utils/crypto, server/utils/challenge-icon),
so they are not in the porting module map; each function below is a faithful
port of exactly the method the use cases use, against `buddy.models.platform`.

Every function takes the SQLAlchemy `Session` first (repository style).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import base64
import json
import logging
import os
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.errors import AppError, UnprocessableEntityError
from buddy.models.platform import (
    ChallengeTypeKey,
    Dv2Challenge,
    Dv2ChallengePassScore,
    Dv2ChallengeSubmit,
    Dv2ChallengeType,
    Dv2TrackChallenge,
    Dv2TrackChallengeSession,
    UserListV4,
    VideoRecording,
    VideoRecordingStatus,
    VideoRecordingType,
)

logger = logging.getLogger("buddy.buddy_interview.platform")


class ServerError(AppError):
    """server/domain/errors ServerError (HTTP 500)."""

    status_code = 500
    code = "SERVER_ERROR"


# ── server/utils/challenge-icon ────────────────────────────────────────────
def get_challenge_icon_full_url_by_filename(icon_filename: Optional[str]) -> Optional[str]:
    """`new URL(GCP_PUBLIC_STORAGE_URL)` + `/icon/<file>`. Locally, when no public
    storage URL is configured, icons are served from the media endpoint."""
    if not icon_filename:
        return None
    base = os.environ.get("GCP_PUBLIC_STORAGE_URL")
    if not base:
        return f"/api/buddy/media/icon/{icon_filename}"
    parts = urlsplit(base)
    path = os.path.normpath(os.path.join(parts.path or "/", "icon", icon_filename))
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


# ── Dv2ChallengeTypeRepository ─────────────────────────────────────────────
def get_challenge_type_id_by_type_key(s: Session, type_key: ChallengeTypeKey) -> Optional[int]:
    """getPartialByTypeKey(typeKey, ['challengeTypeId'])."""
    row = s.execute(
        select(Dv2ChallengeType.challenge_type_id)
        .where(Dv2ChallengeType.type_key == type_key.value)
        .limit(1)
    ).first()
    return row[0] if row else None


# ── Dv2ChallengeRepository ─────────────────────────────────────────────────
def get_challenge_by_id(s: Session, challenge_id: Optional[int]) -> Optional[Dv2Challenge]:
    """getPartialByChallengeId."""
    if challenge_id is None:
        return None
    return s.get(Dv2Challenge, challenge_id)


def get_by_challenge_type_id_and_active_true(s: Session, challenge_type_id: int) -> list[Dv2Challenge]:
    return list(
        s.execute(
            select(Dv2Challenge).where(
                Dv2Challenge.challenge_type_id == challenge_type_id, Dv2Challenge.active == 1
            )
        ).scalars()
    )


def get_latest_partial_by_challenge_stable_id_and_active_true(
    s: Session, challenge_stable_id: Any
) -> Optional[Dv2Challenge]:
    return (
        s.execute(
            select(Dv2Challenge)
            .where(Dv2Challenge.active == 1, Dv2Challenge.challenge_stable_id == str(challenge_stable_id))
            .order_by(Dv2Challenge.challenge_id.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )


def get_active_challenge_data(s: Session, challenge_type_id: int) -> list[dict[str, Any]]:
    """getActiveChallengeData — raw rows keyed by the TS aliases. The MySQL
    `CAST(IF(COALESCE(total_cases,0)=0, COALESCE(total_problems,0), total_cases) AS UNSIGNED)`
    maxScore is computed in Python so the query stays portable."""
    rows = s.execute(
        select(
            Dv2Challenge.challenge_id,
            Dv2Challenge.challenge_stable_id,
            Dv2Challenge.challenge_type_id,
            Dv2Challenge.challenge_description,
            Dv2Challenge.challenge_name,
            Dv2Challenge.icon,
            Dv2Challenge.challenge_version_id,
            Dv2ChallengePassScore.id,
            Dv2ChallengePassScore.pass_score,
            Dv2ChallengePassScore.pass_problems,
            Dv2ChallengePassScore.pass_criteria_type,
            Dv2Challenge.is_vetsmith_cloned_flow_id,
            Dv2ChallengeType.type_key,
            Dv2Challenge.total_cases,
            Dv2Challenge.total_problems,
        )
        .select_from(Dv2Challenge)
        .outerjoin(Dv2ChallengePassScore, Dv2Challenge.challenge_id == Dv2ChallengePassScore.challenge_id)
        .outerjoin(Dv2ChallengeType, Dv2Challenge.challenge_type_id == Dv2ChallengeType.challenge_type_id)
        .where(Dv2Challenge.active == 1, Dv2Challenge.challenge_type_id == challenge_type_id)
    ).all()
    out: list[dict[str, Any]] = []
    for r in rows:
        total_cases = r[13] or 0
        total_problems = r[14] or 0
        out.append(
            {
                "challengeId": r[0],
                "challengeStableId": r[1],
                "challengeTypeId": r[2],
                "challengeDescription": r[3],
                "challengeName": r[4],
                "icon": r[5],
                "challengeVersionId": r[6],
                "passScoreId": r[7],
                "passScore": r[8],
                "passProblems": r[9],
                "passCriteriaType": r[10],
                "isVetsmithClonedFlowId": r[11],
                "typeKey": r[12],
                "maxScore": int(total_problems if total_cases == 0 else total_cases),
            }
        )
    return out


# ── Dv2TrackChallengeRepository ────────────────────────────────────────────
def get_track_challenge_by_id(s: Session, track_challenge_id: Optional[int]) -> Optional[Dv2TrackChallenge]:
    if track_challenge_id is None:
        return None
    return s.get(Dv2TrackChallenge, track_challenge_id)


def get_first_track_challenge_by_user_and_challenge_and_bypass(
    s: Session, challenge_id: int, user_id: int, bypass: int
) -> Optional[Dv2TrackChallenge]:
    """getFirstPartialByUserIdAndChallengeIdAndBypassOrderByTrackChallengeIdDesc."""
    return (
        s.execute(
            select(Dv2TrackChallenge)
            .where(
                Dv2TrackChallenge.challenge_id == challenge_id,
                Dv2TrackChallenge.user_id == user_id,
                Dv2TrackChallenge.bypass == bypass,
            )
            .order_by(Dv2TrackChallenge.track_challenge_id.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )


def update_solution_submitted_by_track_challenge(s: Session, track_challenge_id: int) -> None:
    tc = s.get(Dv2TrackChallenge, track_challenge_id)
    if tc is not None:
        tc.solution_submitted = 1


# ── Dv2ChallengeSubmitRepository ───────────────────────────────────────────
def get_challenge_submit_by_id(s: Session, submit_id: Optional[int]) -> Optional[Dv2ChallengeSubmit]:
    if submit_id is None:
        return None
    return s.get(Dv2ChallengeSubmit, submit_id)


def get_challenge_submit_by_user_and_challenge_desc(
    s: Session, challenge_id: int, user_id: int
) -> Optional[Dv2ChallengeSubmit]:
    """getPartialByUserIdAndChallengeIdOrderBySubmitIdDesc(challengeId, userId)."""
    return (
        s.execute(
            select(Dv2ChallengeSubmit)
            .where(Dv2ChallengeSubmit.challenge_id == challenge_id, Dv2ChallengeSubmit.user_id == user_id)
            .order_by(Dv2ChallengeSubmit.submit_id.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )


def get_by_challenge_stable_id_and_bypass_false(
    s: Session, challenge_stable_id: str, user_id: int
) -> Optional[Dv2ChallengeSubmit]:
    stmt = (
        select(Dv2ChallengeSubmit)
        .join(Dv2Challenge, Dv2Challenge.challenge_id == Dv2ChallengeSubmit.challenge_id)
        .where(Dv2Challenge.challenge_stable_id == challenge_stable_id, Dv2ChallengeSubmit.user_id == user_id)
    )
    # `cs.bypass = 0` — only when the local schema maps the column.
    bypass_col = getattr(Dv2ChallengeSubmit, "bypass", None)
    if bypass_col is not None:
        stmt = stmt.where(bypass_col == 0)
    return s.execute(stmt.order_by(Dv2ChallengeSubmit.submit_id.desc()).limit(1)).scalars().first()


# ── Dv2TrackChallengeSessionRepository ─────────────────────────────────────
def get_time_passed_by_track_challenge_for_non_pausable_test(s: Session, track_challenge_id: int) -> int:
    first = (
        s.execute(
            select(Dv2TrackChallengeSession)
            .where(Dv2TrackChallengeSession.track_challenge_id == track_challenge_id)
            .order_by(Dv2TrackChallengeSession.start_at.asc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    if not first or not first.start_at:
        return 0
    # new Duration(startAt, new Date()).seconds() → floor(|diff ms| / 1000)
    return int(abs((utc_now() - first.start_at).total_seconds() * 1000) // 1000)


# ── acc/helpers/StartTrackChallengeSession ─────────────────────────────────
def start_track_challenge_session(params: dict[str, Any]) -> dict[str, Any]:
    """StartTrackChallengeSession.run({trackChallengeId, problemId, checkExisting})."""
    from buddy.db import db_session

    try:
        logger.info(
            "Start track challenge session %s",
            {"trackChallengeId": params.get("trackChallengeId"), "problemId": params.get("problemId")},
        )
        track_challenge_id = params.get("trackChallengeId")
        if not isinstance(track_challenge_id, int):
            raise ValueError("trackChallengeId must be a number")
        problem_id = params.get("problemId")
        with db_session() as s:
            if params.get("checkExisting"):
                # Check for existing session - handle both cases: with problemId and without (null)
                stmt = select(Dv2TrackChallengeSession).where(
                    Dv2TrackChallengeSession.track_challenge_id == track_challenge_id,
                    Dv2TrackChallengeSession.start_at.is_not(None),
                    Dv2TrackChallengeSession.stop_at.is_(None),
                )
                stmt = stmt.where(
                    Dv2TrackChallengeSession.problem_id == problem_id
                    if problem_id
                    else Dv2TrackChallengeSession.problem_id.is_(None)
                )
                existing = s.execute(stmt.limit(1)).scalars().first()
                if existing and existing.track_session_id:
                    return {
                        "trackChallengeId": track_challenge_id,
                        "trackSessionId": existing.track_session_id,
                    }
            # For AI-based vetting without problems, problemId can be null
            row = Dv2TrackChallengeSession(
                track_challenge_id=track_challenge_id,
                problem_id=problem_id or None,
                start_at=utc_now(),
            )
            s.add(row)
            s.flush()
            session_id = row.track_session_id
        logger.info(
            "New track challenge session created successfully for track %s and problem %s",
            track_challenge_id,
            problem_id,
        )
        return {"trackChallengeId": track_challenge_id, "trackSessionId": session_id}
    except Exception as error:  # noqa: BLE001
        raise ServerError("Unable to start session", error) from error


# ── acc/helpers/StopTrackChallengeSession ──────────────────────────────────
def stop_track_challenge_session(params: dict[str, Any]) -> dict[str, Any]:
    """StopTrackChallengeSession.run({trackChallengeId, setBackNull})."""
    from buddy.db import db_session

    logger.info("StopTrackChallengeSession start %s", params)
    track_challenge_id = params.get("trackChallengeId")
    set_back_null = params.get("setBackNull")
    logger.info("[gcs] TRACK_STOP %s", {"trackChallengeId": track_challenge_id})
    with db_session() as s:
        latest = (
            s.execute(
                select(Dv2TrackChallengeSession)
                .where(Dv2TrackChallengeSession.track_challenge_id == track_challenge_id)
                .order_by(Dv2TrackChallengeSession.track_session_id.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        # NB: the TS checks `trackChallengeSession?.trackChallengeId` after selecting only
        # `trackSessionId` (`select: ['trackSessionId']`), so that property is always
        # undefined and the setBackNull branch is NEVER taken there. Reproduced exactly:
        # the selected projection has no trackChallengeId.
        selected_track_challenge_id = None  # not in `select: ['trackSessionId']`
        if set_back_null and selected_track_challenge_id:
            latest.stop_at = None
            logger.info("StopTrackChallengeSession with stopAt updated as null")
            return {"trackChallengeId": track_challenge_id}
        if latest is not None:
            latest.stop_at = utc_now()
        logger.info("StopTrackChallengeSession with stopAt updated as current timestamp")
        return {"trackChallengeId": track_challenge_id}


# ── helpers/GetAlternativeChallengeIdForUser/v1 ────────────────────────────
def get_alternative_challenge_id_for_user(s: Session, user_id: int, challenge_id: int) -> int:
    """Given a challengeId, returns the alternative challengeId (previous versions of the
    given challenge) if the user has taken it, otherwise the most recent version of the
    challenge by stable id; if none exist, the original challengeId."""
    challenge = get_challenge_by_id(s, challenge_id)
    if not challenge or not challenge.challenge_stable_id:
        return challenge_id
    submit = get_by_challenge_stable_id_and_bypass_false(s, challenge.challenge_stable_id, user_id)
    if submit and submit.challenge_id:
        return submit.challenge_id
    latest = get_latest_partial_by_challenge_stable_id_and_active_true(s, challenge.challenge_stable_id)
    return (latest.challenge_id if latest else None) or challenge_id


# ── helpers/GetChallengeStatusForUser ──────────────────────────────────────
class UserChallengeState:
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    GRADING_SOLUTION = "GRADING_SOLUTION"


def get_challenge_status_for_user(s: Session, challenge: dict[str, Any], user_id: int) -> dict[str, Any]:
    """GetChallengeStatusForUserUsecase.run(challenge, userId, isPauseableChallenge=false),
    reduced to the branches reachable for an ALAN_INTERVIEW challenge: the ACC async-grading
    and APT pending-submission branches only apply to those challenge types (and the
    `acc_launch_async_submission` GrowthBook flag defaults off locally)."""
    time_passed_in_sec = 0
    tc = get_first_track_challenge_by_user_and_challenge_and_bypass(s, challenge.get("challengeId"), user_id, 0)
    if not tc or not tc.track_challenge_id:
        # user hasn't attempted challenge. `submitTime` / `submitId` are `undefined`
        # in the TS literal → absent keys here.
        return {
            "challengeDurationInSec": _js_times_60(challenge.get("challengeDuration")),  # in secs
            "timePassedInSec": time_passed_in_sec,
            "state": UserChallengeState.TODO,
            "passed": False,
        }
    if tc.submit_id:
        submit = get_challenge_submit_by_id(s, tc.submit_id)
    else:
        # backwards compatibility - before submit id was added to track challenge
        submit = get_challenge_submit_by_user_and_challenge_desc(s, tc.challenge_id, tc.user_id)

    time_passed_in_sec = get_time_passed_by_track_challenge_for_non_pausable_test(s, tc.track_challenge_id)
    # `challengeSubmit?.challengeDuration * 60`: null duration → 0, missing submit → NaN.
    challenge_duration_in_secs = _js_times_60(submit.challenge_duration) if submit else _NAN

    # JS: `trackChallenge.solutionSubmitted == false && timePassedInSec < challengeDurationInSecs`
    # — `null == false` is false, and any comparison with NaN is false.
    if (
        tc.solution_submitted is not None
        and tc.solution_submitted == 0
        and challenge_duration_in_secs is not _NAN
        and time_passed_in_sec < challenge_duration_in_secs
    ):
        state = UserChallengeState.IN_PROGRESS
    else:
        state = UserChallengeState.COMPLETED

    if submit is None:
        # `Boolean(challengeSubmit.passed)` dereferences null → TypeError (500).
        raise TypeError("Cannot read properties of null (reading 'passed')")

    out: dict[str, Any] = {
        # (the local Dv2ChallengeSubmit model does not map `passed`; absent → falsy)
        "passed": bool(getattr(submit, "passed", None)),
        "state": state,
        "challengeDurationInSec": challenge_duration_in_secs,
        "timePassedInSec": time_passed_in_sec,
    }
    if state == UserChallengeState.COMPLETED:
        out["submitTime"] = submit.submit_time
    out["submitId"] = submit.submit_id
    return out


_NAN = float("nan")


def _js_times_60(value: Any) -> Any:
    """JS `value * 60` for a nullable numeric column: null → 0."""
    return 0 if value is None else value * 60


# ── helpers/UpdateDeveloperStatusService ───────────────────────────────────
def update_developer_status(decoded_jwt: dict[str, Any], grading: Optional[dict[str, Any]] = None) -> bool:
    """Hosted: calls the vetting API `updateDeveloperStatus`. There is no vetting API
    locally, so this only logs (the hosted version also swallows failures → false)."""
    logger.info(
        "calling this.vettingApiService.updateDeveloperStatus with %s (local: no-op)",
        json.dumps({"user": decoded_jwt, "grading": grading}, default=str),
    )
    return False


# ── utils/crypto CryptoService.encrypt (AES-256-CBC, PKCS#7, WebCrypto JWK) ─
def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def crypto_key_options(k: str, iv: bytes) -> dict[str, Any]:
    """CryptoService.keyOptions — only the key and iv vary."""
    return {"kty": "oct", "k": k, "iv": iv, "alg": "A256CBC", "key_ops": ["encrypt", "decrypt"], "ext": True}


def crypto_encrypt(payload: Any, jwk: dict[str, Any]) -> list[int]:
    """CryptoService.encrypt: JSON.stringify(payload) → AES-CBC(key=jwk.k, iv=jwk.iv) →
    byte array. Uses `cryptography` when installed, else a pure-Python AES."""
    key = _b64url_decode(jwk["k"])
    iv = bytes(jwk["iv"])
    data = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    pad = 16 - (len(data) % 16)
    data += bytes([pad]) * pad
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # type: ignore

        enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return list(enc.update(data) + enc.finalize())
    except ImportError:
        return list(_aes_cbc_encrypt(key, iv, data))


# Minimal pure-Python AES (encrypt only) — fallback when `cryptography` is absent.
def _build_sbox() -> list[int]:
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ ((q << 1) | (q >> 7)) ^ ((q << 2) | (q >> 6)) ^ ((q << 3) | (q >> 5)) ^ ((q << 4) | (q >> 4))
        sbox[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


_SBOX = _build_sbox()


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _expand_key(key: bytes) -> list[list[int]]:
    nk = len(key) // 4
    nr = nk + 6
    words = [list(key[4 * i : 4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = list(words[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _xtime(rcon)
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        words.append([words[i - nk][j] ^ t[j] for j in range(4)])
    return [sum(words[4 * r : 4 * r + 4], []) for r in range(nr + 1)]


def _encrypt_block(rk: list[list[int]], block: list[int]) -> list[int]:
    s = [block[i] ^ rk[0][i] for i in range(16)]
    nr = len(rk) - 1
    for rnd in range(1, nr + 1):
        s = [_SBOX[b] for b in s]
        # ShiftRows (column-major state)
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]
        if rnd != nr:
            m = []
            for c in range(4):
                a = s[4 * c : 4 * c + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                m += [a[i] ^ t ^ _xtime(a[i] ^ a[(i + 1) % 4]) for i in range(4)]
            s = m
        s = [s[i] ^ rk[rnd][i] for i in range(16)]
    return s


def _aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    rk = _expand_key(key)
    prev = list(iv)
    out = bytearray()
    for off in range(0, len(data), 16):
        block = [data[off + i] ^ prev[i] for i in range(16)]
        prev = _encrypt_block(rk, block)
        out.extend(prev)
    return bytes(out)


# ── video/InitiateVideoRecordingUsecase + StopRecordingUsecase (local) ──────
def initiate_video_recording(
    type_: VideoRecordingType, reference: int, user_id: int, max_duration_in_sec: Optional[int] = None
) -> dict[str, Any]:
    """Hosted: creates/joins a Dyte meeting and returns its participant token. Locally the
    browser records with MediaRecorder, so this only ensures the `vetting_video_recording`
    row (type + reference) exists and returns a local meeting id. The per-participant
    table (vetting_video_recording_participant) is not ported."""
    from buddy.db import db_session

    with db_session() as s:
        user = s.get(UserListV4, user_id)
        if not user or not user.id:
            raise UnprocessableEntityError("Invalid user id")
        rec = (
            s.execute(
                select(VideoRecording)
                .where(VideoRecording.type == type_.value, VideoRecording.reference == reference)
                .order_by(VideoRecording.id.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        if rec is None or not rec.meeting_id:
            rec = VideoRecording(
                type=type_.value,
                reference=reference,
                meeting_id=f"local-{type_.value}-recording-{reference}",
                status=VideoRecordingStatus.INITIATED.value,
            )
            s.add(rec)
            s.flush()
        return {"token": f"local-{user_id}", "meetingId": rec.meeting_id}


def stop_recording(type_: VideoRecordingType, reference: int) -> None:
    """StopRecordingUsecase.run(type, reference) — local: flips the row status."""
    from buddy.db import db_session

    with db_session() as s:
        rec = (
            s.execute(
                select(VideoRecording)
                .where(VideoRecording.type == type_.value, VideoRecording.reference == reference)
                .order_by(VideoRecording.id.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        if not rec or not rec.meeting_id or not rec.recording_id:
            logger.info("[gcs] ATTEMPTED_TO_STOP_RECORDING_NOT_STARTED type=%s reference=%s", type_.value, reference)
            return
        if rec.status in (
            VideoRecordingStatus.RECORDING_STOPPED.value,
            VideoRecordingStatus.UPLOADED.value,
            VideoRecordingStatus.FAILED.value,
        ):
            logger.info(
                "[gcs] ATTEMPT_TO_STOP_RECORDING_WHEN_ALREADY_STOPPED type=%s reference=%s", type_.value, reference
            )
            return
        rec.status = VideoRecordingStatus.RECORDING_STOPPED.value
        logger.info("[gcs] RECORDING_STOPPED type=%s reference=%s", type_.value, reference)
