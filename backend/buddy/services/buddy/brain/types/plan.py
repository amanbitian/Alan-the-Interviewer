"""Port of server/services/alan/brain/types/plan.ts.

M1 plan output — pv1.x flat shape, pv2.0 deep-probe shape, and the M1 v10
shape (Aug 2026). Persisted as JSON on alan_interview_plans.plan_json.

Stage IDs and branch keys are camelCase wire identifiers; the LLM is
prompted to emit them in this form so we don't translate at the parser.
`json_repair.snake_to_camel_deep` is the safety net if the model regresses.

pv2.0 adds:
  - top-level rationale (free-text reviewer summary)
  - per-stage depthBudget ∈ {0,1,2,4}
  - per-stage skippable (employmentSkimN only)
  - nested level-1 + level-2 branch shape on depth>=2 stages
  - employmentSkim<N> stage IDs

M1 v10 adds:
  - `branches` emitted as an ARRAY of {key, question} (coerced back to the
    record shape by M1V10Normalizer.branches_to_record, wired in below so it
    also applies to plans re-read from the DB)
  - `projectFocus` / `candidateAddendum` stage IDs (no employmentSkim)
  - `closing.primaryQuestion: null` — closing is a silent sign-off
  - no `openingMessage`; the greeting lives in `opening.primaryQuestion`
  - `promptShape: 'v10'`, stamped by the normalizer, so the runtime can tell
    a v10 plan from a pv2.5 one without a process-wide flag (prompts are
    per-challenge, so both shapes can be live at the same time)

Usage: `safe_parse(PlanSchema, raw)` → `{"success", "data"|"error"}`.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, Union, get_args

from pydantic import AfterValidator, BeforeValidator, StrictBool, StrictStr, TypeAdapter, field_validator
from typing_extensions import Annotated

from buddy.services.buddy.brain.domain_interview import DOMAIN_STAGE_IDS, PROMPT_SHAPE_DOMAIN
from buddy.services.buddy.brain.domain_tool_ruleout import ToolSlot
from buddy.services.buddy.brain.types._zod import JS_S, ZodModel, js_trim, parse, safe_parse  # noqa: F401

# Re-declared from M1V10Normalizer (`PROMPT_SHAPE_V10 = 'v10'`) so this module
# does not import the normaliser at load time — the TS normaliser declares
# its branch-key set locally for the same cycle reason.
PROMPT_SHAPE_V10 = "v10"


def _prompt_shape_v10() -> str:
    try:
        from buddy.services.buddy.brain.m1_v10_normalizer import PROMPT_SHAPE_V10 as shape

        return shape
    except ImportError:  # pragma: no cover - module owned by another porter
        return PROMPT_SHAPE_V10


# Canonical stage IDs. employment0..employmentN expand at plan build time
# to one stage per high-importance employment claim. employmentSkim0..N
# are pv2.0 depth-0 skip-eligible coverage probes for secondary employers.
_STAGE_ID_LITERALS = frozenset(
    [
        "opening",
        "identity",
        "chronology",
        "education",
        "roleCredibility",
        "behavioralPlausibility",
        "consistencyStressTest",
        "jobSpecificFit",  # pv2.6 (M1 §5 stage menu item 6 — JD-anchored)
        "projectFocus",  # M1 v10 §5 — one high-value cross-role project
        "candidateAddendum",  # M1 v10 — folded in before closing
        "closing",
        # Domain-expertise track (M1 domain plan): the 17 fixed stage ids from
        # the product team's domain script. They are snake_case on the wire and
        # stay that way — `snake_to_camel_deep` rewrites KEYS, never values.
        *DOMAIN_STAGE_IDS,
    ]
)
_EMPLOYMENT_RE = re.compile(r"^employment\d+\Z", re.ASCII)  # employment0, employment1, ...
_EMPLOYMENT_SKIM_RE = re.compile(r"^employmentSkim\d+\Z", re.ASCII)  # pv2.0: employmentSkim0, ...


_BANK_RE = re.compile(r"^bank\d+\Z", re.ASCII)  # local: recruiter question bank (question_bank.py)


def is_valid_stage_id(value: Any) -> bool:
    return isinstance(value, str) and (
        value in _STAGE_ID_LITERALS or bool(_EMPLOYMENT_RE.match(value)) or bool(_EMPLOYMENT_SKIM_RE.match(value))
        or bool(_BANK_RE.match(value))
    )


def _check_stage_id(value: str) -> str:
    if not is_valid_stage_id(value):
        raise ValueError(f"Invalid stage id: {value!r}")
    return value


StageId = Annotated[StrictStr, AfterValidator(_check_stage_id)]
StageIdSchema = TypeAdapter(StageId)

StageType = Literal["openingClosing", "substantive"]
StageTypeSchema = StageType

# Branch keys keyed off the M4 evaluator's classification output. M4 returns
# (e.g.) `tooGeneric`; orchestrator looks up `branches.ifTooGeneric` on the
# current stage. Plan generator selects which subset of branches to author
# per stage (employment uses the wider set; education a narrower one).
BranchKey = Literal[
    "ifTooGeneric",
    "ifScopeMismatch",
    "ifDateConflict",
    "ifGapOrOverlap",
    "ifInconsistent",
    "ifEvasive",
    "ifOwnershipUnclear",
    "ifMetricUnverified",
    "ifKnowledgeThin",
    "ifNoCompanyNamed",
    "ifDepartureVague",
    # Domain-expertise track — the M4 domain classifier emits `insufficient` /
    # `workflowFragmented` / `verificationSubjective`, which
    # `classification_to_branch_key` turns into these. `ifEvasive` is shared
    # with the general set. Mirror in M1V10Normalizer.KNOWN_BRANCH_KEYS.
    "ifInsufficient",
    "ifWorkflowFragmented",
    "ifVerificationSubjective",
]
BranchKeySchema = BranchKey
BRANCH_KEYS = get_args(BranchKey)
_BRANCH_KEY_SET = frozenset(BRANCH_KEYS)


class NestedBranch(ZodModel):
    """pv2.0 nested branch value. A level-1 branch can either be a plain string
    (legacy / depth<=1) or a {question, branches} object holding level-2
    sub-branches keyed by the SAME BranchKey set.

    Level-2 values must be plain strings — depth 3+ falls through to the
    dynamic follow-up path (DynamicFollowup), not from the plan.
    """

    question: StrictStr
    branches: Dict[BranchKey, StrictStr]


NestedBranchSchema = NestedBranch
BranchValue = Union[StrictStr, NestedBranch]
BranchValueSchema = BranchValue

# Depth budget for a stage (pv2.0). 0 = primary only; 1 = up to one
# follow-up; 2 = up to two; 4 = the single deep-probe stage. pv1.x plans omit
# this field and the orchestrator falls back to legacy budgets from EvalConfig.
# Domain-expertise track: the M1 domain prompt allocates depthBudget 3 to its
# two highest-value stages (practical_workflow, verifying_correctness).
# Without the 3 EVERY domain plan fails `PlanSchema` validation and falls back
# to the scaffold.
def _reject_bool(value: Any) -> Any:
    # `z.literal(1)` is `=== 1`, so `true` fails; pydantic's Literal would
    # otherwise accept True / False as 1 / 0.
    if isinstance(value, bool):
        raise ValueError("Invalid literal value")
    return value


DepthBudget = Annotated[Literal[0, 1, 2, 3, 4], BeforeValidator(_reject_bool)]
DepthBudgetSchema = DepthBudget


def _is_object(value: Any) -> bool:
    return isinstance(value, dict)


def _branches_to_record_local(value: Any) -> Dict[str, Any]:
    """Local re-declaration of M1V10Normalizer.branchesToRecord, used only if
    that module is not importable. Kept byte-for-byte in behaviour."""
    pairs: List[tuple] = []
    if isinstance(value, list):
        for item in value:
            if not _is_object(item):
                continue
            pairs.append(
                (
                    item.get("key"),
                    {"question": item.get("question"), "branches": item.get("branches")}
                    if "branches" in item
                    else item.get("question"),
                )
            )
    elif _is_object(value):
        pairs.extend(value.items())
    else:
        return {}

    out: Dict[str, Any] = {}
    for raw_key, raw_value in pairs:
        if not isinstance(raw_key, str) or raw_key not in _BRANCH_KEY_SET:
            continue
        if isinstance(raw_value, str):
            if len(js_trim(raw_value)) > 0:
                out[raw_key] = raw_value
            continue
        if not _is_object(raw_value):
            continue
        question = raw_value.get("question")
        if not isinstance(question, str) or len(js_trim(question)) == 0:
            continue
        nested: Dict[str, str] = {}
        for k, entry in _branches_to_record_local(raw_value.get("branches")).items():
            if isinstance(entry, str):
                nested[k] = entry
            elif _is_object(entry) and isinstance(entry.get("question"), str):
                nested[k] = entry["question"]
        out[raw_key] = {"question": question, "branches": nested}
    return out


def _branches_to_record(value: Any) -> Dict[str, Any]:
    try:
        from buddy.services.buddy.brain.m1_v10_normalizer import branches_to_record
    except ImportError:  # pragma: no cover - module owned by another porter
        return _branches_to_record_local(value)
    return branches_to_record(value)


# `BranchesSchema` — `z.preprocess(branchesToRecord, z.record(BranchKeySchema,
# BranchValueSchema))`. Stage.branches applies the same preprocessor below.
Branches = Annotated[Dict[BranchKey, BranchValue], BeforeValidator(lambda v: _branches_to_record(v))]
BranchesSchema = TypeAdapter(Branches)


class Stage(ZodModel):
    ZOD_OPTIONAL = frozenset(
        {
            "depthBudget",
            "skippable",
            "evidenceObjective",
            "minimumSufficientEvidence",
            "scopeIn",
            "scopeOut",
            "depthTier",
            "primaryQuestionSpecific",
            "primaryQuestionGeneric",
            "toolSlots",
            "resumeAlternatives",
            "jdSiblingTools",
        }
    )
    # `evidenceObjective` / `minimumSufficientEvidence` accept null (coerced to
    # absent); every other optional field rejects an explicit null, as in zod.
    ZOD_NULL_TO_ABSENT = frozenset({"evidenceObjective", "minimumSufficientEvidence"})
    ZOD_NOT_NULL = frozenset(
        {
            "depthBudget",
            "skippable",
            "scopeIn",
            "scopeOut",
            "depthTier",
            "primaryQuestionSpecific",
            "primaryQuestionGeneric",
            "toolSlots",
            "resumeAlternatives",
            "jdSiblingTools",
        }
    )

    stageId: StrictStr  # validated against StageIdSchema at use site
    stageLabel: StrictStr
    stageType: StageType
    # M1 v10 emits `closing.primaryQuestion: null` (a non-evidence sign-off).
    # Coerce null/absent to '' so the runtime type stays `str` — every consumer
    # already treats an empty question as "nothing to ask", and
    # BrainOrchestrator.next_stage_idx skips such a stage outright.
    primaryQuestion: StrictStr = ""
    targetClaim: Optional[StrictStr]
    # pv2.0 — present on every stage in deep mode; absent on pv1.x plans.
    depthBudget: Optional[DepthBudget] = None
    # pv2.0 — true only on employmentSkim_N stages.
    skippable: Optional[StrictBool] = None
    # The bar M1 set for this stage. Without these declared the fields M1 emits
    # are dropped before `plan_json` is persisted — which silently empties both
    # the M4 domain evaluator's primary input (it grades `currentAnswer` against
    # `minimumSufficientEvidence`) and the M5 `perTurnEvidenceLog`. Optional,
    # and null-tolerant: pre-Aug-2026 plan shapes omit them, while M1 v4.1
    # sends an explicit null on opening / closing / candidateAddendum. The two
    # spellings of "not set" must mean the same thing — a bare optional would
    # take the omission and REJECT the null, and one null on `opening` would
    # cost the entire plan. A wrong TYPE still fails.
    evidenceObjective: Optional[StrictStr] = None
    minimumSufficientEvidence: Optional[StrictStr] = None
    # Domain track — per-stage topic boundaries, passed to M4 domain.
    scopeIn: Optional[StrictStr] = None
    scopeOut: Optional[StrictStr] = None
    # Domain track, M1 v5.1 tool-ruleout fields. `surface` stages probe
    # learning / background / hypotheticals and stay answerable even when the
    # candidate has never touched the job's tool; `handsOn` stages need real
    # experience with it, and are the ones that get rerouted when the candidate
    # rules the tool out.
    depthTier: Optional[Literal["surface", "handsOn"]] = None
    # The two phrasings of the same template question: `_specific` names the
    # job's tool, `_generic` carries the `${actualTool}` placeholder the
    # orchestrator substitutes once a ruleout is detected. `primaryQuestion`
    # stays populated (normaliser copies `_specific` into it).
    primaryQuestionSpecific: Optional[StrictStr] = None
    primaryQuestionGeneric: Optional[StrictStr] = None
    # Job tools this stage is anchored on. M1 emits `toolSlot` (singular) in
    # single-app mode and `toolSlots` (array) in multi-app mode; the normaliser
    # collapses both to this array so the runtime has one shape to read.
    toolSlots: Optional[List[ToolSlot]] = None
    # Same-role tools from the candidate's résumé (fallback pool).
    resumeAlternatives: Optional[List[StrictStr]] = None
    # Same-role tools from the JD (fallback pool).
    jdSiblingTools: Optional[List[StrictStr]] = None
    # `branches` accepts BOTH the M1 v10 array (`[{key, question}]`) and every
    # earlier record shape, and drops unknown keys / empty questions before the
    # record schema sees them. Applied as a preprocessor (not only at
    # generation time) so a plan re-read from `plan_json` on every turn is
    # coerced the same way. A missing `branches` preprocesses to {}.
    branches: Dict[BranchKey, BranchValue] = {}

    @field_validator("primaryQuestion", mode="before")
    @classmethod
    def coerce_primary_question(cls, v: Any) -> Any:
        return "" if v is None else v

    @field_validator("evidenceObjective", "minimumSufficientEvidence", mode="before")
    @classmethod
    def coerce_evidence_text(cls, v: Any) -> Any:
        return v  # null → absent (dropped on dump via ZOD_OPTIONAL)

    @field_validator("branches", mode="before")
    @classmethod
    def coerce_branches(cls, v: Any) -> Any:
        return _branches_to_record(v)


class SessionMeta(ZodModel):
    """Domain track — the domain / application pair the plan was written around,
    echoed by M1 domain and preserved by M1DomainNormalizer.

    Persisted with the plan on purpose: every later turn needs the pair to
    build the M4 domain context, and reading it off the plan we have already
    loaded avoids a per-turn challenge-config lookup on the hot path — and
    cannot drift if the challenge config is edited mid-interview.
    """

    ZOD_OPTIONAL = frozenset({"domain", "application", "applications"})
    ZOD_NOT_NULL = frozenset({"domain", "application", "applications"})

    domain: Optional[StrictStr] = None
    application: Optional[StrictStr] = None
    # M1 v5.1 multi-app mode — the resolved anchor set. `application` stays
    # populated with the top anchor so single-app consumers are unchanged.
    applications: Optional[List[StrictStr]] = None


class Plan(ZodModel):
    ZOD_OPTIONAL = frozenset(
        {"rationale", "openingMessage", "closingMessage", "promptShape", "sessionMeta"}
    )
    ZOD_NOT_NULL = frozenset(
        {"rationale", "openingMessage", "closingMessage", "promptShape", "sessionMeta"}
    )

    candidateName: StrictStr
    role: StrictStr
    # pv2.0 — 1-2 sentence reviewer-facing explanation of stage choices.
    rationale: Optional[StrictStr] = None
    # M1-generated warm greeting prepended to Buddy's first interviewer turn,
    # before the first stage's primaryQuestion. Falls back to
    # `default_opening_message` when M1's plan omits it.
    openingMessage: Optional[StrictStr] = None
    # M1-generated warm sign-off appended as Buddy's final interviewer turn.
    # Falls back to `default_closing_message` when M1's plan omits it.
    closingMessage: Optional[StrictStr] = None
    # Which M1 prompt shape produced this plan. Stamped by the normalisers;
    # absent on every pv2.x plan, which the runtime reads as "legacy shape".
    # Drives: BrainOrchestrator.start() not prepending its own greeting (v10),
    # PlanGenerator skipping the employmentSkim coverage gate (v10), and the
    # stage drop-out budget using `max_total_turns_v10`.
    promptShape: Optional[StrictStr] = None
    sessionMeta: Optional[SessionMeta] = None
    stages: List[Stage]


StageSchema = Stage
PlanSchema = Plan
SessionMetaSchema = SessionMeta


def is_v10_plan(plan: Dict[str, Any]) -> bool:
    """True for plans generated from the M1 v10 prompt shape."""
    return (plan or {}).get("promptShape") == _prompt_shape_v10()


def is_domain_plan(plan: Dict[str, Any]) -> bool:
    """True for plans generated from the M1 domain prompt shape. Stamped by
    M1DomainNormalizer.normalize_domain_plan, so a plan re-read from `plan_json`
    on any later turn still identifies itself without a second DB lookup.
    """
    return (plan or {}).get("promptShape") == PROMPT_SHAPE_DOMAIN


def domain_context_from_plan(plan: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The domain / application pair for a domain plan, or None for any other
    plan. Source of truth for the M4 domain context on every turn after the first.
    """
    if not is_domain_plan(plan):
        return None
    meta = plan.get("sessionMeta") or {}
    domain = js_trim(meta.get("domain") or "")
    application = js_trim(meta.get("application") or "")
    if not domain or not application:
        return None
    # The plan is the runtime source of truth for the anchor set: the
    # orchestrator deliberately never re-reads the challenge config mid-session,
    # and M1 may have picked a different set from the configured one anyway.
    applications = [js_trim(app or "") for app in (meta.get("applications") or [])]
    applications = [app for app in applications if len(app) > 0]
    return {
        "domain": domain,
        "application": application,
        "applications": applications if len(applications) > 0 else [application],
    }


def _first_name(candidate_name: Optional[str]) -> str:
    return re.split("[" + JS_S + "]+", js_trim(candidate_name or ""))[0]


def default_opening_message(candidate_name: Optional[str]) -> str:
    """Deterministic warm-opening fallback — used only when M1's plan didn't
    include an `openingMessage`. Generic and human, no resume-specific
    references. Mirrors orchestrator._default_opening_message() in the brain.
    """
    first_name = _first_name(candidate_name)
    if first_name:
        return (
            f"Hey {first_name}, hope you're doing well today. Thanks so much "
            "for jumping on this call — I'm looking forward to learning a bit "
            "about your background."
        )
    return (
        "Hey, hope you're doing well today. Thanks so much for jumping on this "
        "call — I'm looking forward to learning a bit about your background."
    )


def default_closing_message(candidate_name: Optional[str]) -> str:
    """Deterministic closing fallback — used only when M1's plan didn't include a
    `closingMessage`. Generic and warm, no resume- or conversation-specific
    references. Mirrors orchestrator._default_closing_message() in the brain.
    """
    first_name = _first_name(candidate_name) or "there"
    return (
        f"Thanks so much, {first_name}. I really appreciate you walking me through "
        "your background today. Our team will review and follow up in the coming days "
        "— wishing you the best."
    )


def classification_to_branch_key(classification: Optional[str]) -> Optional[str]:
    """Convert an M4 classification (camelCase) to its branch key. Used by
    BrainOrchestrator to look up the right branch on the current stage.
      tooGeneric → ifTooGeneric
      scopeMismatch → ifScopeMismatch
      etc.
    Single-word classifications (specific, evasive, inconsistent, unclear)
    also follow the rule: evasive → ifEvasive.
    """
    if not classification:
        return None
    camel = "if" + classification[0].upper() + classification[1:]
    return camel if camel in _BRANCH_KEY_SET else None


def get_level1_branch(stage: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
    """Extract a level-1 branch question from a stage. Handles both legacy
    plain-string shape and pv2.0 nested {question, branches} shape.

    Returns `{"question": str, "nested": dict | None}` or None.
    """
    branches = (stage or {}).get("branches") or {}
    if key not in branches:
        return None
    value = branches[key]
    if isinstance(value, str):
        return {"question": value, "nested": None}
    return {"question": value["question"], "nested": value}


def get_level2_branch(nested: Optional[Dict[str, Any]], key: str) -> Optional[str]:
    """Extract a level-2 branch question after a level-1 branch fired and the
    candidate's answer to it was re-classified. Returns None when the level-1
    was a plain string (legacy depth<=1) or no level-2 entry exists.
    """
    if not nested:
        return None
    value = (nested.get("branches") or {}).get(key)
    return value if isinstance(value, str) else None


# Aliases (snake_case variants other porters may reach for).
get_level_1_branch = get_level1_branch
get_level_2_branch = get_level2_branch
