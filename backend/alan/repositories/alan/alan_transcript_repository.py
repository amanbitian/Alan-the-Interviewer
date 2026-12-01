from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_transcript import AlanTranscript
from alan.repositories.alan._base import BaseRepository


class AlanTranscriptRepository(BaseRepository[AlanTranscript]):
    model = AlanTranscript

    def find_by_session(self, db: Session, session_id: str) -> list[AlanTranscript]:
        stmt = (
            select(AlanTranscript)
            .where(AlanTranscript.session_id == session_id)
            .order_by(AlanTranscript.created_at.asc())
        )
        return list(db.scalars(stmt).all())
