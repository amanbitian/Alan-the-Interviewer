from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_interview_session_feedback import AlanInterviewSessionFeedback
from alan.repositories.alan._base import BaseRepository


class AlanInterviewSessionFeedbackRepository(BaseRepository[AlanInterviewSessionFeedback]):
    model = AlanInterviewSessionFeedback

    def find_by_session(self, db: Session, session_id: str) -> list[AlanInterviewSessionFeedback]:
        """All feedback rows for a session, newest first."""
        stmt = (
            select(AlanInterviewSessionFeedback)
            .where(AlanInterviewSessionFeedback.session_id == session_id)
            .order_by(AlanInterviewSessionFeedback.created_at.desc())
        )
        return list(db.scalars(stmt).all())

    def find_latest_by_session(
        self, db: Session, session_id: str
    ) -> Optional[AlanInterviewSessionFeedback]:
        """The most-recent feedback row for a session."""
        stmt = (
            select(AlanInterviewSessionFeedback)
            .where(AlanInterviewSessionFeedback.session_id == session_id)
            .order_by(AlanInterviewSessionFeedback.created_at.desc())
            .limit(1)
        )
        return db.scalars(stmt).first()
