"""Port of server/services/alan/PostSessionPipelineService.ts (+ the hosted
worker's `initBuddyPostSessionSubscription` processor from
server/workers/subscribers.ts, as `process_post_session_job`).

T034 — post-session pipeline orchestrator.

On `POST /sessions/:id/complete` the orchestrator transitions the session
to `processing` and enqueues a job here. The in-process queue
(`buddy.queues`, replacing BullMQ + the worker process) runs
`process_post_session_job`, which calls `PostSessionPipelineService.run`:

  1. EvidenceExtractionService       — DB-configured model (evidence_extractor)
  2. BrainScoringPipeline (M5 + CX)  — DB-configured model (m5_scorer / cx_scorer)
     (DomainScoringPipeline for domain-track sessions)
  3. RoutingEngineService            — hardcoded ruleset
  4. ReportAssemblerService          — pure data
  5. InterviewSummaryService         — DB-configured model (interview_summary)
  6. Best-effort: end Dyte meeting (local media session)

The standalone `contradiction_detector` pass that used to sit between steps
1 and 2 was removed on 2026-09-21. It was a second, less-informed
authenticity judgement over the same claim graph + evidence + transcript
that M5 already reads, and its rows drove a CounterRules backstop that could
override M5's per-claim verdict — a legitimate two-university résumé was
being held for recruiter review. `ContradictionService` itself is left in
place (unreferenced), so the historical `alan_contradictions` rows stay
readable.

On any failure the session is marked FAILED and an audit entry is written.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional, TypedDict

from sqlalchemy import delete, func, select

from buddy.container import Container
from buddy.db import db_session
from buddy.metrics import record_post_session_pipeline
from buddy.models.buddy import (
    BuddyEvidence,
    BuddyFinalReport,
    BuddyInterviewSession,
    BuddyInterviewSummary,
    BuddyRiskFlag,
    BuddyTrackScore,
)
from buddy.models.platform import Dv2ChallengeSubmit
from buddy.queues import BUDDY_POST_SESSION_JOB_QUEUE, enqueue_job
from buddy.services.buddy.types.enums import SessionStatus

logger = logging.getLogger("buddy.post_session_pipeline_service")


class PostSessionJobData(TypedDict, total=False):
    sessionId: str
    # When true, the worker deletes the derived scoring artifacts at the start
    # of `run()` (inside the job) before re-running the pipeline. Set by the
    # rescore endpoint; absent/false for the normal post-session flow.
    rescore: bool


# The hosted worker ran this queue with `concurrency: 2` and no jobId, so two
# jobs for the same session could overlap. Locally the jobs share one process,
# so runs for the same session are serialised with a process-level lock keyed
# by session id (each step is idempotent, so the second run skips what the
# first already produced instead of racing it on the unique keys).
_session_locks: dict[str, threading.Lock] = {}
_session_locks_guard = threading.Lock()


def _lock_for(session_id: str) -> threading.Lock:
    with _session_locks_guard:
        lock = _session_locks.get(session_id)
        if lock is None:
            lock = threading.Lock()
            _session_locks[session_id] = lock
        return lock


def _event_name(events: Any, key: str, default: str) -> str:
    if isinstance(events, dict):
        return events.get(key, default)
    return getattr(events, key, default)


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def process_post_session_job(session_id: str, rescore: Optional[bool] = None) -> None:
    """Queue processor — the hosted `initBuddyPostSessionSubscription` worker.

    Job data `{sessionId, rescore}` arrives as positional args. Failures are
    re-raised so `buddy.queues` retries / records them like BullMQ's `failed`
    event; success is logged like the `completed` event.
    """
    try:
        with _lock_for(session_id):
            Container.get(PostSessionPipelineService).run(session_id, {"rescore": rescore})
    except Exception as err:
        logger.error("[BuddyPostSession] job failed %s %s", session_id, err)
        raise
    logger.info("[BuddyPostSession] completed %s", session_id)


class PostSessionPipelineService:
    def __init__(self) -> None:
        self._mp = None

    # ── collaborators (TypeDI constructor injection in TS) ────────────────────
    @property
    def evidence(self):
        from buddy.services.buddy.evidence_extraction_service import EvidenceExtractionService

        return Container.get(EvidenceExtractionService)

    @property
    def brain_scoring(self):
        from buddy.services.buddy.brain_scoring_pipeline import BrainScoringPipeline

        return Container.get(BrainScoringPipeline)

    @property
    def domain_scoring(self):
        from buddy.services.buddy.domain_scoring_pipeline import DomainScoringPipeline

        return Container.get(DomainScoringPipeline)

    @property
    def report(self):
        from buddy.services.buddy.report_assembler_service import ReportAssemblerService

        return Container.get(ReportAssemblerService)

    @property
    def routing(self):
        from buddy.services.buddy.routing_engine_service import RoutingEngineService

        return Container.get(RoutingEngineService)

    @property
    def summary(self):
        from buddy.services.buddy.interview_summary_service import InterviewSummaryService

        return Container.get(InterviewSummaryService)

    @property
    def dyte(self):
        from buddy.services.buddy.dyte_service import DyteService

        return Container.get(DyteService)

    @property
    def audit_log(self):
        from buddy.services.buddy.audit_log_service import AuditLogService

        return Container.get(AuditLogService)

    @property
    def mp(self):
        if self._mp is None:
            from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService

            self._mp = Container.get(BuddyMixpanelService)
        return self._mp

    # ── enqueue ───────────────────────────────────────────────────────────────

    def enqueue(self, session_id: str, rescore: bool = False) -> None:
        try:
            enqueue_job(
                BUDDY_POST_SESSION_JOB_QUEUE,
                process_post_session_job,
                session_id,
                rescore,
                attempts=2,
                backoff_ms=10_000,
            )
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[PostSession] failed to enqueue job %s",
                {"error": str(err), "sessionId": session_id},
            )

    def enqueue_rescore_for_targets(self, params: dict[str, Any]) -> dict[str, Any]:
        """Resolve target sessions from a challengeId (via Dv2ChallengeSubmit)
        and/or an explicit list of submitIds, and enqueue a rescore job per
        session so the single pipeline recomputes everything from scratch. Each
        session's status is flipped to PROCESSING synchronously here so the
        reviewer UI reflects the rescore immediately; the derived-artifact
        deletion still happens inside the job (at the start of `run()`), keeping
        the delete + re-run atomic per job.

        Only sessions that have already been through the pipeline
        (`COMPLETED` / `FAILED`) are targeted — a transcript must exist to rescore.

        `params` keeps the TS keys: `{challengeId?: int, submitIds?: int[]}`.
        Returns `{enqueued: int, sessionIds: str[]}`.
        """
        from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE

        submit_id_set: list[int] = []

        def add(i: int) -> None:
            if i not in submit_id_set:
                submit_id_set.append(i)

        for i in params.get("submitIds") or []:
            add(i)
        challenge_id = params.get("challengeId")
        if challenge_id is not None:
            with db_session() as s:
                ids = s.scalars(
                    select(Dv2ChallengeSubmit.submit_id).where(Dv2ChallengeSubmit.challenge_id == challenge_id)
                ).all()
            for i in ids:
                add(i)

        submit_ids = list(submit_id_set)
        if len(submit_ids) == 0:
            return {"enqueued": 0, "sessionIds": []}

        with db_session() as s:
            sessions = list(
                s.scalars(
                    select(BuddyInterviewSession).where(
                        BuddyInterviewSession.submit_id.in_(submit_ids),
                        BuddyInterviewSession.interview_type != MOCK_INTERVIEW_TYPE,
                    )
                ).all()
            )
        targets = [
            sess
            for sess in sessions
            if sess.status in (SessionStatus.COMPLETED.value, SessionStatus.FAILED.value)
        ]

        session_ids: list[str] = []
        for sess in targets:
            self._update_session(sess.id, status=SessionStatus.PROCESSING.value)
            self.enqueue(sess.id, True)
            session_ids.append(sess.id)

        logger.info(
            "[PostSession] enqueued rescore for targets %s",
            {
                "challengeId": challenge_id,
                "submitIdCount": len(submit_ids),
                "enqueued": len(session_ids),
            },
        )

        return {"enqueued": len(session_ids), "sessionIds": session_ids}

    # ── rescore reset ─────────────────────────────────────────────────────────

    def reset_derived_artifacts(self, session_id: str) -> None:
        """Delete the derived scoring artifacts for a session and reset it to
        PROCESSING so a re-run of `run()` recomputes them. Runs inside the rescore
        job (start of `run()`), wrapped in a single transaction — if any step
        fails, everything is rolled back, so each step is logged individually to
        pinpoint the failure. Upstream extractions (evidence, contradictions,
        claims, timeline, liveness, turns) are intentionally preserved so the
        expensive extraction steps stay skipped.

        Clearing `recommended_action` matters: if the new brain logic returns no
        routing, `run()`'s step-3 fallback (`RoutingEngineService.decide`) can
        then fire instead of the stale decision being kept.
        """
        from buddy.services.buddy.brain.types.claim_score import M5_SUMMARISER_RISK_FLAGS

        # @Transactional() → one unit of work around every step.
        with db_session() as s:
            # Local addition: keep the report being replaced (assessment/history.py).
            from buddy.assessment.history import archive_reports

            self._run_reset_step(session_id, "archive_report", lambda: {"archived": archive_reports(s, session_id)})
            self._run_reset_step(
                session_id,
                "track_scores",
                lambda: s.execute(delete(BuddyTrackScore).where(BuddyTrackScore.session_id == session_id)),
            )
            self._run_reset_step(
                session_id,
                "final_report",
                lambda: s.execute(delete(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)),
            )
            self._run_reset_step(
                session_id,
                "summary",
                lambda: s.execute(
                    delete(BuddyInterviewSummary).where(BuddyInterviewSummary.session_id == session_id)
                ),
            )
            self._run_reset_step(
                session_id,
                "risk_flags",
                lambda: s.execute(
                    delete(BuddyRiskFlag).where(
                        BuddyRiskFlag.session_id == session_id,
                        BuddyRiskFlag.flag == "track_score_high_risk",
                    )
                ),
            )
            # M5 v3 tiered sessions carry the summariser's semantic flags instead of
            # (or, after a prompt rollback, as well as) the generic row above.
            self._run_reset_step(
                session_id,
                "risk_flags_semantic",
                lambda: s.execute(
                    delete(BuddyRiskFlag).where(
                        BuddyRiskFlag.session_id == session_id,
                        BuddyRiskFlag.flag.in_(list(M5_SUMMARISER_RISK_FLAGS)),
                    )
                ),
            )

            def reset_session():
                row = s.get(BuddyInterviewSession, session_id)
                if row is None:
                    return {"affected": 0}
                row.recommended_action = None
                row.recommendation_reason = None
                row.status = SessionStatus.PROCESSING.value
                return {"affected": 1}

            self._run_reset_step(session_id, "session_reset", reset_session)
        # Appended after the reset commits rather than inside it: AuditLogService
        # writes through its own unit of work, which on SQLite would wait on the
        # write lock this transaction holds. `append` swallows its own errors, so
        # (as in TS) it can never roll the reset back either way.
        self.audit_log.append(session_id, "system", None, "session.rescore_requested")

    def _run_reset_step(self, session_id: str, step: str, op: Callable[[], Any]) -> None:
        """Run one delete/update step of `reset_derived_artifacts`, logging its
        outcome. On success logs the affected row count; on failure logs which
        step failed and re-raises so the surrounding transaction rolls back the
        whole reset."""
        try:
            result = op()
            if isinstance(result, dict):
                affected = result.get("affected")
            else:
                affected = getattr(result, "rowcount", None)
            logger.info(
                "[PostSession] rescore reset step complete %s",
                {"sessionId": session_id, "step": step, "affected": affected},
            )
        except Exception as err:
            logger.error(
                "[PostSession] rescore reset step failed %s",
                {"sessionId": session_id, "step": step},
                exc_info=err,
            )
            raise

    # ── worker entry point ────────────────────────────────────────────────────

    def run(self, session_id: str, opts: Optional[dict[str, Any]] = None) -> None:
        """Worker entry point. `opts` keeps the TS shape `{rescore?: bool}`."""
        from buddy.services.buddy.buddy_mixpanel_service import BUDDY_EVENTS
        from buddy.services.buddy.brain.domain_interview import BUDDY_DOMAIN_INTERVIEW_TYPE
        from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE, generate_mock_feedback

        opts = opts or {}
        with db_session() as s:
            session = s.get(BuddyInterviewSession, session_id)
        if not session:
            logger.warning("[PostSession] session not found, skipping %s", {"sessionId": session_id})
            return

        self.mp.track(
            _event_name(BUDDY_EVENTS, "PIPELINE_STARTED", "alan_pipeline_started"),
            session_id,
            {"triggered_at": _iso_now()},
        )

        # Grafana: which step threw (scoring = M5) and how long the run took.
        started_at = int(time.time() * 1000)
        step = "reset"

        try:
            if session.interview_type == MOCK_INTERVIEW_TYPE:
                step = "mock_feedback"
                if not session.mock_feedback or opts.get("rescore"):
                    generate_mock_feedback(session)
                self.audit_log.append(session_id, "system", None, "session.processing_complete")
                record_post_session_pipeline(outcome="success", durationMs=int(time.time() * 1000) - started_at)
                return

            # Rescore path — delete the derived scoring artifacts (transactional) so
            # the guarded steps below recompute them. Done inside the job, not at
            # enqueue time, so the delete + re-run are atomic per job.
            if opts.get("rescore"):
                logger.info(
                    "[PostSession] rescore requested, resetting derived artifacts %s",
                    {"sessionId": session_id},
                )
                self.reset_derived_artifacts(session_id)

            # Buddy Tech writes its own report, summary and routing, including
            # ungraded reports that have no aggregate track scores.
            from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

            is_tech = session.interview_type == BUDDY_TECH_INTERVIEW_TYPE
            if is_tech:
                step = "tech_scoring"
                from buddy.container import Container
                from buddy.tech.scoring import TechScoringPipeline

                Container.get(TechScoringPipeline).run(session_id, rescore=bool(opts.get("rescore")))

            step = "evidence_extraction"
            # Step 1 — Evidence extraction. Idempotent: skip if evidence rows exist.
            # The interview transcript is already persisted as candidate turn
            # `content_text` during the live session (browser / local STT). There
            # is no server-side Whisper reconcile pass.
            if not is_tech and self._count(BuddyEvidence, session_id) == 0:
                self.evidence.extract_evidence(session_id)

            step = "scoring"
            # Step 2 — Scoring. General track: M5 + CX + deterministic CounterRules.
            #          Domain track: M5 domain + the deterministic decision rule.
            # Brain scoring writes BuddyTrackScore × 7 (brain rubric),
            # BuddyFinalReport (full ScoreReport JSON + counter-rule trace), and
            # updates session.recommended_action from the M5 routingDecision.
            # Idempotent at the persistence layer.
            if not is_tech and self._count(BuddyTrackScore, session_id) == 0:
                # The track was decided at session creation and stamped on the row,
                # so scoring reads it rather than re-deriving it — a challenge whose
                # domain config changed mid-interview cannot end up with a domain
                # interview scored by the fraud rubric, or the reverse.
                if session.interview_type == BUDDY_DOMAIN_INTERVIEW_TYPE:
                    self.domain_scoring.run(session_id)
                else:
                    from buddy.config import get_properties

                    if get_properties().llm.runtime == "amd_dual_gpu":
                        self.brain_scoring.run(session_id, defer_scorecard=True)
                    else:
                        self.brain_scoring.run(session_id)

            step = "routing"
            # Step 3 — Routing. Idempotent: skip if recommended_action is already set.
            # Routing reads scores + risk flags, so it must run before report
            # assembly (which snapshots the session row, including
            # recommended_action). It also still queries `alan_contradictions`;
            # with the detector gone that read returns 0 rows on every new
            # session, so its contradiction rules are inert rather than removed —
            # a rescore of a pre-2026-09-21 session keeps behaving as it did.
            # This covers the case where the recommended action is not set by the
            # brain scoring pipeline, i.e. MANUAL_TRUST_REVIEW,
            # REQUEST_ADDITIONAL_DOCUMENTATION, FOLLOWUP_INTERVIEW.
            with db_session() as s:
                session_for_routing = s.get(BuddyInterviewSession, session_id)
            if not (session_for_routing and session_for_routing.recommended_action):
                self.routing.decide(session_id)

            step = "report"
            # Step 4 — Report assembly. Idempotent: skip if final report exists.
            # (Always set by the brain scoring pipeline.)
            if not self._exists(BuddyFinalReport, session_id):
                self.report.assemble(session_id)

            step = "summary"
            # Step 5 — Summary generation. Idempotent: skip if summary exists.
            if not self._exists(BuddyInterviewSummary, session_id):
                self.summary.generate(session_id)

            step = "assessment"
            # Local addition (assessment V2-lite): completeness, reliability notes,
            # the versioned recommendation policy and the session manifest. Best
            # effort: a failure here is logged and never fails the pipeline.
            try:
                from buddy.assessment.outcome import apply_outcome

                apply_outcome(session_id)
            except Exception:  # noqa: BLE001
                logger.exception("[PostSession] assessment outcome failed %s", {"sessionId": session_id})

            step = "finalize"
            if session.dyte_meeting_id:
                self.dyte.end_meeting(session.dyte_meeting_id)

            self._update_session(session_id, status=SessionStatus.COMPLETED.value)
            self.audit_log.append(session_id, "system", None, "session.processing_complete")
            record_post_session_pipeline(
                outcome="success", durationMs=int(time.time() * 1000) - started_at
            )
        except Exception as err:
            # TS: `(err as Error)?.message ?? 'unknown'` — an empty message stays "".
            message = str(err)
            logger.error(
                "[PostSession] pipeline failed %s", {"sessionId": session_id}, exc_info=err
            )
            self._update_session(session_id, status=SessionStatus.FAILED.value)
            self.audit_log.append(
                session_id,
                "system",
                None,
                "session.processing_failed",
                {"reason": message},
            )
            record_post_session_pipeline(
                outcome="failure", step=step, durationMs=int(time.time() * 1000) - started_at
            )
            raise

    # ── small persistence helpers ─────────────────────────────────────────────

    @staticmethod
    def _count(model: Any, session_id: str) -> int:
        with db_session() as s:
            return int(
                s.scalar(select(func.count()).select_from(model).where(model.session_id == session_id))
                or 0
            )

    @staticmethod
    def _exists(model: Any, session_id: str) -> bool:
        with db_session() as s:
            return s.scalars(select(model).where(model.session_id == session_id)).first() is not None

    @staticmethod
    def _update_session(session_id: str, **fields: Any) -> None:
        with db_session() as s:
            row = s.get(BuddyInterviewSession, session_id)
            if row is None:
                return
            for k, v in fields.items():
                setattr(row, k, v)
            if fields.get("status") == SessionStatus.COMPLETED.value:
                report = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)).first()
                pending = (report.report or {}).get("pendingScorecard") if report else None
                if isinstance(pending, dict) and pending.get("revision"):
                    from buddy.queues import BUDDY_SCORECARD_JOB_QUEUE

                    revision = pending["revision"]
                    enqueue_job(
                        BUDDY_SCORECARD_JOB_QUEUE, None, session_id, revision,
                        job_id=revision, attempts=2, backoff_ms=5_000, transaction=s,
                    )
