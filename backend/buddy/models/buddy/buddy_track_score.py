from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyTrackScore(Base):
    """One row per (session × dimension). SC-3.0 writes SEVEN dimensions per
    session: identity, liveness, education, employment, role_credibility,
    job_description_score, communication_clarity. `timeline_consistency` was
    retired in SC-3.0 (enum value kept so historical rows read back).

    The reviewer-facing verdict is `label` (PASS / CONCERNING / UNCERTAIN).
    `score` / `status` are a legacy projection of that label kept for older
    numeric readers (RoutingEngineService fallback ruleset,
    InterviewSummaryService mean_score, reviewer PDF):
      0.0     → not_evaluated (sentinel; e.g. liveness skipped on text session)
      1.0–5.0 → brain rubric (1=high_risk, 2=concerning, 3=unclear,
                              4=likely_true, 5=verified)
    identity / liveness write their real deterministic 1-5 score here.
    """

    __tablename__ = "alan_track_scores"
    __table_args__ = (
        UniqueConstraint("session_id", "dimension", name="uq_track_scores_session_dim"),
        Index("idx_track_scores_session", "session_id"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    # TrackDimension value.
    dimension: Mapped[str] = mapped_column(String(64), nullable=False)
    # ClaimStatus value.
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    # Range [0.0, 5.0] in 0.1 increments, decimal(2,1). Read back as float
    # (asdecimal=False) — equivalent of the TS transformer that parseFloat()s
    # the MySQL decimal string so arithmetic keeps working.
    score: Mapped[float] = mapped_column(
        Numeric(2, 1, asdecimal=False), nullable=False, default=0.0, server_default="0.0"
    )
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    top_evidence: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    top_concerns: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    # SC-3.0 verdict: PASS | CONCERNING | UNCERTAIN. Null on pre-SC-3.0 rows.
    label: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # SC-3.0 reason bullets shown on the dimension card.
    reason_bullets: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    # SC-3.0 — verbatim Buddy question that was the primary probe for this
    # dimension. Always null for identity / liveness and pre-SC-3.0 rows.
    evidence_question: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
