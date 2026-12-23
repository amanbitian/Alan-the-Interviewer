from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_interview_state import BuddyInterviewState
from buddy.repositories.buddy._base import BaseRepository


class BuddyInterviewStateRepository(BaseRepository[BuddyInterviewState]):
    model = BuddyInterviewState

    def find_by_session(self, db: Session, session_id: str) -> Optional[BuddyInterviewState]:
        stmt = select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id).limit(1)
        return db.scalars(stmt).first()
