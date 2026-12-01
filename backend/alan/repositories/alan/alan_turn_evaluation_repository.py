from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_turn_evaluation import AlanTurnEvaluation
from alan.repositories.alan._base import BaseRepository


class AlanTurnEvaluationRepository(BaseRepository[AlanTurnEvaluation]):
    model = AlanTurnEvaluation

    def find_by_turn(self, db: Session, turn_id: str) -> Optional[AlanTurnEvaluation]:
        stmt = select(AlanTurnEvaluation).where(AlanTurnEvaluation.turn_id == turn_id).limit(1)
        return db.scalars(stmt).first()

    def find_by_session(self, db: Session, session_id: str) -> list[AlanTurnEvaluation]:
        stmt = (
            select(AlanTurnEvaluation)
            .where(AlanTurnEvaluation.session_id == session_id)
            .order_by(AlanTurnEvaluation.created_at.asc())
        )
        return list(db.scalars(stmt).all())
