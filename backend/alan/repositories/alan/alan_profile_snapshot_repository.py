from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_profile_snapshot import AlanProfileSnapshot
from alan.repositories.alan._base import BaseRepository


class AlanProfileSnapshotRepository(BaseRepository[AlanProfileSnapshot]):
    model = AlanProfileSnapshot

    def find_by_user_and_checksum(
        self, db: Session, user_id: int, checksum: str
    ) -> Optional[AlanProfileSnapshot]:
        stmt = (
            select(AlanProfileSnapshot)
            .where(AlanProfileSnapshot.user_id == user_id, AlanProfileSnapshot.checksum == checksum)
            .limit(1)
        )
        return db.scalars(stmt).first()
