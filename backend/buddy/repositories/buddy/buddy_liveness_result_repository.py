from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_liveness_result import BuddyLivenessResult
from buddy.repositories.buddy._base import BaseRepository


class BuddyLivenessResultRepository(BaseRepository[BuddyLivenessResult]):
    model = BuddyLivenessResult

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyLivenessResult]:
        stmt = (
            select(BuddyLivenessResult)
            .where(BuddyLivenessResult.session_id == session_id)
            .order_by(BuddyLivenessResult.created_at.asc())
        )
        return list(db.scalars(stmt).all())
