from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_risk_flag import BuddyRiskFlag
from buddy.repositories.buddy._base import BaseRepository


class BuddyRiskFlagRepository(BaseRepository[BuddyRiskFlag]):
    model = BuddyRiskFlag

    def count_by_session_ids(self, db: Session, session_ids: list[str]) -> dict[str, int]:
        """`session_id → count` for every id in the input, in one aggregate query.
        Missing ids map to 0 at the caller site."""
        if not session_ids:
            return {}
        stmt = (
            select(BuddyRiskFlag.session_id, func.count().label("count"))
            .where(BuddyRiskFlag.session_id.in_(session_ids))
            .group_by(BuddyRiskFlag.session_id)
        )
        return {sid: int(count) for sid, count in db.execute(stmt).all()}
