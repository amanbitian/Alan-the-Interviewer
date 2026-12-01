from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_evidence import AlanEvidence
from alan.repositories.alan._base import BaseRepository


class AlanEvidenceRepository(BaseRepository[AlanEvidence]):
    model = AlanEvidence

    def find_by_session(self, db: Session, session_id: str) -> list[AlanEvidence]:
        stmt = (
            select(AlanEvidence)
            .where(AlanEvidence.session_id == session_id)
            .order_by(AlanEvidence.created_at.asc())
        )
        return list(db.scalars(stmt).all())
