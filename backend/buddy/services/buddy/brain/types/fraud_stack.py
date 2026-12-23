"""Port of server/services/alan/brain/types/fraudStack.ts.

M5 v4 "fraud stack" types — the brain team's Nov 10 2026 handoff
(`ai_interviewer_brain` branch `handoff/buddy-fraud-stack-tier4-m5v2.7-2026-11-10`,
folder `handoff/alan_fraud_stack_2026_11_10`). It is the post-scorer layer
that sits ON TOP of the M5 v3 tiered verdict:

  Tier 4      deep-media checks — face verification (`identity`), background
              analysis (`curtain`), screen-recording analysis (`video`) and
              voice analysis (`audio`, Reality Defender, not yet enabled);
  Location v2 the five-problem location classifier over the profile country,
              the country the candidate SAID, the consent-IP country and the
              browser timezone (replaces the legacy résumé-vs-phone rule);
  Scorecard   the M5 v2.9 reviewer scorecard the brain's reviewer UI renders.

Two casing conventions meet here, both the brain team's:
  - everything that is INPUT to the v2.9 prompt is camelCase (`tier4`,
    `locationV2`, `transcript`, `evidenceIndex`), matching the persisted
    report blob the prompt reads them alongside (SCHEMA.md);
  - the scorecard the prompt EMITS is snake_case, because the reviewer UI
    reads it verbatim (HOW_REPORT_IS_FED.md). It is persisted as emitted.

Per PORTING.md rule 5 every value here is a plain dict with the TS keys; the
TypedDicts below are documentation only.
"""
from __future__ import annotations

from typing import Any, Dict, FrozenSet, List, Literal, Optional, Tuple, TypedDict

from pydantic import ConfigDict, Field, field_validator, model_validator

from buddy.services.buddy.brain.types._zod import ZodModel, js_trim, parse, safe_parse  # noqa: F401

# ───────────────────────────────────────────────────────────────────────────
# Tier 4
# ───────────────────────────────────────────────────────────────────────────

TIER4_PIPELINES: Tuple[str, ...] = ("identity", "curtain", "video", "audio")
Tier4PipelineName = Literal["identity", "curtain", "video", "audio"]

# The per-pipeline verdicts that count as fraud — `run.py:run_tier4`. Any one
# of them makes the Tier 4 overall verdict FRAUD (the "Nov-10 binary rule");
# everything else is REAL or, when a pipeline errored, SUSPICIOUS.
TIER4_FRAUD_VERDICTS: FrozenSet[str] = frozenset(
    {
        "FRAUD_IMPERSONATION",
        "CURTAIN_BACKGROUND",
        "AI_TOOL_USAGE",
        "AI_VOICE",
    }
)

Tier4OverallVerdict = Literal["REAL", "SUSPICIOUS", "FRAUD"]

# `ok`       the pipeline ran and rendered a verdict (which may be a
#            non-fraud review verdict such as NO_REFERENCE);
# `error`    it could not render one (no media, download/ffmpeg/LLM failure)
#            → `finalVerdict` INSUFFICIENT_DATA → overall SUSPICIOUS;
# `disabled` switched off for this challenge (no active prompt row) or not
#            yet available (audio) → NOT_CHECKED, never an error.
Tier4PipelineStatus = Literal["ok", "error", "disabled"]

# `identity/run.py:_combine` vocabulary. Only FRAUD_IMPERSONATION is fraud.
Tier4IdentityVerdict = Literal[
    "REAL",
    "FRAUD_IMPERSONATION",
    "NEEDS_REVIEW_CONFLICT",
    "NEEDS_REVIEW_UNCERTAIN",
    "NEEDS_REVIEW_DARK",
    "NO_FACE",
    "AI_PROFILE",
    "NO_REFERENCE",
    "INSUFFICIENT_DATA",
]
# Curtain v2: HEAVILY_DARK / HEAVILY_BLURRED are non-escalating "could not verify" labels.
Tier4CurtainVerdict = Literal[
    "REAL", "CURTAIN_BACKGROUND", "HEAVILY_DARK", "HEAVILY_BLURRED", "INSUFFICIENT_DATA"
]
Tier4VideoVerdict = Literal["REAL", "AI_TOOL_USAGE", "INSUFFICIENT_DATA"]
# VOICE_SUSPICIOUS is Reality Defender's 45-55 band — never escalates.
Tier4AudioVerdict = Literal["NOT_CHECKED", "REAL", "AI_VOICE", "VOICE_SUSPICIOUS", "INSUFFICIENT_DATA"]


class Tier4FrameResult(TypedDict, total=False):
    """One classified snapshot / video frame. `content` is the video prompt's extra line."""

    frame: str
    verdict: str
    reasoning: str
    content: str


class Tier4PipelineResultBase(TypedDict, total=False):
    pipeline: str
    status: str
    # Pipeline verdict; `NOT_CHECKED` when disabled.
    finalVerdict: str
    # Short machine-readable failure tag when `status == 'error'` (`no_snapshots`, …).
    error: str
    # Human-readable reason when disabled / skipped.
    reason: str
    latencyMs: int


class Tier4IdentityResult(Tier4PipelineResultBase, total=False):
    # The brain's primary engine (AdaFace IR101 + InsightFace buffalo_l), run
    # by `OnnxFaceVerifier` in this process: cosine similarity plus the
    # reference's band (STRONG_MATCH … LIKELY_DIFFERENT); `similarity` is None
    # with the reason in `verdict` when a face is missing, the verifier failed
    # (`ERROR:<name>`) or it is not configured (`NOT_AVAILABLE`), and
    # `_combine` then lets GPT decide. See `identity_pipeline`.
    adaface: Dict[str, Any]  # {similarity: number | None, verdict: str}
    gpt: Dict[str, Any]  # {verdict: str, reasoning: str}
    referenceSource: str  # 'profile_pic_live' | 'none'


class Tier4FramesResult(Tier4PipelineResultBase, total=False):
    # Snapshots on the session before sampling (curtain: `framesTotal` of these were classified).
    framesAvailable: int
    framesTotal: int
    framesFlagged: int
    framesUnknown: int
    framesErrored: int
    perFrame: List[Tier4FrameResult]


class Tier4AudioResult(Tier4PipelineResultBase, total=False):
    # Reality Defender request id — the handle to re-fetch the analysis.
    requestId: Optional[str]
    rdStatus: Optional[str]
    # `resultsSummary.metadata.finalScore` (0-100; 0-44 authentic, 45-55 suspicious, 56-100 fake).
    rdScore: Optional[float]
    rdModels: List[Dict[str, Any]]  # [{name, status, finalScore}]
    clipsTotal: int
    clipsMerged: int


class Tier4Outcome(TypedDict, total=False):
    """Everything Tier 4 produced, per pipeline, with per-frame detail. Persisted
    on the report as `tier4Detail` for the audit trail; the prompt gets the
    compact `Tier4Block` instead (`compact_tier4_for_m5`), which carries only
    the top-3 flagged frames' reasoning."""

    overallVerdict: str
    overallReason: str
    pipelines: Dict[str, Dict[str, Any]]
    latencyMs: int


class Tier4TopFlaggedFrame(TypedDict, total=False):
    frame: Optional[str]
    content: str
    reasoning: str


class Tier4CompactPipeline(TypedDict, total=False):
    """`compact_tier4_for_m5` per-pipeline shape, camelCase per prod convention."""

    verdict: str
    evidence: str
    adaFaceSim: Optional[float]
    adaFaceVerdict: Optional[str]
    gptVerdict: Optional[str]
    gptReasoning: str
    referenceSource: str
    framesFlagged: int
    framesTotal: int
    topFlaggedFrames: List[Tier4TopFlaggedFrame]


class Tier4Block(TypedDict, total=False):
    """The `tier4` block the v2.9 prompt's R13 reads."""

    overallVerdict: str
    overallReason: str
    pipelines: Dict[str, Tier4CompactPipeline]


# ───────────────────────────────────────────────────────────────────────────
# Location v2
# ───────────────────────────────────────────────────────────────────────────

LocationV2Problem = Literal["PROBLEM_1", "PROBLEM_2", "PROBLEM_3", "PROBLEM_4", "PROBLEM_5"]


class LocationV2Block(TypedDict, total=False):
    """The `locationV2` block the v2.9 prompt's R14 reads — `LocationResult.
    to_dict()` plus the extractor's city / verbatim quote, camelCase per prod
    convention. `candidateSaidCountry` is the extractor's answer as given:
    an ISO code, or the literal `BLANK` when the candidate never stated one."""

    profileCountry: Optional[str]
    candidateSaidCountry: Optional[str]
    deviceCountry: Optional[str]
    browserTimezone: Optional[str]
    browserTzCountryGuess: Optional[str]
    utcOffsetTolerant: bool
    problem: Optional[str]
    narrative: str
    candidateSaidCity: Optional[str]
    candidateSaidVerbatim: str


# ───────────────────────────────────────────────────────────────────────────
# Scorecard (M5 v2.9 output)
# ───────────────────────────────────────────────────────────────────────────

# REAL | UNCERTAIN | FAKE from the prompt; INCOMPLETE only on the deterministic short-circuit card.
ScorecardVerdict = Literal["REAL", "UNCERTAIN", "FAKE", "INCOMPLETE"]
ScorecardVerdictSchema = ScorecardVerdict


def _upper_trimmed(value: Any) -> Any:
    """`z.preprocess((v) => typeof v === 'string' ? v.trim().toUpperCase() : v, z.string())`."""
    if isinstance(value, str):
        return js_trim(value).upper()
    return value


class _PassthroughModel(ZodModel):
    """zod `.passthrough()`: unknown keys are kept verbatim, after the keys of
    the shape (zod writes the shape's keys first, in shape order)."""

    model_config = ConfigDict(extra="allow")

    @model_validator(mode="before")
    @classmethod
    def _zod_drop_proto_key(cls, data: Any) -> Any:
        # zod never copies an own `__proto__` key onto the object it builds
        # (ZodObject._parse: `key.value !== "__proto__"`), so the one key a
        # passthrough object does NOT pass through is that one. Only at the
        # levels zod parses — nested passthrough values keep theirs.
        if isinstance(data, dict) and "__proto__" in data:
            return {k: v for k, v in data.items() if k != "__proto__"}
        return data


class _ScorecardOverview(_PassthroughModel):
    ZOD_OPTIONAL = frozenset({"result", "recommended_action", "fraud_severity"})
    ZOD_NOT_NULL = frozenset(
        {"result", "recommended_action", "fraud_severity", "headline_reason", "candidate_summary_bullets"}
    )

    result: Optional[str] = None
    recommended_action: Optional[str] = None
    fraud_severity: Optional[str] = None
    headline_reason: str = ""
    candidate_summary_bullets: List[str] = Field(default_factory=list)

    @field_validator("result", mode="before")
    @classmethod
    def _result_upper(cls, v: Any) -> Any:
        return _upper_trimmed(v)

    @field_validator("result", "recommended_action", "fraud_severity", "headline_reason", mode="before")
    @classmethod
    def _strict_str(cls, v: Any) -> Any:
        if v is not None and not isinstance(v, str):
            raise ValueError("Expected string")
        return v

    @field_validator("candidate_summary_bullets", mode="before")
    @classmethod
    def _strict_str_list(cls, v: Any) -> Any:
        if not isinstance(v, list) or any(not isinstance(x, str) for x in v):
            raise ValueError("Expected array of strings")
        return v


class _ScorecardFraudAssessment(_PassthroughModel):
    ZOD_OPTIONAL = frozenset({"severity_label"})
    ZOD_NOT_NULL = frozenset({"severity_label"})

    severity_label: Optional[str] = None

    @field_validator("severity_label", mode="before")
    @classmethod
    def _upper(cls, v: Any) -> Any:
        v = _upper_trimmed(v)
        if v is not None and not isinstance(v, str):
            raise ValueError("Expected string")
        return v


class _ScorecardTopCards(_PassthroughModel):
    ZOD_OPTIONAL = frozenset({"fraud_assessment"})
    ZOD_NOT_NULL = frozenset({"fraud_assessment"})

    fraud_assessment: Optional[_ScorecardFraudAssessment] = None


class _ScorecardResumeAuthenticity(_PassthroughModel):
    ZOD_OPTIONAL = frozenset({"fraud_verdict"})
    ZOD_NOT_NULL = frozenset({"fraud_verdict"})

    fraud_verdict: Optional[str] = None

    @field_validator("fraud_verdict", mode="before")
    @classmethod
    def _upper(cls, v: Any) -> Any:
        v = _upper_trimmed(v)
        if v is not None and not isinstance(v, str):
            raise ValueError("Expected string")
        return v


class M5Scorecard(_PassthroughModel):
    """What the pipeline READS off the scorecard, and nothing more. The brain's
    own runner does not validate the scorecard at all (it parses the JSON and
    stamps `schema_version`), and the reviewer UI reads the document verbatim,
    so every other key passes through untouched (`passthrough()`), in the
    snake_case the prompt emits. The pinned fields are the verdict-bearing
    ones — `snap_scorecard_to_verdict` overwrites them with the deterministic
    verdict, so they must at least exist as the right shape."""

    ZOD_OPTIONAL = frozenset({"resume_authenticity"})
    ZOD_NOT_NULL = frozenset(
        {"schema_version", "overview", "top_cards", "resume_authenticity", "interview_assessments"}
    )

    schema_version: str = ""
    overview: _ScorecardOverview
    top_cards: _ScorecardTopCards = Field(default_factory=_ScorecardTopCards)
    resume_authenticity: Optional[_ScorecardResumeAuthenticity] = None
    interview_assessments: List[Any] = Field(default_factory=list)

    @field_validator("schema_version", mode="before")
    @classmethod
    def _strict_str(cls, v: Any) -> Any:
        if not isinstance(v, str):
            raise ValueError("Expected string")
        return v


M5ScorecardSchema = M5Scorecard


class M5ScorecardProvenance(TypedDict, total=False):
    """`_provenance` on the persisted scorecard — the brain stamps model / seed /
    system_fingerprint so a reviewer can tell two runs apart. The Responses API
    this service uses has neither `seed` nor `system_fingerprint`, so those two
    are null here and the prompt row id stands in as the reproducibility key."""

    model: str
    promptId: str
    promptVersion: str
    seed: Optional[int]
    systemFingerprint: Optional[str]
    generatedAt: str
    # Fields `snap_scorecard_to_verdict` had to overwrite (empty on a clean run).
    verdictFieldsSnapped: List[str]
