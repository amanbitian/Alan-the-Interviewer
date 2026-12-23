from __future__ import annotations

import copy
import json
from typing import Any, Literal, Optional, Sequence

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_interview_session import (
    BuddyInterviewSession,
    BuddyNetworkEnvironmentPayload,
    BuddyNetworkTelemetryReading,
)
from buddy.models._common import utcnow
from buddy.repositories.buddy._base import BaseRepository

# TS `BuddyProctoringCounterField` used camelCase property names; the Python
# attributes are the DB column names.
BuddyProctoringCounterField = Literal[
    "tab_switch_count", "fullscreen_exit_count", "external_screen_count"
]
_COUNTER_FIELDS = {"tab_switch_count", "fullscreen_exit_count", "external_screen_count"}


def _empty_telemetry() -> dict[str, Any]:
    return {"readings": []}


class BuddyInterviewSessionRepository(BaseRepository[BuddyInterviewSession]):
    model = BuddyInterviewSession

    def increment_proctoring_counter(
        self, db: Session, session_id: str, field: BuddyProctoringCounterField
    ) -> int:
        """Atomically bumps a proctoring counter without touching other session
        columns. COALESCE so the first increment from NULL lands at 1."""
        if field not in _COUNTER_FIELDS:
            raise ValueError(f"Unknown proctoring counter field: {field}")
        col = getattr(BuddyInterviewSession, field)
        db.execute(
            update(BuddyInterviewSession)
            .where(BuddyInterviewSession.id == session_id)
            .values({col: func.coalesce(col, 0) + 1})
            .execution_options(synchronize_session=False)
        )
        value = db.scalar(select(col).where(BuddyInterviewSession.id == session_id))
        return value if value is not None else 1

    def append_network_reading(
        self, db: Session, session_id: str, reading: BuddyNetworkTelemetryReading
    ) -> None:
        """Appends one reading to `network_telemetry.readings`, self-initialising
        the column so it works whether or not `set_network_environment` ran.

        MySQL: atomic JSON_ARRAY_APPEND (same SQL as the TS repo) — avoids a
        read-modify-write race between concurrent per-minute submissions.
        Other dialects: row-locked read-modify-write (SQLite serialises writers).
        """
        if db.get_bind().dialect.name == "mysql":
            db.execute(
                text(
                    "UPDATE alan_interview_sessions SET network_telemetry = "
                    "JSON_ARRAY_APPEND(COALESCE(network_telemetry, JSON_OBJECT('readings', JSON_ARRAY())),"
                    " '$.readings', CAST(:reading AS JSON)), updated_at = :now WHERE id = :sid"
                ),
                # TypeORM's UpdateQueryBuilder also bumps the @UpdateDateColumn.
                {"reading": json.dumps(reading), "sid": session_id, "now": utcnow()},
            )
            return
        self._rmw_telemetry(db, session_id, lambda t: t.setdefault("readings", []).append(dict(reading)))

    def set_network_environment(
        self,
        db: Session,
        session_id: str,
        env: BuddyNetworkEnvironmentPayload,
        ip_address: Optional[str],
    ) -> None:
        """Sets the once-per-session network/device fields, self-initialising the
        column the same way as `append_network_reading` so it never clobbers an
        already-started `readings` array. `isVpnDetected` is always JSON null —
        no VPN-detection vendor is wired up.

        (TS signature took `env & {ipAddress}`; here `ip_address` is separate.)
        """
        mac = env.get("macAddress")
        net_type = env.get("networkType")
        if db.get_bind().dialect.name == "mysql":
            db.execute(
                text(
                    "UPDATE alan_interview_sessions SET network_telemetry = "
                    "JSON_SET(COALESCE(network_telemetry, JSON_OBJECT('readings', JSON_ARRAY())),"
                    " '$.ipAddress', :ip, '$.macAddress', :mac, '$.isVpnDetected', CAST('null' AS JSON),"
                    " '$.networkType', :nt), updated_at = :now WHERE id = :sid"
                ),
                # TypeORM's UpdateQueryBuilder also bumps the @UpdateDateColumn.
                {"ip": ip_address, "mac": mac, "nt": net_type, "sid": session_id, "now": utcnow()},
            )
            return

        def _apply(t: dict[str, Any]) -> None:
            t.setdefault("readings", [])
            t["ipAddress"] = ip_address
            t["macAddress"] = mac
            t["isVpnDetected"] = None
            t["networkType"] = net_type

        self._rmw_telemetry(db, session_id, _apply)

    def _rmw_telemetry(self, db: Session, session_id: str, mutate: Any) -> None:
        current = db.scalar(
            select(BuddyInterviewSession.network_telemetry)
            .where(BuddyInterviewSession.id == session_id)
            .with_for_update()
        )
        telemetry = copy.deepcopy(current) if current else _empty_telemetry()
        mutate(telemetry)
        db.execute(
            update(BuddyInterviewSession)
            .where(BuddyInterviewSession.id == session_id)
            .values(network_telemetry=telemetry)
            .execution_options(synchronize_session=False)
        )

    def find_by_id(self, db: Session, id: str) -> Optional[BuddyInterviewSession]:
        return db.scalars(select(BuddyInterviewSession).where(BuddyInterviewSession.id == id).limit(1)).first()

    def find_by_submit_ids(self, db: Session, submit_ids: list[int]) -> list[BuddyInterviewSession]:
        if not submit_ids:
            return []
        stmt = select(BuddyInterviewSession).where(BuddyInterviewSession.submit_id.in_(submit_ids))
        return list(db.scalars(stmt).all())

    def find_by_id_and_user(
        self, db: Session, id: str, user_id: int
    ) -> Optional[BuddyInterviewSession]:
        stmt = select(BuddyInterviewSession).where(
            BuddyInterviewSession.id == id, BuddyInterviewSession.user_id == user_id
        )
        return db.scalars(stmt.limit(1)).first()

    def find_by_submit_id(self, db: Session, submit_id: int) -> Optional[BuddyInterviewSession]:
        stmt = (
            select(BuddyInterviewSession)
            .where(BuddyInterviewSession.submit_id == submit_id)
            .order_by(BuddyInterviewSession.created_at.desc())
            .limit(1)
        )
        return db.scalars(stmt).first()

    def find_many_for_reviewer(
        self,
        db: Session,
        *where: Any,
        order_by: Sequence[Any] = (),
        offset: Optional[int] = None,
        limit: Optional[int] = None,
        options: Sequence[Any] = (),
    ) -> tuple[list[BuddyInterviewSession], int]:
        """TypeORM `findAndCount(options)` — returns (page rows, total count).
        TS took a free-form FindManyOptions; here: where-clauses, order_by,
        offset/limit (skip/take) and loader options (relations)."""
        base = select(BuddyInterviewSession).where(*where)
        total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
        stmt = base.options(*options).order_by(*order_by)
        if offset is not None:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        return list(db.scalars(stmt).unique().all()), total
