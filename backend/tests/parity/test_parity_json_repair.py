"""Parity: brain/JsonRepair.ts vs json_repair.py on generated malformed LLM output.

Covers every exported function. Inputs: markdown fences, prose before/after,
BOM / unicode whitespace, truncation at EVERY position of several valid JSON
documents, trailing commas, single quotes, NaN / Infinity, comments, big
integers, `1.0`, escaped quotes / backslashes at the cut, nested truncation and
unicode (astral chars included).
"""
from __future__ import annotations

import json
import random

import pytest

from buddy.services.buddy.brain import json_repair as jr
from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch


def jsnorm(value):
    """normalize() plus the two places a JSON round-trip of the JS value differs
    from Python's without the VALUE differing: integers beyond 2**53 are
    doubles in JS, and JSON.stringify writes +-Infinity as null."""
    def fix(v):
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, int) and abs(v) >= 2**53:
            return float(v)
        if isinstance(v, float) and v in (float("inf"), float("-inf")):
            return None
        if isinstance(v, list):
            return [fix(x) for x in v]
        if isinstance(v, dict):
            return {k: fix(x) for k, x in v.items()}
        return v
    return fix(normalize(value))

MOD = "server/services/alan/brain/JsonRepair"

CLASSIFICATIONS = ["specific", "tooGeneric", "evasive", "insufficient", "unclear", "livenessRefused", "bogus", "Specific"]


def _eval_doc(rnd: random.Random) -> dict:
    d: dict = {"classification": rnd.choice(CLASSIFICATIONS)}
    if rnd.random() < 0.8:
        d["confidence"] = rnd.choice([0.7, 1, 0, 72, "0.5", None, True, 0.123456789])
    if rnd.random() < 0.8:
        d["reasoning"] = rnd.choice(
            ['He said "Kafka" twice \\ then stopped', "Résumé claims 5 yrs — ok 😀", "", None, 42, "line\nbreak"]
        )
    if rnd.random() < 0.7:
        d["needsFollowup"] = rnd.choice([True, False, 0, 1, "yes", "", None, [], {}])
    if rnd.random() < 0.5:
        d["followupHint"] = rnd.choice(["Ask about scale", None, ""])
    if rnd.random() < 0.5:
        d["acknowledgement"] = rnd.choice(["Got it.", None])
    r = rnd.random()
    if r < 0.25:
        d["toolStatus"] = rnd.choice([{"questionTool": "Excel", "actualTool": "Sheets"}, {}, [], None, "x", [1]])
    elif r < 0.45:
        d["toolStatuses"] = rnd.choice([[{"questionTool": "SQL", "confirmedTools": ["dbt"]}], [], {"a": 1}, None])
        if rnd.random() < 0.5:
            d["toolStatus"] = {"questionTool": "PowerBI"}
    if rnd.random() < 0.3:
        d["nested"] = {"arr": [1, 2.5, {"k": "v"}], "big": 12345678901234567890}
    return d


def _plan_doc(rnd: random.Random) -> dict:
    return {
        "candidate_name": "José Ñuñez",
        "stages": [
            {
                "stage_id": f"employment{i}",
                "stageType": rnd.choice(["opening", "substantive", "education", "Opening_Closing", 3]),
                "primaryQuestion": rnd.choice(['Tell me about "X"', "What did you build?", "😀 emoji"]),
                "branches": [{"key": "ifTooGeneric", "question": "Be specific?"}],
                "confidence": rnd.choice([0.4, 85, 1, 100.0]),
            }
            for i in range(rnd.randint(1, 3))
        ],
        "status": rnd.choice(["likely_true", "high_risk", "verified", "good"]),
    }


def _serialise(doc, rnd: random.Random) -> str:
    style = rnd.random()
    if style < 0.4:
        return json.dumps(doc, ensure_ascii=False)
    if style < 0.7:
        return json.dumps(doc, indent=2, ensure_ascii=rnd.random() < 0.5)
    return json.dumps(doc, separators=(",", ":"))


def _wrap(text: str, rnd: random.Random) -> str:
    r = rnd.random()
    if r < 0.2:
        return "```json\n" + text + "\n```"
    if r < 0.3:
        return "```\n" + text + "\n```  \n"
    if r < 0.4:
        return "Here is the JSON:\n" + text + "\nHope that helps!"
    if r < 0.45:
        return "﻿" + text
    if r < 0.5:
        return "  " + text + "  "
    if r < 0.55:
        return "```json " + text
    if r < 0.6:
        return text + "\n\nNote: {not json}"
    return text


def _corrupt(text: str, rnd: random.Random) -> str:
    r = rnd.random()
    if r < 0.15:
        return text.replace("}", ",}", 1)
    if r < 0.25:
        return text.replace("]", ",]", 1)
    if r < 0.35:
        return text.replace('"', "'")
    if r < 0.45:
        return text.replace("0.7", "NaN").replace("72", "Infinity")
    if r < 0.5:
        return "// comment\n" + text
    if r < 0.6:
        return text + ","
    if r < 0.7:
        return text.replace(":", ": ", 3)
    if r < 0.75:
        return text.replace("1", "1.0")
    return text


def _string_cases() -> list[str]:
    rnd = random.Random(20261030)
    cases: list[str] = [
        "", " ", "null", "{}", "[]", "[1,2", '{"a":', '{"a":"b', '{"a":"b\\', '{"a":"b\\"', "{{}}", "}{", "]",
        "no json here", '{"classification":"specific"}', '{"classification":"specific",', "```", "```json```",
        '```json\n{"classification": "evasive", "confidence": 0.4}\n```',
        '{"classification":"specific","reasoning":"abc\\\\', '{"classification":"specific","toolStatus":{}}',
        '{"classification":"specific","toolStatus":[]}', '{"classification":"unclear"} trailing {"x":1}',
        '[{"classification":"specific"}]', '"just a string"', "123", "true", '{"a":1e400}', '{"a":-0}',
        '{"a":12345678901234567890}', "{\"a\":\" \"}", '{"a":"😀"}', '{"a":NaN}', '{"a":Infinity}',
        '{"a":1,}', "{'a':1}", "{\n  \"a\": [\n    1,\n    2,\n", '{"x":{"y":{"z":[1,{"w":"v',
    ]
    docs = [_eval_doc(rnd) for _ in range(6)] + [_plan_doc(rnd) for _ in range(2)]
    # Truncation at every position of a few valid documents.
    for doc in docs[:4] + docs[-1:]:
        text = _serialise(doc, rnd)
        for cut in range(0, len(text) + 1):
            cases.append(text[:cut])
    for _ in range(300):
        doc = _eval_doc(rnd) if rnd.random() < 0.7 else _plan_doc(rnd)
        text = _corrupt(_serialise(doc, rnd), rnd)
        if rnd.random() < 0.4:
            text = text[: rnd.randint(0, len(text))]
        cases.append(_wrap(text, rnd))
    return cases


STRING_FNS = [
    ("extractJson", jr.extract_json),
    ("repairTruncatedJson", jr.repair_truncated_json),
    ("repairEvaluatorJson", jr.repair_evaluator_json),
    ("parseOrRepairPlanJson", jr.parse_or_repair_plan_json),
    ("parseOrRepairEvaluatorJson", jr.parse_or_repair_evaluator_json),
]

CASES = _string_cases()


@requires_ts
@pytest.mark.parametrize("ts_fn,py_fn", STRING_FNS, ids=[f[0] for f in STRING_FNS])
def test_string_functions_match_typescript(ts_fn, py_fn):
    expected = ts_call_batch(MOD, ts_fn, [[c] for c in CASES])
    bad = []
    for case, exp in zip(CASES, expected):
        got = jsnorm(py_fn(case))
        if got != jsnorm(exp):
            bad.append((case, exp, got))
    assert not bad, f"{len(bad)}/{len(CASES)} mismatches; first: {bad[0]!r}"


def _tree(rnd: random.Random, depth: int = 0):
    r = rnd.random()
    if depth > 3 or r < 0.35:
        return rnd.choice(
            [
                "likely_true", "high_risk", "proceed_to_next_stage", "excellent", "good", "Good", "requires_followup",
                "manual_trust_review", "plain", "", "__proto__x", 0, 1, 1.5, 72, -3, 100.0, 1e21,
                True, False, None, "opening", "CLOSING",
            ]
        )
    if r < 0.6:
        return [_tree(rnd, depth + 1) for _ in range(rnd.randint(0, 3))]
    keys = [
        "stage_type", "stageType", "confidence", "candidate_experience_score", "snake_case_key", "a_1b", "_lead",
        "trail_", "double__under", "camelCase", "UPPER_CASE", "x_y_z", "confidence_score", "status", "routing",
        "évé_x", "k_9", "10", "2", "constructor",
    ]
    out = {}
    for _ in range(rnd.randint(0, 5)):
        k = rnd.choice(keys)
        if k in ("stageType", "stage_type") and rnd.random() < 0.7:
            out[k] = rnd.choice(
                ["opening", "Closing", "opening_closing", "OpeningClosing", "substantive", "SUBSTANTIVE", "education", "", 5, None]
            )
        elif k == "confidence" and rnd.random() < 0.7:
            out[k] = rnd.choice([0.5, 1, 1.01, 72, 150, -5, 0, "80", True, None, 1e9])
        else:
            out[k] = _tree(rnd, depth + 1)
    return out


TREES = [_tree(random.Random(s)) for s in range(500)]

DEEP_FNS = [
    ("snakeToCamelDeep", jr.snake_to_camel_deep),
    ("normaliseEnumValuesDeep", jr.normalise_enum_values_deep),
    ("coerceStageTypeDeep", jr.coerce_stage_type_deep),
    ("coerceConfidenceDeep", jr.coerce_confidence_deep),
]


@requires_ts
@pytest.mark.parametrize("ts_fn,py_fn", DEEP_FNS, ids=[f[0] for f in DEEP_FNS])
def test_deep_functions_match_typescript(ts_fn, py_fn):
    expected = ts_call_batch(MOD, ts_fn, [[t] for t in TREES])
    bad = []
    for case, exp in zip(TREES, expected):
        got = jsnorm(py_fn(json.loads(json.dumps(case))))
        if got != jsnorm(exp):
            bad.append((case, exp, got))
    assert not bad, f"{len(bad)}/{len(TREES)} mismatches; first: {bad[0]!r}"
