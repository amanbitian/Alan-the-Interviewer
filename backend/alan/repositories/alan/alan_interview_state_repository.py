from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_interview_state import AlanInterviewState
from alan.repositories.alan._base import BaseRepository


class AlanInterviewStateRepository(BaseRepository[AlanInterviewState]):
    model = AlanInterviewState

    def find_by_session(self, db: Session, session_id: str) -> Optional[AlanInterviewState]:
        stmt = select(AlanInterviewState).where(AlanInterviewState.session_id == session_id).limit(1)
        return db.scalars(stmt).first()
