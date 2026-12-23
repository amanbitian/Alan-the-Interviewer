from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, updated_at_col, uuid_pk
from buddy.services.buddy.types.enums import ClaimImportance

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyClaim(Base):
    """One row per atomic claim extracted from the profile and potentially
    augmented during the interview."""

    __tablename__ = "alan_claims"
    __table_args__ = (
        UniqueConstraint("session_id", "claim_id", name="uq_claims_session_claim"),
        Index("idx_claims_session", "session_id"),
        Index("idx_claims_category", "category"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    claim_id: Mapped[str] = mapped_column(String(50), nullable=False)
    # ClaimCategory value.
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    subtype: Mapped[str] = mapped_column(String(100), nullable=False)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    source_origin: Mapped[str] = mapped_column(String(50), nullable=False)
    source_field: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # ClaimImportance value.
    importance: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=ClaimImportance.MEDIUM.value,
        server_default=ClaimImportance.MEDIUM.value,
    )
    verification_strategy: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    # ClaimStatus value.
    status: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    confidence: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 3), nullable=True)
    followup_questions: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    external_verification_recommended: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
