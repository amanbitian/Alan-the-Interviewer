from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_interview_summary import BuddyInterviewSummary
from buddy.repositories.buddy._base import BaseRepository


class BuddyInterviewSummaryRepository(BaseRepository[BuddyInterviewSummary]):
    model = BuddyInterviewSummary

    def find_by_session(self, db: Session, session_id: str) -> Optional[BuddyInterviewSummary]:
        stmt = (
            select(BuddyInterviewSummary).where(BuddyInterviewSummary.session_id == session_id).limit(1)
        )
        return db.scalars(stmt).first()
