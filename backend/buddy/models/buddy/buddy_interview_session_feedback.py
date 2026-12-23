from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyInterviewSessionFeedback(Base):
    """Optional candidate-facing feedback collected on the post-interview
    "How did the AI interviewer feel?" screen. One row per submission;
    re-submits append a new row (indexed by `session_id`)."""

    __tablename__ = "alan_interview_session_feedback"
    __table_args__ = (Index("idx_alan_interview_session_feedback_session", "session_id"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    # 1..5 stars (TINYINT UNSIGNED); null when the candidate skips the rating.
    rating: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Free-form chip selections (e.g. ["Felt natural", "Too fast"]).
    tags: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
