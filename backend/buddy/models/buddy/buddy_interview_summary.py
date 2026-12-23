from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import DateTime3, utcnow, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyInterviewSummary(Base):
    """Pre-computed structured summary of a completed interview.
    `summary_data` matches the shape in technical-design.md §4.17. The PDF
    rendering is generated on-demand (not stored here)."""

    __tablename__ = "alan_interview_summaries"
    __table_args__ = (UniqueConstraint("session_id", name="uq_summary_session"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    # TypeORM @OneToOne (owning side) — scalar relationship.
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    summary_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime3, nullable=False, default=utcnow, server_default=func.current_timestamp()
    )
    generation_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
