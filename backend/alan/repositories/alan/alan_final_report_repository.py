from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_final_report import AlanFinalReport
from alan.repositories.alan._base import BaseRepository


class AlanFinalReportRepository(BaseRepository[AlanFinalReport]):
    model = AlanFinalReport

    def find_by_session(self, db: Session, session_id: str) -> Optional[AlanFinalReport]:
        stmt = select(AlanFinalReport).where(AlanFinalReport.session_id == session_id).limit(1)
        return db.scalars(stmt).first()
