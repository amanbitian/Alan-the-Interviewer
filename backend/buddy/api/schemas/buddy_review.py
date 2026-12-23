"""Reviewer (admin) DTOs — port of `server/resources/api/alan/review/**` plus
the DTO classes declared inline in `router/api/buddy/review/[sessionId]/{recording,session}.ts`.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import Field

from buddy.api.schemas._types import (  # noqa: F401
    JBool,
    JDate,
    JInt,
    JNum,
    JStr,
    JStrE,
    Num,
    RequestModel,
    ResponseModel,
    joi_array,
    joi_number,
    joi_string,
)


class BuddyReviewPingResponse(ResponseModel):
    ok: JBool


# ── rescore ──────────────────────────────────────────────────────────────────
class RescoreBuddySessionsBody(RequestModel):
    challengeId: joi_number(integer=True, positive=True) = None
    submitIds: list[JNum] = None


class RescoreBuddySessionsResponse(ResponseModel):
    enqueued: JInt
    sessionIds: list[JStr]


# ── sessions list ────────────────────────────────────────────────────────────
class ListBuddyReviewerSessionsQuery(RequestModel):
    status: JStr = None
    recommendedAction: JStr = None
    userId: joi_number(integer=True, positive=True) = None
    dateFrom: joi_string(iso_date=True) = None
    dateTo: joi_string(iso_date=True) = None
    sortBy: JStr = None
    sortDir: JStr = None
    page: joi_number(integer=True, positive=True) = None
    pageSize: joi_number(integer=True, positive=True) = None
    nameFilter: JStrE = None
    emailFilter: JStrE = None


class BuddyReviewerSessionListItem(ResponseModel):
    sessionId: JStr
    userId: JInt
    candidateName: Optional[JStrE] = None
    email: Optional[JStrE] = None
    status: JStr
    recommendedAction: Optional[JStrE] = None
    recommendationReason: Optional[JStrE] = None
    roleApplied: Optional[JStrE] = None
    durationSeconds: Optional[JInt] = None
    riskFlagCount: JInt
    dispositionCount: JInt
    createdAt: JStr
    completedAt: Optional[JStr] = None
    totalCostUsd: JNum
    jobId: Optional[JInt] = None
    matchingJobName: Optional[JStrE] = None
    matchingJobUrl: Optional[JStrE] = None
    matchingScoreDetailUrl: JStr
    profileSnapshotId: Optional[JStrE] = None


class ListBuddyReviewerSessionsResponse(ResponseModel):
    sessions: list[BuddyReviewerSessionListItem]
    total: JInt
    page: JInt
    pageSize: JInt


# ── single session (inline DTO in session.ts) ────────────────────────────────
class GetBuddyReviewSessionResponse(ResponseModel):
    sessionId: JStr
    userId: JInt
    candidateName: Optional[JStr] = None
    email: Optional[JStr] = None
    status: JStr
    recommendedAction: Optional[JStr] = None
    recommendationReason: Optional[JStr] = None
    roleApplied: Optional[JStr] = None
    durationSeconds: Optional[JInt] = None
    riskFlagCount: JInt
    dispositionCount: JInt
    createdAt: JStr
    completedAt: Optional[JStr] = None


# ── cost ─────────────────────────────────────────────────────────────────────
class BuddyReviewerSessionCostLine(ResponseModel):
    surface: JStr
    callsOrUnits: JNum
    inputTokens: Optional[JNum] = None
    cachedTokens: Optional[JNum] = None
    outputTokens: Optional[JNum] = None
    totalCostUsd: JNum


class GetBuddyReviewerSessionCostResponse(ResponseModel):
    sessionId: JStr
    totalCostUsd: JNum
    brainCostUsd: JNum
    voiceCostUsd: JNum
    recordingCostUsd: JNum
    breakdown: list[BuddyReviewerSessionCostLine]


# ── dispositions ─────────────────────────────────────────────────────────────
class CreateBuddyDispositionBody(RequestModel):
    action: joi_string(valid=('approve_proceed', 'reject', 'escalate', 'request_reinterview', 'request_documentation', 'add_note'))
    notes: JStrE = None
    escalatedTo: JStr = None


class BuddyDispositionItem(ResponseModel):
    dispositionId: JStr
    sessionId: JStr
    action: JStr
    reviewerUserId: JInt
    notes: Optional[JStr] = None
    escalatedTo: Optional[JStr] = None
    createdAt: JStr


class CreateBuddyDispositionResponse(ResponseModel):
    dispositionId: JStr
    sessionId: JStr
    action: JStr
    reviewerUserId: JInt
    createdAt: JStr


class ListBuddyDispositionsResponse(ResponseModel):
    sessionId: JStr
    dispositions: list[BuddyDispositionItem]


# ── face snapshots ───────────────────────────────────────────────────────────
class BuddyReviewFaceSnapshotItem(ResponseModel):
    artifactId: JStr
    imageUrl: Optional[JStr] = None
    capturedAt: Optional[JStr] = None
    uploadedAt: JStr
    sequenceNum: Optional[JInt] = None
    mimeType: JStr
    sizeBytes: Optional[JNum] = None
    gcsPath: JStr
    livenessResultId: Optional[JStr] = None
    challengeType: Optional[JStr] = None
    faceDetected: Optional[JBool] = None
    secondsFromStart: Optional[JInt] = None


class GetBuddyReviewFaceSnapshotsResponse(ResponseModel):
    sessionId: JStr
    snapshots: list[BuddyReviewFaceSnapshotItem]


# ── profile snapshot ─────────────────────────────────────────────────────────
class GetBuddyReviewerProfileSnapshotResponse(ResponseModel):
    sessionId: JStr
    profileSnapshotId: Optional[JStrE] = None
    rawProfile: Optional[dict[str, Any]] = None


# ── recording (inline DTO in recording.ts) ───────────────────────────────────
class GetBuddyReviewRecordingResponse(ResponseModel):
    recordingUrl: Optional[JStr] = None
    recordingStatus: Optional[JStr] = None
    recordingId: Optional[JStr] = None
    durationSeconds: Optional[JInt] = None
    dyteMeetingId: Optional[JStr] = None
    dyteRoomName: Optional[JStr] = None


# ── report ───────────────────────────────────────────────────────────────────
class GetBuddyReviewerReportResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    recommendedAction: Optional[JStr] = None
    report: Optional[dict[str, Any]] = None
    claims: list[Any]
    timeline: dict[str, Any]


# ── summary ──────────────────────────────────────────────────────────────────
class GetBuddyReviewerSummaryResponse(ResponseModel):
    sessionId: JStr
    summaryData: dict[str, Any]
    generatedAt: JStr


# ── transcript ───────────────────────────────────────────────────────────────
class BuddyReviewerTranscriptTurn(ResponseModel):
    turnId: JStr
    sequenceNum: JInt
    role: JStr
    promptId: Optional[JStrE] = None
    questionText: Optional[JStrE] = None
    answerText: Optional[JStrE] = None
    classification: Optional[JStrE] = None
    ttsGeneratedMs: Optional[JInt] = None
    responseStartLatencyMs: Optional[JInt] = None
    episodeLabel: Optional[JStrE] = None
    episodeVideoOffsetMs: Optional[JInt] = None
    audioPlaybackUrl: Optional[JStrE] = None


class GetBuddyReviewerTranscriptResponse(ResponseModel):
    sessionId: JStr
    turns: list[BuddyReviewerTranscriptTurn]
