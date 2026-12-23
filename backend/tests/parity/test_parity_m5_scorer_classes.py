"""Parity fuzz: the LLM-calling M5 scorer classes vs the Python port.

M5ClaimScorer, M5LightweightScorer, Scorer (SC-3.0) and CxScorer are run end
to end on BOTH sides with a fake BrainLlmClient
returning the same canned LLM text and a fake PromptStore. Compared per case:

  * the exact BrainCallArgs sent (model, system, user message BYTES,
    maxTokens, temperature, callType, promptId, sessionId);
  * the parsed + validated outcome object (or the thrown error message).

Canned outputs are generated from the zod schemas with the drift the LLMs
actually produce: snake_case keys, enum case/space/hyphen variants and
aliases, numbers-as-strings, nulls, single strings where lists are expected,
object-shaped bullets, dict-shaped track_scores, markdown fences, prose
around the JSON, trailing commas, and outright garbage.
"""
from __future__ import annotations

import copy
import json
import random
from typing import Any, Callable

from buddy.services.buddy.brain import m5_lightweight_scorer as lw
from buddy.services.buddy.brain.cx_scorer import CxScorer
from buddy.services.buddy.brain.m5_claim_scorer import M5ClaimScorer
from buddy.services.buddy.brain.scorer import Scorer
from tests.parity import m5_gen as g
from tests.parity.m5_bridge import js_normalize, py_run, ts_run
from tests.parity.ts_bridge import requires_ts

B = "server/services/alan/brain/"
N = 500


def _cmp_brain_calls(ts_calls: list[dict[str, Any]], py_calls: list[dict[str, Any]]) -> list[str]:
    if len(ts_calls) != len(py_calls):
        return [f"brain call count ts={len(ts_calls)} py={len(py_calls)}"]
    errs = []
    for t, p in zip(ts_calls, py_calls):
        for k, v in t.items():
            if js_normalize(p.get(k)) != v:
                errs.append(f"brain arg {k}: ts={v!r} py={p.get(k)!r}")
        for k, v in p.items():
            if k not in t and v is not None:
                errs.append(f"brain arg {k} only in python: {v!r}")
    return errs


def run_pair(module: str, ts_fn: str, py_factory: Callable[[Any, Any], Callable[..., Any]],
             cases: list[dict[str, Any]], compare_errors: bool = True) -> None:
    ts = ts_run(module, ts_fn, cases)
    mismatches = []
    ok = 0
    for case, t in zip(cases, ts):
        p = py_run(py_factory, case.get("setup"), *copy.deepcopy(case.get("args", [])))
        problems = _cmp_brain_calls(t.get("brainCalls", []), p.get("brainCalls", []))
        if "__error__" in t or "__error__" in p:
            if ("__error__" in t) != ("__error__" in p):
                problems.append(f"error mismatch ts={t.get('__error__', t.get('value'))!r} "
                                f"py={p.get('__error__', p.get('value'))!r}")
            elif compare_errors and t["__error__"] != p["__error__"]:
                problems.append(f"error text ts={t['__error__']!r} py={p['__error__']!r}")
        else:
            ok += 1
            if p["value"] != t["value"]:
                problems.append(f"value\n py={p['value']!r}\n ts={t['value']!r}")
        if problems:
            mismatches.append((case, problems))
    assert not mismatches, (
        f"{ts_fn}: {len(mismatches)}/{len(cases)} mismatches; first case={json.dumps(mismatches[0][0])[:1500]}\n"
        + "\n".join(mismatches[0][1])[:4000]
    )
    assert ok >= len(cases) // 4, f"{ts_fn}: only {ok}/{len(cases)} cases parsed successfully — generator too hostile"


# ─── canned-LLM-text helpers ──────────────────────────────────────────────


def variant(r: random.Random, s: str) -> str:
    """Case / spacing / separator drift the models produce for enum values."""
    choice = r.random()
    if choice < 0.4:
        return s
    if choice < 0.55:
        return s.lower()
    if choice < 0.7:
        return " " + s.title() + " "
    if choice < 0.8:
        return s.replace("_", " ")
    if choice < 0.9:
        return s.replace("_", "-")
    return s.upper()


def _drop_missing(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _drop_missing(x) for k, x in v.items() if x is not g.MISSING}
    if isinstance(v, list):
        return [_drop_missing(x) for x in v if x is not g.MISSING]
    return v


def wrap(r: random.Random, obj: Any) -> str:
    obj = _drop_missing(obj)
    body = json.dumps(obj, ensure_ascii=r.random() < 0.3, indent=r.choice([None, 2]))
    x = r.random()
    if x < 0.15:
        return "```json\n" + body + "\n```"
    if x < 0.25:
        return "Here is the JSON you asked for:\n" + body + "\nThanks."
    if x < 0.3 and body.endswith("}"):
        return body[:-1].rstrip() + ",}"  # trailing comma — repairable
    if x < 0.33:
        return body[: max(1, len(body) // 2)]  # truncated
    if x < 0.35:
        return r.choice(["", "not json", "[]", "null", '"str"', "42", "{}"])
    return body


def bullets(r: random.Random) -> Any:
    x = r.random()
    if x < 0.5:
        return [g.text(r, 1, 5) for _ in range(r.randint(0, 3))]
    if x < 0.6:
        return g.text(r, 1, 5)
    if x < 0.7:
        return None
    if x < 0.85:
        return [r.choice([{"text": g.text(r, 1, 3)}, {"quote": " q "}, {"foo": 1, "bar": [1, "é"]}, 5, True, None,
                          "", "  x  ", {"summary": ""}, {"evidence": "e", "text": "t"}]) for _ in range(r.randint(1, 3))]
    return {"text": "single obj"}


# ─── M5ClaimScorer ────────────────────────────────────────────────────────


def claim_llm_item(r: random.Random) -> dict[str, Any]:
    d: dict[str, Any] = {}
    g.put(d, "stage_id", r.choice(["employment0", "education0", "projectFocus", " chronology", "jobSpecificFit",
                                    "behavioralPlausibility"] * 4 + ["", g.MISSING] + ["roleCredibility"] * 12))
    g.put(d, "target_claim", r.choice([g.text(r, 1, 6), g.MISSING, None]))
    g.put(d, "claim_importance", r.choice([variant(r, "high"), "Medium", " low ", "critical", None, g.MISSING]))
    g.put(d, "status", r.choice([variant(r, "SUPPORTED"), variant(r, "PARTIALLY_SUPPORTED"), variant(r, "CONCERNING"),
                                 "Partial", "support", "concern", "Partially Supported", "PartiallySupported",
                                 "partial support", "bogus"] + ["CONCERNING", "SUPPORTED", "PARTIALLY_SUPPORTED"] * 12))
    g.put(d, "evidence_summary", r.choice([g.text(r, 0, 8), g.MISSING]))
    g.put(d, "reason_bullets", r.choice([[g.text(r, 1, 4)], [], g.MISSING]))
    g.put(d, "fraud_pattern", r.choice([variant(r, "WRONG_CLAIM"), "abusive language", "Abusive-Language",
                                        "impersonation", "none", "NO KNOWLEDGE", "relevance_violation", "weird", None,
                                        5, g.MISSING]))
    g.put(d, "clarity_status", r.choice(["clear", "Concerning", "partial", "supported", "concern", "MUDDY", None,
                                         g.MISSING, 0]))
    g.put(d, "clarity_reason", r.choice([g.text(r, 0, 4), None, g.MISSING]))
    return d


def claim_llm_output(r: random.Random) -> Any:
    if r.random() < 0.03:
        return {"track_scores": {"education": {}}, "final_verdict": "REAL"}  # SC-3.0 payload
    o: dict[str, Any] = {}
    g.put(o, "session_id", r.choice(["s1", g.MISSING] * 8 + [None]))
    g.put(o, "claim_assessments", [claim_llm_item(r) for _ in range(r.randint(0, 7))])
    g.put(o, "communication_clarity", r.choice([
        {"assessment": variant(r, r.choice(["CLEAR", "MODERATE", "MIXED", "UNCLEAR", "NOT_ASSESSED"])),
         "reason_bullets": [g.text(r, 1, 3)]},
        {"assessment": "great"}, {}, g.MISSING]))
    g.put(o, "job_fit", r.choice([
        {"rating": variant(r, r.choice(["STRONG_FIT", "PARTIAL_FIT", "WEAK_FIT", "NOT_ASSESSED"])),
         "summary": g.text(r, 0, 5), "strengths": [g.text(r, 1, 3)], "not_tested": []},
        {"rating": "excellent"}, g.MISSING]))
    g.put(o, "interview_completion", r.choice([
        {"status": variant(r, r.choice(["completed", "abandoned_by_candidate", "technical_failure"])),
         "reasoning": r.choice([None, g.text(r, 0, 5)])},
        {"status": "cut off"}, {"status": None}, g.MISSING]))
    g.put(o, "session_assist_assessment", r.choice([
        {"assessment": variant(r, r.choice(["likely", "possible", "no_signal"])),
         "pattern_occurrences": r.choice([0, 3, "2", " 4 ", 2.9, -1, "abc", "", None, "1e1", True, "0x2", "-0"]),
         "evidence_stages": r.choice([["employment0", " ", 5, ""], "employment0", None, []]),
         "reasoning": r.choice([None, "x"])},
        g.MISSING, {}]))
    g.put(o, "location_assessment", r.choice([
        {"location_mismatch": r.choice([True, False, "yes", "No", "1", 0, 2, None, "maybe", " TRUE "]),
         "canonical_signals": r.choice([{"resume": r.choice(["us", " in ", "USA", None, 5, "u s"]),
                                         "browser_tz_country": "IN", "candidate_stated": "ng"}] * 6 + [None, g.MISSING]),
         "reasoning": r.choice([None, "x", g.MISSING])},
        g.MISSING]))
    return o


def claim_scorer_args(r: random.Random) -> dict[str, Any]:
    a: dict[str, Any] = {
        "sessionId": "sess-" + str(r.randint(1, 50)),
        "userId": str(r.randint(1, 500)),
        "roleApplied": r.choice(["Backend Engineer", "Ingeniera de Datos", "数据工程师"]),
        "rationale": g.text(r, 0, 10),
        "claimThreads": [
            {"stageId": r.choice(g.STAGE_IDS[3:12]), "targetClaim": g.text(r, 1, 5),
             "claimImportance": r.choice(["high", "medium", "low"]), "depthBudget": r.choice([None, 1, 2, 4]),
             "primaryQuestion": g.text(r, 3, 8) + "?", "followUpQuestions": [g.text(r, 2, 5)],
             "candidateAnswers": [g.text(r, 0, 20)]}
            for _ in range(r.randint(0, 4))
        ],
        "trackChallengeId": r.choice([None, 77]),
    }
    g.put(a, "jobDescription", r.choice([None, g.MISSING, "", "Build APIs.\nUse Go."]))
    g.put(a, "resumeData", r.choice([None, g.MISSING, {"candidateName": "Ada", "employment": [], "x": 1.5}]))
    g.put(a, "locationSignals", r.choice([g.MISSING, None, {"resume_country": "US", "phone_country": None}]))
    g.put(a, "openingTurns", r.choice([g.MISSING, None, "", "Hi <|turn|> I am Ada"]))
    g.put(a, "maxTokens", r.choice([g.MISSING, None, 4096]))
    return a


@requires_ts
def test_m5_claim_scorer_score():
    r = random.Random(61)
    cases = [{"args": [claim_scorer_args(r)], "setup": {"brainText": wrap(r, claim_llm_output(r))}} for _ in range(N)]
    run_pair(B + "M5ClaimScorer", "proto:M5ClaimScorer.score", lambda b, s: M5ClaimScorer(b, s).score, cases)


@requires_ts
def test_m5_claim_scorer_user_message():
    r = random.Random(62)
    cases = [{"args": [claim_scorer_args(r)]} for _ in range(N)]
    run_pair(B + "M5ClaimScorer", "proto:M5ClaimScorer.buildUserMessage",
             lambda b, s: M5ClaimScorer(b, s)._build_user_message, cases)


# ─── M5LightweightScorer ──────────────────────────────────────────────────


def lightweight_llm_output(r: random.Random) -> Any:
    o: dict[str, Any] = {}
    g.put(o, "verdict", r.choice([variant(r, v) for v in ("FAKE", "UNCERTAIN", "CLEAN", "INCOMPLETE")]
                                 + ["real", None, 3, g.MISSING, " clean\n"]))
    g.put(o, "location_mismatch", r.choice([True, False, "yes", "no", "", "1", 0, 1, 0.5, None, "maybe", g.MISSING]))
    g.put(o, "candidate_stated_location", r.choice(["us", " IN ", "USA", "U1", None, 5, g.MISSING, "ß"]))
    g.put(o, "explicit_abandonment", r.choice([True, "TRUE", "No", None, g.MISSING]))
    g.put(o, "interview_completion", r.choice(["completed", "Cut Off", "cut-off", "candidate abandoned",
                                               " technical_failure ", "done", None, 7, g.MISSING,
                                               "cut off", "cut\x1coff"]))
    g.put(o, "reasoning", r.choice([" padded ", None, 5, g.MISSING, " x ", "\x1cy\x1c"]))
    return o


@requires_ts
def test_m5_lightweight_scorer_score():
    r = random.Random(63)
    cases = []
    for _ in range(N):
        args = {"sessionId": "s" + str(r.randint(1, 9)), "locationSignals": g.location_signals(r) or {},
                "openingTurns": g.text(r, 0, 10), "closingTurns": g.text(r, 0, 10),
                "candidateTurnCount": r.randint(0, 40), "trackChallengeId": r.choice([None, 3])}
        setup: dict[str, Any] = {"brainText": wrap(r, lightweight_llm_output(r))}
        if r.random() < 0.05:
            setup["prompt"] = None
        cases.append({"args": [args], "setup": setup})
    run_pair(B + "M5LightweightScorer", "proto:M5LightweightScorer.score",
             lambda b, s: lw.M5LightweightScorer(b, s).score, cases)


@requires_ts
def test_build_lightweight_user_message():
    r = random.Random(64)
    cases = []
    for _ in range(N):
        a: dict[str, Any] = {}
        g.put(a, "locationSignals", r.choice([g.location_signals(r), g.MISSING]))
        g.put(a, "openingTurns", r.choice([g.text(r, 0, 10), None, g.MISSING]))
        g.put(a, "closingTurns", r.choice([g.text(r, 0, 10), None, g.MISSING]))
        g.put(a, "candidateTurnCount", r.choice([0, 7, 2.5, None, g.MISSING]))
        cases.append({"args": [a]})
    run_pair(B + "M5LightweightScorer", "buildLightweightUserMessage", lambda b, s: lw.build_lightweight_user_message,
             cases)


# ─── Scorer (SC-3.0) ──────────────────────────────────────────────────────


def dim_verdict_llm(r: random.Random) -> dict[str, Any]:
    d: dict[str, Any] = {"label": r.choice([variant(r, "PASS"), "supported", "Concern", "UNCERTAIN", "concerning"])}
    g.put(d, "status", r.choice(["verified", "likelyTrue", "unclear", None, g.MISSING] * 6
                                + ["likely_true", "Likely True", "unverified", "high_risk", "bogus"]))
    g.put(d, "reason_bullets", r.choice([[g.text(r, 1, 3)], g.MISSING]))
    g.put(d, "evidence_question", r.choice([None, "q?", g.MISSING]))
    g.put(d, "score", r.choice([None, 0, 3, 4.5, 5, g.MISSING] * 6 + ["4", 6]))
    g.put(d, "summary", r.choice([g.text(r, 0, 5), g.MISSING]))
    g.put(d, "confidence", r.choice([0.7, g.MISSING] * 6 + ["high", "low"]))
    return d


def m5_llm_output(r: random.Random) -> Any:
    ts: dict[str, Any] = {k: dim_verdict_llm(r) for k in
                          ("education", "employment", "role_credibility", "communication_clarity",
                           "job_description_score")}
    for k in ("identity", "liveness"):
        g.put(ts, k, r.choice([g.MISSING, {"label": "pass", "score": 4, "confidence": r.choice([0.8] * 8 + ["medium"])},
                               {"score": 2, "status": "inconsistent", "summary": "s"}]))
    g.put(ts, "location", r.choice([g.MISSING, {"label": "Concerning", "status": "unclear"}, {}]))
    if r.random() < 0.02:
        ts.pop("education")
    o: dict[str, Any] = {
        "fraud_signals_found": r.choice([[], ["x"], g.MISSING]),
        "evidence_per_signal": r.choice([{}, {"x": "y"}, g.MISSING]),
        "track_scores": ts,
        "final_verdict": r.choice(["REAL", "FAKE", "UNCERTAIN", "INCOMPLETE"] * 6 + ["fake", " Uncertain ", "bogus"]),
        "final_verdict_confidence": r.choice([0.5, 1, 0.93, g.MISSING] * 4 + ["high", "low", "medium"]),
        "final_verdict_reason_bullets": [g.text(r, 1, 3)],
        "routing_decision": r.choice(["proceedToNextStage", "fraudOpsReview", "recruiterReview", "followupInterview"] * 6
                                     + ["fraud_ops_review", "Recruiter Review", "nope"]),
    }
    o = {k: v for k, v in o.items() if v is not g.MISSING}
    return o


def scorer_args(r: random.Random) -> dict[str, Any]:
    iv = g.integrity_verdict(r)
    return {
        "sessionId": "s" + str(r.randint(1, 99)),
        "claims": {"candidateName": "Ada", "appliedRole": r.choice(["SWE", None]), "identity": {"name": "Ada"},
                   "education": [{"school": "MIT"}],
                   "employment": [{"company": "Acme", "title": "Eng", "startDate": "2020-01", "endDate": None,
                                   "importance": "high", "extra": 1}] * r.randint(0, 2),
                   "credentials": [], "timelineFlags": r.choice([[], ["gap"]])},
        "transcript": g.text(r, 0, 30),
        "contradictions": [{"severity": "high", "summary": "s", "evidence": ["e"]}] * r.randint(0, 2),
        "identityIntegrityScore": {k: v for k, v in iv.items() if k != "label"},
        "livenessIntegrityScore": {k: v for k, v in g.integrity_verdict(r).items() if k != "label"},
        "identitySignals": g.identity_signals(r),
        "livenessSignals": {k: v for k, v in g.liveness_signals(r).items()},
        "perTurnEvidenceLog": [],
        "rationale": g.text(r, 0, 6),
        "locationSignals": {"resumeLocation": r.choice([None, "Lagos"]), "browserTimezone": "Africa/Lagos"},
        "trackChallengeId": r.choice([None, 5]),
        **({"jobDescription": r.choice([None, "JD"])} if r.random() < 0.5 else {}),
    }


@requires_ts
def test_scorer_score():
    r = random.Random(65)
    cases = [{"args": [scorer_args(r)], "setup": {"brainText": wrap(r, m5_llm_output(r))}} for _ in range(N)]
    run_pair(B + "Scorer", "proto:Scorer.score", lambda b, s: Scorer(b, s).score, cases)


# ─── CxScorer ─────────────────────────────────────────────────────────────


def cx_llm_output(r: random.Random) -> Any:
    dims = {k: r.choice([1, 3, 5, 4.5, 2, 1.5] * 6 + ["4", 0, 6]) for k in
            ("single_question", "follow_up_coherence", "transition_quality", "tone_safety", "question_length")}
    o: dict[str, Any] = {
        "candidate_experience_score": r.choice([1, 3.5, 5, 2, 4] * 4 + ["4", 0]),
        "label": r.choice(["Excellent", "Good", "Mixed", "Poor", "Bad"] * 4 + ["good", "POOR", "meh", " Mixed "]),
        "dimensions": dims,
        "compound_question_examples": r.choice([[], ["q1 and q2?"]]),
        "jarring_transition_examples": [],
        "worst_moment": r.choice([None, "x"]),
        "best_moment": r.choice([None, "y"]),
    }
    if r.random() < 0.1:
        o.pop("best_moment")
    return o


@requires_ts
def test_cx_scorer_score():
    r = random.Random(66)
    cases = [{"args": [{"sessionId": "s", "transcript": g.text(r, 0, 20), "trackChallengeId": r.choice([None, 1])}],
              "setup": {"brainText": wrap(r, cx_llm_output(r))}} for _ in range(N)]
    run_pair(B + "CxScorer", "proto:CxScorer.score", lambda b, s: CxScorer(b, s).score, cases)
