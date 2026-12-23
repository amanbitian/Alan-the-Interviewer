from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_turn_evaluation import BuddyTurnEvaluation
from buddy.repositories.buddy._base import BaseRepository


class BuddyTurnEvaluationRepository(BaseRepository[BuddyTurnEvaluation]):
    model = BuddyTurnEvaluation

    def find_by_turn(self, db: Session, turn_id: str) -> Optional[BuddyTurnEvaluation]:
        stmt = select(BuddyTurnEvaluation).where(BuddyTurnEvaluation.turn_id == turn_id).limit(1)
        return db.scalars(stmt).first()

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyTurnEvaluation]:
        stmt = (
            select(BuddyTurnEvaluation)
            .where(BuddyTurnEvaluation.session_id == session_id)
            .order_by(BuddyTurnEvaluation.created_at.asc())
        )
        return list(db.scalars(stmt).all())
