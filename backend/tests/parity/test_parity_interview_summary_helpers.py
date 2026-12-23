"""Parity: InterviewSummaryService / RoutingEngineService helpers vs the TS.

Module-private TS functions (normaliseConcern, dedupeKeyConcerns,
mergeRiskFlags, snakeBlock) are exposed through `_bridge_ext.private_exports`;
private methods (brainClaimNarrative, tieredSummaryBlocks, domainNarrative,
avgResponseDelaySeconds, findPriorQuestion, RoutingEngine.evaluateRules) run on
`Object.create(Class.prototype)`. Hundreds of seeded random inputs + edge cases.
"""
from __future__ import annotations

import random
from types import SimpleNamespace

from buddy.services.buddy.interview_summary_service import (
    InterviewSummaryService,
    dedupe_key_concerns,
    merge_risk_flags,
    normalise_concern,
    snake_block,
)
from buddy.services.buddy.routing_engine_service import RoutingEngineService
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts

MOD = "server/services/alan/InterviewSummaryService"
PRIV = ["normaliseConcern", "dedupeKeyConcerns", "mergeRiskFlags", "snakeBlock"]

TOKENS = [
    "Missing", "evidence", "EVIDENCE", "for", "claimed", "role", "timeline", "gap", "  ", "\t", "\n",
    " ", " ", "﻿", "\x1c", "\x85", "!", "?", "-", "_", ".", "é", "É", "ß", "İ", "😀", "K",
    "K", "3.5", "C++", "",
]


def rand_str(rng: random.Random, n: int = 6) -> str:
    return "".join(rng.choice(TOKENS) + rng.choice(["", " "]) for _ in range(rng.randint(0, n)))


def rand_json(rng: random.Random, depth: int = 0):
    r = rng.random()
    if depth > 2 or r < 0.3:
        return rng.choice([None, True, False, 0, 1, 2.5, "", "x", "Hello World", [], {}])
    if r < 0.5:
        return [rand_json(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    keys = ["fooBar", "ipCountry", "a", "ABC", "x1Y2", "already_snake", "2", "10", "", "nestedObj", "listVal"]
    return {rng.choice(keys): rand_json(rng, depth + 1) for _ in range(rng.randint(0, 4))}


def _summary_proto(method: str, arg_lists: list[list]) -> list:
    return ts_call_batch_ext(MOD, f"proto:InterviewSummaryService.{method}", arg_lists)


def _py_summary() -> InterviewSummaryService:
    return object.__new__(InterviewSummaryService)


@requires_ts
def test_normalise_concern_matches_typescript() -> None:
    rng = random.Random(1)
    cases = [rand_str(rng, 10) for _ in range(500)] + ["", "  A  b  ", "﻿x﻿", "\x1cy\x1c", "KK"]
    ts = ts_call_batch_ext(MOD, "normaliseConcern", [[c] for c in cases], private_exports=PRIV)
    for c, t in zip(cases, ts):
        assert normalise_concern(c) == t, repr(c)


@requires_ts
def test_dedupe_key_concerns_matches_typescript() -> None:
    rng = random.Random(2)
    pool = ["Missing evidence for claimed role", "missing EVIDENCE", "Unclear timeline!", "gap", "", "  ", "!!",
            "role", "Timeline gap in 2019", "﻿", "Fresh concern"]
    cases = []
    for _ in range(400):
        kc = [rng.choice(pool + [rand_str(rng)]) for _ in range(rng.randint(0, 6))]
        tc = [rng.choice(pool + [rand_str(rng)]) for _ in range(rng.randint(0, 5))]
        cases.append([kc, tc])
    ts = ts_call_batch_ext(MOD, "dedupeKeyConcerns", cases, private_exports=PRIV)
    for c, t in zip(cases, ts):
        assert dedupe_key_concerns(*c) == t, c


@requires_ts
def test_merge_risk_flags_matches_typescript() -> None:
    rng = random.Random(3)
    flags = ["liveness_lock", "location_mismatch", "assist", "", "x"]
    cases = []
    for _ in range(300):
        rows = [{"flag": rng.choice(flags[:3]), "severity": "high", "detail": "d"} for _ in range(rng.randint(0, 3))]
        summ = [{"flag": rng.choice(flags), "severity": rng.choice(["low", "medium"]), "detail": rand_str(rng, 2)}
                for _ in range(rng.randint(0, 4))]
        cases.append([rows, summ])
    ts = ts_call_batch_ext(MOD, "mergeRiskFlags", cases, private_exports=PRIV)
    for c, t in zip(cases, ts):
        assert normalize(merge_risk_flags(*c)) == t, c


@requires_ts
def test_snake_block_matches_typescript() -> None:
    rng = random.Random(4)
    cases = [rand_json(rng) for _ in range(400)]
    cases = [c for c in cases if isinstance(c, dict)] + [
        {"locationAssessment": {"ipCountry": "IN", "deviceTZ": {"innerKey": [{"aB": 1}]}}},
        {"b": 1, "2": 2, "10": {"cD": 3}, "01": 4},
        {"empty": {}, "arr": [1, {"xY": 2}]},
    ]
    ts = ts_call_batch_ext(MOD, "snakeBlock", [[c] for c in cases], private_exports=PRIV)
    for c, t in zip(cases, ts):
        py = snake_block(c)
        assert normalize(py) == t, c
        assert list(py.keys()) == list(t.keys()), c  # Object.entries order


def _blobs(rng: random.Random) -> list:
    out = [None, {}, {"summaryNarrative": {}}, {"summaryNarrative": []}, {"summaryNarrative": "s"},
           {"summaryNarrative": 0}, {"summaryNarrative": {"keyHighlights": [" ", "﻿", "\x1c", "a", 1, None]}},
           {"m5Summary": {}}, {"m5Summary": []}, {"m5Summary": "x"}, {"m5Summary": {"locationAssessment": {}}},
           {"m5Summary": {"locationAssessment": "IN", "sessionAssistAssessment": [1, {"aB": 2}]}},
           {"m5Summary": {"riskFlags": [{"flag": "a", "severity": "", "detail": 0}, {"flag": "b", "severity": [],
                                                                                      "detail": {}}]}},
           {"domainAssessment": {}}, {"domainAssessment": []}, {"domainAssessment": "s"},
           {"domainAssessment": {"topConcerns": "ab😀"}},
           {"domainAssessment": {"topStrengths": "", "topConcerns": [], "decisionReason": []}},
           {"domainAssessment": {"topStrengths": None, "topConcerns": None, "decisionReason": "Weak"}}]
    keys = ["summaryNarrative", "m5Summary", "domainAssessment"]
    sub = ["keyHighlights", "keyConcerns", "reviewerFollowups", "locationAssessment", "sessionAssistAssessment",
           "reviewerNotes", "riskFlags", "topStrengths", "topConcerns", "decisionReason"]
    for _ in range(400):
        blob = {}
        for k in rng.sample(keys, rng.randint(0, 3)):
            if rng.random() < 0.25:
                blob[k] = rand_json(rng)
            else:
                inner = {}
                for s in rng.sample(sub, rng.randint(0, 5)):
                    if s == "riskFlags" and rng.random() < 0.7:
                        inner[s] = [rng.choice([None, "x", {"flag": rng.choice(["a", "b", 3])},
                                                {"flag": "c", "severity": rng.choice(["", None, "high", 0]),
                                                 "detail": rng.choice(["", None, "d", 0])}])
                                    for _ in range(rng.randint(0, 3))]
                    elif s in ("topConcerns", "topStrengths", "keyHighlights", "keyConcerns") and rng.random() < 0.7:
                        inner[s] = [rng.choice(["a", " ", "", "﻿", 3, None, "Unclear!"])
                                    for _ in range(rng.randint(0, 3))]
                    else:
                        inner[s] = rand_json(rng)
                blob[k] = inner
        out.append(blob)
    return out


def _cmp(ts_out, py_fn):
    try:
        py = py_fn()
    except Exception as e:  # noqa: BLE001
        assert isinstance(ts_out, dict) and "__error__" in ts_out, (ts_out, e)
        return
    assert normalize(py) == ts_out


@requires_ts
def test_narrative_sources_match_typescript() -> None:
    rng = random.Random(5)
    blobs = _blobs(rng)
    svc = _py_summary()
    for method, py_name in (("brainClaimNarrative", "_brain_claim_narrative"),
                            ("tieredSummaryBlocks", "_tiered_summary_blocks")):
        ts = _summary_proto(method, [[b] for b in blobs])
        for b, t in zip(blobs, ts):
            _cmp(t, lambda: getattr(svc, py_name)(b))
    for itype in ("domain_expertise_screen", "non_technical_authenticity_screen"):
        ts = _summary_proto("domainNarrative", [[{"interviewType": itype}, b] for b in blobs])
        for b, t in zip(blobs, ts):
            _cmp(t, lambda: svc._domain_narrative(SimpleNamespace(interview_type=itype), b))


def _turns(rng: random.Random) -> list[dict]:
    out, seq = [], 0
    for _ in range(rng.randint(0, 8)):
        seq += rng.choice([0, 1, 1, 2])  # duplicates exercise sort stability
        out.append({
            "role": rng.choice(["interviewer", "candidate"]),
            "sequenceNum": seq,
            "contentText": rng.choice([None, "", f"q{rng.randint(0, 99)}"]),
            "responseStartLatencyMs": rng.choice([None, 125, 135, 1005, 2015, 0, 3, rng.randint(0, 9999)]),
        })
    rng.shuffle(out) if rng.random() < 0.3 else None
    return out


def _ns(t: dict) -> SimpleNamespace:
    return SimpleNamespace(role=t["role"], sequence_num=t["sequenceNum"], content_text=t["contentText"],
                           response_start_latency_ms=t["responseStartLatencyMs"])


@requires_ts
def test_turn_helpers_match_typescript() -> None:
    rng = random.Random(6)
    cases = [_turns(rng) for _ in range(500)]
    cases += [[{"role": "candidate", "sequenceNum": 1, "contentText": None, "responseStartLatencyMs": ms}]
              for ms in (125, 135, 145, 155, 165, 175, 185, 195, 1125, 2675, 5)]
    svc = _py_summary()
    ts = _summary_proto("avgResponseDelaySeconds", [[c] for c in cases])
    for c, t in zip(cases, ts):
        assert normalize(svc._avg_response_delay_seconds([_ns(x) for x in c])) == t, c
    args = [[c, rng.randint(0, 12)] for c in cases]
    ts = _summary_proto("findPriorQuestion", args)
    for (c, seq), t in zip(args, ts):
        assert svc._find_prior_question([_ns(x) for x in c], seq) == t, (c, seq)


DIMS = ["identity_consistency", "liveness", "education", "employment", "job_description_score",
        "communication_clarity"]


@requires_ts
def test_evaluate_rules_matches_typescript() -> None:
    rng = random.Random(7)
    sev = ["low", "medium", "high"]
    statuses = ["verified", "likely_true", "unclear", "inconsistent", "high_risk"]
    cases = []
    for _ in range(800):
        cases.append([
            [{"severity": rng.choice(sev[:2] * 4 + sev)} for _ in range(rng.randint(0, 3))],
            [{"severity": rng.choice(sev[:2] * 6 + sev), "flag": "f"} for _ in range(rng.randint(0, 2))],
            [{"dimension": rng.choice(DIMS), "status": rng.choice(statuses[:3] * 5 + statuses),
              "score": rng.choice([round(rng.randint(0, 50) / 10, 1), 0.1, 0.2, 0.3, 2.45, 3.45, 2.5, 3.5])}
             for _ in range(rng.randint(0, 6))],
            [{"severity": rng.choice(sev[:2] * 4 + sev)} for _ in range(rng.randint(0, 2))],
        ])
    ts = ts_call_batch_ext("server/services/alan/RoutingEngineService", "proto:RoutingEngineService.evaluateRules",
                           cases)
    svc = object.__new__(RoutingEngineService)
    for c, t in zip(cases, ts):
        py_args = [[SimpleNamespace(**x) for x in group] for group in c]
        assert normalize(svc._evaluate_rules(*py_args)) == t, c
