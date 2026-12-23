"""Port of server/services/alan/brain/scoring/FraudStackRules.ts.

M5 v4 fraud-stack verdict rules — the deterministic half of what the brain
team's M5 v2.9 prompt describes as R13 (deep-media escalation) and R14
(Location v2), applied in CODE rather than trusted to the summariser.

Why code: the brain's backtest reports every verdict divergence from prod
tracing to exactly these two rules (QC_REPORT.md, "92.6% match, all
divergence R13 or R14, zero unexpected flips"). That is a statement about
two rules, and a rule is reproducible from the stored inputs only when
code applies it — the same reason the tiered verdict is `m5_tiered_rules`
and not the summariser's `overview.result`. The scorecard is then told the
verdict (its input `finalVerdict` already carries these rules) and
`snap_scorecard_to_verdict` corrects it if it disagrees.

  R13  tier4.overallVerdict == FRAUD   → FAKE / fraudOpsReview.
       SUSPICIOUS (a pipeline errored) never escalates — the Nov-10
       reversal; it falls through to the Tier 1-3 verdict.
       INCOMPLETE is not overridden: the tiered severity order has
       INCOMPLETE (4) above FAKE (3) — "no verdict call on an incomplete
       session" (brain team, Oct 20) — and the v2.9 prompt has no
       INCOMPLETE result at all. Flagged to the brain team as open.
  R14  locationV2.problem != null      → UNCERTAIN floor on a REAL.
       Never FAKE from location alone; never lowers a FAKE.

Location v2 "instead of the legacy resume-vs-phone country mismatch rule"
(R14's words) is honoured upstream of these two, inside the tiered flow:
`location_v2_aggregate_override` replaces the LL1 input and
`location_v2_tier_override` replaces a location-only Tier 2 UNCERTAIN. That
is what lets a Location-v2-CLEAN session that the legacy rule held at
UNCERTAIN return to REAL (the 31 "R14 location-clean downgrades" in the
brain's 500-session backtest).

All inputs and results are plain dicts with the TS keys (PORTING.md rule 5).
"""
from __future__ import annotations

from typing import Any, Optional, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import (
    JS_UNDEFINED,
    js_number_str,
    js_string,
    js_truthy,
)
from buddy.services.buddy.brain.scoring.m5_tiered_rules import AggregateLocationOverride
from buddy.services.buddy.brain.types.fraud_stack import TIER4_FRAUD_VERDICTS
from buddy.services.buddy.brain.types.score import VERDICT_TO_ROUTING

FRAUD_STACK_RULE_IDS: dict[str, str] = {
    "tier4FraudEscalation": "fraudStack.tier4FraudEscalation",
    "tier4FraudOutrankedByIncomplete": "fraudStack.tier4FraudOutrankedByIncomplete",
    "locationV2UncertainFloor": "fraudStack.locationV2UncertainFloor",
    "locationV2SupersedesTier2": "fraudStack.locationV2SupersedesTier2Location",
    "locationV2SupersedesLL1": "fraudStack.locationV2SupersedesLL1",
    "locationV2Unavailable": "fraudStack.locationV2Unavailable",
    "tier4Unavailable": "fraudStack.tier4Unavailable",
    "scorecardSkipped": "fraudStack.scorecardSkipped",
    "scorecardFailed": "fraudStack.scorecardFailed",
    "scorecardVerdictSnapped": "fraudStack.scorecardVerdictSnapped",
    # The deterministic INCOMPLETE card written without any LLM / media call.
    "incompleteScorecard": "fraudStack.incompleteScorecard",
    # Curtain v2 HEAVILY_DARK / HEAVILY_BLURRED surfaced as info-level notes.
    "curtainSoftNote": "fraudStack.curtainSoftNote",
    # Scorecard prose projected onto the report's dimension rows + reason.
    "scorecardProjected": "fraudStack.scorecardProjectedToReport",
    # Tier 1 / Tier 2 INCOMPLETE: Tier 4, Location v2 and the LLM summariser skipped.
    "incompleteShortCircuit": "fraudStack.incompleteShortCircuit",
}

#: Pipeline → the name reviewers see. The v2.9 prompt's own mapping
#: ("reviewers never see 'Tier 4' / 'pipeline X'").
TIER4_BUSINESS_NAMES: dict[str, str] = {
    "identity": "Face verification",
    "curtain": "Background analysis",
    "video": "Screen recording analysis",
    "audio": "Voice analysis",
}


def _prop(obj: Any, key: str) -> Any:
    """`obj.key` on a value the TS dereferences without a guard: `null` /
    `undefined` throw (as V8 does), a missing property is `undefined`."""
    if obj is None or obj is JS_UNDEFINED:
        raise TypeError(f"Cannot read properties of {js_string(obj)} (reading '{key}')")
    if isinstance(obj, dict):
        return obj.get(key, JS_UNDEFINED)
    return JS_UNDEFINED


def _is_js_number(v: Any) -> bool:
    """`typeof v === 'number'` (a bool is not a number in JS)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def tier4_fraud_pipelines(block: dict[str, Any]) -> list[str]:
    """The pipelines whose compact verdict is a fraud verdict, in registry order."""
    pipelines = _prop(block, "pipelines")
    names: list[str] = []
    for name in TIER4_BUSINESS_NAMES:
        p = _prop(pipelines, name)
        # `block.pipelines[name]?.verdict ?? ''`
        verdict = "" if p is None or p is JS_UNDEFINED else _prop(p, "verdict")
        if isinstance(verdict, str) and verdict in TIER4_FRAUD_VERDICTS:
            names.append(name)
    return names


def tier4_escalation_bullets(block: dict[str, Any]) -> list[str]:
    """One reviewer-facing sentence per firing pipeline, in business language,
    grounded in the pipeline's own evidence. Becomes the leading
    `finalVerdictReasonBullets` entry (and so the session row's "Reason").
    """
    bullets: list[str] = []
    for name in tier4_fraud_pipelines(block):
        p = block["pipelines"][name]
        label = TIER4_BUSINESS_NAMES[name]
        frames_flagged = p.get("framesFlagged")
        frames_total = p.get("framesTotal")
        frames = (
            f" ({js_number_str(frames_flagged)} of {js_number_str(frames_total)} frames flagged)"
            if _is_js_number(frames_flagged) and _is_js_number(frames_total)
            else ""
        )
        if name == "identity":
            gpt_reasoning = p.get("gptReasoning")
            bullets.append(
                f"{label}: the face on camera does not match the profile picture"
                + (f" — {js_string(gpt_reasoning)}" if js_truthy(gpt_reasoning) else "")
                + "."
            )
        elif name == "curtain":
            bullets.append(
                f"{label}: industrial curtain / BPO backdrop detected in the webcam snapshots{frames}."
            )
        elif name == "video":
            bullets.append(
                f"{label}: an AI chat tool was in active use on screen during the first two minutes{frames}."
            )
        elif name == "audio":
            bullets.append(f"{label}: signs of AI-synthesised speech detected.")
        else:  # pragma: no cover — the registry has exactly the four names above
            bullets.append(f"{label}: fraud signal ({js_string(p.get('verdict', JS_UNDEFINED))}).")
    return bullets


class FraudStackAppliedRule(TypedDict):
    """One `counterRulesApplied` entry. Declared here rather than as the zod
    `AppliedRule` because the TS file compiles under `strict: false`, where a
    zod-inferred object type reads as all-optional."""

    rule: str
    effect: str


class FraudStackVerdictDecision(TypedDict):
    verdict: str
    routing: str
    #: Audit entries for every rule that fired (or was explicitly outranked).
    appliedRules: list[FraudStackAppliedRule]
    #: Reviewer-facing bullets to PREPEND to `finalVerdictReasonBullets`.
    reasonBullets: list[str]


def apply_fraud_stack_verdict_rules(args: dict[str, Any]) -> FraudStackVerdictDecision:
    """R13 then R14 over an already-decided tiered verdict. Only ever raises the
    severity, and never past what the tiered order allows (INCOMPLETE stays).

    `args`: `{"verdict": FinalVerdictLabel, "tier4": Tier4Block | None,
    "locationV2": LocationV2Block | None}`.
    """
    verdict: Any = args.get("verdict", JS_UNDEFINED)
    tier4 = args.get("tier4")
    location_v2 = args.get("locationV2")
    applied_rules: list[FraudStackAppliedRule] = []
    reason_bullets: list[str] = []

    # ── R13 — deep media FRAUD → FAKE ───────────────────────────────────────
    if isinstance(tier4, dict) and tier4.get("overallVerdict") == "FRAUD":
        names = tier4_fraud_pipelines(tier4)
        overall_reason = js_string(tier4.get("overallReason", JS_UNDEFINED))
        if verdict == "INCOMPLETE":
            applied_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["tier4FraudOutrankedByIncomplete"],
                    "effect": (
                        f"media checks flagged fraud ({', '.join(names)}) but INCOMPLETE "
                        "outranks FAKE in the tiered severity order; verdict kept INCOMPLETE"
                    ),
                }
            )
        elif verdict != "FAKE":
            applied_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["tier4FraudEscalation"],
                    "effect": f"{js_string(verdict)} → FAKE: Tier 4 overall FRAUD ({overall_reason})",
                }
            )
            verdict = "FAKE"
            reason_bullets.extend(tier4_escalation_bullets(tier4))
        else:
            applied_rules.append(
                {
                    "rule": FRAUD_STACK_RULE_IDS["tier4FraudEscalation"],
                    "effect": f"already FAKE; Tier 4 overall FRAUD ({overall_reason}) corroborates",
                }
            )
            reason_bullets.extend(tier4_escalation_bullets(tier4))

    # ── R14 — a location problem alone floors REAL at UNCERTAIN ────────────
    if isinstance(location_v2, dict) and js_truthy(location_v2.get("problem")) and verdict == "REAL":
        applied_rules.append(
            {
                "rule": FRAUD_STACK_RULE_IDS["locationV2UncertainFloor"],
                "effect": f"REAL → UNCERTAIN: Location v2 {js_string(location_v2.get('problem'))}",
            }
        )
        verdict = "UNCERTAIN"
        # A missing narrative is pushed as `undefined` in the TS, which
        # serialises as null inside an array — None here.
        reason_bullets.append(location_v2.get("narrative"))  # type: ignore[arg-type]

    return {
        "verdict": verdict,
        # `VERDICT_TO_ROUTING[verdict]` — `undefined` (key dropped on the wire)
        # for a verdict outside the four FinalVerdictLabel values.
        "routing": VERDICT_TO_ROUTING.get(verdict, JS_UNDEFINED) if isinstance(verdict, str) else JS_UNDEFINED,
        "appliedRules": applied_rules,
        "reasonBullets": reason_bullets,
    }


# ───────────────────────────────────────────────────────────────────────────
# Location v2 supersedes the legacy location judgement (upstream of R14)
# ───────────────────────────────────────────────────────────────────────────


def tier2_is_location_only(out: dict[str, Any]) -> bool:
    """Tier 2's decision order can only reach UNCERTAIN through its two location
    branches ("signals disagree but no explicit denial" / "candidate did not
    state a location"); quit language is FAKE or INCOMPLETE, and a cut-off is
    INCOMPLETE. So a Tier 2 UNCERTAIN without explicit abandonment IS a
    location-only finding — the one Location v2 replaces.

    `out`: the `M5LightweightOutput` dict (reads `verdict`, `explicitAbandonment`).
    """
    return out.get("verdict") == "UNCERTAIN" and not js_truthy(out.get("explicitAbandonment"))


class LocationV2TierOverride(TypedDict):
    verdict: str  # 'UNCERTAIN' | 'CLEAN'
    rule: str
    trigger: str


def location_v2_tier_override(block: dict[str, Any]) -> LocationV2TierOverride:
    """What a location-only Tier 2 becomes once Location v2 has spoken."""
    problem = _prop(block, "problem")
    narrative = js_string(_prop(block, "narrative"))
    if js_truthy(problem):
        return {
            "verdict": "UNCERTAIN",
            "rule": problem,
            "trigger": f"Location v2 {js_string(problem)}: {narrative}",
        }
    return {
        "verdict": "CLEAN",
        "rule": "LOCATION_V2_CLEAN",
        "trigger": f"Location v2 clean: {narrative}",
    }


def location_v2_aggregate_override(block: dict[str, Any]) -> AggregateLocationOverride:
    """The LL1 input for `m5_tiered_rules.aggregate` once Location v2 has spoken."""
    problem = _prop(block, "problem")
    narrative = js_string(_prop(block, "narrative"))
    if js_truthy(problem):
        if not isinstance(problem, str):
            raise TypeError("block.problem.toLowerCase is not a function")
        trigger = f"location_v2_{problem.lower()}: {narrative}"
    else:
        trigger = f"location_v2_clean: {narrative}"
    return {
        # `block.problem != null` — so an empty-string problem is a mismatch
        # with the "clean" trigger, exactly as in the TS.
        "mismatch": problem is not None and problem is not JS_UNDEFINED,
        "trigger": trigger,
    }


# ───────────────────────────────────────────────────────────────────────────
# Scorecard ↔ verdict
# ───────────────────────────────────────────────────────────────────────────


class ScorecardVerdictFields(TypedDict):
    result: str  # 'REAL' | 'UNCERTAIN' | 'FAKE'
    recommended_action: str  # 'proceed_to_next_stage' | 'recruiter_review' | 'fraud_ops_review'
    fraud_severity: str  # 'none' | 'medium' | 'high'


def scorecard_fields_for_verdict(verdict: Any) -> Optional[ScorecardVerdictFields]:
    """The v2.9 `overview` triple for a verdict. The scorecard has no INCOMPLETE
    vocabulary (result is REAL | UNCERTAIN | FAKE), which is why the pipeline
    does not write a scorecard for an INCOMPLETE session.
    """
    if not isinstance(verdict, str):
        return None
    if verdict == "REAL":
        return {
            "result": "REAL",
            "recommended_action": "proceed_to_next_stage",
            "fraud_severity": "none",
        }
    if verdict == "UNCERTAIN":
        return {
            "result": "UNCERTAIN",
            "recommended_action": "recruiter_review",
            "fraud_severity": "medium",
        }
    if verdict == "FAKE":
        return {
            "result": "FAKE",
            "recommended_action": "fraud_ops_review",
            "fraud_severity": "high",
        }
    return None


def _strict_ne(value: Any, expected: str) -> bool:
    """`value !== expected` for a string `expected`."""
    return not (isinstance(value, str) and value == expected)


def _verdict_object(scorecard: dict[str, Any], key: str) -> Optional[dict[str, Any]]:
    """`scorecard[key]` where the TS then tests it for truthiness and writes a
    property on it. The schema pins both such blocks to object-or-absent; a
    truthy non-object would be a strict-mode TypeError in the TS (or, for an
    array, a write JSON never shows), so it is rejected here."""
    value = scorecard.get(key)
    if value is None or isinstance(value, dict):
        return value
    if not js_truthy(value):
        return None
    raise TypeError(f"scorecard.{key} is not an object")


def snap_scorecard_to_verdict(scorecard: dict[str, Any], verdict: Any) -> list[str]:
    """Make the scorecard's verdict-bearing fields agree with the deterministic
    verdict. Mutates in place; returns the dotted paths it had to change (so
    the caller can log a disagreement — a model that argues with the locked
    verdict is a prompt-health signal, not something to persist). Mirrors the
    brain team's own `summariser._backfill_signal_echoes` snap-fixing.
    """
    fields = scorecard_fields_for_verdict(verdict)
    if not fields:
        return []
    changed: list[str] = []
    overview = scorecard.get("overview")
    if not isinstance(overview, dict):
        raise TypeError("scorecard.overview is not an object")
    for key in ("result", "recommended_action", "fraud_severity"):
        if _strict_ne(overview.get(key, JS_UNDEFINED), fields[key]):  # type: ignore[literal-required]
            overview[key] = fields[key]  # type: ignore[literal-required]
            changed.append(f"overview.{key}")
    top_cards = scorecard.get("top_cards")
    fraud = _verdict_object(top_cards, "fraud_assessment") if isinstance(top_cards, dict) else None
    # `{}` is truthy in JS: an empty fraud_assessment still gets its label.
    if fraud is not None and _strict_ne(fraud.get("severity_label", JS_UNDEFINED), fields["result"]):
        fraud["severity_label"] = fields["result"]
        changed.append("top_cards.fraud_assessment.severity_label")
    resume = _verdict_object(scorecard, "resume_authenticity")
    if resume is not None and _strict_ne(resume.get("fraud_verdict", JS_UNDEFINED), fields["result"]):
        resume["fraud_verdict"] = fields["result"]
        changed.append("resume_authenticity.fraud_verdict")
    if verdict == "REAL" and js_truthy(overview.get("headline_reason")):
        # R8a: headline_reason is '' for REAL — a leftover headline on a REAL
        # session reads as a flag to the reviewer.
        overview["headline_reason"] = ""
        changed.append("overview.headline_reason")
    return changed


__all__ = [
    "FRAUD_STACK_RULE_IDS",
    "TIER4_BUSINESS_NAMES",
    "tier4_fraud_pipelines",
    "tier4_escalation_bullets",
    "FraudStackAppliedRule",
    "FraudStackVerdictDecision",
    "apply_fraud_stack_verdict_rules",
    "tier2_is_location_only",
    "LocationV2TierOverride",
    "location_v2_tier_override",
    "location_v2_aggregate_override",
    "ScorecardVerdictFields",
    "scorecard_fields_for_verdict",
    "snap_scorecard_to_verdict",
]
