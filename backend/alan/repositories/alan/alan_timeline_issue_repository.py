from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_timeline_issue import AlanTimelineIssue
from alan.repositories.alan._base import BaseRepository


class AlanTimelineIssueRepository(BaseRepository[AlanTimelineIssue]):
    model = AlanTimelineIssue

    def find_by_session(self, db: Session, session_id: str) -> list[AlanTimelineIssue]:
        stmt = select(AlanTimelineIssue).where(AlanTimelineIssue.session_id == session_id)
        return list(db.scalars(stmt).all())
