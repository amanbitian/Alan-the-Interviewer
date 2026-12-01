"""Reviewer (admin) routes — port of `server/router/api/alan/review/**`."""
from __future__ import annotations

from typing import Annotated, Any, Optional

from fastapi import APIRouter, Body, Depends, Path, Request

from alan.api._services import service
from alan.api.auth import reject_admin_without_auth, require_admin
from alan.api.common import iso, parse_query, pick, respond, respond_raw
from alan.api.schemas._types import UUID_PATTERN
from alan.api.schemas.alan_review import (
    AlanReviewPingResponse,
    CreateAlanDispositionBody,
    CreateAlanDispositionResponse,
    GetAlanReviewerProfileSnapshotResponse,
    GetAlanReviewerReportResponse,
    GetAlanReviewerSessionCostResponse,
    GetAlanReviewerSummaryResponse,
    GetAlanReviewerTranscriptResponse,
    GetAlanReviewFaceSnapshotsResponse,
    GetAlanReviewRecordingResponse,
    GetAlanReviewSessionResponse,
    ListAlanDispositionsResponse,
    ListAlanReviewerSessionsQuery,
    ListAlanReviewerSessionsResponse,
    RescoreAlanSessionsBody,
    RescoreAlanSessionsResponse,
)
from alan.errors import BadRequestError, UnauthorizedError

router = APIRouter(prefix="/api", tags=["Alan Reviewer"])

GuidSessionId = Annotated[str, Path(pattern=UUID_PATTERN)]
AnySessionId = Annotated[str, Path(min_length=1)]


# ── GET /alan/review/_ping ───────────────────────────────────────────────────
# TS mounts only `adminAuth` here (no `auth`), so the route always answers 401.
@router.get("/alan/review/_ping")
def alan_review_ping(request: Request, _: None = Depends(reject_admin_without_auth)):
    return respond(AlanReviewPingResponse, {"ok": True}, request=request)


# ── POST /alan/review/rescore ────────────────────────────────────────────────
@router.post("/alan/review/rescore")
def rescore_alan_sessions(
    request: Request,
    body: Optional[RescoreAlanSessionsBody] = Body(None),
    user: dict = Depends(require_admin),
):
    body = body or RescoreAlanSessionsBody()
    if body.challengeId is None and not body.submitIds:
        raise BadRequestError("Provide at least one of challengeId or submitIds")
    params: dict[str, Any] = {}
    if body.challengeId is not None:
        params["challengeId"] = body.challengeId
    if body.submitIds is not None:
        params["submitIds"] = body.submitIds
    result = service("PostSessionPipelineService").enqueue_rescore_for_targets(params)
    return respond(RescoreAlanSessionsResponse, result, request=request)


# ── GET /alan/review/sessions ────────────────────────────────────────────────
@router.get("/alan/review/sessions")
def list_alan_reviewer_sessions(request: Request, user: dict = Depends(require_admin)):
    q = parse_query(ListAlanReviewerSessionsQuery, request)
    result = service("ReviewerService").list_sessions(
        {
            "status": q.status,
            "recommendedAction": q.recommendedAction,
            "userId": q.userId,
            "dateFrom": q.dateFrom,
            "dateTo": q.dateTo,
            "sortBy": q.sortBy,
            "sortDir": q.sortDir,
            "page": q.page,
            "pageSize": q.pageSize,
            "nameFilter": q.nameFilter,
            "emailFilter": q.emailFilter,
        }
    )
    return respond(ListAlanReviewerSessionsResponse, result, request=request)


# ── GET /alan/review/:sessionId/cost ─────────────────────────────────────────
@router.get("/alan/review/{sessionId}/cost")
def get_alan_reviewer_session_cost(request: Request, sessionId: AnySessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_session_cost_breakdown(sessionId)
    return respond(GetAlanReviewerSessionCostResponse, result, request=request)


# ── GET /alan/review/:sessionId/profile_snapshot ─────────────────────────────
@router.get("/alan/review/{sessionId}/profile_snapshot")
def get_alan_reviewer_profile_snapshot(
    request: Request, sessionId: AnySessionId, user: dict = Depends(require_admin)
):
    result = service("ReviewerService").get_profile_snapshot(sessionId)
    return respond(GetAlanReviewerProfileSnapshotResponse, result, request=request)


# ── GET /alan/review/sessions/:sessionId ─────────────────────────────────────
@router.get("/alan/review/sessions/{sessionId}")
def get_alan_review_session(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_session(sessionId)
    return respond(GetAlanReviewSessionResponse, result, request=request)


# ── GET /alan/review/sessions/:sessionId/debug (raw JSON) ────────────────────
@router.get("/alan/review/sessions/{sessionId}/debug")
def get_alan_review_debug(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    """Every internal data structure for a session in one call (session,
    profileSnapshot, plan, brainState, turns+evaluations, riskFlags, claims,
    liveness, auditLog, meta). Raw JSON — no DTO validation, reviewers see full
    internal state. The TS inline handler body lives in ReviewerService.get_debug."""
    return respond_raw(service("ReviewerService").get_debug(sessionId))


# ── POST/GET /alan/review/sessions/:sessionId/dispositions ───────────────────
@router.post("/alan/review/sessions/{sessionId}/dispositions")
def create_alan_disposition(
    request: Request,
    sessionId: GuidSessionId,
    body: CreateAlanDispositionBody = Body(...),
    user: dict = Depends(require_admin),
):
    reviewer_user_id = user.get("userId")
    if not reviewer_user_id:
        raise UnauthorizedError("Missing reviewer identity on token")
    disposition = service("ReviewerService").record_disposition(
        sessionId,
        reviewer_user_id,
        {"action": body.action, "notes": body.notes, "escalatedTo": body.escalatedTo},
    )
    return respond(
        CreateAlanDispositionResponse,
        {
            "dispositionId": pick(disposition, "id"),
            "sessionId": pick(disposition, "sessionId"),
            "action": pick(disposition, "action"),
            "reviewerUserId": pick(disposition, "reviewerUserId"),
            "createdAt": iso(pick(disposition, "createdAt")),
        },
        request=request,
    )


@router.get("/alan/review/sessions/{sessionId}/dispositions")
def list_alan_dispositions(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    dispositions = service("ReviewerService").list_dispositions(sessionId)
    return respond(
        ListAlanDispositionsResponse,
        {
            "sessionId": sessionId,
            "dispositions": [
                {
                    "dispositionId": pick(d, "id"),
                    "sessionId": pick(d, "sessionId"),
                    "action": pick(d, "action"),
                    "reviewerUserId": pick(d, "reviewerUserId"),
                    "notes": pick(d, "notes"),
                    "escalatedTo": pick(d, "escalatedTo"),
                    "createdAt": iso(pick(d, "createdAt")),
                }
                for d in dispositions
            ],
        },
        request=request,
    )


# ── GET /alan/review/sessions/:sessionId/face_snapshots ──────────────────────
@router.get("/alan/review/sessions/{sessionId}/face_snapshots")
def get_alan_review_face_snapshots(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_face_snapshots(sessionId)
    return respond(GetAlanReviewFaceSnapshotsResponse, result, request=request)


# ── GET /alan/review/sessions/:sessionId/recording ───────────────────────────
@router.get("/alan/review/sessions/{sessionId}/recording")
def get_alan_review_recording(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_recording(sessionId)
    return respond(GetAlanReviewRecordingResponse, result, request=request)


# ── GET /alan/review/sessions/:sessionId/report ──────────────────────────────
@router.get("/alan/review/sessions/{sessionId}/report")
def get_alan_reviewer_report(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_report(sessionId)
    return respond(GetAlanReviewerReportResponse, result, request=request)


# ── GET /alan/review/sessions/:sessionId/summary ─────────────────────────────
@router.get("/alan/review/sessions/{sessionId}/summary")
def get_alan_reviewer_summary(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    # The TS inline handler body (404 when no summary row) lives in ReviewerService.get_summary.
    result = service("ReviewerService").get_summary(sessionId)
    return respond(GetAlanReviewerSummaryResponse, result, request=request)


# ── GET /alan/review/sessions/:sessionId/transcript ──────────────────────────
@router.get("/alan/review/sessions/{sessionId}/transcript")
def get_alan_reviewer_transcript(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_transcript(sessionId)
    return respond(GetAlanReviewerTranscriptResponse, result, request=request)
