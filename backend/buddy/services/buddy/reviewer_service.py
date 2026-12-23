"""Port of server/services/alan/ReviewerService.ts.

T021 + T022 — Reviewer-facing read + write service.

Routes are guarded by `adminAuth`; the role check itself happens at the
middleware (API) layer so this service trusts its callers.

Local deviations (see PORTING.md "Local replacements"):
* Recording / face-snapshot URLs are local `/api/buddy/media/...` URLs from
  `MediaService` instead of GCS v4 signed URLs.
* The MySQL raw-SQL cost queries are aggregated in Python (portable across
  SQLite and MySQL) using the same cost constants / per-row formula as the
  admin monitoring page (`buddy.services.admin.buddy_monitoring_service.sql_fragments`).
* Two route files in the TS (`review/[sessionId]/debug.ts`, `.../summary.ts`)
  held their query logic inline; it lives here as `get_debug` / `get_summary`
  so the API layer only wires.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import math
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, Optional, TypedDict

from sqlalchemy import func, inspect as sa_inspect, select
from sqlalchemy.orm import Session, selectinload

from buddy.config import get_properties
from buddy.container import Container
from buddy.db import db_session
from buddy.errors import NotFoundError, UnprocessableEntityError
from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession
from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn
from buddy.models.buddy.buddy_llm_call import BuddyLlmCall
from buddy.models.buddy.buddy_reviewer_disposition import BuddyReviewerDisposition
from buddy.repositories.buddy import (
    BuddyAuditLogRepository,
    BuddyClaimRepository,
    BuddyFinalReportRepository,
    BuddyInterviewPlanRepository,
    BuddyInterviewSessionRepository,
    BuddyInterviewStateRepository,
    BuddyInterviewSummaryRepository,
    BuddyInterviewTurnRepository,
    BuddyLivenessResultRepository,
    BuddyMediaArtifactRepository,
    BuddyReviewerDispositionRepository,
    BuddyRiskFlagRepository,
    BuddyTimelineIssueRepository,
    BuddyTimelineNodeRepository,
    BuddyTurnEvaluationRepository,
)
from buddy.services.admin.buddy_monitoring_service.sql_fragments import (
    RTK_RECORDING_COST_PER_SECOND,
    RTK_VIDEO_COST_PER_SECOND,
    STT_INPUT_COST_PER_SECOND,
    STT_OUTPUT_COST_PER_CHAR,
    TTS_COST_PER_CHAR,
    llm_call_cost_usd,
)
from buddy.old_names import current_media_url
from buddy.services.buddy.media_service import MEDIA_URL_PREFIX, MediaService
from buddy.services.buddy.types.enums import (
    MediaArtifactType,
    RecommendedAction,
    ReviewerAction,
    SessionStatus,
)

logger = logging.getLogger("buddy.reviewer_service")


# ── TS interfaces (documentation only; values are plain dicts) ─────────────
class ListReviewerSessionsParams(TypedDict, total=False):
    status: str  # SessionStatus value
    recommendedAction: str  # RecommendedAction value
    userId: int
    dateFrom: str
    dateTo: str
    # Substring-match against `user_list_v4.full_name` (case-insensitive).
    nameFilter: str
    # Substring-match against `user_list_v4.email` (case-insensitive).
    emailFilter: str
    sortBy: str  # 'createdAt' | 'completedAt'
    sortDir: str  # 'ASC' | 'DESC'
    page: int
    pageSize: int


class ReviewerSessionListItem(TypedDict):
    sessionId: str
    userId: int
    candidateName: Optional[str]
    email: Optional[str]
    status: str
    recommendedAction: Optional[str]
    recommendationReason: Optional[str]
    roleApplied: Optional[str]
    durationSeconds: Optional[int]
    riskFlagCount: int
    dispositionCount: int
    createdAt: str
    completedAt: Optional[str]
    # Estimated total USD cost for this session: brain LLM + voice (STT/TTS) +
    # RTK video + recording. Computed from `alan_llm_calls` and per-session
    # turn aggregates using the same expressions that back the admin monitoring
    # page, so list and dashboard numbers stay consistent.
    totalCostUsd: float
    # ms2_job.id — null for legacy sessions that pre-date job stamping.
    jobId: Optional[int]
    # Human-readable job title from `ms2_job.public_title`.
    matchingJobName: Optional[str]
    # Matching-portal deep link for this job (null when jobId is null).
    matchingJobUrl: Optional[str]
    # Matching-portal deep link for the score-detail page of this session.
    matchingScoreDetailUrl: str
    # Points at `alan_profile_snapshots.id` — used to lazy-fetch the raw resume JSON.
    profileSnapshotId: Optional[str]


class ListReviewerSessionsResult(TypedDict):
    sessions: list[ReviewerSessionListItem]
    total: int
    page: int
    pageSize: int


class SessionCostLine(TypedDict):
    surface: str
    callsOrUnits: int
    inputTokens: Optional[int]
    cachedTokens: Optional[int]
    outputTokens: Optional[int]
    totalCostUsd: float


class SessionCostBreakdown(TypedDict):
    sessionId: str
    totalCostUsd: float
    brainCostUsd: float
    voiceCostUsd: float
    recordingCostUsd: float
    breakdown: list[SessionCostLine]


class ReviewerTranscriptTurn(TypedDict):
    turnId: str
    sequenceNum: int
    role: str
    promptId: Optional[str]
    questionText: Optional[str]
    answerText: Optional[str]
    classification: Optional[str]
    ttsGeneratedMs: Optional[int]
    responseStartLatencyMs: Optional[int]
    episodeLabel: Optional[str]
    episodeVideoOffsetMs: Optional[int]
    audioPlaybackUrl: Optional[str]


class CreateDispositionPayload(TypedDict, total=False):
    action: str  # ReviewerAction value
    notes: Optional[str]
    escalatedTo: Optional[str]


# ── helpers ──────────────────────────────────────────────────────────────────
def _js_round(x: float) -> int:
    """JS Math.round (halves round toward +inf). Exact: `floor(x + 0.5)` is
    wrong for e.g. 0.49999999999999994 (x + 0.5 rounds up to 1.0)."""
    r = math.floor(x)
    return r + 1 if x - r >= 0.5 else r


def round4(n: float) -> float:
    return _js_round(n * 10000) / 10000


def _to_db_ms(d: datetime) -> datetime:
    """The value a MySQL `datetime(3)` column holds: fractional seconds are
    ROUNDED (half up) to milliseconds on write. SQLite keeps microseconds, so
    apply the same rounding before reading a timestamp back as a JS Date."""
    if d.microsecond % 1000 == 0:
        return d
    return (d + timedelta(microseconds=500)).replace(
        microsecond=((d + timedelta(microseconds=500)).microsecond // 1000) * 1000
    )


def _iso(d: Optional[datetime]) -> Optional[str]:
    """JS `Date.toISOString()` for a naive-UTC (datetime(3)) value."""
    if d is None:
        return None
    d = _to_db_ms(d)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _ms(d: datetime) -> int:
    """JS `Date.getTime()` for a naive-UTC (datetime(3)) value."""
    d = _to_db_ms(d)
    return int(round(d.replace(tzinfo=timezone.utc).timestamp() * 1000))


# JS Date range: ±8.64e15 ms around the epoch.
_JS_MAX_DATE_MS = 8_640_000_000_000_000


def _js_iso_from_epoch_ms(epoch_ms: int) -> str:
    """`new Date(epochMs).toISOString()` for any integer ms, including years
    past 9999 (JS uses the expanded `+YYYYYY` form) — and the RangeError JS
    throws for an Invalid Date (|ms| > 8.64e15)."""
    if abs(epoch_ms) > _JS_MAX_DATE_MS:
        raise ValueError("Invalid time value")  # JS RangeError → catch-all 500
    days, ms_of_day = divmod(epoch_ms, 86_400_000)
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


def _js_slice_utf16(text: str, end: int) -> str:
    """`str.slice(0, end)` — JS counts UTF-16 code units (an astral character
    is two units, and slicing between them leaves a lone surrogate)."""
    units = text.encode("utf-16-le", "surrogatepass")
    if len(units) <= end * 2:
        return text
    return units[: end * 2].decode("utf-16-le", "surrogatepass")


def _parse_date(value: str) -> datetime:
    """JS `new Date(str)` → naive UTC datetime."""
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    d = datetime.fromisoformat(s)
    if d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    return d


def _camel(name: str) -> str:
    return re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), name)


def _json_value(v: Any) -> Any:
    if isinstance(v, datetime):
        return _iso(v)
    if isinstance(v, Decimal):
        # TypeORM returns MySQL DECIMAL columns as strings.
        return str(v)
    return v


def entity_to_json(entity: Any, relations: Iterable[str] = ()) -> Optional[dict[str, Any]]:
    """What `JSON.stringify(typeormEntity)` produced: every mapped column under
    its TS (camelCase) property name, plus the named relations that the TS
    query loaded (`relations: [...]`)."""
    if entity is None:
        return None
    mapper = sa_inspect(entity).mapper
    out: dict[str, Any] = {}
    for attr in mapper.column_attrs:
        out[_camel(attr.key)] = _json_value(getattr(entity, attr.key))
    for rel in relations:
        value = getattr(entity, rel, None)
        if isinstance(value, list):
            out[_camel(rel)] = [entity_to_json(v) for v in value]
        else:
            out[_camel(rel)] = entity_to_json(value)
    return out


def _matching_base_url() -> str:
    """Base URL for the human-facing matching portal (TS:
    `externalServicesConfig.matchService.baseUrl`). Trailing slash stripped so
    callers can just concatenate a path. Locally optional — empty yields
    relative links."""
    props = get_properties()
    raw = getattr(props, "matching_base_url", None) or os.environ.get(
        "MATCHING_SERVICE_BASE_URL", ""
    )
    return re.sub(r"/$", "", raw or "")


def _find_public_titles_by_ids(db: Session, ids: list[int]) -> dict[int, Optional[str]]:
    """Port of Ms2JobRepository.findPublicTitlesByIds."""
    from buddy.models.platform import Ms2Job

    if len(ids) == 0:
        return {}
    rows = db.execute(
        select(Ms2Job.id, Ms2Job.public_title).where(Ms2Job.id.in_(list(set(ids))))
    ).all()
    return {r[0]: r[1] for r in rows}


def _turn_aggregates(db: Session, session_ids: list[str]) -> dict[str, dict[str, float]]:
    """Per-session turn aggregates used by the voice cost lines:
    candidateSec = SUM(candidate answer_duration_ms) / 1000,
    candidateChars / interviewerChars = SUM(CHAR_LENGTH(content_text)).
    Aggregated in Python (CHAR_LENGTH semantics on every dialect)."""
    out: dict[str, dict[str, float]] = {}
    if not session_ids:
        return out
    rows = db.execute(
        select(
            BuddyInterviewTurn.session_id,
            BuddyInterviewTurn.role,
            BuddyInterviewTurn.answer_duration_ms,
            BuddyInterviewTurn.content_text,
        ).where(BuddyInterviewTurn.session_id.in_(session_ids))
    ).all()
    for sid, role, answer_ms, text in rows:
        agg = out.setdefault(
            sid, {"candidateSec": 0.0, "candidateChars": 0, "interviewerChars": 0}
        )
        if role == "candidate":
            agg["candidateSec"] += (answer_ms or 0) / 1000.0
            agg["candidateChars"] += len(text) if text is not None else 0
        elif role == "interviewer":
            agg["interviewerChars"] += len(text) if text is not None else 0
    return out


def _video_recording_for(db: Session, track_challenge_id: int) -> Any:
    from buddy.models.platform import VideoRecording, VideoRecordingType

    return db.scalars(
        select(VideoRecording)
        .where(
            VideoRecording.type == VideoRecordingType.BUDDY_INTERVIEW.value,
            VideoRecording.reference == track_challenge_id,
        )
        .limit(1)
    ).first()


def _session_property_column(prop: Optional[str]) -> Any:
    """`s.<prop>` → the BuddyInterviewSession column TypeORM would order by
    (entity property names are the camelCase of the DB column names). String
    columns compare case-insensitively, as under MySQL's `_ci` collation."""
    from sqlalchemy import String

    if not prop:
        return None
    mapper = sa_inspect(BuddyInterviewSession)
    for attr in mapper.column_attrs:
        if _camel(attr.key) == prop:
            col = getattr(BuddyInterviewSession, attr.key)
            if isinstance(attr.columns[0].type, String):
                return func.lower(col)
            return col
    return None


class ReviewerService:
    def __init__(self) -> None:
        self.session_repo = BuddyInterviewSessionRepository()
        self.turn_repo = BuddyInterviewTurnRepository()
        self.claim_repo = BuddyClaimRepository()
        self.timeline_node_repo = BuddyTimelineNodeRepository()
        self.timeline_issue_repo = BuddyTimelineIssueRepository()
        self.final_report_repo = BuddyFinalReportRepository()
        self.disposition_repo = BuddyReviewerDispositionRepository()
        self.risk_flag_repo = BuddyRiskFlagRepository()
        self.media_artifact_repo = BuddyMediaArtifactRepository()
        self.liveness_repo = BuddyLivenessResultRepository()
        self.media = Container.get(MediaService)

    @property
    def matching_base_url(self) -> str:
        return _matching_base_url()

    def _audit_log(self) -> Any:
        from buddy.services.buddy.audit_log_service import AuditLogService

        return Container.get(AuditLogService)

    # ── list / detail ────────────────────────────────────────────────────────

    def list_sessions(self, params: ListReviewerSessionsParams) -> ListReviewerSessionsResult:
        from buddy.models.platform import Dv2ChallengeSubmit, UserListV4
        from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE

        page = max(params.get("page") or 1, 1)
        page_size = min(max(params.get("pageSize") or 20, 1), 100)

        # Query with joins rather than a plain find so we can filter on joined
        # user.full_name / user.email with LIKE.
        sort_by = params.get("sortBy") or "createdAt"
        sort_dir = params.get("sortDir") or "DESC"

        conditions: list[Any] = [BuddyInterviewSession.interview_type != MOCK_INTERVIEW_TYPE,
                                 BuddyInterviewSession.id.not_like("prepare-%")]  # invite_preparation.py
        if params.get("status"):
            conditions.append(BuddyInterviewSession.status == params["status"])
        if params.get("recommendedAction"):
            conditions.append(
                BuddyInterviewSession.recommended_action == params["recommendedAction"]
            )
        if params.get("userId"):
            conditions.append(BuddyInterviewSession.user_id == params["userId"])
        if params.get("dateFrom"):
            conditions.append(BuddyInterviewSession.created_at >= _parse_date(params["dateFrom"]))
        if params.get("dateTo"):
            conditions.append(BuddyInterviewSession.created_at <= _parse_date(params["dateTo"]))
        name_filter = params.get("nameFilter")
        if name_filter and name_filter.strip():
            # MySQL's default collation makes LIKE case-insensitive; lower()
            # both sides so SQLite / other dialects match the same rows.
            conditions.append(
                func.lower(UserListV4.full_name).like(f"%{name_filter.strip().lower()}%")
            )
        email_filter = params.get("emailFilter")
        if email_filter and email_filter.strip():
            conditions.append(
                func.lower(UserListV4.email).like(f"%{email_filter.strip().lower()}%")
            )

        # TS: `qb.orderBy(`s.${sortBy}`, sortDir)`. TypeORM resolves `sortBy`
        # as ANY BuddyInterviewSession property (the route only types it as
        # 'createdAt' | 'completedAt'); an unknown property, or a direction other
        # than exactly 'ASC' / 'DESC', makes the query throw → 500.
        if sort_dir not in ("ASC", "DESC"):
            raise RuntimeError(
                'SelectQueryBuilder.addOrderBy "order" can accept only "ASC" and "DESC" values.'
            )
        sort_col = _session_property_column(sort_by)
        if sort_col is None:
            raise RuntimeError(f'Cannot find column "{sort_by}" on entity BuddyInterviewSession for ORDER BY')
        order = sort_col.asc() if sort_dir == "ASC" else sort_col.desc()

        with db_session() as db:
            base = (
                select(BuddyInterviewSession, UserListV4, Dv2ChallengeSubmit)
                .outerjoin(UserListV4, UserListV4.id == BuddyInterviewSession.user_id)
                .outerjoin(
                    Dv2ChallengeSubmit,
                    Dv2ChallengeSubmit.submit_id == BuddyInterviewSession.submit_id,
                )
                .where(*conditions)
            )
            count_stmt = (
                select(func.count(func.distinct(BuddyInterviewSession.id)))
                .select_from(BuddyInterviewSession)
                .outerjoin(UserListV4, UserListV4.id == BuddyInterviewSession.user_id)
                .outerjoin(
                    Dv2ChallengeSubmit,
                    Dv2ChallengeSubmit.submit_id == BuddyInterviewSession.submit_id,
                )
                .where(*conditions)
            )
            total = int(db.scalar(count_stmt) or 0)
            rows = db.execute(
                base.order_by(order).offset((page - 1) * page_size).limit(page_size)
            ).all()

            session_ids = [r[0].id for r in rows]
            job_ids = [r[2].job_id for r in rows if r[2] is not None and r[2].job_id is not None]
            risk_flag_counts = self.risk_flag_repo.count_by_session_ids(db, session_ids)
            disposition_counts = self.disposition_repo.count_by_session_ids(db, session_ids)
            cost_totals = self._get_session_total_costs(db, session_ids)
            job_titles = _find_public_titles_by_ids(db, job_ids)

        base_url = self.matching_base_url
        sessions: list[ReviewerSessionListItem] = []
        for s, user, submit in rows:
            job_id = submit.job_id if submit is not None else None
            sessions.append(
                self._list_item(
                    s,
                    user,
                    job_id,
                    risk_flag_counts.get(s.id, 0),
                    disposition_counts.get(s.id, 0),
                    cost_totals.get(s.id, 0),
                    job_titles.get(job_id) if job_id is not None else None,
                    base_url,
                )
            )
        return {"sessions": sessions, "total": total, "page": page, "pageSize": page_size}

    @staticmethod
    def _list_item(
        s: BuddyInterviewSession,
        user: Any,
        job_id: Optional[int],
        risk_flag_count: int,
        disposition_count: int,
        total_cost_usd: float,
        job_name: Optional[str],
        base_url: str,
    ) -> ReviewerSessionListItem:
        candidate_name = None
        if user is not None:
            candidate_name = user.full_name if user.full_name is not None else user.email
        return {
            "sessionId": s.id,
            "userId": s.user_id,
            "candidateName": candidate_name,
            "email": user.email if user is not None else None,
            "status": s.status,
            "recommendedAction": s.recommended_action,
            "recommendationReason": s.recommendation_reason,
            "roleApplied": s.role_applied,
            "durationSeconds": s.duration_seconds,
            "riskFlagCount": risk_flag_count,
            "dispositionCount": disposition_count,
            "createdAt": _iso(s.created_at),
            "completedAt": _iso(s.completed_at) if s.completed_at else None,
            "totalCostUsd": total_cost_usd,
            "jobId": job_id,
            "matchingJobName": job_name if job_id is not None else None,
            "matchingJobUrl": f"{base_url}/job/{job_id}" if job_id else None,
            "matchingScoreDetailUrl": f"{base_url}/alan-score-detail/{s.id}",
            "profileSnapshotId": s.profile_snapshot_id,
        }

    def _get_session_total_costs(self, db: Session, session_ids: list[str]) -> dict[str, float]:
        """Batch per-session total cost for a page of session ids. Returns a map
        keyed by session id.

        Cost formula mirrors BuddyMonitoringService.getCostBreakdown exactly so
        the list column matches the dashboard totals."""
        if len(session_ids) == 0:
            return {}
        brain: dict[str, float] = {}
        llm_rows = db.execute(
            select(
                BuddyLlmCall.session_id,
                BuddyLlmCall.model,
                BuddyLlmCall.input_tokens,
                BuddyLlmCall.cache_read_input_tokens,
                BuddyLlmCall.output_tokens,
            ).where(BuddyLlmCall.session_id.in_(session_ids))
        ).all()
        for sid, model, inp, cached, out in llm_rows:
            brain[sid] = brain.get(sid, 0.0) + llm_call_cost_usd(model, inp, cached, out)
        turns = _turn_aggregates(db, session_ids)
        sessions = db.execute(
            select(BuddyInterviewSession.id, BuddyInterviewSession.duration_seconds).where(
                BuddyInterviewSession.id.in_(session_ids)
            )
        ).all()
        result: dict[str, float] = {}
        for sid, duration in sessions:
            t = turns.get(sid, {})
            dur = duration or 0
            total = (
                brain.get(sid, 0.0)
                + dur * RTK_VIDEO_COST_PER_SECOND
                + dur * RTK_RECORDING_COST_PER_SECOND
                + t.get("candidateSec", 0) * STT_INPUT_COST_PER_SECOND
                + t.get("candidateChars", 0) * STT_OUTPUT_COST_PER_CHAR
                + t.get("interviewerChars", 0) * TTS_COST_PER_CHAR
            )
            result[sid] = round4(float(total or 0))
        return result

    def get_session_cost_breakdown(self, session_id: str) -> SessionCostBreakdown:
        """Per-session cost breakdown for the reviewer SessionDetail panel.
        Returns one row per surface (brain call type, voice STT in/out, TTS,
        RTK video, RTK recording) plus rolled-up totals."""
        with db_session() as db:
            llm_rows = db.execute(
                select(
                    BuddyLlmCall.call_type,
                    BuddyLlmCall.model,
                    BuddyLlmCall.input_tokens,
                    BuddyLlmCall.cache_read_input_tokens,
                    BuddyLlmCall.output_tokens,
                ).where(BuddyLlmCall.session_id == session_id)
            ).all()
            by_type: dict[str, dict[str, Any]] = {}
            for call_type, model, inp, cached, out in llm_rows:
                agg = by_type.setdefault(
                    call_type,
                    {
                        "callType": call_type,
                        "calls": 0,
                        "inputTokens": 0,
                        "cachedTokens": 0,
                        "outputTokens": 0,
                        "totalCostUsd": 0.0,
                    },
                )
                agg["calls"] += 1
                agg["inputTokens"] += inp or 0
                agg["cachedTokens"] += cached or 0
                agg["outputTokens"] += out or 0
                agg["totalCostUsd"] += llm_call_cost_usd(model, inp, cached, out)
            # GROUP BY call_type ORDER BY totalCostUsd DESC
            brain_rows = sorted(by_type.values(), key=lambda r: r["totalCostUsd"], reverse=True)

            duration = db.scalar(
                select(BuddyInterviewSession.duration_seconds).where(
                    BuddyInterviewSession.id == session_id
                )
            )
            exists = db.scalar(
                select(func.count()).select_from(BuddyInterviewSession).where(
                    BuddyInterviewSession.id == session_id
                )
            )
            if not exists:
                raise NotFoundError(f"Buddy session {session_id} not found")
            turns = _turn_aggregates(db, [session_id]).get(session_id, {})

        meeting_sec = float(duration or 0)
        candidate_sec = float(turns.get("candidateSec", 0) or 0)
        candidate_chars = float(turns.get("candidateChars", 0) or 0)
        interviewer_chars = float(turns.get("interviewerChars", 0) or 0)

        breakdown: list[SessionCostLine] = [
            {
                "surface": f"brain:{r['callType']}",
                "callsOrUnits": int(r["calls"] or 0),
                "inputTokens": int(r["inputTokens"]),
                "cachedTokens": int(r["cachedTokens"]),
                "outputTokens": int(r["outputTokens"]),
                "totalCostUsd": round4(float(r["totalCostUsd"] or 0)),
            }
            for r in brain_rows
        ]

        stt_in_cost = candidate_sec * STT_INPUT_COST_PER_SECOND
        stt_out_cost = candidate_chars * STT_OUTPUT_COST_PER_CHAR
        tts_cost = interviewer_chars * TTS_COST_PER_CHAR
        rtk_video_cost = meeting_sec * RTK_VIDEO_COST_PER_SECOND
        rtk_recording_cost = meeting_sec * RTK_RECORDING_COST_PER_SECOND

        def push_voice(surface: str, units: float, cost: float) -> None:
            breakdown.append(
                {
                    "surface": surface,
                    "callsOrUnits": _js_round(units),
                    "inputTokens": None,
                    "cachedTokens": None,
                    "outputTokens": None,
                    "totalCostUsd": round4(cost),
                }
            )

        push_voice("voice:stt_audio_input_minutes", candidate_sec / 60, stt_in_cost)
        push_voice("voice:stt_text_output_chars", candidate_chars, stt_out_cost)
        push_voice("voice:tts_synthesis_chars", interviewer_chars, tts_cost)
        push_voice("recording:rtk_video_minutes", meeting_sec / 60, rtk_video_cost)
        push_voice("recording:rtk_recording_minutes", meeting_sec / 60, rtk_recording_cost)

        brain_cost_usd = sum(float(r["totalCostUsd"] or 0) for r in brain_rows)
        voice_cost_usd = stt_in_cost + stt_out_cost + tts_cost
        recording_cost_usd = rtk_video_cost + rtk_recording_cost
        total_cost_usd = brain_cost_usd + voice_cost_usd + recording_cost_usd

        return {
            "sessionId": session_id,
            "totalCostUsd": round4(total_cost_usd),
            "brainCostUsd": round4(brain_cost_usd),
            "voiceCostUsd": round4(voice_cost_usd),
            "recordingCostUsd": round4(recording_cost_usd),
            "breakdown": breakdown,
        }

    def get_session(self, session_id: str) -> ReviewerSessionListItem:
        from buddy.models.platform import Dv2ChallengeSubmit, UserListV4

        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise NotFoundError(f"Buddy session {session_id} not found")
            user = db.get(UserListV4, session.user_id)
            submit = db.scalars(
                select(Dv2ChallengeSubmit)
                .where(Dv2ChallengeSubmit.submit_id == session.submit_id)
                .limit(1)
            ).first()
            job_id = submit.job_id if submit is not None else None
            risk_flag_counts = self.risk_flag_repo.count_by_session_ids(db, [session.id])
            disposition_counts = self.disposition_repo.count_by_session_ids(db, [session.id])
            cost_totals = self._get_session_total_costs(db, [session.id])
            job_name = (
                _find_public_titles_by_ids(db, [job_id]).get(job_id)
                if job_id is not None
                else None
            )
        return self._list_item(
            session,
            user,
            job_id,
            risk_flag_counts.get(session.id, 0),
            disposition_counts.get(session.id, 0),
            cost_totals.get(session.id, 0),
            job_name,
            self.matching_base_url,
        )

    def get_profile_snapshot(self, session_id: str) -> dict[str, Any]:
        """Returns the raw candidate profile snapshot JSON for the resume modal.
        `raw_profile` is intentionally opaque here — the FE renders it as JSON.

        → `{sessionId, profileSnapshotId, rawProfile}`"""
        with db_session() as db:
            session = db.scalars(
                select(BuddyInterviewSession)
                .options(selectinload(BuddyInterviewSession.profile_snapshot))
                .where(BuddyInterviewSession.id == session_id)
            ).first()
            if session is None:
                raise NotFoundError(f"Buddy session {session_id} not found")
            snapshot = session.profile_snapshot
            return {
                "sessionId": session.id,
                "profileSnapshotId": session.profile_snapshot_id,
                "rawProfile": snapshot.raw_profile if snapshot is not None else None,
            }

    # ── media ────────────────────────────────────────────────────────────────

    def _recording_url(self, url: str) -> Optional[str]:
        """Local stand-in for Dv2ChallengeSubmitService.getSignedUrlForVideo:
        an absolute / already-routed URL is returned unchanged (as the TS does
        for any URL outside the known buckets); a bare media key is turned into
        a `/api/buddy/media/...` URL."""
        url = current_media_url(url)
        if url.startswith(MEDIA_URL_PREFIX):
            # B6: a stored local media URL is (re-)signed for this read.
            return MediaService.sign_url(url)
        if url.startswith("http://") or url.startswith("https://") or url.startswith("/"):
            return url
        return self.media.signed(url)

    def _playback_url(self, path: Optional[str]) -> Optional[str]:
        if not path or not get_properties().improved:
            return path
        return self._recording_url(path)

    def get_recording(self, session_id: str) -> dict[str, Any]:
        """Returns the interview recording for a Buddy session (locally: the
        browser MediaRecorder upload). The `vetting_video_recording` row is keyed
        by `type = ALAN_INTERVIEW` + `reference = trackChallengeId`.

        → `{recordingUrl, recordingStatus, recordingId, durationSeconds,
        dyteMeetingId, dyteRoomName}`"""
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise NotFoundError(f"Buddy session {session_id} not found")
            recording = _video_recording_for(db, session.track_challenge_id)

        recording_url = (
            self._recording_url(recording.recording_url)
            if recording is not None and recording.recording_url
            else None
        )
        return {
            "recordingUrl": recording_url or None,
            "recordingStatus": recording.status if recording is not None else None,
            "recordingId": recording.recording_id if recording is not None else None,
            "durationSeconds": recording.video_length if recording is not None else None,
            "dyteMeetingId": session.dyte_meeting_id,
            "dyteRoomName": session.dyte_room_name,
        }

    def get_face_snapshots(self, session_id: str) -> dict[str, Any]:
        """VE-5037 — face snapshots captured during the interview. One frame per
        liveness check: the identity check on the consent screen, then each
        ~60 s periodic presence check. Each image gets a read URL (locally a
        `/api/buddy/media/...` URL) so the reviewer tab can render them directly
        with `<img src>`; the raw object path is returned alongside for
        debugging. `capturedAt` (client wallclock at the moment of capture) is
        recovered from the object key's leading epoch-ms segment; `uploadedAt`
        is the server ingest time.

        Every frame carries the liveness check it was grabbed for
        (`livenessResultId` / `challengeType` / `faceDetected`) plus
        `secondsFromStart`, so a report surface can put the image next to the
        "face visible at 62 s" row it backs. Snapshots taken before the cadence
        change (the old 1/3/5/10/15-min marks) have no linked check and come
        back with nulls in those fields.

        → `{sessionId, snapshots: [{artifactId, imageUrl, capturedAt, uploadedAt,
        sequenceNum, mimeType, sizeBytes, gcsPath, livenessResultId,
        challengeType, faceDetected, secondsFromStart}]}`"""
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise NotFoundError(f"Buddy session {session_id} not found")
            artifacts = self.media_artifact_repo.find_by_session(
                db, session_id, MediaArtifactType.SNAPSHOT
            )
            liveness_rows = self.liveness_repo.find_by_session(db, session_id)
        check_by_id = {row.id: row for row in liveness_rows}
        # Offsets are measured from the moment the interview actually started
        # (the "Start Interview" click), matching how the reviewer surfaces
        # label liveness checks. Legacy sessions with no startedAt fall back to
        # session creation.
        started_at_ms = _ms(session.started_at or session.created_at)

        snapshots: list[dict[str, Any]] = []
        for artifact in artifacts:
            check = (
                check_by_id.get(artifact.liveness_result_id)
                if artifact.liveness_result_id
                else None
            )
            captured_at = ReviewerService._captured_at_from_gcs_path(artifact.gcs_path)
            # Prefer the check's server timestamp over the client wallclock —
            # it shares a clock with startedAt, so the offset can't be skewed by
            # a wrong clock on the candidate's machine.
            reference_ms = _ms(check.created_at) if check is not None else _ms(artifact.created_at)
            snapshots.append(
                {
                    "artifactId": artifact.id,
                    "imageUrl": self.media.signed(artifact.gcs_path),
                    "capturedAt": captured_at,
                    "uploadedAt": _iso(artifact.created_at),
                    "sequenceNum": artifact.sequence_num,
                    "mimeType": artifact.mime_type,
                    "sizeBytes": int(artifact.size_bytes) if artifact.size_bytes is not None else None,
                    "gcsPath": artifact.gcs_path,
                    "livenessResultId": artifact.liveness_result_id,
                    "challengeType": check.challenge_type if check is not None else None,
                    "faceDetected": (check.outcome == "detected") if check is not None else None,
                    "secondsFromStart": _js_round((reference_ms - started_at_ms) / 1000),
                }
            )
        return {"sessionId": session.id, "snapshots": snapshots}

    @staticmethod
    def _captured_at_from_gcs_path(gcs_path: str) -> Optional[str]:
        """Snapshot object keys embed the capture wallclock as a leading epoch-ms
        segment (`buddy/<sid>/face_snapshots/<ms>-<uuid>.jpg`). Returns None for
        keys that don't match (legacy or manually uploaded objects)."""
        basename = gcs_path.split("/")[-1] if gcs_path else ""
        match = re.match(r"^(\d{10,17})-", basename)
        if not match:
            return None
        epoch_ms = int(match.group(1))
        # `Number.isFinite(epochMs) ? new Date(epochMs).toISOString() : null` —
        # always finite for ≤17 digits; an out-of-range Date throws RangeError.
        return _js_iso_from_epoch_ms(epoch_ms)

    # ── report / transcript ─────────────────────────────────────────────────

    def get_report(self, session_id: str) -> dict[str, Any]:
        """→ `{sessionId, status, recommendedAction, report, claims,
        timeline: {nodes, issues}}` (claims / nodes / issues are the raw rows,
        serialised under their TS property names)."""
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise NotFoundError(f"Buddy session {session_id} not found")
            claims = self.claim_repo.find_by_session(db, session_id)
            timeline_nodes = self.timeline_node_repo.find_by_session(db, session_id)
            timeline_issues = self.timeline_issue_repo.find_by_session(db, session_id)
            final_report = self.final_report_repo.find_by_session(db, session_id)
            return {
                "sessionId": session.id,
                "status": session.status,
                "recommendedAction": session.recommended_action,
                "report": final_report.report if final_report is not None else None,
                "claims": [entity_to_json(c) for c in claims],
                "timeline": {
                    "nodes": [entity_to_json(n) for n in timeline_nodes],
                    "issues": [entity_to_json(i) for i in timeline_issues],
                },
            }

    def get_transcript(self, session_id: str) -> dict[str, Any]:
        """→ `{sessionId, turns: [ReviewerTranscriptTurn]}`"""
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise NotFoundError(f"Buddy session {session_id} not found")
            turns = self.turn_repo.find_by_session(db, session_id)
            # Chapter offsets are relative to interview content, not meeting creation.
            # Recording is warmed on the READY screen (may include a short READY pad
            # at the head of the file); `session.startedAt` is when the interview
            # actually begins, so chapter links skip that pad and land on speech.
            # Fall back to the recording row's createdTime for legacy rows that
            # lack startedAt. Matches `episodeVideoOffsetMs` written at turn create.
            recording = _video_recording_for(db, session.track_challenge_id)

        interviewer_by_seq_prior: dict[int, Optional[str]] = {}
        # Build question/answer pairs by adjacent sequence numbers.
        for t in turns:
            if t.role == "interviewer":
                interviewer_by_seq_prior[t.sequence_num] = t.content_text

        if session.started_at is not None:
            recording_origin_ms: Optional[int] = _ms(session.started_at)
        elif recording is not None and recording.created_time is not None:
            recording_origin_ms = _ms(recording.created_time)
        else:
            recording_origin_ms = None

        def offset_ms(turn: BuddyInterviewTurn) -> Optional[int]:
            if recording_origin_ms is not None and turn.started_at:
                return max(0, _ms(turn.started_at) - recording_origin_ms)
            return turn.episode_video_offset_ms

        return {
            "sessionId": session.id,
            "turns": [
                {
                    "turnId": t.id,
                    "sequenceNum": t.sequence_num,
                    "role": t.role,
                    "promptId": t.prompt_id,
                    "questionText": t.content_text
                    if t.role == "interviewer"
                    else interviewer_by_seq_prior.get(t.sequence_num - 1),
                    "answerText": t.content_text if t.role == "candidate" else None,
                    "classification": t.answer_classification,
                    "ttsGeneratedMs": t.tts_generated_ms,
                    "responseStartLatencyMs": t.response_start_latency_ms,
                    "episodeLabel": t.episode_label,
                    "episodeVideoOffsetMs": offset_ms(t),
                    # The TS returned the raw media path ("MediaService (T016)
                    # will sign these"), which <audio> cannot play. Improved
                    # mode signs it (offline_plan 1.15).
                    "audioPlaybackUrl": self._playback_url(
                        t.audio_gcs_path if t.role == "candidate" else t.tts_audio_gcs_path
                    ),
                }
                for t in turns
            ],
        }

    # ── dispositions ─────────────────────────────────────────────────────────

    def record_disposition(
        self, session_id: str, reviewer_user_id: int, payload: CreateDispositionPayload
    ) -> BuddyReviewerDisposition:
        """T022: record a reviewer disposition. Returns the saved entity (the API
        layer maps it to `{dispositionId, sessionId, action, reviewerUserId,
        createdAt}` as the TS route does)."""
        action = payload.get("action")
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise NotFoundError(f"Buddy session {session_id} not found")
            existing = self.disposition_repo.find_by_session(db, session_id)
            if len(existing) > 0:
                # Pilot rule: one active disposition per session. Reviewer must
                # override the existing entry (separate admin workflow) before adding a
                # new one. Returning 422 keeps the reviewer UI from silently creating
                # duplicates.
                raise UnprocessableEntityError(
                    "A disposition already exists for this session. Override is required."
                )
            if action not in [a.value for a in ReviewerAction]:
                raise UnprocessableEntityError(f"Unsupported reviewer action: {action}")
            entity = BuddyReviewerDisposition(
                session_id=session_id,
                reviewer_user_id=reviewer_user_id,
                action=action,
                notes=payload.get("notes"),
                escalated_to=payload.get("escalatedTo"),
            )
            saved = self.disposition_repo.save(db, entity)
        notes = payload.get("notes")
        self._audit_log().append(
            session_id,
            "reviewer",
            reviewer_user_id,
            "disposition.submitted",
            {
                "action": action,
                "notes": _js_slice_utf16(notes, 200) if notes is not None else None,
                "escalatedTo": payload.get("escalatedTo"),
            },
        )
        return saved

    def list_dispositions(self, session_id: str) -> list[BuddyReviewerDisposition]:
        with db_session() as db:
            return self.disposition_repo.find_by_session(db, session_id)

    # ── logic lifted from inline route handlers ─────────────────────────────

    def get_summary(self, session_id: str) -> dict[str, Any]:
        """Port of the inline handler in router/api/buddy/review/[sessionId]/summary.ts.
        → `{sessionId, summaryData, generatedAt}`; 404 when no summary row."""
        with db_session() as db:
            row = BuddyInterviewSummaryRepository().find_by_session(db, session_id)
        if row is None:
            raise NotFoundError(f"No summary available for session {session_id}")
        return {
            "sessionId": row.session_id,
            "summaryData": row.summary_data,
            "generatedAt": _iso(row.generated_at),
        }

    def get_debug(self, session_id: str) -> dict[str, Any]:
        """Port of the inline handler in router/api/buddy/review/[sessionId]/debug.ts.

        Returns every internal data structure for a session in one call:
          session, profileSnapshot, plan (M1), brainState, turns+evaluations,
          riskFlags, claims, liveness, auditLog
        Raw rows (TS property names) — the route bypasses DTO validation."""
        from buddy.models.buddy.buddy_claim import BuddyClaim
        from buddy.models.buddy.buddy_liveness_result import BuddyLivenessResult
        from buddy.models.buddy.buddy_risk_flag import BuddyRiskFlag

        with db_session() as db:
            session = db.scalars(
                select(BuddyInterviewSession)
                .options(
                    selectinload(BuddyInterviewSession.user),
                    selectinload(BuddyInterviewSession.profile_snapshot),
                )
                .where(BuddyInterviewSession.id == session_id)
            ).first()
            plan = BuddyInterviewPlanRepository().find_by_session(db, session_id)
            state = BuddyInterviewStateRepository().find_by_session(db, session_id)
            turns = list(
                db.scalars(
                    select(BuddyInterviewTurn)
                    .where(BuddyInterviewTurn.session_id == session_id)
                    .order_by(BuddyInterviewTurn.sequence_num.asc())
                ).all()
            )
            evaluations = BuddyTurnEvaluationRepository().find_by_session(db, session_id)
            risk_flags = list(
                db.scalars(
                    select(BuddyRiskFlag)
                    .where(BuddyRiskFlag.session_id == session_id)
                    .order_by(BuddyRiskFlag.created_at.asc())
                ).all()
            )
            claims = list(
                db.scalars(
                    select(BuddyClaim)
                    .where(BuddyClaim.session_id == session_id)
                    .order_by(BuddyClaim.created_at.asc())
                ).all()
            )
            audit_log = BuddyAuditLogRepository().find_by_session(db, session_id)
            liveness = list(
                db.scalars(
                    select(BuddyLivenessResult)
                    .where(BuddyLivenessResult.session_id == session_id)
                    .order_by(BuddyLivenessResult.created_at.asc())
                ).all()
            )
            # Lean columns only — `request` / `response` are the full LLM
            # payloads (candidate PII, large) and are not needed here.
            llm_calls = db.execute(
                select(
                    BuddyLlmCall.id,
                    BuddyLlmCall.call_type,
                    BuddyLlmCall.model,
                    BuddyLlmCall.provider,
                    BuddyLlmCall.is_error,
                    BuddyLlmCall.created_at,
                )
                .where(BuddyLlmCall.session_id == session_id)
                .order_by(BuddyLlmCall.created_at.asc())
            ).all()

            session_json = entity_to_json(session, ("user", "profile_snapshot"))
            plan_json = entity_to_json(plan)
            state_json = entity_to_json(state)
            eval_by_turn_id = {e.turn_id: entity_to_json(e) for e in evaluations}
            turns_with_eval = [
                {**(entity_to_json(t) or {}), "evaluation": eval_by_turn_id.get(t.id)}
                for t in turns
            ]
            risk_flags_json = [entity_to_json(r) for r in risk_flags]
            claims_json = [entity_to_json(c) for c in claims]
            liveness_json = [entity_to_json(l) for l in liveness]
            audit_json = [entity_to_json(a) for a in audit_log]
            is_scaffold_plan = plan is not None and plan.is_scaffold == 1

        # Which model actually served each brain call type, with ok/failed
        # counts. A cross-provider fallback shows up here as the configured
        # model with failures followed by the paired model with successes
        # (BrainLlmClient writes one alan_llm_calls row per leg).
        by_call_type_model: dict[str, dict[str, Any]] = {}
        for _id, call_type, model, provider, is_error, _created in llm_calls:
            key = f"{call_type}::{model}"
            row = by_call_type_model.get(key) or {
                "callType": call_type,
                "model": model,
                "provider": provider,
                "ok": 0,
                "failed": 0,
            }
            if is_error:
                row["failed"] += 1
            else:
                row["ok"] += 1
            by_call_type_model[key] = row
        brain_models = list(by_call_type_model.values())
        plan_models = [
            c[2] for c in llm_calls if c[1] in ("m1_plan", "m1_domain") and not c[4]
        ]
        plan_model = plan_models[-1] if plan_models else None

        # Aggregate proctoring-event counts from the audit log so the
        # latency dashboard can show a card per event without each having
        # its own column on alan_interview_sessions.
        action_map = {
            "session.tab_switch": "tabSwitch",
            "session.fullscreen_exit": "fullscreenExit",
            "session.external_screen": "externalScreen",
            "session.connection_lost": "connectionLost",
            "session.camera_disabled": "cameraDisabled",
            "session.mic_disabled": "micDisabled",
            "session.screen_share_disabled": "screenShareDisabled",
            "session.camera_device_changed": "cameraDeviceChanged",
            "session.mic_device_changed": "micDeviceChanged",
            "session.reconnected": "reconnected",
        }
        proctoring_counts: dict[str, int] = {}
        for e in audit_json:
            key = action_map.get(e["action"]) if e else None
            if key:
                proctoring_counts[key] = proctoring_counts.get(key, 0) + 1

        return {
            "session": session_json,
            "profileSnapshot": session_json.get("profileSnapshot") if session_json else None,
            "plan": plan_json,
            "brainState": state_json,
            "turns": turns_with_eval,
            "riskFlags": risk_flags_json,
            "claims": claims_json,
            "liveness": liveness_json,
            "auditLog": audit_json,
            "proctoringCounts": proctoring_counts,
            "meta": {
                "turnCount": len(turns),
                "riskFlagCount": len(risk_flags_json),
                "claimCount": len(claims_json),
                "auditEventCount": len(audit_json),
                "evaluatedTurnCount": len(evaluations),
                "isScaffoldPlan": is_scaffold_plan,
                # Model that produced the persisted plan (last successful M1 call).
                "planModel": plan_model,
                # Per call type: which model(s) served it and how many ok/failed.
                "brainModels": brain_models,
                "generatedAt": _iso(utc_now()),
            },
        }


__all__ = [
    "ReviewerService",
    "ListReviewerSessionsParams",
    "ListReviewerSessionsResult",
    "ReviewerSessionListItem",
    "SessionCostLine",
    "SessionCostBreakdown",
    "ReviewerTranscriptTurn",
    "CreateDispositionPayload",
    "entity_to_json",
    "round4",
]

# Keep imported-but-documentary enums referenced (TS imported them for types).
_ = (SessionStatus, RecommendedAction)
