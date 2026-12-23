from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession
    from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn


class BuddyTranscript(Base):
    """Turn-level transcript text with word-level timestamps (filled by realtime
    streaming and reconciled post-session)."""

    __tablename__ = "alan_transcripts"
    __table_args__ = (
        Index("idx_transcripts_session", "session_id"),
        Index("idx_transcripts_turn", "turn_id"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    turn_id: Mapped[Optional[str]] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_turns.id", ondelete="CASCADE"), nullable=True
    )
    turn: Mapped[Optional["BuddyInterviewTurn"]] = relationship(lazy="select")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Optional provider word-level timings, e.g. [{"w": "hello", "s": 120, "e": 420}, ...].
    word_timestamps: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(
        String(50), nullable=False, default="realtime", server_default="realtime"
    )
    created_at: Mapped[datetime] = created_at_col()
