"""Port of server/services/alan/BrainScoringPipeline.ts.

Brain post-session scoring pipeline.

Replaces the legacy ScoringService on the post-session path. Reads
everything brain Scorer + CxScorer need from the DB, runs both LLM calls,
applies deterministic CounterRules, and persists results into the existing
entities (BuddyTrackScore, BuddyFinalReport, BuddyRiskFlag,
BuddyInterviewSession.recommended_action).

Pipeline:
  1. Load session + claims + transcript + evidence
  2. Compute the deterministic identity / liveness integrity scores
  3. Run brain Scorer (M5) then brain CxScorer
  4. Persist BuddyTrackScore × 7    — label + reason bullets + probe question
  5. Persist BuddyFinalReport       — full ScoreReport JSON + counter rule trace
  6. Update session.recommended_action
  7. Emit BuddyRiskFlag rows for CONCERNING dimensions

Idempotent at the persistence layer (delete + replace per session).

All JSON-shaped values (claims, ScoreReport, claim assessments, tier results,
scorer outcomes) are plain dicts keyed by the TS names.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import math
import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, Sequence, TypedDict

from pydantic import ValidationError
from sqlalchemy import delete, func, select, update

from buddy.config import get_properties
from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy import (
    BuddyAiModel,
    BuddyAuditLog,
    BuddyBrainPrompt,
    BuddyClaim,
    BuddyFinalReport,
    BuddyInterviewPlan,
    BuddyInterviewSession,
    BuddyInterviewSummary,
    BuddyInterviewTurn,
    BuddyLivenessResult,
    BuddyProfileSnapshot,
    BuddyRiskFlag,
    BuddyTrackScore,
    BuddyTurnEvaluation,
)
from buddy.models.platform import Dv2ChallengeSubmit, Ms2JobDetails
from buddy.services.buddy.brain._js_compat import (
    js_str,
    js_to_fixed,
    js_trim,
    js_truthy,
)
from buddy.services.buddy.brain.counter_rules import apply_counter_rules
from buddy.services.buddy.brain.prompts.version import PROMPT_VERSION, SCORER_PROMPT_VERSION
from buddy.services.buddy.brain.prompt_store import SystemPromptConfig
from buddy.services.buddy.brain.scoring.identity_consistency_scorer import IdentityConsistencyScorer
from buddy.services.buddy.brain.scoring.fraud_stack_rules import (
    FRAUD_STACK_RULE_IDS,
    apply_fraud_stack_verdict_rules,
    location_v2_aggregate_override,
    location_v2_tier_override,
    tier2_is_location_only,
)
from buddy.services.buddy.brain.scoring.liveness_scorer import LivenessScorer, liveness_trigger_reason
from buddy.services.buddy.brain.scoring.location_signals import (
    build_behavioral_signals,
    build_closing_turns,
    build_opening_turns,
    build_tiered_location_signals,
)
from buddy.services.buddy.brain.scoring.m5_aggregator import js_round, js_slice
from buddy.services.buddy.brain.scoring.m5_aggregator import (
    claim_mean_score,
    depth_by_stage_from_plan,
    dimension_for_stage,
    importance_of,
    is_claim_thread_stage,
)
from buddy.services.buddy.brain.scoring.m5_tiered_rules import aggregate as aggregate_tiered
from buddy.services.buddy.brain.scoring.m5_tiered_rules import (
    combine_tiers,
    derive_comm_clarity,
    derive_location_block,
    derive_session_assist_block,
    derive_tiered_dimensions,
    pre_llm_aggregate,
    skipped_tier,
)
from buddy.services.buddy.brain.scoring.scorecard_post_process import (
    append_curtain_soft_note,
    apply_scorecard_projection,
    build_incomplete_scorecard,
    project_scorecard,
)
from buddy.services.buddy.brain.scoring.transcript_pairs import build_evidence_index, pair_transcript_turns
from buddy.services.buddy.brain.tier4.tier4_compact import compact_tier4_for_m5
from buddy.services.buddy.brain.types.claim_score import M5_SUMMARISER_RISK_FLAGS
from buddy.services.buddy.brain.types.claims import ClaimsSchema
from buddy.services.buddy.brain.types.integrity import LivenessClientResultSchema
from buddy.services.buddy.brain.types.score import (
    CONVERSATION_DIMENSIONS,
    LABEL_TO_LEGACY_SCORE,
    RISK_FLAG_EXEMPT_DIMENSIONS,
    integrity_score_to_label,
    liveness_score_to_label,
)
from buddy.services.buddy.types.enums import (
    ClaimStatus,
    RecommendedAction,
    Severity,
    TrackDimension,
    TurnRole,
)

logger = logging.getLogger("buddy.brain_scoring_pipeline")


# SC-3.0 label → the legacy `alan_track_scores.status` ENUM. The column is
# NOT NULL and several readers still key off it; see LABEL_TO_LEGACY_SCORE in
# brain/types/score for why the legacy projection is kept.
LABEL_TO_DB_STATUS: dict[str, ClaimStatus] = {
    "PASS": ClaimStatus.LIKELY_TRUE,
    "UNCERTAIN": ClaimStatus.UNCLEAR,
    "CONCERNING": ClaimStatus.INCONSISTENT,
}

# SC-3.0 dimension → the `alan_track_scores.dimension` ENUM value.
DIMENSION_TO_DB: dict[str, TrackDimension] = {
    "identity": TrackDimension.IDENTITY_CONSISTENCY,
    "liveness": TrackDimension.LIVENESS,
    "education": TrackDimension.EDUCATION,
    "employment": TrackDimension.EMPLOYMENT,
    "roleCredibility": TrackDimension.ROLE_CREDIBILITY,
    "jobDescriptionScore": TrackDimension.JOB_DESCRIPTION_SCORE,
    "communicationClarity": TrackDimension.COMMUNICATION_CLARITY,
}

ROUTING_BRAIN_TO_DB: dict[str, RecommendedAction] = {
    "proceedToNextStage": RecommendedAction.PROCEED_TO_NEXT_STAGE,
    "recruiterReview": RecommendedAction.RECRUITER_REVIEW,
    "requestAdditionalDocumentation": RecommendedAction.REQUEST_ADDITIONAL_DOCUMENTATION,
    "manualTrustReview": RecommendedAction.MANUAL_TRUST_REVIEW,
    "followupInterview": RecommendedAction.FOLLOWUP_INTERVIEW,
    "fraudOpsReview": RecommendedAction.FRAUD_OPS_REVIEW,
}

# Audit rule ids the pipeline itself raises, and the `m5_path` telemetry
# values. Both are namespaced by VERDICT PATH rather than by prompt version —
# see the note on COUNTER_RULE_IDS in brain/counter_rules for why a `SC-x.y.`
# prefix is the wrong thing to bake into a persisted identifier.
#
# `m5_path` in particular had the version twice over: the Mixpanel event it
# rides on already carries `scorer_prompt_version` as its own property.
PIPELINE_RULE_IDS = {
    # M5 v3: the max-severity verdict and the tier + rule that produced it.
    "tieredVerdict": "tiered.verdictFromTiers",
}

# Which M5 call shape ran. Segments telemetry; nothing branches on it.
M5_PATH = {
    # SC-5.0 three-tier flow: tier 1 → tier 2 → tier 3 + rules → scorecard.
    "tiered": "tiered",
    # SC-3.0 single call.
    "single": "single",
}

# Visible-output budget for call 1 on the tiered path. The brain team runs
# v4.5 at `max_output_tokens=20000` on gpt-5.4 (shared with reasoning);
# BrainLlmClient adds its own reasoning headroom on top of this, and gpt-4o's
# 16 384 cap stays clear should an admin select it.
TIERED_CALL1_MAX_TOKENS = 12_288

# The claim-derived narrative, left out of the scorecard input (brain team,
# Nov 12 2026: the scorecard works from the structured report alone); it
# stays on the persisted report until the scorecard's own replaces it.
SCORECARD_INPUT_OMITTED_KEYS: tuple[str, ...] = ("summaryNarrative",)

# `narrativeStatus` on a persisted report whose scorecard failed: its
# dimension rows and reason carry the claim-derived fallback text until a
# rescore (`POST /api/buddy/review/rescore`) writes the scorecard. Absent on
# every report that has its prose.
NARRATIVE_PENDING_RESCORE = "pending_rescore"
NARRATIVE_GENERATING = "generating"


class M5Pass(TypedDict, total=False):
    """What one M5 path hands back to `run()`. Every path produces a composed
    ScoreReport with `candidateExperience` still at its default (CX runs after
    M5 and is merged in by the caller), plus the telemetry and audit entries
    that path generated."""

    report: dict[str, Any]
    # Which layer owns `report.finalVerdict` — see counter_rules VerdictSource.
    verdictSource: str
    # "Buddy: … / Candidate: …" transcript, for the CX scorer.
    transcript: str
    appliedRules: list[dict[str, str]]
    reportExtras: dict[str, Any]
    inputTokens: int
    outputTokens: int
    repaired: bool
    telemetry: dict[str, Any]
    # M5 v4 fraud stack (tiered path only): the layers `_run_tiered_m5` started
    # alongside the tiers, for `run()` to finish after the counter rules. None
    # when the challenge has no fraud-stack prompt rows.
    fraudStack: Optional[dict[str, Any]]


class FraudStackState(TypedDict, total=False):
    """What the tiered pass hands `run()` to finish the M5 v4 fraud stack."""

    gates: dict[str, Any]
    # None when the INCOMPLETE short-circuit kept Tier 4 / Location v2 from starting.
    handle: Optional[dict[str, Any]]
    # Settled inside the tiered pass — it changed the location input there.
    locationV2: Optional[dict[str, Any]]
    # The paired transcript the scorecard cites by Q#.
    transcriptPairs: list[dict[str, Any]]
    shortCircuit: Optional[str]  # 'tier1' | 'tier2' | None
    candidateName: str
    # For the INCOMPLETE card: Tier 2's / call 1's completion reasoning, else the Tier 1 trigger.
    incompleteReason: Optional[str]


class ClaimAggregateInputs(TypedDict, total=False):
    """Everything the SC-4.0 / tiered flows read from the turns / evaluations / plan."""

    claimThreads: list[dict[str, Any]]
    depthByStage: dict[str, int]
    rationale: str
    # Deterministic `evidence_question` fallback per dimension.
    primaryQuestionByDimension: dict[str, str]
    # M5 v3 inputs — every candidate turn, evaluated or not (rule D1).
    candidateTurnCount: int
    # First ~6 candidate turns joined by ` <|turn|> `; '' when none.
    openingTurns: str
    # Last ~6 interviewer turns joined by ` <|turn|> `; '' when none.
    closingTurns: str
    # First non-empty candidate turn, ≤ 200 chars (summariser payload).
    firstCandidateTurn: str
    avgResponseDelaySeconds: Optional[float]
    qaBreakdown: list[dict[str, Any]]
    transcriptTurns: list[dict[str, str]]
    transcript: str
    # M5 v4: the transcript paired by Buddy question, for the scorecard's Q# evidence refs.
    transcriptPairs: list[dict[str, Any]]


# ───── small local helpers ──────────────────────────────────────────────────


def _field(obj: Any, key: str) -> Any:
    """Read `key` off a dict or an attribute-style object (prompt config)."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _nn(*values: Any) -> Any:
    """JS `a ?? b ?? c` — the first value that is not None."""
    for v in values:
        if v is not None:
            return v
    return None


def _role(turn: Any) -> Any:
    r = turn.role
    return r.value if hasattr(r, "value") else r


def _iso(dt: Optional[datetime]) -> Optional[str]:
    """JS `Date.toISOString()` (UTC, millisecond precision, trailing Z)."""
    if dt is None:
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _content_after_role(line: str) -> str:
    return ": ".join(line.split(": ")[1:])


def _plain_transcript(turns: Sequence[Any]) -> str:
    lines = []
    for t in turns:
        role = "Buddy" if _role(t) == TurnRole.INTERVIEWER.value else "Candidate"
        lines.append(f"{role}: {js_trim(_nn(t.content_text, ''))}")
    return "\n".join(line for line in lines if len(_content_after_role(line)) > 0)


def _err_message(err: BaseException) -> str:
    """`(err as Error)?.message ?? 'unknown'` — an Error always has a string
    `message` (possibly ''), so 'unknown' never applies to a thrown Error."""
    return str(err)


def _js_join(items: Sequence[Any], sep: str) -> str:
    """`Array.prototype.join` — null / undefined elements become ''."""
    return sep.join("" if x is None else js_str(x) for x in items)


_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")


def _db_safe(value: Any) -> Any:
    """Lone UTF-16 surrogates → U+FFFD before a value is written to the DB.

    `js_slice` reproduces JS `slice` on UTF-16 units, so a cut through an
    emoji leaves a lone surrogate in the string (as it does in TS). Node's
    UTF-8 encoder (mysql2) writes such a code unit as U+FFFD; Python's encoder
    raises instead, which would fail the whole run. Only the persisted copy is
    sanitised — in-memory values (LLM inputs) keep the TS bytes."""
    if isinstance(value, str):
        return _LONE_SURROGATE.sub("\ufffd", value) if _LONE_SURROGATE.search(value) else value
    if isinstance(value, dict):
        return {k: _db_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_db_safe(v) for v in value]
    return value


def _validation_issues(err: ValidationError) -> list[Any]:
    try:
        return err.errors()
    except Exception:  # noqa: BLE001
        return [str(err)]


def country_code_from_location(location: Optional[str]) -> Optional[str]:
    """Port of `countryCodeFromLocation` (server/services/utils/geoip).

    Country-only view of a stored `consent_ip_location`, as the ISO-3166 alpha-2
    code `geoip-lite` always puts in the last segment.

    The M5 scorer is the consumer that must not see the city or region: the
    geoip dataset is unreliable below country level (datacentre, mobile and
    ISP-pool ranges routinely resolve to the wrong city inside the right
    country), and a wrong city reads to the prompt as a location mismatch.
    Country is the granularity we are willing to stand behind. The stored value
    keeps all three segments — that column is the VE-5061 compliance record, not
    a scorer input.

    Returns None when there is no trailing 2-letter code, so a malformed or
    legacy value degrades to "no location" rather than passing a region code off
    as a country.
    """
    if location is None:
        return None
    last = js_trim(location.split(",")[-1]).upper()
    return last if last and re.fullmatch(r"[A-Z]{2}", last) else None


class BrainScoringPipeline:
    def __init__(self) -> None:
        self._mp = None

    # Collaborators (TypeDI constructor injection in TS) — resolved lazily.
    @property
    def scorer(self):
        # Imported lazily: LLM-calling collaborators (rule 9, avoids import cycles).
        from buddy.services.buddy.brain.scorer import Scorer

        return Container.get(Scorer)

    @property
    def claim_scorer(self):
        # Imported lazily: LLM-calling collaborators (rule 9, avoids import cycles).
        from buddy.services.buddy.brain.m5_claim_scorer import M5ClaimScorer

        return Container.get(M5ClaimScorer)

    @property
    def lightweight_scorer(self):
        # Imported lazily: LLM-calling collaborators (rule 9, avoids import cycles).
        from buddy.services.buddy.brain.m5_lightweight_scorer import M5LightweightScorer

        return Container.get(M5LightweightScorer)

    @property
    def cx_scorer(self):
        # Imported lazily: LLM-calling collaborators (rule 9, avoids import cycles).
        from buddy.services.buddy.brain.cx_scorer import CxScorer

        return Container.get(CxScorer)

    @property
    def identity_scorer(self) -> IdentityConsistencyScorer:
        return Container.get(IdentityConsistencyScorer)

    @property
    def liveness_scorer(self) -> LivenessScorer:
        return Container.get(LivenessScorer)

    @property
    def fraud_stack(self):
        # Imported lazily: LLM-calling collaborators (rule 9, avoids import cycles).
        from buddy.services.buddy.fraud_stack_pipeline import FraudStackPipeline

        return Container.get(FraudStackPipeline)

    @property
    def mp(self):
        if self._mp is None:
            from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService

            self._mp = Container.get(BuddyMixpanelService)
        return self._mp

    def run(self, session_id: str, *, defer_scorecard: bool = False) -> None:
        """Run brain scoring for a session. Throws on hard failure (caller marks
        the session FAILED).

        Two M5 paths, chosen per session from DB prompt configuration rather than
        a code flag or an env var:

          SC-4.0 (claim-aggregate, 2 calls) when the session's challenge has an
                 ACTIVE `m5_scorer_summary` prompt row. `m5_scorer` must then be
                 the M5_CA1_v3 revision — the two prompts are one contract and
                 have to be activated together.
          SC-3.0 (single call) otherwise. Unchanged, so every challenge that has
                 not had its prompts migrated keeps scoring exactly as before.

        Gating on prompt presence is the same mechanism the domain track already
        uses (`DomainTrackResolver` → `PromptStore.has_active_system_prompts`), and
        it makes the rollout per-challenge: activate the pair on one challenge,
        compare the output, then widen.

          SC-5.0 (M5 v3 "tiered", Oct 2026) when the session's challenge has an
                 ACTIVE `m5_scorer_lightweight` prompt row. Takes precedence over
                 the SC-4.0 gate. `m5_scorer` must then hold the v4.5 text and
                 `m5_scorer_summary` the summariser v6.1 text — the three rows are
                 one contract ("activate the trio together"), exactly as the
                 SC-4.0 pair was. See `_run_tiered_m5`.
        """
        with db_session() as s:
            session = s.get(BuddyInterviewSession, session_id)
            job_id: Optional[int] = None
            if session is not None:
                # relations: ['challengeSubmit'] — only jobId is read off it.
                submit = s.scalars(
                    select(Dv2ChallengeSubmit).where(Dv2ChallengeSubmit.submit_id == session.submit_id)
                ).first()
                job_id = submit.job_id if submit is not None else None
        if not session:
            raise Exception(f"[BrainScoringPipeline] session not found: {session_id}")

        prompt_version = _nn(session.prompt_version, PROMPT_VERSION)
        scorer_prompt_version = _nn(session.scorer_prompt_version, SCORER_PROMPT_VERSION)
        track_challenge_id = session.track_challenge_id

        # Which M5 contract this session runs: the tiered scorer when the
        # challenge has an active `m5_scorer_lightweight` row, else the SC-3.0
        # single call. Resolved before any LLM call so a misconfigured challenge
        # fails on the cheap lookup, not after call 1.
        lightweight_prompt = self.lightweight_scorer.resolve_prompt(track_challenge_id)
        tiered = lightweight_prompt is not None
        logger.info(
            "[BrainScoringPipeline] M5 path resolved %s",
            {
                "sessionId": session_id,
                "trackChallengeId": track_challenge_id,
                "m5Path": M5_PATH["tiered"] if tiered else M5_PATH["single"],
                "lightweightPromptId": _field(lightweight_prompt, "promptId"),
                "lightweightPromptVersion": _field(lightweight_prompt, "version"),
            },
        )

        claims = self._build_claims(session)

        # ── 1. Track A (deterministic). Always runs — Buddy is a video session.
        #       The scorer's own gates (biometricConsent, numChecks ≥ 3) handle
        #       degraded data; missing samples surface as 3/unclear, not skipped.
        #       Computed BEFORE the LLM so it can be passed in as scorer input.
        with db_session() as s:
            liveness_samples = list(
                s.scalars(
                    select(BuddyLivenessResult).where(BuddyLivenessResult.session_id == session_id)
                ).all()
            )
        # The raw signals are hoisted because M5 v1 receives them alongside the
        # score ("the score is a summary, the signals are the evidence").
        identity_signals = build_identity_signals(session, liveness_samples)
        identity_result = self.identity_scorer.score(identity_signals)

        # ── 2. Track C (deterministic). Always runs — uses session counters +
        #       per-turn latency stats; falls through to score-only if no
        #       per-check liveness rows exist.
        liveness_signals = self._build_liveness_signals(session, liveness_samples)
        liveness_result = self.liveness_scorer.score(liveness_signals)

        # ── 3. Job description (ms2_job_details.summarised_public_description) —
        #        input for the informational jobDescriptionScore track.
        #        Best-effort: jobId lives on the linked Dv2ChallengeSubmit
        #        (nullable) and a lookup failure must not fail scoring.
        job_description: Optional[str] = None
        if job_id is not None:
            try:
                job_description = self._find_summarised_description_by_job_id(job_id)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[BrainScoringPipeline] job description lookup failed; scoring without JD %s",
                    {"sessionId": session_id, "jobId": job_id, "error": str(err)},
                )

        # ── 4. M5 (LLM). The path resolved above. Both return a composed-but-
        #       not-yet-backstopped ScoreReport plus the extra bits that only
        #       exist on the tiered path.
        if tiered:
            pass_ = self._run_tiered_m5(
                {
                    "session": session,
                    "claims": claims,
                    "jobDescription": job_description,
                    "identityResult": identity_result,
                    "livenessResult": liveness_result,
                    "identitySignals": identity_signals,
                    "livenessSignals": liveness_signals,
                    "scorerPromptVersion": scorer_prompt_version,
                }
            )
        else:
            pass_ = self._run_single_call_m5(
                {
                    "session": session,
                    "claims": claims,
                    "jobDescription": job_description,
                    "identityResult": identity_result,
                    "livenessResult": liveness_result,
                    "identitySignals": identity_signals,
                    "livenessSignals": liveness_signals,
                }
            )

        # ── 5. CX (LLM, non-fatal) ────────────────────────────────────────────
        cx_out: Optional[dict[str, Any]]
        try:
            cx_out = self.cx_scorer.score(
                {
                    "sessionId": session_id,
                    "transcript": pass_["transcript"],
                    "trackChallengeId": track_challenge_id,
                }
            )
        except Exception as err:  # noqa: BLE001
            # CX is non-fatal — interview score still ships if CX fails.
            logger.warning(
                "[BrainScoringPipeline] CX scoring failed, continuing without CX block %s",
                {"sessionId": session_id, "error": str(err)},
            )
            cx_out = None
        if cx_out is not None and js_truthy(cx_out.get("cx")):
            pass_["report"]["candidateExperience"] = cx_out["cx"]

        # ── 6. Apply deterministic verdict backstops on the merged report ─────────
        counter_out = apply_counter_rules(pass_["report"], {"verdictSource": pass_["verdictSource"]})
        if isinstance(counter_out, tuple):
            final_report, counter_result = counter_out
        else:
            final_report, counter_result = counter_out["report"], counter_out["result"]

        applied_rules = [
            *counter_result["appliedRules"],
            *pass_["appliedRules"],
            *[
                {"rule": f"trackA.{r['rule']}", "effect": r["effect"]}
                for r in (identity_result.get("appliedRules") or [])
            ],
            *[
                {"rule": f"trackC.{r['rule']}", "effect": r["effect"]}
                for r in (liveness_result.get("appliedRules") or [])
            ],
        ]

        # ── 6b. M5 v4 fraud stack (tiered path, when switched on) ─────────────────
        #        Tier 4 settles here (it ran alongside the tiers); R13 / R14 go
        #        over the backstopped report; the v2.9 scorecard is written last,
        #        over the exact blob about to be persisted. Non-fatal throughout.
        fraud_state = pass_.get("fraudStack")
        fraud = (
            self._finish_fraud_stack(
                {
                    "session": session,
                    "state": fraud_state,
                    "report": final_report,
                    "appliedRules": applied_rules,
                    "reportExtras": pass_["reportExtras"],
                    "deferScorecard": defer_scorecard,
                }
            )
            if fraud_state
            else None
        )

        # ── 7. Persist ────────────────────────────────────────────────────────────
        self._persist_track_scores(session_id, final_report)
        self._persist_final_report(
            session_id,
            final_report,
            [*applied_rules, *(fraud["appliedRules"] if fraud else [])],
            {**pass_["reportExtras"], **(fraud["extras"] if fraud else {})},
        )
        self._persist_risk_flags(session_id, final_report)
        self._persist_routing(session, final_report)

        self.mp.track(
            "buddy_brain_scored",
            session_id,
            {
                "routing": final_report.get("routingDecision"),
                "verdict": final_report.get("finalVerdict"),
                "fraud_signal_count": len(final_report.get("fraudSignalsFound") or []),
                "counter_rules_fired": len(counter_result["appliedRules"]),
                "m5_input_tokens": pass_["inputTokens"],
                "m5_output_tokens": pass_["outputTokens"],
                "m5_repaired": pass_["repaired"],
                "identity_score": identity_result.get("score"),
                "liveness_score": liveness_result.get("score"),
                # `cxOut?.cx.candidateExperienceScore ?? null`
                "cx_score": _nn((cx_out["cx"] or {}).get("candidateExperienceScore"))
                if cx_out is not None
                else None,
                "prompt_version": prompt_version,
                "scorer_prompt_version": scorer_prompt_version,
                **pass_["telemetry"],
                **(fraud["telemetry"] if fraud else {}),
            },
        )

    def _finish_fraud_stack(self, args: dict[str, Any]) -> dict[str, Any]:
        """The second half of the M5 v4 fraud stack, after the counter rules:

          1. Tier 4 settles (started in `_run_tiered_m5`; None = unavailable).
          2. R13 / R14 (`apply_fraud_stack_verdict_rules`) over the backstopped
             verdict — the only place the fraud stack can move it, and only up.
             A changed verdict rewrites `routingDecision` and prepends its
             business-language reason, so `_persist_routing` carries it onto the
             session row.
          3. The v2.9 scorecard, over the exact report blob that is about to be
             persisted (so its `finalVerdict` already carries R13 / R14) plus the
             paired transcript and evidence index, minus the v6.x summariser's
             blocks. Skipped for INCOMPLETE (the scorecard has no such result).
             Failure costs the scorecard only — and, with v6.x skipped, marks the
             report `narrativeStatus: pending_rescore`.

        Everything is returned, not persisted: `run()` folds the rules, the
        extras (`tier4`, `tier4Detail`, `locationV2`, `scorecard`) and the
        telemetry into its single persist.

        `args`: `{session, state, report, appliedRules, reportExtras}`; returns
        `{appliedRules, extras, telemetry}`.
        """
        session = args["session"]
        state: dict[str, Any] = args["state"]
        report: dict[str, Any] = args["report"]
        session_id = session.id
        track_challenge_id = session.track_challenge_id
        gates = state["gates"]
        applied_rules: list[dict[str, str]] = []
        extras: dict[str, Any] = {}
        telemetry: dict[str, Any] = {
            "fraud_stack_enabled": True,
            "fraud_stack_verdict_before": report.get("finalVerdict"),
        }

        # 1. Tier 4
        handle = state.get("handle")
        tier4 = handle["tier4"].result() if handle else None
        tier4_block = compact_tier4_for_m5(tier4) if tier4 else None
        tier4_gates = gates["tier4"]
        tier4_expected = (
            _field(tier4_gates, "identity") is not None
            or _field(tier4_gates, "curtain") is not None
            or _field(tier4_gates, "video") is not None
        )
        if tier4_expected and not tier4 and not state.get("shortCircuit"):
            applied_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["tier4Unavailable"],
                    "effect": "Tier 4 run failed; no media verdict (falls through to the tiered verdict)",
                }
            )
        if tier4 and tier4_block:
            extras["tier4"] = tier4_block
            extras["tier4Detail"] = tier4
            pipelines = tier4["pipelines"]
            telemetry["tier4_overall"] = tier4.get("overallVerdict")
            telemetry["tier4_identity"] = pipelines["identity"].get("finalVerdict")
            telemetry["tier4_curtain"] = pipelines["curtain"].get("finalVerdict")
            telemetry["tier4_video"] = pipelines["video"].get("finalVerdict")
            telemetry["tier4_audio"] = pipelines["audio"].get("finalVerdict")
            telemetry["tier4_latency_ms"] = tier4.get("latencyMs")
        location_v2 = state.get("locationV2")
        if location_v2:
            extras["locationV2"] = location_v2["block"]
            telemetry["location_v2_problem"] = _nn(location_v2["block"].get("problem"), "CLEAN")

        # 2. R13 / R14
        decision = apply_fraud_stack_verdict_rules(
            {
                "verdict": report.get("finalVerdict"),
                "tier4": tier4_block,
                "locationV2": location_v2["block"] if location_v2 else None,
            }
        )
        applied_rules.extend(decision["appliedRules"])
        if decision["verdict"] != report.get("finalVerdict"):
            logger.warning(
                "[BrainScoringPipeline] M5 v4 fraud stack changed the verdict %s",
                {
                    "sessionId": session_id,
                    "from": report.get("finalVerdict"),
                    "to": decision["verdict"],
                    "routing": decision["routing"],
                    "rules": [r["rule"] for r in decision["appliedRules"]],
                },
            )
            report["finalVerdict"] = decision["verdict"]
            report["routingDecision"] = decision["routing"]
        if len(decision["reasonBullets"]) > 0:
            report["finalVerdictReasonBullets"] = [
                *decision["reasonBullets"],
                *report["finalVerdictReasonBullets"],
            ]
        telemetry["fraud_stack_verdict_after"] = report.get("finalVerdict")

        # 3. Scorecard
        scorecard_gate = gates.get("scorecard")
        if not scorecard_gate:
            return {"appliedRules": applied_rules, "extras": extras, "telemetry": telemetry}
        if report.get("finalVerdict") == "INCOMPLETE":
            # `run.py:_build_incomplete_scorecard`: no LLM, no media — a minimal
            # card in the scorecard's own shape so the reviewer UI needs no case.
            extras["scorecard"] = build_incomplete_scorecard(
                {
                    "sessionId": session_id,
                    "userId": session.user_id,
                    "candidateName": state.get("candidateName"),
                    "roleTitle": session.role_applied,
                    "reason": state.get("incompleteReason"),
                    "schemaVersion": _field(scorecard_gate, "version"),
                    "promptId": _field(scorecard_gate, "promptId"),
                }
            )
            applied_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["incompleteScorecard"],
                    "effect": "verdict INCOMPLETE — deterministic incomplete scorecard written; "
                    "the v2.9 summariser was not called",
                }
            )
            telemetry["scorecard_skipped"] = True
            telemetry["scorecard_result"] = "INCOMPLETE"
            return {"appliedRules": applied_rules, "extras": extras, "telemetry": telemetry}
        if args.get("deferScorecard") and _field(scorecard_gate, "promptId"):
            extras["narrativeStatus"] = NARRATIVE_GENERATING
            extras["pendingScorecard"] = {
                "revision": str(uuid.uuid4()),
                "promptId": _field(scorecard_gate, "promptId"),
            }
            telemetry["narrative_status"] = NARRATIVE_GENERATING
            return {"appliedRules": applied_rules, "extras": extras, "telemetry": telemetry}
        # v2.9 works from the structured report alone; the brain's backtest
        # samples carried the v6.x blocks only as leftovers of a side-by-side
        # run (brain team, Nov 12 2026).
        transcript_pairs = state.get("transcriptPairs") or []
        scorecard_input: dict[str, Any] = {
            **without_keys(
                compose_final_report_blob(
                    report,
                    [*args["appliedRules"], *applied_rules],
                    {**args["reportExtras"], **extras},
                ),
                SCORECARD_INPUT_OMITTED_KEYS,
            ),
            "transcript": transcript_pairs,
            "evidenceIndex": build_evidence_index(transcript_pairs),
        }
        try:
            out = self.fraud_stack.write_scorecard(
                {
                    "sessionId": session_id,
                    "input": scorecard_input,
                    "lockedVerdict": report.get("finalVerdict"),
                    "trackChallengeId": track_challenge_id,
                },
                scorecard_gate,
            )
            extras["scorecard"] = out["scorecard"]
            # Curtain v2's "could not verify" labels, surfaced deterministically
            # (`run.py:_append_curtain_soft_note`) — never a verdict change.
            soft_note = append_curtain_soft_note(out["scorecard"], tier4_block)
            if soft_note:
                applied_rules.append(
                    {
                        "rule": FRAUD_STACK_RULE_IDS["curtainSoftNote"],
                        "effect": f"background analysis {soft_note}: info-level reviewer note "
                        "added to the scorecard",
                    }
                )
            # The scorecard is the only summariser: its prose is projected onto
            # the report's dimension rows, reason and narrative so the existing
            # reviewer surfaces stay populated.
            projection = project_scorecard(out["scorecard"])
            touched = apply_scorecard_projection(report, projection, decision["reasonBullets"])
            extras["summaryNarrative"] = projection["narrative"]
            applied_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["scorecardProjected"],
                    "effect": f"scorecard prose projected onto {len(touched)} dimension row(s) "
                    "and the recommendation reason",
                }
            )
            snapped = out.get("verdictFieldsSnapped") or []
            if len(snapped) > 0:
                applied_rules.append(
                    {
                        "rule": FRAUD_STACK_RULE_IDS["scorecardVerdictSnapped"],
                        "effect": f"scorecard said {_nn(out.get('modelVerdict'), '?')}; snapped "
                        f"{', '.join(snapped)} to {report.get('finalVerdict')}",
                    }
                )
            telemetry["scorecard_result"] = report.get("finalVerdict")
            telemetry["scorecard_model_verdict"] = out.get("modelVerdict")
            telemetry["scorecard_snapped"] = len(snapped) > 0
            telemetry["scorecard_latency_ms"] = out.get("latencyMs")
            telemetry["scorecard_input_tokens"] = out.get("inputTokens")
            telemetry["scorecard_output_tokens"] = out.get("outputTokens")
        except Exception as err:  # noqa: BLE001
            logger.error(
                "[BrainScoringPipeline] M5 v4 scorecard failed; verdict already persisted without it %s",
                {"sessionId": session_id},
                exc_info=err,
            )
            applied_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["scorecardFailed"],
                    "effect": f"scorecard (m5_scorer_summary) failed ({_err_message(err)}); "
                    "no scorecard for this run",
                }
            )
            telemetry["scorecard_failed"] = True
            # No other summariser exists, so the report carries only the
            # claim-derived fallback prose. Mark it for a rescore (brain team,
            # Nov 12 2026 — option A: no v6.1 fallback).
            extras["narrativeStatus"] = NARRATIVE_PENDING_RESCORE
            telemetry["narrative_status"] = NARRATIVE_PENDING_RESCORE
        return {"appliedRules": applied_rules, "extras": extras, "telemetry": telemetry}

    def finish_deferred_scorecard(self, session_id: str, revision: str) -> None:
        with db_session() as db:
            row = db.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)).first()
            session = db.get(BuddyInterviewSession, session_id)
            if row is None or session is None:
                return
            report = dict(row.report)
            pending = report.get("pendingScorecard") or {}
            if report.get("narrativeStatus") != NARRATIVE_GENERATING or pending.get("revision") != revision:
                return
            track_challenge_id = session.track_challenge_id
            prompt = db.get(BuddyBrainPrompt, pending.get("promptId"))
            model = db.get(BuddyAiModel, prompt.model_id) if prompt and prompt.model_id else None
            resolved = SystemPromptConfig(prompt.content, model.model_name if model else None, prompt.id, prompt.version) if prompt else None

        pairs = _scorecard_transcript_pairs(self._load_turns(session_id))
        card = None
        report.pop("pendingScorecard", None)
        try:
            if resolved is None:
                raise RuntimeError("The scorecard prompt is no longer available.")
            result = self.fraud_stack.write_scorecard(
                {
                    "sessionId": session_id,
                    "trackChallengeId": track_challenge_id,
                    "lockedVerdict": report["finalVerdict"],
                    "input": {
                        **without_keys(report, (*SCORECARD_INPUT_OMITTED_KEYS, "narrativeStatus")),
                        "transcript": pairs,
                        "evidenceIndex": build_evidence_index(pairs),
                    },
                },
                resolved,
            )
            card = result["scorecard"]
            append_curtain_soft_note(card, report.get("tier4"))
            report["scorecard"] = card
            report.pop("narrativeStatus", None)
            logger.info("[BrainScoringPipeline] deferred scorecard ready session=%s latencyMs=%s",
                        session_id, result.get("latencyMs"))
        except Exception:
            report["narrativeStatus"] = NARRATIVE_PENDING_RESCORE
            card = None
            logger.exception("[BrainScoringPipeline] deferred scorecard failed session=%s", session_id)

        with db_session() as db:
            applied = db.execute(update(BuddyFinalReport).where(
                BuddyFinalReport.session_id == session_id,
                BuddyFinalReport.report["pendingScorecard"]["revision"].as_string() == revision,
            ).values(report=_db_safe(report)).execution_options(synchronize_session=False))
            if applied.rowcount == 1 and card is not None:
                summary = db.scalars(select(BuddyInterviewSummary).where(
                    BuddyInterviewSummary.session_id == session_id,
                )).first()
                if summary is not None:
                    summary.summary_data = {**summary.summary_data, "scorecard": _db_safe(card)}

    # ---------------------------------------------------------------------------
    # M5 paths
    # ---------------------------------------------------------------------------

    def _run_single_call_m5(self, args: dict[str, Any]) -> M5Pass:
        """SC-3.0 — the single-call M5. Unchanged from the pre-tiered pipeline; it
        is what every challenge without an active `m5_scorer_lightweight` row
        still runs."""
        session = args["session"]
        session_id = session.id
        transcript = self._build_transcript(session_id)

        # M5 v1 evidence inputs. All three are best-effort: every one of them
        # degrades to empty on legacy sessions, and the prompt's own rule is that
        # absence of data is never evidence of fraud.
        per_turn_evidence_log = self._build_per_turn_evidence_log(session_id)
        rationale = self._build_plan_rationale(session_id)
        location_signals = self._build_location_signals(
            session, args["claims"], self._build_opening_answer(session_id)
        )

        scorer_out = self.scorer.score(
            {
                "sessionId": session_id,
                "claims": args["claims"],
                "transcript": transcript,
                # Always empty since the standalone `contradiction_detector` pass was
                # removed (2026-09-21). The SC-3.0 prompt still declares the field, so
                # it is sent rather than dropped — the prompt reads "(none)" and falls
                # back to its own résumé cross-check, which is what SC-4.0 does anyway.
                "contradictions": [],
                "identityIntegrityScore": args["identityResult"],
                "livenessIntegrityScore": args["livenessResult"],
                "identitySignals": args["identitySignals"],
                "livenessSignals": args["livenessSignals"],
                "perTurnEvidenceLog": per_turn_evidence_log,
                "rationale": rationale,
                "locationSignals": location_signals,
                "jobDescription": args["jobDescription"],
                # Challenge-scoped, active/latest m5_scorer prompt + model at runtime.
                "trackChallengeId": session.track_challenge_id,
            }
        )

        return {
            "report": compose_score_report(
                {
                    "m5": scorer_out["m5"],
                    "identity": args["identityResult"],
                    "liveness": args["livenessResult"],
                    "candidateExperience": None,
                }
            ),
            "verdictSource": "labels",
            "transcript": transcript,
            "appliedRules": [],
            "reportExtras": {},
            "inputTokens": scorer_out["inputTokens"],
            "outputTokens": scorer_out["outputTokens"],
            "repaired": scorer_out["repaired"],
            "telemetry": {"m5_path": M5_PATH["single"]},
        }

    def _run_tiered_m5(self, args: dict[str, Any]) -> M5Pass:
        """SC-5.0 — the M5 v3 tiered scorer. Port of the brain team's
        `pipeline.score_session` + `summarise_session`, with this codebase's
        persistence and backstops around it.

          Tier 1  `pre_llm_aggregate` over the deterministic identity / liveness
                  scores, the candidate-turn count and the browser-event counts.
          Tier 2  `M5LightweightScorer` over the five location signals, the
                  opening turns, Buddy's closing turns and the candidate-turn
                  count: location mismatch, explicit quitting and — since Oct 20
                  — whether the interview reached a natural close (INCOMPLETE).
                  NON-fatal: a failure is an ERROR tier, which can never win.
          Tier 3  `M5ClaimScorer` with the v4.5 inputs, then `aggregate_tiered`
                  (the D/HL/LL rule table) over its output. FATAL on failure,
                  exactly as call 1 is on the SC-4.0 path and as the SC-3.0 call
                  always was: with no claim assessments there is no evidence to
                  score the interview from, and marking the session FAILED (the
                  job retries twice; BrainLlmClient retries and falls over to the
                  other provider underneath) is visible. Brain team, Oct 20:
                  "keep yours (fail-closed, session FAILED, retry). Don't ship a
                  REAL verdict when the main scorer errored."
          final   `combine_tiers` — max severity, INCOMPLETE > FAKE > UNCERTAIN >
                  REAL; CLEAN / ERROR never win.
          call 2  the M5 v2.x scorecard (`FraudStackPipeline.write_scorecard`),
                  run by `run()` after the counter rules over the report in its
                  persisted shape. NON-fatal: the verdict, routing and every
                  card label are already computed, so a failure costs prose only.

        What is locked in code before call 2 runs, and never read back off it:
        the verdict and routing, all five conversation-dimension labels (the
        summariser's own rollup table, `derive_tiered_dimensions`), the derived
        communication clarity, and the label / status / score of the location
        and session-assist blocks.
        """
        session = args["session"]
        claims = args["claims"]
        session_id = session.id
        track_challenge_id = session.track_challenge_id
        inputs = self._build_claim_aggregate_inputs(session_id)

        # ── M5 v4 fraud stack gates ───────────────────────────────────────────
        # Resolved up front (cheap prompt-row lookups) so a misconfigured
        # challenge fails before any LLM call; the layers themselves start after
        # the INCOMPLETE gates below, in parallel with Tier 3. Gated per
        # challenge by prompt rows; nothing runs when none is active.
        fraud_stack_gates = self.fraud_stack.resolve_gates(track_challenge_id)
        logger.info(
            "[BrainScoringPipeline] M5 v4 fraud stack gates resolved %s",
            {
                "sessionId": session_id,
                "trackChallengeId": track_challenge_id,
                "enabled": fraud_stack_gates["enabled"],
                "tier4Identity": _field(fraud_stack_gates["tier4"], "identity") is not None,
                "tier4Curtain": _field(fraud_stack_gates["tier4"], "curtain") is not None,
                "tier4Video": _field(fraud_stack_gates["tier4"], "video") is not None,
                "locationExtractor": fraud_stack_gates.get("locationExtractor") is not None,
                "scorecard": fraud_stack_gates.get("scorecard") is not None,
            },
        )

        # ── Deterministic inputs shared by the tiers ──────────────────────────
        behavioral = build_behavioral_signals(self._load_behavioral_counts(session))
        browser_metadata = session.browser_metadata or {}
        location_signals = build_tiered_location_signals(
            {
                "parsedResume": self._load_parsed_resume(session),
                "resumeCurrentLocation": (claims.get("identity") or {}).get("currentLocation"),
                "consentIpLocation": session.consent_ip_location,
                "browserTimezone": browser_metadata.get("browserTimezone")
                if isinstance(browser_metadata, dict)
                else None,
            }
        )
        identity_score = args["identityResult"]["score"]
        liveness_score = args["livenessResult"]["score"]
        identity_signals = args["identitySignals"]
        liveness_signals = args["livenessSignals"]
        # UAT fix #1 — what actually drove the liveness score, for the
        # summariser. Read off the same signals the scorers scored, so the
        # narrative and the number cannot disagree. "Failed AV checks" are the
        # liveness samples in which no face was detected, i.e. the complement of
        # the identity scorer's face-visible ratio.
        av_failure_count = max(
            0,
            identity_signals["numChecks"]
            - js_round(identity_signals["faceVisibleRatio"] * identity_signals["numChecks"]),
        )
        trigger_reason = liveness_trigger_reason(
            {
                "slowResponseFraction7s": liveness_signals["slowResponseFraction7s"],
                "numTurns": liveness_signals["numTurns"],
                "tabSwitchCount": behavioral["tabSwitchCount"],
                "fullscreenExitCount": behavioral["fullscreenExitCount"],
                "externalScreenCount": behavioral["externalScreenCount"],
                "avFailureCount": av_failure_count,
                "multipleFacesSeen": liveness_signals["multipleFacesInstances"] > 0,
                "virtualBackgroundActive": liveness_signals["virtualBackgroundInstances"] > 0,
            }
        )

        # ── Tier 1 ────────────────────────────────────────────────────────────
        t1_fire = pre_llm_aggregate(
            {
                "identityScore": identity_score,
                "livenessScore": liveness_score,
                "candidateTurnCount": inputs["candidateTurnCount"],
                "behavioral": behavioral,
            }
        )
        if t1_fire:
            tier1: dict[str, Any] = {"tier": "tier1", **t1_fire, "latencyMs": 0}
        else:
            tier1 = {
                "tier": "tier1",
                "verdict": "CLEAN",
                "trigger": "no deterministic concern",
                "rule": None,
                "latencyMs": 0,
            }

        # ── INCOMPLETE short-circuit, gate 1 (brain, Nov 11 2026) ─────────────
        # Tier 1's D1 (≤ 6 candidate turns) is terminal in the severity order:
        # nothing Tier 2, Tier 3, Tier 4, Location v2 or a summariser could add
        # would change it, so none of them runs (`docs/INCOMPLETE_SHORT_CIRCUIT.md`).
        short_circuit: Optional[str] = "tier1" if tier1["verdict"] == "INCOMPLETE" else None
        if short_circuit:
            logger.info(
                "[BrainScoringPipeline] Tier 1 INCOMPLETE — skipping Tier 2/3, Tier 4, "
                "Location v2 and the summariser %s",
                {"sessionId": session_id, "tier1Rule": tier1["rule"]},
            )

        # ── Tier 2 (non-fatal) ────────────────────────────────────────────────
        tier2_out: Optional[dict[str, Any]] = None
        tier2: dict[str, Any]
        if short_circuit:
            tier2 = skipped_tier("tier2", "Tier 1 INCOMPLETE")
        else:
            try:
                tier2_out = self.lightweight_scorer.score(
                    {
                        "sessionId": session_id,
                        "locationSignals": location_signals,
                        "openingTurns": inputs["openingTurns"],
                        "closingTurns": inputs["closingTurns"],
                        "candidateTurnCount": inputs["candidateTurnCount"],
                        "trackChallengeId": track_challenge_id,
                    }
                )
                t2 = tier2_out["output"]
                tier2 = {
                    "tier": "tier2",
                    "verdict": t2["verdict"],
                    "trigger": js_slice(t2["reasoning"], 0, 200),
                    "rule": f"completion:{t2['interviewCompletion']}" if t2.get("interviewCompletion") else None,
                    "latencyMs": tier2_out["latencyMs"],
                }
            except Exception as err:  # noqa: BLE001
                logger.error(
                    "[BrainScoringPipeline] M5 tier 2 failed; recorded as an ERROR tier (never wins) %s",
                    {"sessionId": session_id},
                    exc_info=err,
                )
                tier2 = {
                    "tier": "tier2",
                    "verdict": "ERROR",
                    "trigger": f"tier2_error: {js_slice(_err_message(err), 0, 100)}",
                    "rule": None,
                    "latencyMs": 0,
                }

        # ── INCOMPLETE short-circuit, gate 2 ──────────────────────────────────
        # Tier 2's completion check (cut off / abandoned / technical failure) is
        # terminal the same way.
        if not short_circuit and tier2["verdict"] == "INCOMPLETE":
            short_circuit = "tier2"
            logger.info(
                "[BrainScoringPipeline] Tier 2 INCOMPLETE — skipping Tier 3, Tier 4, "
                "Location v2 and the summariser %s",
                {"sessionId": session_id, "tier2Rule": tier2["rule"]},
            )

        # ── M5 v4 fraud stack ─────────────────────────────────────────────────
        # Started now so Tier 4's media work and the Location v2 extractor run
        # alongside Tier 3 instead of after it. Nothing is awaited until needed:
        # Location v2 before the tiers are combined (it changes the location
        # input), Tier 4 and the scorecard in `run()` after the counter rules.
        fraud_stack_handle: Optional[dict[str, Any]] = (
            self.fraud_stack.start(
                {
                    "session": session,
                    "gates": fraud_stack_gates,
                    "transcriptPairs": inputs["transcriptPairs"],
                }
            )
            if not short_circuit and fraud_stack_gates["enabled"]
            else None
        )

        # ── Location v2 supersedes the legacy location judgement ──────────────
        # Settles here (the extractor ran alongside Tier 2). When it ran, it
        # replaces (a) a location-only Tier 2 UNCERTAIN and (b) the LL1 input to
        # Tier 3's rule table — the M5 v2.9 prompt's R14: "use ITS classification
        # instead of the legacy resume-vs-phone country mismatch rule". When it
        # did not run, or failed, both stay exactly as before.
        location_v2: Optional[dict[str, Any]] = (
            fraud_stack_handle["locationV2"].result() if fraud_stack_handle else None
        )
        fraud_stack_rules: list[dict[str, str]] = []
        if fraud_stack_handle and fraud_stack_gates.get("locationExtractor") and not location_v2:
            fraud_stack_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["locationV2Unavailable"],
                    "effect": "Location v2 unavailable (extractor failed); legacy location judgement kept",
                }
            )
        if location_v2 and tier2_out and tier2_is_location_only(tier2_out["output"]):
            override = location_v2_tier_override(location_v2["block"])
            fraud_stack_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["locationV2SupersedesTier2"],
                    "effect": f"tier2 {tier2['verdict']} (location-only) → {override['verdict']}: "
                    f"{override['trigger']}",
                }
            )
            tier2 = {
                **tier2,
                "verdict": override["verdict"],
                "rule": override["rule"],
                "trigger": override["trigger"],
            }

        # ── Tier 3 ────────────────────────────────────────────────────────────
        # No claim thread = no substantive stage was ever evaluated. Tier 1's D1
        # normally catches this first (≤ 6 candidate turns → INCOMPLETE); if the
        # transcript is longer but nothing was evaluated, the SC-4.0 no-evidence
        # rule applies: UNCERTAIN, a human decides. Call 1 is skipped — there is
        # nothing to send.
        scorer_out: Optional[dict[str, Any]] = None
        tier3: dict[str, Any]
        aggregate_result: Optional[dict[str, Any]] = None
        if short_circuit:
            tier3 = skipped_tier(
                "tier3", f"{'Tier 1' if short_circuit == 'tier1' else 'Tier 2'} INCOMPLETE"
            )
        elif len(inputs["claimThreads"]) == 0:
            logger.warning(
                "[BrainScoringPipeline] no evaluated claim threads; skipping M5 tier 3 call %s",
                {"sessionId": session_id, "candidateTurnCount": inputs["candidateTurnCount"]},
            )
            tier3 = {
                "tier": "tier3",
                "verdict": "UNCERTAIN",
                "trigger": "no_evidence: no evaluated claim threads (no substantive stage was probed)",
                "rule": "noEvidence",
                "latencyMs": 0,
            }
        else:
            scorer_out = self.claim_scorer.score(
                {
                    "sessionId": session_id,
                    "userId": str(_nn(session.user_id, "")),
                    "roleApplied": _nn(session.role_applied, ""),
                    "rationale": inputs["rationale"],
                    "jobDescription": args["jobDescription"],
                    "resumeData": claims if has_resume_substance(claims) else None,
                    "claimThreads": inputs["claimThreads"],
                    "trackChallengeId": track_challenge_id,
                    "locationSignals": location_signals,
                    "openingTurns": inputs["openingTurns"],
                    "maxTokens": TIERED_CALL1_MAX_TOKENS,
                }
            )
            aggregate_result = aggregate_tiered(
                {
                    "facts": scorer_out["output"],
                    "depthByStage": inputs["depthByStage"],
                    "identityScore": identity_score,
                    "livenessScore": liveness_score,
                    "behavioral": behavioral,
                    "locationSignals": location_signals,
                    "locationOverride": location_v2_aggregate_override(location_v2["block"])
                    if location_v2
                    else None,
                }
            )
            if location_v2:
                call1_mismatch = bool(
                    (scorer_out["output"].get("locationAssessment") or {}).get("locationMismatch")
                )
                fraud_stack_rules.append(
                    {
                        "rule": FRAUD_STACK_RULE_IDS["locationV2SupersedesLL1"],
                        "effect": f"LL1 input ← Location v2 {_nn(location_v2['block'].get('problem'), 'CLEAN')} "
                        f"(call 1 locationMismatch={'true' if call1_mismatch else 'false'})",
                    }
                )
            tier3 = {
                "tier": "tier3",
                "verdict": aggregate_result["verdict"],
                "trigger": aggregate_result["trigger"],
                "rule": aggregate_result["rule"],
                "latencyMs": scorer_out["latencyMs"],
            }

        # ── Combine ───────────────────────────────────────────────────────────
        claim_assessments = scorer_out["output"]["claimAssessments"] if scorer_out else []
        comm_clarity = _nn(
            aggregate_result.get("commClarity") if aggregate_result is not None else None
        )
        if comm_clarity is None:
            comm_clarity = derive_comm_clarity(claim_assessments)
        combined = combine_tiers([tier1, tier2, tier3])
        dimensions = derive_tiered_dimensions(claim_assessments, comm_clarity["assessment"])
        ar = aggregate_result or {}
        logger.info(
            "[BrainScoringPipeline] M5 tiered verdict computed %s",
            {
                "sessionId": session_id,
                "finalVerdict": combined["finalVerdict"],
                "routing": combined["routingDecision"],
                "finalTier": combined["finalTier"],
                "finalTrigger": combined["finalTrigger"],
                "tier1": tier1["verdict"],
                "tier2": tier2["verdict"],
                "tier3": tier3["verdict"],
                "rule3": tier3["rule"],
                "claimCount": len(claim_assessments),
                "nonAbuseConcerning": _nn(ar.get("nonAbuseConcerningCount"), 0),
                "abuseConcerning": _nn(ar.get("abuseConcerningCount"), 0),
                "sessionAssistCount": _nn(ar.get("sessionAssistCount"), 0),
                "locationMismatch": _nn(ar.get("locationMismatch"), False),
                "locationV2Problem": _nn(location_v2["block"].get("problem"), "CLEAN") if location_v2 else None,
                "commClarity": comm_clarity["assessment"],
                "locationSignals": location_signals,
            },
        )
        if len(dimensions["unmappedStageIds"]) > 0:
            logger.warning(
                "[BrainScoringPipeline] stage ids with no summariser group; rolled into roleCredibility %s",
                {"sessionId": session_id, "unmappedStageIds": dimensions["unmappedStageIds"]},
            )

        identity = resolve_integrity_dimension(args["identityResult"], None, "identity")
        liveness = resolve_integrity_dimension(args["livenessResult"], None, "liveness")
        facts = scorer_out["output"] if scorer_out else None
        location_facts = dict((facts or {}).get("locationAssessment") or {})
        location_v2_block = location_v2["block"] if location_v2 else None
        location_block = derive_location_block(
            location_facts, location_v2=location_v2_block,
        )
        if location_v2_block is not None:
            signals = dict(location_facts.get("canonicalSignals") or {})
            candidate_country = location_v2_block.get("candidateSaidCountry")
            signals.update(
                candidateStated=candidate_country if candidate_country != "BLANK" else None,
                device=location_v2_block.get("deviceCountry"),
                browserTzCountry=location_v2_block.get("browserTzCountryGuess"),
            )
            location_facts.update(
                canonicalSignals=signals,
                locationMismatch=location_block["label"] == "MISMATCH",
                narrative=location_v2_block.get("narrative"),
            )
        session_assist_block = derive_session_assist_block(
            _nn(
                (facts or {}).get("sessionAssistAssessment"),
                {"assessment": "no_signal", "patternOccurrences": 0},
            )
        )

        applied_rules: list[dict[str, str]] = []

        # ── Compose ───────────────────────────────────────────────────────────
        # Claim-derived prose: the scorecard, written by `run()` once the
        # counter rules have settled the verdict, projects its own prose over
        # these rows and this narrative when it succeeds.
        recommendation_reason = deterministic_tiered_reason(
            combined, tier3, aggregate_result, claim_assessments
        )
        narrative = claim_derived_narrative(claim_assessments, combined["finalVerdict"])
        # Every non-REAL verdict carries a non-empty key_concerns (for
        # INCOMPLETE: one sentence naming the incompleteness), so a reviewer
        # always sees why the session did not auto-pass.
        if len(narrative["keyConcerns"]) == 0 and combined["finalVerdict"] != "REAL":
            narrative["keyConcerns"] = [recommendation_reason]

        report = compose_tiered_report(
            {
                "combined": combined,
                "dimensions": dimensions,
                "primaryQuestionByDimension": inputs["primaryQuestionByDimension"],
                "identity": identity,
                "liveness": liveness,
                "recommendationReason": recommendation_reason,
            }
        )

        def tier_audit(t: dict[str, Any]) -> dict[str, Any]:
            return {
                "verdict": t["verdict"],
                "trigger": t["trigger"],
                "rule": t["rule"],
                "latencyMs": t["latencyMs"],
            }

        facts_d = facts or {}
        return {
            "report": report,
            # CounterRules keeps the verdict and re-applies the identity / liveness
            # backstop. On this path those rules already ran inside Tier 1 and
            # Tier 3 (D2 / D3 / D4), so the backstop is a no-op by construction —
            # `escalate` only ever raises routing rank, and an INCOMPLETE outranks
            # everything it could raise to.
            "verdictSource": "claimAggregate",
            "transcript": inputs["transcript"],
            "fraudStack": {
                "gates": fraud_stack_gates,
                "handle": fraud_stack_handle,
                "locationV2": location_v2,
                "transcriptPairs": inputs["transcriptPairs"],
                "shortCircuit": short_circuit,
                "candidateName": _nn(claims.get("candidateName"), ""),
                "incompleteReason": ((tier2_out or {}).get("output") or {}).get("reasoning")
                or ((facts_d.get("interviewCompletion") or {}).get("reasoning") if facts is not None else None)
                or (tier1["trigger"] if short_circuit else None),
            }
            if fraud_stack_gates["enabled"]
            else None,
            "appliedRules": [
                *applied_rules,
                *fraud_stack_rules,
                *(
                    [
                        {
                            "rule": FRAUD_STACK_RULE_IDS["incompleteShortCircuit"],
                            "effect": f"{short_circuit} INCOMPLETE: Tier "
                            f"{'2, 3' if short_circuit == 'tier1' else '3'}, Tier 4, Location v2 "
                            "and the scorecard skipped",
                        }
                    ]
                    if short_circuit
                    else []
                ),
                {
                    "rule": PIPELINE_RULE_IDS["tieredVerdict"],
                    "effect": f"{combined['finalVerdict']} from {combined['finalTier']} "
                    f"({combined['finalTrigger']})",
                },
            ],
            "reportExtras": {
                "claimAssessments": claim_assessments,
                "tiered": {
                    "finalVerdict": combined["finalVerdict"],
                    "routingDecision": combined["routingDecision"],
                    "finalTier": combined["finalTier"],
                    "finalTrigger": combined["finalTrigger"],
                    "tier1": tier_audit(tier1),
                    "tier2": {
                        **tier_audit(tier2),
                        "output": tier2_out["output"] if tier2_out else None,
                    },
                    "tier3": {
                        **tier_audit(tier3),
                        "nonAbuseConcerningCount": _nn(ar.get("nonAbuseConcerningCount"), 0),
                        "abuseConcerningCount": _nn(ar.get("abuseConcerningCount"), 0),
                        "countingConcernStageIds": _nn(ar.get("countingConcernStageIds"), []),
                        "discountedConcerns": _nn(ar.get("discountedConcerns"), []),
                        "sessionAssistCount": _nn(ar.get("sessionAssistCount"), 0),
                        "locationMismatch": _nn(ar.get("locationMismatch"), False),
                        "explicitAbandonment": _nn(ar.get("explicitAbandonment"), False),
                    },
                    "inputs": {
                        "locationSignals": location_signals,
                        "openingTurns": inputs["openingTurns"],
                        "closingTurns": inputs["closingTurns"],
                        "candidateTurnCount": inputs["candidateTurnCount"],
                        "behavioral": behavioral,
                        "livenessTriggerReason": trigger_reason,
                    },
                    "claimMeanScore": claim_mean_score(claim_assessments),
                    "unmappedStageIds": dimensions["unmappedStageIds"],
                    "shortCircuit": short_circuit,
                },
                "communicationClarity": {
                    "assessment": comm_clarity["assessment"],
                    "concerningCount": comm_clarity.get("concerningCount"),
                    "derivation": comm_clarity.get("derivation"),
                    "reasonBullets": (facts_d.get("communicationClarity") or {}).get("reasonBullets") or [],
                    "llmAssessment": (facts_d.get("communicationClarity") or {}).get("assessment")
                    if facts is not None
                    else None,
                },
                "jobFit": facts_d.get("jobFit") if facts is not None else None,
                "interviewCompletion": facts_d.get("interviewCompletion") if facts is not None else None,
                "sessionAssistAssessment": {**(facts_d.get("sessionAssistAssessment") or {}), **session_assist_block}
                if facts is not None
                else None,
                "locationAssessment": {**location_facts, **location_block}
                if facts is not None or location_v2_block is not None
                else None,
                "summaryNarrative": narrative,
            },
            "inputTokens": ((scorer_out or {}).get("inputTokens") or 0)
            + ((tier2_out or {}).get("inputTokens") or 0),
            "outputTokens": ((scorer_out or {}).get("outputTokens") or 0)
            + ((tier2_out or {}).get("outputTokens") or 0),
            "repaired": bool((scorer_out or {}).get("repaired")) or bool((tier2_out or {}).get("repaired")),
            "telemetry": {
                "m5_path": M5_PATH["tiered"],
                "m5_final_tier": combined["finalTier"],
                "m5_tier1_verdict": tier1["verdict"],
                "m5_tier1_rule": tier1["rule"],
                "m5_tier2_verdict": tier2["verdict"],
                "m5_tier3_verdict": tier3["verdict"],
                "m5_tier3_rule": tier3["rule"],
                "m5_claim_count": len(claim_assessments),
                "m5_counting_concerns": _nn(ar.get("nonAbuseConcerningCount"), 0),
                "m5_abuse_concerns": _nn(ar.get("abuseConcerningCount"), 0),
                "m5_session_assist_count": _nn(ar.get("sessionAssistCount"), 0),
                "m5_location_mismatch": _nn(ar.get("locationMismatch"), False),
                "m5_location_v2_problem": _nn(location_v2["block"].get("problem"), "CLEAN")
                if location_v2
                else None,
                "m5_comm_clarity": comm_clarity["assessment"],
                "m5_candidate_turn_count": inputs["candidateTurnCount"],
                "m5_short_circuit": short_circuit,
                "m5_tier2_failed": tier2["verdict"] == "ERROR",
                "m5_call1_latency_ms": (scorer_out or {}).get("latencyMs"),
                "m5_tier2_latency_ms": (tier2_out or {}).get("latencyMs"),
            },
        }

    # ---------------------------------------------------------------------------
    # Inputs
    # ---------------------------------------------------------------------------

    @staticmethod
    def _load_turns(session_id: str, role: Optional[str] = None, limit: Optional[int] = None) -> list[Any]:
        with db_session() as s:
            q = select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == session_id)
            if role is not None:
                q = q.where(BuddyInterviewTurn.role == role)
            q = q.order_by(BuddyInterviewTurn.sequence_num.asc())
            if limit is not None:
                q = q.limit(limit)
            return list(s.scalars(q).all())

    @staticmethod
    def _load_evaluations(session_id: str) -> list[Any]:
        """BuddyTurnEvaluationRepository.findBySession — ordered by created_at."""
        with db_session() as s:
            return list(
                s.scalars(
                    select(BuddyTurnEvaluation)
                    .where(BuddyTurnEvaluation.session_id == session_id)
                    .order_by(BuddyTurnEvaluation.created_at.asc())
                ).all()
            )

    @staticmethod
    def _load_plan(session_id: str) -> Optional[Any]:
        with db_session() as s:
            return s.scalars(
                select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id)
            ).first()

    @staticmethod
    def _find_summarised_description_by_job_id(job_id: int) -> Optional[str]:
        """Ms2JobDetailsRepository.findSummarisedDescriptionByJobId."""
        with db_session() as s:
            row = s.scalars(select(Ms2JobDetails).where(Ms2JobDetails.job_id == job_id)).first()
            # `row?.summarisedPublicDescription?.trim() || null`
            text = js_trim(row.summarised_public_description or "") if row is not None else ""
            return text or None

    def _build_claims(self, session: Any) -> dict[str, Any]:
        # Preferred path: structured brain claims dict on the snapshot row.
        if session.profile_snapshot_id:
            with db_session() as s:
                snapshot = s.get(BuddyProfileSnapshot, session.profile_snapshot_id)
            if snapshot is not None and js_truthy(snapshot.claims_json):
                try:
                    return ClaimsSchema.model_validate(snapshot.claims_json).model_dump(
                        mode="json", exclude_none=False
                    )
                except ValidationError as err:
                    logger.warning(
                        "[BrainScoringPipeline] claims_json on snapshot failed schema validation; "
                        "falling back to BuddyClaim rows %s",
                        {"sessionId": session.id, "issues": _validation_issues(err)},
                    )

        # Fallback: build a minimal claims dict from BuddyClaim rows + raw profile.
        # This is lossy compared to the M0 output but keeps brain Scorer alive
        # until ClaimExtractionService is upgraded to write claims_json.
        with db_session() as s:
            claims = list(s.scalars(select(BuddyClaim).where(BuddyClaim.session_id == session.id)).all())

        def cat(c: Any) -> Any:
            v = c.category
            return v.value if hasattr(v, "value") else v

        name = extract_candidate_name(claims)
        return {
            "candidateName": _nn(name, "Candidate"),
            "appliedRole": _nn(session.role_applied, "general"),
            "identity": {
                "name": _nn(name, "Candidate"),
                "currentLocation": None,
                "currentRoleStatus": None,
                "noticePeriod": None,
            },
            "education": [
                {
                    "institution": _nn(string_field(c.normalized, "institution_name", "institution"), "Unknown"),
                    "degree": string_field(c.normalized, "degree"),
                    "major": string_field(c.normalized, "major", "program"),
                    "startYear": number_field(c.normalized, "start_year"),
                    "endYear": number_field(c.normalized, "end_year"),
                    "importance": claim_importance(c.importance),
                }
                for c in claims
                if cat(c) == "education"
            ],
            "employment": [
                {
                    "company": string_field(c.normalized, "company_name", "company"),
                    "title": string_field(c.normalized, "title"),
                    "startDate": string_field(c.normalized, "start_date"),
                    "endDate": string_field(c.normalized, "end_date"),
                    "description": string_field(c.normalized, "description", "summary"),
                    "importance": claim_importance(c.importance),
                }
                for c in claims
                if cat(c) == "employment"
            ],
            "credentials": [
                {
                    "name": _nn(string_field(c.normalized, "name"), c.subtype),
                    "issuer": string_field(c.normalized, "issuer"),
                    "year": number_field(c.normalized, "year"),
                }
                for c in claims
                if cat(c) == "credential"
            ],
            "timelineFlags": [],
        }

    def _build_transcript(self, session_id: str) -> str:
        return _plain_transcript(self._load_turns(session_id))

    def _build_per_turn_evidence_log(self, session_id: str) -> list[dict[str, Any]]:
        """Build the M5 v1 `perTurnEvidenceLog` (prompt input #5).

        One entry per SUBSTANTIVE candidate turn — a turn is substantive exactly
        when M4 evaluated it, which is already the orchestrator's own definition
        (opening / closing / liveness stages are never evaluated). Each entry pairs
        the answer with the interviewer turn immediately preceding it and with the
        M1 stage metadata that generated the question.

        Returns `[]` when no evaluations exist (legacy or scaffold-only sessions);
        the prompt treats a missing log as a data-availability issue, not a signal.
        """
        turns = self._load_turns(session_id)
        evaluations = self._load_evaluations(session_id)
        plan = self._load_plan(session_id)

        eval_by_turn_id = {e.turn_id: e for e in evaluations}
        stages = index_plan_stages(plan.plan_json if plan is not None else None)

        entries: list[dict[str, Any]] = []
        for i, turn in enumerate(turns):
            if _role(turn) != TurnRole.CANDIDATE.value:
                continue
            evaluation = eval_by_turn_id.get(turn.id)
            if evaluation is None:
                continue

            stage = stages.get(evaluation.stage_id) or {}
            # `evaluation.branchFired ?? null` — '' stays '' (and reads as primary).
            branch_key = evaluation.branch_fired
            # On a branch turn the sufficiency bar belongs to the branch, not the
            # stage — the Aug-2026 M1 shape carries the pair on each branch object.
            # Fall back to the stage's pair when the branch omits it.
            branch = read_branch(stage, branch_key) if branch_key else None

            entries.append(
                {
                    "turn": len(entries) + 1,
                    "stageId": evaluation.stage_id or "",
                    "stageLabel": read_string(stage, "stageLabel"),
                    "turnType": "branch" if branch_key else "primary",
                    "branchKey": branch_key,
                    "targetClaim": read_string(stage, "targetClaim"),
                    "question": preceding_interviewer_question(turns, i),
                    "evidenceObjective": read_string(branch, "evidenceObjective")
                    or read_string(stage, "evidenceObjective"),
                    "minimumSufficientEvidence": read_string(branch, "minimumSufficientEvidence")
                    or read_string(stage, "minimumSufficientEvidence"),
                    "answer": js_trim(_nn(turn.content_text, "")),
                    # The M6 specificity gate does not exist on this line — the gate
                    # and its `gate_state` column ship with the M6 work — so the
                    # coarse verdict is always inferred from M4 rather than read off
                    # the evaluation row. The prompt leans on m6State for the
                    # balanced-rationale citations, so never send ''.
                    "m6State": infer_gate_state(evaluation.classification),
                    # Already camelCase in this codebase (BrainClassification), so no
                    # snake_case mapping is needed. Pre-brain sessions carry the legacy
                    # 5-class strings and are passed through as-is per the brain team.
                    "m4Classification": evaluation.classification or "",
                }
            )
        return entries

    def _build_plan_rationale(self, session_id: str) -> str:
        """Prompt input #6 — M1's prose explanation of which claims it
        prioritised. `''` when the plan predates the field or generation fell
        back to scaffold."""
        plan = self._load_plan(session_id)
        plan_json = plan.plan_json if plan is not None else None
        raw = plan_json.get("rationale") if isinstance(plan_json, dict) else None
        return raw if isinstance(raw, str) else ""

    def _build_location_signals(
        self, session: Any, claims: dict[str, Any], opening_answer: Optional[str]
    ) -> dict[str, Any]:
        """Prompt input #7 — every location source we actually hold.

        `browserGeolocation` carries the ISO-3166 alpha-2 COUNTRY CODE only,
        derived from the consent-time IP. The name is a deliberate compromise: the
        brain team asked for "whatever location we have" under that key, and
        VE-5061 ruled out the browser geolocation API outright because it prompts
        the candidate for permission mid-interview. It is therefore ONE source,
        not two — we do not also populate an `ipLocation` key, which would let the
        prompt read a single reading as two agreeing sources.

        City and region are stripped on purpose: geoip is only trustworthy at
        country level, and a wrong city would read to the prompt as a mismatch the
        candidate cannot rebut. The full string stays on the session row for the
        VE-5061 compliance record. Résumé and opening-answer text keep their city
        detail — those are candidate-declared, so comparing them to each other is
        unaffected by dataset accuracy.

        `phoneCountryCode` is deferred past v1 and intentionally never set here.
        """
        return {
            "resumeLocation": (claims.get("identity") or {}).get("currentLocation"),
            "openingAnswer": opening_answer,
            "browserGeolocation": country_code_from_location(session.consent_ip_location),
        }

    def _build_opening_answer(self, session_id: str) -> Optional[str]:
        """The candidate's raw opening-turn answer, for the location cross-check.
        Buddy's opening stage asks where the candidate is based, so this is the
        first candidate turn in sequence order."""
        turns = self._load_turns(session_id, role=TurnRole.CANDIDATE.value, limit=1)
        # `turns[0]?.contentText?.trim()`
        text = js_trim(turns[0].content_text) if turns and turns[0].content_text is not None else None
        return text if text else None

    def _build_claim_aggregate_inputs(self, session_id: str) -> ClaimAggregateInputs:
        """Every input the SC-4.0 two-call flow needs, off ONE read of the turns,
        the turn evaluations and the plan.

        The claim threads are the heart of it. A thread is one M1 stage: the
        stage's primary question, every follow-up that fired on it, and every
        answer the candidate gave — grouped by `alan_turn_evaluations.stage_id`,
        which is the orchestrator's own record of which stage a turn belonged to.
        Grouping matters for correctness, not just tidiness: the aggregator counts
        CONCERNING *claims*, and the prompt is explicit that "multiple follow-ups
        on one claim do not count as multiple claims". Emitting one thread per
        turn would turn a single probed concern into a FAKE verdict.

        Only turns M4 actually evaluated become evidence, which is already the
        orchestrator's definition of a substantive turn — opening, closing and
        liveness stages are never evaluated, so they cannot leak in.
        """
        turns = self._load_turns(session_id)
        evaluations = self._load_evaluations(session_id)
        plan = self._load_plan(session_id)

        plan_json = plan.plan_json if plan is not None else None
        stages = index_plan_stages(plan_json)
        depth_by_stage = depth_by_stage_from_plan(plan_json)
        raw_rationale = plan_json.get("rationale") if isinstance(plan_json, dict) else None
        rationale = raw_rationale if isinstance(raw_rationale, str) else ""

        eval_by_turn_id = {e.turn_id: e for e in evaluations}

        # M5 v3 (tiered) inputs, off the same read: every candidate turn counts
        # toward D1 (the brain's `count_candidate_turns` counts rows with
        # role=candidate, evaluated or not), the first ~6 become `openingTurns`,
        # and the response-start latencies become the summariser's
        # `avg_response_delay_seconds` (same arithmetic as
        # InterviewSummaryService.avg_response_delay_seconds).
        candidate_texts: list[str] = []
        interviewer_texts: list[str] = []
        latencies: list[float] = []
        for turn in turns:
            if _role(turn) == TurnRole.INTERVIEWER.value:
                interviewer_texts.append(js_trim(_nn(turn.content_text, "")))
                continue
            if _role(turn) != TurnRole.CANDIDATE.value:
                continue
            candidate_texts.append(js_trim(_nn(turn.content_text, "")))
            if _is_number(turn.response_start_latency_ms):
                latencies.append(turn.response_start_latency_ms)
        candidate_turn_count = len(candidate_texts)
        opening_turns = build_opening_turns(candidate_texts)
        # Tier 2's completion check reads Buddy's LAST ~6 turns (chronological).
        closing_turns = build_closing_turns(interviewer_texts)
        first_nonempty = next((t for t in candidate_texts if len(t) > 0), None)
        first_candidate_turn = js_slice(first_nonempty, 0, 200) if first_nonempty is not None else ""
        avg_response_delay_seconds: Optional[float] = None
        if len(latencies) > 0:
            # `latencies.reduce((acc, ms) => acc + ms, 0)` — a plain left fold
            # (Python's sum() is compensated for floats), then `toFixed(2)`
            # (ties round away from zero, unlike format()'s half-even).
            total: float = 0
            for ms in latencies:
                total += ms
            avg_response_delay_seconds = float(js_to_fixed(total / len(latencies) / 1000, 2))

        # One entry per substantive candidate turn, in interview order.
        pairs_by_stage: dict[str, list[dict[str, str]]] = {}
        qa_breakdown: list[dict[str, Any]] = []
        for i, turn in enumerate(turns):
            if _role(turn) != TurnRole.CANDIDATE.value:
                continue
            question = preceding_interviewer_question(turns, i)
            answer = js_trim(_nn(turn.content_text, ""))
            evaluation = eval_by_turn_id.get(turn.id)

            qa_breakdown.append(
                {
                    "question_number": len(qa_breakdown) + 1,
                    "question_text": question,
                    "answer_summary": js_slice(answer, 0, 400),
                    "classification": _nn(
                        evaluation.classification if evaluation is not None else None,
                        turn.answer_classification,
                    ),
                    "stage_id": _nn(evaluation.stage_id if evaluation is not None else None, ""),
                }
            )

            if evaluation is None:
                continue
            stage_id = js_trim(_nn(evaluation.stage_id, ""))
            if not stage_id:
                continue
            if not question and not answer:
                continue
            pairs_by_stage.setdefault(stage_id, []).append({"question": question, "answer": answer})

        claim_threads: list[dict[str, Any]] = []
        primary_question_by_dimension: dict[str, str] = {}
        for stage_id, pairs in pairs_by_stage.items():
            # depthBudget 0 stages carry no claim (opening / closing / identity), and
            # `is_claim_thread_stage` rejects those three by name as well — belt and
            # braces for a plan that omitted the budget.
            if importance_of(stage_id, depth_by_stage) == "exclude":
                continue
            if not is_claim_thread_stage(stage_id):
                continue
            # May be None: `UNGROUPED_STAGES` (behavioralPlausibility,
            # candidateAddendum) are probed and assessed but roll into no dimension
            # and cannot move the verdict. They are still sent to call 1 so the
            # prompt's aggregate WRONG_CLAIM scan sees the whole interview.
            dimension = dimension_for_stage(stage_id)

            stage = stages.get(stage_id) or {}
            first_q = pairs[0]["question"] if pairs else ""
            primary_question = read_string(stage, "primaryQuestion") or first_q or ""
            thread: dict[str, Any] = {
                "stageId": stage_id,
                "targetClaim": read_string(stage, "targetClaim")
                or read_string(stage, "stageLabel")
                or stage_id,
                "claimImportance": claim_importance(importance_of(stage_id, depth_by_stage)),
                "depthBudget": depth_by_stage.get(stage_id),
                "primaryQuestion": primary_question,
                # The primary question is `pairs[0]`; the rest are the follow-ups
                # that fired on this stage, in the order they were asked.
                "followUpQuestions": [p["question"] for p in pairs[1:] if len(p["question"]) > 0],
                "candidateAnswers": [p["answer"] for p in pairs if len(p["answer"]) > 0],
            }
            # Sent only when the plan actually carries them. Omitted rather than ''
            # because the prompt declares both fields optional and reasons from
            # question + answer when they are absent.
            evidence_objective = read_string(stage, "evidenceObjective")
            if evidence_objective:
                thread["evidenceObjective"] = evidence_objective
            minimum_sufficient_evidence = read_string(stage, "minimumSufficientEvidence")
            if minimum_sufficient_evidence:
                thread["minimumSufficientEvidence"] = minimum_sufficient_evidence
            claim_threads.append(thread)

            # Deterministic fallback for `evidence_question`, used when call 2
            # returns null for a dimension or fails outright. Rule 6b requires the
            # question to be VERBATIM from the transcript, so the asked question
            # (`pairs[0].question`) is preferred over the plan's text — they are
            # normally identical, but only the former is guaranteed to be what the
            # candidate actually heard. Call 2's own extraction wins when present.
            probe_question = first_q or primary_question
            if dimension and probe_question:
                if not primary_question_by_dimension.get(dimension):
                    primary_question_by_dimension[dimension] = probe_question

        return {
            "claimThreads": claim_threads,
            "depthByStage": depth_by_stage,
            "rationale": rationale,
            "primaryQuestionByDimension": primary_question_by_dimension,
            "qaBreakdown": qa_breakdown,
            "candidateTurnCount": candidate_turn_count,
            "openingTurns": opening_turns,
            "closingTurns": closing_turns,
            "firstCandidateTurn": first_candidate_turn,
            "avgResponseDelaySeconds": avg_response_delay_seconds,
            "transcriptPairs": _scorecard_transcript_pairs(turns),
            "transcriptTurns": [
                t
                for t in (
                    {
                        "role": "buddy" if _role(turn) == TurnRole.INTERVIEWER.value else "candidate",
                        "content": js_trim(_nn(turn.content_text, "")),
                    }
                    for turn in turns
                )
                if len(t["content"]) > 0
            ],
            # Plain "Buddy: … / Candidate: …" transcript, for the CX scorer, which
            # takes the same string shape on every M5 path.
            "transcript": _plain_transcript(turns),
        }

    # ---------------------------------------------------------------------------
    # Outputs
    # ---------------------------------------------------------------------------

    def _persist_track_scores(self, session_id: str, report: dict[str, Any]) -> None:
        """One row per dimension. Every path writes 7 rows — `timeline_consistency`
        was retired in SC-3.0 and is never written (the enum value stays so
        historical rows still read back; the brain team re-confirmed the
        retirement on Oct 20 2026)."""
        track_scores = report["trackScores"]
        rows = [
            make_integrity_track_row(session_id, DIMENSION_TO_DB["identity"], track_scores["identity"]),
            make_integrity_track_row(session_id, DIMENSION_TO_DB["liveness"], track_scores["liveness"]),
            *[
                make_track_row(session_id, DIMENSION_TO_DB[dim], track_scores[dim])
                for dim in CONVERSATION_DIMENSIONS
            ],
        ]
        # Two units of work, as in TS: `trackScoreRepo.delete` commits on its
        # own, then `save(rows)` inserts the seven rows in one transaction.
        with db_session() as s:
            s.execute(delete(BuddyTrackScore).where(BuddyTrackScore.session_id == session_id))
        with db_session() as s:
            for r in rows:
                s.add(_track_score_entity(_db_safe(r)))

    def _persist_final_report(
        self,
        session_id: str,
        report: dict[str, Any],
        applied_rules: list[dict[str, str]],
        extras: Optional[dict[str, Any]] = None,
    ) -> None:
        """`extras`: extra top-level keys for the report blob. `{}` on the SC-3.0
        path; on SC-4.0 it carries the per-claim assessments, the aggregator's
        audit trail and the narrative InterviewSummaryService reads back. Spread
        BEFORE the fixed keys so it can never overwrite them."""
        blob = compose_final_report_blob(report, applied_rules, extras or {})
        with db_session() as s:
            existing = s.scalars(
                select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)
            ).first()
            if existing is not None:
                existing.report = _db_safe(blob)
                existing.schema_version = "2.0"
                existing.generated_at = utc_now()
            else:
                s.add(
                    BuddyFinalReport(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        schema_version="2.0",
                        report=_db_safe(blob),
                        generated_at=utc_now(),
                    )
                )

    def _persist_risk_flags(self, session_id: str, report: dict[str, Any]) -> None:
        """One generic `track_score_high_risk` row per CONCERNING dimension. The
        delete also covers the semantic flag names the retired v6.x summariser
        used to write (`liveness_lock`, `location_mismatch`, …), so a rescore of
        an older session never leaves a stale flag of either shape behind."""
        with db_session() as s:
            s.execute(
                delete(BuddyRiskFlag).where(
                    BuddyRiskFlag.session_id == session_id,
                    BuddyRiskFlag.flag.in_(["track_score_high_risk", *M5_SUMMARISER_RISK_FLAGS]),
                )
            )
        # jobDescriptionScore and location are exempt — neither must produce a
        # high-risk fraud signal, so a poor JD-fit or an uncorroborated location
        # never creates a track_score_high_risk flag (which would pollute
        # riskFlagCount and, on the RoutingEngineService fallback path, route to
        # fraud review). Their bullets still surface via flaggedConcerns.
        concerning = [
            (dim, v)
            for dim, v in report["trackScores"].items()
            if dim not in RISK_FLAG_EXEMPT_DIMENSIONS and v.get("label") == "CONCERNING"
        ]
        if len(concerning) == 0:
            return

        with db_session() as s:
            for dim, v in concerning:
                bullets = v.get("reasonBullets") or []
                s.add(
                    BuddyRiskFlag(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        flag="track_score_high_risk",
                        severity=Severity.HIGH.value,
                        description=_db_safe(f"{dim} flagged CONCERNING: {js_str(bullets[0])}")
                        if len(bullets) > 0
                        else f"{dim} flagged CONCERNING",
                    )
                )

    def _build_liveness_signals(self, session: Any, liveness_samples: Sequence[Any]) -> dict[str, Any]:
        """Build Track C signals from session-level counters + per-turn timing
        aggregates. Pulls latency stats from BuddyInterviewTurn rows."""
        with db_session() as s:
            turns = list(
                s.scalars(
                    select(BuddyInterviewTurn).where(
                        BuddyInterviewTurn.session_id == session.id,
                        BuddyInterviewTurn.role == TurnRole.CANDIDATE.value,
                    )
                ).all()
            )
        latencies: list[float] = []
        for t in turns:
            if _is_number(t.response_start_latency_ms) and t.response_start_latency_ms >= 0:
                latencies.append(t.response_start_latency_ms)

        # A natural human starts answering within ~3 s of the question ending;
        # a later start is the suspicious signal (off-channel assistance), so
        # slow turns — not fast ones — feed the liveness penalty (VE-5072).
        #
        # Three thresholds because the penalty is graded by severity: "more than
        # half the turns exceeded T" is the same statement as "the median exceeds
        # T", so the scorer picks its tier from the highest T that still holds.
        def slow_fraction_over(threshold_ms: float) -> float:
            return (
                len([ms for ms in latencies if ms > threshold_ms]) / len(latencies)
                if len(latencies) > 0
                else 0
            )

        slow_response_fraction = slow_fraction_over(3000)
        slow_response_fraction_5s = slow_fraction_over(5000)
        slow_response_fraction_7s = slow_fraction_over(7000)
        latency_cv = coefficient_of_variation(latencies) if len(latencies) >= 6 else None

        multiple_faces_instances = 0
        virtual_background_instances = 0
        for r in liveness_samples:
            if r.multiple_faces_seen == 1:
                multiple_faces_instances += 1
            if r.virtual_background_active == 1:
                virtual_background_instances += 1

        counts = self._load_behavioral_counts(session)
        tab_fs = counts["tabSwitchCount"] + counts["fullscreenExitCount"] + counts["externalScreenCount"]

        return {
            "tabSwitchAndFullscreenExitCount": tab_fs,
            "slowResponseFraction": slow_response_fraction,
            "slowResponseFraction5s": slow_response_fraction_5s,
            "slowResponseFraction7s": slow_response_fraction_7s,
            "durationSeconds": _nn(session.duration_seconds, 0),
            "latencyCv": latency_cv,
            "networkUnstable": bool(session.network_unstable),
            "numTurns": len(latencies),
            "candidateTurnCount": len(turns),
            "multipleFacesInstances": multiple_faces_instances,
            "virtualBackgroundInstances": virtual_background_instances,
        }

    def _load_behavioral_counts(self, session: Any) -> dict[str, int]:
        """Browser-event counts: the greater of the denormalised session counters
        and the audit-log counts (the two are written by different paths and
        either can lag). Shared by the Track C liveness signals and, on the
        tiered path, by rule D5."""
        actions = ["session.tab_switch", "session.fullscreen_exit", "session.external_screen"]
        with db_session() as s:
            rows = s.execute(
                select(BuddyAuditLog.action, func.count())
                .where(BuddyAuditLog.session_id == session.id, BuddyAuditLog.action.in_(actions))
                .group_by(BuddyAuditLog.action)
            ).all()
        audit_counts = {action: int(cnt) for action, cnt in rows}
        return {
            "tabSwitchCount": max(
                _nn(session.tab_switch_count, 0), audit_counts.get("session.tab_switch", 0)
            ),
            "fullscreenExitCount": max(
                _nn(session.fullscreen_exit_count, 0), audit_counts.get("session.fullscreen_exit", 0)
            ),
            "externalScreenCount": max(
                _nn(session.external_screen_count, 0), audit_counts.get("session.external_screen", 0)
            ),
        }

    def _load_parsed_resume(self, session: Any) -> Optional[dict[str, Any]]:
        """The Turing-parsed résumé off the profile snapshot (`raw_profile.
        parsedResume`), for the résumé country signal. None when the snapshot or
        the parsed shape is absent — the location block then reads null for
        `resume_country` and the prompts treat it as "no signal"."""
        if not session.profile_snapshot_id:
            return None
        with db_session() as s:
            snapshot = s.get(BuddyProfileSnapshot, session.profile_snapshot_id)
        raw = snapshot.raw_profile if snapshot is not None else None
        parsed = raw.get("parsedResume") if isinstance(raw, dict) else None
        # `parsed && typeof parsed === 'object'` — an array is an object too.
        return parsed if isinstance(parsed, (dict, list)) and js_truthy(parsed) else None

    def _persist_routing(self, session: Any, report: dict[str, Any]) -> None:
        action = ROUTING_BRAIN_TO_DB.get(report.get("routingDecision"))
        if action is None:
            logger.warning(
                "[BrainScoringPipeline] unknown routing decision; leaving session.recommended_action untouched %s",
                {"sessionId": session.id, "routing": report.get("routingDecision")},
            )
            return
        # SC-3.0 dropped the free-text `reviewerNotes`; the verdict bullets are
        # the reviewer-facing rationale and feed the "Reason" line in the UI.
        reason = _js_join(report["finalVerdictReasonBullets"], " ")
        session.recommended_action = action.value
        session.recommendation_reason = reason
        reason = _db_safe(reason)
        with db_session() as s:
            row = s.get(BuddyInterviewSession, session.id)
            if row is not None:
                row.recommended_action = action.value
                row.recommendation_reason = reason


# ───── helpers (module scope) ───────────────────────────────────────────────


def _scorecard_transcript_pairs(turns: list[Any]) -> list[dict[str, Any]]:
    return pair_transcript_turns([
        {
            "role": _role(turn),
            "contentText": turn.content_text,
            "responseStartLatencyMs": turn.response_start_latency_ms,
            "answerClassification": turn.answer_classification,
        }
        for turn in turns
    ])


def process_scorecard_job(session_id: str, revision: str) -> None:
    Container.get(BrainScoringPipeline).finish_deferred_scorecard(session_id, revision)


def compose_final_report_blob(
    report: dict[str, Any],
    applied_rules: list[dict[str, str]],
    extras: dict[str, Any],
) -> dict[str, Any]:
    """The `alan_final_reports.report` blob: the ScoreReport, the path's extras
    (spread BEFORE the fixed keys so they can never overwrite them), the full
    rule trace and the provenance line. Pure, because the M5 v4 scorecard is
    written over this exact shape before it is persisted."""
    if "tiered" in extras:
        base = (
            "brain.M5LightweightScorer + brain.M5ClaimScorer + brain.M5TieredRules + "
            "brain.M5SummaryWriter + brain.CxScorer + brain.IdentityConsistencyScorer + "
            "brain.LivenessScorer"
        )
    elif "claimAssessments" in extras:
        base = (
            "brain.M5ClaimScorer + brain.M5Aggregator + brain.M5SummaryWriter + "
            "brain.CxScorer + brain.IdentityConsistencyScorer + brain.LivenessScorer"
        )
    else:
        base = "brain.Scorer + brain.CxScorer + brain.IdentityConsistencyScorer + brain.LivenessScorer"
    fraud_stack = (
        " + brain.FraudStackPipeline (Tier4Runner + LocationV2 + M5ScorecardWriter)"
        if "tier4" in extras or "locationV2" in extras or "scorecard" in extras
        else ""
    )
    return {
        **report,
        **extras,
        "counterRulesApplied": applied_rules,
        "generatedBy": base + fraud_stack,
    }


def without_keys(blob: dict[str, Any], keys: Sequence[str]) -> dict[str, Any]:
    return {key: value for key, value in blob.items() if key not in keys}


def has_resume_substance(claims: Optional[dict[str, Any]]) -> bool:
    """Whether the parsed résumé holds anything worth cross-checking against.

    `_build_claims` never returns None — it falls back to a skeleton built from
    BuddyClaim rows and, failing that, to `{candidateName: 'Candidate'}` with
    empty arrays. Sending that skeleton as `resumeData` would be worse than
    sending None: the prompt's cross-check would read empty education and
    employment arrays as material silent omissions and mark real claims
    CONCERNING. Its documented behaviour for a null `resumeData` is to skip the
    cross-check silently and NOT penalise the candidate, which is the correct
    reading of "we have no résumé on file".
    """
    if not claims:
        return False
    return (
        len(claims.get("education") or []) > 0
        or len(claims.get("employment") or []) > 0
        or len(claims.get("credentials") or []) > 0
    )


def _flagged_concerns(track_scores: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for dim, entry in track_scores.items():
        if entry.get("label") == "CONCERNING":
            out.append({"dimension": dim, "label": entry["label"], "concerns": entry.get("reasonBullets")})
    return out


def compose_tiered_report(args: dict[str, Any]) -> dict[str, Any]:
    """Compose the ScoreReport for the M5 v3 tiered path, over the five
    conversation dimensions and the max-severity verdict:
      - label / score / status per dimension      → `derive_tiered_dimensions`
      - finalVerdict / routingDecision            → `combine_tiers`
      - identity / liveness                       → the deterministic scorers
      - every piece of prose                      → derived from the claim
                                                    assessments here; the
                                                    scorecard projects its own
                                                    over it in `run()`
    """
    dims = args["dimensions"]

    def dimension_verdict(dim: str) -> dict[str, Any]:
        derived = dims["verdicts"][dim]
        claims = _nn((dims.get("claimsByDimension") or {}).get(dim), [])
        return {
            "label": derived["label"],
            "status": derived["status"],
            "score": derived["score"],
            "reasonBullets": claim_derived_bullets(dim, claims, derived),
            "summary": claim_derived_summary(dim, claims),
            "topEvidence": [],
            "topConcerns": [],
            "evidenceQuestion": _nn((args.get("primaryQuestionByDimension") or {}).get(dim)),
        }

    track_scores: dict[str, Any] = {
        "education": dimension_verdict("education"),
        "employment": dimension_verdict("employment"),
        "roleCredibility": dimension_verdict("roleCredibility"),
        "communicationClarity": dimension_verdict("communicationClarity"),
        "jobDescriptionScore": dimension_verdict("jobDescriptionScore"),
        "identity": args["identity"],
        "liveness": args["liveness"],
    }

    return {
        # No LLM names fraud signals on this path; the scorecard carries its own
        # risk findings and the deterministic detectors their own rows.
        "fraudSignalsFound": [],
        "evidencePerSignal": {},
        "candidateCorrectionsOfResume": [],
        "trackScores": track_scores,
        "finalVerdict": args["combined"]["finalVerdict"],
        # No calibrated confidence exists on this path either: the rules are
        # counts and thresholds, not probabilities. Neutral 0.5, as on SC-4.0.
        "finalVerdictConfidence": 0.5,
        "finalVerdictReasonBullets": [args["recommendationReason"]],
        "routingDecision": args["combined"]["routingDecision"],
        "candidateExperience": default_candidate_experience(),
        "flaggedConcerns": _flagged_concerns(track_scores),
    }


def _plural(n: int) -> str:
    return "" if n == 1 else "s"


def deterministic_tiered_reason(
    combined: dict[str, Any],
    tier3: dict[str, Any],
    aggregate_result: Optional[dict[str, Any]],
    claims: list[dict[str, Any]],
) -> str:
    """The recommendation rationale until the scorecard projects its own. Names
    the winning tier and rule so a reviewer reading only the session row sees
    why it routed the way it did."""
    if combined["finalVerdict"] == "INCOMPLETE":
        return (
            "The interview ended before enough candidate turns existed to assess "
            "credibility, so no claim was evaluated. A follow-up interview is needed."
        )
    supported = len([c for c in claims if c.get("status") == "SUPPORTED"])
    partial = len([c for c in claims if c.get("status") == "PARTIALLY_SUPPORTED"])
    counted = _nn((aggregate_result or {}).get("countingConcernStageIds"), [])
    if len(counted) == 0:
        head = f"No important claim came back concerning across {len(claims)} probed claim{_plural(len(claims))}"
    else:
        head = (
            f"{len(counted)} important claim{_plural(len(counted))} came back concerning "
            f"({', '.join(counted)})"
        )
    tail = f"{supported} supported, {partial} partially supported."
    if combined["finalTier"] == "tier3":
        driver = f" Decided by rule {tier3['rule']}: {tier3['trigger']}." if tier3.get("rule") else ""
    else:
        driver = f" Decided by {combined['finalTier']}: {combined['finalTrigger']}."
    return f"{head}; {tail}{driver}"


# Human label for a dimension, for the deterministic fallback prose.
DIMENSION_PROSE_NAME: dict[str, str] = {
    "education": "Education claims",
    "employment": "Employment claims",
    "roleCredibility": "Role credibility",
    "communicationClarity": "Communication clarity",
    "jobDescriptionScore": "Job-description fit",
}


def _first_nonblank(items: Sequence[str]) -> str:
    """`items.find((b) => b.trim())` ('' when none)."""
    return next((b for b in items if js_trim(b)), "")


def claim_derived_bullets(
    dim: str, claims: list[dict[str, Any]], derived: dict[str, Any]
) -> list[str]:
    """Reason bullets built from the claim assessments, carried until the
    scorecard projects its own prose (and kept when it fails). Each claim
    contributes its own reasoning, so the card still cites real evidence rather
    than boilerplate."""
    if len(claims) == 0:
        return [f"{DIMENSION_PROSE_NAME[dim]} were not probed in this interview."]
    bullets: list[str] = []
    for claim in claims:
        detail = _first_nonblank(claim["reasonBullets"]) or js_trim(claim["evidenceSummary"])
        claim_text = js_trim(claim["targetClaim"]) or claim["stageId"]
        bullets.append(
            f"{js_str(claim['status'])} — {js_str(claim_text)}: {detail}"
            if detail
            else f"{js_str(claim['status'])} — {js_str(claim_text)}"
        )
    # Rule 6b asks for 3-6; a single-claim group cannot reach three honestly, so
    # the label's own derivation is added rather than padding with filler.
    if len(bullets) < 3:
        bullets.append(
            f"Dimension label {js_str(derived['label'])} ({js_str(derived['score'])}/5) derived from "
            f"{len(claims)} claim assessment{_plural(len(claims))}."
        )
    return bullets[:6]


def claim_derived_summary(dim: str, claims: list[dict[str, Any]]) -> str:
    """One-line rollup from the claim mix, for the same fallback."""
    name = DIMENSION_PROSE_NAME[dim]
    if len(claims) == 0:
        return f"{name} — not probed in this interview."
    supported = len([c for c in claims if c.get("status") == "SUPPORTED"])
    partial = len([c for c in claims if c.get("status") == "PARTIALLY_SUPPORTED"])
    concerning = len([c for c in claims if c.get("status") == "CONCERNING"])
    return (
        f"{name} — {len(claims)} claim{_plural(len(claims))}: "
        f"{supported} supported, {partial} partially supported, "
        f"{concerning} concerning."
    )


def claim_derived_narrative(
    claims: list[dict[str, Any]], final_verdict: str
) -> dict[str, list[str]]:
    """The interview-level narrative derived from the claim assessments. It is
    what the report carries until the scorecard's own narrative replaces it
    (`run()` → `_finish_fraud_stack`), and what stays when the scorecard fails.

    Each list is filled only when there is something to put in it, matching
    the rules the reviewer surfaces expect:
      - `key_concerns` MUST be empty on a REAL verdict, and non-empty on
        anything else (the caller backfills the deterministic reason).
      - `key_highlights` and `reviewer_followups` are empty only when there is
        no SUPPORTED claim, and no non-SUPPORTED claim, respectively.
    """
    has_supported = any(c.get("status") == "SUPPORTED" for c in claims)
    has_unsupported = any(c.get("status") != "SUPPORTED" for c in claims)
    return {
        "keyHighlights": fallback_highlights(claims) if has_supported else [],
        "keyConcerns": [] if final_verdict == "REAL" else fallback_concerns(claims),
        "reviewerFollowups": fallback_followups(claims) if has_unsupported else [],
    }


def fallback_highlights(claims: list[dict[str, Any]]) -> list[str]:
    """`key_highlights` from the SUPPORTED claims, when call 2 gave none."""
    lines = [f"{js_str(c['stageId'])}: {js_str(claim_headline(c))}" for c in claims if c["status"] == "SUPPORTED"]
    return [line for line in lines if len(js_trim(line)) > 0][:6]


def fallback_concerns(claims: list[dict[str, Any]]) -> list[str]:
    """`key_concerns` from the CONCERNING claims, when call 2 gave none."""
    lines = [f"{js_str(c['stageId'])}: {js_str(claim_headline(c))}" for c in claims if c["status"] == "CONCERNING"]
    return [line for line in lines if len(js_trim(line)) > 0][:6]


def fallback_followups(claims: list[dict[str, Any]]) -> list[str]:
    """`reviewer_followups` when call 2 gave none: one line per claim that did
    not come back SUPPORTED. Mechanically derived from the claim's own target
    text — deliberately not an invented probe question, because Rule 3 of the
    summary prompt (cite only real evidence) applies just as much to our
    fallback."""
    return [
        f"Re-probe {js_str(js_trim(c['targetClaim']) or c['stageId'])} — still "
        f"{'concerning' if c['status'] == 'CONCERNING' else 'only partially supported'}."
        for c in claims
        if c["status"] != "SUPPORTED"
    ][:6]


def claim_headline(claim: dict[str, Any]) -> str:
    """The claim's own one-line evidence, for a bullet."""
    return (
        js_trim(claim["evidenceSummary"])
        or _first_nonblank(claim["reasonBullets"])
        or js_trim(claim["targetClaim"])
        or claim["stageId"]
    )


def make_track_row(session_id: str, dimension: TrackDimension, entry: dict[str, Any]) -> dict[str, Any]:
    """A conversation dimension row. `label` / `reasonBullets` /
    `evidenceQuestion` are the SC-3.0 reviewer-card fields; `status` / `score` /
    `summary` / `topEvidence` / `topConcerns` are the legacy projection kept so
    existing readers (RoutingEngineService's fallback ruleset,
    InterviewSummaryService's mean_score + concern dedupe, the reviewer PDF)
    keep working unchanged."""
    label = entry["label"]
    reason_bullets = entry.get("reasonBullets") or []
    top_evidence = entry.get("topEvidence") or []
    top_concerns = entry.get("topConcerns") or []
    evidence_question = entry.get("evidenceQuestion")
    return {
        "id": str(uuid.uuid4()),
        "sessionId": session_id,
        "dimension": dimension,
        "status": LABEL_TO_DB_STATUS[label],
        # SC-4.0 supplies a real 2-5 score from the deterministic Rule 6 table,
        # which is finer than the three-valued label projection (it separates
        # "all claims supported" from "supported with one gap"). SC-3.0 rows have
        # no score, so they keep the projection and every numeric reader — the
        # routing fallback's mean, the reviewer PDF — is unaffected either way.
        "score": _nn(entry.get("score"), LABEL_TO_LEGACY_SCORE[label]),
        # The LLM no longer emits a per-dimension confidence; the verdict-level
        # one is not attributable to a single dimension. Record the neutral 0.5.
        "confidence": f"{0.5:.3f}",
        "summary": entry.get("summary") or _js_join(reason_bullets, " "),
        # SC-4.0's summary writer produces real evidence quotes per dimension.
        # SC-3.0 had none, and used the probe question as a stand-in so the
        # column was not empty — that fallback stays for those rows.
        "topEvidence": top_evidence
        if len(top_evidence) > 0
        else ([evidence_question] if evidence_question else []),
        # SC-4.0 populates this for UNCERTAIN dimensions too (the summary
        # prompt's Rule 6b requires at least one concern on anything that is not
        # PASS). On SC-3.0 rows only a CONCERNING dimension's bullets count as
        # concerns — otherwise the Summary tab's key_concerns dedupe would
        # suppress positive narrative.
        "topConcerns": top_concerns
        if len(top_concerns) > 0
        else (reason_bullets if label == "CONCERNING" else []),
        "label": label,
        "reasonBullets": reason_bullets,
        "evidenceQuestion": evidence_question,
    }


def make_integrity_track_row(
    session_id: str, dimension: TrackDimension, entry: dict[str, Any]
) -> dict[str, Any]:
    """identity / liveness row. Same card fields, but the numeric columns carry
    the deterministic scorer's real 1-5 score and confidence rather than the
    label projection, and there is no probe question."""
    return {
        "id": str(uuid.uuid4()),
        "sessionId": session_id,
        "dimension": dimension,
        "status": LABEL_TO_DB_STATUS[entry["label"]],
        "score": entry["score"],
        "confidence": js_to_fixed(entry["confidence"], 3),
        "summary": entry["summary"],
        "topEvidence": entry["topEvidence"],
        "topConcerns": entry["topConcerns"],
        "label": entry["label"],
        "reasonBullets": entry["reasonBullets"],
        "evidenceQuestion": None,
    }


def _track_score_entity(row: dict[str, Any]) -> BuddyTrackScore:
    """TrackScoreRow (TS camelCase) → BuddyTrackScore entity (DB column names)."""
    dim = row["dimension"]
    status = row["status"]
    return BuddyTrackScore(
        id=row["id"],
        session_id=row["sessionId"],
        dimension=dim.value if hasattr(dim, "value") else dim,
        status=status.value if hasattr(status, "value") else status,
        score=row["score"],
        confidence=Decimal(row["confidence"]),
        summary=row["summary"],
        top_evidence=row["topEvidence"],
        top_concerns=row["topConcerns"],
        label=row["label"],
        reason_bullets=row["reasonBullets"],
        evidence_question=row["evidenceQuestion"],
    )


def index_plan_stages(plan_json: Optional[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index a persisted `plan_json` by stageId.

    Read defensively rather than through PlanSchema: this runs post-session over
    plans written by every M1 shape the system has ever shipped (pv1.x, pv2.x,
    v10), and a strict parse failure here would cost the whole evidence log over
    fields that are all individually optional. Returns an empty map when the
    plan is missing or malformed.
    """
    out: dict[str, dict[str, Any]] = {}
    stages = plan_json.get("stages") if isinstance(plan_json, dict) else None
    if not isinstance(stages, list):
        return out
    for stage in stages:
        if not stage or not isinstance(stage, dict):
            continue
        sid = stage.get("stageId")
        if isinstance(sid, str) and sid:
            out[sid] = stage
    return out


def read_branch(stage: dict[str, Any], branch_key: str) -> Optional[dict[str, Any]]:
    """The branch object a fired branch key points at, when the plan stored the
    object form. pv1.x/pv2.x plans store some branches as plain strings, which
    carry no evidence metadata — those yield None and the caller falls back to
    the stage's own pair."""
    branches = stage.get("branches")
    # `!branches || typeof branches !== 'object'` — arrays are objects in JS.
    if not js_truthy(branches) or not isinstance(branches, (dict, list)):
        return None
    value = _js_index(branches, branch_key)
    if not js_truthy(value) or not isinstance(value, (dict, list)):
        return None
    return value


def _js_index(container: Any, key: str) -> Any:
    """`container[key]` for a JSON object or array (array keys are canonical
    index strings)."""
    if isinstance(container, dict):
        return container.get(key)
    if isinstance(container, list) and re.fullmatch(r"0|[1-9][0-9]*", key, re.ASCII):
        i = int(key)
        return container[i] if i < len(container) else None
    return None


def read_string(source: Optional[dict[str, Any]], key: str) -> str:
    """A string field from a loosely-typed plan node; '' when absent or non-string."""
    if not js_truthy(source):
        return ""
    value = _js_index(source, key)
    return value if isinstance(value, str) else ""


def preceding_interviewer_question(turns: Sequence[Any], candidate_index: int) -> str:
    """The interviewer turn immediately preceding a candidate turn — the question
    that answer responds to. '' when the candidate spoke first (possible on a
    reconnect, where the replayed question was not re-persisted)."""
    for i in range(candidate_index - 1, -1, -1):
        turn = turns[i]
        if _role(turn) == TurnRole.INTERVIEWER.value:
            return js_trim(_nn(turn.content_text, ""))
    return ""


def infer_gate_state(classification: Optional[str]) -> str:
    """Coarse m6State when the specificity gate did not run for this session.
    M6's own taxonomy collapses to specific / nonSpecific for answered turns;
    wait / meta / protected are gate-only states we cannot reconstruct from M4,
    so an unevaluated turn simply reads as nonSpecific."""
    if not classification:
        return ""
    return "specific" if classification == "specific" else "nonSpecific"


def string_field(obj: Optional[dict[str, Any]], *keys: str) -> Optional[str]:
    if not obj:
        return None
    for k in keys:
        v = obj.get(k)
        if isinstance(v, str) and len(v) > 0:
            return v
    return None


def number_field(obj: Optional[dict[str, Any]], *keys: str) -> Optional[float]:
    if not obj:
        return None
    for k in keys:
        v = obj.get(k)
        if _is_number(v):
            return v
        if isinstance(v, str) and re.fullmatch(r"\d+", v, re.ASCII):
            return int(v, 10)
    return None


def claim_importance(importance: Optional[str]) -> str:
    if hasattr(importance, "value"):
        importance = importance.value  # type: ignore[union-attr]
    if importance in ("high", "medium", "low"):
        return importance  # type: ignore[return-value]
    return "medium"


def extract_candidate_name(claims: Sequence[Any]) -> Optional[str]:
    for c in claims:
        n = c.normalized if not isinstance(c, dict) else c.get("normalized")
        name = string_field(n, "candidate_name", "name", "full_name")
        if name:
            return name
    return None


def compose_score_report(args: dict[str, Any]) -> dict[str, Any]:
    """Compose the full ScoreReport from the M5 output, the deterministic
    integrity scores and the separate CX pass.

      - The 5 conversation dimensions come straight from M5.
      - identity / liveness are resolved DETERMINISTICALLY: score, confidence,
        summary, evidence, concerns and appliedRules come from the integrity
        scorers, and the label is re-derived from the >= 3 pass threshold. Only
        the LLM's `reasonBullets` are kept (they are the card copy); when the
        prompt omitted them we fall back to the scorer's own concerns/evidence.
      - candidateExperience comes from CxScorer.
      - flaggedConcerns aggregates every CONCERNING dimension.
    """
    m5 = args["m5"]
    ts = m5["trackScores"]
    track_scores: dict[str, Any] = {
        "education": ts["education"],
        "employment": ts["employment"],
        "roleCredibility": ts["roleCredibility"],
        "communicationClarity": ts["communicationClarity"],
        "jobDescriptionScore": ts["jobDescriptionScore"],
        "identity": resolve_integrity_dimension(
            args["identity"], (ts.get("identity") or {}).get("reasonBullets"), "identity"
        ),
        "liveness": resolve_integrity_dimension(
            args["liveness"], (ts.get("liveness") or {}).get("reasonBullets"), "liveness"
        ),
    }

    # location (M5 v1). Unlike identity / liveness there is no deterministic
    # scorer to overwrite it, so the LLM's judgement is kept as-is — but the
    # label is forced binary, because the prompt forbids UNCERTAIN here and an
    # informational dim must never introduce a third state downstream. Omitted
    # entirely when the active prompt row predates v1.
    location = ts.get("location")
    if location is not None:
        track_scores["location"] = {
            "label": "CONCERNING" if location.get("label") == "CONCERNING" else "PASS",
            "status": location.get("status"),
            "reasonBullets": _nn(location.get("reasonBullets"), []),
            "topEvidence": _nn(location.get("topEvidence"), []),
            "topConcerns": _nn(location.get("topConcerns"), []),
            "appliedRules": _nn(location.get("appliedRules"), []),
        }

    return {
        "fraudSignalsFound": m5.get("fraudSignalsFound"),
        "evidencePerSignal": m5.get("evidencePerSignal"),
        "candidateCorrectionsOfResume": m5.get("candidateCorrectionsOfResume"),
        "trackScores": track_scores,
        "finalVerdict": m5.get("finalVerdict"),
        "finalVerdictConfidence": m5.get("finalVerdictConfidence"),
        "finalVerdictReasonBullets": m5.get("finalVerdictReasonBullets"),
        "routingDecision": m5.get("routingDecision"),
        "candidateExperience": _nn(args.get("candidateExperience"), default_candidate_experience()),
        "flaggedConcerns": _flagged_concerns(track_scores),
    }


def _identity_gate_forced(r: dict[str, Any]) -> bool:
    if not get_properties().improved or r.get("score") != 3:
        return False
    return any(
        isinstance(rule, dict) and str(rule.get("rule", "")).startswith("gate.")
        for rule in (r.get("appliedRules") or [])
    )


def resolve_integrity_dimension(
    r: dict[str, Any], llm_bullets: Optional[list[str]], dimension: str = "identity"
) -> dict[str, Any]:
    """Build an identity / liveness dimension from the deterministic scorer
    result. The label is NOT the LLM's — it is re-derived from the score, so it
    holds regardless of what the prompt emitted.

    The two dimensions use DIFFERENT mappings and the caller says which:
    identity is binary (>= 3 PASS, else CONCERNING), liveness is three-state
    (1 CONCERNING, 2 UNCERTAIN, >= 3 PASS) since the graded slow-response rule.
    """
    label = liveness_score_to_label(r["score"]) if dimension == "liveness" else integrity_score_to_label(r["score"])
    if dimension == "identity" and label == "PASS" and _identity_gate_forced(r):
        # B18 (improved mode): a gate (no biometric consent / too few checks)
        # forced the score to 3 / unclear — show UNCERTAIN (DB status
        # `unclear`), not PASS. Production shows PASS.
        label = "UNCERTAIN"
    # Prefer the LLM's prose; fall back to the scorer's own signals so the card
    # is never empty. A borderline (UNCERTAIN) liveness reads off the concerns
    # too — the reviewer's question there is "why is this borderline?".
    fallback = (r.get("topEvidence") or []) if label == "PASS" else (r.get("topConcerns") or [])
    if llm_bullets and len(llm_bullets) > 0:
        bullets = llm_bullets
    elif len(fallback) > 0:
        bullets = fallback
    else:
        bullets = [r.get("summary")]
    return {
        "label": label,
        "reasonBullets": bullets,
        "score": r["score"],
        "status": r.get("status"),
        "confidence": r.get("confidence"),
        "summary": r.get("summary"),
        "topEvidence": r.get("topEvidence"),
        "topConcerns": r.get("topConcerns"),
        "appliedRules": r.get("appliedRules"),
    }


TRACKER_UNAVAILABLE = "tracker_unavailable"


def build_identity_signals(session: Any, samples: Sequence[Any]) -> dict[str, Any]:
    """Aggregate Track A (Identity) signals from the per-check rows. Reads the
    denormalised multiple_faces_seen / virtual_background_active columns +
    confidence from the raw_signal JSON if present.

    Public for the unit test. It is a pure function of the liveness rows and it
    carries the bug that mis-scored 117 prod sessions, so it is worth covering
    directly rather than only through the pipeline.

    `faceVisibleRatio` is resolved in two steps, and BOTH must respect an
    explicitly not-detected sample (brain team identity fix, Sep 2026):

      1. PRIMARY — `raw_signal.clientResult` parsed through
         LivenessClientResultSchema, which counts `detected`. This is now the
         path real rows take: the schema's `multipleFaces` / `virtualBackground`
         fields were made optional because the candidate UI never sent them, and
         while they were required every single row failed validation.
      2. FALLBACK — the row-level `outcome` + `confidence` columns, for rows
         with no (or an unparseable) clientResult payload.
    """
    visible = 0
    confidence_sum = 0.0
    confidence_count = 0
    multiple_faces_instances = 0
    virtual_background_instances = 0

    if get_properties().improved:
        # Local fix (offline_plan 1.10): a check the browser sent as
        # `tracker_unavailable` means the face tracker never loaded, so it says
        # nothing about the face. Counting it as "not visible" scored a
        # consenting candidate with a working camera as an absent face (and the
        # session FAKE). It is "no data": left out, so too few real checks
        # falls to the scorer's 3 / unclear gate instead.
        samples = [s for s in samples if _nn(getattr(s, "challenge_type", None), "") != TRACKER_UNAVAILABLE]

    for s in samples:
        if s.multiple_faces_seen == 1:
            multiple_faces_instances += 1
        if s.virtual_background_active == 1:
            virtual_background_instances += 1

        raw_signal = s.raw_signal
        raw = raw_signal.get("clientResult") if isinstance(raw_signal, dict) else None
        # `raw && typeof raw === 'object'` — {} is truthy; an array never parses.
        if isinstance(raw, dict):
            try:
                parsed = LivenessClientResultSchema.model_validate(raw).model_dump(mode="json")
            except ValidationError:
                parsed = None
            if parsed is not None:
                if parsed.get("detected"):
                    visible += 1
                confidence_sum += float(parsed["confidence"])
                confidence_count += 1
                continue
        # Fallback: raw_signal is absent or does not parse. `outcome` is the
        # authority here — LivenessService derives it server-side from the same
        # `clientResult.detected` the primary path reads, so a row that says
        # `not_detected` is an absent face no matter what the confidence column
        # holds. The old `c > 0` test ignored it and counted a not-detected
        # sample (the FE reports confidence 0.1 with no face) as visible, which
        # scored 117 prod sessions 5/5 PASS on an empty frame.
        outcome = js_trim(_nn(s.outcome, "")).lower()
        explicitly_not_detected = outcome == "not_detected"
        explicitly_detected = outcome == "detected"
        c = _parse_float(s.confidence)
        if math.isfinite(c):
            confidence_sum += c
            confidence_count += 1
            # `c > 0.5` is the brain team's belt-and-braces threshold for rows
            # whose outcome is unrecognisable (the FE floors a detected face at
            # 0.5 and reports 0.1 when none is present). It is deliberately NOT
            # applied to a row that already says `detected`: the composite
            # confidence is exactly 0.5 for a detected face that is looking away,
            # and `0.5 > 0.5` is false — which would drop a genuinely visible
            # face from the ratio.
            if explicitly_detected or (not explicitly_not_detected and c > 0.5):
                visible += 1

    num_checks = len(samples)
    return {
        "numChecks": num_checks,
        "faceVisibleRatio": visible / num_checks if num_checks > 0 else 0,
        "avgConfidence": confidence_sum / confidence_count if confidence_count > 0 else 0,
        "multipleFacesInstances": multiple_faces_instances,
        "virtualBackgroundInstances": virtual_background_instances,
        "biometricConsent": bool(session.biometric_consent),
    }


def _parse_float(v: Any) -> float:
    """JS `s.confidence ? parseFloat(s.confidence) : NaN`. TypeORM surfaces the
    DECIMAL column as a string ('0.000' is truthy), so only a missing value is
    NaN; SQLAlchemy hands back a Decimal (or None)."""
    if v is None or v == "":
        return math.nan
    if not isinstance(v, str):
        return float(v)
    # `parseFloat`: longest StrDecimalLiteral prefix after leading JS whitespace.
    m = _PARSE_FLOAT_RE.match(js_trim(v))
    if not m:
        return math.nan
    lit = m.group(0)
    if lit.lstrip("+-") == "Infinity":
        return -math.inf if lit.startswith("-") else math.inf
    return float(lit)


_PARSE_FLOAT_RE = re.compile(r"[-+]?(Infinity|(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?)", re.ASCII)


def coefficient_of_variation(values: Sequence[float]) -> Optional[float]:
    if len(values) == 0:
        return None
    # Plain left folds, as `reduce` (Python's sum() is compensated for floats).
    total: float = 0
    for v in values:
        total += v
    mean = total / len(values)
    if mean == 0:
        return None
    acc: float = 0
    for v in values:
        # `(v - mean) ** 2` in JS is exactly `d * d` (V8 special-cases the
        # exponent 2); C `pow(d, 2)` — Python's `**` — can be 1 ulp off.
        d = v - mean
        acc += d * d
    variance = acc / len(values)
    stddev = math.sqrt(variance)
    return stddev / mean


def default_candidate_experience() -> dict[str, Any]:
    return {
        "candidateExperienceScore": 3,
        "label": "Mixed",
        "dimensions": {
            "singleQuestion": 3,
            "followUpCoherence": 3,
            "transitionQuality": 3,
            "toneSafety": 3,
            "questionLength": 3,
        },
        "compoundQuestionExamples": [],
        "jarringTransitionExamples": [],
        "worstMoment": None,
        "bestMoment": None,
    }
