"""Port of server/services/alan/brain/types/score.ts.

M5 scorer + CX scorer output shape (SCORER_PROMPT_VERSION SC-3.0).

SC-3.0 replaced the numeric 0-5 rubric with a three-way LABEL per dimension
and a three-way fraud verdict. The scorer now emits, per dimension, a label
plus the reason bullets and the verbatim Buddy question that probed it — the
reviewer-facing card content — instead of a score/confidence/summary triple.

Labels:
  PASS        — probe answered coherently, no fraud signal
  UNCERTAIN   — too thin or genuinely ambiguous
  CONCERNING  — a fraud signal landed on this dimension

`identity` and `liveness` are NOT LLM judgements. They are computed by the
deterministic IdentityConsistencyScorer / LivenessScorer and passed INTO the
prompt, which copies them through ("do NOT re-score"). The pipeline then
overwrites them with the same deterministic source of truth and re-derives
the label from `score >= 3 → PASS, else CONCERNING`. They carry no
evidenceQuestion (no single Buddy question probes them) and never take
UNCERTAIN.

`finalVerdict` is likewise a deterministic function of the labels — see
`derive_final_verdict`, which mirrors the prompt's stated decision order. The
prompt asks the model to apply it; the pipeline recomputes and corrects it,
because an LLM "MUST" rule is probabilistic.

`timelineConsistency` was retired in SC-3.0 (brain team, Aug 2026). Timeline
problems now surface as the `impossibleTimeline` fraud signal rather than a
dimension of their own.

camelCase wire format end-to-end.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import Field, StrictStr, field_validator
from typing_extensions import Annotated

from buddy.services.buddy.brain.types._zod import Num, ZodModel, js_trim, parse, safe_parse  # noqa: F401

# ───────────────────────────────────────────────────────────────────────────
# Dimension labels
# ───────────────────────────────────────────────────────────────────────────

DimensionLabel = Literal["PASS", "CONCERNING", "UNCERTAIN"]
DimensionLabelSchema = DimensionLabel

# identity / liveness labels.
#
# IDENTITY is binary: `integrity_score_to_label` maps >= 3 to PASS and <= 2 to
# CONCERNING, and a CONCERNING identity is an impersonation signal that goes
# straight to fraud ops.
#
# LIVENESS is three-state since the graded slow-response rule (brain team,
# Sep 2026) — see `liveness_score_to_label`. Score 2 means "borderline, a human
# should look", which is UNCERTAIN, not CONCERNING. The enum therefore has to
# carry all three; identity simply never produces the middle one.
IntegrityLabel = Literal["PASS", "CONCERNING", "UNCERTAIN"]
IntegrityLabelSchema = IntegrityLabel

# Inbound label aliases. The canonical set is PASS / CONCERNING / UNCERTAIN.
# `SUPPORTED` is tolerated because the first SC-3.0 prompt revision used it
# before the brain team renamed it to PASS — prompt text lives in
# `alan_brain_prompts`, so an older row can still be reactivated from the
# admin UI and must not hard-fail scoring.
_INBOUND_LABEL_ALIASES: Dict[str, str] = {
    "PASS": "PASS",
    "SUPPORTED": "PASS",
    "SUPPORT": "PASS",
    "CONCERNING": "CONCERNING",
    "CONCERN": "CONCERNING",
    "UNCERTAIN": "UNCERTAIN",
}


def normalise_dimension_label(raw: Any) -> Optional[str]:
    """Coerce a raw label string to the canonical set; None when unrecognised."""
    if not isinstance(raw, str):
        return None
    return _INBOUND_LABEL_ALIASES.get(js_trim(raw).upper())


def _coerce_label(v: Any) -> Any:
    """`CoercedDimensionLabelSchema` / `CoercedIntegrityLabelSchema` preprocess."""
    n = normalise_dimension_label(v)
    return n if n is not None else v


# ───────────────────────────────────────────────────────────────────────────
# Per-dimension verdicts
# ───────────────────────────────────────────────────────────────────────────

# Status of an integrity dimension, mirroring the deterministic scorers'
# `scoreToStatus`. Emitted by the prompt (copied from its input) and
# overwritten by the pipeline.
TrackStatus = Literal["verified", "likelyTrue", "unclear", "inconsistent", "highRisk"]
TrackStatusSchema = TrackStatus

# Inbound status aliases (M5 v1, Aug 2026).
#
# The v1 prompt names the UNCERTAIN status three different ways in three
# places — `uncertain` in the STATUS VALUES bullet list, `unverified` in the
# label-mapping list directly beneath it, and `unclear` in validation check
# 20. Only `unclear` matches this codebase and the `alan_track_scores.status`
# ENUM, so it is the canonical form and the other two coerce onto it.
#
# Brain team confirmed `highRisk` is a valid CONCERNING status in v1, so it
# stays in the canonical set even though the prompt's mapping list omits it.
_INBOUND_STATUS_ALIASES: Dict[str, str] = {
    "verified": "verified",
    "likelytrue": "likelyTrue",
    "unclear": "unclear",
    "unverified": "unclear",
    "uncertain": "unclear",
    "inconsistent": "inconsistent",
    "highrisk": "highRisk",
}


def normalise_track_status(raw: Any) -> Optional[str]:
    """Coerce a raw status string to the canonical set; None when unrecognised."""
    if not isinstance(raw, str):
        return None
    return _INBOUND_STATUS_ALIASES.get(js_trim(raw).lower())


def _coerce_track_status(v: Any) -> Any:
    """`CoercedTrackStatusSchema` — `status` as the LLM emits it on a
    conversation dimension. Nullable and defaulted: v9.2 / SC-3.0 prompt rows
    emit no status at all, and an admin can reactivate one of those rows at any
    time, so a missing status must never fail a session.
    """
    if v is None:
        return None
    n = normalise_track_status(v)
    return n if n is not None else v


_Score05 = Annotated[Num, Field(ge=0, le=5)]
_Unit = Annotated[Num, Field(ge=0, le=1)]
_Score15 = Annotated[Num, Field(ge=1, le=5)]


class AppliedRule(ZodModel):
    """Audit trace entry attached to the deterministic integrity dimensions."""

    rule: StrictStr
    effect: StrictStr


AppliedRuleSchema = AppliedRule


class DimensionVerdict(ZodModel):
    """One conversation dimension as the LLM emits it: the label, the bullets the
    reviewer card renders, and the verbatim Buddy question that was the primary
    probe.
    """

    ZOD_NOT_NULL = frozenset({"reasonBullets", "summary", "topEvidence", "topConcerns"})

    label: DimensionLabel
    # M5 v1 finer-grained qualifier beneath the label ("verified" reads stronger
    # than "likelyTrue" though both mean PASS). Null on pre-v1 prompt rows.
    # Reviewer-facing only — the label is what drives the verdict.
    status: Optional[TrackStatus] = None
    reasonBullets: List[StrictStr] = []
    # Verbatim Buddy question that probed this dimension.
    evidenceQuestion: Optional[StrictStr] = None
    # SC-4.0 fields. All four are OPTIONAL and default to the SC-3.0 behaviour,
    # because the SC-3.0 m5_scorer prompt emits none of them and an admin can
    # have that prompt row active on any challenge.
    #
    # On the SC-4.0 claim-aggregate path they are always populated: `score`
    # comes from the deterministic Rule 6 table in `M5Aggregator` (2-5, finer
    # than the label projection), and the three prose fields come from the
    # m5_scorer_summary call. `makeTrackRow` falls back to the SC-3.0
    # projections whenever they are absent.
    score: Optional[_Score05] = None
    summary: StrictStr = ""
    topEvidence: List[StrictStr] = []
    topConcerns: List[StrictStr] = []

    @field_validator("label", mode="before")
    @classmethod
    def coerce_label_field(cls, v: Any) -> Any:
        return _coerce_label(v)
    @field_validator("status", mode="before")
    @classmethod
    def coerce_status_field(cls, v: Any) -> Any:
        return _coerce_track_status(v)


class IntegrityDimensionVerdict(ZodModel):
    """identity / liveness. Same card contract (label + bullets, no
    evidenceQuestion) plus the deterministic scorer's numbers and audit trace.
    The prompt copies these through from its input; the pipeline overwrites
    every field except `reasonBullets` with the deterministic source of truth.
    """

    ZOD_NOT_NULL = frozenset({"reasonBullets", "topEvidence", "topConcerns", "appliedRules"})

    label: IntegrityLabel
    reasonBullets: List[StrictStr] = []
    # 1-5 from the deterministic scorer. Drives the label and the verdict.
    score: _Score05
    status: TrackStatus
    confidence: _Unit
    summary: StrictStr
    topEvidence: List[StrictStr] = []
    topConcerns: List[StrictStr] = []
    appliedRules: List[AppliedRule] = []

    @field_validator("label", mode="before")
    @classmethod
    def coerce_label_field(cls, v: Any) -> Any:
        return _coerce_label(v)


class LocationDimensionVerdict(ZodModel):
    """`location` (M5 v1, Aug 2026). The LLM cross-checks the résumé's claimed
    location against whatever runtime sources are present in `locationSignals`.
    Binary PASS / CONCERNING like identity and liveness, but unlike those two it
    is a genuine LLM judgement — there is no deterministic scorer behind it, so
    nothing overwrites it afterwards.

    INFORMATIONAL in this build: deliberately absent from
    VERDICT_DRIVING_DIMENSIONS and excluded from the risk-flag sweep.
    """

    ZOD_NOT_NULL = frozenset({"reasonBullets", "topEvidence", "topConcerns", "appliedRules"})

    label: IntegrityLabel
    status: Optional[TrackStatus] = None
    reasonBullets: List[StrictStr] = []
    topEvidence: List[StrictStr] = []
    topConcerns: List[StrictStr] = []
    appliedRules: List[AppliedRule] = []

    @field_validator("label", mode="before")
    @classmethod
    def coerce_label_field(cls, v: Any) -> Any:
        return _coerce_label(v)
    @field_validator("status", mode="before")
    @classmethod
    def coerce_status_field(cls, v: Any) -> Any:
        return _coerce_track_status(v)


class M5LocationEcho(ZodModel):
    """Inbound `location` echo (`LocationDimensionVerdictSchema.partial()
    .extend({label: CoercedDimensionLabelSchema.optional()}).optional()`).
    Fully optional and label-tolerant for the same reason as M5IntegrityEcho:
    an active v9.2 prompt row emits no location at all, and a v1 row that slips
    an UNCERTAIN through (the prompt forbids it, but a "MUST" is probabilistic)
    must not fail the whole session over a dimension that does not drive the
    verdict.
    """

    ZOD_OPTIONAL = frozenset(
        {"label", "status", "reasonBullets", "topEvidence", "topConcerns", "appliedRules"}
    )
    ZOD_NOT_NULL = frozenset({"label", "reasonBullets", "topEvidence", "topConcerns", "appliedRules"})

    label: Optional[DimensionLabel] = None
    status: Optional[TrackStatus] = None
    reasonBullets: Optional[List[StrictStr]] = None
    topEvidence: Optional[List[StrictStr]] = None
    topConcerns: Optional[List[StrictStr]] = None
    appliedRules: Optional[List[AppliedRule]] = None

    @field_validator("label", mode="before")
    @classmethod
    def coerce_label_field(cls, v: Any) -> Any:
        return _coerce_label(v)
    @field_validator("status", mode="before")
    @classmethod
    def coerce_status_field(cls, v: Any) -> Any:
        return _coerce_track_status(v)


_INTEGRITY_ECHO_FIELDS = frozenset(
    {
        "label",
        "reasonBullets",
        "score",
        "status",
        "confidence",
        "summary",
        "topEvidence",
        "topConcerns",
        "appliedRules",
    }
)


class M5IntegrityEcho(ZodModel):
    """identity / liveness as the LLM echoes them back
    (`IntegrityDimensionVerdictSchema.partial().extend({label:
    CoercedDimensionLabelSchema.optional()}).optional()`).

    Everything here is optional and the label deliberately accepts the FULL
    three-label set, even though the prompt states these two dimensions are
    binary. Rationale: the pipeline recomputes the label, score, status,
    confidence, summary, evidence, concerns and appliedRules from the
    deterministic integrity scorers and keeps ONLY `reasonBullets` — so this
    echo must never be able to fail a session over a value we are about to
    discard. A score of 3 maps to status `unclear`, which makes an `UNCERTAIN`
    label a realistic model slip; strict validation here would turn that slip
    into a FAILED session and no report at all.

    The echoed label is still read for prompt-health telemetry — see
    `Scorer.log_verdict_drift`.
    """

    ZOD_OPTIONAL = _INTEGRITY_ECHO_FIELDS
    ZOD_NOT_NULL = _INTEGRITY_ECHO_FIELDS

    label: Optional[DimensionLabel] = None
    reasonBullets: Optional[List[StrictStr]] = None
    score: Optional[_Score05] = None
    status: Optional[TrackStatus] = None
    confidence: Optional[_Unit] = None
    summary: Optional[StrictStr] = None
    topEvidence: Optional[List[StrictStr]] = None
    topConcerns: Optional[List[StrictStr]] = None
    appliedRules: Optional[List[AppliedRule]] = None

    @field_validator("label", mode="before")
    @classmethod
    def coerce_label_field(cls, v: Any) -> Any:
        return _coerce_label(v)


DimensionVerdictSchema = DimensionVerdict
IntegrityDimensionVerdictSchema = IntegrityDimensionVerdict
LocationDimensionVerdictSchema = LocationDimensionVerdict
M5LocationEchoSchema = M5LocationEcho
M5IntegrityEchoSchema = M5IntegrityEcho

# The five dimensions the LLM judges from the transcript.
CONVERSATION_DIMENSIONS = (
    "education",
    "employment",
    "roleCredibility",
    "communicationClarity",
    "jobDescriptionScore",
)

# The two deterministic integrity dimensions.
INTEGRITY_DIMENSIONS = ("identity", "liveness")

# Dimensions that drive `finalVerdict` (prompt: "Verdict-driving dims").
# `communicationClarity` and `jobDescriptionScore` are INFORMATIONAL and must
# never affect the verdict or routing.
#
# `location` is INFORMATIONAL here too, and this deliberately diverges from the
# M5 v1 prompt, which lists it as verdict-driving. The brain team's written
# answers (Aug 2026) describe location running "on the informational path" for
# v1, and the prompt text was not updated to match. Until that is reconciled
# the safe reading wins, because the two directions are not symmetric:
#
#   - identity / liveness look like precedent for a binary verdict-driving dim,
#     but they are NOT LLM judgements — the pipeline overwrites both with the
#     deterministic scorers' output, so a model slip there is discarded.
#   - location has no deterministic backstop. Listing it here would let a
#     single hallucinated mismatch produce CONCERNING → FAKE → fraudOpsReview
#     on a real candidate.
#
# We also cannot yet supply most of what the prompt's location rules assume:
# no VPN/proxy/ASN detection, no phone country code, and one IP-derived
# reading rather than independent browser + network sources. Promoting it is
# a one-line change here plus a TrackDimension enum value and the matching
# `alan_track_scores.dimension` ENUM migration.
VERDICT_DRIVING_DIMENSIONS = (
    "education",
    "employment",
    "roleCredibility",
    "identity",
    "liveness",
)

# The three verdict-driving dimensions whose UNCERTAIN downgrades to UNCERTAIN.
VERDICT_DRIVING_CONVERSATION_DIMENSIONS = (
    "education",
    "employment",
    "roleCredibility",
)

# Dimensions shown to reviewers but excluded from the verdict.
INFORMATIONAL_DIMENSIONS = (
    "communicationClarity",
    "jobDescriptionScore",
    "location",
)

# Dimensions excluded from the `track_score_high_risk` sweep in
# `persistRiskFlags`. A CONCERNING label here must not inflate riskFlagCount,
# because the RoutingEngineService fallback ruleset routes on that count.
#
# Narrower than INFORMATIONAL_DIMENSIONS on purpose: `communicationClarity`
# does not drive the verdict but HAS always raised a risk flag, and that
# predates M5 v1 — this list exists so adding `location` does not quietly
# change it.
RISK_FLAG_EXEMPT_DIMENSIONS = (
    "jobDescriptionScore",
    "location",
)

ConversationDimension = Literal[
    "education", "employment", "roleCredibility", "communicationClarity", "jobDescriptionScore"
]
IntegrityDimension = Literal["identity", "liveness"]


class M5TrackScores(ZodModel):
    """LLM-emitted trackScores. The five conversation dimensions are validated
    strictly — they are the LLM's actual judgement and drive the verdict.
    identity / liveness are tolerant echoes; see M5IntegrityEcho.
    """

    ZOD_OPTIONAL = frozenset({"identity", "liveness", "location"})
    ZOD_NOT_NULL = frozenset({"identity", "liveness", "location"})

    education: DimensionVerdict
    employment: DimensionVerdict
    roleCredibility: DimensionVerdict
    communicationClarity: DimensionVerdict
    jobDescriptionScore: DimensionVerdict
    identity: Optional[M5IntegrityEcho] = None
    liveness: Optional[M5IntegrityEcho] = None
    location: Optional[M5LocationEcho] = None


class ReportTrackScores(ZodModel):
    """Fully-composed trackScores as persisted in the report blob. Here identity /
    liveness are produced by CODE rather than by the LLM — identity by
    `integrity_score_to_label` (binary: >= 3 PASS, <= 2 CONCERNING) and liveness
    by `liveness_score_to_label` (three-state: 1 CONCERNING, 2 UNCERTAIN,
    >= 3 PASS).
    """

    ZOD_OPTIONAL = frozenset({"location"})
    ZOD_NOT_NULL = frozenset({"location"})

    education: DimensionVerdict
    employment: DimensionVerdict
    roleCredibility: DimensionVerdict
    communicationClarity: DimensionVerdict
    jobDescriptionScore: DimensionVerdict
    identity: IntegrityDimensionVerdict
    liveness: IntegrityDimensionVerdict
    # Optional: absent whenever the active m5_scorer prompt row predates v1.
    # Persisted into the report blob only — location gets no `alan_track_scores`
    # row, so no `dimension` ENUM migration is needed while it stays
    # informational.
    location: Optional[LocationDimensionVerdict] = None


M5TrackScoresSchema = M5TrackScores
ReportTrackScoresSchema = ReportTrackScores

# ───────────────────────────────────────────────────────────────────────────
# Verdict + routing
# ───────────────────────────────────────────────────────────────────────────

# The scorer's fraud call.
#
# `INCOMPLETE` is the fourth value, added with the M5 v3 tiered scorer (Oct
# 2026): the interview ended before enough candidate turns existed to judge
# credibility (brain rule D1, `turn_count <= 6`). It is NOT a fraud finding —
# it routes to a follow-up interview, never to fraud ops — and only the tiered
# path (`BrainScoringPipeline.run_tiered_m5`) ever produces it. The SC-3.0 and
# SC-4.0 paths still emit the original three.
FinalVerdictLabel = Literal["FAKE", "REAL", "UNCERTAIN", "INCOMPLETE"]
FinalVerdictLabelSchema = FinalVerdictLabel

# Downstream routing. Mechanically derived from the final verdict — see
# VERDICT_TO_ROUTING. The prompt emits it too; `Scorer` re-derives it so the
# two can never disagree. `followupInterview` is M5 v3 (tiered) only — the
# routing an INCOMPLETE verdict maps to. Persists as the pre-existing
# `RecommendedAction.FOLLOWUP_INTERVIEW` DB value.
RoutingDecision = Literal[
    "fraudOpsReview",
    "recruiterReview",
    "proceedToNextStage",
    "followupInterview",
]
RoutingDecisionSchema = RoutingDecision

# FAKE → fraud ops, UNCERTAIN → recruiter, REAL → proceed, INCOMPLETE →
# follow-up interview. Deterministic. The INCOMPLETE row is the brain team's
# summariser mapping (`INCOMPLETE → followup_interview`, "Verdict mapping
# (locked)").
VERDICT_TO_ROUTING: Dict[str, str] = {
    "FAKE": "fraudOpsReview",
    "UNCERTAIN": "recruiterReview",
    "REAL": "proceedToNextStage",
    "INCOMPLETE": "followupInterview",
}

# Routing severity, strictest first. CounterRules only ever escalates.
#
# `followupInterview` ranks ABOVE `fraudOpsReview`, mirroring the brain
# team's cross-tier severity order `INCOMPLETE (4) > FAKE (3) > UNCERTAIN (2)
# > REAL (1)` (`rules.py:VERDICT_SEVERITY`): an interview too short to judge
# is terminal — nothing, not even an identity lock, re-routes it, because the
# reviewer's next step is to get a real interview on record, not to
# adjudicate one that never happened. Only the tiered path can reach it.
ROUTING_RANK: Dict[str, int] = {
    "proceedToNextStage": 1,
    "recruiterReview": 2,
    "fraudOpsReview": 3,
    "followupInterview": 4,
}

# Inverse of VERDICT_TO_ROUTING — used when a backstop escalates routing.
ROUTING_TO_VERDICT: Dict[str, str] = {
    "fraudOpsReview": "FAKE",
    "recruiterReview": "UNCERTAIN",
    "proceedToNextStage": "REAL",
    "followupInterview": "INCOMPLETE",
}


def derive_final_verdict(track_scores: Dict[str, Any]) -> str:
    """The prompt's stated decision order, implemented deterministically:

      1. Any verdict-driving dim CONCERNING            → FAKE
      2. Else any of {education, employment,
         roleCredibility} UNCERTAIN                    → UNCERTAIN
      3. Else all 5 verdict-driving dims PASS          → REAL
      4. Otherwise                                     → UNCERTAIN

    `communicationClarity` and `jobDescriptionScore` are never consulted.

    The prompt asks the model to apply this itself and self-check it (checks
    9 + 10), but an LLM "MUST" rule is probabilistic — so this is the authority
    and `Scorer` corrects the emitted verdict against it. Case 3 also guarantees
    the prompt's own invariant: FAKE always has a CONCERNING driving dim.
    """
    driving = [track_scores[dim]["label"] for dim in VERDICT_DRIVING_DIMENSIONS]
    if "CONCERNING" in driving:
        return "FAKE"
    conversation_uncertain = any(
        track_scores[dim]["label"] == "UNCERTAIN" for dim in VERDICT_DRIVING_CONVERSATION_DIMENSIONS
    )
    if conversation_uncertain:
        return "UNCERTAIN"
    if all(label == "PASS" for label in driving):
        return "REAL"
    # The prompt's case 4 ("Otherwise → UNCERTAIN"). Kept so this function
    # stays a faithful, total implementation of the documented decision order —
    # e.g. liveness can be UNCERTAIN, and this is already correct for it.
    return "UNCERTAIN"


# ───────────────────────────────────────────────────────────────────────────
# Candidate experience (unchanged — separate CxScorer pass)
# ───────────────────────────────────────────────────────────────────────────


class CxDimensions(ZodModel):
    singleQuestion: _Score15
    followUpCoherence: _Score15
    transitionQuality: _Score15
    toneSafety: _Score15
    questionLength: _Score15


class CandidateExperience(ZodModel):
    candidateExperienceScore: _Score15
    label: Literal["Excellent", "Good", "Mixed", "Poor", "Bad"]
    dimensions: CxDimensions
    compoundQuestionExamples: List[StrictStr]
    jarringTransitionExamples: List[StrictStr]
    worstMoment: Optional[StrictStr]
    bestMoment: Optional[StrictStr]


CxDimensionsSchema = CxDimensions
CandidateExperienceSchema = CandidateExperience

# ───────────────────────────────────────────────────────────────────────────
# M5 output + composed report
# ───────────────────────────────────────────────────────────────────────────


class M5Output(ZodModel):
    """What the M5 scorer returns. `routingDecision` is accepted but re-derived
    from `finalVerdict` before use (the prompt declares the mapping mechanical).
    """

    ZOD_NOT_NULL = frozenset(
        {
            "fraudSignalsFound",
            "evidencePerSignal",
            "candidateCorrectionsOfResume",
            "finalVerdictConfidence",
            "finalVerdictReasonBullets",
        }
    )

    fraudSignalsFound: List[StrictStr] = []
    evidencePerSignal: Dict[str, StrictStr] = {}
    candidateCorrectionsOfResume: List[StrictStr] = []
    trackScores: M5TrackScores
    finalVerdict: FinalVerdictLabel
    finalVerdictConfidence: _Unit = 0.5
    finalVerdictReasonBullets: List[StrictStr] = []
    routingDecision: RoutingDecision


class FlaggedConcern(ZodModel):
    dimension: StrictStr
    label: DimensionLabel
    concerns: List[StrictStr]


class ScoreReport(ZodModel):
    """The full report persisted to `alan_final_reports.report` (schema_version
    '2.0'). M5 output with identity / liveness resolved deterministically, CX
    merged in, and `flaggedConcerns` derived from the CONCERNING dims.

    TYPE-ONLY. Never validated at runtime in the TS build — the report is
    assembled by `BrainScoringPipeline.compose_score_report` from
    already-validated inputs, so it exists to document the persisted shape.
    """

    fraudSignalsFound: List[StrictStr]
    evidencePerSignal: Dict[str, StrictStr]
    candidateCorrectionsOfResume: List[StrictStr]
    trackScores: ReportTrackScores
    finalVerdict: FinalVerdictLabel
    finalVerdictConfidence: _Unit
    finalVerdictReasonBullets: List[StrictStr]
    routingDecision: RoutingDecision
    candidateExperience: CandidateExperience
    # Dimensions labelled CONCERNING, with their bullets.
    flaggedConcerns: List[FlaggedConcern]


M5OutputSchema = M5Output
ScoreReportSchema = ScoreReport

# ───────────────────────────────────────────────────────────────────────────
# Legacy 0-5 bridge
# ───────────────────────────────────────────────────────────────────────────

# `alan_track_scores` predates SC-3.0: `score` is decimal(2,1) NOT NULL and
# `status` is a native ENUM, and several readers still average or threshold
# them (RoutingEngineService's fallback ruleset, InterviewSummaryService's
# mean_score, the reviewer PDF). SC-3.0 keeps those columns populated by
# projecting the label onto the old rubric, so no reader had to change and
# historical rows stay comparable.
#
# The projection is plumbing only — the reviewer UI renders the label.
# identity / liveness write their real deterministic score instead.
LABEL_TO_LEGACY_SCORE: Dict[str, int] = {
    "PASS": 4,
    "UNCERTAIN": 3,
    "CONCERNING": 2,
}

# Deterministic integrity threshold: >= 3 is a pass, <= 2 is a concern.
INTEGRITY_PASS_THRESHOLD = 3


def integrity_score_to_label(score: float) -> str:
    """IDENTITY label from the deterministic 1-5 score. Binary by design — 3
    ("unclear") is benefit of the doubt and passes, and anything at or below 2
    is an impersonation signal.

    Liveness does NOT use this; see `liveness_score_to_label`.
    """
    return "PASS" if score >= INTEGRITY_PASS_THRESHOLD else "CONCERNING"


# Liveness score at or below this is a fraud signal on its own.
LIVENESS_CONCERNING_THRESHOLD = 1
# Liveness score at exactly this is borderline — a human decides.
LIVENESS_UNCERTAIN_SCORE = 2


def liveness_score_to_label(score: float) -> str:
    """LIVENESS label from the deterministic 1-5 score. Three-state, mirroring the
    graded slow-response tiers:

      1  CONCERNING  severe slow cadence (median > 7 s) — a fraud signal alone
      2  UNCERTAIN   borderline (median 5-7 s) — recruiter review, not fraud ops
      3+ PASS        no verdict override

    The middle state is the whole point of the Sep 2026 revision: collapsing 2
    into CONCERNING is what sent ~79 thoughtful-pauser sessions to the fraud
    queue on the brain team's 236-session batch.
    """
    if score <= LIVENESS_CONCERNING_THRESHOLD:
        return "CONCERNING"
    if score == LIVENESS_UNCERTAIN_SCORE:
        return "UNCERTAIN"
    return "PASS"


# Canonical fraud-signal names, in the prompt's declared order. Used for
# stable ordering in the reviewer UI. `fraudSignalsFound` is intentionally
# typed as loose strings rather than an enum: a prompt revision that adds a
# signal must not hard-fail scoring for the whole session.
FRAUD_SIGNALS = (
    "refusalOrEvasion",
    "internalContradiction",
    "ownershipDenialOrAiUsage",
    "wildlyWrongDomain",
    "impossibleTimeline",
    "systematicIncoherence",
    # M5 v3 (Oct 2026) — the summariser's `risk_flags[].flag` vocabulary grew
    # from six to twelve. The six below are the additions, in the brain team's
    # declared order; `M5SummaryWriter` maps the prompt's snake_case spelling
    # onto these. The reviewer UI appends unknown names after its known order,
    # so a stale UI build still shows them.
    "sessionAssistPattern",
    "locationMismatch",
    "incompleteInterview",
    "identityLock",
    "livenessLock",
    "noKnowledge",
)
