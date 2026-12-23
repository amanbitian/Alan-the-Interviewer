"""Port of server/services/alan/brain/types/domainScore.ts.

M5 domain scorer output (Carlos Filho rubric) + the deterministic decision
rule that overrides it.

The domain scorer answers a different question from the general M5: not "is
this résumé authentic" but "can this person actually use this application".
Four rated dimensions, three must-have signals, three auto-disqualifiers, and
a pass/fail — none of which map onto the fraud verdict, so this gets its own
schema rather than being forced through `M5Output`.

Wire format is camelCase: the prompt emits snake_case, and
`snake_to_camel_deep` runs over the payload before validation (same as every
other brain response).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, TypedDict

from pydantic import StrictBool, StrictStr

from buddy.config import get_properties
from buddy.services.buddy.brain.domain_interview import DOMAIN_DIMENSIONS
from buddy.services.buddy.brain.types._zod import ZodModel, parse, safe_parse  # noqa: F401

DomainRating = Literal["Strong", "Acceptable", "Weak"]
DomainRatingSchema = DomainRating

# Rating → the SC-3.0 reviewer label the dimension cards already render.
#
# `Acceptable` maps to UNCERTAIN rather than PASS deliberately: in the Carlos
# rubric Acceptable clears the floor but does not on its own carry a hire —
# a candidate Acceptable on all four dimensions fails. Amber is the honest
# colour for that.
RATING_TO_LABEL: Dict[str, str] = {
    "Strong": "PASS",
    "Acceptable": "UNCERTAIN",
    "Weak": "CONCERNING",
}


class DimensionRating(ZodModel):
    ZOD_NOT_NULL = frozenset({"reasoning"})

    rating: DomainRating
    reasoning: StrictStr = ""


# Every field the prompt documents is defaulted. A domain session that fails
# validation has no fallback path — there is no scaffold for a score — so the
# schema absorbs an omitted optional field rather than throwing the whole
# session to FAILED over a missing `explanation` string.
class DomainAutoDisqualifiers(ZodModel):
    ZOD_NOT_NULL = frozenset(
        {
            "underFiveYearsExperience",
            "neverUsedDomainApplication",
            "backgroundUnrelatedToDomain",
            "anyTriggered",
            "explanation",
        }
    )

    underFiveYearsExperience: StrictBool = False
    neverUsedDomainApplication: StrictBool = False
    backgroundUnrelatedToDomain: StrictBool = False
    anyTriggered: StrictBool = False
    explanation: StrictStr = ""


class DomainMustHaveSignals(ZodModel):
    ZOD_NOT_NULL = frozenset(
        {
            "backgroundRelatedToDomain",
            "handsOnFamiliarityWithApplication",
            "describedCompleteWorkflowFromExperience",
            "allPresent",
            "explanation",
        }
    )

    backgroundRelatedToDomain: StrictBool = False
    handsOnFamiliarityWithApplication: StrictBool = False
    describedCompleteWorkflowFromExperience: StrictBool = False
    allPresent: StrictBool = False
    explanation: StrictStr = ""


class DomainDimensions(ZodModel):
    applicationProficiency: DimensionRating
    workflowExecution: DimensionRating
    systematicDecomposition: DimensionRating
    outputAndVerification: DimensionRating


class DomainQuote(ZodModel):
    ZOD_NOT_NULL = frozenset({"stage", "quote"})

    stage: StrictStr = ""
    quote: StrictStr = ""


class M5DomainOutput(ZodModel):
    ZOD_NOT_NULL = frozenset(
        {
            "decisionReason",
            "decisionRationale",
            "topStrengths",
            "topConcerns",
            "notableTranscriptQuotes",
        }
    )

    autoDisqualifiers: DomainAutoDisqualifiers
    mustHaveSignals: DomainMustHaveSignals
    dimensions: DomainDimensions
    decision: Literal["pass", "fail"]
    decisionReason: StrictStr = ""
    decisionRationale: StrictStr = ""
    topStrengths: List[StrictStr] = []
    topConcerns: List[StrictStr] = []
    notableTranscriptQuotes: List[DomainQuote] = []


DomainAutoDisqualifiersSchema = DomainAutoDisqualifiers
DomainMustHaveSignalsSchema = DomainMustHaveSignals
DomainDimensionsSchema = DomainDimensions
DomainQuoteSchema = DomainQuote
M5DomainOutputSchema = M5DomainOutput

# ───────────────────────────────────────────────────────────────────────────
# Deterministic decision
# ───────────────────────────────────────────────────────────────────────────


class DomainDecisionResult(TypedDict, total=False):
    decision: Literal["pass", "fail"]
    # Machine-readable reason, matching the prompt's documented strings.
    reason: str
    # Mechanical adjustments applied on top of the model's own answer.
    appliedRules: List[Dict[str, str]]


class DomainEvidenceCounters(TypedDict, total=False):
    """Mechanical inputs the pipeline derives from the turn evaluations."""

    # `insufficient` classifications on the policy's core stages.
    insufficientOnCoreStages: int
    # practical_workflow PRIMARY turn classified `workflowFragmented`.
    workflowFragmentedOnPrimary: bool
    # Any practical_workflow FOLLOW-UP classified `workflowFragmented`.
    workflowFragmentedOnAnyFollowup: bool
    # What the session established about the job's tools (M1 v5.1 / M4 v2.0
    # tool ruleout). Absent on sessions that predate the tool-ruleout change
    # and on plans with no `toolSlots`, in which case the coverage rule below
    # is a no-op. (A `ToolCoverageSummary` dict.)
    toolCoverage: Dict[str, Any]


def recompute_domain_decision(
    output: Dict[str, Any],
    policy: Dict[str, Any],
    counters: Dict[str, Any],
) -> Dict[str, Any]:
    """Re-derive the verdict from the rated dimensions, must-have signals and
    auto-disqualifiers, applying the policy's mechanical rules first.

    Two things happen here that the LLM is not trusted with:

      1. the two policy-driven forcing rules, which are pure counting over the
         M4 classifications we already have on disk (how many `insufficient`s on
         the core stages; whether practical_workflow fragmented on both its
         primary and a follow-up). Asking a model to count reliably across a
         30-turn transcript is the part it is worst at, and it is the part that
         decides a hire;
      2. the six-step decision ladder itself, so `decision` is reproducible and
         testable in CI — the same reason the general pipeline recomputes its
         verdict in CounterRules instead of taking M5's word for it.

    The model's own `decision` is kept in the report for drift comparison.

    NOTE: like the TS, this writes the adjusted `autoDisqualifiers` /
    `mustHaveSignals` back onto `output` (mutates the passed dict).
    """
    applied_rules: List[Dict[str, str]] = []

    # ── policy switches: a disabled auto-DQ can never fire, whatever M5 said.
    dq = dict(output["autoDisqualifiers"])
    dq_policy = policy["auto_disqualifiers"]
    if not dq_policy["under_five_years_experience"]["enabled"] and dq.get("underFiveYearsExperience"):
        dq["underFiveYearsExperience"] = False
        applied_rules.append(
            {
                "rule": "policy.under_five_years_experience.disabled",
                "effect": "cleared the experience auto-disqualifier (disabled for this challenge)",
            }
        )
    if not dq_policy["never_used_domain_application"]["enabled"] and dq.get("neverUsedDomainApplication"):
        dq["neverUsedDomainApplication"] = False
        applied_rules.append(
            {
                "rule": "policy.never_used_domain_application.disabled",
                "effect": "cleared the never-used auto-disqualifier (disabled for this challenge)",
            }
        )
    if not dq_policy["background_unrelated_to_domain"]["enabled"] and dq.get("backgroundUnrelatedToDomain"):
        dq["backgroundUnrelatedToDomain"] = False
        applied_rules.append(
            {
                "rule": "policy.background_unrelated_to_domain.disabled",
                "effect": "cleared the background auto-disqualifier (disabled for this challenge)",
            }
        )

    triggered = [
        name
        for name in [
            "under_five_years_experience" if dq.get("underFiveYearsExperience") else None,
            "never_used_domain_application" if dq.get("neverUsedDomainApplication") else None,
            "background_unrelated_to_domain" if dq.get("backgroundUnrelatedToDomain") else None,
        ]
        if name is not None
    ]
    dq["anyTriggered"] = len(triggered) > 0

    # ── mechanical must-have forcing rules.
    mh = dict(output["mustHaveSignals"])
    hands_on_policy = policy["must_have_signals"]["hands_on_familiarity_with_application"]
    insufficient_on_core = counters.get("insufficientOnCoreStages", 0)
    insufficient_threshold = hands_on_policy["force_false_if_insufficient_count_gte"]
    # Local addition (improved mode): the counting rules read the live 8B
    # model's per-turn labels; the scorer read the whole transcript. When the
    # scorer itself rated the matching dimension Strong, a count from noisy
    # per-turn labels no longer overrides it — the conflict is recorded instead.
    improved = get_properties().improved
    dims = output.get("dimensions") or {}

    def _scorer_strong(dim: str) -> bool:
        return improved and (dims.get(dim) or {}).get("rating") == "Strong"

    if (
        mh.get("handsOnFamiliarityWithApplication")
        and insufficient_on_core >= insufficient_threshold
        and _scorer_strong("applicationProficiency")
    ):
        applied_rules.append(
            {
                "rule": "policy.hands_on_familiarity.insufficient_count.overridden_by_scorer",
                "effect": (
                    f"{insufficient_on_core} core stages had 'insufficient' live labels (threshold "
                    f"{insufficient_threshold}), but the scorer rated application proficiency Strong; not forced false"
                ),
            }
        )
    elif (
        mh.get("handsOnFamiliarityWithApplication")
        and insufficient_on_core >= insufficient_threshold
    ):
        mh["handsOnFamiliarityWithApplication"] = False
        applied_rules.append(
            {
                "rule": "policy.hands_on_familiarity.insufficient_count",
                "effect": (
                    "forced hands_on_familiarity_with_application false — "
                    f"{insufficient_on_core} 'insufficient' classifications on core "
                    f"stages (threshold {insufficient_threshold})"
                ),
            }
        )
    # Tool ruleout guard. Once a candidate rules the job's tool out, the
    # interview reroutes its remaining questions to the tool they DO use — which
    # is the point of the fix, but it also means the back half of the transcript
    # is full of confident, artifact-rich answers about a tool the job does not
    # ask for. M5 reads that transcript and has no way to know the reroute
    # happened, so it can set hands_on_familiarity_with_application true for
    # someone with zero hours in the actual application.
    #
    # The ruling is explicit that the JOB stays the thing being evaluated: a
    # candidate with no Superset experience should still fail when the job
    # needs Superset. So when every job tool the plan named was ruled out, the
    # must-have is false as a matter of fact, not of judgement.
    #
    # Deliberately requires ALL of them: on a two-tool job, ruling out one tool
    # while demonstrating real hands-on with the other is a partial gap for the
    # dimensions to grade, not an automatic fail.
    coverage = counters.get("toolCoverage")
    if mh.get("handsOnFamiliarityWithApplication") and coverage and coverage.get("allJobToolsRuledOut"):
        mh["handsOnFamiliarityWithApplication"] = False
        applied_rules.append(
            {
                "rule": "toolRuleout.all_job_tools_ruled_out",
                "effect": (
                    "forced hands_on_familiarity_with_application false — the candidate "
                    f"ruled out every tool the plan named ({', '.join(coverage.get('ruledOutTools') or [])}); "
                    "the interview continued on their own tools"
                ),
            }
        )

    workflow_policy = policy["must_have_signals"]["described_complete_workflow_from_experience"]
    fragmented = (
        mh.get("describedCompleteWorkflowFromExperience")
        and workflow_policy["force_false_if_workflow_fragmented_on_primary_and_any_fu"]
        and counters.get("workflowFragmentedOnPrimary")
        and counters.get("workflowFragmentedOnAnyFollowup")
    )
    if fragmented and (_scorer_strong("workflowExecution") or (improved and counters.get("workflowEventuallyComplete"))):
        applied_rules.append(
            {
                "rule": "policy.complete_workflow.fragmented.overridden",
                "effect": (
                    "practical_workflow had fragmented answers, but the stage later got a complete answer or the "
                    "scorer rated workflow execution Strong; not forced false"
                ),
            }
        )
    elif fragmented:
        mh["describedCompleteWorkflowFromExperience"] = False
        applied_rules.append(
            {
                "rule": "policy.complete_workflow.fragmented_primary_and_followup",
                "effect": (
                    "forced described_complete_workflow_from_experience false — the "
                    "practical_workflow primary and at least one of its follow-ups both "
                    "classified workflowFragmented"
                ),
            }
        )
    mh["allPresent"] = bool(
        mh.get("backgroundRelatedToDomain")
        and mh.get("handsOnFamiliarityWithApplication")
        and mh.get("describedCompleteWorkflowFromExperience")
    )

    # Write the adjusted values back so the persisted report and the decision
    # can never disagree about what the signals were.
    output["autoDisqualifiers"] = dq
    output["mustHaveSignals"] = mh

    # ── the six-step ladder, in order.
    if dq["anyTriggered"]:
        return {
            "decision": "fail",
            "reason": f"auto_disqualifier triggered — {', '.join(triggered)}",
            "appliedRules": applied_rules,
        }
    if not mh.get("handsOnFamiliarityWithApplication"):
        if coverage and coverage.get("allJobToolsRuledOut"):
            reason = (
                "missing must-have — hands_on_familiarity_with_application (candidate "
                f"ruled out every tool the job named: {', '.join(coverage.get('ruledOutTools') or [])})"
            )
        elif not get_properties().improved:
            reason = (
                "missing must-have — hands_on_familiarity_with_application (no named "
                "application-specific artifacts in transcript)"
            )
        elif insufficient_on_core >= insufficient_threshold:
            reason = (
                "missing must-have — hands_on_familiarity_with_application "
                f"({insufficient_on_core} core stages rated insufficient; threshold {insufficient_threshold})"
            )
        else:
            reason = (
                "missing must-have — hands_on_familiarity_with_application "
                "(insufficient evidence of hands-on use of the required tools)"
            )
        return {"decision": "fail", "reason": reason, "appliedRules": applied_rules}
    if not mh.get("describedCompleteWorkflowFromExperience"):
        return {
            "decision": "fail",
            "reason": (
                "missing must-have — described_complete_workflow_from_experience "
                "(workflow was fragmented on the practical_workflow stage)"
            ),
            "appliedRules": applied_rules,
        }
    weak = next(
        (dim for dim in DOMAIN_DIMENSIONS if output["dimensions"][dim]["rating"] == "Weak"),
        None,
    )
    if weak:
        return {
            "decision": "fail",
            "reason": f"below threshold — {snake_case(weak)} rated Weak",
            "appliedRules": applied_rules,
        }
    dim1 = output["dimensions"]["applicationProficiency"]["rating"]
    dim2 = output["dimensions"]["workflowExecution"]["rating"]
    if dim1 == "Acceptable" and dim2 == "Acceptable":
        return {
            "decision": "fail",
            "reason": "below threshold — need Strong on application_proficiency or workflow_execution",
            "appliedRules": applied_rules,
        }
    return {
        "decision": "pass",
        "reason": "passes threshold with Strong on "
        + ("application_proficiency" if dim1 == "Strong" else "workflow_execution"),
        "appliedRules": applied_rules,
    }


class DomainClaimClassification(TypedDict, total=False):
    """The subset of an M4 verdict `count_evidence` needs."""

    stageId: str
    classification: str
    isPrimary: bool


def count_evidence(assessments: List[Dict[str, Any]], policy: Dict[str, Any]) -> Dict[str, Any]:
    """Count the two mechanical must-have inputs off the M4 verdicts. Pure
    arithmetic over rows already on disk — see `recompute_domain_decision` for
    why this is not left to the model.
    """
    core_stages = policy["must_have_signals"]["hands_on_familiarity_with_application"][
        "insufficient_count_stages"
    ]
    insufficient_on_core_stages = 0
    workflow_fragmented_on_primary = False
    workflow_fragmented_on_any_followup = False
    if get_properties().improved:
        # Local addition: count STAGES, as the rule's own wording says, not
        # turns. A stage counts when it was rated insufficient and never got a
        # specific answer; a strong candidate probed three times on one stage
        # (three `insufficient` follow-ups, then a specific answer) used to trip
        # the threshold on that one stage alone.
        by_stage: Dict[str, set] = {}
        for a in assessments:
            if a.get("stageId") in core_stages:
                by_stage.setdefault(a["stageId"], set()).add(a.get("classification"))
        insufficient_on_core_stages = sum(
            1 for labels in by_stage.values() if "insufficient" in labels and "specific" not in labels
        )
        assessments_for_turns: List[Dict[str, Any]] = []
    else:
        assessments_for_turns = assessments
    for a in assessments_for_turns:
        if a.get("classification") == "insufficient" and a.get("stageId") in core_stages:
            insufficient_on_core_stages += 1
    for a in assessments:
        if a.get("stageId") == "practical_workflow" and a.get("classification") == "workflowFragmented":
            if a.get("isPrimary"):
                workflow_fragmented_on_primary = True
            else:
                workflow_fragmented_on_any_followup = True
    counts: Dict[str, Any] = {
        "insufficientOnCoreStages": insufficient_on_core_stages,
        "workflowFragmentedOnPrimary": workflow_fragmented_on_primary,
        "workflowFragmentedOnAnyFollowup": workflow_fragmented_on_any_followup,
    }
    if get_properties().improved:
        # Local addition: the practical_workflow stage did get a specific answer.
        counts["workflowEventuallyComplete"] = any(
            a.get("stageId") == "practical_workflow" and a.get("classification") == "specific" for a in assessments
        )
    return counts


_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")


def snake_case(dimension: Optional[str]) -> str:
    """camelCase dimension key → the snake_case name the prompt's strings use."""
    return _CAMEL_BOUNDARY_RE.sub(r"\1_\2", dimension or "").lower()
