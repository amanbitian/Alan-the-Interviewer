from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_claim import BuddyClaim
from buddy.repositories.buddy._base import BaseRepository


class BuddyClaimRepository(BaseRepository[BuddyClaim]):
    model = BuddyClaim

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyClaim]:
        return list(db.scalars(select(BuddyClaim).where(BuddyClaim.session_id == session_id)).all())
