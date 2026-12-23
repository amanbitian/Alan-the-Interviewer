from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import CHAR, JSON, DateTime, Float, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import uuid_pk
from buddy.timeutil import utc_now


class BuddyExpertRating(Base):
    """A person's blind rating of one interview (local addition; see
    `buddy.assessment.calibration`). One per rater per interview; a new one
    from the same rater replaces it."""

    __tablename__ = "alan_expert_ratings"
    __table_args__ = (UniqueConstraint("session_id", "rater", name="uq_expert_rating_rater"),
                      Index("idx_expert_ratings_session", "session_id"))

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(CHAR(36), nullable=False)
    rater: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    # advance | review | do_not_advance
    recommendation: Mapped[str] = mapped_column(String(20), nullable=False)
    # 1-5, the rater's overall judgement against the role and level
    overall: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # accurate | minor_errors | major_errors — how well the transcript matches what was said
    transcript_quality: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # {"skill name": 1-5}, optional
    skills: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
