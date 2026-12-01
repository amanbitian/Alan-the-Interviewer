from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_llm_call import AlanLlmCall
from alan.repositories.alan._base import BaseRepository


class AlanLlmCallRepository(BaseRepository[AlanLlmCall]):
    model = AlanLlmCall

    def find_by_session(self, db: Session, session_id: str) -> list[AlanLlmCall]:
        stmt = (
            select(AlanLlmCall)
            .where(AlanLlmCall.session_id == session_id)
            .order_by(AlanLlmCall.created_at.asc())
        )
        return list(db.scalars(stmt).all())
