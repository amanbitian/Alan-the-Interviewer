from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_final_report import BuddyFinalReport
from buddy.repositories.buddy._base import BaseRepository


class BuddyFinalReportRepository(BaseRepository[BuddyFinalReport]):
    model = BuddyFinalReport

    def find_by_session(self, db: Session, session_id: str) -> Optional[BuddyFinalReport]:
        stmt = select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id).limit(1)
        return db.scalars(stmt).first()
