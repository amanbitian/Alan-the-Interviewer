from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import DateTime3, created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyInterviewPlan(Base):
    """Persisted M1 (Sonnet) plan output. One per session, generated during the
    pre-interview pipeline; the orchestrator reads from here on every turn.

    `plan_json` shape::

        {
          candidate_name: str,
          role: str,
          stages: [{
            stage_id: 'opening' | 'identity' | 'chronology' | 'education'
                    | 'employment_0' | 'employment_1' | ... | 'role_credibility'
                    | 'behavioral_plausibility' | 'consistency_stress_test' | 'closing',
            stage_label: str,
            stage_type: 'opening_closing' | 'substantive',
            primary_question: str,      # fully written, no placeholders
            target_claim: str | None,
            branches: {if_evasive?: str, if_metric_unverified?: str, ...},
          }]
        }

    If M1 generation hard-failed and the deterministic scaffold plan was used,
    `is_scaffold = 1` so the reviewer UI surfaces a "fallback plan" badge.
    """

    __tablename__ = "alan_interview_plans"
    __table_args__ = (UniqueConstraint("session_id", name="uq_plan_session"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime3, nullable=False)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    generation_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # 1 if JsonRepair recovered the LLM output.
    repaired: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # 1 if this is the deterministic fallback plan (M1 failed).
    is_scaffold: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = created_at_col()
