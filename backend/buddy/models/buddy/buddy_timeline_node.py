from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyTimelineNode(Base):
    __tablename__ = "alan_timeline_nodes"
    __table_args__ = (
        UniqueConstraint("session_id", "node_id", name="uq_timeline_nodes_session_id"),
        Index("idx_timeline_nodes_session", "session_id"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    node_id: Mapped[str] = mapped_column(String(50), nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    # YYYY-MM
    start_date: Mapped[str] = mapped_column(String(7), nullable=False)
    end_date: Mapped[Optional[str]] = mapped_column(String(7), nullable=True)
