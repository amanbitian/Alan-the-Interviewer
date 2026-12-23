"""Parity: BrainScoringPipeline.ts module helpers vs brain_scoring_pipeline.py.

Only `buildIdentitySignals` is exported in TS; every other helper is
module-private and is reached through `_bridge_ext.private_exports` (a copy of
the TS file with `export { ... }` appended — the original is untouched).
`countryCodeFromLocation` comes from server/services/utils/geoip.

Hundreds of seeded random inputs per function plus hand-picked edge cases
(JS-vs-Python whitespace, UTF-16 lengths, empty objects, number formatting).
"""
from __future__ import annotations

import random
from decimal import Decimal
from types import SimpleNamespace

import pytest

from buddy.services.buddy import brain_scoring_pipeline as P
from buddy.services.buddy.types.enums import TrackDimension
from tests.parity._bridge_ext import ts_call_batch_ext
from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch

MOD = "server/services/alan/BrainScoringPipeline"
PRIV = [
    "hasResumeSubstance",
    "composeTieredReport",
    "deterministicTieredReason",
    "claimDerivedBullets",
    "claimDerivedSummary",
    "claimDerivedNarrative",
    "composeFinalReportBlob",
    "withoutKeys",
    "fallbackHighlights",
    "fallbackConcerns",
    "fallbackFollowups",
    "claimHeadline",
    "makeTrackRow",
    "makeIntegrityTrackRow",
    "__indexPlanStagesObj",
    "readBranch",
    "readString",
    "precedingInterviewerQuestion",
    "inferGateState",
    "stringField",
    "numberField",
    "claimImportance",
    "extractCandidateName",
    "composeScoreReport",
    "resolveIntegrityDimension",
    "coefficientOfVariation",
    "defaultCandidateExperience",
]
# indexPlanStages returns a Map; expose an Object view of it for JSON transport.
PATCHES = [
    ("import { v4 as uuidv4 } from 'uuid';", "const uuidv4 = () => 'id';"),
    (
        "function coefficientOfVariation(",
        "function __indexPlanStagesObj(p: any) { return Object.fromEntries(indexPlanStages(p)); }\n"
        "function coefficientOfVariation(",
    )
]

WS = ["", " ", "\t", "\n", "﻿", "\x1c", "\x85", " ", " ", "　"]
WORDS = ["Built", "Kafka", "pipeline", "at Acme", "MSc", "😀", "é", "ß", "C++", "3.5", "x: y", "—", "Senior"]
STATUSES = ["SUPPORTED", "PARTIALLY_SUPPORTED", "CONCERNING", "NOT_ASSESSED"]
LABELS = ["PASS", "UNCERTAIN", "CONCERNING"]
DIMS = ["education", "employment", "roleCredibility", "communicationClarity", "jobDescriptionScore"]


def rstr(rng: random.Random, n: int = 4) -> str:
    if rng.random() < 0.15:  # whitespace-only (JS and Python disagree on some)
        return "".join(rng.choice(WS) for _ in range(rng.randint(1, 3)))
    out = ""
    for _ in range(rng.randint(0, n)):
        out += rng.choice(WS) + rng.choice(WORDS) + rng.choice(WS + [" "])
    return out


def rclaim(rng: random.Random) -> dict:
    return {
        "stageId": rng.choice(["edu1", "emp1", "role1", "", "candidateAddendum", rstr(rng, 1)]),
        "targetClaim": rstr(rng, 3),
        "status": rng.choice(STATUSES),
        "reasonBullets": [rstr(rng, 2) for _ in range(rng.randint(0, 3))],
        "evidenceSummary": rstr(rng, 3),
        "importance": rng.choice(["high", "medium", "low"]),
    }


def rclaims(rng: random.Random, k: int = 5) -> list:
    return [rclaim(rng) for _ in range(rng.randint(0, k))]


def rscore(rng: random.Random):
    return rng.choice([1, 2, 3, 4, 5, 2.5, 3.0, 4.75, None])


def rinteg(rng: random.Random) -> dict:
    return {
        "label": rng.choice(LABELS),
        "reasonBullets": [rstr(rng, 2) for _ in range(rng.randint(0, 2))],
        "score": rng.choice([1, 2, 3, 4, 5]),
        "status": rng.choice(["verified", "unclear", "inconsistent"]),
        "confidence": rng.choice([0.5, 0.1235, 0.9995, 0.0005, 1, 0.3125, 0.6665]),
        "summary": rstr(rng, 3),
        "topEvidence": [rstr(rng, 2) for _ in range(rng.randint(0, 2))],
        "topConcerns": [rstr(rng, 2) for _ in range(rng.randint(0, 2))],
        "appliedRules": [{"rule": "r", "effect": "e"}] if rng.random() < 0.5 else [],
    }


def rscore_result(rng: random.Random) -> dict:
    d = rinteg(rng)
    d.pop("label")
    d.pop("reasonBullets")
    return d


def rprose(rng: random.Random):
    if rng.random() < 0.3:
        return None
    p = {
        "reasonBullets": [rstr(rng, 2) for _ in range(rng.randint(0, 3))],
        "summary": rng.choice([rstr(rng, 3), None, "", "  "]),
        "topEvidence": [rstr(rng, 1) for _ in range(rng.randint(0, 2))],
        "topConcerns": [rstr(rng, 1) for _ in range(rng.randint(0, 2))],
        "evidenceQuestion": rng.choice([None, rstr(rng, 2), ""]),
    }
    return p


def rdimensions(rng: random.Random) -> dict:
    verdicts = {d: {"label": rng.choice(LABELS), "status": rng.choice(["verified", "unclear"]), "score": rscore(rng)} for d in DIMS}
    cbd = {}
    for d in DIMS:
        if rng.random() < 0.7:
            cbd[d] = rclaims(rng, 3)
    return {"verdicts": verdicts, "claimsByDimension": cbd, "unmappedStageIds": []}


def rcompose_args(rng: random.Random, tiered: bool) -> dict:
    nbd = {}
    for d in DIMS:
        p = rprose(rng)
        if p is not None:
            nbd[d] = p
    pq = {d: rstr(rng, 2) for d in DIMS if rng.random() < 0.5}
    args = {
        "dimensions": rdimensions(rng),
        "narrativeByDimension": nbd,
        "primaryQuestionByDimension": pq,
        "identity": rinteg(rng),
        "liveness": rinteg(rng),
        "fraudSignalsFound": [rstr(rng, 1)] if rng.random() < 0.3 else [],
        "evidencePerSignal": {"a": "b"} if rng.random() < 0.3 else {},
        "recommendationReason": rstr(rng, 3),
    }
    if tiered:
        args["combined"] = {"finalVerdict": rng.choice(["REAL", "FAKE", "UNCERTAIN", "INCOMPLETE"]), "routingDecision": "recruiterReview"}
    else:
        args["aggregate"] = {"finalVerdict": rng.choice(["REAL", "FAKE", "UNCERTAIN"]), "routingDecision": "fraudOpsReview"}
    return args


def _py(fn, *args):
    try:
        return normalize(fn(*args))
    except Exception as e:  # noqa: BLE001
        return {"__error__": type(e).__name__}


def _check(name: str, ts_out: list, py_out: list, cases: list) -> None:
    assert len(ts_out) == len(py_out)
    errors = sum(1 for t in ts_out if isinstance(t, dict) and "__error__" in t)
    assert errors < max(1, len(ts_out)) or len(ts_out) <= 2, (name, "every TS call threw", ts_out[:1])
    for case, t, p in zip(cases, ts_out, py_out):
        if isinstance(t, dict) and "__error__" in t:
            assert isinstance(p, dict) and "__error__" in p, (name, case, t, p)
            continue
        assert p == t, (name, case)


def _ts(fn: str, arg_lists: list) -> list:
    return ts_call_batch_ext(MOD, fn, arg_lists, private_exports=PRIV, source_patches=PATCHES)


def _drop_id(row):
    if isinstance(row, dict):
        row = dict(row)
        row.pop("id", None)
    return row


@requires_ts
def test_compose_reports_match_typescript() -> None:
    rng = random.Random(11)
    # (`composeClaimAggregateReport` was retired upstream with the SC-4.0 path.)
    ts_fn, py_fn = "composeTieredReport", P.compose_tiered_report
    cases = [rcompose_args(rng, True) for _ in range(600)]
    _check(ts_fn, _ts(ts_fn, [[c] for c in cases]), [_py(py_fn, c) for c in cases], cases)

    # composeFinalReportBlob / withoutKeys — the blob the scorecard is written over.
    blob_cases = []
    for c in cases[:300]:
        report = _py(py_fn, c)
        extras = rng.choice(
            [
                {},
                {"tiered": {"x": 1}, "claimAssessments": []},
                {"claimAssessments": [], "summaryNarrative": {"keyConcerns": []}},
                {"tiered": {}, "tier4": {"overallVerdict": "REAL"}},
                {"tiered": {}, "locationV2": {"problem": None}, "summaryNarrative": 1},
                {"scorecard": {"overview": {}}, "finalVerdict": "SHADOWED", "counterRulesApplied": "shadowed"},
            ]
        )
        rules = [{"rule": rstr(rng, 1), "effect": rstr(rng, 2)} for _ in range(rng.randint(0, 3))]
        blob_cases.append([report, rules, extras])
    _check(
        "composeFinalReportBlob",
        _ts("composeFinalReportBlob", blob_cases),
        [_py(P.compose_final_report_blob, *c) for c in blob_cases],
        blob_cases,
    )
    wk_cases = [[_py(P.compose_final_report_blob, *c), rng.choice([["summaryNarrative"], [], ["tiered", "nope"]])] for c in blob_cases]
    _check("withoutKeys", _ts("withoutKeys", wk_cases), [_py(P.without_keys, *c) for c in wk_cases], wk_cases)


@requires_ts
def test_narrative_and_reason_helpers_match_typescript() -> None:
    rng = random.Random(12)
    claim_lists = [rclaims(rng, 6) for _ in range(400)] + [[], [rclaim(rng) for _ in range(9)]]
    for ts_fn, py_fn in (
        ("fallbackHighlights", P.fallback_highlights),
        ("fallbackConcerns", P.fallback_concerns),
        ("fallbackFollowups", P.fallback_followups),
    ):
        _check(ts_fn, _ts(ts_fn, [[c] for c in claim_lists]), [_py(py_fn, c) for c in claim_lists], claim_lists)

    singles = [c for cl in claim_lists for c in cl][:600]
    _check("claimHeadline", _ts("claimHeadline", [[c] for c in singles]), [_py(P.claim_headline, c) for c in singles], singles)

    narr_cases = [[cl, rng.choice(["REAL", "FAKE", "UNCERTAIN", "INCOMPLETE"])] for cl in claim_lists]
    _check(
        "claimDerivedNarrative",
        _ts("claimDerivedNarrative", narr_cases),
        [_py(P.claim_derived_narrative, *c) for c in narr_cases],
        narr_cases,
    )

    bullet_cases = [
        [rng.choice(DIMS), cl, {"label": rng.choice(LABELS), "score": rscore(rng)}] for cl in claim_lists
    ]
    _check(
        "claimDerivedBullets",
        _ts("claimDerivedBullets", bullet_cases),
        [_py(P.claim_derived_bullets, *c) for c in bullet_cases],
        bullet_cases,
    )
    summ_cases = [[rng.choice(DIMS), cl] for cl in claim_lists]
    _check(
        "claimDerivedSummary",
        _ts("claimDerivedSummary", summ_cases),
        [_py(P.claim_derived_summary, *c) for c in summ_cases],
        summ_cases,
    )

    tier_cases = []
    for cl in claim_lists:
        combined = {
            "finalVerdict": rng.choice(["REAL", "FAKE", "UNCERTAIN", "INCOMPLETE"]),
            "finalTier": rng.choice(["tier1", "tier2", "tier3"]),
            "finalTrigger": rstr(rng, 2),
            "routingDecision": "recruiterReview",
        }
        tier3 = {"tier": "tier3", "verdict": "UNCERTAIN", "trigger": rstr(rng, 2), "rule": rng.choice([None, "", "HL1", "noEvidence"]), "latencyMs": 0}
        ar = rng.choice([None, {"countingConcernStageIds": [rstr(rng, 1) for _ in range(rng.choice([0, 1, 2]))]}])
        tier_cases.append([combined, tier3, ar, cl])
    _check(
        "deterministicTieredReason",
        _ts("deterministicTieredReason", tier_cases),
        [_py(P.deterministic_tiered_reason, *c) for c in tier_cases],
        tier_cases,
    )


@requires_ts
def test_track_rows_match_typescript() -> None:
    rng = random.Random(13)
    dims = [d.value for d in TrackDimension]
    conv_cases = []
    for _ in range(300):
        p = rprose(rng) or {}
        entry = {
            "label": rng.choice(LABELS),
            "status": "verified",
            "score": rscore(rng),
            "reasonBullets": p.get("reasonBullets", []),
            "summary": rng.choice([rstr(rng, 2), ""]),
            "topEvidence": p.get("topEvidence", []),
            "topConcerns": p.get("topConcerns", []),
            "evidenceQuestion": rng.choice([None, "", rstr(rng, 2)]),
        }
        conv_cases.append(["sess-1", rng.choice(dims), entry])
    ts_out = [_drop_id(r) for r in _ts("makeTrackRow", conv_cases)]
    py_out = [_drop_id(_py(P.make_track_row, s, TrackDimension(d), e)) for s, d, e in conv_cases]
    _check("makeTrackRow", ts_out, py_out, conv_cases)

    integ_cases = [["sess-2", rng.choice(dims), rinteg(rng)] for _ in range(300)]
    # toFixed(3) ties (0.0005, 0.9995, 0.1235, 0.6665) are in the confidence pool.
    ts_out = [_drop_id(r) for r in _ts("makeIntegrityTrackRow", integ_cases)]
    py_out = [_drop_id(_py(P.make_integrity_track_row, s, TrackDimension(d), e)) for s, d, e in integ_cases]
    _check("makeIntegrityTrackRow", ts_out, py_out, integ_cases)


def _rplan(rng: random.Random):
    r = rng.random()
    if r < 0.1:
        return rng.choice([None, [], "x", {}, {"stages": {}}, {"stages": None}])
    stages = []
    for _ in range(rng.randint(0, 5)):
        k = rng.random()
        if k < 0.1:
            stages.append(rng.choice([None, [], "s", 0, {}]))
            continue
        st = {"stageId": rng.choice(["edu1", "emp1", "", 5, None, "role1"])}
        for key in ("stageLabel", "targetClaim", "evidenceObjective", "minimumSufficientEvidence", "primaryQuestion"):
            if rng.random() < 0.6:
                st[key] = rng.choice([rstr(rng, 2), "", 3, None])
        if rng.random() < 0.5:
            st["branches"] = rng.choice(
                [
                    {"vague": {"evidenceObjective": rstr(rng, 1)}, "deep": "plain string", "empty": {}},
                    [{"evidenceObjective": "arr0"}, "s"],
                    "notobj",
                    None,
                    {},
                ]
            )
        stages.append(st)
    return {"stages": stages, "rationale": rng.choice([rstr(rng, 2), 5, None])}


@requires_ts
def test_plan_readers_match_typescript() -> None:
    rng = random.Random(14)
    plans = [_rplan(rng) for _ in range(400)]
    _check("indexPlanStages", _ts("__indexPlanStagesObj", [[p] for p in plans]), [_py(P.index_plan_stages, p) for p in plans], plans)

    stages = [s for p in plans if isinstance(p, dict) and isinstance(p.get("stages"), list) for s in p["stages"] if isinstance(s, dict)]
    rb = [[s, rng.choice(["vague", "deep", "empty", "0", "1", "missing", "constructorX"])] for s in stages[:500]]
    _check("readBranch", _ts("readBranch", rb), [_py(P.read_branch, *c) for c in rb], rb)
    sources = [rng.choice([None, {}, [], s, {"k": "v"}, {"k": 3}]) for s in stages[:400]]
    rs = [[src, rng.choice(["stageLabel", "targetClaim", "k", "0"])] for src in sources]
    _check("readString", _ts("readString", rs), [_py(P.read_string, *c) for c in rs], rs)


def _turn_ts(role: str, text):
    return {"role": role, "contentText": text}


def _turn_py(t: dict):
    return SimpleNamespace(role=t["role"], content_text=t["contentText"])


@requires_ts
def test_small_helpers_match_typescript() -> None:
    rng = random.Random(15)
    # precedingInterviewerQuestion
    cases = []
    for _ in range(300):
        turns = [_turn_ts(rng.choice(["interviewer", "candidate", "system"]), rng.choice([rstr(rng, 2), None, ""])) for _ in range(rng.randint(1, 6))]
        cases.append([turns, rng.randrange(len(turns))])
    ts_out = _ts("precedingInterviewerQuestion", cases)
    py_out = [_py(P.preceding_interviewer_question, [_turn_py(t) for t in turns], i) for turns, i in cases]
    _check("precedingInterviewerQuestion", ts_out, py_out, cases)

    gs = [[c] for c in [None, "", "specific", "vague", "Specific", "evasive", "nonSpecific"]]
    _check("inferGateState", _ts("inferGateState", gs), [_py(P.infer_gate_state, *c) for c in gs], gs)

    ci = [[c] for c in [None, "", "high", "medium", "low", "HIGH", "critical", "exclude"]]
    _check("claimImportance", _ts("claimImportance", ci), [_py(P.claim_importance, *c) for c in ci], ci)

    vals = [None, "", "abc", "12", "012", "1.5", " 7", "٣", "12abc", 4, 4.5, 0, True, [], {}]
    objs = [None, {}] + [{k: rng.choice(vals) for k in rng.sample(["a", "b", "c"], rng.randint(0, 3))} for _ in range(300)]
    sf = [[o, "a", "b"] for o in objs]
    _check("stringField", _ts("stringField", sf), [_py(P.string_field, *c) for c in sf], sf)
    _check("numberField", _ts("numberField", sf), [_py(P.number_field, *c) for c in sf], sf)

    names = []
    for _ in range(200):
        names.append([[{"normalized": rng.choice([None, {}, {"name": rng.choice(vals)}, {"full_name": "Ann"}, {"candidate_name": ""}])} for _ in range(rng.randint(0, 3))]])
    _check("extractCandidateName", _ts("extractCandidateName", names), [_py(P.extract_candidate_name, *c) for c in names], names)

    hr = [[c] for c in [None, {}, {"education": []}, {"education": [1]}, {"employment": [], "credentials": [{}]}, {"employment": None}]]
    _check("hasResumeSubstance", _ts("hasResumeSubstance", hr), [_py(P.has_resume_substance, *c) for c in hr], hr)

    cv = [[[rng.choice([0, 1200, 3000.5, 7000, 250, 99999, 1e-9, 0.1, 0.2, 0.3]) for _ in range(rng.randint(0, 12))]] for _ in range(300)]
    cv += [[[0, 0]], [[1, -1]], [[0.1, 0.2, 0.3]]]
    _check("coefficientOfVariation", _ts("coefficientOfVariation", cv), [_py(P.coefficient_of_variation, *c) for c in cv], cv)

    _check("defaultCandidateExperience", _ts("defaultCandidateExperience", [[]]), [_py(P.default_candidate_experience)], [[]])


@requires_ts
def test_score_report_and_integrity_match_typescript() -> None:
    rng = random.Random(16)
    ri = []
    for _ in range(300):
        ri.append([rscore_result(rng), rng.choice([None, [], [rstr(rng, 1)], ["a", "b"]]), rng.choice(["identity", "liveness"])])
    _check("resolveIntegrityDimension", _ts("resolveIntegrityDimension", ri), [_py(P.resolve_integrity_dimension, *c) for c in ri], ri)

    cases = []
    for _ in range(300):
        ts = {}
        for d in DIMS:
            ts[d] = {"label": rng.choice(LABELS), "status": "verified", "reasonBullets": [rstr(rng, 1)], "topEvidence": [], "topConcerns": [], "evidenceQuestion": None}
        for d in ("identity", "liveness"):
            if rng.random() < 0.6:
                ts[d] = {"label": "PASS", "reasonBullets": rng.choice([[], [rstr(rng, 1)]])}
        loc = rng.random()
        if loc < 0.3:
            ts["location"] = {"label": rng.choice(LABELS), "status": rng.choice(["verified", None]), "reasonBullets": ["r"]}
        elif loc < 0.4:
            ts["location"] = {}
        m5 = {
            "fraudSignalsFound": [],
            "evidencePerSignal": {},
            "candidateCorrectionsOfResume": [],
            "trackScores": ts,
            "finalVerdict": rng.choice(["REAL", "FAKE", "UNCERTAIN"]),
            "finalVerdictConfidence": rng.choice([0.5, 0.91]),
            "finalVerdictReasonBullets": [rstr(rng, 2)],
            "routingDecision": "recruiterReview",
        }
        cases.append([{"m5": m5, "identity": rscore_result(rng), "liveness": rscore_result(rng), "candidateExperience": rng.choice([None, {"candidateExperienceScore": 4}])}])
    _check("composeScoreReport", _ts("composeScoreReport", cases), [_py(P.compose_score_report, *c) for c in cases], cases)


def _sample(rng: random.Random) -> dict:
    raw = rng.choice(
        [
            None,
            {},
            {"clientResult": None},
            {"clientResult": {}},
            {"clientResult": []},
            {"clientResult": {"detected": True, "confidence": 0.8}},
            {"clientResult": {"detected": False, "confidence": 0.1}},
            {"clientResult": {"detected": True, "confidence": 1.5}},
            {"clientResult": {"detected": "yes", "confidence": 0.7}},
            {"clientResult": {"detected": True, "confidence": "0.7"}},
            {"clientResult": {"detected": True, "confidence": 0.6, "multipleFaces": True}},
            {"clientResult": {"detected": 1, "confidence": 0.6}},
            "string",
        ]
    )
    return {
        "multipleFacesSeen": rng.choice([0, 1, None]),
        "virtualBackgroundActive": rng.choice([0, 1, None]),
        "rawSignal": raw,
        "outcome": rng.choice([None, "", "detected", " DETECTED ", "not_detected", "﻿detected", "\x1cdetected", "unknown"]),
        "confidence": rng.choice([None, "", "0.000", "0.500", "0.730", "0.100", "abc", ".5", " 0.6", "1e-1", "Infinity", "0x1", "-0.2", "0.9xyz"]),
    }


def _sample_py(s: dict):
    return SimpleNamespace(
        multiple_faces_seen=s["multipleFacesSeen"],
        virtual_background_active=s["virtualBackgroundActive"],
        raw_signal=s["rawSignal"],
        outcome=s["outcome"],
        confidence=s["confidence"],
    )


@requires_ts
def test_build_identity_signals_matches_typescript() -> None:
    rng = random.Random(17)
    cases = []
    for _ in range(500):
        cases.append([{"biometricConsent": rng.choice([0, 1, None, True])}, [_sample(rng) for _ in range(rng.randint(0, 6))]])
    ts_out = ts_call_batch(MOD, "buildIdentitySignals", cases)
    py_out = [
        _py(P.build_identity_signals, SimpleNamespace(biometric_consent=s["biometricConsent"]), [_sample_py(x) for x in samples])
        for s, samples in cases
    ]
    _check("buildIdentitySignals", ts_out, py_out, cases)


def test_parse_float_handles_db_decimal() -> None:
    # The SQLAlchemy DECIMAL column hands back Decimal, TypeORM a string — same value.
    assert P._parse_float(Decimal("0.730")) == 0.73
    assert P._parse_float(Decimal("0.000")) == 0.0


@requires_ts
def test_country_code_from_location_matches_typescript() -> None:
    rng = random.Random(18)
    parts = ["Bengaluru", "KA", "IN", "in", " us ", "USA", "", "﻿GB﻿", "\x1cDE\x1c", "ß", "Ｕ", "u̇s", " FR"]
    cases: list = [None, "", ",", "IN", "a,b,", "Paris, Île-de-France, FR"]
    for _ in range(400):
        cases.append(",".join(rng.choice(parts) for _ in range(rng.randint(1, 4))))
    ts_out = ts_call_batch("server/services/utils/geoip/index", "countryCodeFromLocation", [[c] for c in cases])
    py_out = [_py(P.country_code_from_location, c) for c in cases]
    _check("countryCodeFromLocation", ts_out, py_out, cases)


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
