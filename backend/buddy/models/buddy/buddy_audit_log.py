from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyAuditLog(Base):
    """Append-only audit trail. Application DB user should not have UPDATE or
    DELETE grants on this table. `actor_id` is stored as CHAR(36) so it can
    represent either an admin user, a candidate, or a system identifier.
    """

    __tablename__ = "alan_audit_log"
    __table_args__ = (
        Index("idx_audit_session", "session_id"),
        Index("idx_audit_action", "action"),
        Index("idx_audit_created_at", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[Optional[str]] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id"), nullable=True
    )
    session: Mapped[Optional["BuddyInterviewSession"]] = relationship(lazy="select")
    actor_type: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
