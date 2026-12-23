from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_timeline_issue import BuddyTimelineIssue
from buddy.repositories.buddy._base import BaseRepository


class BuddyTimelineIssueRepository(BaseRepository[BuddyTimelineIssue]):
    model = BuddyTimelineIssue

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyTimelineIssue]:
        stmt = select(BuddyTimelineIssue).where(BuddyTimelineIssue.session_id == session_id)
        return list(db.scalars(stmt).all())
