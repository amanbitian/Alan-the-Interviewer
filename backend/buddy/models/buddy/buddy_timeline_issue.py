from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CHAR, JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyTimelineIssue(Base):
    __tablename__ = "alan_timeline_issues"
    __table_args__ = (
        UniqueConstraint("session_id", "issue_id", name="uq_timeline_issues_session_id"),
        Index("idx_timeline_issues_session", "session_id"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    issue_id: Mapped[str] = mapped_column(String(50), nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    # Severity value.
    severity: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    related_node_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
