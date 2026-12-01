"""Port of server/services/alan/brain/EvalConfig.ts.

Brain eval config — single source of truth for interview thresholds,
follow-up budgets, counter-rule trigger thresholds, and routing priority.

Mirrors the Python brain's eval_config.py at port time. Values that move
with PROMPT_VERSION / SCORER_PROMPT_VERSION are documented inline.

Used by:
  - BrainOrchestrator (turn / follow-up limits, skip-verified)
  - Scorer + CounterRules (routing overrides)
  - ResponseEvaluator (classification thresholds — informational only;
    classification is LLM-driven, thresholds are read by reviewer UI for
    surfacing borderline calls)

`EVAL_CONFIG` is a plain dict with the TS keys (rule 5). Treat it as read-only
(the TS object is `as const`).
"""
from __future__ import annotations

from typing import Any, Dict, Tuple, TypedDict, TypeVar


class InterviewLimits(TypedDict, total=False):
    # Max substantive interviewer turns (legacy / pv1.x). PRD §6 default 18;
    # brain BC-002 tightens to 12 to hit the 15-20 min product requirement.
    # Used when feature_flags.deep_followup_enabled is false.
    max_total_turns: int
    # Per-stage follow-up cap, legacy (PRD §6 default 2; brain BC-002 → 1).
    max_followups_per_claim: int
    # Across the entire session, legacy (PRD §6 default 8; brain BC-002 → 4).
    max_global_followups: int
    # Deep-mode (pv2.0) turn cap. Consulted when feature_flags.deep_followup_enabled
    # is true. Defaults target 15-20 minutes at ~1 min/turn.
    max_total_turns_deep: int
    # Deep-mode per-stage follow-up cap — the depth=4 deep-probe stage uses this.
    max_followups_per_claim_deep: int
    # Deep-mode session-wide follow-up cap.
    max_global_followups_deep: int
    # Turn cap used by the stage drop-out check for M1 v10 plans only
    # (`plan.promptShape === 'v10'`). Measured against `max_total_turns_deep`
    # (17, sized for the pv2.x 4-8 stage plan) every `skippable` stage past
    # roughly position 10 would be dropped before it is ever asked, silently
    # truncating the interview the prompt asked for.
    #
    # Sized from the brain team's confirmed target (Aug 2026): "we want to go
    # with 20-25 questions around and if it takes 30 minutes that's fine" — so
    # the drop-out must not fire on a plan that runs to its designed length.
    # Worst case is 12 primaries + `max_global_followups_deep` (11) + opening +
    # candidate addendum = 25 asked turns, and `shouldSkipStage` reserves a
    # further 2-turn buffer for dynamic follow-ups on top of that.
    #
    # This is a drop-out threshold, not a length cap: the interview cannot run
    # past `max_global_followups_deep` follow-ups regardless of this number.
    max_total_turns_v10: int
    # Turn cap for the drop-out check on domain-expertise plans
    # (`plan.promptShape === 'domain'`). The domain script is 17 fixed stages
    # with a hard 12-follow-up budget allocated at plan-generation time, so the
    # designed worst case is 29 asked turns. Measured against
    # `max_total_turns_v10` (30) the gate would start dropping skippable stages
    # on a plan that is already inside its own budget, and against
    # `max_total_turns_deep` (17) it would drop all five of them. 32 clears the
    # designed length plus the 2-turn buffer `shouldSkipStage` reserves.
    max_total_turns_domain: int
    # Session-wide follow-up cap for domain plans. The M1 domain prompt's own
    # budget rule is "total FU budget across all substantive stages ≤ 12", so
    # the runtime ceiling has to match it or the last planned probe is cut.
    max_global_followups_domain: int


class FeatureFlags(TypedDict, total=False):
    # pv2.0 deep-follow-up redesign. True selects PLAN_SYSTEM_PROMPT_V2 + the
    # deep-mode orchestrator state machine (level-2 branches, skim drop-out,
    # opening identity-mismatch detector). False reverts to pv1.12 byte-for-byte.
    deep_followup_enabled: bool


class ScoringRoutingBand(TypedDict, total=False):
    min_overall: float


class CounterRuleConfig(TypedDict, total=False):
    # ≥ N contradictory classifications across the session escalates routing.
    contradiction_count_threshold: int
    # generic + evasive classifications combined; reviewer-flagging signal.
    low_confidence_claim_threshold: int
    # ≥ N high-risk classifications routes to fraud_ops.
    high_risk_signal_threshold: int
    # If only communication is weak but B/D are sound, cap routing here.
    g_only_weakness_cap: str
    # G score at or below this triggers the cap check.
    g_weakness_max_score: int
    # B and D must be at or above this for the cap to apply.
    b_d_min_for_cap: float


class BrainEvalConfig(TypedDict, total=False):
    feature_flags: FeatureFlags
    interview_limits: InterviewLimits
    claim_type_weights: Dict[str, float]
    classification_thresholds: Dict[str, float]
    # scoring.routing_priority: highest = most severe. CounterRules.escalate()
    # resolves overrides by walking this list and choosing
    # max(current, rule_recommended).
    scoring: Dict[str, Any]
    counter_rules: CounterRuleConfig
    claim_status_transitions: Dict[str, str]


EVAL_CONFIG: BrainEvalConfig = {
    "feature_flags": {
        "deep_followup_enabled": True,
    },
    "interview_limits": {
        "max_total_turns": 12,
        "max_followups_per_claim": 1,
        "max_global_followups": 4,
        "max_total_turns_deep": 17,
        "max_followups_per_claim_deep": 4,
        "max_global_followups_deep": 11,
        "max_total_turns_v10": 30,
        "max_total_turns_domain": 32,
        "max_global_followups_domain": 12,
    },
    "claim_type_weights": {
        "employment": 0.45,
        "education": 0.2,
        "role_credibility": 0.25,
        "timeline": 0.1,
    },
    "classification_thresholds": {
        "specific": 0.65,
        "contradictory": 0.55,
        "evasive": 0.55,
        "generic": 0.5,
    },
    "scoring": {
        "pass_threshold": 3.5,
        "routing_bands": {
            "proceed_to_next_stage": {"min_overall": 4.0},
            "recruiter_review": {"min_overall": 3.0},
            "manual_trust_review": {"min_overall": 2.0},
            "fraud_ops_review": {"min_overall": 0.0},
        },
        "routing_priority": (
            "fraud_ops_review",
            "manual_trust_review",
            "followup_interview",
            "request_additional_documentation",
            "recruiter_review",
            "proceed_to_next_stage",
        ),
    },
    "counter_rules": {
        "contradiction_count_threshold": 2,
        "low_confidence_claim_threshold": 3,
        "high_risk_signal_threshold": 2,
        "g_only_weakness_cap": "recruiter_review",
        "g_weakness_max_score": 2,
        "b_d_min_for_cap": 3.0,
    },
    "claim_status_transitions": {
        "initial": "unprobed",
        "after_generic": "unclear",
        "after_evasive": "unclear",
        "after_specific": "supported",
        "after_contradictory": "undermined",
    },
}

T = TypeVar("T", bound=str)


def more_severe_routing(a: T, b: T) -> T:
    """Routing priority helper — given two routes, returns whichever is more
    severe per EVAL_CONFIG.scoring.routing_priority. CounterRules calls this to
    escalate (never de-escalate) the LLM's recommendation.
    """
    order: Tuple[str, ...] = tuple(EVAL_CONFIG["scoring"]["routing_priority"])
    ai = order.index(a) if a in order else -1
    bi = order.index(b) if b in order else -1
    if ai == -1:
        return b
    if bi == -1:
        return a
    return a if ai <= bi else b
