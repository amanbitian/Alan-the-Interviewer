from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_audit_log import BuddyAuditLog
from buddy.repositories.buddy._base import BaseRepository


class BuddyAuditLogRepository(BaseRepository[BuddyAuditLog]):
    model = BuddyAuditLog

    def count_actions_by_session(
        self, db: Session, session_id: str, actions: list[str]
    ) -> dict[str, int]:
        """Counts audit rows per action for the given session (proctoring metrics)."""
        if not actions:
            return {}
        stmt = (
            select(BuddyAuditLog.action, func.count().label("cnt"))
            .where(BuddyAuditLog.session_id == session_id, BuddyAuditLog.action.in_(actions))
            .group_by(BuddyAuditLog.action)
        )
        return {action: int(cnt) for action, cnt in db.execute(stmt).all()}

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyAuditLog]:
        stmt = (
            select(BuddyAuditLog)
            .where(BuddyAuditLog.session_id == session_id)
            .order_by(BuddyAuditLog.created_at.asc())
        )
        return list(db.scalars(stmt).all())
