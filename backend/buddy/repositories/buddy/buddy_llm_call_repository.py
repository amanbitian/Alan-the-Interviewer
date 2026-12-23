from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_llm_call import BuddyLlmCall
from buddy.repositories.buddy._base import BaseRepository


class BuddyLlmCallRepository(BaseRepository[BuddyLlmCall]):
    model = BuddyLlmCall

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyLlmCall]:
        stmt = (
            select(BuddyLlmCall)
            .where(BuddyLlmCall.session_id == session_id)
            .order_by(BuddyLlmCall.created_at.asc())
        )
        return list(db.scalars(stmt).all())
