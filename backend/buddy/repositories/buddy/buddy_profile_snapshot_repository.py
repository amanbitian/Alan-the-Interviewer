from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_profile_snapshot import BuddyProfileSnapshot
from buddy.repositories.buddy._base import BaseRepository


class BuddyProfileSnapshotRepository(BaseRepository[BuddyProfileSnapshot]):
    model = BuddyProfileSnapshot

    def find_by_user_and_checksum(
        self, db: Session, user_id: int, checksum: str
    ) -> Optional[BuddyProfileSnapshot]:
        stmt = (
            select(BuddyProfileSnapshot)
            .where(BuddyProfileSnapshot.user_id == user_id, BuddyProfileSnapshot.checksum == checksum)
            .limit(1)
        )
        return db.scalars(stmt).first()
