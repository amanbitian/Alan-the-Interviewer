from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_transcript import BuddyTranscript
from buddy.repositories.buddy._base import BaseRepository


class BuddyTranscriptRepository(BaseRepository[BuddyTranscript]):
    model = BuddyTranscript

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyTranscript]:
        stmt = (
            select(BuddyTranscript)
            .where(BuddyTranscript.session_id == session_id)
            .order_by(BuddyTranscript.created_at.asc())
        )
        return list(db.scalars(stmt).all())
