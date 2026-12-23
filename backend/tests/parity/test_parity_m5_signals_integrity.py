"""Parity fuzz: LocationSignals.ts, IdentityConsistencyScorer.ts, LivenessScorer.ts
(scorer + `livenessTriggerReason`) and CounterRules.ts vs the Python port.

Fixed seeds, >= 500 generated cases per function plus edge cases; the
ORIGINAL TypeScript runs under Node through tests/parity/m5_bridge.py.
"""
from __future__ import annotations

import copy
import random
from typing import Any, Callable

import pytest

from buddy.services.buddy.brain import counter_rules as cr
from buddy.services.buddy.brain.scoring import location_signals as ls
from buddy.services.buddy.brain.scoring.identity_consistency_scorer import IdentityConsistencyScorer
from buddy.services.buddy.brain.scoring import liveness_scorer as lv
from buddy.services.buddy.brain.scoring.liveness_scorer import LivenessScorer
from tests.parity import m5_gen as g
from tests.parity.m5_bridge import js_normalize, ts_const, ts_run
from tests.parity.ts_bridge import requires_ts

LOC = "server/services/alan/brain/scoring/LocationSignals"
IDENT = "server/services/alan/brain/scoring/IdentityConsistencyScorer"
LIVE = "server/services/alan/brain/scoring/LivenessScorer"
COUNTER = "server/services/alan/brain/CounterRules"
N = 600


def check(module: str, ts_fn: str, py_fn: Callable[..., Any], arg_lists: list[list[Any]]) -> int:
    ts = ts_run(module, ts_fn, [{"args": a} for a in arg_lists])
    errors = sum(1 for t in ts if "__error__" in t)
    assert errors < len(arg_lists) / 2, f"{ts_fn}: TS rejected {errors}/{len(arg_lists)} inputs — generator is off"
    mismatches = []
    for args, t in zip(arg_lists, ts):
        try:
            p: Any = {"value": js_normalize(py_fn(*copy.deepcopy(args)))}
        except Exception as e:  # noqa: BLE001
            p = {"__error__": f"{type(e).__name__}: {e}"}
        t = {k: v for k, v in t.items() if k != "brainCalls"}
        if "__error__" in t and "__error__" in p:
            continue
        if p != t:
            mismatches.append((args, p, t))
    assert not mismatches, (
        f"{ts_fn}: {len(mismatches)}/{len(arg_lists)} mismatches; first: "
        f"args={mismatches[0][0]!r}\n py={mismatches[0][1]!r}\n ts={mismatches[0][2]!r}"
    )
    return len(arg_lists)


def _strip_missing(v: Any) -> Any:
    return None if v is g.MISSING else v


# ─── LocationSignals ──────────────────────────────────────────────────────


@requires_ts
@pytest.mark.parametrize(
    "name", ["COUNTRY_NAMES", "US_STATES", "PHONE_CC_TO_ISO", "ISO_NUMERIC", "TURN_SEP", "OPENING_TURN_COUNT"]
)
def test_location_constants(name):
    py = getattr(ls, name)
    if isinstance(py, (set, frozenset)):
        py = sorted(py)
    assert js_normalize(py) == ts_const(LOC, name)


def _country_inputs(r: random.Random) -> list[list[Any]]:
    pool = [c for c in g.COUNTRY_RAW if c is not g.MISSING]
    pool += list(ls.COUNTRY_NAMES) + sorted(ls.US_STATES) + list(ls.ISO_NUMERIC) + ["  " + k.upper() + " " for k in ls.COUNTRY_NAMES]
    out = [[c] for c in pool]
    for _ in range(N):
        c = r.choice(pool)
        if isinstance(c, str) and r.random() < 0.5:
            c = r.choice(g._WS_POOL) + c + r.choice(g._WS_POOL)
        out.append([c])
    return out


@requires_ts
def test_country_normalisers():
    cases = _country_inputs(random.Random(21))
    check(LOC, "normalizeCountry", ls.normalize_country, cases)
    check(LOC, "strictCountryCode", ls.strict_country_code, cases)


@requires_ts
def test_country_from_ip_location():
    r = random.Random(22)
    pool = [_strip_missing(x) for x in g.LOCATIONS]
    cases = [[x] for x in pool]
    for _ in range(N):
        parts = [r.choice(["Lagos", "Austin", " TX", "Texas", "IN", "in", "Nigeria", "", " ", "fr ", "\x1cDE",
                           "United States", "U S", "ca", "Atlantis"]) for _ in range(r.randint(1, 4))]
        sep = r.choice([",", ", ", ", ", ",\x1c", " ,", ",\n"])
        cases.append([sep.join(parts) + r.choice(["", " ", "\n", " "])])
    check(LOC, "countryFromIpLocation", ls.country_from_ip_location, cases)


@requires_ts
def test_parse_phone_country_code():
    r = random.Random(23)
    cases = [[_strip_missing(p)] for p in g.PHONES]
    for _ in range(N):
        cc = r.choice(list(ls.PHONE_CC_TO_ISO) + ["999", "0", "12", "3"])
        cases.append([r.choice(["", "+", "++", "00", "0", " +"]) + cc + r.choice(["", " ", "-", "--"]) +
                      "".join(r.choice("0123456789 -") for _ in range(r.randint(0, 8)))])
    check(LOC, "parsePhoneCountryCode", ls.parse_phone_country_code, cases)


@requires_ts
def test_opening_closing_turns():
    r = random.Random(24)
    cases = []
    for _ in range(N):
        turns = [r.choice([g.text(r, 0, 6), None, "   ", " x ", "\x1c", 5]) for _ in range(r.randint(0, 12))]
        args: list[Any] = [turns]
        if r.random() < 0.4:
            args.append(r.choice([0, 1, 3, 6, 10, -2]))
        cases.append(args)
    check(LOC, "buildOpeningTurns", ls.build_opening_turns, cases)
    check(LOC, "buildClosingTurns", ls.build_closing_turns, cases)


@requires_ts
def test_build_behavioral_signals():
    r = random.Random(25)
    cases = [[g.behavioral_counts(r)] for _ in range(N)]
    check(LOC, "buildBehavioralSignals", ls.build_behavioral_signals, cases)


@requires_ts
def test_resume_and_phone_country_from_profile():
    r = random.Random(26)
    cases = [[_strip_missing(g.parsed_resume(r)), _strip_missing(r.choice(g.LOCATIONS))] for _ in range(N)]
    check(LOC, "resumeCountryFromProfile", ls.resume_country_from_profile, cases)
    check(LOC, "phoneCountryFromProfile", ls.phone_country_from_profile, [[c[0]] for c in cases])


@requires_ts
def test_build_tiered_location_signals():
    r = random.Random(27)
    cases = [[g.tiered_location_args(r)] for _ in range(N)]
    check(LOC, "buildTieredLocationSignals", ls.build_tiered_location_signals, cases)


# ─── Integrity scorers ────────────────────────────────────────────────────


@requires_ts
def test_identity_consistency_scorer():
    r = random.Random(31)
    cases = [[g.identity_signals(r)] for _ in range(N * 2)]
    check(IDENT, "proto:IdentityConsistencyScorer.score", IdentityConsistencyScorer().score, cases)


@requires_ts
def test_liveness_scorer():
    r = random.Random(32)
    cases = [[g.liveness_signals(r)] for _ in range(N * 2)]
    check(LIVE, "proto:LivenessScorer.score", LivenessScorer().score, cases)


# ─── CounterRules ─────────────────────────────────────────────────────────

_ROUTINGS = ["proceedToNextStage", "recruiterReview", "fraudOpsReview", "followupInterview"]
_VERDICTS = ["REAL", "UNCERTAIN", "FAKE", "INCOMPLETE"]


def _report(r: random.Random) -> dict[str, Any]:
    def dim() -> dict[str, Any]:
        return {"label": r.choice(["PASS", "UNCERTAIN", "CONCERNING"]), "score": r.choice([2, 3, 4, 5]),
                "status": "unclear", "reasonBullets": []}

    ts: dict[str, Any] = {
        "education": dim(), "employment": dim(), "roleCredibility": dim(),
        "communicationClarity": dim(), "jobDescriptionScore": dim(),
    }
    for k in ("identity", "liveness"):
        if r.random() < 0.9:
            v = g.integrity_verdict(r)
            v["label"] = r.choice(["PASS", "CONCERNING"])
            if r.random() < 0.05:
                v["score"] = None  # JS: null <= 2 is true
            elif r.random() < 0.03:
                del v["score"]  # JS: undefined <= 2 is false
            ts[k] = v
    return {
        "finalVerdict": r.choice(_VERDICTS),
        "routingDecision": r.choice(_ROUTINGS),
        "finalVerdictReasonBullets": [g.text(r, 1, 4) for _ in range(r.randint(0, 2))],
        "trackScores": ts,
    }


@requires_ts
def test_apply_counter_rules():
    r = random.Random(41)
    cases = []
    for _ in range(N * 2):
        ctx = r.choice([{}, {"verdictSource": "labels"}, {"verdictSource": "claimAggregate"},
                        {"verdictSource": "claimAggregate"}, {"verdictSource": None}])
        rep = _report(r)
        if ctx.get("verdictSource") == "labels" or not ctx.get("verdictSource"):
            rep["trackScores"]["identity"] = rep["trackScores"].get("identity") or g.integrity_verdict(r)
            rep["trackScores"]["liveness"] = rep["trackScores"].get("liveness") or g.integrity_verdict(r)
        cases.append([rep, ctx])
    check(COUNTER, "applyCounterRules", cr.apply_counter_rules, cases)


# ─── LivenessScorer.livenessTriggerReason ─────────────────────────────────
# (moved here from the retired M5SummaryWriter — upstream M5 v4 / SC-6.0)


@requires_ts
@pytest.mark.parametrize("name", ["LIVENESS_TRIGGER_SLOW_PCT"])
def test_liveness_trigger_constants(name):
    assert js_normalize(getattr(lv, name)) == ts_const(LIVE, name)


@requires_ts
def test_liveness_trigger_reason():
    r = random.Random(51)
    cases = []
    for _ in range(N * 2):
        d: dict[str, Any] = {}
        g.put(d, "slowResponseFraction7s", r.choice([0, 0.5, 0.695, 0.7, 0.705, 0.6949, 0.995, 1, None, g.MISSING,
                                                     0.645, 0.655, r.random()]))
        g.put(d, "numTurns", r.choice([0, 1, 5, 10, None, g.MISSING]))
        for k in ("tabSwitchCount", "fullscreenExitCount", "externalScreenCount", "avFailureCount"):
            g.put(d, k, r.choice([0, 0, 1, 2, 0.5, None, g.MISSING]))
        g.put(d, "multipleFacesSeen", r.choice([True, False, None, g.MISSING]))
        g.put(d, "virtualBackgroundActive", r.choice([True, False, None, g.MISSING]))
        cases.append([d])
    check(LIVE, "livenessTriggerReason", lv.liveness_trigger_reason, cases)

