"""Port of `server/services/alan/NetworkTelemetryService.ts`.

Candidate network diagnostics — per-minute speed/ping/packet-loss
readings plus once-per-session IP/device-fingerprint/network-type facts,
persisted to `alan_interview_sessions.network_telemetry`. Signals only:
nothing here feeds the verdict pipeline, and every write is best-effort
from the caller's perspective (the candidate UI never blocks the
interview on a telemetry failure).

The hosted repository uses MySQL `JSON_SET` / `JSON_ARRAY_APPEND` for atomic
in-place updates. Locally (SQLite by default) the same semantics are applied
as a row-locked read-modify-write inside one unit of work.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from sqlalchemy import select

from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy import BuddyInterviewSession
from buddy.services.buddy.session_service import SessionService

# Hard ceiling on the download-probe size — keeps the endpoint from being
# abused as a general-purpose bandwidth sink. 256KB is enough to get a
# stable timing sample even on a fast connection without meaningfully
# competing with the live interview call's own bandwidth.
MAX_PROBE_BYTES = 256 * 1024


def _base_telemetry(current: Any) -> dict[str, Any]:
    """`COALESCE(network_telemetry, JSON_OBJECT('readings', JSON_ARRAY()))` —
    returns a fresh copy so SQLAlchemy sees the JSON column as changed."""
    if isinstance(current, dict):
        telemetry = dict(current)
    else:
        telemetry = {"readings": []}
    return telemetry


class NetworkTelemetryService:
    def __init__(self) -> None:
        self.session_service: SessionService = Container.get(SessionService)

    def record_environment(
        self,
        session_id: str,
        user_id: int,
        payload: dict[str, Any],
        context: dict[str, Any],
    ) -> None:
        """Records the once-per-session environment facts. `ipAddress` must be
        resolved by the caller from the request itself (see the consent route's
        public-IP extraction) — never trusted from the client body."""
        self.session_service.load_for_candidate(session_id, user_id)
        self._set_network_environment(
            session_id,
            {
                "ipAddress": context.get("ipAddress"),
                "macAddress": payload.get("macAddress"),
                "networkType": payload.get("networkType"),
            },
        )

    def record_reading(self, session_id: str, user_id: int, reading: dict[str, Any]) -> None:
        """Appends one per-minute reading to `network_telemetry.readings`."""
        self.session_service.load_for_candidate(session_id, user_id)
        self._append_network_reading(session_id, reading)

    def probe_download_payload(self, size_bytes: int) -> bytes:
        """Random byte buffer for the download-speed probe. Random (not zeroed)
        bytes so intermediate proxies/CDNs can't compress the response and
        skew the client's timing measurement."""
        size = max(0, min(int(size_bytes), MAX_PROBE_BYTES))
        return b"" if size == 0 else os.urandom(size)

    # ── BuddyInterviewSessionRepository JSON helpers ─────────────────────────
    def _append_network_reading(self, session_id: str, reading: dict[str, Any]) -> None:
        """Appends one reading to `network_telemetry.readings`. Self-initializes
        the column so it works whether or not `_set_network_environment` has
        run yet."""
        with db_session() as s:
            session = s.scalars(
                select(BuddyInterviewSession).where(BuddyInterviewSession.id == session_id).with_for_update()
            ).first()
            if session is None:
                return
            telemetry = _base_telemetry(session.network_telemetry)
            # JSON_ARRAY_APPEND ignores a path that identifies no value.
            if "readings" not in telemetry:
                return
            readings = telemetry["readings"]
            # JSON_ARRAY_APPEND on a non-array path wraps the value into an array.
            if not isinstance(readings, list):
                readings = [readings]
            telemetry["readings"] = [*readings, reading]
            session.network_telemetry = telemetry

    def _set_network_environment(self, session_id: str, env: dict[str, Optional[str]]) -> None:
        """Sets the once-per-session network/device environment fields,
        self-initializing the column the same way as `_append_network_reading`
        so it never clobbers an already-started `readings` array.
        `isVpnDetected` is always written as JSON null — no VPN-detection
        vendor is wired up yet."""
        with db_session() as s:
            session = s.scalars(
                select(BuddyInterviewSession).where(BuddyInterviewSession.id == session_id).with_for_update()
            ).first()
            if session is None:
                return
            telemetry = _base_telemetry(session.network_telemetry)
            telemetry["ipAddress"] = env.get("ipAddress")
            telemetry["macAddress"] = env.get("macAddress")
            telemetry["isVpnDetected"] = None
            telemetry["networkType"] = env.get("networkType")
            session.network_telemetry = telemetry
