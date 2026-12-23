"""Parity: AnswerContinuation.ts vs answer_continuation.py on generated inputs.

Turns cross the bridge as plain `{id, sequenceNum, role, contentText}` objects
(the only properties the TS reads); the Python side gets objects with the
column attribute names and its result is mapped back to the same shape.
"""
from __future__ import annotations

import random
from types import SimpleNamespace

from buddy.services.buddy.answer_continuation import (
    STATE_SNAPSHOT_FIELDS,
    merge_continuation_transcript,
    plan_answer_supersede,
    restorable_state_columns,
    snapshot_interview_state,
    state_attr_name,
)
from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch

MODULE = "server/services/alan/AnswerContinuation"
ROLES = ["interviewer", "candidate", "system", "INTERVIEWER"]


def _rng() -> random.Random:
    return random.Random(20261030)


# ── planAnswerSupersede ──────────────────────────────────────────────────────


def _gen_tail(rng: random.Random) -> list[dict]:
    n = rng.randint(0, 8)
    start = rng.randint(0, 12)
    turns = []
    for i in range(n):
        seq = start + i if rng.random() > 0.15 else rng.randint(0, 20)
        role = ("interviewer" if seq % 2 == 1 else "candidate") if rng.random() > 0.2 else rng.choice(ROLES)
        turns.append({"id": f"t{seq}-{i}" if rng.random() > 0.1 else f"t{seq}", "sequenceNum": seq, "role": role, "contentText": f"text {i}"})
    rng.shuffle(turns)
    return turns


def _plan_cases() -> list[list]:
    rng = _rng()
    cases: list[list] = []
    for _ in range(400):
        tail = _gen_tail(rng)
        ids = [t["id"] for t in tail] + ["nope", ""]
        cases.append([tail, rng.choice(ids)])
    # Hand-picked edge cases.
    q1 = {"id": "q1", "sequenceNum": 1, "role": "interviewer", "contentText": "Q1"}
    a1 = {"id": "a1", "sequenceNum": 2, "role": "candidate", "contentText": "A1"}
    q2 = {"id": "q2", "sequenceNum": 3, "role": "interviewer", "contentText": "Q2"}
    a2 = {"id": "a2", "sequenceNum": 4, "role": "candidate", "contentText": "A2"}
    cases += [
        [[q2, a1, q1], "q1"],
        [[q1, a1, q2], "q1"],
        [[a1, q1], "q1"],
        [[q1], "q1"],
        [[a2, q2, a1, q1], "q1"],
        [[a2, q2, a1, q1], "q2"],
        [[q2, a1, q1], "a1"],
        [[], "q1"],
        # Duplicate ids / sequence numbers: `find` returns the FIRST match.
        [[q1, {**q1, "sequenceNum": 5}, a1], "q1"],
        [[q1, a1, {**a1, "id": "a1b"}], "q1"],
        # Negative sequence numbers: maxSeq starts at 0.
        [[{**q1, "sequenceNum": -3}, {**a1, "sequenceNum": -2}], "q1"],
    ]
    return cases


def _py_turns(tail: list[dict]) -> list:
    return [SimpleNamespace(id=t["id"], sequence_num=t["sequenceNum"], role=t["role"], content_text=t["contentText"]) for t in tail]


def _turn_back(t) -> dict | None:
    if t is None:
        return None
    return {"id": t.id, "sequenceNum": t.sequence_num, "role": t.role, "contentText": t.content_text}


@requires_ts
def test_plan_answer_supersede_matches_typescript():
    cases = _plan_cases()
    ts = ts_call_batch(MODULE, "planAnswerSupersede", cases)
    for (tail, tid), expected in zip(cases, ts):
        out = plan_answer_supersede(_py_turns(tail), tid)
        if out["ok"]:
            out = {
                "ok": True,
                "interviewerTurn": _turn_back(out["interviewerTurn"]),
                "candidateTurn": _turn_back(out["candidateTurn"]),
                "generatedInterviewerTurn": _turn_back(out["generatedInterviewerTurn"]),
            }
        assert normalize(out) == expected, (tail, tid)
    assert len(cases) >= 400


# ── mergeContinuationTranscript ──────────────────────────────────────────────

_WS = [" ", "\t", "\n", "\r", "\v", "\f", " ", " ", " ", "﻿", "　", " ", "​", "\x1c", "\x1f", "\x85", " "]
_WORDS = ["", "I", "was", "a", "backend", "engineer", "at Acme", "for 3 years.", "é", "😀", "naïve"]


def _merge_cases() -> list[list]:
    rng = _rng()
    cases: list[list] = []

    def part():
        if rng.random() < 0.12:
            return None
        s = "".join(rng.choice(_WS) for _ in range(rng.randint(0, 3)))
        s += " ".join(rng.choice(_WORDS) for _ in range(rng.randint(0, 4)))
        s += "".join(rng.choice(_WS) for _ in range(rng.randint(0, 3)))
        return s

    for _ in range(400):
        cases.append([part(), part()])
    cases += [
        ["I was a backend engineer", "at Acme for 3 years."],
        [None, "only now"],
        ["only before", ""],
        ["  padded  ", "  too  "],
        [None, None],
        ["﻿", "​"],
        ["\x1c", "\x85"],
    ]
    return cases


@requires_ts
def test_merge_continuation_transcript_matches_typescript():
    cases = _merge_cases()
    ts = ts_call_batch(MODULE, "mergeContinuationTranscript", cases)
    for args, expected in zip(cases, ts):
        assert merge_continuation_transcript(*args) == expected, args


# ── snapshotInterviewState / restorableStateColumns ──────────────────────────


def _json_value(rng: random.Random, depth: int = 0):
    kind = rng.randint(0, 7 if depth < 2 else 4)
    if kind == 0:
        return None
    if kind == 1:
        return rng.randint(-5, 50)
    if kind == 2:
        return rng.choice([0.5, 1.25, -3.75, 0.1, 1e-7, 2.0])
    if kind == 3:
        return rng.choice(["", "x", "waitingForAnswer", "é😀"])
    if kind == 4:
        return rng.choice([True, False])
    if kind in (5, 6):
        return [_json_value(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    return {rng.choice(["a", "s2", "k", "10", "2"]): _json_value(rng, depth + 1) for _ in range(rng.randint(0, 3))}


def _state_cases() -> list[dict]:
    rng = _rng()
    states = []
    for _ in range(250):
        st = {"id": "state-1", "sessionId": "sess-1", "createdAt": "2026-10-01T00:00:00.000Z"}
        for f in STATE_SNAPSHOT_FIELDS:
            st[f] = _json_value(rng)
        states.append(st)
    return states


# Buddy Tech keeps a technical interview's section / phase / hint / run state in
# the same snapshot (`techState`). The hosted TypeScript has no such field, so
# the comparisons below are over the hosted fields only.
TECH_ONLY_SNAPSHOT_FIELDS = ("techState",)
HOSTED_SNAPSHOT_FIELDS = tuple(f for f in STATE_SNAPSHOT_FIELDS if f not in TECH_ONLY_SNAPSHOT_FIELDS)


@requires_ts
def test_snapshot_interview_state_matches_typescript():
    states = _state_cases()
    ts = ts_call_batch(MODULE, "snapshotInterviewState", [[s] for s in states])
    for st, expected in zip(states, ts):
        entity = SimpleNamespace(**{state_attr_name(k): v for k, v in st.items()})
        got = normalize(snapshot_interview_state(entity))
        # Buddy Tech snapshots its own `techState` on top of the hosted fields.
        for field in TECH_ONLY_SNAPSHOT_FIELDS:
            assert field in got
            got.pop(field)
        assert got == expected


def _restore_cases() -> list[list]:
    rng = _rng()
    cases: list[list] = []
    keys = list(HOSTED_SNAPSHOT_FIELDS) + ["id", "sessionId", "updatedAt", "evil", "stage_idx", "0", "constructor"]
    for _ in range(300):
        r = rng.random()
        if r < 0.1:
            cases.append([rng.choice([None, "{}", 3, True, [1, 2], [], ""])])
            continue
        cases.append([{rng.choice(keys): _json_value(rng) for _ in range(rng.randint(0, 8))}])
    cases += [
        [{"stageIdx": 1, "id": "evil", "sessionId": "evil"}],
        [{"id": "only-identity"}],
        [None],
        ["{}"],
        [[1, 2]],
        [{}],
    ]
    return cases


@requires_ts
def test_restorable_state_columns_matches_typescript():
    cases = _restore_cases()
    ts = ts_call_batch(MODULE, "restorableStateColumns", cases)
    for (arg,), expected in zip(cases, ts):
        assert normalize(restorable_state_columns(arg)) == expected, arg


@requires_ts
def test_state_snapshot_fields_match_typescript():
    # STATE_SNAPSHOT_FIELDS is a non-function export; read it via a trivial call.
    ts = ts_call_batch(MODULE, "restorableStateColumns", [[{f: i for i, f in enumerate(STATE_SNAPSHOT_FIELDS)}]])
    assert list(ts[0].keys()) == list(HOSTED_SNAPSHOT_FIELDS)
    # …and the only fields the port adds are Buddy Tech's own.
    assert [f for f in STATE_SNAPSHOT_FIELDS if f not in HOSTED_SNAPSHOT_FIELDS] == list(TECH_ONLY_SNAPSHOT_FIELDS)
