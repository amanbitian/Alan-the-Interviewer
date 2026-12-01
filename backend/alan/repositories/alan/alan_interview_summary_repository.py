from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_interview_summary import AlanInterviewSummary
from alan.repositories.alan._base import BaseRepository


class AlanInterviewSummaryRepository(BaseRepository[AlanInterviewSummary]):
    model = AlanInterviewSummary

    def find_by_session(self, db: Session, session_id: str) -> Optional[AlanInterviewSummary]:
        stmt = (
            select(AlanInterviewSummary).where(AlanInterviewSummary.session_id == session_id).limit(1)
        )
        return db.scalars(stmt).first()
