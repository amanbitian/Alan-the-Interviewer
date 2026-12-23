"""Port of `server/services/alan/AbandonStaleSessionsService.ts`.

Hosted: run once a day by `server/services/cron/daily.ts`. Local: the API
layer schedules `run()` on a background timer.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select

from buddy.config import get_properties
from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy import BuddyInterviewSession, BuddyInterviewTurn
from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE, deadline
from buddy.services.buddy.session_service import SessionService
from buddy.services.buddy.types.enums import SessionStatus

logger = logging.getLogger("buddy.abandon_stale_sessions_service")

# VE-5042: an `in_progress` session created longer ago than this is treated as
# abandoned by the sweeper. The candidate-UI beacon (`/leave`) handles graceful
# exits promptly; this is the reliable backstop for the cases a beacon can
# never cover — browser crash, laptop sleep, network loss — that would
# otherwise leave the session `in_progress` forever.
#
# Set to 24h: well beyond the 25-min candidate-UI interview cap, so a session
# created within the last day is never swept out from under an active attempt.
STALE_IN_PROGRESS_MS = 24 * 60 * 60 * 1000


def _iso(dt: datetime) -> str:
    """JS `Date.prototype.toISOString()` for a naive-UTC datetime."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


class AbandonStaleSessionsService:
    def __init__(self) -> None:
        self.session_service: SessionService = Container.get(SessionService)

    def run(self) -> int:
        """Cron entry point (the hosted daily cron calls
        `abandonStaleInProgressSessions()`)."""
        self.complete_expired_mock_interviews()
        return self.abandon_stale_in_progress_sessions()

    def complete_expired_mock_interviews(self, now: Optional[datetime] = None) -> None:
        from buddy.services.buddy.orchestrator_service import OrchestratorService

        # Leave time for a recording submitted before the deadline to transcribe.
        cutoff = (now or utc_now()) - timedelta(minutes=1)
        with db_session() as s:
            candidates = list(s.scalars(select(BuddyInterviewSession).where(
                BuddyInterviewSession.interview_type == MOCK_INTERVIEW_TYPE,
                BuddyInterviewSession.status == SessionStatus.IN_PROGRESS.value,
                BuddyInterviewSession.started_at <= cutoff,
            )))
        for session in candidates:
            ends_at = deadline(session)
            if ends_at is not None and ends_at <= cutoff:
                try:
                    Container.get(OrchestratorService).complete_interview(session.id, session.user_id)
                except Exception:
                    logger.exception("Could not complete expired mock interview %s", session.id)

    def abandon_stale_in_progress_sessions(self, now: Optional[datetime] = None) -> int:
        """Finds every `in_progress` session created more than 24h ago and transitions
        it to `abandoned` (reason `timeout`, actor `system`). Scope is intentionally
        limited to `in_progress` (VE-5042) — pre-interview states are a different
        funnel stage and are left untouched.

        Filters on `created_at` (non-nullable, backed by `idx_sessions_created_at`)
        rather than `started_at`, per the cron rule "only sessions created before 24
        hours ago".

        Each session is handled independently in its own try/except so a single bad
        row never aborts the batch. Returns the number of sessions abandoned.
        """
        now = now or utc_now()
        cutoff = now - timedelta(milliseconds=STALE_IN_PROGRESS_MS)
        logger.info(
            f"[VE-5042][abandon-sweep] started cutoff={_iso(cutoff)} "
            "(in_progress sessions created before this are abandoned)"
        )

        with db_session() as s:
            stale = list(
                s.scalars(
                    select(BuddyInterviewSession)
                    .where(BuddyInterviewSession.status == SessionStatus.IN_PROGRESS.value)
                    .where(BuddyInterviewSession.interview_type != MOCK_INTERVIEW_TYPE)
                    .where(BuddyInterviewSession.created_at < cutoff)
                ).all()
            )

        logger.info(f"[VE-5042][abandon-sweep] found {len(stale)} stale in_progress session(s)")
        if len(stale) == 0:
            return 0

        abandoned = 0
        skipped = 0
        failed = 0
        for session in stale:
            try:
                from buddy.services.buddy.orchestrator_service import OrchestratorService

                if get_properties().improved and _active_since(session.id, cutoff):
                    # offline_plan 1.3: reloading no longer abandons a session,
                    # so "stale" is measured from the last turn, not creation.
                    skipped += 1
                    continue
                if OrchestratorService.reached_sign_off(session.id):
                    # Improved mode: Buddy already gave the sign-off, so the
                    # interview is finished; complete and score it instead of
                    # abandoning it (offline_plan row 1.9).
                    Container.get(OrchestratorService).complete_interview(session.id, session.user_id)
                    logger.info(f"[abandon-sweep] completed finished session_id={session.id} instead of abandoning it")
                    skipped += 1
                    continue
                with db_session() as s:
                    turn_count = int(
                        s.scalar(
                            select(func.count())
                            .select_from(BuddyInterviewTurn)
                            .where(BuddyInterviewTurn.session_id == session.id)
                        )
                        or 0
                    )
                logger.info(
                    f"[VE-5042][abandon-sweep] abandoning session_id={session.id} "
                    f"created_at={_iso(session.created_at)} turn_count={turn_count}"
                )
                saved = self.session_service.abandon_stale_session(session, "timeout", turn_count)
                if saved.status == SessionStatus.ABANDONED.value:
                    abandoned += 1
                    logger.info(f"[VE-5042][abandon-sweep] abandoned session_id={session.id}")
                else:
                    # _apply_abandon's conditional update matched 0 rows — the candidate
                    # completed the interview between the query and the write.
                    skipped += 1
                    logger.info(
                        f"[VE-5042][abandon-sweep] skipped session_id={session.id} "
                        f"status={saved.status} (changed before write)"
                    )
            except Exception:  # noqa: BLE001
                failed += 1
                logger.exception(f"[VE-5042][abandon-sweep] failed session_id={session.id}")

        logger.info(
            f"[VE-5042][abandon-sweep] done abandoned={abandoned} skipped={skipped} failed={failed} "
            f"total={len(stale)} cutoff={_iso(cutoff)}"
        )
        return abandoned


def _active_since(session_id: str, cutoff: datetime) -> bool:
    """True when the session has a turn newer than `cutoff`."""
    with db_session() as s:
        last = s.scalar(
            select(func.max(BuddyInterviewTurn.created_at)).where(BuddyInterviewTurn.session_id == session_id)
        )
    if last is None:
        return False
    if last.tzinfo is None and cutoff.tzinfo is not None:
        last = last.replace(tzinfo=cutoff.tzinfo)
    elif last.tzinfo is not None and cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=last.tzinfo)
    return last >= cutoff
