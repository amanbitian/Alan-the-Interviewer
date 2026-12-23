"""Port of server/services/alan/brain/CounterRules.ts.

Deterministic post-LLM verdict enforcement (SC-3.0 and SC-4.0).

Two verdict sources, selected by `ctx["verdictSource"]`:

  1a. SC-4.0 `claimAggregate`. `M5Aggregator` has already computed the
      verdict from the per-claim verdicts and their M1 importance, which is
      more information than the dimension labels carry — so it is KEPT, and
      the identity / liveness escalation that the SC-3.0 recompute used to
      imply is applied explicitly instead (the aggregator looks only at
      claims, so nothing else would carry a sub-3 integrity score into the
      verdict).

  1b. SC-3.0 `labels` (the default). The verdict is a pure function of the
      dimension labels — the prompt states the decision order and asks the
      model to self-check it (validation checks 9 + 10). An LLM "MUST" rule
      is probabilistic, so `derive_final_verdict` re-runs the decision order
      over the composed labels — which at this point include the
      DETERMINISTIC identity / liveness labels, not the LLM's copies. Any
      disagreement is corrected and recorded. This subsumes what used to be
      a separate identity/liveness escalation: a sub-3 integrity score means
      a CONCERNING label, which means FAKE, which means fraud-ops review.

There is no longer a third source. The standalone `contradiction_detector`
pass and the contradiction backstop that read its rows were removed (brain
team, 2026-09-21): M5 sees the same claim graph, evidence and transcript
plus the M1 plan, and already emits a per-claim
SUPPORTED / PARTIALLY_SUPPORTED / CONCERNING with explicit `RESUME_CONFLICT:`
and `RESUME_CONFLICT_RESOLVED:` bullets. Letting a second, less-informed LLM
pass veto that verdict inverted the authority — a legitimate BSc + MSc at
two universities was blocking auto-pass. Real conflicts still block, through
the CONCERNING claims the aggregator counts.

Escalation is one-directional and always rewrites verdict + routing together
so `routingDecision == VERDICT_TO_ROUTING[finalVerdict]` always holds.

The report is the `ScoreReport` dict (TS keys); it is mutated in place and
returned, as in TS.
"""
from __future__ import annotations

from typing import Any, Literal, Optional, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import JS_UNDEFINED, js_string
from buddy.services.buddy.brain.types.score import (
    INTEGRITY_PASS_THRESHOLD,
    LIVENESS_CONCERNING_THRESHOLD,
    LIVENESS_UNCERTAIN_SCORE,
    ROUTING_RANK,
    ROUTING_TO_VERDICT,
    VERDICT_TO_ROUTING,
    derive_final_verdict,
)

#: Identity at or below this is an impersonation signal — straight to fraud ops.
IDENTITY_FAKE_THRESHOLD = INTEGRITY_PASS_THRESHOLD - 1
#: Liveness at or below this is severe enough to be a fraud signal on its own.
LIVENESS_FAKE_THRESHOLD = LIVENESS_CONCERNING_THRESHOLD


def _first(items: Any) -> Any:
    return items[0] if isinstance(items, list) and len(items) > 0 else None


def _js_le(v: Any, threshold: float) -> bool:
    """JS `v <= threshold` for a possibly-absent score: `null` compares as 0,
    `undefined` (absent key) compares false."""
    if v is JS_UNDEFINED:
        return False
    return (0 if v is None else v) <= threshold


def _integrity_detail(entry: dict[str, Any]) -> str:
    """The most useful line to quote on a deterministic integrity escalation."""
    return (
        entry.get("summary")
        or _first(entry.get("topConcerns"))
        or _first(entry.get("reasonBullets"))
        or ""
    )


#: Which layer produced the `finalVerdict` on the report coming in.
#:
#:   `labels`         SC-3.0 — the verdict is a function of the dimension
#:                    labels, so `derive_final_verdict` recomputes it here and
#:                    is the authority.
#:   `claimAggregate` SC-4.0 — `M5Aggregator` already computed the verdict
#:                    from the per-claim verdicts, which is strictly more
#:                    information than the labels carry (it knows each claim's
#:                    importance; a label only knows the mix). Recomputing
#:                    from labels would overwrite it with a worse answer, so
#:                    it is kept and only the backstops below run.
VerdictSource = Literal["labels", "claimAggregate"]

#: Rule ids written to the audit trail
#: (`alan_final_reports.report.counterRulesApplied`) when a backstop changes a
#: verdict. They answer "which rule moved this?" for whoever is looking at a
#: report whose routing does not obviously follow from its cards.
#:
#: NAMESPACED BY VERDICT PATH, not by prompt version. The path is the thing
#: that actually distinguishes these rules, and it stays true across version
#: bumps; a `SC-x.y.` prefix would be a second, underived copy of
#: `SCORER_PROMPT_VERSION` that silently goes stale the moment it changes — and
#: a rescore under a later version would leave the old string on the row
#: anyway, so it never identified the producing version to begin with.
#:
#: Nothing branches on these strings — they are write-only labels plus a
#: `len()` count for telemetry — but they ARE persisted, so a rename is a
#: data-continuity decision, not a cosmetic one. That is why
#: `verdictRecomputedFromLabels` keeps its historical `SC-3.0.` name: reports
#: carrying it already exist in prod, and matching against them matters more
#: than naming consistency.
#:
#: Exported so tests assert against the same constant the code raises, rather
#: than re-typing the literal.
COUNTER_RULE_IDS: dict[str, str] = {
    "identityConcern": "claimAggregate.identityConcernEscalatesToFraudOps",
    "severeLiveness": "claimAggregate.severeLivenessEscalatesToFraudOps",
    "borderlineLiveness": "claimAggregate.borderlineLivenessEscalatesToRecruiter",
    #: Historical name — present in reports already persisted in prod.
    "verdictRecomputedFromLabels": "SC-3.0.verdictRecomputedFromLabels",
}

# Retired 2026-09-21 with the contradiction backstop. Reports persisted before
# that release still carry them in `counterRulesApplied`, so the strings are
# recorded here rather than deleted outright — nothing raises them any more:
#   'V-BLOCK.strongContradictionBlocksAutoPass'
#   'V-BLOCK.contradictionBlocksAutoPass'


class CounterRulesContext(TypedDict, total=False):
    #: Defaults to `labels` — the SC-3.0 behaviour.
    verdictSource: VerdictSource


class CounterRulesResult(TypedDict):
    appliedRules: list[dict[str, str]]


def apply_counter_rules(report: dict[str, Any], ctx: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Returns `{"report": report, "result": {"appliedRules": [...]}}`."""
    applied: list[dict[str, str]] = []
    verdict_source = (ctx or {}).get("verdictSource")
    if verdict_source is None:
        verdict_source = "labels"

    def escalate(to: str, rule: str, reason_bullet: str) -> None:
        """Escalate routing one-directionally, keeping finalVerdict in lock-step."""
        current_rank = ROUTING_RANK.get(report.get("routingDecision"))  # type: ignore[arg-type]
        # JS: `rank <= undefined` is false, so an unknown current routing
        # never blocks the escalation.
        if current_rank is not None and ROUTING_RANK[to] <= current_rank:
            return
        before = report.get("routingDecision")
        report["routingDecision"] = to
        report["finalVerdict"] = ROUTING_TO_VERDICT[to]
        report["finalVerdictReasonBullets"] = [*(report.get("finalVerdictReasonBullets") or []), reason_bullet]
        applied.append({"rule": rule, "effect": f"routing {js_string(before)} → {to}"})

    track_scores: dict[str, Any] = report.get("trackScores") or {}

    if verdict_source == "claimAggregate":
        # ── 1a. SC-4.0 — keep the aggregator's verdict, add the integrity
        #         backstop ───────────────────────────────────────────────
        # Routing follows the incoming verdict; nothing recomputes it from labels.
        report["routingDecision"] = VERDICT_TO_ROUTING.get(report.get("finalVerdict"))  # type: ignore[arg-type]

        # The aggregator reads ONLY the claim assessments, so identity and
        # liveness — deterministic backend scores the LLM merely echoes — have no
        # path into its verdict. They have always been verdict-driving in this
        # codebase, so they are reinstated here as explicit escalations, mirroring
        # rules 2 and 3 of the brain team's aggregator:
        #
        #   identity <= 2   → FAKE       impersonation / face absent
        #   liveness <= 1   → FAKE       severe slow cadence (median > 7 s)
        #   liveness == 2   → UNCERTAIN  borderline (median 5-7 s) — a human looks
        #   liveness >= 3   → no override
        #
        # The liveness middle tier is the Sep 2026 revision. Collapsing score 2
        # into FAKE is what put ~79 thoughtful-pauser sessions from the brain
        # team's 236-session batch into the fraud queue; they now reach a
        # recruiter, who can tell careful thinking from an AI-reader.
        #
        # Their "M5=FAKE lock" (a claim-derived FAKE can never be softened) holds
        # here for free: `escalate` only ever raises the routing rank, so nothing
        # below can pull a FAKE back down to recruiter review.
        identity = track_scores.get("identity")
        if identity and _js_le(identity.get("score", JS_UNDEFINED), IDENTITY_FAKE_THRESHOLD):
            detail = _integrity_detail(identity)
            escalate(
                "fraudOpsReview",
                COUNTER_RULE_IDS["identityConcern"],
                f"Escalated on the deterministic identity-consistency score ({js_string(identity.get('score'))}/5)"
                f"{f': {detail}' if detail else ''}",
            )

        liveness = track_scores.get("liveness")
        if liveness:
            score = liveness.get("score", JS_UNDEFINED)
            if _js_le(score, LIVENESS_FAKE_THRESHOLD):
                detail = _integrity_detail(liveness)
                escalate(
                    "fraudOpsReview",
                    COUNTER_RULE_IDS["severeLiveness"],
                    f"Escalated on the deterministic liveness score ({js_string(score)}/5, severe slow cadence)"
                    f"{f': {detail}' if detail else ''}",
                )
            elif score is not JS_UNDEFINED and score is not None and score == LIVENESS_UNCERTAIN_SCORE:
                escalate(
                    "recruiterReview",
                    COUNTER_RULE_IDS["borderlineLiveness"],
                    "Interview claims were credible, but response cadence was "
                    "borderline slow. Sent to a recruiter to distinguish thoughtful "
                    "pausing from external-assist patterns.",
                )
    else:
        # ── 1b. SC-3.0 — recompute the verdict from the composed labels ───────
        derived = derive_final_verdict(track_scores)
        if report.get("finalVerdict") != derived:
            applied.append(
                {
                    "rule": COUNTER_RULE_IDS["verdictRecomputedFromLabels"],
                    "effect": f"finalVerdict {js_string(report.get('finalVerdict'))} → {derived} (deterministic from labels)",
                }
            )
            report["finalVerdict"] = derived
        # Routing always follows the (possibly corrected) verdict.
        report["routingDecision"] = VERDICT_TO_ROUTING.get(report["finalVerdict"])

    return {"report": report, "result": {"appliedRules": applied}}


__all__ = [
    "IDENTITY_FAKE_THRESHOLD",
    "LIVENESS_FAKE_THRESHOLD",
    "VerdictSource",
    "COUNTER_RULE_IDS",
    "CounterRulesContext",
    "CounterRulesResult",
    "apply_counter_rules",
]
