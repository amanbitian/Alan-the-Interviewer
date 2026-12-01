from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_interview_plan import AlanInterviewPlan
from alan.repositories.alan._base import BaseRepository


class AlanInterviewPlanRepository(BaseRepository[AlanInterviewPlan]):
    model = AlanInterviewPlan

    def find_by_session(self, db: Session, session_id: str) -> Optional[AlanInterviewPlan]:
        stmt = select(AlanInterviewPlan).where(AlanInterviewPlan.session_id == session_id).limit(1)
        return db.scalars(stmt).first()
