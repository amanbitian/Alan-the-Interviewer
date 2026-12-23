"""Safe reconnect (local addition, offline_plan row 1.3).

Refreshing or closing the tab used to abandon the interview at once. Now the
page-hide signal pauses it: the candidate has `BUDDY_RECONNECT_GRACE_SECONDS`
(default 300) to come back to the same question, and the interview clock does
not run while they are away. Only the Leave button, or not coming back in time,
ends the interview.

    disconnected ──► paused_at / resume_by set ──► returned() on the welcome-back
    screen (time for the device check is added once) ──► resume() on entering the
    room (the time away is added to paused_seconds, the clock runs again)

    nobody returns ──► expire_paused() (the minute sweep) abandons it

Every pause and return is written to the audit log, so a reviewer can see how
often and for how long the candidate was away. Improved mode only: production
mode keeps the immediate abandon.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, select, update

from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy import BuddyInterviewSession, BuddyInterviewTurn
from buddy.models.buddy.buddy_liveness_result import BuddyLivenessResult
from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE
from buddy.services.buddy.types.enums import SessionStatus
from buddy.timeutil import utc_now

logger = logging.getLogger("buddy.reconnect")

DISCONNECTED = "disconnected"
ABANDON_REASON = "reconnect_timeout"
# A returning candidate repeats the device check: that must not use up the grace.
SETUP_SECONDS = 300


def grace_seconds() -> int:
    """0 = off (a closed tab abandons the interview, as in production)."""
    from buddy.config import get_properties

    if get_properties().fidelity_mode != "improved":
        return 0
    try:
        return max(0, int(os.environ.get("BUDDY_RECONNECT_GRACE_SECONDS") or 300))
    except ValueError:
        return 300


def _applies(session: BuddyInterviewSession) -> bool:
    # A practice interview runs against a fixed end time and has its own resume.
    return (
        grace_seconds() > 0
        and session.status == SessionStatus.IN_PROGRESS.value
        and session.interview_type != MOCK_INTERVIEW_TYPE
    )


def _audit(session: BuddyInterviewSession, actor: str, action: str, payload: dict[str, Any]) -> None:
    from buddy.services.buddy.audit_log_service import AuditLogService

    Container.get(AuditLogService).append(
        session.id, actor, session.user_id if actor == "candidate" else None, action, payload
    )


def _write(session_id: str, *where: Any, **values: Any) -> bool:
    """One conditional update, so two requests cannot both pause or resume."""
    with db_session() as s:
        result = s.execute(
            update(BuddyInterviewSession)
            .where(
                BuddyInterviewSession.id == session_id,
                BuddyInterviewSession.status == SessionStatus.IN_PROGRESS.value,
                *where,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1


def _reload(session: BuddyInterviewSession) -> BuddyInterviewSession:
    with db_session() as s:
        return s.get(BuddyInterviewSession, session.id) or session


def pause(session: BuddyInterviewSession) -> bool:
    """The candidate's page went away. True when the interview is now paused
    (False: the feature does not apply, and the caller abandons as before)."""
    if not _applies(session):
        return False
    now = utc_now()
    if _write(
        session.id, BuddyInterviewSession.paused_at.is_(None),
        paused_at=now, resume_by=now + timedelta(seconds=grace_seconds()),
    ):
        _audit(session, "candidate", "session.paused", {"reason": DISCONNECTED, "graceSeconds": grace_seconds()})
        logger.info("[reconnect] paused session_id=%s", session.id)
    return _reload(session).status == SessionStatus.IN_PROGRESS.value


def returned(session: BuddyInterviewSession) -> BuddyInterviewSession:
    """The candidate opened the interview again: abandon it when they are too
    late, otherwise hold the clock while they redo the device check."""
    if not _applies(session):
        return session
    now = utc_now()
    if session.paused_at is None:
        # No page-hide signal arrived (browser crash, power cut): they were last
        # seen at their latest turn or once-a-minute presence check.
        _write(
            session.id, BuddyInterviewSession.paused_at.is_(None),
            paused_at=min(now, _last_seen(session) or now),
            resume_by=now + timedelta(seconds=grace_seconds() + SETUP_SECONDS),
        )
        return _reload(session)
    if session.resume_by is not None and now > session.resume_by:
        _expire(session, now)
        return _reload(session)
    # From the pause, not from now, so reopening the page cannot extend it again.
    resume_by = session.paused_at + timedelta(seconds=grace_seconds() + SETUP_SECONDS)
    if session.resume_by is None or resume_by > session.resume_by:
        _write(session.id, BuddyInterviewSession.paused_at == session.paused_at, resume_by=resume_by)
    return _reload(session)


def resume(session: BuddyInterviewSession) -> None:
    """The candidate is in the room again: start the clock where it stopped."""
    paused_at = session.paused_at
    if paused_at is None or session.status != SessionStatus.IN_PROGRESS.value:
        return
    away = max(0, round((utc_now() - paused_at).total_seconds()))
    if not _write(
        session.id, BuddyInterviewSession.paused_at == paused_at,
        paused_at=None, resume_by=None,
        paused_seconds=func.coalesce(BuddyInterviewSession.paused_seconds, 0) + away,
    ):
        return  # another request resumed it first
    from buddy.tech.brain import TechBrain
    from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

    if session.interview_type == BUDDY_TECH_INTERVIEW_TYPE:
        Container.get(TechBrain).skip_time(session.id, away * 1000)
    _audit(session, "candidate", "session.reconnected", {"awaySeconds": away})
    logger.info("[reconnect] resumed session_id=%s away_s=%s", session.id, away)


def expire_paused(now: Optional[datetime] = None) -> int:
    """Abandon the interviews nobody returned to in time (run every minute)."""
    now = now or utc_now()
    with db_session() as s:
        late = list(s.scalars(select(BuddyInterviewSession).where(
            BuddyInterviewSession.status == SessionStatus.IN_PROGRESS.value,
            BuddyInterviewSession.resume_by < now,
        )))
    count = 0
    for session in late:
        try:
            count += _expire(session, now)
        except Exception:  # noqa: BLE001 - one bad row must not stop the rest
            logger.exception("[reconnect] could not expire session_id=%s", session.id)
    return count


def _expire(session: BuddyInterviewSession, now: datetime) -> bool:
    # Guarded on resume_by, so a candidate who got back in meanwhile is kept.
    if not _write(session.id, BuddyInterviewSession.resume_by < now, status=SessionStatus.ABANDONED.value):
        return False
    with db_session() as s:
        turn_count = s.scalar(
            select(func.count()).select_from(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == session.id)
        )
    _audit(session, "system", "session.abandoned", {"reason": ABANDON_REASON, "turn_count": int(turn_count or 0)})
    logger.info("[reconnect] abandoned session_id=%s (not back in time)", session.id)
    return True


def _last_seen(session: BuddyInterviewSession) -> Optional[datetime]:
    with db_session() as s:
        seen = [
            s.scalar(select(func.max(model.created_at)).where(model.session_id == session.id))
            for model in (BuddyInterviewTurn, BuddyLivenessResult)
        ]
    return max((t for t in [*seen, session.started_at] if t is not None), default=None)


def clock_start(session: BuddyInterviewSession) -> Optional[datetime]:
    """When the interview would have started had the candidate never been away."""
    if session.started_at is None:
        return None
    return session.started_at + timedelta(seconds=session.paused_seconds or 0)


def status_fields(session: BuddyInterviewSession) -> dict[str, Any]:
    """For the candidate's status poll: interview time used, without time away."""
    start = clock_start(session)
    if start is None or not _applies(session):
        return {}
    return {"elapsedSeconds": max(0, round(((session.paused_at or utc_now()) - start).total_seconds()))}


def resumable(track_challenge_id: int) -> Optional[dict[str, Any]]:
    """The interview this candidate can return to. `secondsLeft` is None when
    the browser died without a page-hide signal: nothing is counting down then."""
    with db_session() as s:
        session = s.scalars(
            select(BuddyInterviewSession)
            .where(BuddyInterviewSession.track_challenge_id == track_challenge_id)
            .order_by(BuddyInterviewSession.created_at.desc())
            .limit(1)
        ).first()
    if session is None or not _applies(session):
        return None
    if session.resume_by is None:
        return {"secondsLeft": None}
    left = int((session.resume_by - utc_now()).total_seconds())
    return {"secondsLeft": left} if left > 0 else None
