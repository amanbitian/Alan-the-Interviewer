from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CHAR, JSON, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import DateTime3, utcnow, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyFinalReport(Base):
    """Final machine-readable report JSON (schemas.md §7). One per session."""

    __tablename__ = "alan_final_reports"
    __table_args__ = (UniqueConstraint("session_id", name="uq_final_reports_session"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    # TypeORM @OneToOne (owning side) — scalar relationship.
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    schema_version: Mapped[str] = mapped_column(
        String(10), nullable=False, default="1.0", server_default="1.0"
    )
    report: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime3, nullable=False, default=utcnow, server_default=func.current_timestamp()
    )
