"""Durable job queues — replaces BullMQ + the worker process (roadmap B3).

The hosted build pushes to three Redis queues (pre-session / claim extraction /
post-session) consumed by `yarn start:worker`. Locally every job is a row in
`alan_local_jobs` (same database as the data it acts on), and worker threads
inside the API process claim and run them. A restart loses nothing: waiting
rows are picked up again, rows orphaned in `active` by a crash are reset at
startup, and `recover_stuck_sessions()` re-enqueues work for sessions left in
`preparing` / `processing` with no live job.

    from buddy.queues import enqueue_job
    enqueue_job(BUDDY_POST_SESSION_JOB_QUEUE, process_post_session_job, session_id, False, attempts=2)

* Processors are looked up by queue name (`register_processor`). The callable
  passed to `enqueue_job` is kept for call-shape compatibility: when it is the
  queue's registered processor the row stores the queue name, otherwise its
  `module:function` path (it must be a module-level function).
* Arguments must be JSON-serialisable (they are stored in the row).
* `job_id` dedupes like BullMQ's jobId: a row with that key that is still
  `waiting` / `active` is not added twice (returns False); a finished row is
  reset and re-run.
* Failures are retried `attempts` times with exponential backoff
  (`backoff_ms * 2^(n-1)`, scheduled through `next_run_at`), then the row is
  marked `failed` (the equivalent of a BullMQ failed job).
* Claiming is atomic: `UPDATE … SET status='active' WHERE id=? AND
  status='waiting'` — only the worker whose UPDATE hits one row runs it.

Tests run jobs synchronously with `run_pending()` instead of starting workers.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import importlib
import json
import logging
import os
import time
import socket
import threading
import uuid
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable, Optional

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from buddy.config import get_properties
from buddy.old_names import current_dotted

logger = logging.getLogger("buddy.queues")

BUDDY_PRE_SESSION_JOB_QUEUE = "alan-pre-session-job-queue"
BUDDY_CLAIM_EXTRACTION_JOB_QUEUE = "alan-claim-extraction-job-queue"
BUDDY_POST_SESSION_JOB_QUEUE = "alan-post-session-job-queue"
BUDDY_SCORECARD_JOB_QUEUE = "alan-scorecard-job-queue"
RESUME_ANALYSIS_QUEUE = "alan-resume-analysis"
# Local addition: preparing an interview when its invite is made. Nobody is
# waiting yet, so it comes after everything else and one at a time.
INVITE_PREPARATION_QUEUE = "buddy-invite-preparation-queue"
RESUME_REWRITE_QUEUE = "alan-resume-rewrite"
RESUME_QUEUES = (RESUME_REWRITE_QUEUE, RESUME_ANALYSIS_QUEUE)

LIVE_STATUSES = ("waiting", "active")
STALE_ACTIVE_SECONDS = int(os.environ.get("BUDDY_JOB_STALE_SECONDS", "600"))
POLL_INTERVAL_SECONDS = float(os.environ.get("BUDDY_JOB_POLL_SECONDS", "1.0"))
_HISTORY_LIMIT = 500
_FAR_FUTURE = datetime(9999, 1, 1)

# Processors that live in service modules (imported lazily: those modules
# import this one). `register_processor` overrides / adds to these.
_BUILTIN_PROCESSORS: dict[str, str] = {
    BUDDY_CLAIM_EXTRACTION_JOB_QUEUE: "buddy.services.buddy.claim_extraction_service:process_claim_extraction_job",
    BUDDY_POST_SESSION_JOB_QUEUE: "buddy.services.buddy.post_session_pipeline_service:process_post_session_job",
    BUDDY_SCORECARD_JOB_QUEUE: "buddy.services.buddy.brain_scoring_pipeline:process_scorecard_job",
    INVITE_PREPARATION_QUEUE: "buddy.services.buddy.invite_preparation:prepare",
    RESUME_ANALYSIS_QUEUE: "buddy.services.resume.workspace:process_resume_job",
    RESUME_REWRITE_QUEUE: "buddy.services.resume.workspace:process_resume_job",
}

_processors: dict[str, Callable[..., Any]] = {}
_registry_lock = threading.Lock()


def _improved() -> bool:
    return get_properties().improved


def _owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def _utcnow() -> datetime:
    return utc_now()


def _db():
    # Late import: tests re-bind `buddy.db.SessionLocal` to a temp engine.
    from buddy.db import db_session

    return db_session()


def _job_model():
    from buddy.models.buddy.buddy_local_job import BuddyLocalJob

    return BuddyLocalJob


# ── processor registry ───────────────────────────────────────────────────────
def register_processor(queue: str, fn: Callable[..., Any]) -> None:
    with _registry_lock:
        _processors[queue] = fn


def unregister_processor(queue: str) -> None:
    with _registry_lock:
        _processors.pop(queue, None)


def _dotted(fn: Callable[..., Any]) -> str:
    return f"{fn.__module__}:{fn.__qualname__}"


def _import_dotted(path: str) -> Callable[..., Any]:
    module_name, _, attr = current_dotted(path).partition(":")
    obj: Any = importlib.import_module(module_name)
    for part in attr.split("."):
        obj = getattr(obj, part)
    if not callable(obj):
        raise TypeError(f"{path} is not callable")
    return obj


def get_processor(name: str) -> Callable[..., Any]:
    """Registered processor for a queue name, the built-in one, or a
    `module:function` path."""
    with _registry_lock:
        fn = _processors.get(name)
    if fn is not None:
        return fn
    if name in _BUILTIN_PROCESSORS:
        return _import_dotted(_BUILTIN_PROCESSORS[name])
    if ":" in name:
        return _import_dotted(name)
    raise LookupError(f"no processor registered for {name!r}")


def _processor_name(queue: str, processor: Optional[Callable[..., Any]]) -> str:
    if processor is None:
        return queue
    with _registry_lock:
        registered = _processors.get(queue)
    if registered is processor:
        return queue
    dotted = _dotted(processor)
    if registered is None and _BUILTIN_PROCESSORS.get(queue) == dotted:
        return queue
    if "<locals>" in dotted or "<lambda>" in dotted:
        raise ValueError(f"job processor {dotted} is not importable; register it with register_processor()")
    return dotted


# ── enqueue ──────────────────────────────────────────────────────────────────
def enqueue_job(
    queue: str,
    processor: Optional[Callable[..., Any]] = None,
    *args: Any,
    job_id: Optional[str] = None,
    attempts: int = 1,
    backoff_ms: int = 1000,
    delay_ms: int = 0,
    transaction: Optional[Session] = None,
) -> bool:
    """Persist a job for `processor(*args)`. Returns False when deduped by
    `job_id`. Workers (or `run_pending()`) execute it."""
    J = _job_model()
    name = _processor_name(queue, processor)
    stored_args = json.loads(json.dumps(list(args)))  # must be JSON-serialisable
    subject = args[0] if args and isinstance(args[0], str) else None
    key = str(job_id) if job_id is not None else f"anon-{uuid.uuid4()}"
    now = _utcnow()
    values = {
        "processor": name,
        "args": stored_args,
        "subject_id": subject,
        "status": "waiting",
        "attempts": 0,
        "max_attempts": max(1, int(attempts)),
        "backoff_ms": max(0, int(backoff_ms)),
        "next_run_at": now + timedelta(milliseconds=max(0, int(delay_ms))),
        "claim_token": None,
        "locked_by": None,
        "started_at": None,
        "finished_at": None,
        "last_error": None,
    }
    try:
        with (_db() if transaction is None else nullcontext(transaction)) as s:
            with (nullcontext() if transaction is None else s.begin_nested()):
                existing = s.scalars(select(J).where(J.queue == queue, J.job_key == key).limit(1)).first()
                if existing is not None:
                    if existing.status in LIVE_STATUSES:
                        return False
                    for k, v in values.items():
                        setattr(existing, k, v)
                    existing.created_at = now
                else:
                    s.add(J(queue=queue, job_key=key, **values))
    except IntegrityError:
        # Lost a race with another enqueue of the same key.
        return False
    _wake.set()
    return True


# ── claim / run ──────────────────────────────────────────────────────────────
@dataclass
class ClaimedJob:
    id: str
    queue: str
    job_key: str
    processor: str
    args: list[Any]
    attempts: int
    max_attempts: int
    backoff_ms: int
    claim_token: str


def claim_next(
    queues: Optional[Iterable[str]] = None,
    now: Optional[datetime] = None,
    *,
    technical_plans: Optional[bool] = None,
    exclude_scorecards: bool = False,
    exclude_resume: bool = False,
) -> Optional[ClaimedJob]:
    """Atomically move one due `waiting` row to `active` and return it."""
    J = _job_model()
    now = now or _utcnow()
    queue_list = list(queues) if queues is not None else None
    with _db() as s:
        stmt = select(J.id).where(J.status == "waiting", J.next_run_at <= now)
        if queue_list is not None:
            stmt = stmt.where(J.queue.in_(queue_list))
        if exclude_scorecards:
            stmt = stmt.where(J.queue != BUDDY_SCORECARD_JOB_QUEUE)
        if exclude_resume:
            stmt = stmt.where(J.queue.not_in(RESUME_QUEUES))
        busy = aliased(J)
        stmt = stmt.where((J.queue != INVITE_PREPARATION_QUEUE) | ~select(busy.id).where(
            busy.queue == INVITE_PREPARATION_QUEUE, busy.status == "active").exists())
        if technical_plans is not None:
            from buddy.models.buddy import BuddyInterviewSession
            from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

            is_technical_plan = (J.queue == BUDDY_CLAIM_EXTRACTION_JOB_QUEUE) & select(
                BuddyInterviewSession.id
            ).where(
                BuddyInterviewSession.id == J.subject_id,
                BuddyInterviewSession.interview_type == BUDDY_TECH_INTERVIEW_TYPE,
            ).exists()
            stmt = stmt.where(is_technical_plan if technical_plans else ~is_technical_plan)
        order = [J.next_run_at, J.created_at]
        if queue_list and set(queue_list).issubset(RESUME_QUEUES):
            from sqlalchemy import case

            order = [case((J.queue == RESUME_REWRITE_QUEUE, 0), else_=1), *order]
        elif _improved():
            # Local addition: jobs in the order someone is waiting on them. A
            # candidate waits on a plan; a reviewer waits on the verdict; nobody
            # waits on the narrative summary, which only adds prose to a
            # verdict already shown. Within a priority, oldest due first.
            from sqlalchemy import case

            order = [case((J.queue == BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, 0), (J.queue == BUDDY_PRE_SESSION_JOB_QUEUE, 1),
                          (J.queue == BUDDY_POST_SESSION_JOB_QUEUE, 2), (J.queue == BUDDY_SCORECARD_JOB_QUEUE, 4),
                          (J.queue == INVITE_PREPARATION_QUEUE, 5),
                          else_=3), *order]
        candidates = list(s.scalars(stmt.order_by(*order).limit(10)).all())
    for job_id in candidates:
        token = str(uuid.uuid4())
        with _db() as s:
            res = s.execute(
                update(J)
                .where(J.id == job_id, J.status == "waiting")
                .values(
                    status="active",
                    claim_token=token,
                    locked_by=_owner(),
                    started_at=_utcnow(),
                    attempts=J.attempts + 1,
                    updated_at=_utcnow(),
                )
                .execution_options(synchronize_session=False)
            )
            claimed = res.rowcount == 1
        if not claimed:
            continue  # another worker won this row
        with _db() as s:
            row = s.get(J, job_id)
            return ClaimedJob(
                id=row.id,
                queue=row.queue,
                job_key=row.job_key,
                processor=row.processor,
                args=list(row.args or []),
                attempts=row.attempts,
                max_attempts=row.max_attempts,
                backoff_ms=row.backoff_ms,
                claim_token=token,
            )
    return None


def _finish(job: ClaimedJob, values: dict[str, Any]) -> None:
    J = _job_model()
    with _db() as s:
        # Guarded by the claim token: a row reset by a restart sweep (and
        # possibly re-claimed) is not overwritten by a late finisher.
        s.execute(
            update(J)
            .where(J.id == job.id, J.claim_token == job.claim_token)
            .values(updated_at=_utcnow(), **values)
            .execution_options(synchronize_session=False)
        )


def execute_job(job: ClaimedJob) -> bool:
    """Run one claimed job and record the outcome. Returns True on success."""
    try:
        fn = get_processor(job.processor)
        fn(*job.args)
    except Exception as err:  # noqa: BLE001 - job boundary
        message = f"{type(err).__name__}: {err}"[:4000]
        logger.exception("[queue:%s] job %s attempt %s failed", job.queue, job.job_key, job.attempts)
        if job.attempts >= job.max_attempts:
            _finish(job, {"status": "failed", "last_error": message, "finished_at": _utcnow(), "claim_token": None})
        else:
            delay = job.backoff_ms * (2 ** (job.attempts - 1))
            _finish(
                job,
                {
                    "status": "waiting",
                    "last_error": message,
                    "next_run_at": _utcnow() + timedelta(milliseconds=delay),
                    "claim_token": None,
                    "locked_by": None,
                },
            )
        return False
    _finish(job, {"status": "completed", "last_error": None, "finished_at": _utcnow(), "claim_token": None})
    return True


def run_pending(
    queues: Optional[Iterable[str]] = None, max_jobs: int = 100, include_delayed: bool = False
) -> int:
    """Run due jobs synchronously in the calling thread (tests, scripts).
    `include_delayed` also runs jobs whose `next_run_at` (delay / retry
    backoff) is in the future. Returns the number of jobs executed."""
    ran = 0
    queue_list = list(queues) if queues is not None else None
    while ran < max_jobs:
        job = claim_next(queue_list, now=_FAR_FUTURE if include_delayed else None)
        if job is None:
            break
        execute_job(job)
        ran += 1
    return ran


# ── startup maintenance ──────────────────────────────────────────────────────
def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def reset_stale_active(stale_seconds: Optional[int] = None, now: Optional[datetime] = None) -> int:
    """Return orphaned `active` rows to `waiting`. A row is orphaned when it
    started more than `stale_seconds` ago (default `BUDDY_JOB_STALE_SECONDS`,
    10 min), or at once when the worker process that claimed it on this host
    is gone. The interrupted attempt does not count against `max_attempts`."""
    J = _job_model()
    now = now or _utcnow()
    cutoff = now - timedelta(seconds=STALE_ACTIVE_SECONDS if stale_seconds is None else stale_seconds)
    host = socket.gethostname()
    me = os.getpid()
    reset = 0
    with _db() as s:
        for row in list(s.scalars(select(J).where(J.status == "active")).all()):
            orphan = row.started_at is None or row.started_at < cutoff
            owner_host, _, owner_pid = (row.locked_by or "").rpartition(":")
            if not orphan and owner_host == host and owner_pid.isdigit():
                pid = int(owner_pid)
                orphan = pid != me and not _pid_alive(pid)
            if not orphan:
                continue
            row.status = "waiting"
            row.claim_token = None
            row.locked_by = None
            row.attempts = max(0, (row.attempts or 0) - 1)
            row.next_run_at = now
            row.last_error = ((row.last_error + " | ") if row.last_error else "") + "reset after restart"
            reset += 1
    if reset:
        logger.warning("[queue] reset %s orphaned active job(s) to waiting", reset)
    return reset


def live_subjects(queue: str) -> set[str]:
    """Subject (session) ids with a waiting / active job on `queue`."""
    J = _job_model()
    with _db() as s:
        return set(
            s.scalars(
                select(J.subject_id).where(
                    J.queue == queue, J.status.in_(LIVE_STATUSES), J.subject_id.is_not(None)
                )
            ).all()
        )


def recover_stuck_sessions() -> dict[str, list[str]]:
    """Re-enqueue work for sessions a restart left stranded:

    * `plan_generation_status` queued / running (session still preparing)
      with no live claim-extraction job → claim extraction;
    * status `processing` with no live post-session job → post-session.
    """
    from buddy.models.buddy import BuddyInterviewSession as S
    from buddy.services.buddy.types.enums import PlanGenerationStatus, SessionStatus

    finished = (
        SessionStatus.COMPLETED.value,
        SessionStatus.FAILED.value,
        SessionStatus.ABANDONED.value,
        SessionStatus.PROCESSING.value,
    )
    with _db() as s:
        preparing = list(
            s.scalars(
                select(S.id).where(
                    S.plan_generation_status.in_(
                        [PlanGenerationStatus.QUEUED.value, PlanGenerationStatus.RUNNING.value]
                    ),
                    S.status.not_in(finished),
                )
            ).all()
        )
        processing = list(s.scalars(select(S.id).where(S.status == SessionStatus.PROCESSING.value)).all())

    claims_live = live_subjects(BUDDY_CLAIM_EXTRACTION_JOB_QUEUE)
    post_live = live_subjects(BUDDY_POST_SESSION_JOB_QUEUE)
    out: dict[str, list[str]] = {"claimExtraction": [], "postSession": []}
    # Same retry policy as ClaimExtractionService.enqueue /
    # PostSessionPipelineService.enqueue.
    for sid in preparing:
        if sid not in claims_live and enqueue_job(
            BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, None, sid, job_id=sid, attempts=3, backoff_ms=5_000
        ):
            out["claimExtraction"].append(sid)
    for sid in processing:
        if sid not in post_live and enqueue_job(
            BUDDY_POST_SESSION_JOB_QUEUE, None, sid, False, attempts=2, backoff_ms=10_000
        ):
            out["postSession"].append(sid)
    if out["claimExtraction"] or out["postSession"]:
        logger.warning("[queue] recovery sweep re-enqueued %s", out)
    return out


def startup() -> dict[str, Any]:
    """Startup maintenance: reset orphaned rows, then the recovery sweep."""
    reset = reset_stale_active()
    recovered = recover_stuck_sessions()
    return {"reset": reset, **recovered}


# ── worker threads ───────────────────────────────────────────────────────────
_wake = threading.Event()
_stop = threading.Event()
_workers: list[threading.Thread] = []
_workers_lock = threading.Lock()


def _worker_loop(technical_plans: Optional[bool], *, scorecards: bool = False, resumes: bool = False) -> None:
    while not _stop.is_set():
        try:
            if resumes:
                job = claim_next(RESUME_QUEUES)
            else:
                job = claim_next([BUDDY_SCORECARD_JOB_QUEUE] if scorecards else None,
                                 technical_plans=technical_plans, exclude_scorecards=technical_plans is not None,
                                 exclude_resume=True)
        except Exception:  # noqa: BLE001 - keep the worker alive (DB hiccup)
            logger.exception("[queue] claim failed")
            job = None
        if job is not None:
            execute_job(job)
            continue
        _wake.wait(POLL_INTERVAL_SECONDS)
        _wake.clear()


JANITOR_INTERVAL_SECONDS = int(os.environ.get("BUDDY_JOB_JANITOR_SECONDS", "120"))
# While running, a job is only presumed orphaned after this long (its worker
# process being gone is detected at once); start-up uses STALE_ACTIVE_SECONDS.
RUNNING_STALE_SECONDS = int(os.environ.get("BUDDY_JOB_RUNNING_STALE_SECONDS", "1800"))


def _janitor_loop() -> None:
    """Local fix: orphaned `active` jobs were only recovered at start-up, so a
    job claimed by a process that then died stayed "running" until the next
    restart. Sweep every couple of minutes; once a day also clear old LLM call
    bodies (llm_call_log_service.purge_old_call_bodies)."""
    last_purge = 0.0
    while not _stop.wait(JANITOR_INTERVAL_SECONDS):
        try:
            if reset_stale_active(stale_seconds=RUNNING_STALE_SECONDS):
                _wake.set()
        except Exception:  # noqa: BLE001 - keep sweeping
            logger.exception("[queue] janitor sweep failed")
        if time.time() - last_purge > 86_400:
            last_purge = time.time()
            try:
                from buddy.services.buddy.llm_call_log_service import purge_old_call_bodies

                purge_old_call_bodies()
            except Exception:  # noqa: BLE001
                logger.exception("[queue] LLM log retention purge failed")
            try:
                # Local addition: candidate data retention periods (buddy/privacy.py).
                from buddy.privacy import purge_expired

                purge_expired()
            except Exception:  # noqa: BLE001
                logger.exception("[queue] data retention purge failed")


def start_workers(count: Optional[int] = None) -> int:
    """Start configured general workers and a reserved technical-plan worker.

    An explicit count starts exactly that many unrestricted workers.
    """
    with _workers_lock:
        _workers[:] = [t for t in _workers if t.is_alive()]
        if _workers:
            return sum(1 for t in _workers if t.name != "buddy-job-janitor")
        _stop.clear()
        n = max(1, count if count is not None else get_properties().job_workers)
        for i in range(n):
            t = threading.Thread(
                target=_worker_loop, args=(False if count is None else None,),
                name=f"buddy-job-{i}", daemon=True,
            )
            t.start()
            _workers.append(t)
        t = threading.Thread(target=_janitor_loop, name="buddy-job-janitor", daemon=True)
        t.start()
        _workers.append(t)
        if count is None:
            t = threading.Thread(target=_worker_loop, args=(True,), name="buddy-job-technical-plans", daemon=True)
            t.start()
            _workers.append(t)
            if get_properties().resume_enabled:
                t = threading.Thread(target=_worker_loop, args=(None,), kwargs={"resumes": True},
                                     name="buddy-job-resume", daemon=True)
                t.start()
                _workers.append(t)
            t = threading.Thread(
                target=_worker_loop, args=(None,), kwargs={"scorecards": True},
                name="buddy-job-scorecards", daemon=True,
            )
            t.start()
            _workers.append(t)
        return sum(1 for t in _workers if t.name != "buddy-job-janitor")


def stop_workers(timeout: float = 5.0) -> None:
    """Signal the workers and wait (a worker finishes its current job first)."""
    with _workers_lock:
        _stop.set()
        _wake.set()
        for t in _workers:
            t.join(timeout)
        _workers[:] = [t for t in _workers if t.is_alive()]


def workers_running() -> int:
    with _workers_lock:
        return sum(1 for t in _workers if t.is_alive() and t.name != "buddy-job-janitor")


# ── history (GET /api/local/jobs, Health page) ───────────────────────────────
@dataclass
class JobRecord:
    queue: str
    job_id: str
    status: str  # waiting | active | completed | failed
    attempts_made: int
    error: Optional[str]
    created_at: datetime
    finished_at: Optional[datetime]
    id: Optional[str] = None
    processor: Optional[str] = None
    max_attempts: Optional[int] = None
    started_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None
    subject_id: Optional[str] = None


def job_history(limit: int = _HISTORY_LIMIT) -> list[JobRecord]:
    """Most recent jobs first."""
    J = _job_model()
    with _db() as s:
        rows = list(s.scalars(select(J).order_by(J.created_at.desc(), J.id).limit(limit)).all())
    return [
        JobRecord(
            queue=r.queue,
            job_id=r.job_key,
            status=r.status,
            attempts_made=r.attempts,
            error=r.last_error,
            created_at=r.created_at,
            finished_at=r.finished_at,
            id=r.id,
            processor=r.processor,
            max_attempts=r.max_attempts,
            started_at=r.started_at,
            next_run_at=r.next_run_at,
            subject_id=r.subject_id,
        )
        for r in rows
    ]
