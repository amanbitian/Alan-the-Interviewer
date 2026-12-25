"""The session around a practice interview: start, time limit, trying again. The interview itself is in blueprint/."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from buddy.db import db_session
from buddy.errors import ForbiddenError, NotFoundError, UnprocessableEntityError
from buddy.locks import held
from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn, BuddyProfileSnapshot
from buddy.models.buddy.buddy_local_job import BuddyLocalJob
from buddy.queues import BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, BUDDY_POST_SESSION_JOB_QUEUE, LIVE_STATUSES, enqueue_job
from buddy.services.buddy.blueprint import live as blueprint_live
from buddy.services.buddy.types.enums import PlanGenerationStatus, SessionStatus, TurnRole
from buddy.timeutil import utc_now

MOCK_INTERVIEW_TYPE = "mock_interview"
PROMPT_VERSION = "mock-1"

# Question preparation gets this many automatic attempts, then the candidate
# may ask for another round from the session page.
PLAN_ATTEMPTS = 3
PLAN_BACKOFF_MS = 5_000
# A session that has not started yet: preparing its questions again is safe.
_NOT_STARTED = {
    SessionStatus.CREATED.value, SessionStatus.PREPARING.value, SessionStatus.CONSENT_PENDING.value,
    SessionStatus.DEVICE_CHECK.value, SessionStatus.READY.value,
}


def enqueue_plan(transaction, session_id: str) -> None:
    enqueue_job(
        BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, None, session_id,
        job_id=session_id, attempts=PLAN_ATTEMPTS, backoff_ms=PLAN_BACKOFF_MS, transaction=transaction,
    )


def create_mock(user_id: int, session_id: str, data: dict) -> BuddyInterviewSession:
    """`data` is what blueprint/sessions.py `mock_setup` returns. Retrying the same launch returns the same session."""
    try:
        with db_session() as s:
            existing = s.get(BuddyInterviewSession, session_id)
            if existing is None:
                # A mock does not import resume or application data.
                profile = BuddyProfileSnapshot(
                    user_id=user_id, source_types=["none"], raw_profile={}, checksum=f"mock:{session_id}",
                )
                s.add(profile)
                s.flush()
                existing = BuddyInterviewSession(
                    id=session_id, user_id=user_id, submit_id=0, track_challenge_id=0,
                    profile_snapshot_id=profile.id, interview_type=MOCK_INTERVIEW_TYPE,
                    mock_setup=data, role_applied=data["topic"], consent_signed=1,
                    prompt_version=PROMPT_VERSION, scorer_prompt_version=PROMPT_VERSION,
                    plan_generation_status=PlanGenerationStatus.QUEUED.value,
                )
                s.add(existing)
                s.flush()
                enqueue_plan(s, session_id)
    except IntegrityError:
        with db_session() as s:
            existing = s.get(BuddyInterviewSession, session_id)
        if existing is None:
            raise
    if existing.user_id != user_id or existing.interview_type != MOCK_INTERVIEW_TYPE or existing.mock_setup != data:
        raise ForbiddenError("This mock interview launch is unavailable.")
    return existing


def deadline(session: BuddyInterviewSession) -> datetime | None:
    if session.started_at and session.mock_setup:
        return session.started_at + timedelta(minutes=session.mock_setup["durationMinutes"])
    return None


def remaining_ms(session: BuddyInterviewSession) -> int | None:
    ends_at = deadline(session)
    return max(0, int((ends_at - utc_now()).total_seconds() * 1000)) if ends_at else None


def retry_pending(session: BuddyInterviewSession) -> bool:
    queue = None
    if session.status == SessionStatus.FAILED.value:
        queue = BUDDY_POST_SESSION_JOB_QUEUE
    elif session.plan_generation_status == PlanGenerationStatus.FAILED.value:
        queue = BUDDY_CLAIM_EXTRACTION_JOB_QUEUE
    if queue is None:
        return False
    with db_session() as s:
        status = s.scalar(select(BuddyLocalJob.status).where(
            BuddyLocalJob.queue == queue, BuddyLocalJob.job_key == session.id,
        ))
    # A successful retry may have committed between the session and job reads.
    return status in (*LIVE_STATUSES, "completed")


def enqueue_feedback(transaction, session_id: str) -> None:
    enqueue_job(
        BUDDY_POST_SESSION_JOB_QUEUE, None, session_id, False,
        job_id=session_id, attempts=2, backoff_ms=10_000, transaction=transaction,
    )


def retry_mock_feedback(session_id: str) -> None:
    with held(f"session-advance:{session_id}", wait_s=120, lease_s=300), db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        if session.status in (SessionStatus.PROCESSING.value, SessionStatus.COMPLETED.value):
            return
        if session.status != SessionStatus.FAILED.value or session.completed_at is None:
            raise UnprocessableEntityError("Feedback can be retried after the interview has finished.")
        if retry_pending(session):
            return
        session.status = SessionStatus.PROCESSING.value
        enqueue_feedback(s, session_id)


def retry_mock_plan(session_id: str) -> None:
    """Prepare the questions again once every automatic attempt has failed,
    so the candidate keeps the same session instead of starting a new one."""
    with held(f"session-advance:{session_id}", wait_s=120, lease_s=300), db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        if session.plan_generation_status != PlanGenerationStatus.FAILED.value:
            if session.plan_generation_status in (
                PlanGenerationStatus.QUEUED.value, PlanGenerationStatus.RUNNING.value, PlanGenerationStatus.READY.value,
            ):
                return  # already preparing, or already prepared
            raise UnprocessableEntityError("Question preparation can be retried after it has failed.")
        if session.status not in _NOT_STARTED:
            raise UnprocessableEntityError("This practice session has ended.")
        if retry_pending(session):
            return
        session.plan_generation_status = PlanGenerationStatus.QUEUED.value
        session.plan_generation_error = None
        enqueue_plan(s, session_id)


def earlier_turns(session_id: str, before_sequence: int) -> list[dict[str, str]]:
    """What Buddy and the candidate said before `before_sequence`, oldest first,
    so a resumed practice session shows the conversation so far."""
    roles = {TurnRole.INTERVIEWER.value: "buddy", TurnRole.CANDIDATE.value: "you"}
    with db_session() as s:
        rows = s.execute(
            select(BuddyInterviewTurn.role, BuddyInterviewTurn.content_text)
            .where(BuddyInterviewTurn.session_id == session_id, BuddyInterviewTurn.sequence_num < before_sequence)
            .order_by(BuddyInterviewTurn.sequence_num)
        ).all()
    return [
        {"role": roles[role], "text": text.strip()}
        for role, text in rows if role in roles and (text or "").strip()
    ]


def prepare_mock(session: BuddyInterviewSession) -> None:
    with db_session() as s:
        row = s.get(BuddyInterviewSession, session.id)
        if row.plan_generation_status == PlanGenerationStatus.READY.value:
            return
        row.plan_generation_status = PlanGenerationStatus.RUNNING.value
    from buddy.services.buddy.blueprint import prepare

    prepare.prepare(session)


class MockBrain:
    def preload(self, session_id: str) -> dict:
        with db_session() as s:
            saved = s.execute(
                select(BuddyInterviewPlan.plan_json, BuddyInterviewState)
                .join(BuddyInterviewState, BuddyInterviewState.session_id == BuddyInterviewPlan.session_id)
                .where(BuddyInterviewPlan.session_id == session_id)
            ).one_or_none()
        if saved is None:
            raise NotFoundError("Mock interview plan is unavailable.")
        plan, state = saved
        return {"plan": plan, "state": state}

    def start(self, session_id: str) -> dict:
        return {"firstQuestion": blueprint_live.opening(self.preload(session_id)["plan"], session_id), "stageId": "practice_1"}

    def advance(self, args: dict[str, Any]) -> dict:
        left = remaining_ms(args["session"])
        return blueprint_live.BlueprintBrain().advance(args, 60_000 if left is None else left)

    def speculate_judge(self, session: BuddyInterviewSession, text: str) -> None:
        blueprint_live.think_ahead(session, text)


def generate_mock_feedback(session: BuddyInterviewSession) -> None:
    from buddy.services.buddy.blueprint import sessions

    sessions.generate_feedback(session)
