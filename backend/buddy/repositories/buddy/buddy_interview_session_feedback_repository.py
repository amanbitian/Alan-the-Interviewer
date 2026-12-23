from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_interview_session_feedback import BuddyInterviewSessionFeedback
from buddy.repositories.buddy._base import BaseRepository


class BuddyInterviewSessionFeedbackRepository(BaseRepository[BuddyInterviewSessionFeedback]):
    model = BuddyInterviewSessionFeedback

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyInterviewSessionFeedback]:
        """All feedback rows for a session, newest first."""
        stmt = (
            select(BuddyInterviewSessionFeedback)
            .where(BuddyInterviewSessionFeedback.session_id == session_id)
            .order_by(BuddyInterviewSessionFeedback.created_at.desc())
        )
        return list(db.scalars(stmt).all())

    def find_latest_by_session(
        self, db: Session, session_id: str
    ) -> Optional[BuddyInterviewSessionFeedback]:
        """The most-recent feedback row for a session."""
        stmt = (
            select(BuddyInterviewSessionFeedback)
            .where(BuddyInterviewSessionFeedback.session_id == session_id)
            .order_by(BuddyInterviewSessionFeedback.created_at.desc())
            .limit(1)
        )
        return db.scalars(stmt).first()
