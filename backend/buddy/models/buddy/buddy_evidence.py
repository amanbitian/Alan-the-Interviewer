from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyEvidence(Base):
    """Evidence snippet linked to a claim. Multiple evidence rows may reference
    the same `claim_id` within a session."""

    __tablename__ = "alan_evidence"
    __table_args__ = (
        UniqueConstraint("session_id", "evidence_id", name="uq_evidence_session_id"),
        Index("idx_evidence_session", "session_id"),
        Index("idx_evidence_claim", "session_id", "claim_id"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    evidence_id: Mapped[str] = mapped_column(String(50), nullable=False)
    claim_id: Mapped[str] = mapped_column(String(50), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_ref: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    snippet: Mapped[str] = mapped_column(Text, nullable=False)
    # EvidenceDirection value.
    direction: Mapped[str] = mapped_column(String(64), nullable=False)
    strength: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
