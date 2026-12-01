from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from alan.db import Base
from alan.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from alan.models.alan.alan_interview_session import AlanInterviewSession
    from alan.models.platform import AdminUserV4


class AlanReviewerDisposition(Base):
    """Insert-only disposition log for audit integrity. `reviewer_user_id`
    references `admin_user_v4.id` (internal reviewer / trust team member)."""

    __tablename__ = "alan_reviewer_dispositions"
    __table_args__ = (
        Index("idx_dispositions_session", "session_id"),
        Index("idx_dispositions_reviewer", "reviewer_user_id"),
        Index("idx_dispositions_created_at", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    # No ON DELETE CASCADE in the TS entity (dispositions outlive sessions).
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id"), nullable=False
    )
    session: Mapped["AlanInterviewSession"] = relationship(lazy="select")
    # Logical FK to `admin_user_v4.id`.
    reviewer_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    reviewer: Mapped["AdminUserV4"] = relationship(
        primaryjoin="foreign(AlanReviewerDisposition.reviewer_user_id) == AdminUserV4.id",
        lazy="select",
    )
    # ReviewerAction value.
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    escalated_to: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
