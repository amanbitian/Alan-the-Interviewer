"""Port of `server/services/alan/ClaimExtractionService.ts` (+ the Buddy
claim-extraction worker from `server/workers/subscribers.ts`).

T005 + T010 — extracts atomic claims and timeline nodes from a candidate
profile, persists them, runs the chronology engine, and primes the prompt
plan cache so the orchestrator can start the interview without waiting.

Hosted: scheduled via BullMQ (`alan-claim-extraction-job-queue`) from the
sessions route right after `SessionService.create_session`, consumed by the
separate worker process. Local: `enqueue()` schedules
`process_claim_extraction_job` on `buddy.queues` (in-process threads) with the
same retry policy (3 attempts, exponential backoff from 5s).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import json
import logging
import re
import time
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, TypedDict

from sqlalchemy import func, select, update
from sqlalchemy.orm import selectinload

from buddy.container import Container
from buddy.db import db_session
from buddy.metrics import record_plan_generation_duration, record_plan_generation_failure
from buddy.models.buddy import (
    BuddyClaim,
    BuddyInterviewPlan,
    BuddyInterviewSession,
    BuddyProfileSnapshot,
    BuddyTimelineNode,
)
from buddy.models.platform import Ms2JobDetails
from buddy.queues import BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, enqueue_job
from buddy.repositories.buddy.buddy_claim_repository import BuddyClaimRepository
from buddy.repositories.buddy.buddy_timeline_node_repository import BuddyTimelineNodeRepository
from buddy.services.buddy.audit_log_service import AuditLogService
from buddy.services.buddy.brain.brain_errors import PlanGenerationError
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.claim_normalizer import ClaimNormalizer
from buddy.services.buddy.brain.domain_candidate_context import js_json_stringify, js_trim
from buddy.services.buddy.brain.json_repair import parse_or_repair_plan_json
from buddy.services.buddy.brain.plan_generator import PlanGenerator
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.prompts.version import PROMPT_VERSION
from buddy.services.buddy.brain.turing_resume_normalizer import TuringResumeNormalizer
from buddy.services.buddy.chronology_engine_service import ChronologyEngineService
from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
from buddy.services.buddy.prompt_selector_service import PromptSelectorService
from buddy.services.buddy.types.enums import ClaimCategory, ClaimImportance, PlanGenerationStatus

logger = logging.getLogger("buddy.claim_extraction_service")


class ClaimExtractionJobData(TypedDict):
    sessionId: str


class LlmExtractedClaim(TypedDict, total=False):
    claim_id: str
    category: str  # ClaimCategory value
    subtype: str
    claim_text: str
    normalized: dict[str, Any]
    source_origin: str
    source_field: Optional[str]
    source_text: Optional[str]
    importance: str  # ClaimImportance value
    verification_strategy: Optional[dict[str, Any]]


class LlmExtractedTimelineNode(TypedDict, total=False):
    node_id: str
    type: str
    label: str
    start_date: str
    end_date: Optional[str]


class ClaimExtractionPayload(TypedDict):
    claims: list[LlmExtractedClaim]
    timeline_nodes: list[LlmExtractedTimelineNode]


# Simple heuristic for when the LLM fails: employment date ranges
# (e.g. "2019-2023", "2020 to present").
# JS `/(\b20\d{2})\s*[-–to]+\s*(20\d{2}|present|current|now)/gi`: `\b`, `\d` and `/i`
# are ASCII-only, `\s` is JS's Unicode whitespace set.
_JS_S = "[\\t\\n\\x0b\\x0c\\r \\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff]"
_DATE_RANGE_PATTERN = re.compile(
    r"(\b20\d{2})" + _JS_S + r"*[-–to]+" + _JS_S + r"*(20\d{2}|present|current|now)", re.IGNORECASE | re.ASCII
)


def _js_json(value: Any, indent: Optional[int] = None) -> str:
    """`JSON.stringify(value)` / `JSON.stringify(value, null, indent)` byte-for-byte
    (JS number printing, key order, undefined dropping)."""
    return js_json_stringify(value, indent)


def _js_slice(s: str, start: int, end: int) -> str:
    """JS `str.slice(start, end)` — UTF-16 code units."""
    return s.encode("utf-16-le", "surrogatepass")[2 * start : 2 * end].decode("utf-16-le", "surrogatepass")


def _err_message(err: BaseException) -> str:
    """`(err as Error)?.message ?? 'unknown'` — an Error always has a message
    (possibly ''), so 'unknown' never applies to a raised exception."""
    return str(err)


def process_claim_extraction_job(session_id: str) -> None:
    """Worker processor — port of `initBuddyClaimExtractionSubscription` in
    `server/workers/subscribers.ts`. On failure marks the plan FAILED and
    re-raises so the queue retries (attempts: 3)."""
    service = Container.get(ClaimExtractionService)
    try:
        service.extract_claims(session_id)
    except Exception as err:
        service.mark_failed(session_id, _err_message(err))
        raise


class ClaimExtractionService:
    def __init__(self) -> None:
        self.brain: BrainLlmClient = Container.get(BrainLlmClient)
        self.prompt_store: PromptStore = Container.get(PromptStore)
        self.chronology: ChronologyEngineService = Container.get(ChronologyEngineService)
        self.prompts: PromptSelectorService = Container.get(PromptSelectorService)
        self.audit_log: AuditLogService = Container.get(AuditLogService)
        self.plan_generator: PlanGenerator = Container.get(PlanGenerator)
        self.claim_normalizer: ClaimNormalizer = Container.get(ClaimNormalizer)
        self.turing_normalizer: TuringResumeNormalizer = Container.get(TuringResumeNormalizer)
        self.domain_track: DomainTrackResolver = Container.get(DomainTrackResolver)

    def enqueue(self, session_id: str) -> None:
        # Local addition (improved mode): a candidate re-entering a session whose
        # plan is already READY must not flip it back to "queued" (toDo 4.2).
        from buddy.config import get_properties

        if get_properties().improved:
            try:
                with db_session() as s:
                    status = s.scalar(select(BuddyInterviewSession.plan_generation_status)
                                      .where(BuddyInterviewSession.id == session_id))
                if status == PlanGenerationStatus.READY.value:
                    return
            except Exception:  # noqa: BLE001 - fall through to a normal enqueue
                pass
        # Stamp the session as QUEUED *before* the queue add so the candidate
        # poll (GET /sessions/:id/status) reflects work-in-progress immediately
        # — even on the rare retry where the add throws.
        self._mark_plan_status(session_id, PlanGenerationStatus.QUEUED)
        try:
            enqueue_job(
                BUDDY_CLAIM_EXTRACTION_JOB_QUEUE,
                process_claim_extraction_job,
                session_id,
                # Durable queue (B3): one live claim-extraction job per session.
                job_id=session_id,
                attempts=3,
                backoff_ms=5_000,
            )
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[ClaimExtraction] failed to enqueue job %s", {"error": str(err), "sessionId": session_id}
            )

    def _mark_plan_status(
        self, session_id: str, status: PlanGenerationStatus, error: Optional[str] = None
    ) -> None:
        try:
            with db_session() as s:
                s.execute(
                    update(BuddyInterviewSession)
                    .where(BuddyInterviewSession.id == session_id)
                    .values(plan_generation_status=status.value, plan_generation_error=error)
                    .execution_options(synchronize_session=False)
                )
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[ClaimExtraction] failed to update planGenerationStatus %s",
                {"error": str(err), "sessionId": session_id, "status": status.value},
            )

    def extract_claims(self, session_id: str) -> None:
        """Worker entry point. Loads the profile snapshot, calls the M0 extractor,
        persists claims + timeline nodes + timeline issues, primes the prompt plan
        cache, and writes audit entries. On failure, flags the plan FAILED so the
        candidate sees a clean error rather than a stuck "creating" spinner."""
        with db_session() as s:
            session = s.get(BuddyInterviewSession, session_id)
        if not session:
            logger.warning("[ClaimExtraction] session not found, skipping %s", {"sessionId": session_id})
            return
        # Buddy Tech: no resume claims, chronology or M1 — the tech plan is built
        # from the problem bank (plus an optional m1_tech polish). Skipping M0
        # saves a full LLM call before the candidate can start.
        from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE
        from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE, prepare_mock

        if session.interview_type == MOCK_INTERVIEW_TYPE:
            prepare_mock(session)
            return

        if session.interview_type == BUDDY_TECH_INTERVIEW_TYPE:
            from buddy.tech.plan import TechPlanGenerator

            Container.get(TechPlanGenerator).prepare(session_id)
            return
        # Local addition: this interview may be being prepared from its invite.
        from buddy.services.buddy import invite_preparation

        throwaway = session_id.startswith(invite_preparation.ID_PREFIX)
        if not throwaway:
            invite_preparation.wait_for(session.track_challenge_id)
        # Hop QUEUED → RUNNING so the candidate poll can show "preparing your
        # interview…" with confidence that work is in flight (not just enqueued).
        self._mark_plan_status(session_id, PlanGenerationStatus.RUNNING)

        # Idempotency: the queue retries the job on failure (attempts: 3). If a prior
        # attempt got past persist_claims/persist_timeline_nodes but failed later
        # (e.g. chronology), re-running the LLM extraction would hit the
        # (session_id, claim_id) unique constraint. Treat existing claims as
        # proof the extraction step succeeded and only resume downstream work.
        with db_session() as s:
            existing_claim_count = int(
                s.scalar(
                    select(func.count()).select_from(BuddyClaim).where(BuddyClaim.session_id == session_id)
                )
                or 0
            )
        if existing_claim_count > 0:
            logger.info(
                "[ClaimExtraction] claims already persisted, resuming downstream steps %s",
                {"sessionId": session_id, "existingClaimCount": existing_claim_count},
            )
            try:
                self.chronology.analyze(session_id)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[ClaimExtraction] chronology re-run failed %s", {"error": str(err), "sessionId": session_id}
                )
            try:
                self.prompts.build_plan(session_id)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[ClaimExtraction] prompt plan precompute failed (resume path) %s",
                    {"error": str(err), "sessionId": session_id},
                )
            try:
                self._generate_brain_plan(session_id)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[ClaimExtraction] brain plan generation failed (resume path) %s",
                    {"error": str(err), "sessionId": session_id},
                )
            return

        with db_session() as s:
            snapshot = s.get(BuddyProfileSnapshot, session.profile_snapshot_id)
        if not snapshot:
            raise RuntimeError(f"Profile snapshot {session.profile_snapshot_id} missing")

        # ── Deterministic fast path ─────────────────────────────────────────
        # When supply-flow's parser already produced structured resume JSON
        # (`rawProfile.parsedResume`), normalize it directly into the same
        # shapes the LLM would emit. Persists `BuddyClaim` + `BuddyTimelineNode`
        # rows so every downstream consumer (ReportAssembler, Contradiction,
        # EvidenceExtraction, Classification, PromptSelector) keeps working
        # unchanged, AND writes the canonical claimsJson onto the snapshot so
        # ClaimNormalizer.load_claims short-circuits to it on brain reads
        # (preferred path).
        #
        # Falls through to the LLM when:
        #   - rawProfile.parsedResume is missing/malformed, OR
        #   - the normalizer can't produce a schema-valid Claims object.
        #
        # This eliminates an LLM round trip on session setup AND makes the
        # brain's M1 input deterministic for sessions that have structured
        # resume input.
        try:
            normalized = self.turing_normalizer.normalize(snapshot.raw_profile)
            if normalized:
                llm_shape_claims = normalized["llmShapeClaims"]
                llm_shape_timeline_nodes = normalized["llmShapeTimelineNodes"]
                self._persist_claims(session_id, llm_shape_claims)
                self._persist_timeline_nodes(session_id, llm_shape_timeline_nodes)
                with db_session() as s:
                    s.execute(
                        update(BuddyProfileSnapshot)
                        .where(BuddyProfileSnapshot.id == snapshot.id)
                        .values(claims_json=normalized["claimsJson"])
                        .execution_options(synchronize_session=False)
                    )
                snapshot.claims_json = normalized["claimsJson"]

                self.chronology.analyze(session_id)

                try:
                    self.prompts.build_plan(session_id)
                except Exception as err:  # noqa: BLE001
                    logger.warning(
                        "[ClaimExtraction] prompt plan precompute failed (deterministic path) %s",
                        {"error": str(err), "sessionId": session_id},
                    )
                try:
                    self._generate_brain_plan(session_id)
                except Exception as err:  # noqa: BLE001
                    logger.warning(
                        "[ClaimExtraction] brain plan generation failed (deterministic path) %s",
                        {"error": str(err), "sessionId": session_id},
                    )
                self.audit_log.append(
                    session_id,
                    "system",
                    None,
                    "session.claims_ready",
                    {
                        "claimCount": len(llm_shape_claims),
                        "timelineNodeCount": len(llm_shape_timeline_nodes),
                        "source": "turing_parser_deterministic",
                    },
                )
                logger.info(
                    "[ClaimExtraction] deterministic resume normalization used; GPT-4o skipped %s",
                    {
                        "sessionId": session_id,
                        "claimCount": len(llm_shape_claims),
                        "timelineNodeCount": len(llm_shape_timeline_nodes),
                    },
                )
                return
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[ClaimExtraction] deterministic path failed; falling back to GPT-4o %s",
                {"error": str(err), "sessionId": session_id},
            )
            # Fall through to LLM extraction below.

        # Serialize the raw profile to a plain string so the regex-based fallback
        # has something to scan if LLM extraction fails.
        raw_profile_text = _js_json(snapshot.raw_profile)

        user_prompt = self._build_user_prompt(snapshot.raw_profile)
        extraction_succeeded = False
        extraction_error: Optional[BaseException] = None

        try:
            cfg = self.prompt_store.get_system_prompt_with_model(
                "m0_claim_extractor", session.track_challenge_id
            )
            result = self._claims_from_invite(session_id, cfg, user_prompt, lambda: self.brain.call(
                BrainCallArgs(
                    model=cfg.modelName,
                    system=cfg.content,
                    user=user_prompt,
                    maxTokens=4096,
                    temperature=0,
                    sessionId=session_id,
                    callType="m0_claim_extractor",
                    promptId=cfg.promptId,
                )
            ))
            parsed = parse_or_repair_plan_json(result.text)
            if parsed is None:
                raise RuntimeError(f"[ClaimExtraction] unparseable JSON for session {session_id}")
            data = parsed["value"]
            if data is None:
                # `data.claims` on a JSON `null` throws in TS → extraction failure.
                raise TypeError("Cannot read properties of null (reading 'claims')")
            if not isinstance(data, dict):
                data = {}
            latency_ms = result.latencyMs
            tokens = result.usage.inputTokens + result.usage.outputTokens
            extracted_claims = data.get("claims") if isinstance(data.get("claims"), list) else []
            extracted_timeline = (
                data.get("timeline_nodes") if isinstance(data.get("timeline_nodes"), list) else []
            )

            self._persist_claims(session_id, extracted_claims)
            self._persist_timeline_nodes(session_id, extracted_timeline)

            # Run the chronology engine so timeline issues land before the prompt
            # plan is built (the plan injects prompts per high/medium issue).
            self.chronology.analyze(session_id)

            # Prime the prompt plan cache. Best-effort — interview can still start
            # without it (the orchestrator rebuilds on cache miss).
            try:
                self.prompts.build_plan(session_id)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[ClaimExtraction] prompt plan precompute failed %s",
                    {"error": str(err), "sessionId": session_id},
                )

            # Brain M1 plan generation. Best-effort — BrainOrchestrator
            # falls back to the deterministic scaffold plan if the row is missing
            # or schema-invalid, and the legacy PromptSelectorService is the
            # last-resort fallback inside OrchestratorService.
            try:
                self._generate_brain_plan(session_id)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[ClaimExtraction] brain plan generation failed %s",
                    {"error": str(err), "sessionId": session_id},
                )

            self.audit_log.append(
                session_id,
                "system",
                None,
                "session.claims_ready",
                {
                    "claimCount": len(extracted_claims),
                    "timelineNodeCount": len(extracted_timeline),
                    "latencyMs": latency_ms,
                    "tokens": tokens,
                },
            )
            extraction_succeeded = True
        except Exception as err:  # noqa: BLE001
            extraction_error = err

        if not extraction_succeeded:
            reason = str(extraction_error) if extraction_error is not None else "unknown"
            self.mark_failed(session_id, reason)
            # Best-effort heuristic fallback — gives the orchestrator at least some
            # claims to anchor questions on even if the LLM was unavailable.
            try:
                self._extract_fallback_claims(session_id, raw_profile_text)
            except Exception:  # noqa: BLE001
                # Truly best-effort — never let fallback extraction crash anything
                pass
            if extraction_error is not None:
                raise extraction_error

    def mark_failed(self, session_id: str, reason: str) -> None:
        # HACK: claim extraction is best-effort. If it fails (LLM down, schema
        # mismatch, etc.) we audit-log it but DO NOT flip the session to
        # `failed`, because that locks the candidate out of consent / device
        # check / start (the state machine has no transitions out of `failed`).
        # The orchestrator already falls back to default prompts when the
        # claim graph is empty, so a failed extraction degrades gracefully.
        self.audit_log.append(session_id, "system", None, "session.claim_extraction_failed", {"reason": reason})
        # Also flag the plan as FAILED so the candidate Start gate (which only
        # unlocks on READY) doesn't silently let them launch onto a scaffold.
        # Queue retries can still flip this back to RUNNING/READY on success.
        self._mark_plan_status(session_id, PlanGenerationStatus.FAILED, _js_slice(reason, 0, 500))
        # M1 never ran: the plan is FAILED because claim extraction died first.
        record_plan_generation_failure("claim_extraction_failed")
        logger.warning(
            "[ClaimExtraction] extraction failed (session left in current state for degraded-mode interview) %s",
            {"sessionId": session_id, "reason": reason},
        )

    def _extract_fallback_claims(self, session_id: str, snapshot_text: str) -> None:
        # Simple heuristic extraction for when LLM fails.
        # Extracts employment dates and job titles via regex.
        rows: list[BuddyClaim] = []
        index = 0
        for match in _DATE_RANGE_PATTERN.finditer(snapshot_text):
            index += 1
            rows.append(
                BuddyClaim(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    claim_id=f"clm_employment_fb{index:02d}",
                    category=ClaimCategory.EMPLOYMENT.value,
                    subtype="date_range",
                    claim_text=match.group(0),
                    normalized={"raw": match.group(0), "start": match.group(1), "end": match.group(2)},
                    source_origin="heuristic",
                    importance=ClaimImportance.MEDIUM.value,
                    confidence=Decimal("0.4"),
                )
            )

        if len(rows) > 0:
            self._upsert_claim_rows(rows)
            logger.info(
                "[Buddy] Fallback heuristic claims extracted %s", {"sessionId": session_id, "count": len(rows)}
            )

    def _build_user_prompt(self, raw_profile: dict[str, Any]) -> str:
        # Highlight the parsed resume as the authoritative source — it's
        # pre-structured by supply-flow's resume parser (work_history, education,
        # skills, etc.) so the LLM should walk every entry rather than only
        # sampling the most recent one. Resume URL + LinkedIn URL are kept as
        # weak signals (we don't actually fetch the PDF here).
        if raw_profile is None:
            # `rawProfile.parsedResume` on null throws in TS.
            raise TypeError("Cannot read properties of null (reading 'parsedResume')")
        parsed_resume = raw_profile.get("parsedResume") if isinstance(raw_profile, dict) else None
        has_parsed_resume = bool(
            parsed_resume and isinstance(parsed_resume, (dict, list)) and len(parsed_resume) > 0
        )
        guidance = (
            " ".join(
                [
                    "The `parsedResume` field is the candidate’s structured resume. Treat every employment entry, every education entry, and every credential as a separate atomic claim. Do not skip older entries.",
                    'When `applicationData.summary` is present, treat its assertions as additional claims (with `source_origin: "application_form"`).',
                ]
            )
            if has_parsed_resume
            else "Profile sources may be sparse — extract what is present and skip categories with no evidence rather than inventing claims."
        )
        return f"{guidance}\n\nProfile to extract from:\n\n{_js_json(raw_profile, indent=2)}"

    def _claims_from_invite(self, session_id: str, cfg: Any, user_prompt: str, read: Any) -> Any:
        """Local addition: the model's reading of the résumé, shared between an
        invite's preparation and the interview (switch `prepare_at_invite`).
        With the switch off this is just `read()`."""
        from buddy.services.buddy import answer_guard, feature_switches as fs
        from buddy.services.buddy.brain import plan_cache
        from buddy.services.buddy.brain.brain_llm_client import BrainCallResult, TokenUsage

        if not fs.is_on(fs.PREPARE_AT_INVITE, session_id) or not plan_cache.enabled():
            return read()
        guard = answer_guard.RULE if fs.is_on(fs.ANSWER_GUARD, session_id) else ""
        key = plan_cache.cache_key({"claims": user_prompt, "model": cfg.modelName}, {"m0": cfg.content, "guard": guard})
        kept = ((plan_cache.get(key) or {}).get("plan") or {}).get("claimsText")
        if isinstance(kept, str):
            return BrainCallResult(text=kept, usage=TokenUsage(), latencyMs=0, model=cfg.modelName or "")
        result = read()
        if parse_or_repair_plan_json(result.text) is not None:
            plan_cache.put(key, {"plan": {"claimsText": result.text}})
        return result

    def _plan_cache_key(self, plan_args: dict[str, Any], prompt_version: Any) -> Optional[str]:
        """Improved mode: the plan cache key for these planner inputs (see
        `brain/plan_cache.py`), or None when the cache is off or the inputs
        cannot be pinned down. Everything the planner reads goes in: claims,
        timeline issues, job description, domain context, the challenge's Buddy
        configuration (difficulty, depth, JD embedding), the planner prompts'
        text and the loaded model."""
        try:
            from buddy.services.buddy.brain import plan_cache

            if not plan_cache.enabled():
                return None
            from buddy.services.buddy.brain.compact_domain_plan import COMPACT_DOMAIN_SYSTEM, STOCK_COMPACT_PLAN_VERSION

            tc = plan_args.get("trackChallengeId")
            prompts: dict[str, Optional[str]] = {"compact_domain": COMPACT_DOMAIN_SYSTEM + STOCK_COMPACT_PLAN_VERSION}
            for key in ("m1_plan", "m1_domain"):
                try:
                    prompts[key] = self.prompt_store.get_system_prompt_with_model(key, tc).content
                except Exception:  # noqa: BLE001 - a missing prompt just changes the key
                    prompts[key] = None
            from buddy.services.buddy import answer_guard, feature_switches as fs

            if fs.is_on(fs.ANSWER_GUARD, plan_args.get("sessionId")):
                prompts["answer_guard"] = answer_guard.RULE
            inputs = {k: v for k, v in plan_args.items() if k not in ("sessionId", "trackChallengeId")}
            inputs["promptVersion"] = prompt_version
            inputs["challengeConfig"] = self.prompt_store.get_challenge_buddy_configuration(tc)
            if isinstance(inputs["challengeConfig"], dict) and inputs["challengeConfig"].get("interview_minutes"):
                # A timed plan also depends on how the length is applied (interview_time.py).
                from buddy.services.buddy.brain.interview_time import TIME_BUDGET_VERSION

                inputs["timeBudget"] = TIME_BUDGET_VERSION
            return plan_cache.cache_key(inputs, prompts)
        except Exception as err:  # noqa: BLE001
            logger.warning("[ClaimExtraction] plan cache key unavailable; planning normally %s", {"error": repr(err)})
            return None

    def _generate_brain_plan(self, session_id: str) -> None:
        """Generate (or refresh) the brain M1 plan for a session and persist it to
        BuddyInterviewPlan. Idempotent — skips if a plan already exists for this
        session (so retries don't burn LLM tokens).

        Never raises for M1 failures. When M1 fails on the DB-configured model AND
        its cross-provider fallback (PlanGenerator has no scaffold any more), no
        plan row is written and the session's plan status is marked FAILED: the
        candidate UI shows the generic "technical issue" message and /start
        refuses. The session itself is left in its current state, so a later
        re-entry (POST /sessions reuses the session and re-enqueues this job)
        regenerates the plan once the providers are healthy again.
        """
        with db_session() as s:
            existing = s.scalars(
                select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)
            ).first()
        if existing and not existing.is_scaffold:
            # A real plan is already on disk — mark READY for the candidate poll
            # (covers the queue-retry idempotency path). A legacy scaffold row
            # (is_scaffold=1, written before scaffolds were removed) is regenerated.
            self._mark_plan_status(session_id, PlanGenerationStatus.READY)
            return
        with db_session() as s:
            session = s.scalars(
                select(BuddyInterviewSession)
                .options(selectinload(BuddyInterviewSession.challenge_submit))
                .where(BuddyInterviewSession.id == session_id)
                .limit(1)
            ).first()
        if not session:
            return
        claims = self.claim_normalizer.load_claims(session)
        timeline_issues = self.claim_normalizer.load_timeline_issues(session_id)
        prompt_version = session.prompt_version if session.prompt_version is not None else PROMPT_VERSION

        # Job description (ms2_job_details.summarised_public_description) used by
        # M1 for JD-weighted planning. Best-effort: jobId lives on the linked
        # Dv2ChallengeSubmit (nullable), and a lookup failure must not block plan
        # generation — degrade to a resume-only plan (M1 handles a missing JD).
        job_description: Optional[str] = None
        job_id = session.challenge_submit.job_id if session.challenge_submit is not None else None
        if job_id is not None:
            try:
                job_description = self._find_summarised_description_by_job_id(job_id)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[ClaimExtraction] job description lookup failed; proceeding without JD %s",
                    {"sessionId": session_id, "jobId": job_id, "error": str(err)},
                )

        # Domain track: the session was stamped at creation, so this only re-reads
        # the domain / application / policy values for a session already on it.
        # None → the general m1_plan path, unchanged.
        domain = self.domain_track.resolve_for_session(session.interview_type, session.track_challenge_id)

        # Domain track only: M1 domain mines `candidate_context` for tool names to
        # fill `resumeAlternatives` (the ruleout fallback pool), and the prose
        # paragraph the general path sends carries no skills. Load the raw profile
        # so the whole parsed resume goes in instead — see `domainCandidateContext`.
        # Best-effort: a lookup failure degrades to that same paragraph rather than
        # failing plan generation, and the general path never pays for this query.
        profile_snapshot: Optional[dict[str, Any]] = None
        if domain and session.profile_snapshot_id:
            try:
                with db_session() as s:
                    snapshot = s.get(BuddyProfileSnapshot, session.profile_snapshot_id)
                profile_snapshot = snapshot.raw_profile if snapshot is not None else None
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[ClaimExtraction] profile snapshot lookup failed; the domain plan "
                    "falls back to the short candidate_context paragraph %s",
                    {"sessionId": session_id, "error": str(err)},
                )

        # M1 wall time for the metrics histogram: every M1 call and retry on
        # both providers, i.e. how long the candidate waits on "preparing".
        plan_track = "domain" if domain else "general"
        plan_started_at = int(time.time() * 1000)
        plan_args = {
            "sessionId": session_id,
            "claims": claims,
            "timelineIssues": timeline_issues,
            "roleOverlay": None,  # role overlay loading deferred to brain 1B follow-up
            "jobDescription": job_description,
            # Challenge-scoped, active/latest prompt + model resolved at runtime.
            "trackChallengeId": session.track_challenge_id,
            "domain": domain,
            "profileSnapshot": profile_snapshot,
        }
        cache_key = self._plan_cache_key(plan_args, prompt_version)
        try:
            from buddy.services.buddy.brain import plan_cache

            cached = plan_cache.get(cache_key)
            if cached is not None:
                logger.info("[ClaimExtraction] plan served from the plan cache %s",
                            {"sessionId": session_id, "key": cache_key[:12] if cache_key else None})
                result = {**cached, "latencyMs": 0}
            else:
                result = self.plan_generator.generate(plan_args)
                plan_cache.put(cache_key, result)
        except Exception as err:  # noqa: BLE001
            reason = err.reason if isinstance(err, PlanGenerationError) else _err_message(err)
            logger.exception(
                "[ClaimExtraction] M1 plan generation failed on the configured model and its fallback; "
                "no plan persisted %s",
                {"sessionId": session_id, "reason": reason},
            )
            self.audit_log.append(
                session_id, "system", None, "session.plan_generation_failed", {"reason": reason}
            )
            self._mark_plan_status(session_id, PlanGenerationStatus.FAILED, _js_slice(reason, 0, 500))
            record_plan_generation_duration(
                outcome="failure",
                track=plan_track,
                durationMs=int(time.time() * 1000) - plan_started_at,
            )
            # Label values must stay bounded: only the typed PlanGenerationError
            # reasons go to metrics, never a raw error message.
            record_plan_generation_failure(err.reason if isinstance(err, PlanGenerationError) else "unknown")
            return

        now = utc_now()
        with db_session() as s:
            # Local fix (both modes): always look the row up. A plan job resumed
            # after a restart can race the original and hit the unique session_id index.
            row = s.scalars(
                select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)
            ).first()
            if row is None:
                row = BuddyInterviewPlan(
                    session_id=session_id,
                    plan_json={},
                    prompt_version=prompt_version,
                    generated_at=now,
                    repaired=0,
                    is_scaffold=0,
                )
                s.add(row)
            row.plan_json = result["plan"]
            row.prompt_version = prompt_version
            row.generated_at = now
            row.input_tokens = result.get("inputTokens") or None
            row.output_tokens = result.get("outputTokens") or None
            row.generation_ms = result.get("latencyMs") or None
            row.repaired = 1 if result.get("repaired") else 0
            # Column kept for pre-existing rows; nothing writes a scaffold any more.
            row.is_scaffold = 0

        self._mark_plan_status(session_id, PlanGenerationStatus.READY, None)
        # Local: the planner call has just displaced whatever prompt the LLM
        # server had cached; prime the live prompts while the candidate is
        # still on the pre-interview screens — the follow-up writer's first,
        # the evaluator's last (see evaluator_warm_up).
        from buddy.services.buddy.brain.evaluator_warm_up import warm_up_evaluator

        if not session_id.startswith("prepare-"):  # nobody is about to be interviewed
            warm_up_evaluator(session.interview_type, session.track_challenge_id, include_followup=True)
        record_plan_generation_duration(
            outcome="success",
            track=plan_track,
            durationMs=int(time.time() * 1000) - plan_started_at,
        )

        logger.info(
            "[ClaimExtraction] brain plan persisted %s",
            {
                "sessionId": session_id,
                "stages": len((result["plan"] or {}).get("stages") or []),
                "latencyMs": result.get("latencyMs"),
            },
        )

    def _find_summarised_description_by_job_id(self, job_id: int) -> Optional[str]:
        """Ms2JobDetailsRepository.findSummarisedDescriptionByJobId — the job's
        summarised public description (trimmed), or None when the row is missing
        or has no description."""
        with db_session() as s:
            value = s.scalars(
                select(Ms2JobDetails.summarised_public_description)
                .where(Ms2JobDetails.job_id == job_id)
                .limit(1)
            ).first()
        # `row?.summarisedPublicDescription?.trim() || null`
        return (js_trim(value) if isinstance(value, str) else "") or None

    def _persist_claims(self, session_id: str, claims: list[dict[str, Any]]) -> None:
        if len(claims) == 0:
            return
        rows = [
            BuddyClaim(
                id=str(uuid.uuid4()),
                session_id=session_id,
                claim_id=c.get("claim_id"),
                category=c.get("category"),
                subtype=c.get("subtype"),
                claim_text=c.get("claim_text"),
                normalized=c.get("normalized"),
                source_origin=c.get("source_origin"),
                source_field=c.get("source_field"),
                source_text=c.get("source_text"),
                importance=c.get("importance"),
                verification_strategy=c.get("verification_strategy"),
            )
            for c in claims
        ]
        self._upsert_claim_rows(rows)

    def _upsert_claim_rows(self, rows: list[BuddyClaim]) -> None:
        """Claim IDs are stable within a session. Extraction jobs can overlap
        (for example, if the same session is enqueued twice), so
        insert-or-update on the session/claim unique key
        (`uq_claims_session_claim`) instead of failing the whole extraction.
        Keep the existing row ID and any interview/scoring fields untouched."""
        if len(rows) == 0:
            return

        # `rows.map((row) => ({ ...row, updatedAt: new Date() }))`
        for row in rows:
            row.updated_at = utc_now()
        with db_session() as s:
            BuddyClaimRepository().insert_or_update(
                s,
                rows,
                [
                    "category",
                    "subtype",
                    "claim_text",
                    "normalized",
                    "source_origin",
                    "source_field",
                    "source_text",
                    "importance",
                    "verification_strategy",
                    "updated_at",
                ],
            )

    def _persist_timeline_nodes(self, session_id: str, nodes: list[dict[str, Any]]) -> None:
        if len(nodes) == 0:
            return
        # Filter out nodes the LLM emitted without a start_date — the column is
        # NOT NULL. Credentials in particular are typically year-only (or
        # year-less) achievements that don't belong on a timeline; the
        # credentials list on BuddyClaim already captures them. Anything else
        # missing a date is a degraded extraction we'd rather drop than crash.
        usable = [n for n in nodes if isinstance(n.get("start_date"), str) and len(n["start_date"]) > 0]
        if len(usable) == 0:
            return
        rows = [
            BuddyTimelineNode(
                id=str(uuid.uuid4()),
                session_id=session_id,
                node_id=n.get("node_id"),
                type=n.get("type"),
                label=n.get("label"),
                start_date=n["start_date"],
                end_date=n.get("end_date"),
            )
            for n in usable
        ]
        # Insert-or-update on `uq_timeline_nodes_session_id` (session + node id).
        with db_session() as s:
            BuddyTimelineNodeRepository().insert_or_update(s, rows, ["type", "label", "start_date", "end_date"])
