"""Port of server/services/alan/brain/types/claimScore.ts.

M5 claim-aggregate scoring types (SCORER_PROMPT_VERSION SC-4.0).

SC-4.0 replaces the single M5 call with the brain team's TWO-call
architecture and a deterministic rule between them:

  Call 1  `m5_scorer`          — M5_CA1_v3. Judges each M1 target-claim
                                 THREAD (primary question + follow-ups +
                                 answers) as SUPPORTED /
                                 PARTIALLY_SUPPORTED / CONCERNING. It no
                                 longer emits dimension labels, a verdict
                                 or routing — the prompt forbids all three.
  ---     `M5Aggregator`       — DETERMINISTIC. Turns the claim verdicts
                                 into the five conversation dimensions and
                                 into finalVerdict + routingDecision.
  Call 2  `m5_scorer_summary`  — The summary writer. Receives the claim
                                 assessments plus the LOCKED verdict and
                                 writes the reviewer-facing prose.

Why two calls: the verdict has to be reproducible and auditable (code), the
per-claim judgement has to read evidence (LLM), and the narrative must never
contradict the verdict (LLM, but constrained by a verdict it is handed). One
call cannot give all three. The calls are ordered and dependent — Call 2
cannot start before the aggregator has run.

Both call shapes are validated here. Call 1 is validated STRICTLY: it is the
judgement everything downstream is computed from, and a malformed payload
must fail loudly rather than silently score an interview off defaults.
Call 2 is validated TOLERANTLY: every field it produces is prose, and losing
a bullet must never cost the session its (already computed) verdict.

camelCase wire format end-to-end — `json_repair.snake_to_camel_deep` runs
before validation, so the summary prompt's snake_case output keys
(`top_evidence`, `reason_bullets`, …) arrive here already camelCased.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Literal, Optional, TypedDict, get_args

from pydantic import Field, StrictStr, field_validator
from typing_extensions import Annotated

from buddy.services.buddy.brain.types._zod import (  # noqa: F401
    JS_S,
    JsInt,
    ZodModel,
    js_number_from_string,
    js_trim,
    parse,
    safe_parse,
)

# ───────────────────────────────────────────────────────────────────────────
# Call 1 — per-claim assessment
# ───────────────────────────────────────────────────────────────────────────

# The three per-claim verdicts M5_CA1_v3 may return.
ClaimVerdict = Literal["SUPPORTED", "PARTIALLY_SUPPORTED", "CONCERNING"]
ClaimVerdictSchema = ClaimVerdict

# Inbound aliases for the claim verdict. The canonical set is the prompt's
# own, but prompt text lives in `alan_brain_prompts` and an admin can edit or
# reactivate a row at any time, so the obvious near-misses coerce rather than
# fail a whole session. `PARTIAL` / `PARTIALLY SUPPORTED` are the two forms
# observed in the brain team's own drafts.
_INBOUND_CLAIM_VERDICT_ALIASES: Dict[str, str] = {
    "SUPPORTED": "SUPPORTED",
    "SUPPORT": "SUPPORTED",
    "PARTIALLY_SUPPORTED": "PARTIALLY_SUPPORTED",
    "PARTIALLY SUPPORTED": "PARTIALLY_SUPPORTED",
    "PARTIALLYSUPPORTED": "PARTIALLY_SUPPORTED",
    "PARTIAL_SUPPORT": "PARTIALLY_SUPPORTED",
    "PARTIAL": "PARTIALLY_SUPPORTED",
    "CONCERNING": "CONCERNING",
    "CONCERN": "CONCERNING",
}


def normalise_claim_verdict(raw: Any) -> Optional[str]:
    """Coerce a raw claim verdict to the canonical set; None when unrecognised."""
    if not isinstance(raw, str):
        return None
    return _INBOUND_CLAIM_VERDICT_ALIASES.get(js_trim(raw).upper())


# Claim importance as the prompt echoes it back. Derived from depthBudget.
ClaimImportance = Literal["high", "medium", "low"]
ClaimImportanceSchema = ClaimImportance

# ───────────────────────────────────────────────────────────────────────────
# M5 v4.5 per-claim additions (brain package `m5_scoring`, Oct 2026)
# ───────────────────────────────────────────────────────────────────────────

# The fraud pattern the prompt cites for a CONCERNING claim; `NONE` otherwise.
# Read by the tiered rule table (`M5TieredRules`): `ABUSIVE_LANGUAGE` is
# split out of the counting concerns (rule HL3 caps it at UNCERTAIN), and
# `WRONG_CLAIM` / `IMPERSONATION` trip the HL5 bypass even on a stage whose
# importance would otherwise discount them.
FraudPattern = Literal[
    "NONE",
    "NO_KNOWLEDGE",
    "WRONG_CLAIM",
    "IMPERSONATION",
    "RELEVANCE_VIOLATION",
    "ABUSIVE_LANGUAGE",
]
FraudPatternSchema = FraudPattern

# Per-claim communication clarity (v4.5). The backend derives the overall
# `communicationClarity.assessment` from how many claims are CONCERNING here
# (STRICT: 0 CLEAR, 1-2 MIXED, 3+ UNCLEAR — `M5TieredRules.derive_comm_clarity`)
# and overrides whatever the model wrote at the top level, per the prompt's
# own note.
ClarityStatus = Literal["CLEAR", "CONCERNING"]
ClarityStatusSchema = ClarityStatus

# `SUPPORTED` / `PARTIAL` are accepted as CLEAR: the brain team's
# ARCHITECTURE.md describes the field as "SUPPORTED | PARTIAL | CONCERNING"
# and their own rule tests use `clarity="SUPPORTED"`, while the prompt text
# says CLEAR | CONCERNING. Only CONCERNING carries signal either way.
_INBOUND_CLARITY_ALIASES: Dict[str, str] = {
    "CLEAR": "CLEAR",
    "SUPPORTED": "CLEAR",
    "PARTIAL": "CLEAR",
    "PARTIALLY_SUPPORTED": "CLEAR",
    "CONCERNING": "CONCERNING",
    "CONCERN": "CONCERNING",
}

_WS_DASH_RE = re.compile("[" + JS_S + "-]+")
_ISO2_RE = re.compile(r"^[A-Z]{2}\Z")


def _catch(value: Any, allowed: tuple, fallback: str) -> Any:
    """zod `.catch(fallback)` over an enum: anything outside the set → fallback."""
    return value if isinstance(value, str) and value in allowed else fallback


def _coerce_fraud_pattern(v: Any) -> Any:
    """Tolerant: the SC-4.0 `m5_scorer` revision (M5_CA1_v3) emits no
    `fraud_pattern` at all, and that row can be active on any challenge, so a
    missing or unrecognised value reads as NONE rather than failing the
    session. An unrecognised value only costs the HL5 bypass — the claim's
    CONCERNING status still counts under HL1 / HL2.
    """
    if isinstance(v, str):
        v = _WS_DASH_RE.sub("_", js_trim(v).upper())
    elif v is None:
        v = "NONE"
    return _catch(v, get_args(FraudPattern), "NONE")


def _coerce_clarity_status(v: Any) -> Any:
    if isinstance(v, str):
        v = _INBOUND_CLARITY_ALIASES.get(js_trim(v).upper(), v)
    elif v is None:
        v = "CLEAR"
    return _catch(v, get_args(ClarityStatus), "CLEAR")


def _coerce_claim_importance(v: Any) -> Any:
    if isinstance(v, str):
        v = js_trim(v).lower()
    return _catch(v, get_args(ClaimImportance), "low")


class ClaimAssessment(ZodModel):
    """One claim assessment from Call 1.

    `stageId` is the join key for everything downstream — the aggregator reads
    the stage's `depthBudget` off the M1 plan to decide whether the claim counts
    toward the verdict, and the Rule-6 group mapping reads it to decide which
    dimension the claim rolls up into. A blank stageId is therefore a hard
    failure, not a default.
    """

    ZOD_NOT_NULL = frozenset({"targetClaim", "evidenceSummary", "reasonBullets"})

    stageId: Annotated[StrictStr, Field(min_length=1)]
    targetClaim: StrictStr = ""
    # Echoed from our own input. NOT trusted for the verdict: the aggregator
    # re-derives importance from the plan's depthBudget so an echo slip cannot
    # promote or demote a claim. Kept because it is what the reviewer sees
    # beside the claim and what the prompt reasoned against.
    claimImportance: ClaimImportance = "low"
    status: ClaimVerdict
    evidenceSummary: StrictStr = ""
    reasonBullets: List[StrictStr] = []
    # v4.5 additions. All three default, so an SC-4.0 prompt row (which emits
    # none of them) still validates; the SC-4.0 code path simply never reads
    # them. Wire keys are `fraud_pattern` / `clarity_status` / `clarity_reason`
    # — `snake_to_camel_deep` has already run by the time validation sees them.
    fraudPattern: FraudPattern = "NONE"
    clarityStatus: ClarityStatus = "CLEAR"
    # ONE verbatim candidate sentence when clarityStatus is CONCERNING.
    clarityReason: Optional[StrictStr] = ""

    @field_validator("claimImportance", mode="before")
    @classmethod
    def coerce_claim_importance(cls, v: Any) -> Any:
        return _coerce_claim_importance(v)

    @field_validator("status", mode="before")
    @classmethod
    def coerce_status(cls, v: Any) -> Any:
        n = normalise_claim_verdict(v)
        return n if n is not None else v

    @field_validator("fraudPattern", mode="before")
    @classmethod
    def coerce_fraud_pattern(cls, v: Any) -> Any:
        return _coerce_fraud_pattern(v)

    @field_validator("clarityStatus", mode="before")
    @classmethod
    def coerce_clarity_status(cls, v: Any) -> Any:
        return _coerce_clarity_status(v)


ClaimAssessmentSchema = ClaimAssessment

# Communication clarity (informational). Judged over the whole transcript,
# not per claim, so it is not part of the Rule-6 claim roll-up and needs its
# own mapping onto a dimension label — see `M5Aggregator.CLARITY_TO_DIMENSION`.
CommunicationClarityAssessment = Literal["CLEAR", "MODERATE", "MIXED", "UNCLEAR", "NOT_ASSESSED"]
CommunicationClarityAssessmentSchema = CommunicationClarityAssessment


def _upper_catch(v: Any, allowed: tuple, fallback: str) -> Any:
    if isinstance(v, str):
        v = js_trim(v).upper()
    return _catch(v, allowed, fallback)


def _lower_underscore_catch(v: Any, allowed: tuple, fallback: str) -> Any:
    if isinstance(v, str):
        v = _WS_DASH_RE.sub("_", js_trim(v).lower())
    return _catch(v, allowed, fallback)


class CommunicationClarity(ZodModel):
    ZOD_NOT_NULL = frozenset({"reasonBullets"})

    assessment: CommunicationClarityAssessment = "NOT_ASSESSED"
    reasonBullets: List[StrictStr] = []

    @field_validator("assessment", mode="before")
    @classmethod
    def coerce_assessment(cls, v: Any) -> Any:
        return _upper_catch(v, get_args(CommunicationClarityAssessment), "NOT_ASSESSED")


CommunicationClaritySchema = CommunicationClarity

# Job fit (informational). The prompt only rates it when an explicit job
# description was supplied; a résumé or an applied-role label is not one, so
# `NOT_ASSESSED` is the normal answer on an unlinked session.
JobFitRating = Literal["STRONG_FIT", "PARTIAL_FIT", "WEAK_FIT", "NOT_ASSESSED"]
JobFitRatingSchema = JobFitRating


class JobFit(ZodModel):
    ZOD_NOT_NULL = frozenset({"summary", "strengths", "gaps", "notTested"})

    rating: JobFitRating = "NOT_ASSESSED"
    summary: StrictStr = ""
    strengths: List[StrictStr] = []
    gaps: List[StrictStr] = []
    notTested: List[StrictStr] = []

    @field_validator("rating", mode="before")
    @classmethod
    def coerce_rating(cls, v: Any) -> Any:
        return _upper_catch(v, get_args(JobFitRating), "NOT_ASSESSED")


JobFitSchema = JobFit

# v4.5 `interviewCompletion`. `completed` is the default when nothing explicit
# is visible — transcripts routinely omit the wrap-up turn. The rule table
# does NOT branch on `status`: the brain team's `rules.py` pattern-matches
# EXPLICIT quit language in `reasoning` (`ABANDON_RE`) and that alone drives
# the abandonment escalation to UNCERTAIN. The status is persisted for the
# reviewer and handed to the summariser.
InterviewCompletionStatus = Literal["completed", "abandoned_by_candidate", "technical_failure"]
InterviewCompletionStatusSchema = InterviewCompletionStatus


class InterviewCompletion(ZodModel):
    status: InterviewCompletionStatus = "completed"
    reasoning: Optional[StrictStr] = ""

    @field_validator("status", mode="before")
    @classmethod
    def coerce_status(cls, v: Any) -> Any:
        return _lower_underscore_catch(v, get_args(InterviewCompletionStatus), "completed")


InterviewCompletionSchema = InterviewCompletion

# v4.5 `sessionAssistAssessment` — the "stall then polish" external-assist
# detector. `patternOccurrences` is the count of DISTINCT claim threads where
# the pattern fired and is the only field the rule table reads (HL4: >= 3 →
# FAKE). `assessment` is the prompt's own bucketing of that count and is
# informational.
SessionAssistLevel = Literal["likely", "possible", "no_signal"]
SessionAssistLevelSchema = SessionAssistLevel


def _js_number(s: str) -> float:
    """`Number(str)` for a non-blank string (NaN when unparseable)."""
    return js_number_from_string(s)


def _js_trunc(v: float) -> Any:
    """`Math.trunc` — beyond 2**53 the double is already integral; keep it a
    float so it serialises the way JS prints it."""
    r = math.trunc(v)
    return r if abs(r) < 2**53 else float(r)


def _coerce_count(v: Any) -> Any:
    """`CoercedCountSchema` preprocess (then `int().min(0)` still applies)."""
    if isinstance(v, bool):
        return 0
    if isinstance(v, (int, float)):
        return _js_trunc(v) if math.isfinite(v) else 0
    if isinstance(v, str) and js_trim(v) != "":
        n = _js_number(v)
        return _js_trunc(n) if math.isfinite(n) else 0
    return 0


class SessionAssistAssessment(ZodModel):
    ZOD_NOT_NULL = frozenset()

    assessment: SessionAssistLevel = "no_signal"
    patternOccurrences: Annotated[JsInt, Field(ge=0)] = 0
    evidenceStages: List[StrictStr] = []
    reasoning: Optional[StrictStr] = ""

    @field_validator("assessment", mode="before")
    @classmethod
    def coerce_assessment(cls, v: Any) -> Any:
        return _lower_underscore_catch(v, get_args(SessionAssistLevel), "no_signal")

    @field_validator("patternOccurrences", mode="before")
    @classmethod
    def coerce_pattern_occurrences(cls, v: Any) -> Any:
        return _coerce_count(v)

    @field_validator("evidenceStages", mode="before")
    @classmethod
    def coerce_evidence_stages(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [x for x in v if isinstance(x, str) and js_trim(x)]
        return []


SessionAssistAssessmentSchema = SessionAssistAssessment


def _coerce_iso2(v: Any) -> Optional[str]:
    """An ISO-3166 alpha-2 code as the prompt emits it, or None. Upper-cased."""
    if not isinstance(v, str):
        return None
    t = js_trim(v).upper()
    return t if _ISO2_RE.match(t) else None


class LocationCanonicalSignals(ZodModel):
    """v4.5 `locationAssessment.canonicalSignals` — the prompt's normalised view
    of the five inputs plus the location the candidate STATED in the opening
    turns (None when they did not say one — a valid and common answer the
    prompt is told to prefer over guessing).
    """

    resume: Optional[StrictStr] = None
    phone: Optional[StrictStr] = None
    linkedin: Optional[StrictStr] = None
    device: Optional[StrictStr] = None
    browserTzCountry: Optional[StrictStr] = None
    candidateStated: Optional[StrictStr] = None

    @field_validator(
        "resume", "phone", "linkedin", "device", "browserTzCountry", "candidateStated", mode="before"
    )
    @classmethod
    def coerce_iso2(cls, v: Any) -> Any:
        return _coerce_iso2(v)


LocationCanonicalSignalsSchema = LocationCanonicalSignals


def _coerce_boolean(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        t = js_trim(v).lower()
        if t in ("true", "yes", "1"):
            return True
        if t in ("false", "no", "0", ""):
            return False
    if isinstance(v, (int, float)):
        return v != 0  # NaN !== 0 is true in JS too
    return False


class LocationAssessment(ZodModel):
    """v4.5 `locationAssessment`. `locationMismatch` is the only field the rule
    table reads (LL1: true → UNCERTAIN floor).
    """

    ZOD_NOT_NULL = frozenset({"canonicalSignals"})

    locationMismatch: bool = False
    canonicalSignals: LocationCanonicalSignals = Field(default_factory=LocationCanonicalSignals)
    reasoning: Optional[StrictStr] = ""

    @field_validator("locationMismatch", mode="before")
    @classmethod
    def coerce_location_mismatch(cls, v: Any) -> Any:
        return _coerce_boolean(v)


LocationAssessmentSchema = LocationAssessment


class M5ClaimScorerOutput(ZodModel):
    """Call 1's full output. Note what is NOT here: no `finalVerdict`, no
    `routingDecision`, no `fraudSignalsFound`, no `trackScores`. The prompt
    explicitly forbids emitting them ("The backend computes those
    deterministically from claimAssessments"), and the aggregator is where they
    come from.

    `claimAssessments` may legitimately be empty — an interview that ended
    before any substantive stage was evaluated has no claim threads to judge.
    The pipeline treats that as "no evidence", which the aggregator turns into
    zero counting concerns; it does not turn it into a fraud signal.
    """

    ZOD_NOT_NULL = frozenset(
        {
            "sessionId",
            "claimAssessments",
            "communicationClarity",
            "jobFit",
            "interviewCompletion",
            "sessionAssistAssessment",
            "locationAssessment",
        }
    )

    sessionId: StrictStr = ""
    claimAssessments: List[ClaimAssessment] = []
    communicationClarity: CommunicationClarity = Field(default_factory=CommunicationClarity)
    jobFit: JobFit = Field(default_factory=JobFit)
    # v4.5 blocks. Each defaults to its "nothing observed" value so an SC-4.0
    # prompt row validates unchanged — and so that, on the tiered path, a model
    # that drops a block degrades to "no signal" rather than to a failed
    # session. The rule table reads exactly one field from each.
    interviewCompletion: InterviewCompletion = Field(default_factory=InterviewCompletion)
    sessionAssistAssessment: SessionAssistAssessment = Field(default_factory=SessionAssistAssessment)
    locationAssessment: LocationAssessment = Field(default_factory=LocationAssessment)


M5ClaimScorerOutputSchema = M5ClaimScorerOutput

# ───────────────────────────────────────────────────────────────────────────
# Call 1 — input contract (one claim thread per evaluated M1 stage)
# ───────────────────────────────────────────────────────────────────────────


class ClaimThread(TypedDict, total=False):
    """One complete probe of one résumé claim, as sent to Call 1.

    Built by `BrainScoringPipeline.build_claim_threads` from the M1 plan stage +
    the turn evaluations that fired on it. Multiple follow-ups on one claim stay
    in ONE thread: the prompt judges the thread as a whole, and the aggregator
    counts one claim, so splitting them would double-count a single concern into
    a FAKE verdict.
    """

    stageId: str
    targetClaim: str
    claimImportance: ClaimImportance
    # Passed through for reviewer traceability; the prompt ignores it.
    depthBudget: Optional[int]
    primaryQuestion: str
    followUpQuestions: List[str]
    candidateAnswers: List[str]
    # Omitted (not sent as '') when the plan shape predates the field.
    evidenceObjective: str
    minimumSufficientEvidence: str


# ───────────────────────────────────────────────────────────────────────────
# Call 2 — summary writer output
# ───────────────────────────────────────────────────────────────────────────

# The twelve `risk_flags[].flag` values the retired v6.x summariser wrote
# into `alan_risk_flags` (M5 UAT fix package, Oct 21 2026). Kept so the
# pipeline and a rescore reset can still delete those rows on older
# sessions; nothing writes them any more.
M5_SUMMARISER_RISK_FLAGS = (
    "refusal_or_evasion",
    "internal_contradiction",
    "ownership_denial",
    "wrong_domain",
    "impossible_timeline",
    "systematic_incoherence",
    "session_assist_pattern",
    "location_mismatch",
    "incomplete_interview",
    "identity_lock",
    "liveness_lock",
    "no_knowledge",
)

M5SummariserRiskFlag = str


class M5SummaryNarrative(TypedDict, total=False):
    """The narrative block persisted onto `alan_final_reports.report`. Read back
    by `InterviewSummaryService` so the reviewer Summary tab shows the SAME prose
    the dimension cards do, instead of a third, independently-generated
    narrative from the `interview_summary` prompt.
    """

    keyHighlights: List[str]
    keyConcerns: List[str]
    reviewerFollowups: List[str]
