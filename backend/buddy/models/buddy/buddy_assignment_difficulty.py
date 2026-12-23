from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.timeutil import utc_now


class BuddyAssignmentDifficulty(Base):
    """Per-candidate difficulty (local addition; see
    `buddy.services.buddy.difficulty_layers`). One row per assignment
    (`dv2_track_challenge`); a missing row or a null column means "use the
    challenge's setting"."""

    __tablename__ = "alan_assignment_difficulty"

    track_challenge_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # easy | intermediate | hard | auto — the default for both layers below
    overall: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # easy | intermediate | hard | auto — the spoken interview questions
    interview: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # L3 | L4 | L5 | L6 | auto — the coding round's target level
    coding: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # Coding topics for this candidate (tech.constants.CODING_TOPICS ids); null = the challenge's.
    coding_topics: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    # on | off — the coding round for this candidate; null = the challenge's (assignment_options.py).
    coding_round: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    # Interview length in minutes for this candidate; null = the challenge's.
    duration_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)
