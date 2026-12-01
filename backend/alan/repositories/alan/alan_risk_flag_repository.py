from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from alan.models.alan.alan_risk_flag import AlanRiskFlag
from alan.repositories.alan._base import BaseRepository


class AlanRiskFlagRepository(BaseRepository[AlanRiskFlag]):
    model = AlanRiskFlag

    def count_by_session_ids(self, db: Session, session_ids: list[str]) -> dict[str, int]:
        """`session_id → count` for every id in the input, in one aggregate query.
        Missing ids map to 0 at the caller site."""
        if not session_ids:
            return {}
        stmt = (
            select(AlanRiskFlag.session_id, func.count().label("count"))
            .where(AlanRiskFlag.session_id.in_(session_ids))
            .group_by(AlanRiskFlag.session_id)
        )
        return {sid: int(count) for sid, count in db.execute(stmt).all()}
