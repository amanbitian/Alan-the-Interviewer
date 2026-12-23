"""Port of server/services/alan/AuditLogService.ts.

Append-only audit trail. The application DB user should not have UPDATE
or DELETE grants on `alan_audit_log`.

`actor_id` is stored as CHAR(36) in the schema so we always serialize to a
string here (numeric user ids are coerced via `str(...)`).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Literal, Optional, Union

from sqlalchemy import select

from buddy.db import db_session

logger = logging.getLogger("buddy.audit_log_service")

AuditActorType = Literal["candidate", "reviewer", "system"]


def _js_string(value: Any) -> str:
    """`String(actorId)` — a float id prints the JS way (`5.0` → "5")."""
    if isinstance(value, (bool, int, float)):
        from buddy.services.buddy.brain.types._zod import js_number_to_string

        return js_number_to_string(value)
    return str(value)


class AuditLogService:
    def append(
        self,
        session_id: Optional[str],
        actor_type: str,
        actor_id: Union[str, int, None],
        action: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            from buddy.models.buddy.buddy_audit_log import BuddyAuditLog

            with db_session() as s:
                entity = BuddyAuditLog(
                    session_id=session_id,
                    actor_type=actor_type,
                    actor_id=None if actor_id is None else _js_string(actor_id),
                    action=action,
                    payload=payload if payload is not None else None,
                )
                s.add(entity)
        except Exception as err:  # noqa: BLE001 — audit must never break the caller
            logger.warning(
                "[BuddyAuditLog] failed to append audit entry",
                extra={"error": str(err), "sessionId": session_id, "action": action},
            )

    def append_once(
        self,
        session_id: str,
        actor_type: str,
        actor_id: Union[str, int, None],
        action: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Append a row only if no row with the same (session_id, action) pair
        already exists. For events the candidate UI can fire multiple times
        (e.g. realtime-token re-mints on reconnect emit `room_entered`) where
        only the first occurrence should land in the funnel.
        """
        try:
            from buddy.models.buddy.buddy_audit_log import BuddyAuditLog

            with db_session() as s:
                existing = s.execute(
                    select(BuddyAuditLog.id)
                    .where(BuddyAuditLog.session_id == session_id, BuddyAuditLog.action == action)
                    .limit(1)
                ).first()
            if existing:
                return
            self.append(session_id, actor_type, actor_id, action, payload)
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddyAuditLog] appendOnce failed",
                extra={"error": str(err), "sessionId": session_id, "action": action},
            )
