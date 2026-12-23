"""Local addition (switch `prepare_at_invite`): do the slow work before the candidate arrives.

Reading the résumé and writing the question plan take about 40 seconds of model
time, and used to start only when the candidate opened the interview. When an
invite link is created this job runs the same steps on a throwaway interview and
leaves the results in the plan cache. The real interview then finds them there.

The cache key covers the résumé, the job, the challenge's settings, the prompts
and the model, so if any of those change after the invite, the interview is
simply prepared the normal way. No interview exists for the candidate until they
have given consent: the throwaway one has its own id prefix and submission, is
hidden from reviewers and is deleted here, also after a crash (`clean_up`).
Coding interviews are built from the problem bank without waiting on a model, so
there is nothing to prepare.
"""
from __future__ import annotations

import logging
import threading
import uuid
from typing import Any, Optional

from sqlalchemy import delete, select

from buddy.container import Container
from buddy.db import db_session

logger = logging.getLogger("buddy.invite_preparation")

ID_PREFIX = "prepare-"
MAX_WAIT_S = 180.0

_running: dict[int, threading.Event] = {}


def request(track_challenge_id: int) -> Optional[str]:
    """Queue the preparation. Returns what happened, for the admin page:
    'queued', 'not_needed' (coding interview), 'unavailable' (no plan cache) or
    None when the switch is off. Never raises: the invite link comes first."""
    from buddy.queues import INVITE_PREPARATION_QUEUE, enqueue_job
    from buddy.services.buddy import feature_switches as fs
    from buddy.services.buddy.brain import plan_cache
    from buddy.tech.resolver import TechTrackResolver

    try:
        if not fs.is_on(fs.PREPARE_AT_INVITE):
            return None
        if Container.get(TechTrackResolver).resolve(track_challenge_id):
            return "not_needed"
        if not plan_cache.enabled():
            return "unavailable"
        enqueue_job(INVITE_PREPARATION_QUEUE, prepare, track_challenge_id, job_id=str(track_challenge_id), attempts=1)
        return "queued"
    except Exception:  # noqa: BLE001
        logger.exception("[prepare] could not queue the preparation of assignment %s", track_challenge_id)
        return "unavailable"


def wait_for(track_challenge_id: Optional[int]) -> None:
    """Called by the real interview's own preparation: if this assignment is
    being prepared right now, let that finish and use it rather than do the
    same work a second time next to it."""
    done = _running.get(track_challenge_id) if track_challenge_id is not None else None
    if done is not None:
        logger.info("[prepare] assignment %s opened while it was being prepared; waiting for that", track_challenge_id)
        done.wait(MAX_WAIT_S)


def prepare(track_challenge_id: int) -> None:
    """Worker: fill the plan cache for this assignment."""
    done = _running[track_challenge_id] = threading.Event()
    try:
        _prepare(track_challenge_id)
    finally:
        _running.pop(track_challenge_id, None)
        done.set()


def _prepare(track_challenge_id: int) -> None:
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.models.platform import Dv2Challenge, Dv2ChallengeSubmit, Dv2TrackChallenge
    from buddy.services.buddy.claim_extraction_service import ClaimExtractionService
    from buddy.services.buddy.brain.domain_interview import BUDDY_DOMAIN_INTERVIEW_TYPE
    from buddy.services.buddy.constants import BUDDY_CURRENT_INTERVIEW_TYPE
    from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
    from buddy.services.buddy.session_service import PROMPT_VERSION, SCORER_PROMPT_VERSION, SessionService
    from buddy.services.buddy.types.enums import SessionStatus

    clean_up()
    with db_session() as s:
        tc = s.get(Dv2TrackChallenge, track_challenge_id)
        submit = s.get(Dv2ChallengeSubmit, tc.submit_id) if tc is not None and tc.submit_id else None
        challenge = s.get(Dv2Challenge, tc.challenge_id) if tc is not None else None
        started = s.scalars(select(BuddyInterviewSession.id).where(
            BuddyInterviewSession.track_challenge_id == track_challenge_id,
            BuddyInterviewSession.status.not_in([SessionStatus.ABANDONED.value, SessionStatus.FAILED.value])).limit(1)).first()
    if tc is None or submit is None or started is not None:
        return  # deleted meanwhile, or the candidate was quicker
    # The same details the interview page sends when the candidate starts.
    role = (challenge.challenge_name if challenge is not None else None) or None
    snapshot = Container.get(SessionService)._upsert_profile_snapshot(tc.user_id, {"roleApplied": role})
    domain = Container.get(DomainTrackResolver).resolve(track_challenge_id)
    session_id = f"{ID_PREFIX}{uuid.uuid4().hex}"[:36]
    with db_session() as s:
        copy = Dv2ChallengeSubmit(user_id=submit.user_id, challenge_id=submit.challenge_id, job_id=submit.job_id,
                                  challenge_duration=submit.challenge_duration)
        s.add(copy)
        s.flush()
        s.add(BuddyInterviewSession(
            id=session_id, user_id=tc.user_id, submit_id=copy.submit_id, track_challenge_id=track_challenge_id,
            profile_snapshot_id=snapshot.id, status=SessionStatus.ABANDONED.value, role_applied=role,
            interview_type=BUDDY_DOMAIN_INTERVIEW_TYPE if domain else BUDDY_CURRENT_INTERVIEW_TYPE,
            prompt_version=PROMPT_VERSION, scorer_prompt_version=SCORER_PROMPT_VERSION))
    try:
        Container.get(ClaimExtractionService).extract_claims(session_id)
        logger.info("[prepare] assignment %s is ready", track_challenge_id)
    finally:
        clean_up(session_id)


def clean_up(session_id: Optional[str] = None) -> None:
    """Remove the throwaway interview; without an id, any a crash left behind."""
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.models.platform import Dv2ChallengeSubmit
    from buddy.privacy import _delete_session_rows
    from buddy.services.buddy.llm_call_log_service import LlmCallLogService

    Container.get(LlmCallLogService).flush()  # its rows are written in the background
    with db_session() as s:
        stmt = select(BuddyInterviewSession.id, BuddyInterviewSession.submit_id).where(
            BuddyInterviewSession.id.like(f"{ID_PREFIX}%"))
        rows: list[Any] = s.execute(stmt.where(BuddyInterviewSession.id == session_id) if session_id else stmt).all()
        _delete_session_rows(s, [r[0] for r in rows])
        submits = [r[1] for r in rows if r[1] is not None]
        if submits:
            s.execute(delete(Dv2ChallengeSubmit).where(Dv2ChallengeSubmit.submit_id.in_(submits)))
