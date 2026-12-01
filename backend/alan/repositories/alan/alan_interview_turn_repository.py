from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_interview_turn import AlanInterviewTurn
from alan.repositories.alan._base import BaseRepository


class AlanInterviewTurnRepository(BaseRepository[AlanInterviewTurn]):
    model = AlanInterviewTurn

    def find_by_session(self, db: Session, session_id: str) -> list[AlanInterviewTurn]:
        stmt = (
            select(AlanInterviewTurn)
            .where(AlanInterviewTurn.session_id == session_id)
            .order_by(AlanInterviewTurn.sequence_num.asc())
        )
        return list(db.scalars(stmt).all())

    def next_sequence_num(self, db: Session, session_id: str) -> int:
        stmt = (
            select(AlanInterviewTurn.sequence_num)
            .where(AlanInterviewTurn.session_id == session_id)
            .order_by(AlanInterviewTurn.sequence_num.desc())
            .limit(1)
        )
        latest = db.scalar(stmt)
        return (latest or 0) + 1

    def find_by_sessions(self, db: Session, session_ids: list[str]) -> list[AlanInterviewTurn]:
        """Batch form of `find_by_session` — ordered by session, then sequence."""
        if not session_ids:
            return []
        stmt = (
            select(AlanInterviewTurn)
            .where(AlanInterviewTurn.session_id.in_(session_ids))
            .order_by(AlanInterviewTurn.session_id.asc(), AlanInterviewTurn.sequence_num.asc())
        )
        return list(db.scalars(stmt).all())
