"""Parity: turnDetection.ts `resolveBuddyCartesiaTurnDetection` vs turn_detection.py.

Hundreds of generated flag values (absent / names / JSON strings / objects with
in-range, out-of-range, string-typed, junk and unknown keys) plus custom
fallbacks. `rejection` strings are compared exactly, except the tail of
"flag is not valid JSON: <engine message>" — V8's JSON.parse messages cannot be
reproduced from Python's json module, so only that prefix is compared.
"""
from __future__ import annotations

import json
import random

from buddy.services.buddy.constants import BUDDY_CARTESIA_TURN_PROFILES
from buddy.services.buddy.turn_detection import resolve_buddy_cartesia_turn_detection
from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch

MODULE = "server/services/alan/turnDetection"
FIELDS = ["startThreshold", "eagerEndThreshold", "endThreshold", "endTimeoutMs"]
_JSON_ERR = "flag is not valid JSON: "

_NUMERIC_STRINGS = [
    "0.05", " 0.3 ", "8000", "8000.0", "1e3", "6.4e2", "0x10", "0b101", "0o7", "Infinity", "-Infinity",
    "inf", "nan", "NaN", "1_000", ".5", "5.", "+0.4", "-0", "0.8\n", " 0.6", "﻿0.2", "abc", "12abc",
    "", "   ", "1e400", "0.30000000000000004",
]


def _value(rng: random.Random, field: str):
    r = rng.random()
    if r < 0.45:
        lim = {"startThreshold": (0.5, 0.9), "eagerEndThreshold": (0.3, 0.6), "endThreshold": (0.05, 0.5), "endTimeoutMs": (640, 11200)}[field]
        if field == "endTimeoutMs":
            return rng.choice([rng.randint(lim[0], lim[1]), rng.randint(0, 20000), 640, 11200, 8000.5, 8000.0])
        return rng.choice([round(rng.uniform(lim[0], lim[1]), rng.randint(1, 3)), round(rng.uniform(0, 1), 2), lim[0], lim[1]])
    if r < 0.7:
        return rng.choice(_NUMERIC_STRINGS)
    return rng.choice([None, True, False, [], [0.5], {}, {"a": 1}, -1, 0, 99, 1e21, 1e-7, "soon", "é"])


def _flag(rng: random.Random):
    r = rng.random()
    if r < 0.08:
        return rng.choice([None, False, True, 0, 0.05, 1, [], [0.8, 0.3], "", "   "])
    if r < 0.2:
        return rng.choice(["patient", "balanced", "responsive", " patient ", "Patient", "very_patient", "custom", "__proto__", "constructor", "toString"])
    obj: dict = {}
    if rng.random() < 0.4:
        obj["profile"] = rng.choice(["patient", "balanced", "responsive", "nope", None, 3, "constructor"])
    for f in FIELDS:
        if rng.random() < 0.5:
            obj[f] = _value(rng, f)
    if rng.random() < 0.08:
        obj[rng.choice(["endThresold", "foo", "2", "1", "PROFILE"])] = 1
    if rng.random() < 0.15:
        # JSON-typed string flag.
        text = json.dumps(obj)
        if rng.random() < 0.2:
            text = text[: rng.randint(1, max(1, len(text) - 1))]
        return rng.choice([text, "  " + text + " ", " " + text])
    return obj


def _fallback(rng: random.Random):
    name = rng.choice(list(BUDDY_CARTESIA_TURN_PROFILES))
    fb = {"profile": name, "source": "code", **BUDDY_CARTESIA_TURN_PROFILES[name]}
    if rng.random() < 0.3:
        fb["endThreshold"] = rng.choice([0.01, 0.2, 0.45])
    return fb


def _cases() -> list[list]:
    rng = random.Random(4242)
    cases: list[list] = [[]]  # flagValue === undefined
    for _ in range(600):
        flag = _flag(rng)
        if rng.random() < 0.2:
            cases.append([flag, _fallback(rng)])
        else:
            cases.append([flag])
    cases += [
        [None], [False], [""], ["   "], [{"endThreshold": 0.05}],
        [{"profile": "patient", "startThreshold": 0.8, "eagerEndThreshold": 0.3, "endThreshold": 0.05, "endTimeoutMs": 8000}],
        ["balanced"], ['{"endThreshold": 0.05}'], [{"endThreshold": "0.05"}], [{"profile": "responsive"}],
        [dict(BUDDY_CARTESIA_TURN_PROFILES["balanced"])],
        [{"endThreshold": 0.01}], [{"endThreshold": 0.8}], [{"startThreshold": 0.95}], [{"eagerEndThreshold": 0.1}],
        [{"endTimeoutMs": 20000}], [{"endTimeoutMs": 8000.5}], [{"startThreshold": 0.5, "eagerEndThreshold": 0.6}],
        [{"eagerEndThreshold": 0.3, "endThreshold": 0.3}], [{"endThresold": 0.05}], [{"profile": "very_patient"}],
        ["very_patient"], [{"endThreshold": "soon"}], [{"endThreshold": None}], ['{"endThreshold": '], [0.05],
        [[0.8, 0.3, 0.05, 8000]], [True], ['{"endThreshold": NaN}'], ['[1,2]'], ['{"b": 1, "2": 1, "a": 1}'],
        [{"profile": "responsive", "endTimeoutMs": 11200}], [{"nonsense": True}], ['{"endTimeoutMs": 640}'], [[]],
        [{"endThreshold": "é"}], [{"endThreshold": {"x": [1, "é"]}}], [{"endTimeoutMs": 1e21}], [{"endThreshold": 1e-7}],
    ]
    return cases


def _comparable(result):
    result = normalize(result)
    rej = result.get("rejection")
    if isinstance(rej, str) and rej.startswith(_JSON_ERR):
        result["rejection"] = _JSON_ERR
    return result


@requires_ts
def test_resolve_buddy_cartesia_turn_detection_matches_typescript():
    cases = _cases()
    ts = ts_call_batch(MODULE, "resolveBuddyCartesiaTurnDetection", cases)
    for args, expected in zip(cases, ts):
        py = resolve_buddy_cartesia_turn_detection(*args) if args else resolve_buddy_cartesia_turn_detection(None)
        assert _comparable(py) == _comparable(expected), args
    assert len(cases) > 600
