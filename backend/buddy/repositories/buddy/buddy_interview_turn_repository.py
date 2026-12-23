from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn
from buddy.repositories.buddy._base import BaseRepository


class BuddyInterviewTurnRepository(BaseRepository[BuddyInterviewTurn]):
    model = BuddyInterviewTurn

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyInterviewTurn]:
        stmt = (
            select(BuddyInterviewTurn)
            .where(BuddyInterviewTurn.session_id == session_id)
            .order_by(BuddyInterviewTurn.sequence_num.asc())
        )
        return list(db.scalars(stmt).all())

    def next_sequence_num(self, db: Session, session_id: str) -> int:
        stmt = (
            select(BuddyInterviewTurn.sequence_num)
            .where(BuddyInterviewTurn.session_id == session_id)
            .order_by(BuddyInterviewTurn.sequence_num.desc())
            .limit(1)
        )
        latest = db.scalar(stmt)
        return (latest or 0) + 1

    def find_by_sessions(self, db: Session, session_ids: list[str]) -> list[BuddyInterviewTurn]:
        """Batch form of `find_by_session` — ordered by session, then sequence."""
        if not session_ids:
            return []
        stmt = (
            select(BuddyInterviewTurn)
            .where(BuddyInterviewTurn.session_id.in_(session_ids))
            .order_by(BuddyInterviewTurn.session_id.asc(), BuddyInterviewTurn.sequence_num.asc())
        )
        return list(db.scalars(stmt).all())
