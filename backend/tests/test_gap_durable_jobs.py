"""B3 (roadmap §2): durable, DB-backed job queue (`buddy.queues` +
`alan_local_jobs`).

Every scenario runs in a subprocess against a throwaway SQLite file, so no
worker thread ever touches the real `data/alan.db`, and jobs run synchronously
through `queues.run_pending()` (one scenario starts real worker threads and
stops them again).
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

# Processors importable by every subprocess (module-level functions, as the
# durable queue requires). State lives in files under $JOBFIX_DIR.
JOBFIX = textwrap.dedent(
    r'''
    import os, time
    from pathlib import Path
    D = Path(os.environ["JOBFIX_DIR"])

    def ok(name, *rest):
        with open(D / "ran.log", "a") as f:
            f.write(name + "\n")

    def flaky(name, failures):
        p = D / f"flaky-{name}"
        n = int(p.read_text()) if p.exists() else 0
        p.write_text(str(n + 1))
        if n < failures:
            raise RuntimeError(f"boom {n + 1}")

    def always_fail(name):
        raise ValueError("nope")

    def crash_once(name):
        marker = D / f"crash-{name}"
        if not marker.exists():
            marker.write_text("1")
            os._exit(3)  # the process dies mid-job, leaving the row `active`
        ok(name)

    def slow(name):
        time.sleep(0.05)
        ok(name)
    '''
)

PRELUDE = textwrap.dedent(
    r'''
    import json, os, socket, threading, time, uuid
    from datetime import datetime, timedelta
    from sqlalchemy import func, select
    from buddy.db import db_session, init_db
    init_db()
    from buddy import queues
    from buddy.models.buddy import BuddyLocalJob, BuddyInterviewSession, BuddyProfileSnapshot
    import jobfix

    def rows(queue=None):
        with db_session() as s:
            q = select(BuddyLocalJob)
            if queue:
                q = q.where(BuddyLocalJob.queue == queue)
            return list(s.scalars(q.order_by(BuddyLocalJob.created_at)).all())

    def ran():
        p = jobfix.D / "ran.log"
        return p.read_text().split() if p.exists() else []
    '''
)


def _run(tmp_path: Path, body: str, expect_rc: int = 0, extra_env: dict | None = None) -> str:
    fix = tmp_path / "fix"
    fix.mkdir(exist_ok=True)
    (fix / "jobfix.py").write_text(JOBFIX)
    env = {
        **os.environ,
        "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'jobs.db'}",
        "BUDDY_DATA_DIR": str(tmp_path / "data"),
        "BUDDY_SKIP_SEED": "1",
        "BUDDY_DISABLE_SWEEPER": "1",
        "JOBFIX_DIR": str(fix),
        "PYTHONPATH": os.pathsep.join([str(BACKEND), str(fix)]),
        **(extra_env or {}),
    }
    proc = subprocess.run(
        [sys.executable, "-c", PRELUDE + textwrap.dedent(body)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == expect_rc, proc.stdout[-3000:] + proc.stderr[-6000:]
    if expect_rc == 0:
        assert proc.stdout.strip().endswith("OK"), proc.stdout[-3000:] + proc.stderr[-6000:]
    return proc.stdout


def test_dedupe_by_job_key_and_reuse_after_completion(tmp_path):
    _run(
        tmp_path,
        r'''
        Q = "test-q"
        assert queues.enqueue_job(Q, jobfix.ok, "a", job_id="k1") is True
        # Same key while waiting → deduped, no second row.
        assert queues.enqueue_job(Q, jobfix.ok, "a", job_id="k1") is False
        assert len(rows(Q)) == 1
        r = rows(Q)[0]
        assert (r.status, r.job_key, r.processor, r.args, r.subject_id) == ("waiting", "k1", "jobfix:ok", ["a"], "a")
        assert queues.run_pending([Q]) == 1
        assert ran() == ["a"] and rows(Q)[0].status == "completed"
        # A finished row is reset and re-run (still one row for the key).
        assert queues.enqueue_job(Q, jobfix.ok, "b", job_id="k1") is True
        assert len(rows(Q)) == 1 and rows(Q)[0].status == "waiting" and rows(Q)[0].args == ["b"]
        assert queues.run_pending([Q]) == 1 and ran() == ["a", "b"]
        # No job_id → no dedupe.
        assert queues.enqueue_job(Q, jobfix.ok, "c") and queues.enqueue_job(Q, jobfix.ok, "c")
        assert len(rows(Q)) == 3
        # Args must be JSON-serialisable; closures/lambdas are not importable.
        for bad in (lambda: queues.enqueue_job(Q, jobfix.ok, object()),
                    lambda: queues.enqueue_job(Q, lambda x: x, "z")):
            try:
                bad()
                raise AssertionError("expected an error")
            except (TypeError, ValueError):
                pass
        print("OK")
        ''',
    )


def test_retries_with_exponential_backoff_then_success_or_failure(tmp_path):
    _run(
        tmp_path,
        r'''
        Q = "retry-q"
        t0 = datetime.utcnow()
        queues.enqueue_job(Q, jobfix.flaky, "f", 2, attempts=3, backoff_ms=60_000)
        assert queues.run_pending([Q]) == 1
        r = rows(Q)[0]
        assert r.status == "waiting" and r.attempts == 1 and "boom 1" in r.last_error
        # backoff_ms * 2^0 = 60 s
        assert timedelta(seconds=59) < r.next_run_at - t0 < timedelta(seconds=75), r.next_run_at - t0
        assert queues.run_pending([Q]) == 0  # not due yet
        t1 = datetime.utcnow()
        assert queues.run_pending([Q], max_jobs=1, include_delayed=True) == 1
        r = rows(Q)[0]
        assert r.status == "waiting" and r.attempts == 2
        assert timedelta(seconds=119) < r.next_run_at - t1 < timedelta(seconds=135)  # 60 s * 2^1
        assert queues.run_pending([Q], include_delayed=True) == 1
        r = rows(Q)[0]
        assert (r.status, r.attempts, r.last_error) == ("completed", 3, None) and r.finished_at is not None

        F = "fail-q"
        queues.enqueue_job(F, jobfix.always_fail, "x", attempts=2, backoff_ms=0)
        assert queues.run_pending([F], include_delayed=True) == 2
        r = rows(F)[0]
        assert (r.status, r.attempts) == ("failed", 2) and r.last_error.startswith("ValueError: nope")
        print("OK")
        ''',
    )


def test_claim_is_atomic_under_concurrent_workers(tmp_path):
    _run(
        tmp_path,
        r'''
        Q = "race-q"
        queues.enqueue_job(Q, jobfix.ok, "only")
        first = queues.claim_next([Q])
        assert first is not None and queues.claim_next([Q]) is None
        assert rows(Q)[0].status == "active" and rows(Q)[0].locked_by.endswith(f":{os.getpid()}")
        queues.execute_job(first)

        for i in range(30):
            queues.enqueue_job(Q, jobfix.slow, f"j{i}")
        def worker():
            while True:
                job = queues.claim_next([Q])
                if job is None:
                    return
                queues.execute_job(job)
        threads = [threading.Thread(target=worker) for _ in range(4)]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        names = [n for n in ran() if n.startswith("j")]
        assert sorted(names) == sorted(f"j{i}" for i in range(30)), names  # each exactly once
        assert all(r.status == "completed" and r.attempts == 1 for r in rows(Q))
        print("OK")
        ''',
    )


def test_processor_registry_and_builtin_queue_names(tmp_path):
    _run(
        tmp_path,
        r'''
        from buddy.services.buddy.post_session_pipeline_service import process_post_session_job
        from buddy.services.buddy.claim_extraction_service import process_claim_extraction_job

        queues.enqueue_job(queues.BUDDY_POST_SESSION_JOB_QUEUE, process_post_session_job, "s1", False, attempts=2)
        queues.enqueue_job(queues.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, process_claim_extraction_job, "s1", job_id="s1")
        # Built-in processors are stored by queue name, not by function path.
        assert {r.queue: r.processor for r in rows()} == {
            queues.BUDDY_POST_SESSION_JOB_QUEUE: queues.BUDDY_POST_SESSION_JOB_QUEUE,
            queues.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE: queues.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE,
        }
        assert queues.get_processor(queues.BUDDY_POST_SESSION_JOB_QUEUE) is process_post_session_job

        # Registered by queue name: enqueue without a callable.
        calls = []
        def custom(x):
            calls.append(x)
        queues.register_processor("custom-q", custom)
        queues.enqueue_job("custom-q", None, "v")
        queues.enqueue_job("custom-q", custom, "w")
        assert [r.processor for r in rows("custom-q")] == ["custom-q", "custom-q"]
        assert queues.run_pending(["custom-q"]) == 2 and calls == ["v", "w"]
        # Unknown processor name → the job fails, it does not crash the runner.
        queues.enqueue_job("nobody-q", None, "x")
        queues.run_pending(["nobody-q"])
        assert rows("nobody-q")[0].status == "failed" and "LookupError" in rows("nobody-q")[0].last_error
        print("OK")
        ''',
    )


def test_kill_mid_job_then_restart_resets_and_completes(tmp_path):
    # Process 1 claims the job and dies mid-run: the row is left `active`.
    _run(
        tmp_path,
        r'''
        queues.enqueue_job("crash-q", jobfix.crash_once, "c1", job_id="c1", attempts=1)
        queues.run_pending(["crash-q"])
        print("unreachable")
        ''',
        expect_rc=3,
    )
    # Process 2 (the restart): the orphan is reset (its worker pid is gone),
    # the interrupted attempt does not count, and the job completes.
    _run(
        tmp_path,
        r'''
        r = rows("crash-q")[0]
        assert r.status == "active" and r.attempts == 1, (r.status, r.attempts)
        assert queues.run_pending(["crash-q"]) == 0  # an active row is never claimed twice
        summary = queues.startup()
        assert summary["reset"] == 1, summary
        r = rows("crash-q")[0]
        assert (r.status, r.attempts, r.claim_token) == ("waiting", 0, None)
        assert queues.run_pending(["crash-q"]) == 1
        r = rows("crash-q")[0]
        assert (r.status, r.attempts) == ("completed", 1) and ran() == ["c1"]

        # Another host's rows: reset only once older than the stale window.
        now = datetime.utcnow()
        with db_session() as s:
            for key, age in (("old", 20), ("fresh", 1)):
                s.add(BuddyLocalJob(queue="other-q", job_key=key, processor="jobfix:ok", args=[key],
                                   status="active", attempts=1, max_attempts=1, backoff_ms=0,
                                   next_run_at=now, locked_by="some-other-host:1",
                                   started_at=now - timedelta(minutes=age)))
        assert queues.reset_stale_active() == 1
        assert {r.job_key: r.status for r in rows("other-q")} == {"old": "waiting", "fresh": "active"}
        print("OK")
        ''',
    )


def test_technical_plan_claim_is_isolated_from_other_work(tmp_path):
    _run(
        tmp_path,
        r'''
        from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

        ids = [str(uuid.uuid4()) for _ in range(2)]
        with db_session() as s:
            snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
            s.add(snap)
            s.flush()
            for n, sid in enumerate(ids, start=1):
                session = BuddyInterviewSession(
                    id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=100 + n,
                    track_challenge_id=n, status="preparing", plan_generation_status="queued",
                )
                if n == 2:
                    session.interview_type = BUDDY_TECH_INTERVIEW_TYPE
                s.add(session)
        for sid in ids:
            queues.enqueue_job(queues.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, None, sid, job_id=sid)

        assert queues.claim_next(technical_plans=True).job_key == ids[1]
        assert queues.claim_next(technical_plans=True) is None
        assert queues.claim_next(technical_plans=False).job_key == ids[0]
        print("OK")
        ''',
    )


def test_scorecard_job_publishes_after_completion_and_ignores_stale_results(tmp_path):
    _run(
        tmp_path,
        r'''
        from buddy.container import Container
        from buddy.models.buddy import BuddyBrainPrompt, BuddyFinalReport, BuddyInterviewSummary
        from buddy.services.buddy.fraud_stack_pipeline import FraudStackPipeline
        from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService

        sid, revision, prompt_id = (str(uuid.uuid4()) for _ in range(3))
        locked = {"finalVerdict": "UNCERTAIN", "routingDecision": "recruiter_review", "trackScores": {}}
        pending = {**locked, "narrativeStatus": "generating",
                   "pendingScorecard": {"revision": revision, "promptId": prompt_id}}
        with db_session() as db:
            snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
            db.add(snap)
            db.flush()
            db.add(BuddyInterviewSession(
                id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=123,
                track_challenge_id=1, status="processing", plan_generation_status="ready",
            ))
            db.add(BuddyBrainPrompt(id=prompt_id, prompt_key="m5_scorer_summary",
                                   version="test", category="system_prompt", content="test", is_active=1))
            db.add(BuddyFinalReport(session_id=sid, report=pending))
            db.add(BuddyInterviewSummary(session_id=sid, summary_data={}))

        class Writer:
            replace_before_save = False

            def write_scorecard(self, args, prompt):
                assert args["lockedVerdict"] == "UNCERTAIN"
                assert args["input"]["trackScores"] == {}
                assert "pendingScorecard" not in args["input"]
                if self.replace_before_save:
                    with db_session() as db:
                        final = db.scalars(select(BuddyFinalReport)).one()
                        final.report = {"finalVerdict": "REAL"}
                return {"scorecard": {"overview": {"headline_reason": "Ready"}}}

        writer = Writer()
        Container.set(FraudStackPipeline, writer)
        PostSessionPipelineService._update_session(sid, status="completed")
        with db_session() as db:
            assert db.get(BuddyInterviewSession, sid).status == "completed"
            assert db.scalars(select(BuddyFinalReport)).one().report == pending
        assert queues.claim_next(technical_plans=False, exclude_scorecards=True) is None
        assert queues.run_pending(queues=[queues.BUDDY_SCORECARD_JOB_QUEUE]) == 1
        with db_session() as db:
            final = db.scalars(select(BuddyFinalReport)).one()
            assert all(final.report[k] == v for k, v in locked.items())
            assert "narrativeStatus" not in final.report
            assert final.report["scorecard"] == db.scalars(select(BuddyInterviewSummary)).one().summary_data["scorecard"]
            final.report = pending
        writer.replace_before_save = True
        queues.enqueue_job(queues.BUDDY_SCORECARD_JOB_QUEUE, None, sid, revision)
        assert queues.run_pending(queues=[queues.BUDDY_SCORECARD_JOB_QUEUE]) == 1
        with db_session() as db:
            assert db.scalars(select(BuddyFinalReport)).one().report == {"finalVerdict": "REAL"}
        print("OK")
        ''',
    )


def test_recovery_sweep_reenqueues_stranded_sessions(tmp_path):
    _run(
        tmp_path,
        r'''
        from buddy.container import Container
        from buddy.services.buddy.claim_extraction_service import ClaimExtractionService
        from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService

        class FakeClaims:
            def extract_claims(self, sid):
                with db_session() as s:
                    s.get(BuddyInterviewSession, sid).plan_generation_status = "ready"
            def mark_failed(self, sid, msg):
                raise AssertionError(msg)

        class FakePost:
            def run(self, sid, opts):
                assert opts == {"rescore": False}, opts
                with db_session() as s:
                    s.get(BuddyInterviewSession, sid).status = "completed"

        Container.set(ClaimExtractionService, FakeClaims())
        Container.set(PostSessionPipelineService, FakePost())

        ids = {}
        with db_session() as s:
            snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
            s.add(snap); s.flush()
            for n, (status, plan) in enumerate([
                ("preparing", "queued"),     # P1: stranded preparing → claim extraction
                ("preparing", "running"),    # P2: has a live job already → untouched
                ("processing", "ready"),     # P3: stranded processing → post-session
                ("completed", "ready"),      # P4: done → untouched
                ("abandoned", "queued"),     # P5: abandoned → untouched
                ("consent_pending", "ready"),  # P6: nothing to do
            ], start=1):
                sid = str(uuid.uuid4())
                ids[f"P{n}"] = sid
                s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=100 + n,
                                           track_challenge_id=n, status=status, plan_generation_status=plan))
        queues.enqueue_job(queues.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, None, ids["P2"], job_id=ids["P2"])

        out = queues.recover_stuck_sessions()
        assert out == {"claimExtraction": [ids["P1"]], "postSession": [ids["P3"]]}, out
        # Idempotent: a second sweep finds live jobs for both.
        assert queues.recover_stuck_sessions() == {"claimExtraction": [], "postSession": []}

        post = rows(queues.BUDDY_POST_SESSION_JOB_QUEUE)[0]
        assert (post.args, post.max_attempts, post.backoff_ms) == ([ids["P3"], False], 2, 10_000)
        claim = [r for r in rows(queues.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE) if r.subject_id == ids["P1"]][0]
        assert (claim.job_key, claim.max_attempts, claim.backoff_ms) == (ids["P1"], 3, 5_000)

        assert queues.run_pending() == 3
        with db_session() as s:
            got = {k: (s.get(BuddyInterviewSession, v).status, s.get(BuddyInterviewSession, v).plan_generation_status)
                   for k, v in ids.items()}
        assert got["P1"] == ("preparing", "ready") and got["P2"] == ("preparing", "ready")
        assert got["P3"][0] == "completed"
        assert all(r.status == "completed" for r in rows())
        print("OK")
        ''',
    )


def test_service_enqueue_call_shapes_persist_rows(tmp_path):
    """ClaimExtractionService.enqueue / PostSessionPipelineService.enqueue keep
    their call shape and land as durable rows (claim extraction deduped per session)."""
    _run(
        tmp_path,
        r'''
        from buddy.container import Container
        from buddy.services.buddy.claim_extraction_service import ClaimExtractionService
        from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService

        cse = ClaimExtractionService.__new__(ClaimExtractionService)  # no LLM collaborators needed
        cse.enqueue("sess-1")
        cse.enqueue("sess-1")
        PostSessionPipelineService().enqueue("sess-1")
        PostSessionPipelineService().enqueue("sess-1", True)
        claims = rows(queues.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE)
        assert len(claims) == 1 and claims[0].job_key == "sess-1" and claims[0].max_attempts == 3
        posts = rows(queues.BUDDY_POST_SESSION_JOB_QUEUE)
        assert [p.args for p in posts] == [["sess-1", False], ["sess-1", True]]
        print("OK")
        ''',
    )


def test_worker_threads_and_api_lifecycle(tmp_path):
    _run(
        tmp_path,
        r'''
        assert queues.workers_running() == 0
        queues.start_workers(2)
        assert queues.workers_running() == 2 and queues.start_workers(2) == 2  # idempotent
        queues.enqueue_job("thread-q", jobfix.ok, "t1")
        deadline = time.time() + 10
        while time.time() < deadline and rows("thread-q")[0].status != "completed":
            time.sleep(0.05)
        assert rows("thread-q")[0].status == "completed"
        queues.stop_workers()
        assert queues.workers_running() == 0

        # The API lifespan runs the startup sweep, starts the workers, serves
        # GET /api/local/jobs from the table, and stops the workers on exit.
        from fastapi.testclient import TestClient
        from buddy.main import app
        with TestClient(app) as c:
            assert queues.workers_running() >= 1
            jobs = c.get("/api/local/jobs").json()["data"]
            assert jobs[0]["queue"] == "thread-q" and jobs[0]["status"] == "completed"
            assert {"id", "jobId", "name", "status", "attempts", "attemptsMade", "enqueuedAt", "startedAt",
                    "finishedAt", "nextRunAt", "error", "sessionId"} <= set(jobs[0])
            health = c.get("/api/local/health").json()["data"]
            assert health["jobs"]["byStatus"]["completed"] == 1 and health["jobs"]["workers"] >= 1
        assert queues.workers_running() == 0
        assert [t.name for t in threading.enumerate() if t.name.startswith("buddy-job")] == []
        print("OK")
        ''',
        extra_env={"BUDDY_LLM_BASE_URL": "http://127.0.0.1:9/v1"},
    )
