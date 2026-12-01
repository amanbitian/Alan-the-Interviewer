from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from alan.models.alan.alan_audit_log import AlanAuditLog
from alan.repositories.alan._base import BaseRepository


class AlanAuditLogRepository(BaseRepository[AlanAuditLog]):
    model = AlanAuditLog

    def count_actions_by_session(
        self, db: Session, session_id: str, actions: list[str]
    ) -> dict[str, int]:
        """Counts audit rows per action for the given session (proctoring metrics)."""
        if not actions:
            return {}
        stmt = (
            select(AlanAuditLog.action, func.count().label("cnt"))
            .where(AlanAuditLog.session_id == session_id, AlanAuditLog.action.in_(actions))
            .group_by(AlanAuditLog.action)
        )
        return {action: int(cnt) for action, cnt in db.execute(stmt).all()}

    def find_by_session(self, db: Session, session_id: str) -> list[AlanAuditLog]:
        stmt = (
            select(AlanAuditLog)
            .where(AlanAuditLog.session_id == session_id)
            .order_by(AlanAuditLog.created_at.asc())
        )
        return list(db.scalars(stmt).all())
