from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional, TypedDict

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import DateTime3, created_at_col, updated_at_col, uuid_pk
from buddy.services.buddy.types.enums import SessionStatus

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_profile_snapshot import BuddyProfileSnapshot
    from buddy.models.platform import Dv2ChallengeSubmit, Dv2TrackChallenge, UserListV4


# ── JSON column shapes (from server/services/alan/types/dtos.ts) ────────────
class BuddyNetworkTelemetryReading(TypedDict, total=False):
    timestamp: str
    uploadSpeed: Optional[float]  # kbps
    downloadSpeed: Optional[float]  # kbps
    ping: Optional[float]  # ms
    packetLoss: Optional[float]  # percent, 0-100


class BuddyNetworkEnvironmentPayload(TypedDict, total=False):
    # Browser fingerprint hash (canvas/WebGL/hardware), NOT a real MAC.
    macAddress: Optional[str]
    # `navigator.connection.type` — Chromium-only, null elsewhere.
    networkType: Optional[str]


class BuddyNetworkTelemetry(TypedDict):
    ipAddress: Optional[str]
    macAddress: Optional[str]
    isVpnDetected: Optional[bool]
    networkType: Optional[str]
    readings: list[BuddyNetworkTelemetryReading]


class BuddyInterviewSession(Base):
    """One row per interview attempt. Central entity — almost everything else
    points back here via `session_id`."""

    __tablename__ = "alan_interview_sessions"
    __table_args__ = (
        Index("idx_sessions_user", "user_id"),
        Index("idx_sessions_submit", "submit_id"),
        Index("idx_sessions_track_challenge", "track_challenge_id"),
        Index("idx_sessions_status", "status"),
        Index("idx_sessions_recommended_action", "recommended_action"),
        Index("idx_sessions_created_at", "created_at"),
    )

    id: Mapped[str] = uuid_pk()

    # Logical FK to `user_list_v4.id`.
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    user: Mapped["UserListV4"] = relationship(
        primaryjoin="foreign(BuddyInterviewSession.user_id) == UserListV4.id", lazy="select"
    )

    profile_snapshot_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_profile_snapshots.id"), nullable=False
    )
    profile_snapshot: Mapped["BuddyProfileSnapshot"] = relationship(lazy="select")

    # Logical FK to `dv2_challenge_submit.submit_id`. Both rows exist before this
    # session is created.
    submit_id: Mapped[int] = mapped_column(Integer, nullable=False)
    challenge_submit: Mapped["Dv2ChallengeSubmit"] = relationship(
        primaryjoin="foreign(BuddyInterviewSession.submit_id) == Dv2ChallengeSubmit.submit_id",
        lazy="select",
    )

    # Logical FK to `dv2_track_challenge.track_challenge_id`.
    track_challenge_id: Mapped[int] = mapped_column(Integer, nullable=False)
    track_challenge: Mapped["Dv2TrackChallenge"] = relationship(
        primaryjoin=(
            "foreign(BuddyInterviewSession.track_challenge_id) == Dv2TrackChallenge.track_challenge_id"
        ),
        lazy="select",
    )

    # SessionStatus value.
    status: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=SessionStatus.CREATED.value,
        server_default=SessionStatus.CREATED.value,
    )
    interview_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="non_technical_authenticity_screen",
        server_default="non_technical_authenticity_screen",
    )
    role_applied: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Mock sessions use 0 for the two legacy, non-null platform identifiers.
    # Their topic and practice report are owned by this session.
    mock_setup: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    mock_feedback: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Whether the candidate ticked the mandatory AI-interview consent checkbox on
    # the "Meet Buddy" screen. Nullable so legacy sessions read NULL, not 0.
    consent_signed: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    recording_consent: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    biometric_consent: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    consent_recorded_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    consent_text_version: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # VE-5061 — connecting IP captured server-side when consent is recorded.
    # Location is derived from the IP only (never browser geolocation). Refreshed
    # on every re-acknowledgement; the audit log keeps per-acknowledgement history.
    consent_ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # Coarse "City, Region, CountryCode" resolved from `consent_ip_address`.
    consent_ip_location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # BuddyBrowserMetadata (server/resources/api/alan/sessions) as a dict.
    browser_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    device_metadata: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    dyte_meeting_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    dyte_room_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    # (dyte_recording_started_at is commented out in the TS entity — not mapped.)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Local addition (services/buddy/reconnect.py): set while the candidate is away
    # from an in-progress interview, until when they may return, and the total
    # time away so far (not counted as interview time).
    paused_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    resume_by: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    paused_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # RecommendedAction value.
    recommended_action: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    recommendation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    model_version: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # Brain scoring prompt version stamped at session start — allows post-hoc
    # rescoring under a newer SCORER_PROMPT_VERSION without re-running the interview.
    scorer_prompt_version: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # PlanGenerationStatus value. State of the M1 plan generation job:
    #   queued  → enqueued in alan-pre-session-job-queue
    #   running → worker has it, calling the LLM
    #   ready   → BuddyInterviewPlan row exists; session can advance to consent
    #   failed  → retries exhausted; scaffold plan written, reviewer-flagged
    plan_generation_status: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    plan_generation_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Track C proctoring counters — emitted by the candidate UI in `complete` and
    # read post-hoc by LivenessScorer for the tab-switch / fullscreen-exit penalty:
    #   0 → 0.0 penalty · 1 → 1.0 · 2-3 → 2.0 · ≥4 → 3.0 (≥4 also overrides the
    #   §3.6 floor, counting as 2 concerns).
    tab_switch_count: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    fullscreen_exit_count: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    external_screen_count: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    # If 1, suppresses the Track C duration penalty (network drops legitimately
    # shorten the session). Note-only signal.
    network_unstable: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Candidate network diagnostics (BuddyNetworkTelemetry shape). Written
    # incrementally via BuddyInterviewSessionRepository.set_network_environment /
    # append_network_reading rather than a blind full overwrite.
    network_telemetry: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    orchestrator_version: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    policy_ruleset_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # Local addition (assessment V2-lite): what this interview ran with — models, prompts,
    # plan, problems, scoring policy, speech — written at start and completed at scoring.
    assessment_manifest: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
