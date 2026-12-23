from __future__ import annotations

import enum
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession
    from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn


class BrainClassification(str, enum.Enum):
    """11-class brain taxonomy + domain classes + 3 liveness sub-classes +
    `unclear` fallback. Wire values are camelCase (e.g. `tooGeneric`); the LLM is
    prompted to emit them in this form. BuddyInterviewTurn.answer_classification
    (varchar) accepts any string — pre-brain sessions keep their legacy 5-class
    strings (`specific`, `generic`, `contradictory`, `evasive`, `unclear`)."""

    SPECIFIC = "specific"
    TOO_GENERIC = "tooGeneric"
    SCOPE_MISMATCH = "scopeMismatch"
    OWNERSHIP_UNCLEAR = "ownershipUnclear"
    METRIC_UNVERIFIED = "metricUnverified"
    KNOWLEDGE_THIN = "knowledgeThin"
    DEPARTURE_VAGUE = "departureVague"
    DATE_CONFLICT = "dateConflict"
    GAP_OR_OVERLAP = "gapOrOverlap"
    INCONSISTENT = "inconsistent"
    EVASIVE = "evasive"
    # Domain-expertise track (M4 domain prompt). Column is varchar(50), no DDL.
    INSUFFICIENT = "insufficient"
    WORKFLOW_FRAGMENTED = "workflowFragmented"
    VERIFICATION_SUBJECTIVE = "verificationSubjective"
    # Liveness sub-classifier (video sessions only)
    LIVENESS_COMPLIED = "livenessComplied"
    LIVENESS_REFUSED = "livenessRefused"
    LIVENESS_SUSPICIOUS = "livenessSuspicious"
    # Fallback when M4 parsing fails; orchestrator advances anyway
    UNCLEAR = "unclear"


class BuddyTurnEvaluation(Base):
    """M4 evaluator output per substantive turn. Joined 1:1 with
    `alan_interview_turns` via `turn_id`. Skipped for opening / closing /
    liveness stages.

    The hosted table still has `key_signals` / `new_evidence` / `concern` /
    `reasoning` / `slow_state_applied` columns (retired two-phase evaluator,
    nullable, unmapped) — intentionally not ported.
    """

    __tablename__ = "alan_turn_evaluations"
    __table_args__ = (
        UniqueConstraint("turn_id", name="uq_turn_eval"),
        Index("idx_turn_eval_session", "session_id", "created_at"),
        Index("idx_turn_eval_classification", "session_id", "classification"),
    )

    id: Mapped[str] = uuid_pk()
    turn_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_turns.id", ondelete="CASCADE"), nullable=False
    )
    turn: Mapped["BuddyInterviewTurn"] = relationship(lazy="select")
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    # BrainClassification value (varchar(50), not a DB enum).
    classification: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False)
    needs_followup: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    followup_hint: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    stage_id: Mapped[str] = mapped_column(String(50), nullable=False)
    branch_fired: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    repaired: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = created_at_col()
