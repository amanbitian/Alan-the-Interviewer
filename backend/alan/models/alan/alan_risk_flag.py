from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CHAR, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from alan.db import Base
from alan.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from alan.models.alan.alan_interview_session import AlanInterviewSession


class AlanRiskFlag(Base):
    __tablename__ = "alan_risk_flags"
    __table_args__ = (Index("idx_risk_flags_session", "session_id"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["AlanInterviewSession"] = relationship(lazy="select")
    flag: Mapped[str] = mapped_column(String(100), nullable=False)
    # Severity value.
    severity: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
