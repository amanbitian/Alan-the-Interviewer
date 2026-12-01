from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_contradiction import AlanContradiction
from alan.repositories.alan._base import BaseRepository


class AlanContradictionRepository(BaseRepository[AlanContradiction]):
    model = AlanContradiction

    def find_by_session(self, db: Session, session_id: str) -> list[AlanContradiction]:
        stmt = (
            select(AlanContradiction)
            .where(AlanContradiction.session_id == session_id)
            .order_by(AlanContradiction.created_at.asc())
        )
        return list(db.scalars(stmt).all())
