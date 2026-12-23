from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import CHAR, JSON, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import uuid_pk
from buddy.timeutil import utc_now


class BuddyReportVersion(Base):
    """A superseded final report (local addition; see `buddy.assessment.history`).

    Rescoring replaces a session's report; the one it replaces is copied here
    first, with the recommendation it carried, so a decision made on it keeps
    its context. Never edited after it is written.
    """

    __tablename__ = "alan_report_versions"
    __table_args__ = (Index("idx_report_versions_session", "session_id"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(CHAR(36), nullable=False)
    # 1 = the first report the session ever had.
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    report: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    recommended_action: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    recommendation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    superseded_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    # Why it was replaced ("rescore", ...).
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="rescore")
