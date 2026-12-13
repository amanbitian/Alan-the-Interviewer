"""Candidate-facing Alan session routes — port of
`server/router/api/alan/sessions/**`, `alan/_ping.ts`, `alan/_self_check.ts`.

Each handler keeps only the wiring its TS counterpart has (auth, identity
check, payload massaging) and calls the ported service by its Python name.
"""
from __future__ import annotations

from alan.timeutil import utc_now

import base64
import binascii
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Annotated, Any, Iterator, Optional
from uuid import UUID

from fastapi import APIRouter, Body, Depends, File, Form, Path, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from alan.api._services import service, tts_service
from alan.api.auth import get_current_user, get_optional_user, require_admin
from alan.api.common import (
    RateLimiterMemory,
    extract_public_ip,
    too_many_requests,
    pick,
    request_ip_candidates,
    require_user_id,
    respond,
    respond_raw,
)
from alan.api.schemas._types import UUID_PATTERN
from alan.api.schemas.alan_sessions import (
    AlanPingResponse,
    AlanSelfCheckResponse,
    CheckAlanSpeechBody,
    CheckAlanSpeechResponse,
    EarlyTranscriptBody,
    EarlyTranscriptResponse,
    CompleteAlanSessionResponse,
    CreateAlanSessionBody,
    CreateAlanSessionResponse,
    GetAlanClaimGraphResponse,
    GetAlanCurrentTurnResponse,
    GetAlanSessionStatusResponse,
    LeaveAlanSessionBody,
    LeaveAlanSessionResponse,
    PostAlanRealtimeTokenResponse,
    PrepareAlanRecordingResponse,
    StartAlanSessionResponse,
    SubmitAlanConsentBody,
    SubmitAlanConsentResponse,
    SubmitAlanDeviceCheckBody,
    SubmitAlanDeviceCheckResponse,
    SubmitAlanFaceSnapshotBody,
    SubmitAlanFaceSnapshotResponse,
    SubmitAlanFeedbackBody,
    SubmitAlanFeedbackResponse,
    SubmitAlanLivenessBody,
    SubmitAlanLivenessResponse,
    SubmitAlanNetworkEnvironmentBody,
    SubmitAlanNetworkEnvironmentResponse,
    SubmitAlanNetworkTelemetryBody,
    SubmitAlanNetworkTelemetryResponse,
    SubmitAlanScreenSnapshotBody,
    SubmitAlanScreenSnapshotResponse,
    SubmitAlanTurnBody,
    SubmitAlanTurnResponse,
    SubmitAlanTurnTimingBody,
    SubmitAlanTurnTimingResponse,
    SubmitAlanUtteranceBody,
    SubmitAlanUtteranceResponse,
    SubmitProctoringEventBody,
    SubmitProctoringEventResponse,
    UploadAlanRecordingResponse,
)
from alan.db import db_session
from alan.errors import BadRequestError, ForbiddenError, NotFoundError, UnauthorizedError
from alan.services.alan import reconnect
from alan.services.alan.mock_interview import (
    MOCK_INTERVIEW_TYPE, MockSetup, create_mock, remaining_ms, retry_mock_feedback, retry_mock_plan, retry_pending,
)

logger = logging.getLogger("alan.api.alan_sessions")

router = APIRouter(prefix="/api", tags=["Alan"])

SessionId = Annotated[str, Path(pattern=UUID_PATTERN)]

# Decoded-image ceiling. Frames arrive at native track resolution (client caps
# at 1920px wide, JPEG q0.92 — typically 200-700KB at 1080p); 2MB leaves
# headroom without turning the route into a general-purpose upload hole.
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024

_DATA_URL_PREFIX = re.compile(r"^data:[^,]*,")


def _decode_base64(raw: str) -> bytes:
    """`Buffer.from(raw, 'base64')` — Node is lenient (ignores invalid chars);
    keep that tolerance but still reject a payload that cannot be decoded."""
    cleaned = re.sub(r"[^A-Za-z0-9+/=_-]", "", raw).replace("-", "+").replace("_", "/")
    cleaned = cleaned.rstrip("=")
    cleaned += "=" * (-len(cleaned) % 4)
    return base64.b64decode(cleaned)


# ── GET /alan/_ping ──────────────────────────────────────────────────────────
@router.get("/alan/_ping")
def alan_ping(request: Request, user: dict = Depends(get_current_user)):
    return respond(AlanPingResponse, {"ok": True}, request=request)


# ── GET /alan/_self-check (admin) ────────────────────────────────────────────
def _time_it(name: str, fn) -> dict[str, Any]:
    started_at = time.time()
    try:
        fn()
        return {"name": name, "status": "ok", "latencyMs": int((time.time() - started_at) * 1000), "detail": None}
    except Exception as err:  # noqa: BLE001 - probe boundary
        return {
            "name": name,
            "status": "fail",
            "latencyMs": int((time.time() - started_at) * 1000),
            # `(err as Error)?.message ?? 'unknown'` — an empty message stays ''
            "detail": str(err),
        }


@router.get("/alan/_self-check")
def alan_self_check(request: Request, user: dict = Depends(require_admin)):
    def chat() -> None:
        service("LlmService").realtime_completion(
            "You return JSON.",
            'Reply with {"ok": true}.',
            {
                "name": "self_check",
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["ok"],
                    "properties": {"ok": {"type": "boolean"}},
                },
            },
        )

    try:
        tts = tts_service()
        tts_name = f"tts_{getattr(tts, 'provider', 'unknown')}"
    except Exception:  # noqa: BLE001
        tts = None
        tts_name = "tts_unknown"

    def tts_probe() -> None:
        if tts is None:
            raise RuntimeError("TextToSpeechService unavailable")
        tts.synthesize("alan check")

    def gcs() -> None:
        # Just exercise the media signing path — sign a URL for a placeholder
        # path. We don't care if the file exists.
        signed = service("MediaService").signed("alan/_self-check.txt", 60)
        if signed is None:
            raise RuntimeError("signed url returned null")

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_chat = pool.submit(_time_it, "openai_chat", chat)
        f_tts = pool.submit(_time_it, tts_name, tts_probe)
        f_gcs = pool.submit(_time_it, "gcs_signed_url", gcs)
        chat_r, tts_r, gcs_r = f_chat.result(), f_tts.result(), f_gcs.result()

    # Local build: there is no Redis — the cache is in-process.
    redis_r = {"name": "redis", "status": "skipped", "latencyMs": 0, "detail": "local build uses an in-process cache"}
    # Dyte probe: skipped — there's no cheap "ping" and the local recorder is the browser.
    dyte_r = {"name": "dyte", "status": "skipped", "latencyMs": 0, "detail": "no-op probe; verify by creating a session"}

    probes = [chat_r, tts_r, redis_r, gcs_r, dyte_r]
    ok = all(p["status"] != "fail" for p in probes)
    return respond(AlanSelfCheckResponse, {"ok": ok, "probes": probes}, request=request)


# ── topic-based mock interviews ─────────────────────────────────────────────
class CreateMockInterviewBody(MockSetup):
    launchId: UUID
    consentSigned: bool


@router.post("/alan/mock-interviews")
def create_mock_interview(body: CreateMockInterviewBody, user: dict = Depends(get_current_user)):
    if not body.consentSigned:
        raise BadRequestError("Consent is required to start the mock interview.")
    setup = MockSetup.model_validate(body.model_dump())
    session = create_mock(require_user_id(user), str(body.launchId), setup)
    return respond_raw({"sessionId": session.id})


@router.get("/alan/mock-interviews/{sessionId}")
def get_mock_interview(sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    sessions = service("SessionService")
    session = sessions.load_for_candidate(sessionId, user_id)
    if session.interview_type != MOCK_INTERVIEW_TYPE:
        raise NotFoundError("Mock interview not found.")
    # Send a duration relative to the current server time, avoiding clock skew
    # between the browser and the interview server on resume.
    return respond_raw({
        **sessions.status_view(session),
        "setup": session.mock_setup,
        "remainingMs": remaining_ms(session),
        "feedback": session.mock_feedback,
        "retryPending": retry_pending(session),
    })


@router.post("/alan/mock-interviews/{sessionId}/retry-feedback")
def retry_mock_interview_feedback(sessionId: SessionId, user: dict = Depends(get_current_user)):
    session = service("SessionService").load_for_candidate(sessionId, require_user_id(user))
    if session.interview_type != MOCK_INTERVIEW_TYPE:
        raise NotFoundError("Mock interview not found.")
    retry_mock_feedback(session.id)
    return respond_raw({"sessionId": session.id})


@router.post("/alan/mock-interviews/{sessionId}/retry-plan")
def retry_mock_interview_plan(sessionId: SessionId, user: dict = Depends(get_current_user)):
    session = service("SessionService").load_for_candidate(sessionId, require_user_id(user))
    if session.interview_type != MOCK_INTERVIEW_TYPE:
        raise NotFoundError("Mock interview not found.")
    retry_mock_plan(session.id)
    return respond_raw({"sessionId": session.id})


# ── POST /alan/sessions ──────────────────────────────────────────────────────
@router.post("/alan/sessions")
def create_alan_session(
    request: Request,
    body: CreateAlanSessionBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    session = service("SessionService").create_session(
        user_id,
        {"submitId": body.submitId, "trackChallengeId": body.trackChallengeId},
        {
            "jobId": body.jobId,
            "roleApplied": body.roleApplied,
            "resumeUrl": body.resumeUrl,
            "linkedinUrl": body.linkedinUrl,
            "browserMetadata": (
                body.browserMetadata.model_dump(exclude_unset=True) if body.browserMetadata is not None else None
            ),
            "applicationData": body.applicationData,
            "consentSigned": body.consentSigned,
        },
    )
    session_id = pick(session, "id")

    # T010: kick off async claim extraction; intentionally not awaited so the
    # API remains non-blocking for the client (errors are logged in the service).
    def _enqueue() -> None:
        try:
            service("ClaimExtractionService").enqueue(session_id)
        except Exception:  # noqa: BLE001
            logger.exception("[Alan] claim extraction enqueue failed session_id=%s", session_id)

    threading.Thread(target=_enqueue, name="alan-claim-enqueue", daemon=True).start()

    return respond(
        CreateAlanSessionResponse,
        {
            "sessionId": session_id,
            "status": pick(session, "status"),
            "interviewType": pick(session, "interviewType"),
            "consentRequirements": {
                "recordingConsentRequired": True,
                "biometricConsentRequired": False,
            },
            "claimExtractionStatus": "processing",
            # Meeting is provisioned later, during startInterview().
            "dyteMeetingId": pick(session, "dyteMeetingId"),
        },
        request=request,
    )


# ── GET /alan/sessions/:sessionId/claim-graph ────────────────────────────────
@router.get("/alan/sessions/{sessionId}/claim-graph")
def get_alan_claim_graph(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    from alan.models.alan import AlanProfileSnapshot
    from alan.repositories.alan.alan_claim_repository import AlanClaimRepository
    from alan.repositories.alan.alan_timeline_issue_repository import AlanTimelineIssueRepository
    from alan.repositories.alan.alan_timeline_node_repository import AlanTimelineNodeRepository

    user_id = require_user_id(user)
    session = service("SessionService").load_for_candidate(sessionId, user_id)
    sid = pick(session, "id")
    with db_session() as s:
        claims = AlanClaimRepository().find_by_session(s, sid)
        snapshot_id = pick(session, "profileSnapshotId")
        snapshot = s.get(AlanProfileSnapshot, snapshot_id) if snapshot_id else None
        nodes = AlanTimelineNodeRepository().find_by_session(s, sid)
        issues = AlanTimelineIssueRepository().find_by_session(s, sid)

        source_types = list((snapshot.source_types if snapshot else None) or [])
        # Weak points: claims flagged `requires_manual_followup_if_unclear`
        # and claims that have not yet been classified post-interview.
        weak_points = []
        for c in claims:
            strategy = c.verification_strategy if isinstance(c.verification_strategy, dict) else None
            if bool(
                (strategy or {}).get("requires_manual_followup_if_unclear")
                or c.status == "unclear"
                or c.status == "inconsistent"
            ):
                weak_points.append(c.claim_id)

        data = {
            "sessionId": sid,
            "userId": pick(session, "userId"),
            "profileSource": {
                "resume_present": "resume" in source_types,
                "linkedin_present": "linkedin" in source_types,
                "application_present": "application_form" in source_types,
            },
            "claims": [
                {
                    "claim_id": c.claim_id,
                    "category": c.category,
                    "subtype": c.subtype,
                    "claim_text": c.claim_text,
                    "normalized": c.normalized,
                    "importance": c.importance,
                }
                for c in claims
            ],
            "chronology": {
                "timelineNodes": [
                    {
                        "node_id": n.node_id,
                        "type": n.type,
                        "label": n.label,
                        "start_date": n.start_date,
                        "end_date": n.end_date,
                    }
                    for n in nodes
                ],
                "timelineIssues": [
                    {
                        "issue_id": i.issue_id,
                        "type": i.type,
                        "severity": i.severity,
                        "description": i.description,
                        "related_node_ids": i.related_node_ids,
                    }
                    for i in issues
                ],
            },
            "weakPoints": weak_points,
        }
    return respond(GetAlanClaimGraphResponse, data, request=request)


# ── POST /alan/sessions/:sessionId/complete (202) ────────────────────────────
@router.post("/alan/sessions/{sessionId}/complete")
def complete_alan_session(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("OrchestratorService").complete_interview(sessionId, user_id)
    return respond(
        CompleteAlanSessionResponse,
        {
            "sessionId": pick(result, "sessionId"),
            "status": pick(result, "status"),
            "estimatedCompletionSeconds": 120,
        },
        status_code=202,
        request=request,
    )


# ── POST /alan/sessions/:sessionId/consent ───────────────────────────────────
@router.post("/alan/sessions/{sessionId}/consent")
def submit_alan_consent(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanConsentBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    session = service("SessionService").record_consent(
        sessionId,
        user_id,
        {
            "recordingConsent": body.recordingConsent,
            "biometricConsent": body.biometricConsent,
            "consentTextVersion": body.consentTextVersion,
        },
        # VE-5061 — captured from the request itself, not the body. The first
        # PUBLIC hop of the X-Forwarded-For chain; null rather than any
        # private/internal address.
        {"ipAddress": extract_public_ip(request_ip_candidates(request))},
    )
    return respond(
        SubmitAlanConsentResponse,
        {"sessionId": pick(session, "id"), "status": pick(session, "status"), "nextStep": "device_check"},
        request=request,
    )


# ── GET /alan/sessions/:sessionId/current_turn ───────────────────────────────
@router.get("/alan/sessions/{sessionId}/current_turn")
def get_alan_current_turn(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    turn = service("OrchestratorService").get_latest_interviewer_turn(sessionId, user_id)
    return respond(
        GetAlanCurrentTurnResponse,
        {
            "turnId": pick(turn, "turnId"),
            "sequenceNum": pick(turn, "sequenceNum"),
            "contentText": pick(turn, "contentText"),
            "ttsAudioUrl": pick(turn, "ttsAudioUrl"),
            "ttsAudioStream": pick(turn, "ttsAudioStream"),
            # `turn?.awaiting ?? 'candidate_response'` (only null/undefined fall back)
            "awaiting": pick(turn, "awaiting") if pick(turn, "awaiting") is not None else "candidate_response",
        },
        request=request,
    )


# ── POST /alan/sessions/:sessionId/device-check ──────────────────────────────
@router.post("/alan/sessions/{sessionId}/device-check")
def submit_alan_device_check(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanDeviceCheckBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    result = service("SessionService").record_device_check(
        sessionId,
        user_id,
        {
            "browser": body.browser,
            "os": body.os,
            "cameraAvailable": body.cameraAvailable,
            "cameraResolution": body.cameraResolution,
            "microphoneAvailable": body.microphoneAvailable,
            "screenShareAvailable": body.screenShareAvailable,
            "networkQuality": body.networkQuality,
        },
    )
    session = pick(result, "session")
    return respond(
        SubmitAlanDeviceCheckResponse,
        {
            "sessionId": pick(session, "id"),
            "status": pick(session, "status"),
            "ready": pick(result, "ready"),
            "missing": pick(result, "missing"),
            "dyteAuthToken": pick(result, "dyteAuthToken"),
        },
        request=request,
    )


# ── POST /alan/sessions/:sessionId/face_snapshot ─────────────────────────────
@router.post("/alan/sessions/{sessionId}/face_snapshot")
def submit_alan_face_snapshot(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanFaceSnapshotBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)

    # Strip a possible `data:image/jpeg;base64,` prefix so the caller can pass
    # raw `FileReader.readAsDataURL` output (same tolerance as utterance).
    raw_image = _DATA_URL_PREFIX.sub("", body.image, count=1)
    try:
        buffer = _decode_base64(raw_image)
    except (binascii.Error, ValueError) as err:
        raise BadRequestError("image is not a valid base64 string") from err
    if len(buffer) == 0:
        raise BadRequestError("image payload is empty")
    if len(buffer) > MAX_SNAPSHOT_BYTES:
        raise BadRequestError("image payload exceeds the snapshot size limit")

    service("SessionService").load_for_candidate(sessionId, user_id)
    captured_at = None
    if body.capturedAt:
        captured_at = datetime.fromisoformat(body.capturedAt.replace("Z", "+00:00"))
        if captured_at.tzinfo is not None:
            from datetime import timezone

            captured_at = captured_at.astimezone(timezone.utc).replace(tzinfo=None)
    artifact = service("FaceSnapshotService").record_snapshot(
        sessionId,
        {
            "buffer": buffer,
            # Normalise `image/jpeg;foo=bar` → `image/jpeg` before the
            # service's allowlist check.
            "mimeType": body.mimeType.lower().split(";")[0].strip(),
            "capturedAt": captured_at,
            "livenessResultId": body.livenessResultId,
        },
    )
    return respond(
        SubmitAlanFaceSnapshotResponse,
        {"accepted": True, "artifactId": pick(artifact, "id")},
        request=request,
    )


# ── POST /alan/sessions/:sessionId/feedback ──────────────────────────────────
@router.post("/alan/sessions/{sessionId}/feedback")
def submit_alan_feedback(
    request: Request,
    sessionId: SessionId,
    body: Optional[SubmitAlanFeedbackBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    body = body or SubmitAlanFeedbackBody()
    user_id = require_user_id(user)
    result = service("SessionService").record_feedback(
        sessionId,
        user_id,
        {"rating": body.rating, "tags": body.tags, "comment": body.comment},
    )
    return respond(
        SubmitAlanFeedbackResponse,
        {
            "feedbackId": pick(result, "feedbackId"),
            "sessionId": pick(result, "sessionId"),
            "createdAt": pick(result, "createdAt"),
        },
        request=request,
    )


# ── POST /alan/sessions/:sessionId/leave ─────────────────────────────────────
@router.post("/alan/sessions/{sessionId}/leave")
def leave_alan_session(
    request: Request,
    sessionId: SessionId,
    body: Optional[LeaveAlanSessionBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    reason = {"reason": body.reason} if body and body.reason else {}
    result = service("OrchestratorService").leave_interview(sessionId, user_id, **reason)
    return respond(LeaveAlanSessionResponse, result, request=request)


# ── POST /alan/sessions/:sessionId/liveness ──────────────────────────────────
@router.post("/alan/sessions/{sessionId}/liveness")
def submit_alan_liveness(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanLivenessBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    service("SessionService").load_for_candidate(sessionId, user_id)
    result = service("LivenessService").record_challenge(
        sessionId,
        {
            "challengeType": body.challengeType,
            "promptId": body.promptId,
            "clientResult": (
                body.clientResult.model_dump(exclude_unset=True) if body.clientResult is not None else None
            ),
        },
    )
    return respond(
        SubmitAlanLivenessResponse,
        {"accepted": True, "serverValidationStatus": "processing", "livenessResultId": pick(result, "id")},
        request=request,
    )


# ── POST /alan/sessions/:sessionId/network_environment ───────────────────────
@router.post("/alan/sessions/{sessionId}/network_environment")
def submit_alan_network_environment(
    request: Request,
    sessionId: SessionId,
    body: Optional[SubmitAlanNetworkEnvironmentBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    body = body or SubmitAlanNetworkEnvironmentBody()
    user_id = require_user_id(user)
    service("NetworkTelemetryService").record_environment(
        sessionId,
        user_id,
        {"macAddress": body.macAddress, "networkType": body.networkType},
        # Captured from the request itself — same extractPublicIp precedent as consent.
        {"ipAddress": extract_public_ip(request_ip_candidates(request))},
    )
    return respond(SubmitAlanNetworkEnvironmentResponse, {"accepted": True}, request=request)


# ── POST /alan/sessions/:sessionId/network_telemetry ─────────────────────────
@router.post("/alan/sessions/{sessionId}/network_telemetry")
def submit_alan_network_telemetry(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanNetworkTelemetryBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    service("NetworkTelemetryService").record_reading(
        sessionId,
        user_id,
        {
            "timestamp": body.timestamp,
            "uploadSpeed": body.uploadSpeed,
            "downloadSpeed": body.downloadSpeed,
            "ping": body.ping,
            "packetLoss": body.packetLoss,
        },
    )
    return respond(SubmitAlanNetworkTelemetryResponse, {"accepted": True}, request=request)


# ── POST /alan/sessions/:sessionId/prepare_recording ─────────────────────────
@router.post("/alan/sessions/{sessionId}/prepare_recording")
def prepare_alan_recording(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("OrchestratorService").prepare_recording(sessionId, user_id)
    return respond(PrepareAlanRecordingResponse, result, request=request)


# ── POST /alan/sessions/:sessionId/proctoring_event ──────────────────────────
@router.post("/alan/sessions/{sessionId}/proctoring_event")
def submit_proctoring_event(
    request: Request,
    sessionId: SessionId,
    body: SubmitProctoringEventBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    service("SessionService").record_proctoring_event(
        sessionId,
        user_id,
        body.eventType,
        body.detail,
        # `req.body.reason ?? undefined` — an explicit null and an absent
        # field both reach the service as "no reason" (None).
        body.reason,
    )
    return respond(SubmitProctoringEventResponse, {"accepted": True}, request=request)


# ── POST /alan/sessions/:sessionId/realtime_token ────────────────────────────
@router.post("/alan/sessions/{sessionId}/realtime_token")
def post_alan_realtime_token(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    # Ownership check — throws if the candidate doesn't own the session.
    session_service = service("SessionService")
    session = session_service.load_for_candidate(sessionId, user_id)
    reconnect.resume(session)  # back in the room after a disconnect: restart the clock

    # Fire-and-forget funnel signal: first STT-token mint per session marks
    # "room entered" (the candidate has actually joined the room).
    def _mark() -> None:
        try:
            session_service.mark_room_entered(sessionId, user_id)
        except Exception:  # noqa: BLE001
            logger.exception("[Alan] mark_room_entered failed session_id=%s", sessionId)

    threading.Thread(target=_mark, name="alan-room-entered", daemon=True).start()
    # userId is what the turn-detection flag is evaluated against.
    result = service("RealtimeTokenService").mint_token(sessionId, user_id)
    return respond(PostAlanRealtimeTokenResponse, result, request=request)


# ── POST /alan/sessions/:sessionId/screen_snapshot ───────────────────────────
@router.post("/alan/sessions/{sessionId}/screen_snapshot")
def submit_alan_screen_snapshot(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanScreenSnapshotBody = Body(...),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)

    # Decoded-image ceiling (`MAX_SNAPSHOT_BYTES`). A full shared screen at
    # ≤1920px wide, JPEG q0.85, is typically 150-600KB; 2MB leaves headroom
    # (same cap as face snapshots).
    raw_image = _DATA_URL_PREFIX.sub("", body.image, count=1)
    try:
        buffer = _decode_base64(raw_image)
    except (binascii.Error, ValueError) as err:
        raise BadRequestError("image is not a valid base64 string") from err
    if len(buffer) == 0:
        raise BadRequestError("image payload is empty")
    if len(buffer) > MAX_SNAPSHOT_BYTES:
        raise BadRequestError("image payload exceeds the snapshot size limit")

    service("SessionService").load_for_candidate(sessionId, user_id)
    captured_at = None
    if body.capturedAt:
        captured_at = datetime.fromisoformat(body.capturedAt.replace("Z", "+00:00"))
        if captured_at.tzinfo is not None:
            from datetime import timezone

            captured_at = captured_at.astimezone(timezone.utc).replace(tzinfo=None)
    artifact = service("FaceSnapshotService").record_screen_snapshot(
        sessionId,
        {
            "buffer": buffer,
            "mimeType": body.mimeType.lower().split(";")[0].strip(),
            "capturedAt": captured_at,
            "sequenceNum": body.sequenceNum,
        },
    )
    return respond(
        SubmitAlanScreenSnapshotResponse,
        {"accepted": True, "artifactId": pick(artifact, "id")},
        request=request,
    )


# ── POST /alan/sessions/:sessionId/start ─────────────────────────────────────
@router.post("/alan/sessions/{sessionId}/start")
def start_alan_session(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("OrchestratorService").start_interview(sessionId, user_id)
    return respond(StartAlanSessionResponse, result, request=request)


# ── GET /alan/sessions/:sessionId/status ─────────────────────────────────────
@router.get("/alan/sessions/{sessionId}/status")
def get_alan_session_status(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("SessionService").get_status(sessionId, user_id)
    return respond(GetAlanSessionStatusResponse, result, request=request)


# ── POST /alan/sessions/:sessionId/retry-plan ────────────────────────────────
# offline_plan 1.11: a failed plan used to leave the candidate on a screen with
# no way forward. "Try again" re-queues preparation. It runs in the request (not
# a background thread), so the status the next poll sees is already "queued".
@router.post("/alan/sessions/{sessionId}/retry-plan")
def retry_alan_session_plan(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    session = service("SessionService").load_for_candidate(sessionId, user_id)
    terminal = {"completed", "failed", "abandoned", "processing"}
    if session.status in terminal:
        raise BadRequestError("This interview can no longer be prepared again.")
    if session.plan_generation_status == "failed":
        service("ClaimExtractionService").enqueue(sessionId)
    result = service("SessionService").get_status(sessionId, user_id)
    return respond(GetAlanSessionStatusResponse, result, request=request)


# ── POST /alan/sessions/:sessionId/turns ─────────────────────────────────────
@router.post("/alan/sessions/{sessionId}/turns")
def submit_alan_turn(
    request: Request,
    sessionId: SessionId,
    body: Optional[SubmitAlanTurnBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    body = body or SubmitAlanTurnBody()
    user_id = require_user_id(user)
    result = service("OrchestratorService").submit_turn(
        sessionId,
        user_id,
        body.transcriptText if body.transcriptText is not None else None,
        {
            "sequenceNum": body.sequenceNum,
            "startedAt": body.startedAt,
            "endedAt": body.endedAt,
            "ttsPlaybackStartedAt": body.ttsPlaybackStartedAt,
            "ttsPlaybackEndedAt": body.ttsPlaybackEndedAt,
            "candidateResponseStartedAt": body.candidateResponseStartedAt,
            "answersTurnId": body.answersTurnId,
            "clientAcknowledged": bool(body.clientAcknowledged),
        },
    )
    if body.inputMode == "typed":
        _mark_typed_answer(sessionId)
    next_turn = pick(result, "nextTurn")
    return respond(
        SubmitAlanTurnResponse,
        # A hold (see OrchestratorService: `isWait` with no next turn) is not the
        # end of the interview — the room keeps listening.
        {
            "turnAccepted": True,
            "nextTurn": next_turn,
            "completeAvailable": next_turn is None and not pick(result, "isWait"),
        },
        request=request,
    )


def _mark_typed_answer(session_id: str) -> None:
    """Local addition: record that the latest answer was typed (the session
    manifest counts them and the report says so; same scoring standard)."""
    from sqlalchemy import select

    from alan.models.alan import AlanInterviewTurn

    try:
        with db_session() as s:
            row = s.scalars(
                select(AlanInterviewTurn)
                .where(AlanInterviewTurn.session_id == session_id, AlanInterviewTurn.role == "candidate")
                .order_by(AlanInterviewTurn.sequence_num.desc()).limit(1)
            ).first()
            if row is not None:
                row.input_mode = "typed"
    except Exception:  # noqa: BLE001 - bookkeeping only
        logger.exception("[Alan] could not mark a typed answer %s", {"sessionId": session_id})


# ── POST /alan/sessions/:sessionId/utterance ─────────────────────────────────
@router.post("/alan/sessions/{sessionId}/utterance")
def submit_alan_utterance(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanUtteranceBody = Body(...),
    user: dict = Depends(get_current_user),
):
    utterance_start = utc_now()
    user_id = require_user_id(user)

    # Strip a possible `data:<media-type>[;params];base64,` prefix so the
    # caller can pass raw `FileReader.readAsDataURL` output. Chrome's
    # MediaRecorder emits `audio/webm;codecs=opus`, so any number of
    # `;`-separated params before the `,` is tolerated.
    raw_audio = _DATA_URL_PREFIX.sub("", body.audio, count=1)
    try:
        buffer = _decode_base64(raw_audio)
    except (binascii.Error, ValueError) as err:
        raise BadRequestError("audio is not a valid base64 string") from err
    if len(buffer) == 0:
        raise BadRequestError("audio payload is empty")

    result = service("OrchestratorService").submit_utterance(
        sessionId,
        user_id,
        {"buffer": buffer, "mimeType": body.mimeType},
        {
            "startedAt": body.startedAt,
            "endedAt": body.endedAt,
            "ttsPlaybackStartedAt": body.ttsPlaybackStartedAt,
            "ttsPlaybackEndedAt": body.ttsPlaybackEndedAt,
            "candidateResponseStartedAt": body.candidateResponseStartedAt,
            "answersTurnId": body.answersTurnId,
            "clientAcknowledged": bool(body.clientAcknowledged),
            "captureId": body.captureId,
            "earlySeq": body.earlySeq,
        },
        utterance_start,
        body.clientTranscript,
        {"supersedesAnswerToTurnId": body.supersedesAnswerToTurnId} if body.supersedesAnswerToTurnId else None,
    )
    next_turn = pick(result, "nextTurn")
    data: dict[str, Any] = {
        "turnAccepted": True,
        "transcript": pick(result, "transcript"),
        "nextTurn": next_turn,
        # A hold (`isWait` with no next turn) is not the end of the interview.
        "completeAvailable": next_turn is None and not pick(result, "isWait"),
    }
    superseded = pick(result, "supersededPreviousAnswer")
    if superseded is not None:
        data["supersededPreviousAnswer"] = superseded
    return respond(SubmitAlanUtteranceResponse, data, request=request)


# ── POST /alan/sessions/:sessionId/early_transcript (local-only) ────────────
# The answer so far, sent at a pause (services/alan/early_transcript.py).
@router.post("/alan/sessions/{sessionId}/early_transcript")
def early_alan_transcript(
    request: Request,
    sessionId: SessionId,
    body: EarlyTranscriptBody = Body(...),
    user: dict = Depends(get_current_user),
):
    from alan.container import Container
    from alan.services.alan.early_transcript import early_transcript_enabled, early_transcripts
    from alan.services.alan.speech_to_text_service import SpeechToTextService
    from alan.services.alan.speech_vocabulary import vocabulary_for_session

    user_id = require_user_id(user)
    session = service("SessionService").load_for_candidate(sessionId, user_id)
    stt = Container.get(SpeechToTextService)
    if pick(session, "status") != "in_progress" or not early_transcript_enabled(stt):
        return respond(EarlyTranscriptResponse, {"text": None}, request=request)
    try:
        buffer = _decode_base64(_DATA_URL_PREFIX.sub("", body.audio, count=1))
    except (binascii.Error, ValueError) as err:
        raise BadRequestError("audio is not a valid base64 string") from err
    text = early_transcripts.hear(
        stt, sessionId, body.captureId, body.seq, buffer, vocabulary_for_session(sessionId)
    ) if buffer else None
    if text:
        # Judge the answer so far now when it looks finished (off unless
        # ALAN_LLM_SPECULATIVE_JUDGE): the result is used only if the real turn
        # would send the model exactly the same input.
        service("OrchestratorService").speculate_judge(session, text)
    return respond(EarlyTranscriptResponse, {"text": text}, request=request)


# ── POST /alan/sessions/:sessionId/speech_check (local-only) ─────────────────
# One spoken sentence from the device check, run through the SAME recognition
# the interview will use. Answers "will Alan actually hear this candidate, and
# how long does recognition take" before the interview starts, not during it.
MAX_SPEECH_CHECK_BYTES = 3 * 1024 * 1024
SPEECH_CHECK_MIN_MATCH = 0.5


def _words(text: Optional[str]) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def speech_match_ratio(expected: Optional[str], heard: Optional[str]) -> Optional[float]:
    """Share of the expected sentence's words that were heard (None when there
    is no expected sentence)."""
    want = _words(expected)
    if not want:
        return None
    got = set(_words(heard))
    return round(sum(1 for w in want if w in got) / len(want), 2)


@router.post("/alan/sessions/{sessionId}/speech_check")
def check_alan_speech(
    request: Request,
    sessionId: SessionId,
    body: CheckAlanSpeechBody = Body(...),
    user: dict = Depends(get_current_user),
):
    from alan.container import Container
    from alan.services.alan.speech_to_text_service import SpeechToTextService

    user_id = require_user_id(user)
    raw_audio = _DATA_URL_PREFIX.sub("", body.audio, count=1)
    try:
        buffer = _decode_base64(raw_audio)
    except (binascii.Error, ValueError) as err:
        raise BadRequestError("audio is not a valid base64 string") from err
    if len(buffer) > MAX_SPEECH_CHECK_BYTES:
        raise BadRequestError("audio payload exceeds the speech check size limit")
    service("SessionService").load_for_candidate(sessionId, user_id)

    stt = Container.get(SpeechToTextService)
    status = stt.status()
    server = None
    if buffer:
        try:
            server = stt.transcribe(buffer, body.mimeType)
        except Exception as err:  # noqa: BLE001 - report it, do not fail the check
            logger.warning("[AlanSpeechCheck] server transcription raised sessionId=%s err=%s", sessionId, err)
    server_text = (pick(server, "text") or "").strip() if server is not None else None
    client_text = (body.clientTranscript or "").strip()

    # Mirror the interview's rule (OrchestratorService.submit_utterance): the
    # server transcript wins when it has text or the browser heard nothing.
    if server_text is not None and (server_text or not client_text):
        heard, heard_by = server_text, "whisper"
    else:
        heard, heard_by = client_text, "browser"

    ratio = speech_match_ratio(body.expectedText, heard)
    problem: Optional[str] = None
    if not heard:
        problem = "nothing_recognized"
    elif ratio is not None and ratio < SPEECH_CHECK_MIN_MATCH:
        problem = "not_understood"
    elif status["provider"] == "whisper" and server is None:
        # Usable only because the browser recognised it; the local model did not run.
        problem = "local_recognition_failed"
    usable = bool(heard) and (ratio is None or ratio >= SPEECH_CHECK_MIN_MATCH)
    logger.info(
        "[AlanSpeechCheck] sessionId=%s provider=%s heardBy=%s usable=%s problem=%s matchRatio=%s sttMs=%s",
        sessionId,
        status["provider"],
        heard_by,
        usable,
        problem,
        ratio,
        pick(server, "latencyMs") if server is not None else None,
    )
    return respond(
        CheckAlanSpeechResponse,
        {
            "provider": status["provider"],
            "usable": usable,
            "problem": problem,
            "heardText": heard,
            "heardBy": heard_by,
            "serverTranscript": server_text,
            "clientTranscript": client_text,
            "matchRatio": ratio,
            "sttLatencyMs": pick(server, "latencyMs") if server is not None else None,
            "audioSeconds": pick(server, "audioSeconds") if server is not None else None,
            "modelLoaded": bool(stt.status()["modelLoaded"]),
        },
        request=request,
    )


# ── POST /alan/sessions/:sessionId/turn_timing (local-only) ──────────────────
# The browser reports, once Alan's reply has started playing, the moments it
# observed for that reply. Telemetry: never an error for the candidate.
@router.post("/alan/sessions/{sessionId}/turn_timing")
def submit_alan_turn_timing(
    request: Request,
    sessionId: SessionId,
    body: SubmitAlanTurnTimingBody = Body(...),
    user: dict = Depends(get_current_user),
):
    from alan.services.alan.local_turn_timing_service import record_client_timing

    user_id = require_user_id(user)
    service("SessionService").load_for_candidate(sessionId, user_id)
    accepted = record_client_timing(
        sessionId,
        body.interviewerTurnId,
        {
            "lastSpeechAt": body.lastSpeechAt,
            "answerSubmittedAt": body.answerSubmittedAt,
            "responseReceivedAt": body.responseReceivedAt,
            "playbackStartedAt": body.playbackStartedAt,
            "playbackVia": body.playbackVia,
            "voiceName": body.voiceName,
            "voiceLocal": body.voiceLocal,
        },
    )
    return respond(SubmitAlanTurnTimingResponse, {"accepted": accepted}, request=request)


# ── GET /alan/sessions/:sessionId/turns/:turnId/tts ──────────────────────────
@router.get("/alan/sessions/{sessionId}/turns/{turnId}/tts")
def stream_alan_turn_tts(
    request: Request,
    sessionId: str = Path(...),
    turnId: str = Path(...),
    user: Optional[dict] = Depends(get_optional_user),
):
    """Audio for an interviewer turn, played by the candidate's <audio> element
    (auth via `?secret_token=` since <audio src> can't set headers).

    Hosted build: streams provider MP3 while teeing it to GCS, and 302s to a
    signed URL once stored. Local build: `TextToSpeechService.synthesize_turn_audio`
    writes the file under the media dir (cached), the turn row is patched with
    the TTS fields, and the file is served. With the `browser` provider
    (`generates_audio == False`) the client speaks the text itself → 204.
    """
    from alan.models.alan import AlanInterviewTurn

    t_start = time.time()
    from alan.security import verify_api_path

    if verify_api_path(request.url.path, request.query_params.get("exp"), request.query_params.get("sig")):
        # Local fix: a URL signed by the server for this exact session and turn
        # (no login token in the URL). The signature stands in for ownership.
        session_id = sessionId
    else:
        if user is None:
            raise UnauthorizedError("Unauthorized")
        user_id = require_user_id(user)
        # Ownership check: only the candidate who owns the session may stream.
        session = service("SessionService").load_for_candidate(sessionId, user_id)
        session_id = pick(session, "id")
    with db_session() as s:
        turn = s.get(AlanInterviewTurn, turnId)
    if turn is None or turn.session_id != session_id:
        raise NotFoundError(f"Turn {turnId} not found for this session")

    media = service("MediaService")

    # Fast path: storage already has the audio (subsequent plays). Redirect.
    if turn.tts_audio_gcs_path:
        signed = media.signed(turn.tts_audio_gcs_path)
        if signed:
            logger.info(
                "[utterance-perf] tts.stream.redirect ms=%s sessionId=%s turnId=%s",
                int((time.time() - t_start) * 1000),
                sessionId,
                turnId,
            )
            return RedirectResponse(signed, status_code=302)

    text = (turn.content_text or "").strip()
    if not text:
        raise NotFoundError("Turn has no text to synthesize")

    tts = tts_service()
    if not getattr(tts, "generates_audio", True):
        # Browser-side speech synthesis: nothing to stream.
        return Response(status_code=204)

    if getattr(tts, "streams_audio", False):
        # Local addition: the cloned voice is streamed sentence by sentence, so
        # the candidate hears the first sentence while the rest is being made.
        streamed = _stream_turn_audio(tts, media, session_id, turnId, text, t_start)
        if streamed is not None:
            return streamed
        return Response(status_code=204)   # the room speaks the text with the browser voice

    try:
        result = tts.synthesize_turn_audio(session_id, turnId, text)
    except Exception as err:  # noqa: BLE001
        # Local fix: a provider failure (e.g. the cloned-voice server is down)
        # must not be a 500; 204 makes the room speak the text itself.
        logger.warning("[Alan] TTS synthesis failed; the browser voice speaks this turn sessionId=%s turnId=%s err=%s",
                       sessionId, turnId, err)
        return Response(status_code=204)
    if not result:
        return Response(status_code=204)
    store_path = pick(result, "gcsPath")
    content_type = pick(result, "contentType") or "audio/mpeg"

    if not pick(result, "cached"):
        # Patch the turn row so the next request hits the redirect fast path.
        try:
            with db_session() as s2:
                row = s2.get(AlanInterviewTurn, turnId)
                if row is not None:
                    row.tts_audio_gcs_path = store_path
                    row.tts_provider = pick(result, "provider")
                    row.tts_model = pick(result, "model")
                    row.tts_duration_ms = pick(result, "ttsDurationMs")
                    row.tts_generated_ms = int((time.time() - t_start) * 1000)
                    row.total_utterance_latency_ms = (
                        int((utc_now() - row.utterance_start).total_seconds() * 1000)
                        if row.utterance_start
                        else None
                    )
            logger.info(
                "[utterance-perf] tts.stream.storeAndPatch totalMs=%s sessionId=%s turnId=%s",
                int((time.time() - t_start) * 1000),
                sessionId,
                turnId,
            )
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[Alan] persisting TTS audio path failed; reviewer playback will lack audio for this turn "
                "sessionId=%s turnId=%s err=%s",
                sessionId,
                turnId,
                err,
            )

    return FileResponse(
        media.resolve_path(store_path),
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


def _stream_turn_audio(tts: Any, media: Any, session_id: str, turn_id: str, text: str, t_start: float):
    """A StreamingResponse of the turn's audio as it is made, or None when the
    voice engine cannot start (the caller answers 204). The finished audio is
    stored and the turn row patched, like the non-streamed path."""
    from fastapi.responses import StreamingResponse

    from alan.models.alan import AlanInterviewTurn
    from alan.services.alan import voice_clone

    try:
        rate, chunks = tts.open_stream(text)
    except Exception as err:  # noqa: BLE001
        logger.warning("[Alan] cloned-voice stream failed to start; the browser voice speaks this turn "
                       "sessionId=%s turnId=%s err=%s", session_id, turn_id, err)
        return None
    store_path = f"{session_id}/tts/{turn_id}.wav"

    def on_complete(wav: bytes) -> None:
        media.upload_stream(store_path, wav, "audio/wav")
        with db_session() as s2:
            row = s2.get(AlanInterviewTurn, turn_id)
            if row is not None:
                row.tts_audio_gcs_path = store_path
                row.tts_provider = getattr(tts, "provider", "clone")
                row.tts_model = "chatterbox"
                row.tts_duration_ms = int(max(0, len(wav) - 44) / (2 * rate) * 1000)
                row.tts_generated_ms = int((time.time() - t_start) * 1000)
        logger.info("[utterance-perf] tts.stream.stored totalMs=%s sessionId=%s turnId=%s",
                    int((time.time() - t_start) * 1000), session_id, turn_id)

    return StreamingResponse(voice_clone.stream_and_store(rate, chunks, on_complete), media_type="audio/wav",
                             headers={"Cache-Control": "no-store"})


# ── POST /alan/sessions/:sessionId/recording (local-only) ────────────────────
@router.post("/alan/sessions/{sessionId}/recording")
def upload_alan_recording(
    request: Request,
    sessionId: SessionId,
    file: UploadFile = File(...),
    append: Optional[str] = Form(None),
    filename: Optional[str] = Form(None),
    user: dict = Depends(get_current_user),
):
    """Local replacement for Dyte cloud recording: the browser's MediaRecorder
    output (full-session webcam recording) is uploaded here. Multipart `file`;
    optional form fields `append` ("true"/"1" → append to `filename`, for
    chunked uploads) and `filename` (stable name across chunks)."""
    user_id = require_user_id(user)
    service("SessionService").load_for_candidate(sessionId, user_id)
    buffer = file.file.read()
    if not buffer:
        raise BadRequestError("recording payload is empty")
    mime_type = (file.content_type or "video/webm").split(";")[0].strip().lower()
    do_append = (append or "").strip().lower() in ("1", "true", "yes", "on")
    result = service("MediaService").upload_recording(
        sessionId, buffer, mime_type, filename=filename or None, append=do_append
    )
    return respond(UploadAlanRecordingResponse, {"accepted": True, **result}, request=request)


# ── GET/POST /challenge/:trackChallengeId/network_probe ──────────────────────
# Lightweight download/upload/ping probe. Challenge-type-agnostic by URL shape,
# but only Alan's per-minute network telemetry capture calls it. Bypasses
# NewResponseBuilder (raw bytes in, raw bytes / plain ack out) — same "raw
# JSON, no DTO validation" precedent as the debug route. The payload is never
# persisted, just timed by the caller.
#
# Rate-limited to 5 requests/minute per `trackChallengeId` (ONE limiter shared
# by GET and POST, as in TS) — the caller's own per-minute cycle makes at most
# 3 calls (ping, download, upload).
NETWORK_PROBE_MAX_PROBE_BYTES = 256 * 1024
NETWORK_PROBE_RAW_LIMIT_BYTES = 512 * 1024  # express.raw({ limit: '512kb' })
_probe_rate_limiter = RateLimiterMemory(points=5, duration_seconds=60)

ProbeTrackChallengeId = Annotated[int, Path(gt=0)]


def _assert_track_challenge_ownership(track_challenge_id: int, user_id: int) -> None:
    from alan.models.platform import Dv2TrackChallenge

    with db_session() as s:
        track_challenge = s.get(Dv2TrackChallenge, track_challenge_id)
        owner = track_challenge.user_id if track_challenge is not None else None
    if track_challenge is None or owner != user_id:
        raise ForbiddenError("You are not permitted to access this challenge attempt.")


def _js_parse_int(value: str) -> Optional[int]:
    """`parseInt(String(x), 10)` — leading integer prefix, else NaN (None)."""
    m = re.match(r"^\s*([+-]?\d+)", value)
    return int(m.group(1)) if m else None


@router.get("/challenge/{trackChallengeId}/network_probe")
def get_network_probe(
    request: Request, trackChallengeId: ProbeTrackChallengeId, user: dict = Depends(get_current_user)
):
    if not _probe_rate_limiter.consume(f"network_probe:{trackChallengeId}"):
        return too_many_requests()
    user_id = require_user_id(user)
    _assert_track_challenge_ownership(trackChallengeId, user_id)
    raw_bytes = request.query_params.get("bytes")
    requested = _js_parse_int(str(raw_bytes if raw_bytes is not None else "0"))
    size = max(0, min(requested, NETWORK_PROBE_MAX_PROBE_BYTES)) if requested is not None else 0
    payload = service("NetworkTelemetryService").probe_download_payload(size)
    return Response(
        content=payload,
        status_code=200,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/challenge/{trackChallengeId}/network_probe")
async def post_network_probe(
    request: Request, trackChallengeId: ProbeTrackChallengeId, user: dict = Depends(get_current_user)
):
    if not _probe_rate_limiter.consume(f"network_probe:{trackChallengeId}"):
        return too_many_requests()
    # Route-local raw parser: only `application/octet-stream` bodies are read
    # as bytes (anything else leaves req.body non-Buffer → bytesReceived 0).
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    body = b""
    is_raw = content_type == "application/octet-stream"
    if is_raw:
        from alan.config import get_properties

        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > NETWORK_PROBE_RAW_LIMIT_BYTES:
            # Local fix: refuse before reading the body, with 413 (was: read it
            # all into memory, then a 500).
            return JSONResponse(status_code=413, content={"error_code": "PAYLOAD_TOO_LARGE", "message": "Payload Too Large"})
        body = await request.body()
        if len(body) > NETWORK_PROBE_RAW_LIMIT_BYTES:
            return JSONResponse(status_code=413, content={"error_code": "PAYLOAD_TOO_LARGE", "message": "Payload Too Large"})
    user_id = require_user_id(user)
    from starlette.concurrency import run_in_threadpool

    await run_in_threadpool(_assert_track_challenge_ownership, trackChallengeId, user_id)
    return JSONResponse(status_code=200, content={"success": True, "data": {"bytesReceived": len(body) if is_raw else 0}})
