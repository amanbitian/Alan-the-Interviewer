from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyContradiction(Base):
    __tablename__ = "alan_contradictions"
    __table_args__ = (
        UniqueConstraint("session_id", "contradiction_id", name="uq_contradictions_session_id"),
        Index("idx_contradictions_session", "session_id"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    contradiction_id: Mapped[str] = mapped_column(String(50), nullable=False)
    related_claim_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    type: Mapped[str] = mapped_column(String(100), nullable=False)
    # Severity value.
    severity: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    sources: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    recommended_followup: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
