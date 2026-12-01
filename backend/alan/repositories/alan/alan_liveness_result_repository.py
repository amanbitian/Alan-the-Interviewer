from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_liveness_result import AlanLivenessResult
from alan.repositories.alan._base import BaseRepository


class AlanLivenessResultRepository(BaseRepository[AlanLivenessResult]):
    model = AlanLivenessResult

    def find_by_session(self, db: Session, session_id: str) -> list[AlanLivenessResult]:
        stmt = (
            select(AlanLivenessResult)
            .where(AlanLivenessResult.session_id == session_id)
            .order_by(AlanLivenessResult.created_at.asc())
        )
        return list(db.scalars(stmt).all())
