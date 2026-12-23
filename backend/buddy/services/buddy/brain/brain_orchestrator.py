"""Port of brain/BrainOrchestrator.ts — drives the per-turn loop on top of the
M1 plan.

pv2.0 deep-probe extensions:
  - per-stage `depthBudget` (read from plan; ∈ {0,1,2,4})
  - nested level-1 + level-2 branches; depth 3+ → dynamic Haiku
  - skim drop-out for `skippable: true` employmentSkim stages when the
    turn budget is tight
  - opening identity-mismatch detector + one-shot follow-up override
  - persistent-deflection logging broadened to chains of ≥3 evasive /
    tooGeneric answers in the same stage

State machine is fully serialisable — every candidate utterance is a
separate HTTP request, so the orchestrator never holds in-memory state.

Python port notes:
  * Plans, stages, evaluations and every TS object literal are dicts with the
    TS keys. ORM entities (BuddyInterviewState / BuddyInterviewTurn /
    BuddyTurnEvaluation) use the DB column names as attributes.
  * `advance(args)` takes the TS `BrainAdvanceArgs` options object as one dict
    and returns the `BrainAdvanceResult` dict (with `persist` holding the
    entities the caller writes in its consolidated transaction).
  * JSON columns on the state row are mutated in place exactly as the TS does;
    `advance()` flags them modified before returning so SQLAlchemy writes them
    (TypeORM diffs the whole entity on save, SQLAlchemy does not track in-place
    JSON mutation).
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Optional, TypedDict

from sqlalchemy import select

from buddy.config import get_properties
from buddy.container import Container
from buddy.services.buddy.brain._js_compat import (
    js_object_values,
    js_regex,
    js_split_ws,
    js_str,
    js_stringify,
    js_to_fixed,
    js_trim,
    js_truthy,
    utf16_len,
)
from buddy.db import db_session
from buddy.models.buddy.buddy_interview_plan import BuddyInterviewPlan
from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession
from buddy.models.buddy.buddy_interview_state import BuddyInterviewState, BrainStageState, ConcernEntry
from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn
from buddy.models.buddy.buddy_turn_evaluation import BuddyTurnEvaluation
from buddy.services.buddy.brain.bank_probes import edited_points, pick_probe
from buddy.services.buddy.brain import what_if
from buddy.services.buddy.brain.brain_errors import PlanUnavailableError
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.services.buddy.brain.conversation_guard import (
    CANDIDATE_QUESTION_REPLY,
    CITY_REASK,
    anchor_to_own_work,
    stay_on_case,
    answer_from_role_info,
    candidate_question_reply,
    mentions_location,
    GOOD_CLASSIFICATIONS,
    NEUTRAL_CLOSING,
    REPEAT_REDIRECTS,
    asks_a_question,
    declines_questions,
    asks_for_help,
    is_dont_know,
    question_similarity,
    clean_spoken_line,
    count_similar_questions,
    duration_already_given,
    find_repeated_answer,
    interview_format_line,
    keep_acknowledgement,
    plain_ack,
    replace_echo,
    followup_directive,
    one_ask,
    off_target_reask,
    strip_leading_ack,
    with_interview_format,
)
_BANK_STAGE_ID = re.compile(r"^bank\d+\Z")  # recruiter question-bank stages (question_bank.py)
from buddy.services.buddy.brain.answer_assessment import assess as assess_answer
from buddy.services.buddy.brain.answer_assessment import established_by as evidence_established_by
from buddy.services.buddy.brain.domain_ack_planner import plan_domain_ack
from buddy.services.buddy.brain.domain_interview import DEFAULT_DOMAIN_HIRING_POLICY
from buddy.services.buddy.brain.domain_tool_ruleout import (
    apply_tool_status,
    sanitize_ruled_out_tool_names,
    select_question_variant,
    tool_state_from_json,
)
from buddy.services.buddy.brain.dynamic_followup import DynamicFollowup
from buddy.services.buddy.brain.eval_config import EVAL_CONFIG
from buddy.services.buddy.brain.interview_tuning import (
    attach_interview_tuning,
    stage_followup_budget,
    tuning_limit,
)
from buddy.services.buddy.brain.speculative_judge import Run as SpeculativeRun
from buddy.services.buddy.brain.speculative_judge import key_of as speculative_key
from buddy.services.buddy.brain.speculative_judge import speculative_judges
from buddy.services.buddy.brain.m4_v13_ack_planner import (
    M4V13AckDirectives,
    M4V13AckResult,
    M4V13AckState,
    m4_v13_ack_state_from_json,
    plan_m4_v13_ack,
    post_process_m4_v13_ack,
    promote_m4_v13_ack_record,
    record_m4_v13_ack_turn,
)
from buddy.services.buddy.brain.orchestrator_features import (
    acknowledgement_contains_recall,
    extract_mentions,
    merge_mentions,
    strip_legacy_progress_artifacts,
)
from buddy.services.buddy.brain.prompts.seed.m4_evaluator_v13_prompt import M4V13ConversationTurn
from buddy.services.buddy.brain.response_evaluator import ResponseEvaluator
from buddy.services.buddy.brain.tone_gate import apply_tone_gate, has_severe_tone
from buddy.services.buddy.brain.types import plan as _plan_types
from buddy.services.buddy.brain.types._zod import safe_parse
from buddy.services.buddy.brain.types.plan import (
    PlanSchema,
    classification_to_branch_key,
    default_closing_message,
    default_opening_message,
    domain_context_from_plan,
    is_domain_plan,
    is_v10_plan,
)
from buddy.services.buddy.types.enums import TurnRole

logger = logging.getLogger("buddy.brain_orchestrator")


def _resolve(module: Any, *names: str) -> Any:
    for name in names:
        fn = getattr(module, name, None)
        if fn is not None:
            return fn
    raise ImportError(f"none of {names} found in {module.__name__}")


# `getLevel1Branch` / `getLevel2Branch` — tolerate either snake_case spelling.
get_level1_branch = _resolve(_plan_types, "get_level1_branch", "get_level_1_branch")
get_level2_branch = _resolve(_plan_types, "get_level2_branch", "get_level_2_branch")


def _now_iso() -> str:
    # JS `new Date().toISOString()` — UTC with milliseconds and a `Z`.
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def _now_ms() -> int:
    return int(time.time() * 1000)


def _improved_fidelity() -> bool:
    """Whether local behaviour fixes that deviate from the ported TypeScript are
    on (BUDDY_FIDELITY_MODE, default `improved`; the test suite pins
    `production` so the parity comparison stays exact)."""
    from buddy.config import get_properties

    return getattr(get_properties(), "fidelity_mode", "production") == "improved"


def _limits() -> dict:
    return EVAL_CONFIG["interview_limits"]


def _primary(stage: Optional[dict]) -> str:
    """`stage.primaryQuestion` (a string on every parsed plan; '' when M1 v10
    left a silent closing)."""
    if not stage:
        return ""
    return stage.get("primaryQuestion") or ""


# ── TS interfaces (documentation only — values are dicts) ───────────────────


class BrainAdvanceArgs(TypedDict, total=False):
    sessionId: str
    # Caller-provided session entity; brain does not re-read it from DB.
    session: BuddyInterviewSession
    # Caller-provided candidate-turn entity (already built, id assigned). Brain
    # mutates its classification fields; the caller persists it in its own
    # consolidated transaction along with the eval + state rows.
    candidateTurn: BuddyInterviewTurn
    lastInterviewerTurn: Optional[BuddyInterviewTurn]
    # Optional caller-preloaded plan + state. When the orchestrator has
    # already loaded these, passing them in lets advance() skip its own load.
    preloadedPlan: Optional[dict]
    preloadedState: Optional[BuddyInterviewState]
    # Optional caller-preloaded recent turns (DESC by sequence_num, typically
    # the last 5–6 rows). Snapshot is taken BEFORE the new candidate turn is
    # saved, so it does not include `candidateTurn`; `_build_conversation_tail`
    # prepends it explicitly. Lets `_build_compact_context` skip its own query.
    preloadedRecentTurns: Optional[list[BuddyInterviewTurn]]
    # Local addition: the browser already played a neutral acknowledgement
    # ("Okay.") the moment the answer ended, so Buddy adds none of its own.
    clientAcknowledged: bool


class BrainPersistPayload(TypedDict):
    """Persistence payload built (but not yet written) by `advance()`. The
    orchestrator runs the actual transaction so it can fold in the next
    interviewer-turn INSERT and the optional previous-interviewer TTS-timing
    UPDATE.

    `candidateTurn` is the in-memory entity built by the orchestrator (id
    already assigned). `advance()` mutates its classification fields and
    returns it here for the orchestrator to insert. `evalRow` is None when
    the stage skipped evaluation (opening / closing / liveness, or empty
    candidate answer)."""

    evalRow: Optional[BuddyTurnEvaluation]
    state: BuddyInterviewState
    candidateTurn: BuddyInterviewTurn


class BrainAdvanceResult(TypedDict):
    nextQuestion: Optional[str]
    nextStageId: Optional[str]
    # Branch key fired (level-1 / level-2 / 'dynamic') for telemetry.
    branchFired: Optional[str]
    dynamic: bool
    classification: Optional[str]
    evaluation: Optional[dict]
    # Meta-request gate: true when the live evaluator flagged the candidate's
    # turn as an explicit pause request (is_wait). The caller surfaces this so
    # the frontend may extend its silence timeout. False on every normal turn.
    isWait: bool
    # True on the turn that emits Buddy's closing sign-off (the interview just
    # finished). `nextQuestion` carries the closing message and the caller
    # renders it as a terminal turn (awaiting interview_complete). False on
    # every mid-interview turn.
    interviewComplete: bool
    # Entities mutated in memory; orchestrator persists them.
    persist: BrainPersistPayload


class BrainStartResult(TypedDict):
    firstQuestion: str
    stageId: str


# Opening city-confirmation loop guard (feedback item #1). M4 runs on the
# opening turn and, via its meta-gate, returns nextQuestionCategory="no" with
# a fixed responseIfNo until the candidate names a usable city (see the M4
# prompt's OPENING CITY CONFIRMATION section). The existing meta-gate holds
# the stage and re-issues responseIfNo — no regex, no re-prompt constant here.
#
# The cap bounds the holds so a candidate who never names a city ("yeah",
# "sure", silence) still advances instead of looping: Buddy asks the city
# question once, re-asks at most MAX_OPENING_REASKS times, then advances
# (logging the city as unclear). The cold first-brain-call latency this adds
# to the opening is bounded by the per-call-type retry cap in BrainLlmClient.
MAX_OPENING_REASKS = 1

# pv2.4 — off-topic / protected-topic detection over M4's one-sentence
# reasoning on META turns (handoff §4.3; keyword list mirrors the Python
# brain orchestrator.py). Word-boundary anchored so ordinary interview
# vocabulary ("what did you personally own…") never counts as a strike.
OFF_TOPIC_REASONING_PATTERN = re.compile(
    r"\b(personal|political|religion|religious|gender|off-topic|protected|sensitive|identity)\b",
    re.IGNORECASE | re.ASCII,
)

# pv2.6 — protected-topic subset of the off-topic pattern (no generic
# 'off-topic' keyword). Feeds the DISTINCT consecutive_protected_topic_count
# counter (brain team confirmed it must be separate from the generic
# off-topic counter, which pv2.4 had aliased). The snapshot passed to M4 is
# taken BEFORE the current turn's increment — prior-turns-only — matching
# the M4 prompt's "count >= 2 AND the current turn is another deflection"
# third-strike rule.
PROTECTED_TOPIC_REASONING_PATTERN = re.compile(
    r"\b(personal|political|religion|religious|gender|protected|sensitive|identity)\b",
    re.IGNORECASE | re.ASCII,
)

# pv2.6 silence/META ladder (handoff §5.6, scoping confirmed by brain team):
# applies to SUBSTANTIVE stages only. Opening keeps its own
# one-reask-then-advance (MAX_OPENING_REASKS); closing uses its own
# closing_meta_turns cap. Empty/silent candidate turns short-circuit before M4
# in this pipeline, so they must increment consecutive_meta_count themselves —
# otherwise stonewalling candidates never escalate (brain team requirement).
# On the 3rd consecutive META (including silences) the stage is skipped with
# a `stage_skip` process-log event instead of holding forever.
MAX_CONSECUTIVE_META_SUBSTANTIVE = 3

# pv2.6 closing Case-4 cap — 2, not the handoff doc's 3 (brain team: "it's
# 2 in code"). Each closing-stage META hold (process question, Case-4
# final-context-plus-question, repeat request) increments closing_meta_turns;
# on the 2nd hold force_close_after_next_answer latches, and the NEXT candidate
# turn — answer or another META — is still evaluated and recorded, then
# closingMessage is spoken verbatim and the interview ends.
MAX_CLOSING_META_TURNS = 2

# Deterministic re-ask when a silent/empty turn holds a substantive stage.
SILENCE_REASK_PREFIX = "I didn't catch that clearly."

# Deterministic re-ask when a silent/empty turn holds the opening stage.
SILENCE_CITY_REASK = "Sorry, I didn't catch that — could you share the city you're currently based in?"

# Default reply on an answer+wait turn when M4 supplied no wording.
_DEFAULT_WAIT_REPLY = "Sure, take your time — let me know when you're ready."

# ── Local additions (improved fidelity mode only) ────────────────────────────
# Stages where the candidate is invited to ask their own questions. On the
# domain track this is `candidate_questions`; on the general track M1 v10's
# `candidateAddendum` ("anything you'd like to add or ask?").
CANDIDATE_QUESTION_STAGE_IDS = frozenset({"candidate_questions", "candidateAddendum"})
# Stages where repeating an earlier answer is normal (greetings, "no
# questions, thanks") and is never treated as a recycled answer.
_NO_REPEAT_CHECK_STAGE_IDS = frozenset({"opening", "closing", "background_intro", *CANDIDATE_QUESTION_STAGE_IDS})
# How many candidate questions Buddy answers before moving on to the close.
MAX_CANDIDATE_QUESTION_REPLIES = 2
# Two off-topic answers in a row on one question: move on instead of holding
# for the third (the general META ladder still caps other holds at 3).
MAX_CONSECUTIVE_OFF_TOPIC_IMPROVED = 2
# Bookkeeping keys kept in `followup_per_stage` (a JSON map only this class
# reads), so no new state column is needed.
_REPEAT_REDIRECT_KEY = "_repeatRedirect:"
_CANDIDATE_QUESTION_KEY = "_candidateQuestionReplies"
_DONT_KNOW_KEY = "_dontKnowStreak"
_SHORTEN_KEY = "_shortened"
_WEAK_ANSWERS_KEY = "_weakAnswers"
_META_REASK_KEY = "_metaReask:"
_ROLE_SUMMARY_KEY = "_roleSummaryGiven"
_OFF_TARGET_KEY = "_offTargetReask:"
_WHAT_IF_KEY = "_whatIf:"  # per stage: its what-if was asked (what_if.py)
# Runs the prepared-follow-up pick beside the live judge (BUDDY_LLM_SPECULATIVE_PROBE_PICK).
_PROBE_PICK_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="buddy-probe-pick")
# How long a turn waits for a pick that was started before the live writer asks instead.
_PROBE_PICK_WAIT_S = 20.0
# The speculative judge (BUDDY_LLM_SPECULATIVE_JUDGE): its own small pool, so a run
# never takes a worker a request needs, and how long a turn waits for a matching
# run that has not finished (it started earlier than a fresh call would).
_SPECULATIVE_JUDGE_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="buddy-spec-judge")
_SPECULATIVE_JUDGE_WAIT_S = 20.0
_EVIDENCE_KEY = "_evidence:"  # per-stage evidence ledger (list of established parts)
# After this many "I don't know" answers in a row the optional stages go.
DONT_KNOW_SHORTEN_AFTER = 3
# From this many weak answers on, the sign-off is neutral (no "really useful").
NEUTRAL_CLOSING_AFTER_WEAK = 4

# JSON columns on alan_interview_states that the orchestrator mutates in place.
_STATE_JSON_COLUMNS = (
    "followup_per_stage",
    "denied_targets",
    "concerns",
    "process_log",
    "classification_chain",
    "persistent_deflection_logged",
    "prior_candidate_mentions",
    "covered_topics",
    "tool_state",
    "ack_state",
)


def _flag_state_json_modified(state: BuddyInterviewState) -> None:
    """Mark the in-place-mutated JSON columns dirty so the caller's save writes
    them (see module docstring)."""
    try:
        from sqlalchemy.orm.attributes import flag_modified
    except Exception:  # pragma: no cover
        return
    for col in _STATE_JSON_COLUMNS:
        try:
            flag_modified(state, col)
        except Exception:
            # Attribute not loaded / transient instance without the key —
            # nothing to flag (a fresh row inserts every column anyway).
            pass


class BrainOrchestrator:
    def __init__(self, evaluator: ResponseEvaluator | None = None, dynamic_followup: DynamicFollowup | None = None) -> None:
        self.evaluator = evaluator or Container.get(ResponseEvaluator)
        self.dynamic_followup = dynamic_followup or Container.get(DynamicFollowup)

    def start(self, session_id: str) -> BrainStartResult:
        plan = self._load_plan(session_id)
        state = self._ensure_state(session_id)
        first_stage = plan["stages"][0]
        # Prepend the M1 warm greeting to the opening turn. The current M1 prompt
        # splits the two: `openingMessage` carries the named greeting ("Hi Alex,
        # thanks for joining.") while `opening.primaryQuestion` is deliberately
        # greeting-free and name-free (exactly "Could you confirm the city you're
        # currently based in?"). Emitting only the primaryQuestion — as this used
        # to — silently dropped the greeting, so the candidate's very first turn
        # was a cold, un-personalised question. Combine them into one turn here,
        # matching the `openingMessage` docstring in types/plan. Fall back to a
        # deterministic warm greeting when the plan omits the field (M1 omission).
        #
        # M1 v10 inverts this: it emits no `openingMessage` at all and instead
        # bakes the welcome INTO `opening.primaryQuestion` ("The opening stage may
        # include a warm welcome and a natural location/current-context question
        # in the same primaryQuestion"). Prepending the deterministic fallback
        # there would double-greet the candidate on their very first turn, so a
        # v10 plan with no explicit openingMessage gets no prefix.
        # A domain plan behaves like v10 here: its first stage
        # (`background_intro`) opens with the greeting already in the
        # primaryQuestion ("Hey Priya — thanks for joining today. To start, …"),
        # so prepending the deterministic fallback would greet twice.
        greeting = js_trim(plan.get("openingMessage") or "") or (
            "" if (is_v10_plan(plan) or is_domain_plan(plan)) else default_opening_message(plan.get("candidateName"))
        )
        # Domain track: `start()` always re-poses stage 0, including on a
        # reconnect after several turns have already run. By then a tool may have
        # been ruled out, so run the same variant + sanitizer pass the advance
        # path uses. On a genuinely fresh session the state is empty and both are
        # no-ops, leaving `primaryQuestion` exactly as M1 wrote it.
        opening_tool_state = _read_tool_state(state)
        first_question_text = (
            sanitize_ruled_out_tool_names(
                select_question_variant(first_stage, opening_tool_state)["text"],
                opening_tool_state,
            )
            if is_domain_plan(plan)
            else _primary(first_stage)
        )
        opening = f"{greeting} {first_question_text}" if greeting else first_question_text
        # Local addition: tell the candidate what the conversation covers before
        # the first question, as the technical track already does. Only before
        # the first answer, so a reconnect later on does not replay it.
        if _improved_fidelity() and state.stage_idx == 0 and not (state.global_followup_count or 0):
            plan_domain = domain_context_from_plan(plan)
            from buddy.services.buddy.brain.question_bank import bank_format_line, is_bank_plan, is_bank_stage

            opening = with_interview_format(
                opening,
                bank_format_line(
                    sum(1 for s in plan.get("stages") or [] if is_bank_stage(s.get("stageId"))),
                    (plan_domain or {}).get("domain"),
                ) if is_bank_plan(plan) else interview_format_line(
                    "domain" if plan_domain else "general",
                    ", ".join((plan_domain or {}).get("applications") or [])
                    or (plan_domain or {}).get("application"),
                    (plan_domain or {}).get("domain"),
                ),
            )
        gated = apply_tone_gate(opening)
        self._warm_up_m4(session_id, is_domain_plan(plan))
        return {"firstQuestion": gated["question"], "stageId": first_stage["stageId"]}

    def _warm_up_m4(self, session_id: str, domain: bool) -> None:
        """Lever L2 / C4: prefill this session's M4 system prompt on the live LLM
        server while the candidate hears the first question, so the first turn
        hits the prompt cache. Off unless BUDDY_LLM_WARM_UP; never fails start()."""
        try:
            if not get_properties().llm.warm_up:
                return
            warm_up = getattr(self.evaluator, "warm_up", None)
            if warm_up is None:
                return
            with db_session() as s:
                track_challenge_id = s.execute(
                    select(BuddyInterviewSession.track_challenge_id)
                    .where(BuddyInterviewSession.id == session_id)
                    .limit(1)
                ).scalar_one_or_none()
            warm_up(track_challenge_id, domain)
        except Exception as err:  # noqa: BLE001
            logger.warning("[BrainOrchestrator] M4 warm-up skipped %s: %s", {"sessionId": session_id}, err)

    def preload(self, session_id: str) -> dict:
        """Public hook so the orchestrator can load plan + state ahead of the
        candidate-turn save. The returned objects are passed back via
        `preloadedPlan` / `preloadedState` and `advance()` skips its own
        internal load when they're present."""
        plan = self._load_plan(session_id)
        state = self._ensure_state(session_id)
        return {"plan": plan, "state": state}

    def advance(self, args: BrainAdvanceArgs) -> BrainAdvanceResult:
        result = self._advance(args)
        persist = result.get("persist") or {}
        state = persist.get("state")
        if state is not None:
            _flag_state_json_modified(state)
        return result

    def _advance(self, args: BrainAdvanceArgs) -> BrainAdvanceResult:
        session_id: str = args["sessionId"]
        t_start = _now_ms()
        t_prev = [t_start]

        def mark(step: str, extra: Optional[dict] = None) -> None:
            now = _now_ms()
            ctx = {"step": step, "ms": now - t_prev[0], "sinceStart": now - t_start, "sessionId": session_id}
            if extra:
                ctx.update(extra)
            logger.info("[utterance-perf] %s %s", step, ctx)
            t_prev[0] = now

        # Plan + state: prefer caller-preloaded copies. Falls back to the
        # internal load when the caller didn't preload (legacy paths / tests).
        preloaded = js_truthy(args.get("preloadedPlan")) and js_truthy(args.get("preloadedState"))
        if preloaded:
            plan: dict = args["preloadedPlan"]  # type: ignore[assignment]
            state: BuddyInterviewState = args["preloadedState"]  # type: ignore[assignment]
        else:
            plan = self._load_plan(session_id)
            state = self._ensure_state(session_id)
        mark("brain.advance.loadPlanAndStateParallel", {"preloaded": preloaded})
        session = args.get("session")
        candidate_turn: BuddyInterviewTurn = args["candidateTurn"]
        preloaded_recent_turns = args.get("preloadedRecentTurns")
        # Prompt selection is challenge-scoped + active/latest at runtime (no
        # version pinning): PromptStore resolves this to the challenge and loads
        # the right prompt + model per step, so providers can differ per step.
        track_challenge_id = getattr(session, "track_challenge_id", None) if session is not None else None
        deep_mode = bool(EVAL_CONFIG["feature_flags"]["deep_followup_enabled"])
        # Domain track, read off the plan rather than re-resolved from challenge
        # config: the plan is already loaded and the pair cannot drift
        # mid-interview.
        plan_domain = domain_context_from_plan(plan)
        # Domain tool memory for this session. Read once here, mutated after the
        # M4 call, written back on the persist payload — so a ruleout the
        # candidate stated at Q3 still governs which variant Q9 speaks.
        tool_state: dict = _read_tool_state(state)
        stages: list[dict] = plan["stages"]

        # ── 0. pv2.4 RESUME FROM ANSWERED PAUSE (handoff §4.5) ───────────────────
        # A prior turn was answer-plus-wait: the answer was already evaluated,
        # the next question (or the closing sign-off, when stage_idx was pushed
        # past the last stage) was peeked and queued in
        # pending_next_question_text, and Buddy spoke only a wait acknowledgement.
        # Whatever the candidate says now ("I'm back", "next question please", or
        # any further content), Buddy speaks the queued item DIRECTLY —
        # deterministic, no M4 call — so the resume can never loop into "please
        # continue when you're ready", and the candidate is never asked to repeat
        # an already-completed answer.
        if state.mode == "waitingAfterAnsweredPause" and state.pending_next_question_text:
            # Silence / empty transcript while the candidate is away (VAD noise
            # chunks): hold — speak nothing, change nothing. Only a turn with
            # actual words resumes. isWait=true keeps the frontend's extended
            # silence timeout alive.
            resume_text = js_trim((candidate_turn.content_text if candidate_turn is not None else None) or "")
            if len(resume_text) == 0:
                mark("brain.advance.answerPlusWaitSilenceHold", {})
                return {
                    "nextQuestion": None,
                    "nextStageId": None,
                    "branchFired": "answer_plus_wait_silence_hold",
                    "dynamic": False,
                    "classification": None,
                    "evaluation": None,
                    "isWait": True,
                    "interviewComplete": False,
                    "persist": {"evalRow": None, "state": state, "candidateTurn": candidate_turn},
                }
            # Queued text was stored post-tone-gate; the gate is idempotent so
            # re-applying here is a harmless safety net. Same for the tool sweep,
            # which the queueing turn already ran — except on a row queued by a
            # process that predates this change.
            queued = apply_tone_gate(
                sanitize_ruled_out_tool_names(state.pending_next_question_text, tool_state)
                if plan_domain
                else state.pending_next_question_text
            )["question"]
            resumed_stage = stages[state.stage_idx] if 0 <= state.stage_idx < len(stages) else None
            # stage_idx past the plan end ⇒ the queued item is the closing
            # sign-off queued by the closing-stage answer+wait branch.
            is_closing_signoff = resumed_stage is None
            state.pending_next_question_text = None
            state.mode = "waitingForAnswer"
            state.active_question_text = None if is_closing_signoff else queued
            state.previous_question_answered = 0
            state.consecutive_meta_count = 0
            state.consecutive_pause_count = 0
            state.consecutive_off_topic_count = 0
            # Reviewer visibility on the transcript: the resume turn is a runtime
            # signal, not an evaluated answer (the pre-pause answer already got
            # its eval row) — stash a meta marker instead of a classification.
            payload = dict(candidate_turn.classification_payload or {})
            payload["meta"] = {"resumedFromAnsweredPause": True}
            candidate_turn.classification_payload = payload
            mark("brain.advance.answerPlusWaitResume", {"isClosingSignoff": is_closing_signoff})
            return {
                "nextQuestion": queued,
                "nextStageId": "closing" if is_closing_signoff else resumed_stage["stageId"],  # type: ignore[index]
                "branchFired": "closingMessage" if is_closing_signoff else "answer_plus_wait_resume",
                "dynamic": False,
                "classification": None,
                "evaluation": None,
                "isWait": False,
                "interviewComplete": is_closing_signoff,
                "persist": {"evalRow": None, "state": state, "candidateTurn": candidate_turn},
            }

        current_stage = stages[state.stage_idx] if 0 <= state.stage_idx < len(stages) else None
        if not current_stage:
            # Plan exhausted before this turn — no evaluation, no state mutation,
            # but the orchestrator still needs a persist payload so it can run
            # the consolidated transaction (candidate-turn INSERT, etc.).
            return self._complete(None, {"evalRow": None, "state": state, "candidateTurn": candidate_turn})

        last_question_turn: Optional[BuddyInterviewTurn] = args.get("lastInterviewerTurn")
        candidate_answer = js_trim((candidate_turn.content_text if candidate_turn is not None else None) or "")
        asked_question = js_trim((last_question_turn.content_text if last_question_turn is not None else None) or "")
        current_stage_id: str = current_stage["stageId"]
        current_stage_type = current_stage.get("stageType")

        # ── 1. EVALUATE (substantive stages + the opening city turn) ─────────────
        # One M4 call per turn (the `m4_evaluator_fast` prompt), returning the
        # branching fields the decision below needs.
        evaluation: Optional[dict] = None
        evaluation_latency_ms = 0
        evaluation_tokens = {"input": 0, "output": 0}
        evaluation_repaired = False
        # The prepared-follow-up pick, started beside the judge when
        # BUDDY_LLM_SPECULATIVE_PROBE_PICK is on (see `_start_probe_pick`).
        probe_future: Optional[Future] = None
        # pv2.4 — one-sentence reasoning from the 9-field M4 prompt. Consumed
        # in-memory only, for the off-topic/protected-topic counter detection
        # below; never persisted.
        fast_eval_reasoning = ""
        # Set by the silence branch; the meta-request path passes it on (and
        # recounts it itself), so it must exist on every path. Without these two,
        # every meta reply ("can you repeat that?", "one moment", no city named
        # at the opening) crashed the turn with a 500.
        opening_reasks = 0
        # Same for the persist payload: the meta-request path takes it and hands it
        # back unchanged when it falls through; every later path builds its own.
        persist = None
        # M4 v13 bookkeeping for this turn (None on the legacy and domain paths):
        # the directives sent to the prompt, the post-processed ack, and the
        # hydrated per-session ack state the §3-ack prepend promotes into.
        v13_turn: Optional[dict] = None  # {directives, post, ackState}
        # pv2.4 Checkpoint 7 (handoff §4.6): closing now flows through M4 like
        # every substantive stage, so a candidate question / pause request /
        # off-topic ask at the wrap-up turn is META-held instead of silently
        # dropped. Only OPENING keeps its extra deterministic path (BC-032
        # location-mismatch detector) — it still runs M4 for the city gate.
        if (
            current_stage_type == "substantive" or current_stage_id == "opening" or current_stage_id == "closing"
        ) and len(candidate_answer) > 0:
            # Per-track M4 input.
            #   Domain track: the compact context (candidate/role header + recent
            #   tail) the m4_domain prompt reads for its ack anchor.
            #   General track — M4 v13 (brain handoff 2026-09-24, the current
            #   `m4_evaluator_fast` prompt): the orchestrator decides the ack SHAPE,
            #   the legal connector openers, the nod phrase and the opening variant
            #   (M4V13AckPlanner, the port of the brain team's orchestrator_m4v13.py)
            #   and the prompt writes the words. v13 has no rules for the pv2.6
            #   transcript / mentions / recall / re-pose lines, so that block and
            #   its per-turn full-transcript read are gone; the payload carries a
            #   short structured tail instead.
            evaluator_args, ack_state, ack_plan = self._build_evaluator_args(
                session_id=session_id, plan=plan, state=state, current_stage=current_stage,
                candidate_turn=candidate_turn, last_question_turn=last_question_turn,
                preloaded_recent_turns=preloaded_recent_turns, candidate_answer=candidate_answer,
                asked_question=asked_question, track_challenge_id=track_challenge_id,
                deep_mode=deep_mode, plan_domain=plan_domain, tool_state=tool_state,
                mark=mark,
            )
            if ack_state is not None:
                # Written onto `state` now: every return path below persists this
                # same object, and record/promote mutate it in place.
                state.ack_state = ack_state
            speculated = self._take_speculative_judge(session_id, evaluator_args)
            if speculated is not None:
                fast, spec_pick = speculated
                if spec_pick is not None:
                    probe_future = Future()
                    probe_future.set_result(spec_pick)
                mark("brain.advance.speculativeJudgeUsed", {"pickReady": spec_pick is not None})
            else:
                probe_future = self._start_probe_pick(
                    session_id, plan, current_stage, current_stage_id, candidate_answer, track_challenge_id,
                )
                fast = self.evaluator.evaluate_fast(evaluator_args)  # type: ignore[arg-type]
            fast_eval = fast["evaluation"]
            # General track: run the v13 safety overrides + validator over the ack
            # the model wrote, and open this turn's ack-rhythm record. The record
            # is a provisional `skip` until the ack is actually prepended at
            # §3-ack, which promotes it — the META hold, answer+wait and closing
            # sign-off paths return before that and never speak the ack, so the
            # CAP / GAP / nod rotation must not count it on those turns.
            acknowledgement = fast_eval.get("acknowledgement")
            if ack_state is not None and ack_plan is not None:
                fast_ack = fast.get("ack")
                post: M4V13AckResult = post_process_m4_v13_ack(
                    {
                        "directives": ack_plan,
                        "evaluation": fast_eval,
                        "rawAck": fast_ack["rawAck"] if js_truthy(fast_ack) else None,
                    }
                )
                record_m4_v13_ack_turn(ack_state, {"shape": "skip", "ack": ""})
                v13_turn = {"directives": ack_plan, "post": post, "ackState": ack_state}
                acknowledgement = post["ack"] or None
                logger.info(
                    "[brain/m4v13] ack decided %s",
                    {
                        "sessionId": session_id,
                        "stageId": current_stage_id,
                        "preferredShape": ack_plan["preferredAckShape"],
                        "modelShape": fast_ack.get("chosenShape") if fast_ack is not None else None,
                        "finalShape": post["shape"],
                        "heuristic": ack_plan["heuristicState"],
                        "turnState": post["turnState"],
                        "connectorsAvailable": len(ack_plan["availableConnectors"]),
                        "corrected": post["corrected"],
                        "llmUsable": fast_ack is not None,
                        "rawAck": fast_ack.get("rawAck") if fast_ack is not None else None,
                        "ack": post["ack"],
                        "ackReasoning": fast_ack.get("ackReasoning") if fast_ack is not None else None,
                    },
                )
            # Widen the M4 result into the in-memory Evaluation shape (identical
            # minus `reasoning`, which stays local to this function).
            evaluation = {
                "nextQuestionCategory": fast_eval.get("nextQuestionCategory"),
                "responseIfNo": fast_eval.get("responseIfNo"),
                "isWait": fast_eval.get("isWait"),
                "classification": fast_eval.get("classification"),
                "confidence": fast_eval.get("confidence"),
                "needsFollowup": fast_eval.get("needsFollowup"),
                "followupHint": fast_eval.get("followupHint"),
                "acknowledgement": acknowledgement,
            }
            if fast_eval.get("answeredQuestion") is not None:
                evaluation["answeredQuestion"] = fast_eval.get("answeredQuestion")
            if _improved_fidelity() and fast_eval.get("dims"):
                # Local addition: the model's six-part assessment, combined by
                # code into the final label and follow-up focus, with the stage's
                # evidence ledger so nothing already shown is asked for again.
                ledger_key = f"{_EVIDENCE_KEY}{current_stage_id}"
                established = set((state.followup_per_stage or {}).get(ledger_key) or [])
                evaluation, assessment_notes = assess_answer(
                    evaluation, fast_eval.get("dims"), domain=bool(plan_domain), stage_id=current_stage_id or "",
                    depth_remaining=self._remaining_depth(state, current_stage, deep_mode), question=asked_question or "",
                    established=established,
                )
                gained = evidence_established_by(fast_eval.get("dims"))
                if gained - established:
                    if state.followup_per_stage is None:
                        state.followup_per_stage = {}
                    state.followup_per_stage[ledger_key] = sorted(established | gained)
                if assessment_notes:
                    mark("brain.advance.assessment", {"stageId": current_stage_id, "changes": assessment_notes,
                                                      "dims": fast_eval.get("dims")})
            evaluation_latency_ms = fast["latencyMs"]
            evaluation_tokens = {"input": fast["inputTokens"], "output": fast["outputTokens"]}
            evaluation_repaired = fast["repaired"]
            fast_eval_reasoning = fast_eval.get("reasoning") or ""
            # Domain track: record what this answer said about the job's tools
            # BEFORE the next question is chosen, so a ruleout stated on this very
            # turn reroutes the very next stage rather than one stage later.
            if plan_domain:
                before_ruleouts = len(tool_state["ruledOut"])
                # One entry per job tool the question referenced. A single answer
                # can rule out several at once — "I haven't worked inside Oracle
                # E-Business Suite or Oracle Financials" is two — and each folds
                # into session state independently.
                for status in fast_eval["toolStatuses"]:
                    tool_state = apply_tool_status(tool_state, status, current_stage_id, current_stage)
                # Written onto `state` here rather than further down: several
                # paths below (answer+wait hold, end-of-plan completion, META
                # holds) return early with this same state object as their
                # persist payload, and a ruleout that is not saved is the bug this
                # change set exists to fix.
                _write_tool_state(state, tool_state)
                if len(tool_state["ruledOut"]) > before_ruleouts:
                    logger.info(
                        "[brain/domain] tool ruled out; later stages reroute to the generic variant %s",
                        {
                            "sessionId": session_id,
                            "stageId": current_stage_id,
                            "ruledOut": [
                                {"jobTool": r.get("jobTool"), "replacement": r.get("replacement")}
                                for r in js_object_values(tool_state["ruledOut"])
                            ],
                            "confirmedTools": tool_state.get("confirmedTools"),
                        },
                    )
            mark(
                "brain.advance.evaluatorM4",
                {
                    "evaluatorLatencyMs": fast["latencyMs"],
                    "inputTokens": fast["inputTokens"],
                    "outputTokens": fast["outputTokens"],
                    # Prompt-cache diagnostics — non-zero `cacheReadInputTokens` =
                    # hit (cheap, fast); non-zero `cacheCreationInputTokens` = miss
                    # (re-tokenized the system block, slower).
                    "cacheReadInputTokens": fast.get("cacheReadInputTokens"),
                    "cacheCreationInputTokens": fast.get("cacheCreationInputTokens"),
                    "classification": evaluation["classification"],
                    # Diagnostic (feedback item #2): is M4 emitting
                    # `acknowledgement`? If this logs null/empty on ANSWER turns,
                    # the m4_evaluator_fast DB prompt isn't the v2 9-field schema
                    # (or the model omitted the field); the orchestrator prepend
                    # has nothing to add. Non-null here but no bridge in the UI
                    # would instead point at the prepend/tone-gate.
                    "acknowledgement": evaluation["acknowledgement"],
                    "nextQuestionCategory": fast_eval.get("nextQuestionCategory"),
                    "repaired": fast["repaired"],
                    "ackShape": v13_turn["post"]["shape"] if v13_turn else None,
                },
            )
        elif len(candidate_answer) == 0 and (current_stage_type == "substantive" or current_stage_id == "opening"):
            # ── pv2.6 SILENCE handling (handoff §5.6 + brain team scoping) ─────────
            # Empty/silent turns short-circuit before M4 in this pipeline, so the
            # META ladder must be fed here or stonewalling candidates never
            # escalate. Previously an empty answer silently ADVANCED the stage —
            # now it holds and re-asks, and on the 3rd consecutive META (silences
            # included) the substantive stage is skipped. Opening keeps its own
            # one-reask-then-advance cap (same counter the M4 city gate uses).
            # Closing is excluded (falls to the plain skip below → the existing
            # advance path speaks the closing sign-off).
            is_opening_silence = current_stage_id == "opening"
            opening_reasks = (state.followup_per_stage.get("opening") or 0) if is_opening_silence else 0
            state.consecutive_meta_count = (state.consecutive_meta_count or 0) + 1
            ladder_skip = not is_opening_silence and state.consecutive_meta_count >= MAX_CONSECUTIVE_META_SUBSTANTIVE
            opening_force_advance = is_opening_silence and opening_reasks >= MAX_OPENING_REASKS
            if not ladder_skip and not opening_force_advance:
                if is_opening_silence:
                    state.followup_per_stage["opening"] = opening_reasks + 1
                open_text = js_trim(state.active_question_text or "") or asked_question or _primary(current_stage)
                silence_reply = SILENCE_CITY_REASK if is_opening_silence else f"{SILENCE_REASK_PREFIX} {open_text}"
                payload = dict(candidate_turn.classification_payload or {})
                payload["meta"] = {"silenceHold": True}
                candidate_turn.classification_payload = payload
                persist = self._build_persist_payload(
                    args,
                    current_stage,
                    None,  # no evaluation — no eval row, classification untouched
                    0,
                    {"input": 0, "output": 0},
                    False,
                    "meta",
                    state,
                )
                mark(
                    "brain.advance.silenceHold",
                    {"stageId": current_stage_id, "consecutiveMetaCount": state.consecutive_meta_count},
                )
                return {
                    "nextQuestion": apply_tone_gate(silence_reply)["question"],
                    "nextStageId": current_stage_id,
                    "branchFired": "silence_hold",
                    "dynamic": False,
                    "classification": None,
                    "evaluation": None,
                    "isWait": False,
                    "interviewComplete": False,
                    "persist": persist,
                }
            # Ladder cap (or opening re-ask cap) reached — stop holding and let the
            # normal advance flow below move to the next stage. evaluation is None
            # so _decide_next returns {kind:'advance'} with no ack and no eval row.
            log = state.process_log or []
            log.append(
                {
                    "phase": "stage_skip",
                    "reason": "opening_silence_cap" if is_opening_silence else "consecutive_meta_count_>=3",
                    "stageId": current_stage_id,
                    "ts": _now_iso(),
                }
            )
            state.process_log = log[-256:]
            state.consecutive_meta_count = 0
            state.consecutive_pause_count = 0
            state.consecutive_off_topic_count = 0
            state.consecutive_protected_topic_count = 0
            mark("brain.advance.silenceLadderSkip", {"stageId": current_stage_id, "opening": is_opening_silence})
        else:
            mark(
                "brain.advance.evaluatorSkipped",
                {"stageType": current_stage_type, "answerLen": len(candidate_answer)},
            )

        # ── 1-memory. Local addition (improved mode): conversation memory ────────
        # Everything said so far in this session, so Buddy can tell a recycled
        # answer from a new one, never asks the same question a third time, and
        # skips a planned question the candidate has already answered. One
        # indexed read; the candidate turn being answered is not saved yet, so
        # `answers` holds earlier answers only.
        improved = _improved_fidelity()
        history: Optional[dict] = (
            self._session_history(session_id) if improved and len(candidate_answer) > 0 else None
        )
        repeated_answer = False
        # Opening city question (general track): the location checks in scoring
        # depend on it, so code — not the model's judgement of the reply —
        # decides whether a place was named. One re-ask (the opening re-ask cap
        # below still applies), then the interview moves on.
        if (
            history is not None
            and evaluation is not None
            and current_stage_id == "opening"
            and not plan_domain
            and evaluation.get("nextQuestionCategory") == "yes"
            and not mentions_location(candidate_answer)
            and "city" in (asked_question or "").lower()
        ):
            evaluation = {**evaluation, "nextQuestionCategory": "no", "responseIfNo": CITY_REASK, "isWait": False}
            mark("brain.advance.openingCityNotNamed", {})
        if (
            history is not None
            and evaluation is not None
            and current_stage_id in CANDIDATE_QUESTION_STAGE_IDS
            and declines_questions(candidate_answer)
            and not asks_a_question(candidate_answer)
        ):
            # "No more questions, thanks" closes the candidate's turn. Code, not
            # the model, decides it: the live model sometimes held it as a
            # repeat request, and Buddy then re-read its last reply or said "Let
            # me ask that again" (live run 4).
            if evaluation.get("nextQuestionCategory") == "no":
                mark("brain.advance.candidateDeclinedQuestions", {"stageId": current_stage_id})
            evaluation = {**evaluation, "nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
                          "classification": "specific", "needsFollowup": False, "acknowledgement": None}
        if history is not None and evaluation is not None:
            # Candidate questions: answer honestly instead of moving straight to
            # the sign-off, and invite another question (twice at most).
            if current_stage_id in CANDIDATE_QUESTION_STAGE_IDS and asks_a_question(candidate_answer):
                replies = int(state.followup_per_stage.get(_CANDIDATE_QUESTION_KEY) or 0)
                if replies < MAX_CANDIDATE_QUESTION_REPLIES:
                    state.followup_per_stage[_CANDIDATE_QUESTION_KEY] = replies + 1
                    answered = {**evaluation, "nextQuestionCategory": "yes", "isWait": False, "needsFollowup": False}
                    if answered.get("classification") == "unclear":
                        answered["classification"] = "specific"
                    answered["acknowledgement"] = None
                    cq_payload = dict(candidate_turn.classification_payload or {})
                    cq_payload["meta"] = {"candidateQuestion": True}
                    candidate_turn.classification_payload = cq_payload
                    state.active_question_text = "Is there anything else you'd like to ask?"
                    state.previous_question_answered = 0
                    state.mode = "waitingForAnswer"
                    # Candidate questions are not graded: no eval row for them.
                    persist = self._build_persist_payload(
                        args, current_stage, None, evaluation_latency_ms, evaluation_tokens,
                        evaluation_repaired, "candidate_question_reply", state,
                    )
                    faq, jd = self._role_info(session, track_challenge_id)
                    info = answer_from_role_info(candidate_answer, faq, jd)
                    # The job-description summary is given once; a second role
                    # question gets the honest "I'll pass that on" instead of the
                    # same paragraph again.
                    if info and info.startswith("Here's what the role description says"):
                        if state.followup_per_stage.get(_ROLE_SUMMARY_KEY):
                            info = None
                        else:
                            state.followup_per_stage[_ROLE_SUMMARY_KEY] = 1
                    reply_text = candidate_question_reply(info, first=replies == 0)
                    mark("brain.advance.candidateQuestionReply", {
                        "stageId": current_stage_id, "replies": replies + 1, "answeredFromRoleInfo": bool(info),
                    })
                    return {
                        "nextQuestion": apply_tone_gate(reply_text)["question"],
                        "nextStageId": current_stage_id,
                        "branchFired": "candidate_question_reply",
                        "dynamic": False,
                        "classification": answered["classification"],
                        "evaluation": answered,
                        "isWait": False,
                        "interviewComplete": False,
                        "persist": persist,
                    }

            checkable = current_stage_type == "substantive" and current_stage_id not in _NO_REPEAT_CHECK_STAGE_IDS
            # Off-target answer: about a different question, or only part of it.
            # It is not graded as a good answer; the stage's evasive follow-up
            # (or a re-ask) puts the actual question to the candidate again.
            # A "specific" answer to the wrong question is always downgraded; a
            # weak one that missed ("no") or half-missed ("partly") the question
            # is re-asked once per stage, then the interview moves on.
            reask_key = f"{_OFF_TARGET_KEY}{current_stage_id}"
            if (
                checkable
                and evaluation.get("nextQuestionCategory") == "yes"
                and not is_dont_know(candidate_answer)
                and off_target_reask(evaluation.get("answeredQuestion"), evaluation.get("classification"),
                                     bool(state.followup_per_stage.get(reask_key)))
            ):
                state.followup_per_stage[reask_key] = int(state.followup_per_stage.get(reask_key) or 0) + 1
                evaluation = {
                    **evaluation,
                    "classification": "evasive",
                    "needsFollowup": True,
                    "followupHint": "The answer was about something else; ask the original question again, more simply.",
                    "acknowledgement": None,
                }
                mark("brain.advance.offTargetAnswer",
                     {"stageId": current_stage_id, "answered": evaluation.get("answeredQuestion")})
            # "I don't know" / "I haven't done that": an honest non-answer. It is
            # recorded as such and the interview moves on — no follow-up, no
            # "you said that earlier", no acknowledgement. Three in a row and the
            # optional stages are dropped so a candidate out of their depth is
            # not walked through every remaining question.
            if checkable and (is_dont_know(candidate_answer) or (
                    evaluation.get("dontKnow") and len(candidate_answer.split()) <= 20)):
                streak = int(state.followup_per_stage.get(_DONT_KNOW_KEY) or 0) + 1
                state.followup_per_stage[_DONT_KNOW_KEY] = streak
                if streak >= DONT_KNOW_SHORTEN_AFTER and not state.followup_per_stage.get(_SHORTEN_KEY):
                    state.followup_per_stage[_SHORTEN_KEY] = 1
                    short_log = state.process_log or []
                    short_log.append({"phase": "interview_shortened", "reason": "consecutive_dont_know",
                                      "stageId": current_stage_id, "ts": _now_iso()})
                    state.process_log = short_log[-256:]
                evaluation = {
                    "nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
                    "classification": "insufficient" if plan_domain else "tooGeneric", "confidence": 0.9,
                    "needsFollowup": False, "followupHint": "Said they do not know or have not done this.",
                    "acknowledgement": None,
                }
                if _improved_fidelity():
                    # A non-answer is the rubric's 1 ("missing"); without a score the
                    # question read as never asked in the per-question results.
                    evaluation = {**evaluation, "dontKnow": True, "answerScore": 1}
                repeated_answer = True  # same bookkeeping: recorded here, no acknowledgement
                chain = state.classification_chain or {}
                chain.setdefault(current_stage_id, []).append(evaluation["classification"])
                state.classification_chain = chain
                mark("brain.advance.dontKnowAdvance", {"stageId": current_stage_id, "streak": streak})
            elif checkable:
                state.followup_per_stage[_DONT_KNOW_KEY] = 0

            # Recycled answer: the candidate gave (almost) the same answer to an
            # earlier, different question. Say so once and ask again, more
            # pointedly; the second time, record a non-answer and move on.
            # "I don't know" answers are never counted as recycled.
            repeated_of = (
                find_repeated_answer(candidate_answer, [a for a in history["answers"] if not is_dont_know(a)])
                if checkable and not repeated_answer
                else None
            )
            if repeated_of is not None:
                repeated_answer = True
                non_answer = {
                    "nextQuestionCategory": "yes",
                    "responseIfNo": None,
                    "isWait": False,
                    "classification": "insufficient" if plan_domain else "tooGeneric",
                    "confidence": 0.9,
                    "needsFollowup": False,
                    "followupHint": "Repeated an earlier answer instead of answering this question.",
                    "acknowledgement": None,
                }
                if _improved_fidelity():
                    non_answer["answerScore"] = 1  # an earlier answer reused here answers nothing new
                redirect_key = f"{_REPEAT_REDIRECT_KEY}{current_stage_id}"
                redirects = int(state.followup_per_stage.get(redirect_key) or 0)
                open_question = strip_leading_ack(js_trim(state.active_question_text or "") or asked_question)
                can_redirect = (
                    redirects == 0
                    and bool(open_question)
                    and count_similar_questions(open_question, history["questions"]) < 2
                )
                repeat_log = state.process_log or []
                repeat_log.append(
                    {"phase": "repeated_answer", "stageId": current_stage_id, "redirected": can_redirect, "ts": _now_iso()}
                )
                state.process_log = repeat_log[-256:]
                state.consecutive_meta_count = 0
                state.consecutive_off_topic_count = 0
                chain = state.classification_chain or {}
                chain.setdefault(current_stage_id, []).append(non_answer["classification"])
                state.classification_chain = chain
                if can_redirect:
                    state.followup_per_stage[redirect_key] = 1
                    self._bump_stage_depth(state, current_stage_id)
                    lead = REPEAT_REDIRECTS[(state.global_followup_count or 0) % len(REPEAT_REDIRECTS)]
                    reask = apply_tone_gate(
                        sanitize_ruled_out_tool_names(open_question, tool_state) if plan_domain else open_question
                    )["question"]
                    state.active_question_text = reask
                    state.previous_question_answered = 0
                    state.mode = "waitingForAnswer"
                    self._apply_candidate_turn_classification(candidate_turn, non_answer)
                    persist = self._build_persist_payload(
                        args, current_stage, non_answer, evaluation_latency_ms, evaluation_tokens,
                        evaluation_repaired, "repeat_redirect", state,
                    )
                    mark("brain.advance.repeatedAnswerRedirect", {"stageId": current_stage_id})
                    return {
                        "nextQuestion": f"{lead} {reask}",
                        "nextStageId": current_stage_id,
                        "branchFired": "repeat_redirect",
                        "dynamic": False,
                        "classification": non_answer["classification"],
                        "evaluation": non_answer,
                        "isWait": False,
                        "interviewComplete": False,
                        "persist": persist,
                    }
                self._push_concern(
                    state,
                    {
                        "stageId": current_stage_id,
                        "classification": "repeatedAnswer",
                        "importance": "medium",
                        "text": f"Repeated an earlier answer instead of answering the {current_stage_id} question.",
                        "createdAt": _now_iso(),
                    },
                )
                # Falls through: no follow-up, so the normal flow below advances
                # to the next stage (and the classification chain above is not
                # appended a second time — see 1c).
                evaluation = non_answer
                mark("brain.advance.repeatedAnswerAdvance", {"stageId": current_stage_id})

        # Local addition: "No more questions, thanks" on the candidate-questions
        # stage is not an answer to grade — no eval row, no label, no
        # acknowledgement; the interview simply moves to the sign-off.
        if (
            improved
            and evaluation is not None
            and current_stage_id in CANDIDATE_QUESTION_STAGE_IDS
            and evaluation.get("nextQuestionCategory") == "yes"
            and len(candidate_answer) > 0
        ):
            evaluation = None
            mark("brain.advance.candidateQuestionsNotGraded", {"stageId": current_stage_id})

        # ── 1a-meta. META-REQUEST short-circuit (live evaluator STEP 1) ──────────
        # The live evaluator decides, before classifying, whether the turn is a
        # real answer or a conversational meta-request (asking to repeat, take a
        # moment, "someone's at the door", asking what we meant). For a
        # meta-request it sets nextQuestionCategory='no' + a one-sentence
        # responseIfNo. We HOLD the current stage — no advance, no follow-up
        # budget spend, no eval row, no classification — and re-issue
        # responseIfNo as Buddy's reply. isWait (explicit pause) is surfaced so the
        # frontend can extend its silence timeout. Real answers (including polite
        # refusals, which classify as evasive) carry nextQuestionCategory='yes'
        # and fall through to the normal flow below.
        if evaluation and evaluation["nextQuestionCategory"] == "no" and len(candidate_answer) > 0:
            meta_result, evaluation, persist = self._handle_meta_request(
                args, asked_question, candidate_answer, candidate_turn, current_stage, current_stage_id, current_stage_type, evaluation, evaluation_latency_ms, evaluation_repaired, evaluation_tokens, fast_eval_reasoning, improved, mark, opening_reasks, persist, plan, stages, state,
            )
            if meta_result is not None:
                return meta_result

        # ── 1b. Opening identity-mismatch override (BC-032, pv2.2) ───────────────
        # Allows the opening stage to take exactly one follow-up despite
        # depthBudget=0 when the candidate's stated location doesn't match the
        # resume's current_location. Latched via opening_mismatch_handled.
        opening_override = False
        if (
            deep_mode
            and current_stage_id == "opening"
            and not state.opening_mismatch_handled
            and len(candidate_answer) > 0
            and session is not None
        ):
            mismatch = self._detect_opening_location_mismatch(candidate_answer, session)
            if mismatch:
                opening_override = True
                state.opening_mismatch_handled = 1
                # Synthesise an evaluation so _decide_next / persistence treat this
                # turn as a substantive one that needs a follow-up.
                evaluation = {
                    "nextQuestionCategory": "yes",
                    "responseIfNo": None,
                    "isWait": False,
                    "classification": "inconsistent",
                    "confidence": 0.6,
                    "needsFollowup": True,
                    "followupHint": mismatch,
                    "acknowledgement": None,
                }
                # Reviewer-visible concern. Pushed directly (the evaluation carries
                # no concern field) — latched behind opening_mismatch_handled above,
                # so it can only ever be recorded once per session.
                self._push_concern(
                    state,
                    {
                        "stageId": current_stage_id,
                        "classification": "inconsistent",
                        "importance": "high",
                        "text": f"Identity/location mismatch from opening — {mismatch}",
                        "createdAt": _now_iso(),
                    },
                )

        # ── 1b2. pv2.4 counter reset on real answers (handoff §4.3) ──────────────
        # Any nqc=yes turn (including answer-plus-wait and the synthesised
        # opening-override evaluation) clears the META/pause/off-topic streaks
        # and marks the active question answered. When a new question is spoken
        # later in this same call, previous_question_answered flips back to 0 —
        # it stays 1 only across an answer+wait hold, which is exactly the
        # signal M4's resume rules key on.
        if evaluation and evaluation["nextQuestionCategory"] == "yes":
            state.consecutive_meta_count = 0
            state.consecutive_pause_count = 0
            state.consecutive_off_topic_count = 0
            state.consecutive_protected_topic_count = 0
            state.previous_question_answered = 1
            # pv2.6 whole-interview memory (handoff §5.3) — harvest recall-worthy
            # mentions from this real answer. They surface to M4 as
            # `mentionsBlock` from the NEXT turn onward (this turn's context was
            # built above, pre-harvest, which is the intended "prior mentions"
            # semantics). Employer anchors come from the plan's stage targetClaims.
            found = extract_mentions(
                candidate_answer,
                [s.get("targetClaim") for s in stages if s.get("targetClaim")],
            )
            if len(found) > 0:
                state.prior_candidate_mentions = merge_mentions(state.prior_candidate_mentions, found)

        # Local addition: the question's what-if was asked, so this answers it.
        # Whatever the answer, the interview moves on after it, and it does not
        # count as a weak answer (the question itself was answered well).
        after_what_if = bool((state.followup_per_stage or {}).get(f"{_WHAT_IF_KEY}{current_stage_id}"))

        # Local addition: count weak answers for the sign-off (see the closing).
        if improved and not after_what_if and evaluation and evaluation.get("nextQuestionCategory") == "yes" and (
            current_stage_type == "substantive" and current_stage_id not in CANDIDATE_QUESTION_STAGE_IDS
        ) and evaluation.get("classification") not in GOOD_CLASSIFICATIONS:
            state.followup_per_stage[_WEAK_ANSWERS_KEY] = int(state.followup_per_stage.get(_WEAK_ANSWERS_KEY) or 0) + 1

        # ── 1c. Track classification chain (per-stage) ───────────────────────────
        # (A recycled answer was already recorded in 1-memory.)
        if evaluation and not repeated_answer:
            chain = state.classification_chain or {}
            lst = chain.get(current_stage_id) or []
            lst.append(evaluation["classification"])
            chain[current_stage_id] = lst
            state.classification_chain = chain

        # ── 1d. Persistent-deflection logging (BC-018 broadened in pv2.0) ────────
        # Any same-stage chain with >=3 evasive/tooGeneric answers logs a
        # high-importance concern. Once per stage.
        if deep_mode and evaluation:
            self._log_persistent_deflection_if_needed(state, current_stage_id)

        # ── 2. DECIDE NEXT QUESTION ──────────────────────────────────────────────
        decision = ({"kind": "advance"} if after_what_if else
                    self._decide_next(plan, state, current_stage, evaluation, deep_mode, opening_override))
        recent_questions: list[str] = []
        if history is not None:
            # Local addition: every question asked this session, on both tracks,
            # compared by meaning-bearing words rather than exact wording.
            recent_questions = list(history["questions"])
            if decision["kind"] in ("branchL1", "branchL2") and _asked_already(decision["question"], recent_questions):
                mark("brain.advance.duplicateFollowup", {"stageId": current_stage_id})
                decision = {"kind": "advance"}
            elif decision["kind"] in ("branchL1", "branchL2"):
                decision = {**decision, "question": anchor_to_own_work(decision["question"])}
        elif plan_domain and get_properties().improved:
            recent_questions = [
                t.content_text or "" for t in (preloaded_recent_turns or [])
                if _role_value(t.role) == TurnRole.INTERVIEWER.value
            ]
            if last_question_turn is not None:
                recent_questions.append(last_question_turn.content_text or "")
            if decision["kind"] in ("branchL1", "branchL2") and _repeats_domain_followup(
                decision["question"], recent_questions,
            ):
                mark("brain.advance.duplicateDomainFollowup", {"stageId": current_stage_id})
                decision = {"kind": "advance"}

        next_question: Optional[str] = None
        next_stage_id: Optional[str] = None
        branch_fired: Optional[str] = None
        dynamic = False
        pending_branch_after: Optional[str] = None

        if decision["kind"] == "branchL1":
            next_question = decision["question"]
            next_stage_id = current_stage_id
            branch_fired = decision["branchKey"]
            pending_branch_after = decision["branchKey"]
            state.stage_state = BrainStageState.BRANCH.value
            self._bump_stage_depth(state, current_stage_id)
        elif decision["kind"] == "branchL2":
            next_question = decision["question"]
            next_stage_id = current_stage_id
            branch_fired = f"{decision['outerKey']}/{decision['innerKey']}"
            pending_branch_after = branch_fired
            state.stage_state = BrainStageState.BRANCH.value
            self._bump_stage_depth(state, current_stage_id)
        elif decision["kind"] == "dynamic":
            # Mirrors brain repo orchestrator.py:_dynamic_followup — generates the
            # question via DynamicFollowup, feeding last_question / last_answer /
            # classification / claim / conversation_tail / classification_chain /
            # stage_questions_so_far. The M4 followupHint is also passed through
            # (feedback item #3) as a soft steer toward the aspect the evaluator
            # wants probed next — previously it was a dead field the dynamic
            # generator never saw.
            t_dynamic = _now_ms()
            # Local addition: a bank question has follow-ups prepared for the
            # points a strong answer makes; ask the one for the first point this
            # answer missed (bank_probes.py). An answer to a different question
            # or a contradiction still needs a follow-up written for it.
            prepared, recruiter_points = None, []
            if (history is not None and _BANK_STAGE_ID.match(current_stage_id or "")
                    and (evaluation or {}).get("followupFocus") not in ("relevance", "contradiction")
                    and (evaluation or {}).get("answeredQuestion") != "no"):
                started = self._probe_pick_result(probe_future)
                if started is not None:
                    # Already asked (or answered) while the judge was working.
                    recruiter_points, prepared = started
                else:
                    recruiter_points = self._recruiter_points(track_challenge_id, _primary(current_stage) or "")
                    prepared = pick_probe(
                        Container.get(BrainLlmClient), question=_primary(current_stage) or "", answer=candidate_answer or "",
                        domain=(plan.get("sessionMeta") or {}).get("domain") or "", asked=recent_questions,
                        session_id=session_id, edited=recruiter_points,
                    )
                if prepared:
                    mark("brain.advance.preparedFollowup", {"stageId": current_stage_id, "ms": _now_ms() - t_dynamic})
            tail = "" if prepared else self._build_conversation_tail(
                session_id, 4, preloaded_recent_turns, candidate_turn)
            dyn = {"question": prepared} if prepared else self.dynamic_followup.generate(
                {
                    "sessionId": session_id,
                    "conversationTail": tail,
                    # `evaluation?.classification ?? 'unclear'`
                    "classification": (
                        evaluation["classification"]
                        if evaluation and evaluation.get("classification") is not None
                        else "unclear"
                    ),
                    # targetClaim is nullable (never undefined) on a parsed stage.
                    "claimJson": js_stringify(
                        {"stageId": current_stage_id, "targetClaim": current_stage.get("targetClaim")}
                    ),
                    # Local addition (improved): the hint also names the question
                    # type for the missing part (ownership, implementation,
                    # verification, trade-off, real experience) and rules out quiz
                    # and hypothetical questions.
                    "followupHint": (
                        followup_directive((evaluation or {}).get("followupHint"),
                                           (evaluation or {}).get("followupFocus"), current_stage_id or "")
                        if history is not None
                        else (evaluation or {}).get("followupHint")
                    ),
                    "trackChallengeId": track_challenge_id,
                    "classificationChain": (state.classification_chain or {}).get(current_stage_id)
                    if deep_mode
                    else None,
                    "stageQuestionsSoFar": self._collect_stage_questions(session_id, current_stage_id)
                    if deep_mode
                    else None,
                }
            )
            mark(
                "brain.advance.dynamicFollowupHaiku",
                {"dynamicTotalMs": _now_ms() - t_dynamic, "questionLen": len(dyn.get("question") or "")},
            )
            dyn_question = js_trim(dyn.get("question") or "")
            if history is not None and dyn_question and not (prepared and recruiter_points):
                # (A recruiter's own follow-up is asked as they wrote it.)
                # Local addition: a follow-up written in the third person or out
                # of plan internals is repaired here, or dropped in favour of the
                # next planned question when it cannot be repaired.
                cleaned_dyn, _fixes = clean_spoken_line(dyn_question)
                if cleaned_dyn and _BANK_STAGE_ID.match(current_stage_id or ""):
                    # A case question from a recruiter question bank: the probe stays on the case.
                    dyn = {**dyn, "question": one_ask(stay_on_case(cleaned_dyn))}
                else:
                    dyn = {**dyn, "question": one_ask(anchor_to_own_work(cleaned_dyn)) if cleaned_dyn else cleaned_dyn}
                if dyn["question"]:
                    asked = replace_echo(dyn["question"], candidate_answer or "",
                                         bool(_BANK_STAGE_ID.match(current_stage_id or "")))
                    if asked != dyn["question"]:
                        mark("brain.advance.echoFollowupReplaced", {"stageId": current_stage_id})
                        dyn = {**dyn, "question": asked}
            if not js_trim(dyn.get("question") or "") and history is not None:
                mark("brain.advance.unusableDynamicFollowup", {"stageId": current_stage_id})
                decision = {"kind": "advance"}
            elif (
                _asked_already(dyn["question"], recent_questions)
                if history is not None
                else _repeats_domain_followup(dyn["question"], recent_questions)
            ):
                mark("brain.advance.duplicateDomainFollowup", {"stageId": current_stage_id})
                decision = {"kind": "advance"}
            else:
                next_question = dyn["question"]
                next_stage_id = current_stage_id
                branch_fired = "dynamic"
                pending_branch_after = "dynamic"
                dynamic = True
                state.stage_state = BrainStageState.DYNAMIC.value
                self._bump_stage_depth(state, current_stage_id)
        if decision["kind"] == "advance" and history is not None and not after_what_if and not repeated_answer:
            # Local addition: a good first answer to a bank question is tested
            # with the question's prepared what-if, a few times per interview.
            condition = self._what_if(session_id, plan, state, current_stage, evaluation, candidate_answer,
                                      recent_questions, track_challenge_id, deep_mode)
            if condition:
                decision = {"kind": what_if.BRANCH}
                next_question = condition
                next_stage_id = current_stage_id
                branch_fired = what_if.BRANCH
                state.stage_state = BrainStageState.DYNAMIC.value
                state.followup_per_stage[f"{_WHAT_IF_KEY}{current_stage_id}"] = 1
                self._bump_stage_depth(state, current_stage_id)
                mark("brain.advance.whatIf", {"stageId": current_stage_id})
        if decision["kind"] == "advance":
            # pv2.6 — leaving the current stage (next-stage advance, ladder skip,
            # or interview completion): record its topic as covered so M4 avoids
            # re-probing it (handoff §5.3 coveredTopics).
            self._mark_topic_covered(state, current_stage)
            # Advance to next stage's primary, with skim drop-out.
            target_idx = self._next_stage_idx(plan, state, deep_mode)
            if history is not None:
                target_idx = self._skip_redundant_stages(
                    plan, state, deep_mode, target_idx, history, candidate_answer, tool_state
                )
            next_stage = stages[target_idx] if target_idx is not None else None
            if not next_stage:
                state.pending_branch = None
                self._apply_candidate_turn_classification(candidate_turn, evaluation)
                persist = self._build_persist_payload(
                    args,
                    current_stage,
                    evaluation,
                    evaluation_latency_ms,
                    evaluation_tokens,
                    evaluation_repaired,
                    None,
                    state,
                )
                # Interview just finished: emit Buddy's warm closing sign-off as a
                # final terminal interviewer turn (M1-generated, deterministic
                # fallback otherwise) so the conversation ends with momentum rather
                # than cutting off abruptly. No runtime LLM call. The caller renders
                # it as awaiting=interview_complete (no candidate response expected).
                closing = self._closing_text(plan, state)
                # pv2.4 answer+wait on the final (closing) question (handoff §4.4):
                # the answer WAS evaluated, but the candidate asked Buddy to wait —
                # queue the sign-off instead of speaking it, push stage_idx past the
                # plan end, and speak only a wait acknowledgement. The §4.5 resume
                # guard emits the queued sign-off with interviewComplete=true when
                # the candidate returns.
                if evaluation and evaluation["nextQuestionCategory"] == "yes" and evaluation["isWait"] and closing:
                    state.pending_next_question_text = apply_tone_gate(closing)["question"]
                    state.mode = "waitingAfterAnsweredPause"
                    state.previous_question_answered = 1
                    state.stage_idx = len(stages)
                    wait_reply = (
                        js_trim(evaluation.get("acknowledgement") or "")
                        or js_trim(evaluation.get("responseIfNo") or "")
                        or _DEFAULT_WAIT_REPLY
                    )
                    mark("brain.advance.answerPlusWaitHold", {"closing": True})
                    return {
                        **self._complete(evaluation, persist),
                        "nextQuestion": apply_tone_gate(wait_reply)["question"],
                        "nextStageId": current_stage_id,
                        "branchFired": "answer_plus_wait_hold",
                        "isWait": True,
                        "interviewComplete": False,
                    }
                return {
                    **self._complete(evaluation, persist),
                    "nextQuestion": apply_tone_gate(closing)["question"] if closing else None,
                    "nextStageId": "closing" if closing else None,
                    "branchFired": "closingMessage" if closing else None,
                    "interviewComplete": True,
                }
            state.stage_idx = int(target_idx)  # type: ignore[arg-type]
            state.stage_state = BrainStageState.PRIMARY.value
            pending_branch_after = None
            # Domain track: speak the `_generic` variant (with the candidate's real
            # tool substituted) when this stage is anchored on a tool they have
            # already ruled out. Every other plan shape reads primaryQuestion.
            if plan_domain:
                variant = select_question_variant(next_stage, tool_state)
                next_question = variant["text"]
                if variant.get("variant") == "generic":
                    logger.info(
                        "[brain/domain] rerouted stage to the generic question variant %s",
                        {
                            "sessionId": session_id,
                            "stageId": next_stage["stageId"],
                            "ruledOutTool": variant.get("ruledOutTool"),
                            "replacement": variant.get("replacement"),
                        },
                    )
                elif variant.get("ruledOutTool"):
                    # Ruled out but no `_generic` authored: the sanitizer sweep below
                    # is the only thing standing between the candidate and a
                    # question about the tool they just declined. Worth seeing in
                    # the logs.
                    logger.warning(
                        "[brain/domain] stage names a ruled-out tool but has no generic variant %s",
                        {
                            "sessionId": session_id,
                            "stageId": next_stage["stageId"],
                            "ruledOutTool": variant.get("ruledOutTool"),
                        },
                    )
            else:
                next_question = _primary(next_stage)
            next_stage_id = next_stage["stageId"]
            branch_fired = None

        state.pending_branch = pending_branch_after

        # Global follow-up safety valve: if we've blown past max_global_followups
        # (deep-mode 11 + 6 grace, legacy 4 + 12 grace), force advance to closing.
        global_cap = (
            self._global_followup_cap(plan, deep_mode) + 6
            if deep_mode
            else self._global_followup_cap(plan, deep_mode) + 12
        )
        if state.global_followup_count > global_cap or self._out_of_time(session_id, plan):
            # Local addition: also when this candidate's interview length is used
            # up (interview_time.py).
            # Only jump to a closing stage that actually carries a question. On an
            # M1 v10 plan `closing.primaryQuestion` is null, and forcing the jump
            # would hand the caller an empty next question — no interviewer turn
            # is written for that, so the session would stall instead of wrapping
            # up. Those plans fall through and complete on the normal end-of-plan
            # path, which speaks `closingMessage`.
            closing_idx = next(
                (i for i, s in enumerate(stages) if s.get("stageId") == "closing" and len(js_trim(_primary(s))) > 0),
                -1,
            )
            if closing_idx >= 0 and state.stage_idx < closing_idx:
                state.stage_idx = closing_idx
                state.stage_state = BrainStageState.PRIMARY.value
                state.pending_branch = None
                next_question = _primary(stages[closing_idx])
                next_stage_id = "closing"
                branch_fired = None
                dynamic = False

        # ── 2b. pv2.4 ANSWER + WAIT hold (handoff §4.4) ──────────────────────────
        # M4 returned nqc=yes + isWait=true: the candidate gave a substantive
        # answer AND asked Buddy to wait. The state machine already advanced above
        # (branch/depth bookkeeping, stage advance — the answer WAS evaluated),
        # and `next_question` holds the peeked next question. Queue it and speak
        # only a brief wait acknowledgement; the §4.5 resume guard speaks the
        # queued question when the candidate returns.
        if evaluation and evaluation["nextQuestionCategory"] == "yes" and evaluation["isWait"] and next_question:
            # Stored post-tone-gate so the resume turn speaks exactly what Buddy
            # would have said (the gate is idempotent). Also swept here rather
            # than at §3: this branch returns before §3 runs, and the queued text
            # is spoken verbatim on the resume turn — an unswept branch question
            # would name the ruled-out tool a whole turn later.
            state.pending_next_question_text = apply_tone_gate(
                sanitize_ruled_out_tool_names(next_question, tool_state) if plan_domain else next_question
            )["question"]
            state.mode = "waitingAfterAnsweredPause"
            state.previous_question_answered = 1
            # The M4 prompt puts the wait acknowledgement in `acknowledgement` on
            # answer+wait turns (responseIfNo is null on nqc=yes); the handoff's
            # §4.4 sketch reads responseIfNo — accept either, then a safe default.
            wait_reply = (
                js_trim(evaluation.get("acknowledgement") or "")
                or js_trim(evaluation.get("responseIfNo") or "")
                or _DEFAULT_WAIT_REPLY
            )
            self._apply_candidate_turn_classification(candidate_turn, evaluation)
            persist = self._build_persist_payload(
                args,
                current_stage,
                evaluation,
                evaluation_latency_ms,
                evaluation_tokens,
                evaluation_repaired,
                branch_fired,
                state,
            )
            mark("brain.advance.answerPlusWaitHold", {"queuedBranch": branch_fired, "queuedStageId": next_stage_id})
            return {
                "nextQuestion": apply_tone_gate(wait_reply)["question"],
                "nextStageId": current_stage_id,
                "branchFired": "answer_plus_wait_hold",
                "dynamic": False,
                "classification": evaluation["classification"],
                "evaluation": evaluation,
                "isWait": True,
                "interviewComplete": False,
                "persist": persist,
            }

        # ── 2c. pv2.4 track the actively-open question (handoff §4.1) ────────────
        # Stored post-tone-gate but WITHOUT the acknowledgement prefix, so M4
        # re-poses match what the candidate heard and can't drag a stale bridge
        # phrase along. The meta-hold path returns earlier and leaves these
        # untouched — the same question stays open.
        if next_question:
            state.active_question_text = apply_tone_gate(next_question)["question"]
            state.previous_question_answered = 0
            state.mode = "waitingForAnswer"

        # ── 3-ack + 3. acknowledgement, tone gate and ruled-out-tool sweep ───────
        next_question = self._compose_spoken_question(
            next_question, next_stage_id, evaluation, improved, repeated_answer, candidate_answer, v13_turn,
            state, plan_domain, tool_state, session_id, mark,
            client_acknowledged=bool(args.get("clientAcknowledged")),
        )

        # ── 3b. MUTATE CANDIDATE-TURN CLASSIFICATION FIELDS ──────────────────────
        # Mutate in-place; the orchestrator inserts the candidate turn (with
        # these fields populated) inside the consolidated transaction that also
        # writes the eval row, state, and next interviewer turn.
        self._apply_candidate_turn_classification(candidate_turn, evaluation)

        # ── 4. BUILD PERSIST PAYLOAD (no DB write yet) ───────────────────────────
        persist = self._build_persist_payload(
            args,
            current_stage,
            evaluation,
            evaluation_latency_ms,
            evaluation_tokens,
            evaluation_repaired,
            branch_fired,
            state,
        )
        mark(
            "brain.advance.buildPersistPayload",
            {
                "branchFired": branch_fired,
                "nextStageId": next_stage_id,
                "dynamic": dynamic,
                "evalRowPresent": persist["evalRow"] is not None,
            },
        )

        return {
            "nextQuestion": next_question,
            "nextStageId": next_stage_id,
            "branchFired": branch_fired,
            "dynamic": dynamic,
            "classification": evaluation["classification"] if evaluation else None,
            "evaluation": evaluation,
            # `evaluation?.isWait ?? false`
            "isWait": evaluation["isWait"] if evaluation and evaluation.get("isWait") is not None else False,
            "interviewComplete": False,
            "persist": persist,
        }

    # ───────────────────────────────────────────────────────────────────────────
    # Decision logic
    # ───────────────────────────────────────────────────────────────────────────

    def _handle_meta_request(
        self, args, asked_question, candidate_answer, candidate_turn, current_stage, current_stage_id, current_stage_type, evaluation, evaluation_latency_ms, evaluation_repaired, evaluation_tokens, fast_eval_reasoning, improved, mark, opening_reasks, persist, plan, stages, state,
    ):
        """Step 1a-meta of `_advance` (moved out unchanged): the candidate turn was a
        meta-request (repeat, a moment, a question back). Returns (result, evaluation,
        persist): `result` is the reply to return at once, or None to fall through
        to the normal flow with the (possibly updated) evaluation and persist."""
        # ── pv2.4 META counters (handoff §4.3) ────────────────────────────────
        # Fed back to M4 as input context on subsequent turns so M4 itself can
        # escalate persistent protected-topic deflection to
        # classification=evasive (3-strike rule) — no orchestrator regex gates.
        state.consecutive_meta_count = (state.consecutive_meta_count or 0) + 1
        if evaluation["isWait"]:
            state.consecutive_pause_count = (state.consecutive_pause_count or 0) + 1
        # Off-topic / protected-topic detection from M4's own one-sentence
        # reasoning (9-field fast prompt). Word-boundary match — a plain
        # substring scan would count e.g. "personally" as 'personal'.
        if OFF_TOPIC_REASONING_PATTERN.search(fast_eval_reasoning):
            state.consecutive_off_topic_count = (state.consecutive_off_topic_count or 0) + 1
        # pv2.6 — protected-topic subset feeds its own counter (no longer
        # aliased to the generic off-topic one). Incremented AFTER the M4 call
        # that already ran this turn, so the value M4 saw was prior-turns-only.
        if PROTECTED_TOPIC_REASONING_PATTERN.search(fast_eval_reasoning):
            state.consecutive_protected_topic_count = (state.consecutive_protected_topic_count or 0) + 1

        # ── pv2.6 closing-stage META caps (Case-3/Case-4 re-invite flow) ──────
        # Confirmed flow: Buddy speaks ONLY responseIfNo (the brief process
        # answer + re-invite — no closingMessage appended), the candidate gets
        # one more turn, and closing_meta_turns increments per hold. On the 2nd
        # hold force_close_after_next_answer latches; the NEXT turn — answer OR
        # another META — was still evaluated by M4 above (and recorded), then
        # closingMessage is spoken verbatim and the interview ends.
        if current_stage_id == "closing":
            if state.force_close_after_next_answer:
                self._apply_meta_to_candidate_turn(candidate_turn, evaluation)
                state.pending_branch = None
                state.stage_idx = len(stages)  # plan exhausted from here on
                forced_closing = self._closing_text(plan, state)
                persist = self._build_persist_payload(
                    args,
                    current_stage,
                    None,  # META turn — meta payload recorded on the turn, no eval row
                    evaluation_latency_ms,
                    evaluation_tokens,
                    evaluation_repaired,
                    "meta",
                    state,
                )
                mark("brain.advance.closingForceClose", {"closingMetaTurns": state.closing_meta_turns})
                return ({
                    "nextQuestion": apply_tone_gate(forced_closing)["question"],
                    "nextStageId": "closing",
                    "branchFired": "closingMessageForced",
                    "dynamic": False,
                    "classification": None,
                    "evaluation": None,
                    "isWait": False,
                    "interviewComplete": True,
                    "persist": persist,
                }), evaluation, persist
            state.closing_meta_turns = (state.closing_meta_turns or 0) + 1
            if state.closing_meta_turns >= MAX_CLOSING_META_TURNS:
                state.force_close_after_next_answer = 1

        # ── pv2.6 substantive META ladder (handoff §5.6) ───────────────────────
        # 3 consecutive META turns (silences included — see the silence path
        # above) on a SUBSTANTIVE stage skip the stage instead of holding
        # forever. Opening/closing are excluded: opening has its own re-ask
        # cap below, closing has closing_meta_turns above.
        meta_ladder_skip = (
            current_stage_type == "substantive"
            and (state.consecutive_meta_count or 0) >= MAX_CONSECUTIVE_META_SUBSTANTIVE
        )
        # Local addition: a second off-topic answer in a row moves on rather
        # than putting the same question to the candidate a third time.
        if (
            improved
            and current_stage_type == "substantive"
            and (state.consecutive_off_topic_count or 0) >= MAX_CONSECUTIVE_OFF_TOPIC_IMPROVED
        ):
            meta_ladder_skip = True
        # Local addition: the evaluator also uses this hold for answers it
        # judges not to be answers (vague, off topic). Buddy re-asks such a
        # question once; the next time it moves on. Only an explicit
        # request (repeat, clarify, wait) keeps the question open again.
        explicit_request = asks_for_help(candidate_answer) or bool(evaluation.get("isWait"))
        meta_key = f"{_META_REASK_KEY}{current_stage_id}"
        if improved and current_stage_type == "substantive" and not explicit_request:
            if state.followup_per_stage.get(meta_key):
                meta_ladder_skip = True
            else:
                state.followup_per_stage[meta_key] = 1

        # Opening city loop guard (feedback item #1): on the opening stage M4
        # returns nextQuestionCategory='no' until the candidate names a usable
        # city (M4 prompt OPENING CITY CONFIRMATION section). We honour the
        # hold like any other meta turn, but cap the re-asks so a candidate who
        # never names a city ("yeah", "sure", silence) still advances instead
        # of looping. Re-asks are counted in followup_per_stage['opening'] — a
        # reused JSON map, so no new state column / migration is needed.
        is_opening_hold = current_stage_id == "opening"
        opening_reasks = (state.followup_per_stage.get("opening") or 0) if is_opening_hold else 0
        force_advance_opening = is_opening_hold and opening_reasks >= MAX_OPENING_REASKS

        if not force_advance_opening and not meta_ladder_skip:
            if is_opening_hold:
                state.followup_per_stage["opening"] = opening_reasks + 1
            reply = js_trim(evaluation.get("responseIfNo") or "")
            # Defensive fallback: if the evaluator flagged meta but gave no
            # reply, re-issue the question that was asked rather than emitting
            # nothing.
            meta_reply = reply if len(reply) > 0 else (asked_question or _primary(current_stage))
            if improved and not evaluation.get("isWait") and current_stage_id != "opening":
                # Local addition: the re-ask must be the open question. The
                # model's wording is kept only when it clearly is that
                # question (or answers the candidate's own question, which
                # ends by re-asking it); otherwise code re-poses the open
                # question, so a prompt example can never be read aloud.
                open_q = strip_leading_ack(js_trim(state.active_question_text or "") or asked_question)
                if open_q and question_similarity(meta_reply, open_q) < 0.3:
                    meta_reply = (
                        f"Sure. {open_q}" if explicit_request else f"Let me ask that again. {open_q}"
                    )
                    mark("brain.advance.metaReplyReplaced", {"stageId": current_stage_id})
            # Stash the meta signals on the candidate turn's existing JSON bag
            # (classification_payload.meta) — no new columns, no eval row.
            self._apply_meta_to_candidate_turn(candidate_turn, evaluation)
            # No advance: stage_idx / stage_state / global depth budgets
            # untouched → the same stage is held and re-asked.
            persist = self._build_persist_payload(
                args,
                current_stage,
                None,  # None evaluation → no eval row, classification untouched
                evaluation_latency_ms,
                evaluation_tokens,
                evaluation_repaired,
                "meta",
                state,
            )
            mark(
                "brain.advance.metaRequestHold",
                {"isWait": evaluation["isWait"], "hasReply": len(reply) > 0, "opening": is_opening_hold},
            )
            return ({
                "nextQuestion": apply_tone_gate(meta_reply)["question"],
                "nextStageId": current_stage_id,
                "branchFired": "meta",
                "dynamic": False,
                "classification": None,
                "evaluation": None,
                "isWait": evaluation["isWait"],
                "interviewComplete": False,
                "persist": persist,
            }), evaluation, persist

        if meta_ladder_skip:
            # pv2.6 — ladder cap reached on a substantive stage: record the meta
            # signals on the turn, drop the evaluation (no eval row, no ack), log
            # the skip for reviewers, reset the streaks, and fall through to the
            # normal advance flow below (None evaluation → _decide_next advances).
            self._apply_meta_to_candidate_turn(candidate_turn, evaluation)
            evaluation = None
            skip_log = state.process_log or []
            skip_log.append(
                {
                    "phase": "stage_skip",
                    "reason": "consecutive_meta_count_>=3",
                    "stageId": current_stage_id,
                    "ts": _now_iso(),
                }
            )
            state.process_log = skip_log[-256:]
            state.consecutive_meta_count = 0
            state.consecutive_pause_count = 0
            state.consecutive_off_topic_count = 0
            state.consecutive_protected_topic_count = 0
            mark("brain.advance.metaLadderSkip", {"stageId": current_stage_id})
        else:
            # Opening re-ask cap reached: stop holding and advance. Drop the meta
            # evaluation so no (misleading "specific") eval row is written and no
            # acknowledgement is prepended, and record the unclear city for
            # reviewers. Falls through to the normal advance flow below.
            evaluation = None
            city_log = state.process_log or []
            city_log.append({"phase": "opening_city_unclear", "stageId": "opening", "ts": _now_iso()})
            state.process_log = city_log[-256:]
            mark("brain.advance.openingCityForceAdvance", {"reasks": opening_reasks})
        return None, evaluation, persist


    def _compose_spoken_question(
        self, next_question, next_stage_id, evaluation, improved, repeated_answer, candidate_answer, v13_turn,
        state, plan_domain, tool_state, session_id, mark, client_acknowledged=False,
    ):
        """Steps 3-ack and 3 of `_advance` (moved out unchanged): prepend the
        acknowledgement when it is honest to say, then the legacy-artifact strip,
        the tone gate and the ruled-out-tool sweep. Returns the spoken line."""
        # ── 3-ack. PREPEND ACKNOWLEDGEMENT (feedback item #2) ────────────────────
        # The M4 evaluator writes a short neutral bridge phrase ("Got it.", "No
        # problem.", …) on each answer turn (nextQuestionCategory='yes'). Prepend
        # it to Buddy's next question so consecutive turns don't feel scripted.
        # Mirrors brain orchestrator.generate_question. Fires for the opening turn
        # too (M4 runs on it — a confirmed city yields "Got it." before the first
        # substantive question), but never before the closing sign-off. A
        # null/empty ack — meta holds (returned earlier), the opening
        # force-advance (evaluation nulled), and non-answer turns — is a no-op.
        if next_question and next_stage_id != "closing":
            ack = js_trim((evaluation or {}).get("acknowledgement") or "")
            if ack and improved and client_acknowledged:
                # The browser already said "Okay." when the answer ended (instant
                # acknowledgement); a second one before the question would stutter.
                mark("brain.advance.ackDroppedClientAcknowledged", {})
                ack = ""
            # Local addition (improved fidelity mode only; the ported behaviour
            # is kept in production mode). The tone gate below runs on the
            # acknowledgement and the question TOGETHER, and an accusatory word
            # replaces the whole text with a generic "walk me through that in
            # more detail". When the word is in the acknowledgement — usually
            # the candidate's own phrase reflected back ("…had to prove the
            # ROI") — that threw away a question for a stage that had already
            # advanced, so the candidate's re-explanation was graded against
            # the wrong stage. Drop just the acknowledgement instead; the turn
            # then counts as a skipped acknowledgement, which the shape
            # scheduler already handles.
            if ack and _improved_fidelity() and has_severe_tone(ack):
                mark("brain.advance.ackDroppedByToneGate", {})
                ack = ""
            # Local addition: acknowledge only an answer that cleared the bar.
            # After a weak, off-topic or recycled answer a nod ("That helps.") or
            # an echo of the answer tells the candidate it landed when it did
            # not; Buddy goes straight to the next question instead.
            if ack and improved and not keep_acknowledgement(
                ack, (evaluation or {}).get("classification"), repeated_answer
            ):
                mark("brain.advance.ackDroppedWeakAnswer", {"classification": (evaluation or {}).get("classification")})
                ack = ""
            if ack and improved:
                plain = plain_ack(ack, candidate_answer or "")
                if plain != ack:
                    mark("brain.advance.ackDroppedParrot", {"nod": bool(plain)})
                    ack = plain
            if ack:
                next_question = f"{ack} {next_question}"
                # M4 v13: the ack IS being spoken — upgrade this turn's provisional
                # `skip` record so the connector CAP / GAP and nod rotation see it.
                if v13_turn:
                    promote_m4_v13_ack_record(v13_turn["ackState"], {"shape": v13_turn["post"]["shape"], "ack": ack})
                # pv2.6 — latch the once-per-interview verbal-recall quota the first
                # time an emitted ack references a prior mention ("You mentioned
                # Kafka earlier — that connects."). Never reset mid-interview; M4
                # reads it as recallAwareAcknowledgementUsed and stops biasing
                # toward recall acks once met (handoff §5.4).
                if not state.recall_aware_ack_used and acknowledgement_contains_recall(ack):
                    state.recall_aware_ack_used = 1

        # ── 3. SANITIZE + APPLY TONE GATE ────────────────────────────────────────
        # strip_legacy_progress_artifacts (handoff §5.2): plans persist per
        # session, so a mid-rollout interview can still replay "Almost done — one
        # more…" stitched into a question by a pre-pv2.6 cached plan.
        # Leading-artifact strip only; the tone gate stays the subtractive
        # filler/accusatory pass.
        if next_question:
            next_question = apply_tone_gate(strip_legacy_progress_artifacts(next_question))["question"]
            # Domain track safety net (step 6 of the brain team's orchestrator
            # contract). Variant selection covers planned primary questions; this
            # covers everything else that can still name a ruled-out tool — a
            # pre-authored BRANCH question, a dynamic follow-up written off the
            # transcript, or a stage whose `_generic` variant M1 omitted.
            if plan_domain:
                swept = sanitize_ruled_out_tool_names(next_question, tool_state)
                if swept != next_question:
                    logger.info(
                        "[brain/domain] sanitizer replaced a ruled-out tool name in the next question %s",
                        {"sessionId": session_id, "stageId": next_stage_id},
                    )
                    next_question = swept

        return next_question


    def _decide_next(
        self,
        plan: dict,
        state: BuddyInterviewState,
        current_stage: dict,
        evaluation: Optional[dict],
        deep_mode: bool,
        opening_override: bool,
    ) -> dict:
        """Returns one of {kind:'advance'} | {kind:'branchL1', branchKey, question}
        | {kind:'branchL2', outerKey, innerKey, question} | {kind:'dynamic'}."""
        # Opening identity-mismatch override allows opening to take one followup
        # even though stageType is openingClosing. After it fires, openingClosing
        # stages always advance.
        if current_stage.get("stageType") == "openingClosing" and not opening_override:
            return {"kind": "advance"}
        if not evaluation or not evaluation.get("needsFollowup"):
            return {"kind": "advance"}

        stage_id = current_stage["stageId"]
        current_depth = (state.followup_per_stage or {}).get(stage_id) or 0
        stage_budget = self._stage_depth_budget(current_stage, deep_mode)

        # Per-stage cap: hard ceiling is min(plan-declared depthBudget, eval-config cap)
        stage_cap = (
            min(stage_budget, _limits()["max_followups_per_claim_deep"])
            if deep_mode
            else _limits()["max_followups_per_claim"]
        )
        if current_depth >= stage_cap and not opening_override:
            return {"kind": "advance"}

        # Global follow-up cap.
        global_cap = self._global_followup_cap(plan, deep_mode)
        if state.global_followup_count >= global_cap:
            return {"kind": "advance"}

        branch_key = classification_to_branch_key(evaluation.get("classification"))

        # Opening override always goes through the dynamic Haiku path (no
        # planned branch lives on the opening stage).
        if opening_override:
            return {"kind": "dynamic"}

        # Depth 0 -> Level-1 branch (or dynamic if no match).
        if current_depth == 0:
            if not branch_key:
                return {"kind": "dynamic"}
            lvl1 = get_level1_branch(current_stage, branch_key)
            if not lvl1:
                return {"kind": "dynamic"}
            if _contains_placeholder(lvl1["question"]):
                return {"kind": "dynamic"}
            return {"kind": "branchL1", "branchKey": branch_key, "question": lvl1["question"]}

        # Depth 1 -> Level-2 branch (deep-mode only, when level-1 was nested).
        if deep_mode and current_depth == 1 and state.pending_branch:
            outer_key = state.pending_branch
            # Look up the level-1 branch object (must be nested for L2).
            lvl1 = get_level1_branch(current_stage, outer_key)
            if lvl1 and lvl1.get("nested") and branch_key:
                lvl2_text = get_level2_branch(lvl1["nested"], branch_key)
                if lvl2_text and not _contains_placeholder(lvl2_text):
                    return {"kind": "branchL2", "outerKey": outer_key, "innerKey": branch_key, "question": lvl2_text}
            # No level-2 in plan → dynamic.
            return {"kind": "dynamic"}

        # Depth 2+ -> always dynamic (plan only authors L1 + L2).
        if deep_mode and current_depth >= 2:
            return {"kind": "dynamic"}

        # Legacy / pv1.x: already on branch → advance.
        return {"kind": "advance"}

    def _next_stage_idx(self, plan: dict, state: BuddyInterviewState, deep_mode: bool) -> Optional[int]:
        """Compute the next stage index, applying skim drop-out for skippable
        stages when the turn budget is tight (pv2.0)."""
        stages = plan["stages"]
        idx = state.stage_idx + 1
        max_turns = self._max_total_turns(plan)
        turns_used = state.global_followup_count + len(stages[0 : state.stage_idx + 1])  # rough turn count
        # Local addition: once the candidate has been invited to ask their own
        # questions, only the close may follow — no new interview question.
        current = stages[state.stage_idx] if 0 <= state.stage_idx < len(stages) else {}
        after_candidate_questions = _improved_fidelity() and current.get("stageId") in CANDIDATE_QUESTION_STAGE_IDS
        # Local addition: the candidate's interview length is used up — no new
        # question stage, only the wrap-up (interview_time.py).
        out_of_time = self._out_of_time(state.session_id, plan)
        while idx < len(stages):
            stage = stages[idx]
            if after_candidate_questions and stage.get("stageType") == "substantive":
                self._log_stage_skip(state, stage, turns_used, "afterCandidateQuestions")
                idx += 1
                continue
            if (out_of_time and stage.get("stageType", "substantive") == "substantive"
                    and stage.get("stageId") not in ("candidateAddendum", "closing")):
                self._log_stage_skip(state, stage, turns_used, "interviewLengthUsed")
                idx += 1
                continue
            # Local addition: after a run of "I don't know" answers the optional
            # stages are dropped (the must-cover ones are still asked).
            if (
                _improved_fidelity()
                and stage.get("skippable")
                and (state.followup_per_stage or {}).get(_SHORTEN_KEY)
            ):
                self._log_stage_skip(state, stage, turns_used, "shortenedAfterNonAnswers")
                self._mark_topic_covered(state, stage)
                idx += 1
                continue
            # A stage with no primaryQuestion is not askable. M1 v10 emits exactly
            # this for `closing` (a non-evidence sign-off, `primaryQuestion: null`)
            # because `candidateAddendum` is the real last candidate-facing
            # question; asking closing too would duplicate the wrap-up. Advancing
            # past it lands on the end-of-plan branch, which speaks
            # `closingMessage` as the terminal turn. Applies in legacy mode as
            # well: emitting an empty interviewer turn stalls the session rather
            # than degrading it.
            if not js_trim(_primary(stage)):
                self._log_stage_skip(state, stage, turns_used, "emptyPrimaryQuestion")
                idx += 1
                continue
            if deep_mode and self._should_skip_stage(plan, idx, turns_used, max_turns):
                self._log_stage_skip(state, stage, turns_used, "turnBudget")
                # pv2.6 — skipped stages count as covered too (handoff:
                # coveredTopics = "topics already answered or skipped"). Not done
                # for the empty-question skip above: nothing was actually covered
                # there.
                self._mark_topic_covered(state, stage)
                idx += 1
                continue
            return idx
        return None

    def _what_if(self, session_id: str, plan: dict, state: BuddyInterviewState, stage: dict, evaluation: Optional[dict],
                 answer: str, asked: list[str], track_challenge_id: Optional[int], deep_mode: bool) -> Optional[str]:
        """Local addition: the what-if to ask after this answer, or None. Only
        after a good first answer to a bank question whose follow-ups are on,
        with follow-ups and time to spare. Code only; never raises."""
        try:
            stage_id = stage.get("stageId") or ""
            used = state.followup_per_stage or {}
            if (not _BANK_STAGE_ID.match(stage_id) or not evaluation or evaluation.get("isWait")
                    or (evaluation.get("answerScore") or 0) < 4 or evaluation.get("answeredQuestion") == "no"
                    or used.get(stage_id) or self._stage_depth_budget(stage, deep_mode) < 1
                    or self._global_followup_cap(plan, deep_mode) - (state.global_followup_count or 0) < 2
                    or self._out_of_time(session_id, plan)):
                return None
            bank = [s["stageId"] for s in plan["stages"] if _BANK_STAGE_ID.match(s.get("stageId") or "")]
            if not what_if.due(bank.index(stage_id), len(bank), sum(1 for k in used if k.startswith(_WHAT_IF_KEY))):
                return None
            from buddy.services.buddy.brain.prompt_store import PromptStore

            return what_if.pick(
                _primary(stage), answer, domain=(plan.get("sessionMeta") or {}).get("domain") or "", asked=asked,
                buddy_config=Container.get(PromptStore).get_challenge_buddy_configuration(track_challenge_id))
        except Exception as err:  # noqa: BLE001 - never block a turn on this
            logger.warning("[BrainOrchestrator] what-if skipped %s", {"error": type(err).__name__})
            return None

    def _build_evaluator_args(
        self,
        *,
        session_id: str,
        plan: dict,
        state: BuddyInterviewState,
        current_stage: dict,
        candidate_turn: BuddyInterviewTurn,
        last_question_turn: Optional[BuddyInterviewTurn],
        preloaded_recent_turns: Optional[list[BuddyInterviewTurn]],
        candidate_answer: str,
        asked_question: str,
        track_challenge_id: Optional[int],
        deep_mode: bool,
        plan_domain: Any,
        tool_state: dict,
        mark: Optional[Callable[[str, Optional[dict]], None]] = None,
    ) -> tuple[dict, Optional[M4V13AckState], Optional[M4V13AckDirectives]]:
        """Everything the live judge is sent for one answer, and the ack state and
        ack plan it was derived from. Reads only: nothing is written to `state`
        (the caller stores the returned ack state), so the speculative judge
        (`speculate_judge`) can build exactly what the real turn will send."""
        current_stage_id: str = current_stage["stageId"]
        ack_state: Optional[M4V13AckState] = None if plan_domain else m4_v13_ack_state_from_json(state.ack_state)
        ack_plan: Optional[M4V13AckDirectives] = (
            plan_m4_v13_ack(
                {
                    "answer": candidate_answer,
                    "stageId": current_stage_id,
                    "state": ack_state,
                    "sessionId": session_id,
                }
            )
            if ack_state is not None
            else None
        )
        compact_context = (
            self._build_compact_context(session_id, current_stage, plan, preloaded_recent_turns, candidate_turn)
            if plan_domain
            else ""
        )
        if mark is not None:
            mark(
                "brain.advance.buildCompactContext",
                {
                    "contextLen": len(compact_context),
                    "preloadedTurns": bool(preloaded_recent_turns),
                    "track": "domain" if plan_domain else "general",
                },
            )
        # consecutive_protected_topic_count is a REAL counter (pv2.4 aliased
        # it to consecutive_off_topic_count), passed pre-increment so M4's
        # ">= 2 AND current turn" 3-strike rule reads prior turns only.
        evaluator_args: dict = {
            "sessionId": session_id,
            "compactContext": compact_context,
            "question": asked_question,
            "answer": candidate_answer,
            "trackChallengeId": track_challenge_id,
            "stageId": current_stage_id,
            "depthRemaining": self._remaining_depth(state, current_stage, deep_mode),
            "consecutiveMetaCount": state.consecutive_meta_count or 0,
            "consecutiveProtectedTopicCount": state.consecutive_protected_topic_count or 0,
            # Domain track: swaps the prompt key and the user message to the M4
            # domain INPUT contract — the stage's evidence bar plus the ack
            # shape chosen for this turn.
            "domain": {**plan_domain, "hiringPolicy": DEFAULT_DOMAIN_HIRING_POLICY} if plan_domain else None,
            "targetClaim": current_stage.get("targetClaim"),
            "evidenceObjective": current_stage.get("evidenceObjective"),
            "minimumSufficientEvidence": current_stage.get("minimumSufficientEvidence"),
            "scopeIn": current_stage.get("scopeIn"),
            "scopeOut": current_stage.get("scopeOut"),
        }
        if plan_domain:
            evaluator_args["ackDirectives"] = plan_domain_ack(
                {
                    "stageId": current_stage_id,
                    "stageIdx": state.stage_idx,
                    "globalFollowupCount": state.global_followup_count,
                },
                improved=_improved_fidelity(),
            )
            evaluator_args["toolSlots"] = current_stage.get("toolSlots")
            # Object.values order (array-index keys first, then insertion).
            evaluator_args["ruledOutTools"] = [r["jobTool"] for r in js_object_values(tool_state["ruledOut"])]
        # General track: the M4 v13 payload fields.
        if ack_plan is not None:
            evaluator_args["ackPlan"] = ack_plan
            evaluator_args["nextPrimaryQuestion"] = self._peek_next_primary_question(plan, state.stage_idx)
            evaluator_args["conversationTail"] = self._conversation_tail_entries(
                preloaded_recent_turns,
                [candidate_turn.id, last_question_turn.id if last_question_turn is not None else None],
            )
        return evaluator_args, ack_state, ack_plan

    # ── speculative judge (BUDDY_LLM_SPECULATIVE_JUDGE) ─────────────────────────

    def speculate_judge(self, session: Any, text: str) -> None:
        """Called with the answer so far at a pause. When it looks like a finished
        sentence, start the judge on it in the background, so that by the time the
        end of the turn is decided the result is already there. Never raises and
        never writes anything."""
        try:
            if not get_properties().llm.speculative_judge:
                return
            run = speculative_judges.begin(session.id, text)
            if run is None:
                return
            _SPECULATIVE_JUDGE_POOL.submit(self._run_speculative_judge, session, run)
        except Exception as err:  # noqa: BLE001 - the turn judges as usual
            logger.warning("[speculative-judge] not started %s", {"error": type(err).__name__})

    def _run_speculative_judge(self, session: Any, run: SpeculativeRun) -> None:
        session_id = session.id
        try:
            from buddy.services.buddy.orchestrator_service import OrchestratorService

            with db_session() as s:
                has_state = s.execute(
                    select(BuddyInterviewState.id).where(BuddyInterviewState.session_id == session_id).limit(1)
                ).first() is not None
            if not has_state:
                run.fail("no state yet")
                return
            plan = self._load_plan(session_id)
            state = self._ensure_state(session_id)
            stages: list[dict] = plan["stages"]
            current_stage = stages[state.stage_idx] if 0 <= state.stage_idx < len(stages) else None
            stage_type = (current_stage or {}).get("stageType")
            stage_id = (current_stage or {}).get("stageId")
            if (
                current_stage is None
                or state.mode != "waitingForAnswer"
                or not (stage_type == "substantive" or stage_id in ("opening", "closing"))
            ):
                run.fail("not a judged turn")
                return
            recent = OrchestratorService._find_recent_turns(session_id, 6)
            last_question_turn = next((t for t in recent if t.role == TurnRole.INTERVIEWER.value), None)
            if last_question_turn is None:
                run.fail("no question on record")
                return
            answer = js_trim(run.text)
            # Stands in for the candidate turn the real advance builds: never saved.
            candidate_turn = BuddyInterviewTurn(
                id=str(uuid.uuid4()), session_id=session_id, role=TurnRole.CANDIDATE.value, content_text=answer,
            )
            track_challenge_id = getattr(session, "track_challenge_id", None)
            args, _ack_state, _ack_plan = self._build_evaluator_args(
                session_id=session_id, plan=plan, state=state, current_stage=current_stage,
                candidate_turn=candidate_turn, last_question_turn=last_question_turn,
                preloaded_recent_turns=recent, candidate_answer=answer,
                asked_question=js_trim(last_question_turn.content_text or ""), track_challenge_id=track_challenge_id,
                deep_mode=bool(EVAL_CONFIG["feature_flags"]["deep_followup_enabled"]),
                plan_domain=domain_context_from_plan(plan), tool_state=_read_tool_state(state),
            )
            run.set_key(speculative_key(args))
            started = _now_ms()
            fast = self.evaluator.evaluate_fast(args)  # type: ignore[arg-type]
            pick = None
            # Only an answer the judge says needs a follow-up gets its pick worked
            # out ahead; for the rest the real turn never asks for one. A pick not
            # worked out here is simply made by the turn, as without speculation.
            verdict = (fast.get("evaluation") or {}) if isinstance(fast, dict) else {}
            wants_followup = bool(verdict.get("needsFollowup")) \
                and verdict.get("followupFocus") not in ("relevance", "contradiction") \
                and verdict.get("answeredQuestion") != "no"
            job = (self._probe_pick_job(session_id, plan, current_stage, stage_id, answer, track_challenge_id)
                   if wants_followup else None)
            if job is not None:
                try:
                    pick = job()
                except Exception as err:  # noqa: BLE001 - the pick then runs after the judge
                    logger.warning("[speculative-judge] pick failed %s", {"error": type(err).__name__})
            logger.info("[speculative-judge] ready %s", {
                "sessionId": session_id, "stageId": stage_id, "words": len(answer.split()),
                "judgeMs": _now_ms() - started, "pickReady": pick is not None,
            })
            run.succeed(fast, pick)
        except Exception as err:  # noqa: BLE001 - the turn judges as usual
            logger.warning("[speculative-judge] run failed %s", {"sessionId": session_id, "error": type(err).__name__})
            run.fail(type(err).__name__)

    def _take_speculative_judge(self, session_id: str, evaluator_args: dict) -> Optional[tuple[Any, Any]]:
        """The judge result (and the follow-up pick, when worked out) computed
        from exactly this input, or None: the caller then judges as usual."""
        try:
            if not get_properties().llm.speculative_judge:
                return None
            waited = _now_ms()
            run = speculative_judges.take(session_id, speculative_key(evaluator_args), _SPECULATIVE_JUDGE_WAIT_S)
            if run is None:
                return None
            logger.info("[speculative-judge] used %s", {"sessionId": session_id, "waitedMs": _now_ms() - waited})
            return speculative_judges.result_of(run), run.pick
        except Exception as err:  # noqa: BLE001 - the turn judges as usual
            logger.warning("[speculative-judge] could not be used %s", {"error": type(err).__name__})
            return None

    def _probe_pick_job(
        self, session_id: str, plan: dict, stage: dict, stage_id: Optional[str], answer: str,
        track_challenge_id: Optional[int],
    ) -> Optional[Callable[[], tuple[list[dict[str, str]], Optional[str]]]]:
        """The prepared-follow-up pick for this answer as a function returning
        `(recruiter_points, probe or None)`, or None when this is not a
        recruiter-bank stage in improved mode. The pick needs only the question,
        the answer and what was asked before, none of which the judge changes."""
        if not (_improved_fidelity() and _BANK_STAGE_ID.match(stage_id or "") and answer):
            return None
        question = _primary(stage) or ""
        domain = (plan.get("sessionMeta") or {}).get("domain") or ""
        brain = Container.get(BrainLlmClient)

        def run() -> tuple[list[dict[str, str]], Optional[str]]:
            points = self._recruiter_points(track_challenge_id, question)
            asked = list(self._session_history(session_id)["questions"])
            probe = pick_probe(
                brain, question=question, answer=answer, domain=domain, asked=asked,
                session_id=session_id, edited=points,
            )
            return points, probe

        return run

    def _start_probe_pick(
        self, session_id: str, plan: dict, stage: dict, stage_id: Optional[str], answer: str,
        track_challenge_id: Optional[int],
    ) -> Optional[Future]:
        """Start the prepared-follow-up pick now, beside the live judge, instead of
        after it. On turns that do need a follow-up the model call is already done
        when the judge returns. On turns that do not, the call was spent for
        nothing: hence off by default (BUDDY_LLM_SPECULATIVE_PROBE_PICK) until
        measured.

        Returns None (the pick then runs after the judge, as before) when the
        switch is off or this is not a recruiter-bank stage in improved mode. The
        future yields `(recruiter_points, probe or None)` and never raises."""
        try:
            if not get_properties().llm.speculative_probe_pick:
                return None
            job = self._probe_pick_job(session_id, plan, stage, stage_id, answer, track_challenge_id)
            return _PROBE_PICK_POOL.submit(job) if job is not None else None
        except Exception as err:  # noqa: BLE001 - the pick then runs after the judge, as before
            logger.warning("[BrainOrchestrator] speculative probe pick not started %s", {"error": type(err).__name__})
            return None

    @staticmethod
    def _probe_pick_result(future: Optional[Future]) -> Optional[tuple[list[dict[str, str]], Optional[str]]]:
        """What a started pick found, or None when none was started or it failed
        (the caller then picks the usual way)."""
        if future is None:
            return None
        try:
            return future.result(timeout=_PROBE_PICK_WAIT_S)
        except Exception as err:  # noqa: BLE001
            logger.warning("[BrainOrchestrator] speculative probe pick failed %s", {"error": type(err).__name__})
            return None

    def _recruiter_points(self, track_challenge_id: Optional[int], question: str) -> list[dict[str, str]]:
        """Local addition: the expected points a recruiter set for this question
        in the role form. Never raises."""
        try:
            from buddy.services.buddy.brain.prompt_store import PromptStore

            return edited_points(
                Container.get(PromptStore).get_challenge_buddy_configuration(track_challenge_id), question)
        except Exception as err:  # noqa: BLE001
            logger.warning("[BrainOrchestrator] recruiter follow-ups lookup failed %s", {"error": type(err).__name__})
            return []

    def _role_info(self, session: Any, track_challenge_id: Optional[int]) -> tuple[list[str], Optional[str]]:
        """Local addition: the challenge's FAQ entries and job description, the
        only sources Buddy answers a candidate's question from. Never raises."""
        faq: list[str] = []
        jd: Optional[str] = None
        try:
            from buddy.services.buddy.brain.prompt_store import PromptStore

            config = Container.get(PromptStore).get_challenge_buddy_configuration(track_challenge_id) or {}
            raw = config.get("company_faq") or (config.get("technical_interview") or {}).get("company_faq") or []
            faq = [str(x) for x in raw if isinstance(x, str)]
        except Exception as err:  # noqa: BLE001
            logger.warning("[BrainOrchestrator] company FAQ lookup failed %s", {"error": str(err)})
        if session is not None:
            from buddy.services.buddy.domain_scoring_pipeline import _job_description_for

            jd = _job_description_for(session)
        return faq, jd

    def _closing_text(self, plan: dict, state: BuddyInterviewState) -> str:
        """The sign-off. Local addition (improved mode): after a run of weak
        answers the plan's warm "really useful" close would be dishonest, so a
        neutral one is used instead."""
        planned = js_trim(plan.get("closingMessage") or "") or default_closing_message(plan.get("candidateName"))
        if _improved_fidelity() and int(
            (state.followup_per_stage or {}).get(_WEAK_ANSWERS_KEY) or 0
        ) >= NEUTRAL_CLOSING_AFTER_WEAK:
            return NEUTRAL_CLOSING
        return planned

    def _skip_redundant_stages(
        self,
        plan: dict,
        state: BuddyInterviewState,
        deep_mode: bool,
        target_idx: Optional[int],
        history: dict,
        candidate_answer: str,
        tool_state: dict,
    ) -> Optional[int]:
        """Local addition: pass over a planned stage whose question was already
        asked this session, or that only asks for a duration the candidate has
        already given ("How many years have you…" after "five years"). The
        stage is recorded as covered and skipped, with the reason in the process
        log. Never skips the candidate-questions stage or the close."""
        stages = plan["stages"]
        answers = [*history["answers"], candidate_answer]
        original_idx = state.stage_idx
        while target_idx is not None:
            stage = stages[target_idx]
            if stage.get("stageId") in CANDIDATE_QUESTION_STAGE_IDS or stage.get("stageId") == "closing":
                break
            text = (
                select_question_variant(stage, tool_state)["text"] if is_domain_plan(plan) else _primary(stage)
            ) or ""
            if count_similar_questions(text, history["questions"]) >= 1:
                reason = "alreadyAsked"
            elif duration_already_given(text, answers):
                reason = "alreadyAnswered"
            else:
                break
            self._log_stage_skip(state, stage, state.global_followup_count or 0, reason)
            self._mark_topic_covered(state, stage)
            state.stage_idx = target_idx
            target_idx = self._next_stage_idx(plan, state, deep_mode)
        if target_idx is None:
            state.stage_idx = original_idx
        return target_idx

    def _session_history(self, session_id: str) -> dict:
        """Local addition: every question Buddy asked and every answer the
        candidate gave so far this session, oldest first."""
        with db_session() as s:
            rows = s.execute(
                select(BuddyInterviewTurn.role, BuddyInterviewTurn.content_text)
                .where(BuddyInterviewTurn.session_id == session_id)
                .order_by(BuddyInterviewTurn.sequence_num.asc())
            ).all()
        questions: list[str] = []
        answers: list[str] = []
        for role, text in rows:
            t = js_trim(text or "")
            if not t:
                continue
            (questions if _role_value(role) == TurnRole.INTERVIEWER.value else answers).append(t)
        return {"questions": questions, "answers": answers}

    def _log_stage_skip(self, state: BuddyInterviewState, stage: dict, turns_used: int, reason: str) -> None:
        """Push a process-log entry so reviewers see why a stage was dropped.
        reason: 'turnBudget' | 'emptyPrimaryQuestion'."""
        log = state.process_log or []
        log.append(
            {
                "phase": "stage_skipped",
                "stageId": stage.get("stageId"),
                "reason": reason,
                "turnsUsed": turns_used,
                "ts": _now_iso(),
            }
        )
        state.process_log = log[-256:]

    def _out_of_time(self, session_id: str, plan: dict) -> bool:
        """The candidate's interview length (if one is set) is used up."""
        from buddy.services.buddy.brain.interview_time import over_time
        from buddy.services.buddy.reconnect import clock_start

        stamp = plan.get("interviewTuning") if isinstance(plan, dict) else None
        if not (isinstance(stamp, dict) and stamp.get("minutes")):
            return False
        try:
            from buddy.models.buddy import BuddyInterviewSession

            with db_session() as s:
                row = s.get(BuddyInterviewSession, session_id)
                started = clock_start(row) if row is not None else None
        except Exception:  # noqa: BLE001 - never block a turn on this
            return False
        return over_time(plan, started)

    def _max_total_turns(self, plan: dict) -> int:
        """Turn budget the skippable-stage drop-out measures against. M1 v10
        plans carry 10-12 substantive stages by design and need the wider budget;
        every earlier plan shape keeps the pv2.0 value."""
        # Local addition: a challenge's depth setting (interview_tuning.py) can
        # stamp its own drop-out threshold on the plan.
        tuned = tuning_limit(plan, "maxTotalTurns")
        if tuned is not None:
            return tuned
        if is_domain_plan(plan):
            return _limits()["max_total_turns_domain"]
        return _limits()["max_total_turns_v10"] if is_v10_plan(plan) else _limits()["max_total_turns_deep"]

    def _global_followup_cap(self, plan: dict, deep_mode: bool) -> int:
        """Session-wide follow-up ceiling. The domain script budgets 12
        follow-ups across its 17 stages at plan-generation time; measuring it
        against the general 11 would silently truncate the last planned probe of
        every domain interview."""
        # Local addition: likewise for the session-wide follow-up ceiling.
        tuned = tuning_limit(plan, "globalFollowupCap")
        if tuned is not None:
            return tuned
        if is_domain_plan(plan):
            return _limits()["max_global_followups_domain"]
        return _limits()["max_global_followups_deep"] if deep_mode else _limits()["max_global_followups"]

    def _should_skip_stage(self, plan: dict, idx: int, turns_used: int, max_turns: int) -> bool:
        """Skim drop-out — drop a skippable stage when continuing would crowd out
        remaining required stages. Reserves a 2-turn buffer for dynamic
        follow-ups in the deep-probe stage."""
        stages = plan["stages"]
        stage = stages[idx]
        if not stage.get("skippable"):
            return False
        # A stage with no primaryQuestion (M1 v10's silent `closing`) is never
        # asked, so it must not inflate the "required turns still ahead" count
        # that decides whether this skippable stage survives.
        remaining_required = len([s for s in stages[idx + 1 :] if not s.get("skippable") and js_trim(_primary(s))])
        return turns_used + 1 + remaining_required + 2 > max_turns

    def _bump_stage_depth(self, state: BuddyInterviewState, stage_id: str) -> None:
        if state.followup_per_stage is None:
            state.followup_per_stage = {}
        state.followup_per_stage[stage_id] = (state.followup_per_stage.get(stage_id) or 0) + 1
        state.global_followup_count = (state.global_followup_count or 0) + 1

    def _mark_topic_covered(self, state: BuddyInterviewState, stage: dict) -> None:
        """pv2.6 — append a stage's topic (targetClaim, falling back to stageId)
        to the deduped coveredTopics list M4 receives so it avoids re-probing
        answered or skipped ground."""
        topic = js_trim(stage.get("targetClaim") or "") or stage.get("stageId")
        covered = state.covered_topics or []
        if topic not in covered:
            covered.append(topic)
            state.covered_topics = covered

    def _stage_depth_budget(self, stage: dict, deep_mode: bool) -> int:
        """pv2.0 — read depth budget from the plan when present, else fall back
        to a legacy default of 1 follow-up per substantive stage."""
        if not deep_mode:
            return _limits()["max_followups_per_claim"]
        # Local addition: a challenge's depth setting carries its own follow-up
        # count per stage. `depthBudget` stays what the plan wrote, because the
        # scoring pipeline reads it as the stage's weight.
        tuned = stage_followup_budget(stage)
        if tuned is not None:
            return tuned
        depth_budget = stage.get("depthBudget")
        if isinstance(depth_budget, (int, float)) and not isinstance(depth_budget, bool):
            return depth_budget  # type: ignore[return-value]
        return 0 if stage.get("stageType") == "openingClosing" else 1

    def _remaining_depth(self, state: BuddyInterviewState, stage: dict, deep_mode: bool) -> int:
        """pv2.4 — follow-up turns remaining in the active stage. Passed to M4 as
        `depthRemaining` so it can decide needsFollowup / escalation with the
        real budget in view (handoff §4.2)."""
        used = (state.followup_per_stage or {}).get(stage["stageId"]) or 0
        return max(0, self._stage_depth_budget(stage, deep_mode) - used)

    # ───────────────────────────────────────────────────────────────────────────
    # Opening identity-mismatch detector (BC-032)
    # ───────────────────────────────────────────────────────────────────────────

    def _detect_opening_location_mismatch(self, answer: str, session: Any) -> Optional[str]:
        """Conservative detector: returns a short mismatch description when none
        of the resume's location tokens appear in the answer AND the answer
        contains at least one capitalised non-stopword token (likely a place).
        Returns None otherwise (no false-positives on "Yes, I'm here")."""
        resume_loc = self._session_location(session)
        if not resume_loc or len(resume_loc) == 0:
            return None
        resume_tokens = _token_set(resume_loc)
        if len(resume_tokens) == 0:
            return None
        answer_lower = answer.lower()
        for t in resume_tokens:
            if t in answer_lower:
                return None  # resume location appears → no mismatch
        # Look for a capitalised place-like token (≥3 chars, alphabetic) not
        # equal to candidate name parts.
        name_parts: set[str] = set()
        name = self._session_candidate_name(session) or ""
        for p in js_split_ws(name):
            if utf16_len(p) >= 3:
                name_parts.add(p.lower())
        place_match = _PLACE_TOKEN_PATTERN.findall(answer)
        if not place_match:
            return None
        for candidate in place_match:
            if candidate.lower() not in name_parts:
                return f'stated location "{js_trim(candidate)}" does not match resume location "{resume_loc}"'
        return None

    def _session_location(self, session: Any) -> Optional[str]:
        # Best-effort — different snapshots stash this differently. The session
        # entity itself doesn't carry a location column; we read the snapshot
        # via the same path ClaimNormalizer used.
        # For now, return None when we don't have access. The detector becomes
        # a no-op which is safe (no false-positive override).
        md = getattr(session, "device_metadata", None)
        if md and isinstance(md, dict):
            loc = md.get("candidate_location")
            if loc is None:
                loc = md.get("resume_location")
            if isinstance(loc, str):
                return loc
        return None

    def _session_candidate_name(self, session: Any) -> Optional[str]:
        md = getattr(session, "device_metadata", None)
        if md and isinstance(md, dict):
            n = md.get("candidate_name")
            if isinstance(n, str):
                return n
        return None

    # ───────────────────────────────────────────────────────────────────────────
    # Persistent-deflection logging (BC-018 broadened)
    # ───────────────────────────────────────────────────────────────────────────

    def _log_persistent_deflection_if_needed(self, state: BuddyInterviewState, stage_id: str) -> None:
        chain = (state.classification_chain or {}).get(stage_id) or []
        # `insufficient` is the domain track's equivalent of `tooGeneric` — an
        # answer that named nothing concrete. Counting it here keeps this
        # detector working on a domain interview, where `tooGeneric` never fires.
        deflections = len([c for c in chain if c in ("evasive", "tooGeneric", "insufficient")])
        if deflections < 3:
            return
        logged = list(dict.fromkeys(state.persistent_deflection_logged or []))
        if stage_id in logged:
            return
        logged.append(stage_id)
        state.persistent_deflection_logged = logged

        self._push_concern(
            state,
            {
                "stageId": stage_id,
                "classification": "persistentDeflection",
                "importance": "high",
                "text": (
                    f"Persistent deflection in {stage_id}: {deflections} evasive/non-specific answers across chain "
                    f"({' → '.join(chain)})."
                ),
                "createdAt": _now_iso(),
            },
        )

    def _push_concern(self, state: BuddyInterviewState, entry: ConcernEntry) -> None:
        """Append a reviewer-visible concern to the running state, keeping the
        most recent 50. `state.concerns` is surfaced in the admin Brain State
        panel and is not read by any runtime or scoring path."""
        if state.concerns is None:
            state.concerns = []
        state.concerns.append(entry)
        if len(state.concerns) > 50:
            state.concerns = state.concerns[-50:]

    # ───────────────────────────────────────────────────────────────────────────
    # Plan / state hydration
    # ───────────────────────────────────────────────────────────────────────────

    def _load_plan(self, session_id: str) -> dict:
        """The session's persisted M1 plan. There is no scaffold behind this any
        more: a missing or schema-invalid plan raises PlanUnavailableError, which
        OrchestratorService turns into the candidate-facing "technical issue"
        response instead of running the interview on static questions."""
        with db_session() as s:
            row = s.execute(
                select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)
            ).scalar_one_or_none()
            plan_json = row.plan_json if row is not None else None
        if js_truthy(plan_json):
            parsed = safe_parse(PlanSchema, plan_json)
            if parsed["success"]:
                # Local addition: `interviewTuning` is not part of the ported
                # plan schema (which drops unknown keys), so carry it across.
                loaded = attach_interview_tuning(parsed["data"], plan_json)
                if _improved_fidelity() and is_domain_plan(loaded):
                    loaded = _move_candidate_questions_last(loaded)
                return loaded
            err = parsed["error"]
            try:
                issues: Any = err.errors()[:3]
            except Exception:
                issues = str(err)[:400]
            logger.error(
                "[BrainOrchestrator] persisted plan failed schema validation; interview cannot proceed %s",
                {"sessionId": session_id, "issues": issues},
            )
            raise PlanUnavailableError(session_id, "invalid")
        logger.error(
            "[BrainOrchestrator] no plan row for session; interview cannot proceed %s",
            {"sessionId": session_id},
        )
        raise PlanUnavailableError(session_id, "missing")

    def _ensure_state(self, session_id: str) -> BuddyInterviewState:
        with db_session() as s:
            existing = s.execute(
                select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id).limit(1)
            ).scalar_one_or_none()
            if existing is not None:
                # Detach before normalising: like the TS (which never saves
                # here), the defaults below only reach the DB with the turn's
                # own state write.
                s.expunge(existing)
        if existing is not None:
            existing.followup_per_stage = existing.followup_per_stage if existing.followup_per_stage is not None else {}
            existing.denied_targets = existing.denied_targets if existing.denied_targets is not None else []
            existing.concerns = existing.concerns if existing.concerns is not None else []
            existing.classification_chain = (
                existing.classification_chain if existing.classification_chain is not None else {}
            )
            existing.persistent_deflection_logged = (
                existing.persistent_deflection_logged if existing.persistent_deflection_logged is not None else []
            )
            existing.opening_mismatch_handled = _nn(existing.opening_mismatch_handled, 0)
            # pv2.4 state-machine fields
            existing.mode = _nn(existing.mode, "waitingForAnswer")
            existing.active_question_text = existing.active_question_text
            existing.pending_next_question_text = existing.pending_next_question_text
            existing.previous_question_answered = _nn(existing.previous_question_answered, 0)
            existing.consecutive_meta_count = _nn(existing.consecutive_meta_count, 0)
            existing.consecutive_pause_count = _nn(existing.consecutive_pause_count, 0)
            existing.consecutive_off_topic_count = _nn(existing.consecutive_off_topic_count, 0)
            # pv2.6 memory + closing Case-4 fields
            existing.consecutive_protected_topic_count = _nn(existing.consecutive_protected_topic_count, 0)
            existing.closing_meta_turns = _nn(existing.closing_meta_turns, 0)
            existing.force_close_after_next_answer = _nn(existing.force_close_after_next_answer, 0)
            existing.recall_aware_ack_used = _nn(existing.recall_aware_ack_used, 0)
            existing.prior_candidate_mentions = (
                existing.prior_candidate_mentions if existing.prior_candidate_mentions is not None else []
            )
            existing.covered_topics = existing.covered_topics if existing.covered_topics is not None else []
            # Domain track tool memory. None on general sessions and on domain
            # sessions that started before the column existed.
            existing.tool_state = existing.tool_state
            # M4 v13 ack rhythm. None until the session's first v13 turn.
            existing.ack_state = existing.ack_state
            return existing
        fresh = BuddyInterviewState(
            id=str(uuid.uuid4()),
            session_id=session_id,
            stage_idx=0,
            stage_state=BrainStageState.PRIMARY.value,
            pending_branch=None,
            followup_per_stage={},
            global_followup_count=0,
            denied_targets=[],
            concerns=[],
            process_log=[],
            classification_chain={},
            persistent_deflection_logged=[],
            opening_mismatch_handled=0,
            mode="waitingForAnswer",
            active_question_text=None,
            pending_next_question_text=None,
            previous_question_answered=0,
            consecutive_meta_count=0,
            consecutive_pause_count=0,
            consecutive_off_topic_count=0,
            consecutive_protected_topic_count=0,
            closing_meta_turns=0,
            force_close_after_next_answer=0,
            recall_aware_ack_used=0,
            prior_candidate_mentions=[],
            covered_topics=[],
            tool_state=None,
            ack_state=None,
        )
        with db_session() as s:
            s.add(fresh)
            s.flush()
            s.expunge(fresh)
        return fresh

    # ───────────────────────────────────────────────────────────────────────────
    # Context helpers
    # ───────────────────────────────────────────────────────────────────────────

    def _build_compact_context(
        self,
        session_id: str,
        current_stage: dict,
        plan: dict,
        preloaded_recent_turns: Optional[list[BuddyInterviewTurn]] = None,
        candidate_turn: Optional[BuddyInterviewTurn] = None,
    ) -> str:
        sections: list[str] = []
        sections.append(f"Candidate: {js_str(plan.get('candidateName'))}")
        sections.append(f"Role: {js_str(plan.get('role'))}")
        sections.append(f"Current stage: {js_str(current_stage.get('stageId'))} — {js_str(current_stage.get('stageLabel'))}")
        if js_truthy(current_stage.get("targetClaim")):
            sections.append(f"Target claim: {js_str(current_stage.get('targetClaim'))}")
        tail = self._build_conversation_tail(session_id, 4, preloaded_recent_turns, candidate_turn)
        if tail:
            sections.append("\nRecent turns:")
            sections.append(tail)
        return "\n".join(sections)

    def _build_conversation_tail(
        self,
        session_id: str,
        limit: int = 4,
        preloaded_recent_turns: Optional[list[BuddyInterviewTurn]] = None,
        candidate_turn: Optional[BuddyInterviewTurn] = None,
    ) -> str:
        """Builds the "Buddy: … / Candidate: …" tail used in evaluator + dynamic
        prompts. When `preloaded_recent_turns` is provided (DESC by sequence_num,
        snapshot taken before the new candidate turn was saved), we use it
        instead of issuing another query — and prepend `candidate_turn` (if any)
        since it isn't in the preloaded snapshot. Falls back to a DB query when
        nothing is preloaded."""
        if preloaded_recent_turns is not None:
            filtered = (
                [t for t in preloaded_recent_turns if t.id != candidate_turn.id]
                if candidate_turn is not None
                else list(preloaded_recent_turns)
            )
            turns_desc = [candidate_turn, *filtered] if candidate_turn is not None else filtered
            turns_desc = turns_desc[:limit]
        else:
            with db_session() as s:
                turns_desc = list(
                    s.execute(
                        select(BuddyInterviewTurn)
                        .where(BuddyInterviewTurn.session_id == session_id)
                        .order_by(BuddyInterviewTurn.sequence_num.desc())
                        .limit(limit)
                    )
                    .scalars()
                    .all()
                )
        lines: list[str] = []
        for t in reversed(turns_desc):
            role = "Buddy" if _role_value(t.role) == TurnRole.INTERVIEWER.value else "Candidate"
            line = f"{role}: {js_trim(t.content_text or '')}"
            # line.split(': ').slice(1).join(': ').length > 0
            if len(": ".join(line.split(": ")[1:])) > 0:
                lines.append(line)
        return "\n".join(lines)

    def _peek_next_primary_question(self, plan: dict, stage_idx: int) -> str:
        """M4 v13 `nextPrimaryQuestion`: the primary question of the next askable
        stage (skipping M1 v10's silent `closing`), or '' when none remains. The
        prompt reads it only as a "do not quote or paraphrase this" guard for the
        bridge shape, so the skim drop-out is not simulated here."""
        stages = plan["stages"]
        for idx in range(stage_idx + 1, len(stages)):
            text = js_trim(_primary(stages[idx]))
            if text:
                return text
        return ""

    def _conversation_tail_entries(
        self,
        preloaded_recent_turns: Optional[list[BuddyInterviewTurn]],
        exclude_turn_ids: list[Optional[str]],
        limit: int = 4,
    ) -> list[M4V13ConversationTurn]:
        """M4 v13 `conversationTail`: the last few PRIOR turns as structured
        entries (oldest first), excluding the current question/answer pair — the
        payload already carries those as `currentQuestion` / `currentAnswer`.
        Built from the caller's preloaded snapshot only, so the v13 path adds no
        DB read; an empty list is in-contract ("may be empty")."""
        if preloaded_recent_turns is None:
            return []
        exclude = {i for i in exclude_turn_ids if i}
        kept = [t for t in preloaded_recent_turns if t.id not in exclude][:limit]
        out: list[M4V13ConversationTurn] = []
        for t in reversed(kept):
            entry: M4V13ConversationTurn = {
                "role": "Buddy" if _role_value(t.role) == TurnRole.INTERVIEWER.value else "Candidate",
                "text": js_trim(t.content_text or ""),
            }
            if len(entry["text"]) > 0:
                out.append(entry)
        return out

    def _collect_stage_questions(self, session_id: str, stage_id: str) -> list[str]:
        """pv2.2 BC-032 — collect every previous interviewer-question text in
        this stage. Passed to the dynamic follow-up so it dedupes by content.
        Stage membership is inferred from prompt_id prefix `brain_<stageId>_*`
        stamped by OrchestratorService when it emits the brain question."""
        with db_session() as s:
            turns = (
                s.execute(
                    select(BuddyInterviewTurn)
                    .where(
                        BuddyInterviewTurn.session_id == session_id,
                        BuddyInterviewTurn.role == TurnRole.INTERVIEWER.value,
                    )
                    .order_by(BuddyInterviewTurn.sequence_num.asc())
                )
                .scalars()
                .all()
            )
            rows = [(t.prompt_id, t.content_text) for t in turns]
        prefix = f"brain_{stage_id}_"
        return [
            js_trim(content or "")
            for prompt_id, content in rows
            if (prompt_id or "").startswith(prefix) and len(js_trim(content or "")) > 0
        ]

    # ───────────────────────────────────────────────────────────────────────────
    # Persistence
    # ───────────────────────────────────────────────────────────────────────────

    def _apply_candidate_turn_classification(
        self, candidate_turn: BuddyInterviewTurn, evaluation: Optional[dict]
    ) -> None:
        """Writes the evaluator's classification onto the candidate-turn entity
        in memory. The candidate-turn INSERT happens later in the orchestrator's
        consolidated transaction (see `_build_persist_payload`), so these fields
        land in the same round trip as the row itself. No-op when `evaluation` is
        None (opening / closing / liveness stages that skip the M4 evaluator) —
        the candidate turn keeps its existing classification fields (typically
        None)."""
        if not evaluation:
            return
        legacy = ResponseEvaluator.to_legacy_classification(evaluation.get("classification"))
        candidate_turn.answer_classification = legacy
        candidate_turn.classification_payload = {
            "classification": legacy,
            "brainClassification": evaluation.get("classification"),
            "latencyMs": 0,
        }
        if _improved_fidelity():
            # Local addition: keep the parts of the judgement for the reviewer,
            # the evidence ledger and the evaluation tools.
            extra = {k: evaluation[k] for k in ("dims", "answeredQuestion", "followupFocus", "contradiction", "dontKnow",
                                                "answerScore")
                     if evaluation.get(k) is not None}
            if extra:
                candidate_turn.classification_payload = {**candidate_turn.classification_payload, "assessment": extra}

    def _build_persist_payload(
        self,
        args: BrainAdvanceArgs,
        current_stage: dict,
        evaluation: Optional[dict],
        latency_ms: int,
        tokens: dict,
        repaired: bool,
        branch_fired: Optional[str],
        state: BuddyInterviewState,
    ) -> BrainPersistPayload:
        """Builds the eval row (if applicable). Does NOT write to the DB — the
        orchestrator runs one consolidated transaction that wraps the eval
        INSERT + state UPDATE + candidate-turn INSERT + (next) interviewer-turn
        INSERT + (optional) previous interviewer TTS UPDATE."""
        eval_row: Optional[BuddyTurnEvaluation] = None

        if evaluation:
            # No pre-check for an existing eval row: the candidate turn is
            # inserted in the same transaction milliseconds before this row, so
            # on the hot path no eval row can exist. The `uq_turn_eval` unique
            # constraint on `turn_id` is the canonical guard — duplicate inserts
            # (retry, replay) surface an IntegrityError at COMMIT time.
            confidence = evaluation.get("confidence")
            eval_row = BuddyTurnEvaluation(
                id=str(uuid.uuid4()),
                turn_id=args["candidateTurn"].id,
                session_id=args["sessionId"],
                classification=evaluation.get("classification"),
                # Number.toFixed(2)
                confidence=Decimal(js_to_fixed(confidence if confidence is not None else 0, 2)),
                needs_followup=1 if evaluation.get("needsFollowup") else 0,
                followup_hint=evaluation.get("followupHint"),
                stage_id=current_stage["stageId"],
                branch_fired=branch_fired,
                input_tokens=tokens.get("input") or None,
                output_tokens=tokens.get("output") or None,
                latency_ms=latency_ms or None,
                repaired=1 if repaired else 0,
            )

        return {"evalRow": eval_row, "state": state, "candidateTurn": args["candidateTurn"]}

    def _complete(self, evaluation: Optional[dict], persist: BrainPersistPayload) -> BrainAdvanceResult:
        return {
            "nextQuestion": None,
            "nextStageId": None,
            "branchFired": None,
            "dynamic": False,
            "classification": evaluation["classification"] if evaluation else None,
            "evaluation": evaluation,
            "isWait": False,
            "interviewComplete": False,
            "persist": persist,
        }

    def _apply_meta_to_candidate_turn(self, candidate_turn: BuddyInterviewTurn, evaluation: dict) -> None:
        """Stash the live evaluator's meta-request signals on the candidate
        turn's existing `classification_payload` JSON column (under a `meta`
        key) so meta turns are visible in transcript / reviewer tooling without
        any new DB columns. Called only on the meta-request hold path; no eval
        row is created for these turns."""
        payload = dict(candidate_turn.classification_payload or {})
        payload["meta"] = {
            "nextQuestionCategory": evaluation.get("nextQuestionCategory"),
            "responseIfNo": evaluation.get("responseIfNo"),
            "isWait": evaluation.get("isWait"),
        }
        candidate_turn.classification_payload = payload


# ───── helpers ──────────────────────────────────────────────────────────────


def _nn(v: Any, default: Any) -> Any:
    """`v ?? default`."""
    return default if v is None else v


def _asked_already(question: str, asked: list[str]) -> bool:
    """Local addition: the question (or one worded almost the same) was
    already asked this session."""
    return _repeats_domain_followup(question, asked) or count_similar_questions(question, asked) >= 1


def _move_candidate_questions_last(plan: dict) -> dict:
    """Local addition: the domain script puts `final_approach` after
    `candidate_questions`, so Buddy used to invite the candidate's questions and
    then ask a new interview question. Ask every interview question first and
    keep the candidate's questions for the very end. Deterministic, so the
    stage index stays consistent across turns."""
    stages = plan.get("stages") or []
    idx = next((i for i, s in enumerate(stages) if s.get("stageId") == "candidate_questions"), -1)
    if idx < 0 or idx == len(stages) - 1:
        return plan
    later = stages[idx + 1 :]
    if not any(s.get("stageId") != "closing" for s in later):
        return plan
    closing = [s for s in later if s.get("stageId") == "closing"]
    reordered = [*stages[:idx], *[s for s in later if s.get("stageId") != "closing"], stages[idx], *closing]
    return {**plan, "stages": reordered}


def _repeats_domain_followup(question: str, recent_questions: list[str]) -> bool:
    if not recent_questions:
        return False
    words = re.findall(r"\w+", question.casefold())
    return bool(words) and any(
        re.findall(r"\w+", previous.casefold())[-len(words):] == words
        for previous in recent_questions
    )


def _role_value(role: Any) -> Any:
    return role.value if hasattr(role, "value") else role


def _read_tool_state(state: BuddyInterviewState) -> dict:
    """Domain tool memory off the state row."""
    return tool_state_from_json(state.tool_state)


def _write_tool_state(state: BuddyInterviewState, tool_state: dict) -> None:
    state.tool_state = {
        "ruledOut": tool_state.get("ruledOut") or {},
        "confirmedTools": tool_state.get("confirmedTools") or [],
    }


_PLACEHOLDER_CURLY = re.compile(r"\{\{[^}]+\}\}")
_BRACKETED = re.compile(r"\[([^\]]*)\]")


def _contains_placeholder(text: Optional[str]) -> bool:
    r"""`/\{\{[^}]+\}\}/.test(text) || /\[[^\]]{10,}\]/.test(text)`. The `{10,}`
    counts UTF-16 code units in JS (an emoji is 2), so the bracketed run's length
    is measured the same way rather than with a Python quantifier."""
    t = text or ""
    if _PLACEHOLDER_CURLY.search(t):
        return True
    return any(utf16_len(m.group(1)) >= 10 for m in _BRACKETED.finditer(t))


# Capitalised place-like token (≥3 chars). JS `\b` without the `u` flag is
# ASCII and `\s` is the JS whitespace set — js_regex keeps both (À-ſ are
# literal ranges either way).
_PLACE_TOKEN_PATTERN = js_regex(r"\b[A-Z][a-zA-ZÀ-ſ]{2,}(?:\s+[A-Z][a-zA-ZÀ-ſ]{2,})?\b", "g")

PLACE_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "from",
        "here",
        "there",
        "today",
        "currently",
        "right",
        "now",
        "home",
        "office",
        "remote",
        "thanks",
        "thank",
        "hi",
        "hello",
        "hey",
        "okay",
        "sure",
        "yes",
        "yeah",
        "no",
        "nope",
        "good",
        "morning",
        "evening",
        "afternoon",
    }
)


def _token_set(s: str) -> list[str]:
    """Ordered de-duplicated token set (JS Set preserves insertion order)."""
    out: list[str] = []
    for t in re.split(r"[^a-zÀ-ſ]+", s.lower()):
        if len(t) >= 3 and t not in PLACE_STOPWORDS and t not in out:
            out.append(t)
    return out
