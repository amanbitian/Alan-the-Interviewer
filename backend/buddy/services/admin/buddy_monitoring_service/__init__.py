"""Port of `server/services/admin/AlanMonitoringService/index.ts`.

Cross-session monitoring for the Buddy interviewer. Backs the
/admin/buddy/monitoring page. One method per section; everything goes through
`get_overview()` which composes the full payload so the page renders in a
single round-trip.

The TS version runs RAW MySQL (DATE_FORMAT, TIMESTAMPDIFF, JSON_TABLE,
`SUM(bool)`, CHAR_LENGTH, GREATEST). To run on SQLite *and* MySQL, this port
selects the windowed rows with portable SQLAlchemy `select()`s and does the
aggregation in Python with the same filters, joins, null-handling, grouping,
ordering and limits — results are identical. Read-only.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import json
import logging
import math
import os
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable, Optional, TypedDict

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.config import get_properties
from buddy.db import db_session
from buddy.services.admin.buddy_monitoring_service.sql_fragments import (
    RTK_RECORDING_COST_PER_SECOND,
    RTK_VIDEO_COST_PER_SECOND,
    STT_INPUT_COST_PER_SECOND,
    STT_OUTPUT_COST_PER_CHAR,
    TTS_COST_PER_CHAR,
    llm_call_cost_usd,
)

logger = logging.getLogger("buddy.buddy_monitoring_service")

LOG_TAG = "[BUDDY_MONITORING]"


# ── Response shapes (TS interfaces; documentation only) ─────────────────────
# `from`: ISO datetime, inclusive lower bound. `to`: ISO datetime, exclusive upper bound.
MonitoringRange = TypedDict("MonitoringRange", {"from": str, "to": str})


class OverviewTiles(TypedDict, total=False):
    sessionsCreated: int
    sessionsStarted: int
    sessionsRoomEntered: int
    # Sessions where the candidate finished the interview (audit event
    # `session.interview_completed`). Does NOT require post-processing to have
    # succeeded — a stuck M5 scorer or report-gen job doesn't make an interview
    # look incomplete on the dashboard.
    sessionsCompleted: int
    sessionsInProgress: int
    sessionsProcessing: int
    sessionsAbandoned: int
    sessionsFailed: int
    # sessionsCompleted / sessionsStarted — the headline conversion. Sessions
    # that never reached the interview don't count against this rate.
    completionRate: float
    passCount: int
    recruiterReviewCount: int
    fraudOpsCount: int
    passRate: float
    avgDurationSeconds: Optional[float]
    # 75th-percentile interview duration in seconds.
    p75DurationSeconds: Optional[float]
    avgCostUsd: float
    totalCostUsd: float
    scaffoldFallbackCount: int
    feedbackSubmittedCount: int


class FunnelStage(TypedDict):
    key: str
    label: str
    count: int
    instrumented: bool


class CostLineItem(TypedDict):
    surface: str
    callsOrUnits: int
    inputTokens: Optional[int]
    cachedTokens: Optional[int]
    outputTokens: Optional[int]
    totalCostUsd: float
    avgCostPerSession: float


class CostTrendPoint(TypedDict):
    date: str  # YYYY-MM-DD bucket
    sessions: int
    totalCostUsd: float
    avgCostPerSession: float


class CostByJob(TypedDict):
    jobId: Optional[int]
    # Attempts that reached the interview (started_at IS NOT NULL).
    sessionsStarted: int
    # Sessions that fired `session.interview_completed` (audit-event based).
    sessionsCompleted: int
    # Sessions currently in `in_progress` status.
    sessionsInProgress: int
    # Avg cost per started session.
    avgCostPerSession: float
    totalCostUsd: float


class LatencyTrendPoint(TypedDict):
    date: str
    model: str
    avgMs: int
    calls: int


class LatencyByCallType(TypedDict):
    callType: str
    callCount: int
    errorRate: float
    cacheHitRate: float
    p50Ms: Optional[float]
    p95Ms: Optional[float]
    avgMs: Optional[int]


class TokenUsageByCallType(TypedDict):
    callType: str
    callCount: int
    inputTokens: int
    cachedTokens: int
    outputTokens: int
    inputCostUsd: float
    outputCostUsd: float
    totalCostUsd: float


class CandidateAnswerBucket(TypedDict):
    key: str
    label: str
    count: int
    pct: float


class TtsLatencyByProvider(TypedDict):
    provider: str
    turns: int
    avgTtsGeneratedMs: Optional[int]
    ttsCharacters: int
    estimatedCostUsd: float


class VoiceLatency(TypedDict, total=False):
    avgTtsGeneratedMs: Optional[int]
    # Duration of Buddy's spoken audio per interviewer turn
    # (tts_playback_ended_at − tts_playback_started_at). Not a "delivery
    # latency" despite the historical field name.
    avgTtsDeliveryMs: Optional[int]
    # Bucketed distribution of candidate `answer_duration_ms` per turn.
    candidateAnswerBuckets: list[CandidateAnswerBucket]
    # Average answered candidate turns per interview (denominator: sessions
    # with at least one turn logged).
    avgTurnsPerInterview: Optional[float]
    # AI → Human: end of TTS playback → candidate starts responding.
    avgAiToHumanMs: Optional[int]
    p95AiToHumanMs: Optional[float]
    # Human → AI: candidate turn `ended_at` → next interviewer TTS playback start.
    avgHumanToAiMs: Optional[int]
    p95HumanToAiMs: Optional[int]
    p95TtsGeneratedMs: Optional[float]
    ttsByProvider: list[TtsLatencyByProvider]


class OperationalIssue(TypedDict):
    category: str
    count: int
    description: str


class FeedbackRatingBucket(TypedDict):
    rating: int
    count: int


class FeedbackTagCount(TypedDict):
    tag: str
    count: int


class FeedbackComment(TypedDict):
    sessionId: str
    rating: Optional[int]
    comment: str
    createdAt: str
    # Matching-portal deep link so reviewers can jump straight to the session.
    matchingScoreDetailUrl: str


class FeedbackOverview(TypedDict):
    totalRatings: int
    totalResponses: int
    avgRating: Optional[float]
    distribution: list[FeedbackRatingBucket]
    topTags: list[FeedbackTagCount]
    recentComments: list[FeedbackComment]


class MonitoringOverviewResponse(TypedDict, total=False):
    range: dict
    generatedAt: str
    tiles: OverviewTiles
    funnel: list[FunnelStage]
    costBreakdown: list[CostLineItem]
    costTrend: list[CostTrendPoint]
    costByJob: list[CostByJob]
    latencyTrendByModel: list[LatencyTrendPoint]
    latencyByCallType: list[LatencyByCallType]
    tokenUsage: list[TokenUsageByCallType]
    voiceLatency: VoiceLatency
    operationalIssues: list[OperationalIssue]
    feedback: FeedbackOverview


# ── helpers ─────────────────────────────────────────────────────────────────
def _js_round(n: float) -> int:
    """JS `Math.round` exactly: half rounds toward +∞, and no float error from
    `floor(n + 0.5)` (JS `Math.round(0.49999999999999994)` is 0)."""
    r = math.floor(n)
    return int(r + 1) if n - r >= 0.5 else int(r)


def round4(n: float) -> float:
    """`Math.round(n * 10000) / 10000`."""
    return _js_round(n * 10000) / 10000


def _mysql_avg(values: Iterable[Optional[Any]], scale: int = 4) -> Optional[float]:
    """MySQL `AVG(<exact column>)`: NULLs ignored, NULL on no rows, and the
    result is a DECIMAL whose scale is the argument's scale +
    `div_precision_increment` (4) — e.g. AVG over INT (1, 2, 2) is the string
    "1.6667", which the TS `Number()`s. Rounding is half away from zero."""
    vals = [Decimal(str(v)) if not isinstance(v, Decimal) else v for v in values if v is not None]
    if not vals:
        return None
    avg = (sum(vals, Decimal(0)) / Decimal(len(vals))).quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP)
    return float(avg)


def _js_numbers(value: Any) -> Any:
    """JSON numbers the way `JSON.stringify` prints them: JS has no int/float
    split, so an integral float (`0.0`, `12.0`) serializes as `0` / `12`."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, dict):
        return {k: _js_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_js_numbers(v) for v in value]
    return value


def _ms_precision(dt: datetime) -> datetime:
    """`datetime(3)` storage: MySQL rounds fractional seconds to milliseconds
    on write (alan_interview_turns.ended_at / tts_playback_started_at are
    `precision: 3`), so diffs are computed on millisecond-rounded values."""
    micros = dt.microsecond
    ms = (micros + 500) // 1000
    base = dt.replace(microsecond=0)
    return base + timedelta(milliseconds=ms)


def _parse_bound(value: Any) -> datetime:
    """ISO string (or datetime) → naive UTC datetime, the way the DB stores it."""
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if raw.endswith("Z") or raw.endswith("z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _iso(dt: datetime) -> str:
    """JS `Date.toISOString()` for a naive-UTC datetime."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="milliseconds") + "Z"


def _day(dt: datetime) -> str:
    """DATE_FORMAT(x, '%Y-%m-%d')."""
    return dt.strftime("%Y-%m-%d")


def _percentile(values: list[float], quantile: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    idx = min(len(ordered) - 1, math.floor(len(ordered) * quantile))
    return _num(ordered[idx])


def _percentiles(values: list[float]) -> dict[str, Optional[float]]:
    if not values:
        return {"p50": None, "p95": None}
    return {"p50": _percentile(values, 0.5), "p95": _percentile(values, 0.95)}


def _num(v: float) -> float | int:
    """Keep integral values as ints (JS numbers print without `.0`)."""
    f = float(v)
    return int(f) if f.is_integer() else f


def _diff_micros(start: datetime, end: datetime) -> int:
    """TIMESTAMPDIFF(MICROSECOND, start, end)."""
    delta = end - start
    return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds


def _diff_minutes(start: datetime, end: datetime) -> int:
    """TIMESTAMPDIFF(MINUTE, start, end) — whole minutes, truncated toward zero."""
    micros = _diff_micros(start, end)
    return int(micros / 60_000_000)


def _char_len(text: Optional[str]) -> int:
    """CHAR_LENGTH(COALESCE(x,'')) — characters, not bytes."""
    return len(text) if text else 0


class _TurnAgg:
    __slots__ = ("candidate_sec", "candidate_chars", "interviewer_chars")

    def __init__(self) -> None:
        # SUM(CASE WHEN role='candidate' THEN COALESCE(answer_duration_ms,0) END) / 1000.0
        # is NULL when the session has no candidate turn; every consumer
        # COALESCEs it to 0, so 0.0 is equivalent.
        self.candidate_sec = 0.0
        self.candidate_chars = 0
        self.interviewer_chars = 0


class BuddyMonitoringService:
    """Cross-session monitoring for the Buddy interviewer (read-only)."""

    def __init__(self) -> None:
        self.properties = get_properties()

    # ── public ───────────────────────────────────────────────────────────
    def get_overview(self, range: MonitoringRange) -> MonitoringOverviewResponse:  # noqa: A002 - TS name
        logger.info("%s getOverview start range=%s", LOG_TAG, dict(range))
        # TS runs the eleven sections with Promise.all; they are cheap local
        # reads here, so they run sequentially.
        tiles = self._get_overview_tiles(range)
        funnel = self._get_funnel(range)
        cost_breakdown = self._get_cost_breakdown(range)
        cost_trend = self._get_cost_trend(range)
        cost_by_job = self._get_cost_by_job(range)
        latency_trend_by_model = self._get_latency_trend_by_model(range)
        latency_by_call_type = self._get_latency_by_call_type(range)
        token_usage = self._get_token_usage(range)
        voice_latency = self._get_voice_latency(range)
        operational_issues = self._get_operational_issues(range)
        feedback = self._get_feedback_overview(range)
        logger.info("%s getOverview ok sessions=%s", LOG_TAG, tiles["sessionsCreated"])
        return _js_numbers({
            "range": range,
            "generatedAt": _iso(utc_now()),
            "tiles": tiles,
            "funnel": funnel,
            "costBreakdown": cost_breakdown,
            "costTrend": cost_trend,
            "costByJob": cost_by_job,
            "latencyTrendByModel": latency_trend_by_model,
            "latencyByCallType": latency_by_call_type,
            "tokenUsage": token_usage,
            "voiceLatency": voice_latency,
            "operationalIssues": operational_issues,
            "feedback": feedback,
        })

    # ── loaders (portable SELECTs; aggregation happens in Python) ────────
    @staticmethod
    def _bounds(rng: MonitoringRange) -> tuple[datetime, datetime]:
        return _parse_bound(rng["from"]), _parse_bound(rng["to"])

    @staticmethod
    def _sessions(s: Session, frm: datetime, to: datetime) -> list[Any]:
        from buddy.models.buddy import BuddyInterviewSession as S

        stmt = (
            select(
                S.id,
                S.submit_id,
                S.status,
                S.recommended_action,
                S.duration_seconds,
                S.started_at,
                S.plan_generation_status,
                S.fullscreen_exit_count,
                S.external_screen_count,
                S.tab_switch_count,
                S.created_at,
            )
            .where(S.created_at >= frm, S.created_at < to)
            .order_by(S.created_at, S.id)
        )
        return list(s.execute(stmt).all())

    @staticmethod
    def _window_turns(s: Session, frm: datetime, to: datetime) -> list[Any]:
        """Turns of sessions created in the window (`JOIN alan_interview_sessions s`)."""
        from buddy.models.buddy import BuddyInterviewSession as S
        from buddy.models.buddy import BuddyInterviewTurn as T

        stmt = (
            select(
                T.session_id,
                T.sequence_num,
                T.role,
                T.content_text,
                T.answer_duration_ms,
                T.tts_generated_ms,
                T.tts_delivery_ms,
                T.tts_provider,
                T.response_start_latency_ms,
                T.ended_at,
                T.tts_playback_started_at,
            )
            .join(S, S.id == T.session_id)
            .where(S.created_at >= frm, S.created_at < to)
        )
        return list(s.execute(stmt).all())

    @staticmethod
    def _turn_aggs(turns: Iterable[Any]) -> dict[str, _TurnAgg]:
        """The `turns` derived table: per-session candidate seconds/chars and
        interviewer chars."""
        out: dict[str, _TurnAgg] = {}
        for t in turns:
            agg = out.setdefault(t.session_id, _TurnAgg())
            if t.role == "candidate":
                agg.candidate_sec += (t.answer_duration_ms or 0) / 1000.0
                agg.candidate_chars += _char_len(t.content_text)
            elif t.role == "interviewer":
                agg.interviewer_chars += _char_len(t.content_text)
        return out

    @staticmethod
    def _session_voice_cost(duration_seconds: Optional[int], agg: Optional[_TurnAgg]) -> float:
        dur = duration_seconds or 0
        cand_sec = agg.candidate_sec if agg else 0.0
        cand_chars = agg.candidate_chars if agg else 0
        int_chars = agg.interviewer_chars if agg else 0
        return (
            dur * RTK_VIDEO_COST_PER_SECOND
            + dur * RTK_RECORDING_COST_PER_SECOND
            + cand_sec * STT_INPUT_COST_PER_SECOND
            + cand_chars * STT_OUTPUT_COST_PER_CHAR
            + int_chars * TTS_COST_PER_CHAR
        )

    @staticmethod
    def _llm_calls(s: Session, frm: datetime, to: datetime) -> list[Any]:
        from buddy.models.buddy import BuddyLlmCall as L

        stmt = select(
            L.session_id,
            L.call_type,
            L.model,
            L.input_tokens,
            L.cache_read_input_tokens,
            L.output_tokens,
            L.latency_ms,
            L.is_error,
            L.created_at,
        ).where(L.created_at >= frm, L.created_at < to)
        return list(s.execute(stmt).all())

    @staticmethod
    def _call_cost(c: Any) -> float:
        return llm_call_cost_usd(c.model, c.input_tokens, c.cache_read_input_tokens, c.output_tokens)

    @staticmethod
    def _audit_session_ids_for_window_sessions(
        s: Session, action: str, frm: datetime, to: datetime
    ) -> set[str]:
        """COUNT(DISTINCT a.session_id) FROM alan_audit_log a JOIN sessions s
        WHERE a.action = ? AND s.created_at in window."""
        from buddy.models.buddy import BuddyAuditLog as A
        from buddy.models.buddy import BuddyInterviewSession as S

        stmt = (
            select(A.session_id)
            .join(S, S.id == A.session_id)
            .where(A.action == action, S.created_at >= frm, S.created_at < to)
            .distinct()
        )
        return {r[0] for r in s.execute(stmt).all() if r[0] is not None}

    # ── sections ─────────────────────────────────────────────────────────
    def _get_overview_tiles(self, rng: MonitoringRange) -> OverviewTiles:
        from buddy.models.buddy import BuddyAuditLog as A

        frm, to = self._bounds(rng)
        with db_session() as s:
            sessions = self._sessions(s, frm, to)
            calls = self._llm_calls(s, frm, to)
            turn_aggs = self._turn_aggs(self._window_turns(s, frm, to))
            feedback_ids = {
                r[0]
                for r in s.execute(
                    select(A.session_id)
                    .where(
                        A.action == "session.feedback_submitted",
                        A.created_at >= frm,
                        A.created_at < to,
                    )
                    .distinct()
                ).all()
                if r[0] is not None
            }
            # Sessions where the candidate actually completed the interview —
            # the audit event, not `status = 'completed'`. A session sits in
            # `processing` status while the post-session pipeline (M5 scorer,
            # report gen) runs; that pipeline stalling shouldn't make an
            # interview look incomplete on the executive dashboard. This
            # matches the funnel row.
            interview_completed = self._audit_session_ids_for_window_sessions(
                s, "session.interview_completed", frm, to
            )
            # Distinct sessions that actually entered the meeting room. The
            # audit row is emitted by the realtime_token route the first time
            # a session mints a token (see SessionService.mark_room_entered).
            room_entered = self._audit_session_ids_for_window_sessions(
                s, "session.room_entered", frm, to
            )

        def count(pred) -> int:
            return sum(1 for r in sessions if pred(r))

        sessions_created = len(sessions)
        sessions_started = count(lambda r: r.started_at is not None)
        sessions_fully_processed = count(lambda r: r.status == "completed")
        pass_count = count(lambda r: r.recommended_action == "proceed_to_next_stage")
        avg_duration = _mysql_avg(r.duration_seconds for r in sessions)

        total_llm_cost = sum(self._call_cost(c) for c in calls)
        # Voice cost in the window — uses session-level durations.
        voice_cost = sum(
            self._session_voice_cost(r.duration_seconds, turn_aggs.get(r.id)) for r in sessions
        )

        # p75 interview duration — no PERCENTILE_CONT on MySQL, so sorted
        # non-null durations are indexed in code. Bounded to sessions that
        # reached IN_PROGRESS or beyond (anything earlier has no duration).
        p75_duration = _percentile(
            [r.duration_seconds for r in sessions if r.duration_seconds is not None], 0.75
        )

        # Audit-event-based (interview finished, regardless of post-processing).
        sessions_completed = len(interview_completed)
        total_cost = total_llm_cost + voice_cost

        return {
            "sessionsCreated": sessions_created,
            "sessionsStarted": sessions_started,
            "sessionsRoomEntered": len(room_entered),
            "sessionsCompleted": sessions_completed,
            "sessionsInProgress": count(lambda r: r.status == "in_progress"),
            "sessionsProcessing": count(lambda r: r.status == "processing"),
            "sessionsAbandoned": count(lambda r: r.status == "abandoned"),
            "sessionsFailed": count(lambda r: r.status == "failed"),
            # Headline conversion: interviews started → completed. Earlier
            # drop-offs (consent / device check) live in the funnel section.
            "completionRate": sessions_completed / sessions_started if sessions_started else 0,
            "passCount": pass_count,
            "recruiterReviewCount": count(lambda r: r.recommended_action == "recruiter_review"),
            "fraudOpsCount": count(lambda r: r.recommended_action == "fraud_ops_review"),
            # Pass rate denominator must be the fully-processed count (not the
            # audit event) because recommended_action is populated only after
            # processing.
            "passRate": pass_count / sessions_fully_processed if sessions_fully_processed else 0,
            "avgDurationSeconds": avg_duration,
            "p75DurationSeconds": p75_duration,
            "totalCostUsd": round4(total_cost),
            "avgCostUsd": round4(total_cost / sessions_created) if sessions_created else 0,
            "scaffoldFallbackCount": count(lambda r: r.plan_generation_status == "failed"),
            "feedbackSubmittedCount": len(feedback_ids),
        }

    def _get_funnel(self, rng: MonitoringRange) -> list[FunnelStage]:
        """Candidate funnel. Each stage is a count of sessions that reached that
        point in the flow.

        Distinct sessions per stage. Candidates re-click consent / reload the
        page, which writes multiple audit rows for the same session — raw row
        counts would produce drop-off ratios above 100%. Stages listed here are
        exactly the ones we actually emit; UI-only intermediate screens
        (before-you-begin, sound check) live entirely in supply-flow.
        """
        from buddy.models.buddy import BuddyAuditLog as A

        frm, to = self._bounds(rng)
        action_keys = {
            "session.created": "created",
            "session.consent_recorded": "consent",
            "session.device_check_passed": "deviceCheck",
            "session.room_entered": "roomEntered",
            "session.interview_started": "started",
            "session.interview_completed": "completed",
            "session.feedback_submitted": "feedback",
            "session.processing_complete": "processingComplete",
        }
        with db_session() as s:
            rows = s.execute(
                select(A.action, A.session_id).where(
                    A.created_at >= frm,
                    A.created_at < to,
                    A.action.in_(list(action_keys.keys())),
                )
            ).all()
        distinct: dict[str, set[str]] = {k: set() for k in action_keys.values()}
        for action, session_id in rows:
            if session_id is not None:
                distinct[action_keys[action]].add(session_id)

        def get(k: str) -> int:
            return len(distinct.get(k, ()))

        return [
            {"key": "session_created", "label": "Session created", "count": get("created"), "instrumented": True},
            {"key": "consent_recorded", "label": "Consent recorded", "count": get("consent"), "instrumented": True},
            {
                "key": "device_check_passed",
                "label": "Device check passed",
                "count": get("deviceCheck"),
                "instrumented": True,
            },
            {"key": "interview_started", "label": "Interview started", "count": get("started"), "instrumented": True},
            {
                "key": "interview_completed",
                "label": "Interview completed",
                "count": get("completed"),
                "instrumented": True,
            },
            {
                "key": "processing_complete",
                "label": "Processing complete",
                "count": get("processingComplete"),
                "instrumented": True,
            },
            {
                "key": "feedback_submitted",
                "label": "Feedback submitted",
                "count": get("feedback"),
                "instrumented": True,
            },
        ]

    def _brain_rows_by_call_type(self, calls: list[Any]) -> list[dict[str, Any]]:
        """GROUP BY call_type ... ORDER BY totalCostUsd DESC."""
        groups: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        for c in calls:
            g = groups.setdefault(
                c.call_type,
                {"callType": c.call_type, "calls": 0, "inputTokens": 0, "cachedTokens": 0, "outputTokens": 0, "totalCostUsd": 0.0},
            )
            g["calls"] += 1
            g["inputTokens"] += c.input_tokens or 0
            g["cachedTokens"] += c.cache_read_input_tokens or 0
            g["outputTokens"] += c.output_tokens or 0
            g["totalCostUsd"] += self._call_cost(c)
        return sorted(groups.values(), key=lambda g: -g["totalCostUsd"])

    def _get_cost_breakdown(self, rng: MonitoringRange) -> list[CostLineItem]:
        """Long-format cost breakdown: one row per surface (brain call types,
        STT, TTS, RTK video, RTK recording, total). `callsOrUnits` is the call
        count for brain rows and is left as session count for voice rows (the
        unit is implicit in the surface label)."""
        frm, to = self._bounds(rng)
        with db_session() as s:
            calls = self._llm_calls(s, frm, to)
            sessions = self._sessions(s, frm, to)
            turn_aggs = self._turn_aggs(self._window_turns(s, frm, to))

        brain_rows = self._brain_rows_by_call_type(calls)

        n_sessions = len(sessions)
        candidate_sec = 0.0
        candidate_chars = 0
        interviewer_chars = 0
        meeting_sec = 0
        for r in sessions:
            agg = turn_aggs.get(r.id)
            if agg:
                candidate_sec += agg.candidate_sec
                candidate_chars += agg.candidate_chars
                interviewer_chars += agg.interviewer_chars
            meeting_sec += r.duration_seconds or 0

        stt_input_cost = candidate_sec * STT_INPUT_COST_PER_SECOND
        stt_output_cost = candidate_chars * STT_OUTPUT_COST_PER_CHAR
        tts_cost = interviewer_chars * TTS_COST_PER_CHAR
        rtk_video = meeting_sec * RTK_VIDEO_COST_PER_SECOND
        rtk_recording = meeting_sec * RTK_RECORDING_COST_PER_SECOND

        lines: list[CostLineItem] = [
            {
                "surface": f"brain:{r['callType']}",
                "callsOrUnits": r["calls"],
                "inputTokens": r["inputTokens"],
                "cachedTokens": r["cachedTokens"],
                "outputTokens": r["outputTokens"],
                "totalCostUsd": round4(r["totalCostUsd"]),
                "avgCostPerSession": round4(r["totalCostUsd"] / n_sessions) if n_sessions else 0,
            }
            for r in brain_rows
        ]

        # Voice / recording rows. UI-facing units differ: voice rows show
        # MINUTES, STT output shows transcribed CHARACTERS, RTK rows show
        # MINUTES — the surface label carries the unit.
        def push_line(surface: str, units: float, cost: float) -> None:
            lines.append(
                {
                    "surface": surface,
                    "callsOrUnits": _js_round(units),
                    "inputTokens": None,
                    "cachedTokens": None,
                    "outputTokens": None,
                    "totalCostUsd": round4(cost),
                    "avgCostPerSession": round4(cost / n_sessions) if n_sessions else 0,
                }
            )

        push_line("voice:stt_audio_input_minutes", candidate_sec / 60, stt_input_cost)
        push_line("voice:stt_text_output_chars", candidate_chars, stt_output_cost)
        push_line("voice:tts_synthesis_chars", interviewer_chars, tts_cost)
        push_line("recording:rtk_video_minutes", meeting_sec / 60, rtk_video)
        push_line("recording:rtk_recording_minutes", meeting_sec / 60, rtk_recording)

        total = sum(line["totalCostUsd"] for line in lines)
        lines.append(
            {
                "surface": "TOTAL",
                "callsOrUnits": n_sessions,
                "inputTokens": None,
                "cachedTokens": None,
                "outputTokens": None,
                "totalCostUsd": round4(total),
                "avgCostPerSession": round4(total / n_sessions) if n_sessions else 0,
            }
        )
        return lines

    def _get_cost_trend(self, rng: MonitoringRange) -> list[CostTrendPoint]:
        frm, to = self._bounds(rng)
        with db_session() as s:
            calls = self._llm_calls(s, frm, to)
            sessions = self._sessions(s, frm, to)
            turn_aggs = self._turn_aggs(self._window_turns(s, frm, to))

        # Brain cost by day (YYYY-MM-DD string buckets so lexicographic sort works).
        brain_map: dict[str, float] = {}
        for c in calls:
            d = _day(c.created_at)
            brain_map[d] = brain_map.get(d, 0.0) + self._call_cost(c)

        # Sessions + voice cost by day
        by_day: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        for r in sessions:
            d = _day(r.created_at)
            g = by_day.setdefault(d, {"sessions": 0, "voiceCost": 0.0})
            g["sessions"] += 1
            g["voiceCost"] += self._session_voice_cost(r.duration_seconds, turn_aggs.get(r.id))

        out: list[CostTrendPoint] = []
        for date, g in by_day.items():
            sessions_n = g["sessions"]
            total = brain_map.get(date, 0) + g["voiceCost"]
            out.append(
                {
                    "date": date,
                    "sessions": sessions_n,
                    "totalCostUsd": round4(total),
                    "avgCostPerSession": round4(total / sessions_n) if sessions_n else 0,
                }
            )
        out.sort(key=lambda p: p["date"])
        return out

    def _get_cost_by_job(self, rng: MonitoringRange) -> list[CostByJob]:
        from buddy.models.buddy import BuddyAuditLog as A
        from buddy.models.platform import Dv2ChallengeSubmit

        frm, to = self._bounds(rng)
        with db_session() as s:
            sessions = [r for r in self._sessions(s, frm, to) if r.started_at is not None]
            turn_aggs = self._turn_aggs(self._window_turns(s, frm, to))
            calls = self._llm_calls(s, frm, to)
            submit_ids = {r.submit_id for r in sessions}
            job_by_submit: dict[int, Optional[int]] = {}
            if submit_ids:
                for sid, job_id in s.execute(
                    select(Dv2ChallengeSubmit.submit_id, Dv2ChallengeSubmit.job_id).where(
                        Dv2ChallengeSubmit.submit_id.in_(list(submit_ids))
                    )
                ).all():
                    job_by_submit[sid] = job_id
            # completed_ev: DISTINCT session_id of interview_completed at any time.
            completed_ev = {
                r[0]
                for r in s.execute(
                    select(A.session_id).where(A.action == "session.interview_completed").distinct()
                ).all()
                if r[0] is not None
            }

        # brain: per-session LLM cost for calls inside the window.
        brain_by_session: dict[str, float] = {}
        for c in calls:
            if c.session_id is None:
                continue
            brain_by_session[c.session_id] = brain_by_session.get(c.session_id, 0.0) + self._call_cost(c)

        sum_brain = get_properties().improved
        groups: "OrderedDict[Optional[int], dict[str, Any]]" = OrderedDict()
        for r in sessions:
            job_id = job_by_submit.get(r.submit_id)
            g = groups.get(job_id)
            if g is None:
                # NOTE (faithful to the TS SQL): `COALESCE(brain.cost, 0) AS
                # brainCost` is selected without an aggregate under GROUP BY
                # cs.job_id, so MySQL reports ONE session's brain cost per job
                # (the first row it meets), not the sum. Mirrored here by taking
                # the first session (created_at order) of each group.
                g = {
                    "jobId": job_id,
                    "sessionsStarted": 0,
                    "sessionsCompleted": 0,
                    "sessionsInProgress": 0,
                    "brainCost": brain_by_session.get(r.id, 0.0),
                    "voiceCost": 0.0,
                }
                groups[job_id] = g
            elif sum_brain:
                # B16 (improved mode): the job's total, not its first session's.
                g["brainCost"] += brain_by_session.get(r.id, 0.0)
            g["sessionsStarted"] += 1
            if r.id in completed_ev:
                g["sessionsCompleted"] += 1
            if r.status == "in_progress":
                g["sessionsInProgress"] += 1
            g["voiceCost"] += self._session_voice_cost(r.duration_seconds, turn_aggs.get(r.id))

        rows = sorted(groups.values(), key=lambda g: -(g["brainCost"] + g["voiceCost"]))[:50]

        out: list[CostByJob] = []
        for g in rows:
            started = g["sessionsStarted"]
            total = g["brainCost"] + g["voiceCost"]
            out.append(
                {
                    "jobId": g["jobId"],
                    "sessionsStarted": started,
                    "sessionsCompleted": g["sessionsCompleted"],
                    "sessionsInProgress": g["sessionsInProgress"],
                    "totalCostUsd": round4(total),
                    "avgCostPerSession": round4(total / started) if started else 0,
                }
            )
        return out

    def _get_latency_trend_by_model(self, rng: MonitoringRange) -> list[LatencyTrendPoint]:
        """Average LLM-call latency per (day, model). Successful calls only —
        errors are excluded so a model that fails fast doesn't drag the trend
        downward. One series per literal `model` value so a regression on any
        one model surfaces visibly."""
        frm, to = self._bounds(rng)
        with db_session() as s:
            calls = self._llm_calls(s, frm, to)

        groups: dict[tuple[str, str], list[int]] = {}
        for c in calls:
            if c.is_error != 0 or c.latency_ms is None:
                continue
            groups.setdefault((_day(c.created_at), c.model), []).append(c.latency_ms)

        out: list[LatencyTrendPoint] = []
        # ORDER BY date, model — MySQL's default collation (utf8mb4_0900_ai_ci)
        # compares case-insensitively, so order on the lowercased model.
        for (date, model), lat in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1].lower(), kv[0][1])):
            avg = _mysql_avg(lat)
            out.append(
                {
                    "date": date,
                    "model": model,
                    "avgMs": _js_round(avg) if avg is not None else 0,
                    "calls": len(lat),
                }
            )
        return out

    def _get_latency_by_call_type(self, rng: MonitoringRange) -> list[LatencyByCallType]:
        """Per-call-type latency + reliability. p50/p95 are picked from the
        sorted latencies at floor(0.50*N) / floor(0.95*N). Approximate but
        stable."""
        frm, to = self._bounds(rng)
        with db_session() as s:
            calls = self._llm_calls(s, frm, to)

        groups: "OrderedDict[str, list[Any]]" = OrderedDict()
        for c in calls:
            groups.setdefault(c.call_type, []).append(c)

        aggs = sorted(groups.items(), key=lambda kv: -len(kv[1]))
        result: list[LatencyByCallType] = []
        for call_type, rows in aggs:
            calls_n = len(rows)
            errors = sum(1 for c in rows if c.is_error == 1)
            cache_hits = sum(1 for c in rows if (c.cache_read_input_tokens or 0) > 0)
            avg_ms = _mysql_avg(c.latency_ms for c in rows)
            percentiles = _percentiles(
                [c.latency_ms for c in rows if c.latency_ms is not None and c.is_error == 0]
            )
            result.append(
                {
                    "callType": call_type,
                    "callCount": calls_n,
                    "errorRate": errors / calls_n if calls_n else 0,
                    "cacheHitRate": cache_hits / calls_n if calls_n else 0,
                    "avgMs": _js_round(avg_ms) if avg_ms is not None else None,
                    "p50Ms": percentiles["p50"],
                    "p95Ms": percentiles["p95"],
                }
            )
        return result

    def _get_token_usage(self, rng: MonitoringRange) -> list[TokenUsageByCallType]:
        frm, to = self._bounds(rng)
        with db_session() as s:
            calls = self._llm_calls(s, frm, to)

        out: list[TokenUsageByCallType] = []
        for r in self._brain_rows_by_call_type(calls):
            input_tokens = r["inputTokens"]
            cached_tokens = r["cachedTokens"]
            output_tokens = r["outputTokens"]
            total_cost = r["totalCostUsd"]
            # Approximate input vs output cost split: input portion is everything
            # minus output portion. Output rate ~6-20x input, so this is roughly
            # proportional to token volume; close enough for the breakdown.
            input_cost = total_cost * (input_tokens / ((input_tokens + output_tokens) or 1))
            output_cost = total_cost - input_cost
            out.append(
                {
                    "callType": r["callType"],
                    "callCount": r["calls"],
                    "inputTokens": input_tokens,
                    "cachedTokens": cached_tokens,
                    "outputTokens": output_tokens,
                    "inputCostUsd": round4(input_cost),
                    "outputCostUsd": round4(output_cost),
                    "totalCostUsd": round4(total_cost),
                }
            )
        return out

    def _get_voice_latency(self, rng: MonitoringRange) -> VoiceLatency:
        frm, to = self._bounds(rng)
        with db_session() as s:
            turns = self._window_turns(s, frm, to)

        avg_tts_generated = _mysql_avg(t.tts_generated_ms for t in turns)
        avg_tts_delivery = _mysql_avg(t.tts_delivery_ms for t in turns)
        avg_ai_to_human = _mysql_avg(t.response_start_latency_ms for t in turns)

        # Group by the provider recorded on the turn, rather than by the current
        # config or a historical cutover date. `unknown` is retained for any row
        # that predates the backfill or was created by an older writer.
        provider_groups: dict[str, list[Any]] = {}
        for t in turns:
            if t.role != "interviewer" or t.tts_generated_ms is None:
                continue
            provider = t.tts_provider if t.tts_provider else "unknown"
            provider_groups.setdefault(provider, []).append(t)
        tts_by_provider: list[TtsLatencyByProvider] = []
        # ORDER BY provider (case-insensitive default collation).
        for provider in sorted(provider_groups.keys(), key=lambda p: (p.lower(), p)):
            rows = provider_groups[provider]
            chars = sum(_char_len(t.content_text) for t in rows)
            avg = _mysql_avg(t.tts_generated_ms for t in rows)
            tts_by_provider.append(
                {
                    "provider": provider,
                    "turns": len(rows),
                    "avgTtsGeneratedMs": _js_round(avg) if avg is not None else None,
                    "ttsCharacters": chars,
                    "estimatedCostUsd": round4(chars * TTS_COST_PER_CHAR),
                }
            )

        # Bucketed candidate-answer-duration distribution.
        bucket_order = [
            {"key": "lt5", "label": "<5s"},
            {"key": "5to15", "label": "5-15s"},
            {"key": "15to30", "label": "15-30s"},
            {"key": "30to60", "label": "30-60s"},
            {"key": "60to110", "label": "60-110s"},
            {"key": "timer", "label": "110s+ (timer)"},
        ]

        def bucket_key(ms: int) -> str:
            if ms < 5000:
                return "lt5"
            if ms < 15000:
                return "5to15"
            if ms < 30000:
                return "15to30"
            if ms < 60000:
                return "30to60"
            if ms < 110000:
                return "60to110"
            return "timer"

        count_by_key: dict[str, int] = {}
        sessions_with_turns: set[str] = set()
        for t in turns:
            if t.answer_duration_ms is None:
                continue
            k = bucket_key(t.answer_duration_ms)
            count_by_key[k] = count_by_key.get(k, 0) + 1
            sessions_with_turns.add(t.session_id)
        total_turns = sum(count_by_key.values())
        # Ensure all six buckets are always present (zeros for empty).
        candidate_answer_buckets: list[CandidateAnswerBucket] = []
        for b in bucket_order:
            c = count_by_key.get(b["key"], 0)
            candidate_answer_buckets.append(
                {"key": b["key"], "label": b["label"], "count": c, "pct": c / total_turns if total_turns else 0}
            )

        # Sessions that had at least one answered turn — the denominator for
        # "avg turns per interview". Excludes sessions that never got a turn
        # logged so a stuck consent screen doesn't dilute the number.
        n_sessions_with_turns = len(sessions_with_turns)
        avg_turns_per_interview = total_turns / n_sessions_with_turns if n_sessions_with_turns > 0 else None

        # Human → AI turn-around: candidate's turn ends → next interviewer turn's
        # TTS playback starts. Self-join on (session_id, sequence_num) so each
        # turn pairs with the previous one in the same session.
        by_key: dict[tuple[str, int], list[Any]] = {}
        for t in turns:
            by_key.setdefault((t.session_id, t.sequence_num), []).append(t)
        # TIMESTAMPDIFF(MICROSECOND, …) / 1000.0 is a DECIMAL of scale 4 (exact
        # for whole microseconds); AVG of it carries scale 4 + 4 = 8.
        human_to_ai_dec: list[Decimal] = []
        for cur in turns:
            if cur.tts_playback_started_at is None:
                continue
            for prev in by_key.get((cur.session_id, cur.sequence_num - 1), ()):
                if prev.ended_at is None:
                    continue
                micros = _diff_micros(_ms_precision(prev.ended_at), _ms_precision(cur.tts_playback_started_at))
                # BETWEEN 0 AND 60000000 (inclusive both ends)
                if 0 <= micros <= 60_000_000:
                    human_to_ai_dec.append(Decimal(micros) / Decimal(1000))
        human_to_ai = [float(v) for v in human_to_ai_dec]
        human_to_ai_avg = _mysql_avg(human_to_ai_dec, scale=8)
        human_to_ai_p95 = _percentile(human_to_ai, 0.95)

        tts_p95 = _percentiles([t.tts_generated_ms for t in turns if t.tts_generated_ms is not None])
        ai_to_human_p95 = _percentiles(
            [t.response_start_latency_ms for t in turns if t.response_start_latency_ms is not None]
        )

        return {
            "avgTtsGeneratedMs": _js_round(avg_tts_generated) if avg_tts_generated is not None else None,
            "avgTtsDeliveryMs": _js_round(avg_tts_delivery) if avg_tts_delivery is not None else None,
            "avgAiToHumanMs": _js_round(avg_ai_to_human) if avg_ai_to_human is not None else None,
            "p95AiToHumanMs": ai_to_human_p95["p95"],
            "avgHumanToAiMs": _js_round(human_to_ai_avg) if human_to_ai_avg is not None else None,
            "p95HumanToAiMs": _js_round(human_to_ai_p95) if human_to_ai_p95 is not None else None,
            "p95TtsGeneratedMs": tts_p95["p95"],
            "ttsByProvider": tts_by_provider,
            "candidateAnswerBuckets": candidate_answer_buckets,
            "avgTurnsPerInterview": avg_turns_per_interview,
        }

    def _get_operational_issues(self, rng: MonitoringRange) -> list[OperationalIssue]:
        from buddy.models.buddy import BuddyAuditLog as A

        frm, to = self._bounds(rng)
        now = utc_now()
        with db_session() as s:
            sessions = self._sessions(s, frm, to)
            calls = self._llm_calls(s, frm, to)
            processing_failed = {
                r[0]
                for r in s.execute(
                    select(A.session_id)
                    .where(
                        A.action == "session.processing_failed",
                        A.created_at >= frm,
                        A.created_at < to,
                    )
                    .distinct()
                ).all()
                if r[0] is not None
            }

        # Stuck plan generation: still 'running' > 5 min since session creation
        stuck = sum(
            1
            for r in sessions
            if r.plan_generation_status == "running" and _diff_minutes(r.created_at, now) > 5
        )
        scaffold = sum(1 for r in sessions if r.plan_generation_status == "failed")
        llm_errors = sum(1 for c in calls if c.is_error == 1)
        fullscreen_exits = sum(r.fullscreen_exit_count or 0 for r in sessions)
        external_screens = sum(r.external_screen_count or 0 for r in sessions)
        tab_switches = sum(r.tab_switch_count or 0 for r in sessions)

        return [
            {
                "category": "plan_generation_stuck",
                "count": stuck,
                "description": "Sessions with plan_generation_status=running for >5 min — worker hang suspected",
            },
            {
                "category": "plan_generation_scaffold_fallback",
                "count": scaffold,
                "description": "Sessions that fell back to scaffold plan (M1 generation failed)",
            },
            {
                "category": "processing_failed",
                "count": len(processing_failed),
                "description": "Sessions where post-interview processing failed",
            },
            {
                "category": "llm_call_errors",
                "count": llm_errors,
                "description": "Total alan_llm_calls rows with is_error=1",
            },
            {
                "category": "fullscreen_exits",
                "count": fullscreen_exits,
                "description": "Sum of candidate fullscreen exits across all sessions",
            },
            {
                "category": "external_screens",
                "count": external_screens,
                "description": "Sum of candidate external-screen detections across all sessions",
            },
            {
                "category": "tab_switches",
                "count": tab_switches,
                "description": "Sum of candidate tab switches across all sessions",
            },
        ]

    def _get_feedback_overview(self, rng: MonitoringRange) -> FeedbackOverview:
        """Aggregate feedback signals from `alan_interview_session_feedback` for
        the date window. All numbers come directly from candidate submissions —
        no scoring or normalization. Sessions are joined so the window filter
        uses the session's `created_at` (consistent with every other tile)."""
        from buddy.models.buddy import BuddyInterviewSession as S
        from buddy.models.buddy import BuddyInterviewSessionFeedback as F

        frm, to = self._bounds(rng)
        with db_session() as s:
            rows = s.execute(
                select(F.session_id, F.rating, F.tags, F.comment, F.created_at)
                .join(S, S.id == F.session_id)
                .where(S.created_at >= frm, S.created_at < to)
            ).all()

        ratings = [r.rating for r in rows if r.rating is not None]
        avg_rating = _mysql_avg(ratings)
        distribution: list[FeedbackRatingBucket] = [
            {"rating": star, "count": sum(1 for v in ratings if v == star)} for star in (1, 2, 3, 4, 5)
        ]

        # Unnest the JSON `tags` array (MySQL used JSON_TABLE) and group.
        # Feedback rows without tags simply produce nothing here.
        tag_counts: "OrderedDict[Any, int]" = OrderedDict()
        for r in rows:
            tags = r.tags
            if tags is None:
                continue
            if isinstance(tags, str):
                try:
                    tags = json.loads(tags)
                except ValueError:
                    continue
            if not isinstance(tags, list):
                continue
            for tag in tags:
                if tag is not None and not isinstance(tag, str):
                    tag = json.dumps(tag)
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
        top_tags = sorted(tag_counts.items(), key=lambda kv: -kv[1])[:20]

        # No LIMIT — every non-empty comment in the window is returned so the FE
        # can paginate client-side. A 7d window is a few hundred rows worst case.
        comment_rows = sorted(
            (r for r in rows if r.comment is not None and r.comment != ""),
            key=lambda r: r.created_at,
            reverse=True,
        )

        return {
            "totalResponses": len(rows),
            "totalRatings": len(ratings),
            "avgRating": _js_round(avg_rating * 100) / 100 if avg_rating is not None else None,
            "distribution": distribution,
            "topTags": [{"tag": tag, "count": c} for tag, c in top_tags],
            "recentComments": [
                {
                    "sessionId": r.session_id,
                    "rating": int(r.rating) if r.rating is not None else None,
                    "comment": r.comment,
                    "createdAt": _iso(r.created_at) if isinstance(r.created_at, datetime) else str(r.created_at),
                    "matchingScoreDetailUrl": f"{self.matching_base_url}/alan-score-detail/{r.session_id}",
                }
                for r in comment_rows
            ],
        }

    @property
    def matching_base_url(self) -> str:
        """Base URL for the matching portal (feedback deep links). Hosted reads
        `externalServicesConfig.matchService.baseUrl`; locally it is the
        optional `MATCHING_SERVICE_BASE_URL` env var (empty → relative link).
        Consistent with ReviewerService's version."""
        raw = getattr(self.properties, "matching_base_url", None) or os.environ.get(
            "MATCHING_SERVICE_BASE_URL", ""
        )
        raw = raw or ""
        return raw[:-1] if raw.endswith("/") else raw
