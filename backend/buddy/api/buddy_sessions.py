"""Candidate-facing Buddy session routes — port of
`server/router/api/alan/sessions/**`, `buddy/_ping.ts`, `buddy/_self_check.ts`.

Each handler keeps only the wiring its TS counterpart has (auth, identity
check, payload massaging) and calls the ported service by its Python name.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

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
from pydantic import BaseModel

from buddy.api._services import service, tts_service
from buddy.api.auth import get_current_user, get_optional_user, require_admin
from buddy.api.common import (
    RateLimiterMemory,
    extract_public_ip,
    too_many_requests,
    pick,
    request_ip_candidates,
    require_user_id,
    respond,
    respond_raw,
)
from buddy.api.schemas._types import UUID_PATTERN
from buddy.api.schemas.buddy_sessions import (
    BuddyPingResponse,
    BuddySelfCheckResponse,
    CheckBuddySpeechBody,
    CheckBuddySpeechResponse,
    EarlyTranscriptBody,
    EarlyTranscriptResponse,
    CompleteBuddySessionResponse,
    CreateBuddySessionBody,
    CreateBuddySessionResponse,
    GetBuddyClaimGraphResponse,
    GetBuddyCurrentTurnResponse,
    GetBuddySessionStatusResponse,
    LeaveBuddySessionBody,
    LeaveBuddySessionResponse,
    PostBuddyRealtimeTokenResponse,
    PrepareBuddyRecordingResponse,
    StartBuddySessionResponse,
    SubmitBuddyConsentBody,
    SubmitBuddyConsentResponse,
    SubmitBuddyDeviceCheckBody,
    SubmitBuddyDeviceCheckResponse,
    SubmitBuddyFaceSnapshotBody,
    SubmitBuddyFaceSnapshotResponse,
    SubmitBuddyFeedbackBody,
    SubmitBuddyFeedbackResponse,
    SubmitBuddyLivenessBody,
    SubmitBuddyLivenessResponse,
    SubmitBuddyNetworkEnvironmentBody,
    SubmitBuddyNetworkEnvironmentResponse,
    SubmitBuddyNetworkTelemetryBody,
    SubmitBuddyNetworkTelemetryResponse,
    SubmitBuddyScreenSnapshotBody,
    SubmitBuddyScreenSnapshotResponse,
    SubmitBuddyTurnBody,
    SubmitBuddyTurnResponse,
    SubmitBuddyTurnTimingBody,
    SubmitBuddyTurnTimingResponse,
    SubmitBuddyUtteranceBody,
    SubmitBuddyUtteranceResponse,
    SubmitProctoringEventBody,
    SubmitProctoringEventResponse,
    SubmitTechnicalProblemBody,
    SubmitTechnicalProblemResponse,
    UploadBuddyRecordingResponse,
)
from buddy.db import db_session
from buddy.errors import BadRequestError, ForbiddenError, NotFoundError, UnauthorizedError
from buddy.services.buddy import reconnect
from buddy.services.buddy import design_interview
from buddy.services.buddy.blueprint import builder, design_bank
from buddy.services.buddy.blueprint import live as blueprint_live
from buddy.services.buddy.blueprint import sessions as blueprint_sessions
from buddy.services.buddy.mock_interview import (
    MOCK_INTERVIEW_TYPE, MockSetup, create_mock, remaining_ms, retry_mock_feedback, retry_mock_plan, retry_pending,
)

logger = logging.getLogger("buddy.api.buddy_sessions")

router = APIRouter(prefix="/api", tags=["Buddy"])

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


# ── GET /buddy/_ping ──────────────────────────────────────────────────────────
@router.get("/buddy/_ping")
def buddy_ping(request: Request, user: dict = Depends(get_current_user)):
    return respond(BuddyPingResponse, {"ok": True}, request=request)


# ── GET /buddy/_self-check (admin) ────────────────────────────────────────────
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


@router.get("/buddy/_self-check")
def buddy_self_check(request: Request, user: dict = Depends(require_admin)):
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
        tts.synthesize("buddy check")

    def gcs() -> None:
        # Just exercise the media signing path — sign a URL for a placeholder
        # path. We don't care if the file exists.
        signed = service("MediaService").signed("buddy/_self-check.txt", 60)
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
    return respond(BuddySelfCheckResponse, {"ok": ok, "probes": probes}, request=request)


# ── topic-based mock interviews ─────────────────────────────────────────────
class CreateMockInterviewBody(MockSetup):
    launchId: UUID
    consentSigned: bool


@router.post("/buddy/mock-interviews")
def create_mock_interview(body: CreateMockInterviewBody, user: dict = Depends(get_current_user)):
    if not body.consentSigned:
        raise BadRequestError("Consent is required to start the mock interview.")
    setup = MockSetup.model_validate({**body.model_dump(), "designQuestionId": None})
    session = create_mock(require_user_id(user), str(body.launchId), setup)
    return respond_raw({"sessionId": session.id})


class CreateDesignInterviewBody(BaseModel):
    launchId: UUID
    consentSigned: bool
    questionId: str


@router.post("/buddy/design-interviews")
def create_design_interview(body: CreateDesignInterviewBody, user: dict = Depends(get_current_user)):
    """An interview about one question of Design practice. Questions with a full solution use the full interview. The short
    ones keep the small talk of design_interview.py, because a design round needs at least 30 minutes."""
    if not body.consentSigned:
        raise BadRequestError("Consent is required to start the interview.")
    design_interview.load_question(body.questionId)     # 404 for an unknown one
    if full := design_bank.setup_for(body.questionId):
        saved = blueprint_sessions.mock_setup(full, builder.title_of(full), None)
        return respond_raw({"sessionId": create_mock(require_user_id(user), str(body.launchId), saved).id})
    setup = MockSetup.model_validate(design_interview.setup_for(body.questionId))
    return respond_raw({"sessionId": create_mock(require_user_id(user), str(body.launchId), setup).id})


@router.get("/buddy/mock-interviews/{sessionId}")
def get_mock_interview(sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    sessions = service("SessionService")
    session = sessions.load_for_candidate(sessionId, user_id)
    if session.interview_type != MOCK_INTERVIEW_TYPE:
        raise NotFoundError("Mock interview not found.")
    # Send a duration relative to the current server time, avoiding clock skew
    # between the browser and the interview server on resume.
    booking = {}
    setup = session.mock_setup
    if blueprint_live.is_blueprint(setup):
        planned = blueprint_sessions.start_at(setup)
        setup = blueprint_sessions.public_setup(setup)
        booking = {
            "startAt": blueprint_sessions.utc_text(planned),
            "openAt": blueprint_sessions.utc_text(planned and planned - blueprint_sessions.OPENS_BEFORE),
            "bookingState": blueprint_sessions.schedule_state(setup),
            "notes": blueprint_sessions.notes_of(session.id),
        }
    return respond_raw({
        **sessions.status_view(session),
        **booking,
        "setup": setup,
        "remainingMs": remaining_ms(session),
        # "judged" is kept for the extra round only.
        "feedback": session.mock_feedback and {k: v for k, v in session.mock_feedback.items() if k != "judged"},
        "retryPending": retry_pending(session),
    })


@router.post("/buddy/mock-interviews/{sessionId}/retry-feedback")
def retry_mock_interview_feedback(sessionId: SessionId, user: dict = Depends(get_current_user)):
    session = service("SessionService").load_for_candidate(sessionId, require_user_id(user))
    if session.interview_type != MOCK_INTERVIEW_TYPE:
        raise NotFoundError("Mock interview not found.")
    retry_mock_feedback(session.id)
    return respond_raw({"sessionId": session.id})


@router.post("/buddy/mock-interviews/{sessionId}/retry-plan")
def retry_mock_interview_plan(sessionId: SessionId, user: dict = Depends(get_current_user)):
    session = service("SessionService").load_for_candidate(sessionId, require_user_id(user))
    if session.interview_type != MOCK_INTERVIEW_TYPE:
        raise NotFoundError("Mock interview not found.")
    retry_mock_plan(session.id)
    return respond_raw({"sessionId": session.id})


# ── POST /buddy/sessions ──────────────────────────────────────────────────────
@router.post("/buddy/sessions")
def create_buddy_session(
    request: Request,
    body: CreateBuddySessionBody = Body(...),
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
            logger.exception("[Buddy] claim extraction enqueue failed session_id=%s", session_id)

    threading.Thread(target=_enqueue, name="buddy-claim-enqueue", daemon=True).start()

    return respond(
        CreateBuddySessionResponse,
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


# ── GET /buddy/sessions/:sessionId/claim-graph ────────────────────────────────
@router.get("/buddy/sessions/{sessionId}/claim-graph")
def get_buddy_claim_graph(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    from buddy.models.buddy import BuddyProfileSnapshot
    from buddy.repositories.buddy.buddy_claim_repository import BuddyClaimRepository
    from buddy.repositories.buddy.buddy_timeline_issue_repository import BuddyTimelineIssueRepository
    from buddy.repositories.buddy.buddy_timeline_node_repository import BuddyTimelineNodeRepository

    user_id = require_user_id(user)
    session = service("SessionService").load_for_candidate(sessionId, user_id)
    sid = pick(session, "id")
    with db_session() as s:
        claims = BuddyClaimRepository().find_by_session(s, sid)
        snapshot_id = pick(session, "profileSnapshotId")
        snapshot = s.get(BuddyProfileSnapshot, snapshot_id) if snapshot_id else None
        nodes = BuddyTimelineNodeRepository().find_by_session(s, sid)
        issues = BuddyTimelineIssueRepository().find_by_session(s, sid)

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
    return respond(GetBuddyClaimGraphResponse, data, request=request)


# ── POST /buddy/sessions/:sessionId/complete (202) ────────────────────────────
@router.post("/buddy/sessions/{sessionId}/complete")
def complete_buddy_session(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("OrchestratorService").complete_interview(sessionId, user_id)
    return respond(
        CompleteBuddySessionResponse,
        {
            "sessionId": pick(result, "sessionId"),
            "status": pick(result, "status"),
            "estimatedCompletionSeconds": 120,
        },
        status_code=202,
        request=request,
    )


# ── POST /buddy/sessions/:sessionId/consent ───────────────────────────────────
@router.post("/buddy/sessions/{sessionId}/consent")
def submit_buddy_consent(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyConsentBody = Body(...),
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
        SubmitBuddyConsentResponse,
        {"sessionId": pick(session, "id"), "status": pick(session, "status"), "nextStep": "device_check"},
        request=request,
    )


# ── GET /buddy/sessions/:sessionId/current_turn ───────────────────────────────
@router.get("/buddy/sessions/{sessionId}/current_turn")
def get_buddy_current_turn(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    turn = service("OrchestratorService").get_latest_interviewer_turn(sessionId, user_id)
    return respond(
        GetBuddyCurrentTurnResponse,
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


# ── POST /buddy/sessions/:sessionId/device-check ──────────────────────────────
@router.post("/buddy/sessions/{sessionId}/device-check")
def submit_buddy_device_check(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyDeviceCheckBody = Body(...),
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
        SubmitBuddyDeviceCheckResponse,
        {
            "sessionId": pick(session, "id"),
            "status": pick(session, "status"),
            "ready": pick(result, "ready"),
            "missing": pick(result, "missing"),
            "dyteAuthToken": pick(result, "dyteAuthToken"),
        },
        request=request,
    )


# ── POST /buddy/sessions/:sessionId/face_snapshot ─────────────────────────────
@router.post("/buddy/sessions/{sessionId}/face_snapshot")
def submit_buddy_face_snapshot(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyFaceSnapshotBody = Body(...),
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
        SubmitBuddyFaceSnapshotResponse,
        {"accepted": True, "artifactId": pick(artifact, "id")},
        request=request,
    )


# ── POST /buddy/sessions/:sessionId/feedback ──────────────────────────────────
@router.post("/buddy/sessions/{sessionId}/feedback")
def submit_buddy_feedback(
    request: Request,
    sessionId: SessionId,
    body: Optional[SubmitBuddyFeedbackBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    body = body or SubmitBuddyFeedbackBody()
    user_id = require_user_id(user)
    result = service("SessionService").record_feedback(
        sessionId,
        user_id,
        {"rating": body.rating, "tags": body.tags, "comment": body.comment},
    )
    return respond(
        SubmitBuddyFeedbackResponse,
        {
            "feedbackId": pick(result, "feedbackId"),
            "sessionId": pick(result, "sessionId"),
            "createdAt": pick(result, "createdAt"),
        },
        request=request,
    )


# ── POST /buddy/sessions/:sessionId/leave ─────────────────────────────────────
@router.post("/buddy/sessions/{sessionId}/leave")
def leave_buddy_session(
    request: Request,
    sessionId: SessionId,
    body: Optional[LeaveBuddySessionBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    user_id = require_user_id(user)
    reason = {"reason": body.reason} if body and body.reason else {}
    result = service("OrchestratorService").leave_interview(sessionId, user_id, **reason)
    return respond(LeaveBuddySessionResponse, result, request=request)


# ── POST /buddy/sessions/:sessionId/liveness ──────────────────────────────────
@router.post("/buddy/sessions/{sessionId}/liveness")
def submit_buddy_liveness(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyLivenessBody = Body(...),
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
        SubmitBuddyLivenessResponse,
        {"accepted": True, "serverValidationStatus": "processing", "livenessResultId": pick(result, "id")},
        request=request,
    )


# ── POST /buddy/sessions/:sessionId/network_environment ───────────────────────
@router.post("/buddy/sessions/{sessionId}/network_environment")
def submit_buddy_network_environment(
    request: Request,
    sessionId: SessionId,
    body: Optional[SubmitBuddyNetworkEnvironmentBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    body = body or SubmitBuddyNetworkEnvironmentBody()
    user_id = require_user_id(user)
    service("NetworkTelemetryService").record_environment(
        sessionId,
        user_id,
        {"macAddress": body.macAddress, "networkType": body.networkType},
        # Captured from the request itself — same extractPublicIp precedent as consent.
        {"ipAddress": extract_public_ip(request_ip_candidates(request))},
    )
    return respond(SubmitBuddyNetworkEnvironmentResponse, {"accepted": True}, request=request)


# ── POST /buddy/sessions/:sessionId/network_telemetry ─────────────────────────
@router.post("/buddy/sessions/{sessionId}/network_telemetry")
def submit_buddy_network_telemetry(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyNetworkTelemetryBody = Body(...),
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
    return respond(SubmitBuddyNetworkTelemetryResponse, {"accepted": True}, request=request)


# ── POST /buddy/sessions/:sessionId/prepare_recording ─────────────────────────
@router.post("/buddy/sessions/{sessionId}/prepare_recording")
def prepare_buddy_recording(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("OrchestratorService").prepare_recording(sessionId, user_id)
    return respond(PrepareBuddyRecordingResponse, result, request=request)


# ── POST /buddy/sessions/:sessionId/proctoring_event ──────────────────────────
@router.post("/buddy/sessions/{sessionId}/proctoring_event")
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


# ── POST /buddy/sessions/:sessionId/realtime_token ────────────────────────────
@router.post("/buddy/sessions/{sessionId}/realtime_token")
def post_buddy_realtime_token(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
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
            logger.exception("[Buddy] mark_room_entered failed session_id=%s", sessionId)

    threading.Thread(target=_mark, name="buddy-room-entered", daemon=True).start()
    # userId is what the turn-detection flag is evaluated against.
    result = service("RealtimeTokenService").mint_token(sessionId, user_id)
    return respond(PostBuddyRealtimeTokenResponse, result, request=request)


# ── POST /buddy/sessions/:sessionId/screen_snapshot ───────────────────────────
@router.post("/buddy/sessions/{sessionId}/screen_snapshot")
def submit_buddy_screen_snapshot(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyScreenSnapshotBody = Body(...),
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
        SubmitBuddyScreenSnapshotResponse,
        {"accepted": True, "artifactId": pick(artifact, "id")},
        request=request,
    )


# ── POST /buddy/sessions/:sessionId/start ─────────────────────────────────────
@router.post("/buddy/sessions/{sessionId}/start")
def start_buddy_session(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("OrchestratorService").start_interview(sessionId, user_id)
    return respond(StartBuddySessionResponse, result, request=request)


# ── GET /buddy/sessions/:sessionId/status ─────────────────────────────────────
@router.get("/buddy/sessions/{sessionId}/status")
def get_buddy_session_status(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    result = service("SessionService").get_status(sessionId, user_id)
    return respond(GetBuddySessionStatusResponse, result, request=request)


# ── POST /buddy/sessions/:sessionId/retry-plan ────────────────────────────────
# offline_plan 1.11: a failed plan used to leave the candidate on a screen with
# no way forward. "Try again" re-queues preparation. It runs in the request (not
# a background thread), so the status the next poll sees is already "queued".
@router.post("/buddy/sessions/{sessionId}/retry-plan")
def retry_buddy_session_plan(request: Request, sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    session = service("SessionService").load_for_candidate(sessionId, user_id)
    terminal = {"completed", "failed", "abandoned", "processing"}
    if session.status in terminal:
        raise BadRequestError("This interview can no longer be prepared again.")
    if session.plan_generation_status == "failed":
        service("ClaimExtractionService").enqueue(sessionId)
    result = service("SessionService").get_status(sessionId, user_id)
    return respond(GetBuddySessionStatusResponse, result, request=request)


# ── POST /buddy/sessions/:sessionId/turns ─────────────────────────────────────
@router.post("/buddy/sessions/{sessionId}/turns")
def submit_buddy_turn(
    request: Request,
    sessionId: SessionId,
    body: Optional[SubmitBuddyTurnBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    body = body or SubmitBuddyTurnBody()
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
            "heardText": body.heardText,
        },
    )
    if body.inputMode == "typed":
        _mark_typed_answer(sessionId)
    next_turn = pick(result, "nextTurn")
    return respond(
        SubmitBuddyTurnResponse,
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

    from buddy.models.buddy import BuddyInterviewTurn

    try:
        with db_session() as s:
            row = s.scalars(
                select(BuddyInterviewTurn)
                .where(BuddyInterviewTurn.session_id == session_id, BuddyInterviewTurn.role == "candidate")
                .order_by(BuddyInterviewTurn.sequence_num.desc()).limit(1)
            ).first()
            if row is not None:
                row.input_mode = "typed"
    except Exception:  # noqa: BLE001 - bookkeeping only
        logger.exception("[Buddy] could not mark a typed answer %s", {"sessionId": session_id})


# ── POST /buddy/sessions/:sessionId/utterance ─────────────────────────────────
@router.post("/buddy/sessions/{sessionId}/utterance")
def submit_buddy_utterance(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyUtteranceBody = Body(...),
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
            "heardText": body.heardText,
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
    return respond(SubmitBuddyUtteranceResponse, data, request=request)


# ── POST /buddy/sessions/:sessionId/early_transcript (local-only) ────────────
# The answer so far, sent at a pause (services/buddy/early_transcript.py).
@router.post("/buddy/sessions/{sessionId}/early_transcript")
def early_buddy_transcript(
    request: Request,
    sessionId: SessionId,
    body: EarlyTranscriptBody = Body(...),
    user: dict = Depends(get_current_user),
):
    from buddy.container import Container
    from buddy.services.buddy.early_transcript import early_transcript_enabled, early_transcripts
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService, speech_for_session
    from buddy.services.buddy.speech_vocabulary import vocabulary_for_session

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
        speech_for_session(stt, sessionId), sessionId, body.captureId, body.seq, buffer, vocabulary_for_session(sessionId)
    ) if buffer else None
    if text:
        # Judge the answer so far now when it looks finished (off unless
        # BUDDY_LLM_SPECULATIVE_JUDGE): the result is used only if the real turn
        # would send the model exactly the same input.
        service("OrchestratorService").speculate_judge(session, text)
    return respond(EarlyTranscriptResponse, {"text": text}, request=request)


# ── POST /buddy/sessions/:sessionId/speech_check (local-only) ─────────────────
# One spoken sentence from the device check, run through the SAME recognition
# the interview will use. Answers "will Buddy actually hear this candidate, and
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


@router.post("/buddy/sessions/{sessionId}/speech_check")
def check_buddy_speech(
    request: Request,
    sessionId: SessionId,
    body: CheckBuddySpeechBody = Body(...),
    user: dict = Depends(get_current_user),
):
    from buddy.container import Container
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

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
            logger.warning("[BuddySpeechCheck] server transcription raised sessionId=%s err=%s", sessionId, err)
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
        "[BuddySpeechCheck] sessionId=%s provider=%s heardBy=%s usable=%s problem=%s matchRatio=%s sttMs=%s",
        sessionId,
        status["provider"],
        heard_by,
        usable,
        problem,
        ratio,
        pick(server, "latencyMs") if server is not None else None,
    )
    return respond(
        CheckBuddySpeechResponse,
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


# ── POST /buddy/sessions/:sessionId/turn_timing (local-only) ──────────────────
# The browser reports, once Buddy's reply has started playing, the moments it
# observed for that reply. Telemetry: never an error for the candidate.
@router.post("/buddy/sessions/{sessionId}/turn_timing")
def submit_buddy_turn_timing(
    request: Request,
    sessionId: SessionId,
    body: SubmitBuddyTurnTimingBody = Body(...),
    user: dict = Depends(get_current_user),
):
    from buddy.services.buddy.local_turn_timing_service import record_client_timing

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
    return respond(SubmitBuddyTurnTimingResponse, {"accepted": accepted}, request=request)


# ── POST /buddy/sessions/:sessionId/technical_problem (local-only) ────────────
# A microphone or voice failure the browser saw (technical_problems.py). A fault
# in the equipment, so it is never counted as the candidate's behaviour.
@router.post("/buddy/sessions/{sessionId}/technical_problem")
def submit_technical_problem(
    request: Request,
    sessionId: SessionId,
    body: SubmitTechnicalProblemBody = Body(...),
    user: dict = Depends(get_current_user),
):
    from buddy.services.buddy import technical_problems

    user_id = require_user_id(user)
    service("SessionService").load_for_candidate(sessionId, user_id)
    accepted = technical_problems.record(sessionId, user_id, body.kind, body.detail, body.at)
    return respond(SubmitTechnicalProblemResponse, {"accepted": accepted}, request=request)


# ── GET /buddy/sessions/:sessionId/turns/:turnId/tts ──────────────────────────
@router.get("/buddy/sessions/{sessionId}/turns/{turnId}/tts")
def stream_buddy_turn_tts(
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
    from buddy.models.buddy import BuddyInterviewTurn

    t_start = time.time()
    from buddy.security import verify_api_path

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
        turn = s.get(BuddyInterviewTurn, turnId)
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

    from buddy.services.buddy.coach import pronounce

    pronounce.use_words_of(session_id)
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
        logger.warning("[Buddy] TTS synthesis failed; the browser voice speaks this turn sessionId=%s turnId=%s err=%s",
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
                row = s2.get(BuddyInterviewTurn, turnId)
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
                "[Buddy] persisting TTS audio path failed; reviewer playback will lack audio for this turn "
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

    from buddy.models.buddy import BuddyInterviewTurn
    from buddy.services.buddy import voice_clone

    try:
        rate, chunks = tts.open_stream(text)
    except Exception as err:  # noqa: BLE001
        logger.warning("[Buddy] cloned-voice stream failed to start; the browser voice speaks this turn "
                       "sessionId=%s turnId=%s err=%s", session_id, turn_id, err)
        return None
    store_path = f"{session_id}/tts/{turn_id}.wav"

    def on_complete(wav: bytes) -> None:
        media.upload_stream(store_path, wav, "audio/wav")
        with db_session() as s2:
            row = s2.get(BuddyInterviewTurn, turn_id)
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


# ── POST /buddy/sessions/:sessionId/recording (local-only) ────────────────────
@router.post("/buddy/sessions/{sessionId}/recording")
def upload_buddy_recording(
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
    return respond(UploadBuddyRecordingResponse, {"accepted": True, **result}, request=request)


# ── GET/POST /challenge/:trackChallengeId/network_probe ──────────────────────
# Lightweight download/upload/ping probe. Challenge-type-agnostic by URL shape,
# but only Buddy's per-minute network telemetry capture calls it. Bypasses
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
    from buddy.models.platform import Dv2TrackChallenge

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
        from buddy.config import get_properties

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
