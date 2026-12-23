"""Port of server/services/alan/brain/types/evaluation.ts.

M4 per-turn evaluator output. Persisted to alan_turn_evaluations.

There is ONE evaluator: the `m4_evaluator_fast` prompt. The former
two-phase split (a fast branching call plus a background "slow" call that
back-filled reasoning / keySignals / newEvidence / concern) was removed —
the slow pass fed nothing the report or the runtime needed, and its 60s
budget shared the LLM concurrency semaphore and circuit breaker with the
candidate-blocking hot path.

Wire format is camelCase — both keys and multi-word enum string values.
The LLM is prompted to emit camelCase classifications (e.g. `tooGeneric`
not `too_generic`); JsonRepair validates against this set and falls
through to `unclear` on parse failure.
"""
from __future__ import annotations

from typing import List, Literal, Optional, get_args

from pydantic import Field, StrictBool, StrictStr
from typing_extensions import Annotated

from buddy.services.buddy.brain.domain_tool_ruleout import ToolStatus
from buddy.services.buddy.brain.types._zod import Num, ZodModel, parse, safe_parse  # noqa: F401

Classification = Literal[
    "specific",
    "tooGeneric",
    "scopeMismatch",
    "ownershipUnclear",
    "metricUnverified",
    "knowledgeThin",
    "departureVague",
    "dateConflict",
    "gapOrOverlap",
    "inconsistent",
    "evasive",
    # Domain-expertise track (M4 domain prompt). `specific` and `evasive` are
    # shared with the general taxonomy; these three are domain-only failure
    # modes and never fire on a general interview (the general M4 prompt does
    # not know them). See brain/domain_interview.py.
    "insufficient",
    "workflowFragmented",
    "verificationSubjective",
    # Liveness sub-classifier (video sessions only)
    "livenessComplied",
    "livenessRefused",
    "livenessSuspicious",
    # Fallback when M4 parsing fails — orchestrator advances anyway
    "unclear",
]

# `ClassificationSchema.options`
CLASSIFICATION_OPTIONS = get_args(Classification)
ClassificationSchema = Classification

_Confidence = Annotated[Num, Field(ge=0, le=1)]


class FastEvaluation(ZodModel):
    """Meta-request gate fields (STEP 1 of the M4 evaluator). The evaluator first
    decides whether the candidate's turn is a real answer or a conversational
    meta-request (asking to repeat, pause, clarify, "someone's at the door").

    - nextQuestionCategory='no' → meta-request: the orchestrator HOLDS the
      current stage and re-issues `responseIfNo` as Buddy's reply instead of
      advancing. The classification fields below carry safe defaults and are
      ignored on this path.
    - nextQuestionCategory='yes' → real answer (incl. polite refusals): the
      orchestrator classifies and branches as before.
    - isWait=true → candidate explicitly asked to pause; the frontend may
      extend its silence timeout.

    All three default defensively (`yes`/null/false → treat as a normal
    answer) so a model omission or a not-yet-updated prompt degrades to the
    pre-meta-gate behaviour rather than wiping the evaluation to `unclear`.
    """

    ZOD_NOT_NULL = frozenset({"nextQuestionCategory", "isWait", "toolStatuses"})

    nextQuestionCategory: Literal["yes", "no"] = "yes"
    responseIfNo: Optional[StrictStr] = None
    isWait: StrictBool = False
    classification: Classification
    confidence: _Confidence
    needsFollowup: StrictBool
    followupHint: Optional[StrictStr]
    # Short neutral bridge phrase (2-6 words) the orchestrator prepends to
    # Buddy's next question so consecutive turns don't feel scripted. null on
    # meta / non-answer turns. Defaulted to null so a prompt that omits it
    # degrades to the pre-acknowledgement behaviour rather than failing
    # schema validation.
    acknowledgement: Optional[StrictStr] = None
    # pv2.4 — the 9-field m4_evaluator_fast prompt emits a one-sentence
    # reasoning. Consumed ONLY in-memory, for the orchestrator's
    # off-topic/protected-topic counter detection (handoff §4.3). Never
    # persisted: `alan_turn_evaluations` has no reasoning column any more.
    reasoning: Optional[StrictStr] = None
    # Domain track, M4 v2.0 — says whether the tool the question named is ruled
    # out, confirmed, or unknown, and what the candidate uses instead. The
    # orchestrator folds it into session tool state and uses it to pick the
    # next stage's question variant; it never affects this turn's
    # classification.
    #
    # ARRAY, one entry per job tool the question referenced — M4 domain emits
    # `toolStatuses`. A prompt that still emits the singular `toolStatus` is
    # folded into this array by `_validate_eval_shape` (json_repair) before it
    # reaches validation, so both wire shapes land here as one.
    #
    # Defaulted to [] because the general M4 prompt never emits either field.
    toolStatuses: List[ToolStatus] = []


class Evaluation(ZodModel):
    """The evaluation the orchestrator carries in memory for a turn: the M4
    branching fields, minus the transient `reasoning` (held separately by the
    caller for counter detection). Every consumer — decideNext, the dynamic
    follow-up, the meta gate, the counters, the tone gate and persistence —
    reads only these fields. (`FastEvaluationSchema.omit({ reasoning: true })`)
    """

    ZOD_NOT_NULL = frozenset({"nextQuestionCategory", "isWait", "toolStatuses"})

    nextQuestionCategory: Literal["yes", "no"] = "yes"
    responseIfNo: Optional[StrictStr] = None
    isWait: StrictBool = False
    classification: Classification
    confidence: _Confidence
    needsFollowup: StrictBool
    followupHint: Optional[StrictStr]
    acknowledgement: Optional[StrictStr] = None
    toolStatuses: List[ToolStatus] = []


FastEvaluationSchema = FastEvaluation
EvaluationSchema = Evaluation

# Authoritative list of valid classification wire values. Mirror in
# brain/json_repair.py (VALID_CLASSIFICATIONS) and the BrainClassification
# enum on the BuddyTurnEvaluation entity.
VALID_CLASSIFICATIONS = frozenset(CLASSIFICATION_OPTIONS)
