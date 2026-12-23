from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyLivenessResult(Base):
    __tablename__ = "alan_liveness_results"
    __table_args__ = (Index("idx_liveness_session", "session_id"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    challenge_type: Mapped[str] = mapped_column(String(50), nullable=False)
    prompt_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    raw_signal: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    confidence: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 3), nullable=True)
    # Denormalised from raw_signal.clientResult.multipleFaces (Track A 1B): was a
    # 2nd face visible in this 60-s window (MediaPipe numFaces >= 2)?
    # IdentityConsistencyScorer counts 1s to derive duration (n × 60 s).
    multiple_faces_seen: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Denormalised from raw_signal.clientResult.virtualBackground (Track A 1B).
    # 1 typically signals OS/driver-level blur (Dyte VB is disabled in prod),
    # which masks off-camera assistance: -0.20 Track A confidence (note in Track C).
    virtual_background_active: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
