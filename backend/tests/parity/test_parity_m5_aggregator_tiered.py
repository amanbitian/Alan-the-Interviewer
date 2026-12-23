"""Parity fuzz: brain/scoring/M5Aggregator.ts + M5TieredRules.ts vs the Python port.

Every exported pure function is driven with >= 500 fixed-seed random inputs
(built from the claimScore / score zod shapes, including missing / null /
whitespace-padded / unicode fields) plus hand-picked edge cases, and the
Python result must equal what the ORIGINAL TypeScript returns under Node.
"""
from __future__ import annotations

import random
from typing import Any, Callable

import pytest

from buddy.services.buddy.brain.scoring import m5_aggregator as agg
from buddy.services.buddy.brain.scoring import m5_tiered_rules as tr
from tests.parity import m5_gen as g
from tests.parity.m5_bridge import js_normalize, ts_const, ts_run
from tests.parity.ts_bridge import requires_ts

AGG = "server/services/alan/brain/scoring/M5Aggregator"
TIERED = "server/services/alan/brain/scoring/M5TieredRules"
N = 600


def check(module: str, ts_fn: str, py_fn: Callable[..., Any], arg_lists: list[list[Any]]) -> int:
    ts = ts_run(module, ts_fn, [{"args": a} for a in arg_lists])
    mismatches = []
    for args, t in zip(arg_lists, ts):
        try:
            p: Any = {"value": js_normalize(py_fn(*args))}
        except Exception as e:  # noqa: BLE001
            p = {"__error__": f"{type(e).__name__}: {e}"}
        t = {k: v for k, v in t.items() if k != "brainCalls"}
        if "__error__" in t and "__error__" in p:
            continue  # both reject the input
        if p != t:
            mismatches.append((args, p, t))
    assert not mismatches, (
        f"{ts_fn}: {len(mismatches)}/{len(arg_lists)} mismatches; first: "
        f"args={mismatches[0][0]!r}\n py={mismatches[0][1]!r}\n ts={mismatches[0][2]!r}"
    )
    return len(arg_lists)


def rng(seed: int) -> random.Random:
    return random.Random(seed)


# ─── M5Aggregator ─────────────────────────────────────────────────────────


@requires_ts
def test_importance_of():
    r = rng(1)
    cases = [[sid, g.depth_by_stage(r)] for sid in g.STAGE_IDS for _ in range(20)]
    cases += [[g.random_stage(r), {}] for _ in range(100)]
    cases += [["employment0", {"employment0": d}] for d in g.DEPTHS] + [["x", {}]]
    check(AGG, "importanceOf", agg.importance_of, cases)


@requires_ts
def test_depth_by_stage_from_plan():
    r = rng(2)
    cases = [[g.plan(r)] for _ in range(N)] + [[None], [{}], [{"stages": []}]]
    check(AGG, "depthByStageFromPlan", agg.depth_by_stage_from_plan, cases)


# `aggregateVerdict`, `deriveDimensionFromClaims`, `deriveConversationDimensions`
# and `CLARITY_TO_DIMENSION` (the SC-4.0 verdict path) were retired upstream
# with M5 v4 / SC-6.0 and no longer exist in M5Aggregator.ts.


@requires_ts
def test_dimension_mapping_functions():
    extra = [None, "education", "employmentX", "educationSkim", "  ", " closing ", "opening\t"]
    r = rng(13)
    cases = [[s] for s in g.STAGE_IDS + extra] + [[g.random_stage(r)] for _ in range(N)]
    check(AGG, "dimensionForStage", agg.dimension_for_stage, cases)
    check(AGG, "isMappedStage", agg.is_mapped_stage, cases)
    check(AGG, "isClaimThreadStage", agg.is_claim_thread_stage, cases)


@requires_ts
def test_claim_mean_score():
    r = rng(4)
    cases = [[g.claims(r)] for _ in range(N)] + [[[]], [None]]
    check(AGG, "claimMeanScore", agg.claim_mean_score, cases)
    # rounding edge: means that land on x.x5 in binary
    edge = [[[{"status": s} for s in combo]] for combo in (
        ["SUPPORTED", "CONCERNING", "CONCERNING"], ["PARTIALLY_SUPPORTED"] * 2 + ["SUPPORTED"] * 5,
        ["SUPPORTED"] * 7 + ["CONCERNING"], ["PARTIALLY_SUPPORTED", "CONCERNING"] * 3 + ["SUPPORTED"],
    )]
    check(AGG, "claimMeanScore", agg.claim_mean_score, edge)


# ─── M5TieredRules ────────────────────────────────────────────────────────


@requires_ts
def test_max_severity_and_combine_tiers():
    r = rng(6)
    tiers = [[[g.tier_result(r) for _ in range(r.randint(1, 4))]] for _ in range(N)]
    check(TIERED, "combineTiers", tr.combine_tiers, tiers)
    sev = [[[t["verdict"] for t in ts[0]]] for ts in tiers] + [[[]], [[None, "REAL"]]]
    check(TIERED, "maxSeverity", tr.max_severity, sev)


@requires_ts
def test_is_explicit_abandonment():
    r = rng(7)
    cases = [[g.completion(r)] for _ in range(N)]
    cases = [[None if c is g.MISSING else c] for [c] in cases]
    cases += [[{"reasoning": t}] for t in g.ABANDON_TEXTS]
    check(TIERED, "isExplicitAbandonment", tr.is_explicit_abandonment, cases)


@requires_ts
def test_pre_llm_aggregate():
    r = rng(8)
    cases = []
    for _ in range(N):
        a: dict[str, Any] = {}
        g.put(a, "identityScore", r.choice(g.SCORES))
        g.put(a, "livenessScore", r.choice(g.SCORES))
        g.put(a, "candidateTurnCount", r.choice([None, g.MISSING, 0, 3, 6, 6.5, 7, 20]))
        g.put(a, "behavioral", g.behavioral_signals(r))
        cases.append([a])
    check(TIERED, "preLlmAggregate", tr.pre_llm_aggregate, cases)


@requires_ts
def test_derive_comm_clarity():
    r = rng(9)
    cases = [[g.claims(r, 8)] for _ in range(N)] + [[[]], [None]]
    check(TIERED, "deriveCommClarity", tr.derive_comm_clarity, cases)


def _facts(r: random.Random) -> dict[str, Any]:
    f: dict[str, Any] = {}
    g.put(f, "claimAssessments", g.claims(r) if r.random() < 0.95 else r.choice([g.MISSING, None, []]))
    g.put(f, "interviewCompletion", g.completion(r))
    g.put(f, "sessionAssistAssessment", g.session_assist(r))
    g.put(f, "locationAssessment", g.location_assessment(r))
    return f


@requires_ts
def test_aggregate():
    r = rng(10)
    cases = []
    for _ in range(N * 2):
        a: dict[str, Any] = {
            "facts": _facts(r),
            "depthByStage": g.depth_by_stage(r),
        }
        g.put(a, "identityScore", r.choice(g.SCORES + [3, 4, 5] * 3))
        g.put(a, "livenessScore", r.choice(g.SCORES + [3, 4, 5] * 3))
        g.put(a, "behavioral", g.behavioral_signals(r))
        g.put(a, "locationSignals", g.location_signals(r))
        cases.append([a])
    check(TIERED, "aggregate", tr.aggregate, cases)


@requires_ts
def test_derive_location_and_session_assist_blocks():
    r = rng(11)
    la = []
    for _ in range(N):
        x = g.location_assessment(r)
        la.append([x if isinstance(x, dict) else {}])
    check(TIERED, "deriveLocationBlock", tr.derive_location_block, la)
    sa = []
    for _ in range(N):
        x = g.session_assist(r)
        sa.append([x if isinstance(x, dict) else {}])
    check(TIERED, "deriveSessionAssistBlock", tr.derive_session_assist_block, sa)


@requires_ts
def test_tiered_dimensions():
    r = rng(12)
    cases = [[g.claims(r)] for _ in range(N)] + [[[]], [None]]
    check(TIERED, "deriveTieredDimensionFromClaims", tr.derive_tiered_dimension_from_claims, cases)
    clar = ["CLEAR", "MIXED", "UNCLEAR", "MODERATE", None, "x"]
    cases2 = [[g.claims(r), r.choice(clar)] for _ in range(N)]
    check(TIERED, "deriveTieredDimensions", tr.derive_tiered_dimensions, cases2)
    check(TIERED, "dimensionForStageTiered", tr.dimension_for_stage_tiered,
          [[s] for s in g.STAGE_IDS + [None]] + [[g.random_stage(r)] for _ in range(N)])


@requires_ts
@pytest.mark.parametrize(
    "module,name",
    [(TIERED, n) for n in ["VERDICT_SEVERITY", "TIERED_EXCLUDED_STAGES", "INCOMPLETE_TURN_COUNT",
                           "IDENTITY_LOCK_SCORE", "LIVENESS_LOCK_SCORE", "LIVENESS_SOFT_LOCK_SCORE",
                           "FAKE_CONCERN_COUNT", "SESSION_ASSIST_FAKE_COUNT", "CLARITY_UNCLEAR_COUNT",
                           "TIERED_CLARITY_TO_DIMENSION"]]
    + [(AGG, n) for n in ["DEPTH_TO_IMPORTANCE", "COUNTING_IMPORTANCES", "UNDECLARED_DEPTH_IMPORTANCE",
                          "VERDICT_EXCLUDED_STAGES", "VERDICT_EXCLUDED_DIMENSIONS", "UNGROUPED_STAGES"]],
)
def test_constants_match(module, name):
    py = getattr(agg if module == AGG else tr, name)
    if isinstance(py, (set, frozenset)):
        py = sorted(py)
    assert js_normalize(py) == ts_const(module, name)
