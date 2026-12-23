from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_contradiction import BuddyContradiction
from buddy.repositories.buddy._base import BaseRepository


class BuddyContradictionRepository(BaseRepository[BuddyContradiction]):
    model = BuddyContradiction

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyContradiction]:
        stmt = (
            select(BuddyContradiction)
            .where(BuddyContradiction.session_id == session_id)
            .order_by(BuddyContradiction.created_at.asc())
        )
        return list(db.scalars(stmt).all())
