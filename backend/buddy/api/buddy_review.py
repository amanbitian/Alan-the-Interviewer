"""Reviewer (admin) routes — port of `server/router/api/alan/review/**`."""
from __future__ import annotations

from typing import Annotated, Any, Optional

from fastapi import APIRouter, Body, Depends, Path, Request

from buddy.api._services import service
from buddy.api.auth import reject_admin_without_auth, require_admin
from buddy.api.common import iso, parse_query, pick, respond, respond_raw
from buddy.api.schemas._types import UUID_PATTERN
from buddy.api.schemas.buddy_review import (
    BuddyReviewPingResponse,
    CreateBuddyDispositionBody,
    CreateBuddyDispositionResponse,
    GetBuddyReviewerProfileSnapshotResponse,
    GetBuddyReviewerReportResponse,
    GetBuddyReviewerSessionCostResponse,
    GetBuddyReviewerSummaryResponse,
    GetBuddyReviewerTranscriptResponse,
    GetBuddyReviewFaceSnapshotsResponse,
    GetBuddyReviewRecordingResponse,
    GetBuddyReviewSessionResponse,
    ListBuddyDispositionsResponse,
    ListBuddyReviewerSessionsQuery,
    ListBuddyReviewerSessionsResponse,
    RescoreBuddySessionsBody,
    RescoreBuddySessionsResponse,
)
from buddy.errors import BadRequestError, UnauthorizedError

router = APIRouter(prefix="/api", tags=["Buddy Reviewer"])

GuidSessionId = Annotated[str, Path(pattern=UUID_PATTERN)]
AnySessionId = Annotated[str, Path(min_length=1)]


# ── GET /buddy/review/_ping ───────────────────────────────────────────────────
# TS mounts only `adminAuth` here (no `auth`), so the route always answers 401.
@router.get("/buddy/review/_ping")
def buddy_review_ping(request: Request, _: None = Depends(reject_admin_without_auth)):
    return respond(BuddyReviewPingResponse, {"ok": True}, request=request)


# ── POST /buddy/review/rescore ────────────────────────────────────────────────
@router.post("/buddy/review/rescore")
def rescore_buddy_sessions(
    request: Request,
    body: Optional[RescoreBuddySessionsBody] = Body(None),
    user: dict = Depends(require_admin),
):
    body = body or RescoreBuddySessionsBody()
    if body.challengeId is None and not body.submitIds:
        raise BadRequestError("Provide at least one of challengeId or submitIds")
    params: dict[str, Any] = {}
    if body.challengeId is not None:
        params["challengeId"] = body.challengeId
    if body.submitIds is not None:
        params["submitIds"] = body.submitIds
    result = service("PostSessionPipelineService").enqueue_rescore_for_targets(params)
    return respond(RescoreBuddySessionsResponse, result, request=request)


# ── GET /buddy/review/sessions ────────────────────────────────────────────────
@router.get("/buddy/review/sessions")
def list_buddy_reviewer_sessions(request: Request, user: dict = Depends(require_admin)):
    q = parse_query(ListBuddyReviewerSessionsQuery, request)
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
    return respond(ListBuddyReviewerSessionsResponse, result, request=request)


# ── GET /buddy/review/:sessionId/cost ─────────────────────────────────────────
@router.get("/buddy/review/{sessionId}/cost")
def get_buddy_reviewer_session_cost(request: Request, sessionId: AnySessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_session_cost_breakdown(sessionId)
    return respond(GetBuddyReviewerSessionCostResponse, result, request=request)


# ── GET /buddy/review/:sessionId/profile_snapshot ─────────────────────────────
@router.get("/buddy/review/{sessionId}/profile_snapshot")
def get_buddy_reviewer_profile_snapshot(
    request: Request, sessionId: AnySessionId, user: dict = Depends(require_admin)
):
    result = service("ReviewerService").get_profile_snapshot(sessionId)
    return respond(GetBuddyReviewerProfileSnapshotResponse, result, request=request)


# ── GET /buddy/review/sessions/:sessionId ─────────────────────────────────────
@router.get("/buddy/review/sessions/{sessionId}")
def get_buddy_review_session(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_session(sessionId)
    return respond(GetBuddyReviewSessionResponse, result, request=request)


# ── GET /buddy/review/sessions/:sessionId/debug (raw JSON) ────────────────────
@router.get("/buddy/review/sessions/{sessionId}/debug")
def get_buddy_review_debug(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    """Every internal data structure for a session in one call (session,
    profileSnapshot, plan, brainState, turns+evaluations, riskFlags, claims,
    liveness, auditLog, meta). Raw JSON — no DTO validation, reviewers see full
    internal state. The TS inline handler body lives in ReviewerService.get_debug."""
    return respond_raw(service("ReviewerService").get_debug(sessionId))


# ── POST/GET /buddy/review/sessions/:sessionId/dispositions ───────────────────
@router.post("/buddy/review/sessions/{sessionId}/dispositions")
def create_buddy_disposition(
    request: Request,
    sessionId: GuidSessionId,
    body: CreateBuddyDispositionBody = Body(...),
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
        CreateBuddyDispositionResponse,
        {
            "dispositionId": pick(disposition, "id"),
            "sessionId": pick(disposition, "sessionId"),
            "action": pick(disposition, "action"),
            "reviewerUserId": pick(disposition, "reviewerUserId"),
            "createdAt": iso(pick(disposition, "createdAt")),
        },
        request=request,
    )


@router.get("/buddy/review/sessions/{sessionId}/dispositions")
def list_buddy_dispositions(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    dispositions = service("ReviewerService").list_dispositions(sessionId)
    return respond(
        ListBuddyDispositionsResponse,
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


# ── GET /buddy/review/sessions/:sessionId/face_snapshots ──────────────────────
@router.get("/buddy/review/sessions/{sessionId}/face_snapshots")
def get_buddy_review_face_snapshots(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_face_snapshots(sessionId)
    return respond(GetBuddyReviewFaceSnapshotsResponse, result, request=request)


# ── GET /buddy/review/sessions/:sessionId/recording ───────────────────────────
@router.get("/buddy/review/sessions/{sessionId}/recording")
def get_buddy_review_recording(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_recording(sessionId)
    return respond(GetBuddyReviewRecordingResponse, result, request=request)


# ── GET /buddy/review/sessions/:sessionId/report ──────────────────────────────
@router.get("/buddy/review/sessions/{sessionId}/report")
def get_buddy_reviewer_report(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_report(sessionId)
    return respond(GetBuddyReviewerReportResponse, result, request=request)


# ── GET /buddy/review/sessions/:sessionId/summary ─────────────────────────────
@router.get("/buddy/review/sessions/{sessionId}/summary")
def get_buddy_reviewer_summary(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    # The TS inline handler body (404 when no summary row) lives in ReviewerService.get_summary.
    result = service("ReviewerService").get_summary(sessionId)
    return respond(GetBuddyReviewerSummaryResponse, result, request=request)


# ── GET /buddy/review/sessions/:sessionId/transcript ──────────────────────────
@router.get("/buddy/review/sessions/{sessionId}/transcript")
def get_buddy_reviewer_transcript(request: Request, sessionId: GuidSessionId, user: dict = Depends(require_admin)):
    result = service("ReviewerService").get_transcript(sessionId)
    return respond(GetBuddyReviewerTranscriptResponse, result, request=request)
