"""Local addition: microphone and voice failures seen by the candidate's browser.

A silent microphone, a dead recorder, speech nobody could transcribe or a reply
Buddy never spoke all happen in the browser, so the server cannot see them. The
room reports each one here, and the reviewer sees them on the session page.

These are faults, not behaviour. They are kept apart from the proctoring events
(tab switches, fullscreen exits) so that broken equipment never counts against a
candidate: they have their own audit action, which no scorer or rule reads, and
no session counter. Only a kind, a time and a short technical note are stored,
never anything the candidate said.

Dependency-free at import time: the API schema module reads PROBLEM_KINDS.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

ACTION = "session.technical_problem"
# Already reported by the integrity hooks when the microphone track ends or mutes.
MIC_STOPPED_ACTION = "session.mic_disabled"
MAX_DETAIL = 200
# A browser stuck in a failing loop must not fill the audit log.
MAX_PER_SESSION = 200

# kind → (what failed, what the reviewer reads)
PROBLEM_KINDS: dict[str, tuple[str, str]] = {
    "mic_silent": ("mic", "The microphone was on but sent no sound at all"),
    "mic_unreadable": ("mic", "The browser could not read the microphone level"),
    "mic_lost": ("mic", "The microphone was disconnected"),
    "recorder_failed": ("mic", "The browser could not record the answer"),
    "no_speech": ("mic", "Nothing was heard while Buddy waited for an answer"),
    "recognition_failed": ("mic", "The browser's speech recognition stopped working"),
    "speech_not_recognised": ("mic", "The candidate spoke, but no words were recognised"),
    "voice_not_played": ("voice", "Buddy's voice did not play (the question was still on screen)"),
    "voice_fallback": ("voice", "Buddy's own voice failed, so the browser's voice was used"),
}
_MIC_STOPPED = ("mic", "The microphone was disconnected or muted")


def _naive_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def _parse(value: Any) -> Optional[datetime]:
    try:
        return _naive_utc(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except ValueError:
        return None


def _iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def record(session_id: str, user_id: int, kind: str, detail: Optional[str] = None, at: Any = None) -> bool:
    """Stores one report. The caller has checked that the session is the candidate's."""
    from sqlalchemy import func, select

    from buddy.container import Container
    from buddy.db import db_session
    from buddy.metrics import record_technical_problem
    from buddy.models.buddy import BuddyAuditLog
    from buddy.services.buddy.audit_log_service import AuditLogService

    from buddy.services.buddy import feature_switches as fs

    if kind not in PROBLEM_KINDS or not fs.is_on(fs.PROBLEM_REPORTS, session_id):
        return False
    with db_session() as s:
        stored = s.scalar(select(func.count()).select_from(BuddyAuditLog).where(
            BuddyAuditLog.session_id == session_id, BuddyAuditLog.action == ACTION))
    if (stored or 0) >= MAX_PER_SESSION:
        return False
    payload: dict[str, Any] = {"kind": kind}
    if detail:
        payload["detail"] = detail[:MAX_DETAIL]
    # When it happened: a report made while offline arrives later.
    happened = _parse(at) if at else None
    if happened:
        payload["at"] = _iso(happened)
    Container.get(AuditLogService).append(session_id, "candidate", user_id, ACTION, payload)
    record_technical_problem(kind)
    return True


def session_problems(session_id: str) -> dict[str, Any]:
    """The session's problems, oldest first, for the reviewer."""
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyAuditLog, BuddyInterviewSession
    from buddy.services.buddy import feature_switches as fs

    if not fs.is_on(fs.PROBLEM_REPORTS):
        return {"sessionId": session_id, "problems": []}
    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        started = _naive_utc(session.started_at) if session is not None and session.started_at else None
        rows = [(r.action, dict(r.payload or {}), _naive_utc(r.created_at)) for r in s.scalars(
            select(BuddyAuditLog).where(BuddyAuditLog.session_id == session_id,
                                        BuddyAuditLog.action.in_([ACTION, MIC_STOPPED_ACTION])))]
    items = []
    for action, payload, created in rows:
        kind = "mic_stopped" if action == MIC_STOPPED_ACTION else str(payload.get("kind"))
        area, label = _MIC_STOPPED if action == MIC_STOPPED_ACTION else PROBLEM_KINDS.get(kind, ("mic", kind))
        at = _parse(payload["at"]) if payload.get("at") else None
        at = at or created
        items.append({
            "kind": kind, "area": area, "label": label, "detail": payload.get("detail"), "at": _iso(at),
            "secondsIn": max(0, round((at - started).total_seconds())) if started else None,
        })
    items.sort(key=lambda i: i["at"])
    return {"sessionId": session_id, "problems": items}
