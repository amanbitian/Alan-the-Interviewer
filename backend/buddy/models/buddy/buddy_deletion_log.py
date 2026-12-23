from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import CHAR, JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import uuid_pk
from buddy.timeutil import utc_now


class BuddyDeletionLog(Base):
    """One row per deletion: kind, subject ids and counts — no personal data."""

    __tablename__ = "alan_deletion_log"

    id: Mapped[str] = uuid_pk()
    at: Mapped[Any] = mapped_column(DateTime, nullable=False, default=utc_now)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)          # candidate | retention_media | retention_interview
    subject: Mapped[str] = mapped_column(String(255), nullable=False)      # "candidate #19", "session <id>"
    actor_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    counts: Mapped[dict] = mapped_column(JSON, nullable=False)
    session_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
