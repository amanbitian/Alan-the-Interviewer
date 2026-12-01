from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_claim import AlanClaim
from alan.repositories.alan._base import BaseRepository


class AlanClaimRepository(BaseRepository[AlanClaim]):
    model = AlanClaim

    def find_by_session(self, db: Session, session_id: str) -> list[AlanClaim]:
        return list(db.scalars(select(AlanClaim).where(AlanClaim.session_id == session_id)).all())
