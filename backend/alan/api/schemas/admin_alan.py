"""Admin Alan DTOs — port of `server/resources/api/admin/alan/{policies,prompts,monitoring/overview}.ts`
and `server/resources/api/admin/alan_prompts/*.ts`.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import Field

from alan.api.schemas._types import (  # noqa: F401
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


# ── /admin/alan/policies ─────────────────────────────────────────────────────
class AlanPolicyItem(ResponseModel):
    id: JStr
    rulesetId: JStr
    version: JInt
    rules: dict[str, Any]
    description: Optional[JStr] = None
    createdBy: JInt
    isActive: JBool
    createdAt: JStr


class CreateAlanPolicyBody(RequestModel):
    rulesetId: JStr
    version: joi_number(integer=True, min=1) = None
    rules: dict[str, Any]
    description: JStrE = None
    isActive: JBool = None


class ListAlanPoliciesResponse(ResponseModel):
    policies: list[AlanPolicyItem]


class CreateAlanPolicyResponse(ResponseModel):
    policy: AlanPolicyItem


# ── /admin/alan/prompts (prompt library) ─────────────────────────────────────
class AlanPromptItem(ResponseModel):
    id: JStr
    promptId: JStr
    version: JInt
    claimCategory: Optional[JStr] = None
    claimSubtype: Optional[JStr] = None
    interviewStage: JStr
    goal: JStr
    promptText: JStr
    expectedSignalTypes: list[Any]
    followupLogic: Optional[dict[str, Any]] = None
    notes: Optional[JStr] = None
    isActive: JBool
    createdAt: JStr


class CreateAlanPromptBody(RequestModel):
    promptId: JStr
    version: joi_number(integer=True, min=1) = None
    claimCategory: joi_string(valid=('identity', 'education', 'employment', 'credential', 'role_capability')) = None
    claimSubtype: JStr = None
    interviewStage: JStr
    goal: JStr
    promptText: JStr
    expectedSignalTypes: list[JStr]
    followupLogic: dict[str, Any] = None
    notes: JStrE = None
    isActive: JBool = None


class ListAlanPromptsResponse(ResponseModel):
    prompts: list[AlanPromptItem]


class CreateAlanPromptResponse(ResponseModel):
    prompt: AlanPromptItem


# ── /admin/alan/monitoring/overview ──────────────────────────────────────────
class MonitoringRangeDto(ResponseModel):
    from_: JStr = Field(alias="from")
    to: JStr


class OverviewTilesDto(ResponseModel):
    sessionsCreated: JNum
    sessionsStarted: JNum
    sessionsRoomEntered: JNum
    sessionsCompleted: JNum
    sessionsInProgress: JNum
    sessionsProcessing: JNum
    sessionsAbandoned: JNum
    sessionsFailed: JNum
    completionRate: JNum
    passCount: JNum
    recruiterReviewCount: JNum
    fraudOpsCount: JNum
    passRate: JNum
    avgDurationSeconds: Optional[JNum] = None
    p75DurationSeconds: Optional[JNum] = None
    avgCostUsd: JNum
    totalCostUsd: JNum
    scaffoldFallbackCount: JNum
    feedbackSubmittedCount: JNum


class FunnelStageDto(ResponseModel):
    key: JStr
    label: JStr
    count: JNum
    instrumented: JBool


class CostLineItemDto(ResponseModel):
    surface: JStr
    callsOrUnits: JNum
    inputTokens: Optional[JNum] = None
    cachedTokens: Optional[JNum] = None
    outputTokens: Optional[JNum] = None
    totalCostUsd: JNum
    avgCostPerSession: JNum


class CostTrendPointDto(ResponseModel):
    date: JStr
    sessions: JNum
    totalCostUsd: JNum
    avgCostPerSession: JNum


class CostByJobDto(ResponseModel):
    jobId: Optional[JNum] = None
    sessionsStarted: JNum
    sessionsCompleted: JNum
    sessionsInProgress: JNum
    totalCostUsd: JNum
    avgCostPerSession: JNum


class LatencyTrendPointDto(ResponseModel):
    date: JStr
    model: JStr
    avgMs: JNum
    calls: JNum


class LatencyByCallTypeDto(ResponseModel):
    callType: JStr
    callCount: JNum
    errorRate: JNum
    cacheHitRate: JNum
    p50Ms: Optional[JNum] = None
    p95Ms: Optional[JNum] = None
    avgMs: Optional[JNum] = None


class TokenUsageByCallTypeDto(ResponseModel):
    callType: JStr
    callCount: JNum
    inputTokens: JNum
    cachedTokens: JNum
    outputTokens: JNum
    inputCostUsd: JNum
    outputCostUsd: JNum
    totalCostUsd: JNum


class CandidateAnswerBucketDto(ResponseModel):
    key: JStr
    label: JStr
    count: JNum
    pct: JNum


class TtsLatencyByProviderDto(ResponseModel):
    provider: JStr
    turns: JNum
    avgTtsGeneratedMs: Optional[JNum] = None
    ttsCharacters: JNum
    estimatedCostUsd: JNum


class VoiceLatencyDto(ResponseModel):
    avgTtsGeneratedMs: Optional[JNum] = None
    avgTtsDeliveryMs: Optional[JNum] = None
    avgAiToHumanMs: Optional[JNum] = None
    p95AiToHumanMs: Optional[JNum] = None
    avgHumanToAiMs: Optional[JNum] = None
    p95HumanToAiMs: Optional[JNum] = None
    p95TtsGeneratedMs: Optional[JNum] = None
    ttsByProvider: list[TtsLatencyByProviderDto]
    candidateAnswerBuckets: list[CandidateAnswerBucketDto]
    avgTurnsPerInterview: Optional[JNum] = None


class OperationalIssueDto(ResponseModel):
    category: JStr
    count: JNum
    description: JStr


class FeedbackRatingBucketDto(ResponseModel):
    rating: JNum
    count: JNum


class FeedbackTagCountDto(ResponseModel):
    tag: JStr
    count: JNum


class FeedbackCommentDto(ResponseModel):
    sessionId: JStr
    rating: Optional[JNum] = None
    comment: JStr
    createdAt: JStr
    matchingScoreDetailUrl: JStr


class FeedbackOverviewDto(ResponseModel):
    totalResponses: JNum
    totalRatings: JNum
    avgRating: Optional[JNum] = None
    distribution: list[FeedbackRatingBucketDto]
    topTags: list[FeedbackTagCountDto]
    recentComments: list[FeedbackCommentDto]


class MonitoringOverviewBody(RequestModel):
    from_: JStr = Field(alias="from")
    to: JStr


class MonitoringOverviewResponseDto(ResponseModel):
    range: MonitoringRangeDto
    generatedAt: JStr
    tiles: OverviewTilesDto
    funnel: list[FunnelStageDto]
    costBreakdown: list[CostLineItemDto]
    costTrend: list[CostTrendPointDto]
    costByJob: list[CostByJobDto]
    latencyTrendByModel: list[LatencyTrendPointDto]
    latencyByCallType: list[LatencyByCallTypeDto]
    tokenUsage: list[TokenUsageByCallTypeDto]
    voiceLatency: VoiceLatencyDto
    operationalIssues: list[OperationalIssueDto]
    feedback: FeedbackOverviewDto


# ── /admin/*alan_ai_prompt* (AlanAiPromptService) ────────────────────────────
class AlanAiPromptDto(ResponseModel):
    id: JStr
    promptKey: JStr
    version: JStr
    modelId: Optional[JNum] = None
    modelName: Optional[JStrE] = None
    challengeId: Optional[JNum] = None
    challengeName: Optional[JStrE] = None
    content: JStrE
    description: Optional[JStrE] = None
    isActive: JNum
    createdBy: Optional[JStrE] = None
    createdAt: JDate
    updatedAt: JDate


class GetAlanAiPromptsListBody(RequestModel):
    limit: JNum
    offset: JNum
    filterChallengeId: Optional[JNum] = None
    filterPromptKey: Optional[JStrE] = None
    filterActiveOnly: JBool = None
    sortBy: Optional[JStrE] = None
    sortOrder: Optional[JStrE] = None


class GetAlanAiPromptsListResponse(ResponseModel):
    prompts: list[AlanAiPromptDto]
    total: JNum
    limit: JNum
    offset: JNum


class CreateAlanAiPromptBody(RequestModel):
    promptKey: JStr
    version: JStr
    content: JStr
    modelId: Optional[JNum] = None
    challengeId: Optional[JNum] = None
    description: Optional[JStrE] = None
    isActive: JBool = None


class CreateAlanAiPromptResponse(ResponseModel):
    prompt: AlanAiPromptDto


class UpdateAlanAiPromptBody(RequestModel):
    id: JStr
    content: Optional[JStrE] = None
    version: Optional[JStrE] = None
    modelId: Optional[JNum] = None
    challengeId: Optional[JNum] = None
    description: Optional[JStrE] = None
    isActive: JBool = None


class UpdateAlanAiPromptResponse(ResponseModel):
    prompt: AlanAiPromptDto


class CopyAlanAiPromptsBody(RequestModel):
    sourceChallengeId: Optional[JNum] = None
    targetChallengeId: JNum
    overwrite: JBool = None
    activeOnly: JBool = None


class CopyAlanAiPromptsResponse(ResponseModel):
    copiedCount: JNum
    skippedCount: JNum
    overwrittenCount: JNum
    skippedKeys: list[JStr]


class AlanChallengeDto(ResponseModel):
    challengeId: JNum
    challengeName: JStr


class GetAlanChallengesResponse(ResponseModel):
    challenges: list[AlanChallengeDto]


class AlanAiModelDto(ResponseModel):
    id: JNum
    modelName: JStr
    displayName: Optional[JStrE] = None
    provider: JStr


class GetAlanAiModelsResponse(ResponseModel):
    models: list[AlanAiModelDto]
