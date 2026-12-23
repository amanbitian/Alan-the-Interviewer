"""Parity fuzz: scoring/TranscriptPairs.ts vs the Python port.

`pairTranscriptTurns` and `buildEvidenceIndex` run on BOTH sides — the
ORIGINAL TypeScript under Node through tests/parity/ts_bridge.py, and the
port — over fixed-seed generated transcripts plus hand-picked edge cases.

The TS takes its turn entities as they are (camelCase properties). The port
reads two shapes: dicts with the TS keys (compared here directly) and
`BuddyInterviewTurn`-shaped rows with the DB column names (compared here by
feeding the port the row twin of each generated dict).
"""
from __future__ import annotations

import copy
import random
from types import SimpleNamespace
from typing import Any, Callable

from buddy.services.buddy.brain.scoring import transcript_pairs as tp
from buddy.services.buddy.types.enums import TurnRole
from tests.parity.m5_bridge import js_normalize
from tests.parity.ts_bridge import requires_ts, ts_call_batch

MOD = "server/services/alan/brain/scoring/TranscriptPairs"
N = 700
MISSING = object()

WORDS = [
    "Hi", "Rajeev,", "thanks", "for", "making", "time", "—", "where", "are", "you", "joining", "us", "from", "today?",
    "Café", "naïve", "日本", "😀", "résumé", "“quoted”", "\\back", '"q"', "HPE", "iLO", "Kafka", "?", "a", "I",
]
#: JS whitespace (split on), and look-alikes that are NOT JS whitespace:
#: \x1c / \x85 (Python's \s matches them) and the zero-width space.
JS_SPACES = [" ", "  ", "\t", "\n", "\r\n", " ", "﻿", " ", " ", " ", "　", "\v", "\f"]
NOT_JS_SPACES = ["\x1c", "\x1d", "\x1e", "\x1f", "\x85", "​", "᠎"]


def _text(r: random.Random, lo: int = 0, hi: int = 12) -> str:
    parts: list[str] = []
    for _ in range(r.randint(lo, hi)):
        parts.append(r.choice(WORDS))
        roll = r.random()
        parts.append(r.choice(JS_SPACES) if roll < 0.85 else r.choice(NOT_JS_SPACES) if roll < 0.95 else "")
    text = "".join(parts)
    if r.random() < 0.2:
        text = r.choice(JS_SPACES + NOT_JS_SPACES) + text
    return text


def _put(d: dict[str, Any], key: str, value: Any) -> None:
    if value is not MISSING:
        d[key] = value


ROLES: list[Any] = (
    ["interviewer"] * 9 + ["candidate"] * 9
    + ["INTERVIEWER", "Candidate", "system", "buddy", "", " interviewer", None, MISSING, 0, True]
)


def _turn(r: random.Random) -> dict[str, Any]:
    t: dict[str, Any] = {}
    _put(t, "role", r.choice(ROLES))
    _put(t, "contentText", r.choice([_text(r), _text(r), _text(r, 0, 3), "", None, MISSING, 0, 42, False]))
    _put(t, "responseStartLatencyMs", r.choice([2149, 0, 1, 17.5, -3, 1e21, None, MISSING, "2149", True, False, [5], {}]))
    _put(t, "answerClassification", r.choice(["answered", "unclear", "", None, MISSING, 0, False]))
    if r.random() < 0.2:
        t["sequenceNum"] = r.randint(0, 99)  # extra entity fields are ignored
    return t


def _turns(r: random.Random) -> list[dict[str, Any]]:
    return [_turn(r) for _ in range(r.randint(0, 14))]


def _is_err(v: Any) -> bool:
    return isinstance(v, dict) and "__error__" in v


def check(ts_fn: str, py_fn: Callable[..., Any], arg_lists: list[list[Any]], max_err: float = 0.0) -> list[Any]:
    ts = ts_call_batch(MOD, ts_fn, arg_lists)
    errors = sum(1 for t in ts if _is_err(t))
    assert errors <= len(arg_lists) * max_err, f"{ts_fn}: TS rejected {errors}/{len(arg_lists)} inputs — generator is off"
    mismatches = []
    for args, t in zip(arg_lists, ts):
        try:
            p: Any = js_normalize(py_fn(*copy.deepcopy(args)))
        except Exception as e:  # noqa: BLE001
            p = {"__error__": f"{type(e).__name__}: {e}"}
        if _is_err(t) and _is_err(p):
            continue
        if p != t:
            mismatches.append((args, p, t))
    assert not mismatches, (
        f"{ts_fn}: {len(mismatches)}/{len(arg_lists)} mismatches; first: "
        f"args={mismatches[0][0]!r}\n py={mismatches[0][1]!r}\n ts={mismatches[0][2]!r}"
    )
    return ts


EDGE_TRANSCRIPTS: list[list[dict[str, Any]]] = [
    [],
    [{"role": "candidate", "contentText": "orphan"}],
    [{"role": "interviewer", "contentText": "only question"}],
    [{"role": "interviewer", "contentText": None}, {"role": "candidate", "contentText": None}],
    [{"role": "interviewer"}, {"role": "candidate"}],
    [{"role": "interviewer", "contentText": "q1"}, {"role": "interviewer", "contentText": "q2"},
     {"role": "candidate", "contentText": "a2"}, {"role": "candidate", "contentText": "orphan"}],
    [{"role": "candidate", "contentText": "early"}, {"role": "candidate", "contentText": "early 2"},
     {"role": "interviewer", "contentText": "q"}, {"role": "system", "contentText": "noise"},
     {"role": "candidate", "contentText": "not adjacent"}],
    [{"role": "interviewer", "contentText": "q"},
     {"role": "candidate", "contentText": "a", "responseStartLatencyMs": 0, "answerClassification": ""}],
    [{"role": "interviewer", "contentText": "q"},
     {"role": "candidate", "contentText": "a", "responseStartLatencyMs": "12", "answerClassification": None}],
    [{"role": "interviewer", "contentText": "q", "responseStartLatencyMs": 99, "answerClassification": "x"},
     {"role": "candidate", "contentText": "a", "responseStartLatencyMs": 17.5}],
    [{"role": "INTERVIEWER", "contentText": "wrong case"}, {"role": "candidate", "contentText": "a"}],
]


@requires_ts
def test_pair_transcript_turns():
    r = random.Random(201)
    cases = [[t] for t in EDGE_TRANSCRIPTS] + [[_turns(r)] for _ in range(N)]
    ts = check("pairTranscriptTurns", tp.pair_transcript_turns, cases)
    pairs = [p for t in ts for p in t]
    assert len(pairs) > N
    assert sum(1 for p in pairs if p["candidateResponse"] not in ("", None)) > 200
    assert sum(1 for p in pairs if p["candidateResponseDelayMs"] is not None) > 50
    assert sum(1 for p in pairs if p["candidateAnswerClassification"] is not None) > 50
    # Numbering is dense: Q1…Qn over the pairs created, per transcript.
    assert all([p["q"] for p in t] == [f"Q{i + 1}" for i in range(len(t))] for t in ts)


def _row(turn: dict[str, Any], r: random.Random) -> Any:
    """The `BuddyInterviewTurn`-shaped twin of a TS turn object: DB column
    names as attributes, role as the enum member or its string value."""
    role = turn.get("role")
    if role in ("interviewer", "candidate") and r.random() < 0.5:
        role = TurnRole(role)
    return SimpleNamespace(
        role=role,
        content_text=turn.get("contentText"),
        response_start_latency_ms=turn.get("responseStartLatencyMs"),
        answer_classification=turn.get("answerClassification"),
        sequence_num=turn.get("sequenceNum"),
    )


@requires_ts
def test_pair_transcript_turns_from_entity_rows():
    """The port fed ORM-shaped rows gives what the TS gives for its entities."""
    r = random.Random(202)
    cases = [[t] for t in EDGE_TRANSCRIPTS] + [[_turns(r)] for _ in range(N)]
    ts = ts_call_batch(MOD, "pairTranscriptTurns", cases)
    for (turns,), t in zip(cases, ts):
        rows = [_row(turn, r) for turn in turns]
        assert js_normalize(tp.pair_transcript_turns(rows)) == t, turns


def _pair(r: random.Random, i: int) -> dict[str, Any]:
    p: dict[str, Any] = {"q": r.choice([f"Q{i + 1}"] * 8 + ["", "Q?", 7])}
    _put(p, "question", r.choice([_text(r), _text(r), _text(r, 5, 9), _text(r, 0, 2), "", " ", "﻿", None, MISSING]))
    p["candidateResponse"] = r.choice([_text(r, 0, 4), ""])
    p["candidateResponseDelayMs"] = r.choice([None, 2149])
    p["candidateAnswerClassification"] = r.choice([None, "answered"])
    return p


@requires_ts
def test_build_evidence_index():
    r = random.Random(203)
    cases = [[[_pair(r, i) for i in range(r.randint(0, 10))]] for _ in range(N)]
    # Words split by exactly one of each JS whitespace character, and by the
    # look-alikes that must NOT split.
    cases += [[[{"q": "Q1", "question": sep.join(["a", "b", "c", "d", "e", "f", "g", "h"])}]] for sep in JS_SPACES]
    cases += [[[{"q": "Q1", "question": sep.join(["a", "b", "c"]) + " d e f g h"}]] for sep in NOT_JS_SPACES]
    ts = check("buildEvidenceIndex", tp.build_evidence_index, cases)
    topics = [e["topic"] for t in ts for e in t]
    assert len(topics) > N * 3
    assert sum(1 for t in topics if t.count(" ") == 5) > 500 and topics.count("") > 100
    # Non-string questions: `.split` is not a function — both sides reject them.
    check("buildEvidenceIndex", tp.build_evidence_index,
          [[[{"q": "Q1", "question": v}]] for v in (5, True, ["a b"], {})], max_err=1.0)


@requires_ts
def test_pairing_then_index_end_to_end():
    """`buildEvidenceIndex(pairTranscriptTurns(turns))` — the pipeline's composition."""
    r = random.Random(204)
    transcripts = []
    for _ in range(N):
        turns = []
        for _ in range(r.randint(0, 12)):
            turns.append({"role": r.choice(["interviewer", "interviewer", "candidate", "candidate", "system"]),
                          "contentText": r.choice([_text(r), _text(r, 4, 10), "", None]),
                          "responseStartLatencyMs": r.choice([None, r.randint(0, 9000)]),
                          "answerClassification": r.choice([None, "answered", "unclear"])})
        transcripts.append(turns)
    ts_pairs = ts_call_batch(MOD, "pairTranscriptTurns", [[t] for t in transcripts])
    ts_index = ts_call_batch(MOD, "buildEvidenceIndex", [[p] for p in ts_pairs])
    for turns, tsp, tsi in zip(transcripts, ts_pairs, ts_index):
        py_pairs = tp.pair_transcript_turns(turns)
        assert js_normalize(py_pairs) == tsp, turns
        assert js_normalize(tp.build_evidence_index(py_pairs)) == tsi, turns
