"""Port of server/services/alan/brain/scoring/M5TieredRules.ts.

M5 v3 — the tiered scorer's deterministic layer (SCORER_PROMPT_VERSION
SC-5.0), plus the M5 v4 (SC-6.0) additions: the `SKIPPED` tier of the
INCOMPLETE short-circuit and the Location v2 `locationOverride` LL1 input.

Port of the brain team's `m5_scoring/buddy_m5/rules.py` (branch
`m5-final-package-1016`, package v1.0.0, Oct 16 2026) plus the parts of
`pipeline.py` / `summariser.py` that decide rather than fetch:

  `pre_llm_aggregate`          Tier 1 — identity / liveness / turn count /
                               browser events. Pure code, no LLM output.
  `aggregate`                  Tier 3 — the full D/HL/LL rule table over
                               call 1's output plus the same deterministic
                               signals. First match wins; FAKE rules are
                               evaluated before UNCERTAIN rules (the HL4
                               ordering fix the brain team shipped on Oct 16).
  `derive_comm_clarity`        STRICT per-claim clarity rubric, which
                               overrides the model's own top-level rating.
  `combine_tiers`              max-severity across tiers; ERROR never wins.
  `derive_tiered_dimensions`   the summariser's eight-dimension rollup
                               (Rule-6 equivalent), computed in code so the
                               card label / score / status never come from
                               the model.
  `derive_location_block` /    label / status / score for the two signal
  `derive_session_assist_block` blocks, as `summariser._backfill_signal_echoes`
                               snap-fixes them in Python.

Why in code: the brain team's own rationale (ARCHITECTURE.md, "Why the
aggregator is NOT inside the Tier 3 prompt") — an LLM "MUST" is a
suggestion, `if count >= 2` is a guarantee, and a verdict has to be
reproducible from the stored facts. Nothing here reads a label, verdict or
routing the model may have emitted.

Deliberate differences from `rules.py` (brain commit 6ce9324, Oct 20
2026 — the revision that applied their answers to our questions), each
recorded where it applies:
  - `depthBudget: 3` → high (this codebase's DOMAIN value; confirmed OK).
  - counting concerns are de-duplicated by stage id (one thread = one
    claim; a duplicated stage id is model drift and must not FAKE a
    session on its own).
  - zero claim threads → UNCERTAIN ("no evidence"), not REAL. On this path
    it is mostly moot: a session that short trips Tier 1's D1 → INCOMPLETE
    first.
Settled by the brain team on Oct 20 2026 (no longer divergences): HL5
respects the excluded stages; `behavioralPlausibility` is excluded from
counting but still shown under role credibility; `timeline_consistency`
stays retired; INCOMPLETE outranks FAKE; a Tier 3 failure is fail-closed.

All inputs and results are plain dicts with the TS keys.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import (
    COUNTING_IMPORTANCES,
    dimension_for_stage,
    importance_of,
    is_mapped_stage,
    js_number,
    js_number_str,
    js_slice,
    js_string,
    js_trim,
    js_truthy,
    JS_UNDEFINED,
    JS_WS,
)
from buddy.services.buddy.brain.types.score import VERDICT_TO_ROUTING


def _improved() -> bool:
    from buddy.config import get_properties

    return get_properties().improved


def _fraud_needs_integrity_signal() -> bool:
    """`BUDDY_FRAUD_NEEDS_INTEGRITY_SIGNAL` (default on in improved mode): contradicted
    résumé claims alone go to recruiter review, not fraud review (rule HL1C)."""
    import os

    return (os.environ.get("BUDDY_FRAUD_NEEDS_INTEGRITY_SIGNAL", "true") or "true").strip().lower() in ("1", "true", "yes", "on")

# ───────────────────────────────────────────────────────────────────────────
# Verdict vocabulary across tiers
# ───────────────────────────────────────────────────────────────────────────

#: What a single tier may say: a FinalVerdictLabel, or `CLEAN` (Tier 1 / Tier
#: 2's "nothing found" — it never wins) or `ERROR` (a tier that failed — it
#: never wins either; the Oct 16 fix: an infra error must not override a tier
#: that succeeded) or `SKIPPED` (a tier the INCOMPLETE short-circuit did not
#: run).
TierVerdict = str  # FinalVerdictLabel | 'CLEAN' | 'ERROR' | 'SKIPPED'

#: Strictest first. INCOMPLETE outranks FAKE — see `ROUTING_RANK`.
VERDICT_SEVERITY: dict[str, int] = {
    "INCOMPLETE": 4,
    "FAKE": 3,
    "UNCERTAIN": 2,
    "REAL": 1,
    "CLEAN": 0,
    "ERROR": -1,
    # Not run — the INCOMPLETE short-circuit (brain, Nov 11 2026). Never wins.
    "SKIPPED": -1,
}

TierName = str  # 'tier1' | 'tier2' | 'tier3'


class TierResult(TypedDict):
    tier: str
    verdict: str
    #: Human-readable reason, in the brain team's trigger-string format.
    trigger: str
    #: Rule id that fired (`D1`, `HL4`, …) or None for CLEAN / REAL / ERROR.
    rule: Optional[str]
    latencyMs: int


def _canon_verdict(raw: Any) -> str:
    return js_string(raw if raw is not None else "").upper().replace("_INTERVIEW", "", 1)


def max_severity(verdicts: list[Any]) -> str:
    """Max severity across tiers. ERROR / CLEAN / empty never win; if nothing
    else is left the result is REAL — the brain team's documented fail-open
    ("hard-failing a candidate because our model is down is worse than passing
    them through to a human"). In this pipeline Tier 3 is fatal rather than an
    ERROR tier, so the fail-open branch is only reachable through Tier 2.
    """
    best = ""
    best_rank = -1
    for raw in verdicts:
        v = _canon_verdict(raw)
        rank = VERDICT_SEVERITY.get(v, -1)
        if rank > best_rank:
            best = v
            best_rank = rank
    if best in ("", "CLEAN", "ERROR", "SKIPPED"):
        return "REAL"
    return best


def skipped_tier(tier: str, reason: str) -> TierResult:
    """A tier the INCOMPLETE short-circuit did not run (`docs/INCOMPLETE_SHORT_
    CIRCUIT.md`): once Tier 1 or Tier 2 has declared the interview INCOMPLETE,
    the remaining tiers have nothing to add and their LLM calls are skipped.
    `rule` stays None — the brain's regression gate for short-circuited
    sessions.
    """
    return {
        "tier": tier,
        "verdict": "SKIPPED",
        "trigger": f"skipped: {js_string(reason)}",
        "rule": None,
        "latencyMs": 0,
    }


class CombinedVerdict(TypedDict):
    finalVerdict: str
    routingDecision: str
    #: The first tier (in tier order) whose verdict equals the final one.
    finalTier: str
    #: `[tier1:CLEAN] … | [tier2:CLEAN] … | [tier3:REAL] …`
    finalTrigger: str


def combine_tiers(tiers: list[TierResult]) -> CombinedVerdict:
    """Port of the tail of `pipeline.score_session`."""
    final_verdict = max_severity([t["verdict"] for t in tiers])
    final_tier = "tier1"
    for t in tiers:
        v = js_string(t["verdict"]).upper().replace("_INTERVIEW", "", 1)
        if v == final_verdict or (final_verdict == "REAL" and v == "CLEAN"):
            final_tier = t["tier"]
            break
    return {
        "finalVerdict": final_verdict,
        "routingDecision": VERDICT_TO_ROUTING[final_verdict],
        "finalTier": final_tier,
        "finalTrigger": " | ".join(f"[{t['tier']}:{js_string(t['verdict'])}] {js_string(t['trigger'])}" for t in tiers),
    }


# ───────────────────────────────────────────────────────────────────────────
# Stage exclusions
# ───────────────────────────────────────────────────────────────────────────

#: `rules.EXCLUDED_STAGES` (brain commit 6ce9324): claims on these stages
#: never count toward the verdict — not under HL1 / HL2 and not through the
#: HL5 bypass — whatever their depth budget.
#:   jobSpecificFit          job fit never drives the verdict (Amit's rule)
#:   behavioralPlausibility  too subjective to drive FAKE (Sep 2026 ruling,
#:                           reaffirmed Oct 20); still DISPLAYED under role
#:                           credibility so the reviewer sees the finding
#: The SC-4.0 aggregator keeps its own narrower set; this one is the tiered
#: path's and must stay in lockstep with the brain package.
TIERED_EXCLUDED_STAGES: frozenset[str] = frozenset(["jobSpecificFit", "behavioralPlausibility"])

# ───────────────────────────────────────────────────────────────────────────
# Thresholds — kept together so a tuning change is one diff
# ───────────────────────────────────────────────────────────────────────────

#: D1: at or below this many candidate turns the interview is INCOMPLETE.
INCOMPLETE_TURN_COUNT = 6
#: D2: identity at or below this → FAKE.
IDENTITY_LOCK_SCORE = 2
#: D3: liveness at or below this → FAKE.
LIVENESS_LOCK_SCORE = 1
#: D4: liveness exactly this → UNCERTAIN.
LIVENESS_SOFT_LOCK_SCORE = 2
#: HL1: this many non-abuse counting concerns → FAKE (HL2 fires on exactly one).
FAKE_CONCERN_COUNT = 2
#: HL4: this many session-assist occurrences → FAKE.
SESSION_ASSIST_FAKE_COUNT = 3
#: LL2 (STRICT): this many clarity-CONCERNING claims → UNCLEAR.
CLARITY_UNCLEAR_COUNT = 3

#: Explicit-abandonment detector over `interviewCompletion.reasoning`. The
#: brain team pattern-matches the REASONING text, not the status enum, and
#: the prompt is told so ("Backend pattern-matches on EXPLICIT quit language
#: in the reasoning text"). Port of `rules.ABANDON_RE` (re.I | re.S).
# JS `/is` on an ASCII pattern: case folding never maps a non-ASCII char onto
# an ASCII one (so `ſ` / `K` do NOT match `s` / `k` — re.ASCII gives that), and
# `\s` is JS's whitespace set (JS_WS), not Python's unicode `\s`.
ABANDON_RE = re.compile(
    (
        r"candidate\s+(explicitly|clearly)\s+(said|indicated|stated).*?(end|stop|quit|not\s+(?:continue|want)|has\s+to\s+end|don'?t\s+want)"
        r"|hostile\s+refusal|candidate\s+refused\s+to\s+continue|please,?\s+this\s+has\s+to\s+end"
        r"|candidate\s+explicitly\s+indicated\s+he\s+did\s+not\s+want"
    ).replace(r"\s", JS_WS),
    re.I | re.S | re.ASCII,
)


def is_explicit_abandonment(completion: Optional[dict[str, Any]]) -> bool:
    reasoning = completion.get("reasoning") if completion else None
    if reasoning is None:
        reasoning = ""
    return bool(ABANDON_RE.search(js_string(reasoning))) if reasoning else False


# ───────────────────────────────────────────────────────────────────────────
# Tier 1
# ───────────────────────────────────────────────────────────────────────────


class RuleFire(TypedDict):
    verdict: str
    trigger: str
    rule: str


class PreLlmArgs(TypedDict):
    identityScore: Optional[float]
    livenessScore: Optional[float]
    #: Candidate turns in the transcript. None when unknown — D1 then skips.
    candidateTurnCount: Optional[int]
    behavioral: Optional[dict[str, Any]]


def pre_llm_aggregate(args: dict[str, Any]) -> Optional[RuleFire]:
    """Tier 1 — the rules that need no LLM output. First match wins. Returns None
    when nothing fires (the tier reports CLEAN).
    """
    identity_score = args.get("identityScore")
    liveness_score = args.get("livenessScore")
    candidate_turn_count = args.get("candidateTurnCount")
    behavioral = args.get("behavioral")

    # D1 — short / missing transcript → INCOMPLETE
    if candidate_turn_count is not None and candidate_turn_count <= INCOMPLETE_TURN_COUNT:
        return {
            "verdict": "INCOMPLETE",
            "rule": "D1",
            "trigger": (
                f"turn_count={js_number_str(candidate_turn_count)} "
                f"(≤{INCOMPLETE_TURN_COUNT} — transcript missing or trivially short)"
            ),
        }
    # D2 — identity hard lock
    if identity_score is not None and identity_score <= IDENTITY_LOCK_SCORE:
        return {
            "verdict": "FAKE",
            "rule": "D2",
            "trigger": f"identity_lock (identity={js_number_str(identity_score)}, threshold ≤{IDENTITY_LOCK_SCORE})",
        }
    # D3 — liveness hard lock
    if liveness_score is not None and liveness_score <= LIVENESS_LOCK_SCORE:
        return {
            "verdict": "FAKE",
            "rule": "D3",
            "trigger": f"liveness_lock (liveness={js_number_str(liveness_score)}, threshold ≤{LIVENESS_LOCK_SCORE})",
        }
    # D4 — liveness soft lock
    if liveness_score is not None and liveness_score == LIVENESS_SOFT_LOCK_SCORE:
        return {
            "verdict": "UNCERTAIN",
            "rule": "D4",
            "trigger": (
                f"liveness_soft_lock (liveness={js_number_str(liveness_score)}, "
                f"threshold =={LIVENESS_SOFT_LOCK_SCORE})"
            ),
        }
    # D5 — browser activity
    if behavioral and js_truthy(behavioral.get("suspiciousActivity")):
        return {
            "verdict": "UNCERTAIN",
            "rule": "D5",
            "trigger": _browser_activity_trigger(behavioral),
        }
    return None


def _browser_activity_trigger(b: dict[str, Any]) -> str:
    return (
        f"browser_activity (tab={js_string(b.get('tabSwitchCount', JS_UNDEFINED))} "
        f"fs={js_string(b.get('fullscreenExitCount', JS_UNDEFINED))} "
        f"ext={js_string(b.get('externalScreenCount', JS_UNDEFINED))})"
    )


# ───────────────────────────────────────────────────────────────────────────
# Communication clarity — STRICT per-claim rubric
# ───────────────────────────────────────────────────────────────────────────

#: The overall rating the backend derives; informational except for LL2.
DerivedCommClarity = str  # 'CLEAR' | 'MIXED' | 'UNCLEAR'


class CommClarityDerivation(TypedDict):
    assessment: str
    concerningCount: int
    #: Mirrors `communicationClarity._derivation` in the brain's output.
    derivation: str


def derive_comm_clarity(claims: Optional[list[dict[str, Any]]]) -> CommClarityDerivation:
    """STRICT: 0 clarity-CONCERNING claims → CLEAR, 1-2 → MIXED, 3+ → UNCLEAR.

    Note the v4.5 PROMPT text still describes the older, looser table (0-2
    CLEAR / 3-4 MIXED / 5+ UNCLEAR). The brain team's code, docs (RULES.md,
    ARCHITECTURE.md, CHANGES_VS_V2.md) and tests all state STRICT as the Oct 16
    decision, with the numbers that justified it (Krishna-UNCLEAR recall 8% →
    23%). Code wins over stale prompt prose; flagged to the brain team.
    """
    concerning_count = len([c for c in (claims or []) if c.get("clarityStatus") == "CONCERNING"])
    assessment = (
        "UNCLEAR" if concerning_count >= CLARITY_UNCLEAR_COUNT else "MIXED" if concerning_count >= 1 else "CLEAR"
    )
    return {
        "assessment": assessment,
        "concerningCount": concerning_count,
        "derivation": f"per-claim CONCERNING count={concerning_count} → {assessment} (STRICT 0/1-2/3+)",
    }


# ───────────────────────────────────────────────────────────────────────────
# Tier 3 — the full rule table
# ───────────────────────────────────────────────────────────────────────────


class TieredScorerFacts(TypedDict, total=False):
    """The subset of call 1's output the rule table reads. Every field is
    optional, matching what `z.infer` produces under the TS repo's
    `strict: false` — the validated `M5ClaimScorerOutput` dict is passed
    straight in, and each accessor below guards for absence.
    """

    claimAssessments: list[dict[str, Any]]
    interviewCompletion: dict[str, Any]
    sessionAssistAssessment: dict[str, Any]
    locationAssessment: dict[str, Any]


class AggregateLocationOverride(TypedDict):
    """M5 v4: Location v2 standing in for call 1's `locationAssessment.
    locationMismatch` as the LL1 input ("use ITS classification instead of the
    legacy resume-vs-phone country mismatch rule" — M5 v2.9 prompt, R14).
    `trigger` replaces the legacy signal dump in the LL1 trigger string.
    """

    mismatch: bool
    trigger: str


class _AggregateArgsRequired(TypedDict):
    facts: TieredScorerFacts
    #: `{stageId: depthBudget}` from the persisted M1 plan.
    depthByStage: dict[str, Any]
    identityScore: Optional[float]
    livenessScore: Optional[float]
    behavioral: Optional[dict[str, Any]]
    #: The input signals, for the LL1 trigger string only.
    locationSignals: Optional[dict[str, Any]]


class AggregateArgs(_AggregateArgsRequired, total=False):
    #: Present when Location v2 ran for the session; absent keeps the legacy LL1 input.
    locationOverride: Optional[AggregateLocationOverride]


class DiscountedConcern(TypedDict):
    stageId: str
    reason: str  # 'informationalStage' | 'lowImportance'


class TieredAggregateResult(TypedDict):
    verdict: str
    trigger: str
    #: Rule id that decided it, or None for the REAL default.
    rule: Optional[str]
    commClarity: CommClarityDerivation
    nonAbuseConcerningCount: int
    abuseConcerningCount: int
    #: Stage ids whose CONCERNING claims counted under HL1 / HL2.
    countingConcernStageIds: list[str]
    discountedConcerns: list[DiscountedConcern]
    sessionAssistCount: int
    locationMismatch: bool
    explicitAbandonment: bool


def _occurrences(raw: Any) -> Any:
    """`Math.max(0, Math.trunc(Number(raw ?? 0)) || 0)`.

    An int, except `+Infinity` (which JS keeps — Math.trunc(Infinity) is
    Infinity), returned as `math.inf` so trigger strings read "Infinity".
    """
    n = js_number(raw if raw is not None else 0)
    if math.isnan(n):
        return 0
    if math.isinf(n):
        return math.inf if n > 0 else 0
    return max(0, int(math.trunc(n)))


def _prop(obj: Any, key: str) -> Any:
    """`obj[key]` on a JS-truthy value: a missing property (or a non-object
    such as `true`) reads as `undefined`."""
    if isinstance(obj, dict):
        return obj.get(key, JS_UNDEFINED)
    return JS_UNDEFINED


def aggregate(args: dict[str, Any]) -> TieredAggregateResult:
    """Tier 3 — port of `rules.aggregate`. Order matters; first match wins:

      FAKE      D2 identity ≤ 2 · D3 liveness ≤ 1 · HL1 ≥ 2 non-abuse
                counting CONCERNING · HL4 session-assist ≥ 3
      UNCERTAIN D4 liveness == 2 · HL2 exactly 1 non-abuse counting
                CONCERNING · HL3 ≥ 1 ABUSIVE_LANGUAGE CONCERNING · ABD explicit
                abandonment · D5 browser activity · LL1 location mismatch ·
                LL2 comm clarity UNCLEAR · HL5 WRONG_CLAIM / IMPERSONATION or
                `employment0` CONCERNING on any stage (bypasses the importance
                filter)
      REAL      nothing fired

    A claim COUNTS under HL1 / HL2 when it is CONCERNING, not on an excluded
    (informational) stage, and its stage's M1 depth budget maps to medium or
    high importance. Counting is per DISTINCT stage id.
    """
    facts: dict[str, Any] = args.get("facts") or {}
    depth_by_stage: dict[str, Any] = args.get("depthByStage") or {}
    identity_score = args.get("identityScore")
    liveness_score = args.get("livenessScore")
    claims: list[dict[str, Any]] = facts.get("claimAssessments") or []
    comm_clarity = derive_comm_clarity(claims)
    session_assist = facts.get("sessionAssistAssessment")
    session_assist_count = _occurrences(session_assist.get("patternOccurrences") if session_assist else None)
    location = facts.get("locationAssessment")
    # `args.locationOverride ? … : …` — JS truthiness: any object (even `{}`)
    # selects the override; null / undefined keep the legacy LL1 input. The
    # override's `mismatch` is passed through UNCOERCED, exactly as the TS does.
    location_override = args.get("locationOverride")
    has_location_override = js_truthy(location_override)
    if has_location_override:
        location_mismatch = _prop(location_override, "mismatch")
    else:
        location_mismatch = js_truthy(location.get("locationMismatch")) if location else False
    explicit_abandonment = is_explicit_abandonment(facts.get("interviewCompletion"))

    # Count CONCERNING on HIGH/MED, split abuse vs non-abuse. dicts are
    # insertion-ordered sets (JS Set iteration order).
    non_abuse_stages: dict[str, None] = {}
    abuse_stages: dict[str, None] = {}
    discounted: list[DiscountedConcern] = []
    for c in claims:
        if c.get("status") != "CONCERNING":
            continue
        stage_id = js_trim(c.get("stageId") or "")
        if stage_id in TIERED_EXCLUDED_STAGES:
            discounted.append({"stageId": stage_id, "reason": "informationalStage"})
            continue
        if importance_of(stage_id, depth_by_stage) not in COUNTING_IMPORTANCES:
            discounted.append({"stageId": stage_id, "reason": "lowImportance"})
            continue
        if c.get("fraudPattern") == "ABUSIVE_LANGUAGE":
            abuse_stages[stage_id] = None
        else:
            non_abuse_stages[stage_id] = None
    non_abuse = len(non_abuse_stages)
    abuse = len(abuse_stages)

    base = {
        "commClarity": comm_clarity,
        "nonAbuseConcerningCount": non_abuse,
        "abuseConcerningCount": abuse,
        "countingConcernStageIds": [*non_abuse_stages, *abuse_stages],
        "discountedConcerns": discounted,
        "sessionAssistCount": session_assist_count,
        "locationMismatch": location_mismatch,
        "explicitAbandonment": explicit_abandonment,
    }

    def fire(verdict: str, rule: Optional[str], trigger: str) -> TieredAggregateResult:
        return {"verdict": verdict, "rule": rule, "trigger": trigger, **base}  # type: ignore[typeddict-item]

    # ── FAKE rules ──────────────────────────────────────────────────────────
    if identity_score is not None and identity_score <= IDENTITY_LOCK_SCORE:
        return fire(
            "FAKE",
            "D2",
            f"identity_lock (identity={js_number_str(identity_score)}, threshold ≤{IDENTITY_LOCK_SCORE})",
        )
    if liveness_score is not None and liveness_score <= LIVENESS_LOCK_SCORE:
        return fire(
            "FAKE",
            "D3",
            f"liveness_lock (liveness={js_number_str(liveness_score)}, threshold ≤{LIVENESS_LOCK_SCORE})",
        )
    # Local addition (improved mode): a candidate who only could not back up
    # their claims (fraud pattern NO_KNOWLEDGE / NONE, no contradiction, no
    # impersonation) has given vague answers, which is not evidence of fraud.
    # Those concerns no longer reach FAKE on their own; they cap at UNCERTAIN so
    # a recruiter decides. Wrong claims and impersonation still count as before.
    improved = _improved()
    vague_only_stages: dict[str, None] = {}
    if improved:
        for c in claims:
            stage_id = js_trim(c.get("stageId") or "")
            if stage_id in non_abuse_stages and c.get("status") == "CONCERNING" and c.get("fraudPattern") in (
                None, "NONE", "NO_KNOWLEDGE",
            ):
                vague_only_stages[stage_id] = None
        # A stage with any harder pattern stays a fraud concern.
        for c in claims:
            stage_id = js_trim(c.get("stageId") or "")
            if c.get("status") == "CONCERNING" and c.get("fraudPattern") not in (None, "NONE", "NO_KNOWLEDGE"):
                vague_only_stages.pop(stage_id, None)
    hard_concerns = non_abuse - len(vague_only_stages)
    # Local addition (improved mode): claim checking and integrity are kept
    # apart. A résumé claim the candidate's own answers contradict
    # (WRONG_CLAIM) is a claim-verification finding: the claim is unsupported
    # and a recruiter should see it, but it is not by itself evidence of fraud.
    # FAKE needs an integrity signal: impersonation here, or the identity,
    # liveness and session-assist locks above and below.
    integrity_stages = {
        js_trim(c.get("stageId") or ""): None for c in claims
        if c.get("status") == "CONCERNING" and c.get("fraudPattern") == "IMPERSONATION"
        and js_trim(c.get("stageId") or "") in non_abuse_stages
    }
    if improved and _fraud_needs_integrity_signal() and non_abuse >= FAKE_CONCERN_COUNT and hard_concerns >= 1 \
            and not integrity_stages:
        return fire(
            "UNCERTAIN",
            "HL1C",
            f"{non_abuse} claims came back concerning ({', '.join(non_abuse_stages)}) through contradictions or "
            "irrelevant answers, with no integrity signal (identity, liveness, impersonation or outside help); "
            "a recruiter should review the contradicted claims",
        )
    if non_abuse >= FAKE_CONCERN_COUNT and (not improved or hard_concerns >= 1):
        return fire(
            "FAKE",
            "HL1",
            f"{non_abuse} non-abuse CONCERNING on HIGH/MED (threshold {FAKE_CONCERN_COUNT}) — "
            f"{', '.join(non_abuse_stages)}",
        )
    if improved and non_abuse >= FAKE_CONCERN_COUNT:
        return fire(
            "UNCERTAIN",
            "HL1V",
            f"{non_abuse} claims could not be supported ({', '.join(non_abuse_stages)}), but only through vague "
            "or missing detail — no contradiction or impersonation; a recruiter should decide",
        )
    # HL4 — MUST precede every UNCERTAIN rule (the Oct 16 ordering fix).
    if session_assist_count >= SESSION_ASSIST_FAKE_COUNT:
        return fire(
            "FAKE",
            "HL4",
            f"session_assist_pattern_occurrences={js_number_str(session_assist_count)} (threshold ≥{SESSION_ASSIST_FAKE_COUNT})",
        )

    # ── UNCERTAIN rules ─────────────────────────────────────────────────────
    if liveness_score is not None and liveness_score == LIVENESS_SOFT_LOCK_SCORE:
        return fire(
            "UNCERTAIN",
            "D4",
            f"liveness_soft_lock (liveness={js_number_str(liveness_score)}, threshold =={LIVENESS_SOFT_LOCK_SCORE})",
        )
    if non_abuse == 1:
        return fire(
            "UNCERTAIN",
            "HL2",
            f"1 non-abuse CONCERNING on HIGH/MED (HL2) — {list(non_abuse_stages)[0]}",
        )
    if abuse >= 1:
        return fire(
            "UNCERTAIN",
            "HL3",
            f"{abuse} ABUSIVE_LANGUAGE CONCERNING (abuse caps at UNCERTAIN)",
        )
    if explicit_abandonment:
        completion = facts.get("interviewCompletion") or {}
        reasoning = completion.get("reasoning")
        return fire(
            "UNCERTAIN",
            "ABD",
            f"candidate_abandonment: {js_slice(js_string(reasoning if reasoning is not None else ''), 0, 120)}",
        )
    behavioral = args.get("behavioral")
    if behavioral and js_truthy(behavioral.get("suspiciousActivity")):
        return fire("UNCERTAIN", "D5", _browser_activity_trigger(behavioral))
    if js_truthy(location_mismatch):
        ls = args.get("locationSignals") or {}

        def _sig(key: str) -> str:
            v = ls.get(key)
            return js_string(v if v is not None else None)

        return fire(
            "UNCERTAIN",
            "LL1",
            _prop(location_override, "trigger")
            if has_location_override
            else (
                f"primary_location_mismatch: resume={_sig('resume_country')} phone={_sig('phone_country')} "
                f"device={_sig('device_country')} tz={_sig('browser_timezone')}"
            ),
        )
    if comm_clarity["assessment"] == "UNCLEAR":
        return fire(
            "UNCERTAIN",
            "LL2",
            f"comm_clarity_unclear ({comm_clarity['concerningCount']} clarity-CONCERNING claims; "
            "base REAL bumped to UNCERTAIN)",
        )
    # HL5 — bypass for concerns the importance filter discounted.
    for c in claims:
        if c.get("status") != "CONCERNING":
            continue
        stage_id = js_trim(c.get("stageId") or "")
        # Excluded stages never reach the verdict, not even via the bypass
        # (rules.py HL5, brain commit 6ce9324).
        if stage_id in TIERED_EXCLUDED_STAGES:
            continue
        fraud_pattern = c.get("fraudPattern")
        if fraud_pattern in ("WRONG_CLAIM", "IMPERSONATION"):
            return fire(
                "UNCERTAIN",
                "HL5",
                f"critical fraud pattern bypass (HL5): {fraud_pattern} on {stage_id}",
            )
        if stage_id == "employment0":
            return fire(
                "UNCERTAIN",
                "HL5",
                "critical fraud pattern bypass (HL5): CONCERNING on employment0 (current role)",
            )

    # Local addition (improved mode): "proceed" needs positive evidence. When
    # claims were probed but not one came back SUPPORTED, nothing fired only
    # because the answers were too thin to judge, so a recruiter decides.
    if improved:
        # Positive evidence counts wherever it appears (a supported job-fit
        # answer is still evidence), unlike concerns, which skip the
        # informational stages.
        probed = [c for c in claims if js_trim(c.get("stageId") or "")]
        if probed and not any(c.get("status") == "SUPPORTED" for c in probed):
            return fire(
                "UNCERTAIN",
                "EV1",
                f"no claim came back SUPPORTED across {len(probed)} probed claims — not enough evidence to proceed",
            )

    # ── Default ─────────────────────────────────────────────────────────────
    return fire(
        "REAL",
        None,
        "no CONCERNING on HIGH/MED, no abuse, no abandonment, no behavioral/location/comm/assist signal",
    )


# ───────────────────────────────────────────────────────────────────────────
# Signal blocks — label / status / score derived from call 1's facts
# ───────────────────────────────────────────────────────────────────────────


class LocationBlockVerdict(TypedDict):
    label: str  # 'MATCH' | 'PARTIAL' | 'MISMATCH'
    status: str  # 'verified' | 'unclear' | 'inconsistent'
    score: int  # 5 | 3 | 2


def derive_location_block(
    la: dict[str, Any], *, location_v2: Optional[dict[str, Any]] = None,
) -> LocationBlockVerdict:
    """MISMATCH when call 1 said so; MATCH when at least one signal was known and
    nothing disagreed; PARTIAL when there was no signal at all to compare.
    Mirrors `summariser._backfill_signal_echoes` (whose MATCH branch keys off
    a non-empty signals dict).
    """
    if location_v2 is not None:
        problem = location_v2.get("problem")
        if problem in {"PROBLEM_1", "PROBLEM_3", "PROBLEM_4", "PROBLEM_5"}:
            return {"label": "MISMATCH", "status": "inconsistent", "score": 2}
        said = location_v2.get("candidateSaidCountry")
        if problem is None and said and said != "BLANK" and (
            said == location_v2.get("deviceCountry")
            or said == location_v2.get("browserTzCountryGuess")
        ):
            return {"label": "MATCH", "status": "verified", "score": 5}
        return {"label": "PARTIAL", "status": "unclear", "score": 3}
    if js_truthy(la.get("locationMismatch")):
        return {"label": "MISMATCH", "status": "inconsistent", "score": 2}
    known = _count_known_signals(la.get("canonicalSignals"))
    if known >= 1:
        return {"label": "MATCH", "status": "verified", "score": 5}
    return {"label": "PARTIAL", "status": "unclear", "score": 3}


def _count_known_signals(s: Optional[dict[str, Any]]) -> int:
    if not s:
        return 0
    values = [
        s.get("resume"),
        s.get("phone"),
        s.get("linkedin"),
        s.get("device"),
        s.get("browserTzCountry"),
        s.get("candidateStated"),
    ]
    return len([v for v in values if isinstance(v, str) and len(v) > 0])


class SessionAssistBlockVerdict(TypedDict):
    label: str  # 'NO_SIGNAL' | 'POSSIBLE' | 'LIKELY'
    status: str  # 'verified' | 'unclear' | 'inconsistent'
    score: int  # 5 | 3 | 2


def derive_session_assist_block(sa: dict[str, Any]) -> SessionAssistBlockVerdict:
    """LIKELY at ≥ 3 occurrences (or `likely`), POSSIBLE at 1-2, else NO_SIGNAL."""
    po = _occurrences(sa.get("patternOccurrences"))
    if sa.get("assessment") == "likely" or po >= SESSION_ASSIST_FAKE_COUNT:
        return {"label": "LIKELY", "status": "inconsistent", "score": 2}
    if sa.get("assessment") == "possible" or po > 0:
        return {"label": "POSSIBLE", "status": "unclear", "score": 3}
    return {"label": "NO_SIGNAL", "status": "verified", "score": 5}


# ───────────────────────────────────────────────────────────────────────────
# Dimension rollup — the summariser's "How to roll claims up" table, in code
# ───────────────────────────────────────────────────────────────────────────


class TieredDimensionVerdict(TypedDict):
    label: str
    #: 2-5 per the summariser's table.
    score: int
    status: str


# The summariser v6.1 score ↔ status ↔ label table for claim-based
# dimensions. Differs from the SC-4.0 Rule 6 constants in one cell: a 5 is
# `verified` (SC-4.0's table said `likely_true` for both 4 and 5).
T_PASS_CLEAN: TieredDimensionVerdict = {"label": "PASS", "score": 5, "status": "verified"}
T_PASS_WITH_GAP: TieredDimensionVerdict = {"label": "PASS", "score": 4, "status": "likelyTrue"}
T_UNCERTAIN: TieredDimensionVerdict = {"label": "UNCERTAIN", "score": 3, "status": "unclear"}
T_CONCERNING: TieredDimensionVerdict = {"label": "CONCERNING", "score": 2, "status": "inconsistent"}


def derive_tiered_dimension_from_claims(claims: Optional[list[dict[str, Any]]]) -> TieredDimensionVerdict:
    """
      ≥ 2 CONCERNING                              → CONCERNING / 2
      1 CONCERNING                                → UNCERTAIN  / 3
      more PARTIALLY_SUPPORTED than SUPPORTED     → UNCERTAIN  / 3
      ≥ 1 PARTIALLY_SUPPORTED, rest SUPPORTED     → PASS       / 4
      all SUPPORTED                               → PASS       / 5

    An EMPTY group is "this dimension was not probed". The summariser writes
    `score: null / NOT_ASSESSED` there, which `alan_track_scores` cannot hold
    (`score` is NOT NULL, `label` is one of three values the UI colours), so it
    is represented as UNCERTAIN / 3 / unclear — the same "too thin to call"
    state every earlier revision used, which raises no risk flag.
    """
    if not claims:
        return dict(T_UNCERTAIN)  # type: ignore[return-value]
    concerning = 0
    partial = 0
    supported = 0
    for c in claims:
        status = c.get("status")
        if status == "CONCERNING":
            concerning += 1
        elif status == "PARTIALLY_SUPPORTED":
            partial += 1
        else:
            supported += 1
    if concerning >= 2:
        return dict(T_CONCERNING)  # type: ignore[return-value]
    if concerning == 1:
        return dict(T_UNCERTAIN)  # type: ignore[return-value]
    if partial > supported:
        return dict(T_UNCERTAIN)  # type: ignore[return-value]
    if partial >= 1:
        return dict(T_PASS_WITH_GAP)  # type: ignore[return-value]
    return dict(T_PASS_CLEAN)  # type: ignore[return-value]


#: `communication_clarity`: CLEAR → 5, MIXED → 3, UNCLEAR → 2 (summariser).
TIERED_CLARITY_TO_DIMENSION: dict[str, TieredDimensionVerdict] = {
    "CLEAR": T_PASS_CLEAN,
    "MIXED": T_UNCERTAIN,
    "UNCLEAR": T_CONCERNING,
}


def dimension_for_stage_tiered(stage_id: Optional[str]) -> Optional[str]:
    """Stage → dimension for the summariser's (Oct 20 2026) group table, which
    is the SC-3.0 / SC-4.0 mapping again now that `timeline_consistency` has
    stayed retired:
      education*                                   → education
      employment*, chronology, employment*.timeline → employment
      projectFocus, roleCredibility,
      consistencyStressTest                        → role_credibility
      behavioralPlausibility                       → role_credibility (DISPLAY
                                                     only — see
                                                     TIERED_EXCLUDED_STAGES)
      jobSpecificFit                               → job_description_score

    Everything but `behavioralPlausibility` is exactly `dimension_for_stage`
    (SC-4.0), so that function is reused; the one difference is that SC-4.0
    gives behavioralPlausibility NO card (UNGROUPED_STAGES) while the brain's
    Oct 20 table shows it under role credibility. `candidateAddendum` keeps no
    card on either path (it is folded at depthBudget 0 and never reaches
    call 1 anyway). An unknown id is drift and rolls into roleCredibility
    rather than vanishing; `is_mapped_stage` reports it.
    """
    sid = js_trim(stage_id or "")
    if sid == "behavioralPlausibility":
        return "roleCredibility"
    return dimension_for_stage(sid)


class DerivedTieredDimensions(TypedDict):
    verdicts: dict[str, TieredDimensionVerdict]
    claimsByDimension: dict[str, list[dict[str, Any]]]
    #: Stage ids `dimension_for_stage_tiered` had to guess at. Telemetry only.
    unmappedStageIds: list[str]


def derive_tiered_dimensions(
    claim_assessments: Optional[list[dict[str, Any]]], clarity: Optional[str]
) -> DerivedTieredDimensions:
    """All five conversation dimensions from the claims + the derived clarity."""
    claims_by_dimension: dict[str, list[dict[str, Any]]] = {
        "education": [],
        "employment": [],
        "roleCredibility": [],
        "communicationClarity": [],
        "jobDescriptionScore": [],
    }
    unmapped: dict[str, None] = {}
    for claim in claim_assessments or []:
        stage_id = claim.get("stageId") or ""
        dim = dimension_for_stage_tiered(stage_id)
        if not dim:
            continue
        if not is_mapped_stage(stage_id):
            unmapped[stage_id] = None
        claims_by_dimension[dim].append(claim)
    return {
        "verdicts": {
            "education": derive_tiered_dimension_from_claims(claims_by_dimension["education"]),
            "employment": derive_tiered_dimension_from_claims(claims_by_dimension["employment"]),
            "roleCredibility": derive_tiered_dimension_from_claims(claims_by_dimension["roleCredibility"]),
            "jobDescriptionScore": derive_tiered_dimension_from_claims(claims_by_dimension["jobDescriptionScore"]),
            "communicationClarity": dict(TIERED_CLARITY_TO_DIMENSION.get(clarity or "") or T_UNCERTAIN),  # type: ignore[typeddict-item]
        },
        "claimsByDimension": claims_by_dimension,
        "unmappedStageIds": list(unmapped),
    }


__all__ = [
    "TierVerdict",
    "VERDICT_SEVERITY",
    "TierName",
    "TierResult",
    "max_severity",
    "skipped_tier",
    "CombinedVerdict",
    "combine_tiers",
    "TIERED_EXCLUDED_STAGES",
    "INCOMPLETE_TURN_COUNT",
    "IDENTITY_LOCK_SCORE",
    "LIVENESS_LOCK_SCORE",
    "LIVENESS_SOFT_LOCK_SCORE",
    "FAKE_CONCERN_COUNT",
    "SESSION_ASSIST_FAKE_COUNT",
    "CLARITY_UNCLEAR_COUNT",
    "ABANDON_RE",
    "is_explicit_abandonment",
    "RuleFire",
    "PreLlmArgs",
    "pre_llm_aggregate",
    "DerivedCommClarity",
    "CommClarityDerivation",
    "derive_comm_clarity",
    "TieredScorerFacts",
    "AggregateLocationOverride",
    "AggregateArgs",
    "DiscountedConcern",
    "TieredAggregateResult",
    "aggregate",
    "LocationBlockVerdict",
    "derive_location_block",
    "SessionAssistBlockVerdict",
    "derive_session_assist_block",
    "TieredDimensionVerdict",
    "derive_tiered_dimension_from_claims",
    "TIERED_CLARITY_TO_DIMENSION",
    "dimension_for_stage_tiered",
    "DerivedTieredDimensions",
    "derive_tiered_dimensions",
]
