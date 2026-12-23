from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_interview_plan import BuddyInterviewPlan
from buddy.repositories.buddy._base import BaseRepository


class BuddyInterviewPlanRepository(BaseRepository[BuddyInterviewPlan]):
    model = BuddyInterviewPlan

    def find_by_session(self, db: Session, session_id: str) -> Optional[BuddyInterviewPlan]:
        stmt = select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)
        return db.scalars(stmt).first()
