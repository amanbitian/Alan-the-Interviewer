"""Port of server/services/alan/brain/scoring/TranscriptPairs.ts.

The transcript in the shape the M5 v2.9 scorecard prompt reads
(`run.py:pull_transcript`, camelCase per prod convention): one entry per
interviewer turn, carrying the candidate turn that immediately followed
it. R11 of the prompt cites answers by these `Q#` numbers, so the
numbering here IS the evidence-reference key the reviewer UI clicks on.
"""
from __future__ import annotations

import re
from typing import Any, Optional, Sequence, TypedDict

from buddy.services.buddy.brain.scoring.m5_aggregator import JS_WS
from buddy.services.buddy.types.enums import TurnRole


class TranscriptPair(TypedDict):
    q: str
    question: str
    candidateResponse: str
    candidateResponseDelayMs: Optional[float]
    candidateAnswerClassification: Optional[str]


class PairableTurn(TypedDict, total=False):
    """The turn-row fields the pairing reads."""

    role: str
    contentText: Optional[str]
    responseStartLatencyMs: Optional[float]
    answerClassification: Optional[str]


def _field(turn: Any, ts_key: str, column: str) -> Any:
    """One `PairableTurn` field. A dict carries the TS key (PORTING rule 5); a
    `BuddyInterviewTurn` row carries the DB column name (rule 7) — the TS
    passes its entities straight in, so both shapes are read here.
    """
    if isinstance(turn, dict):
        return turn.get(ts_key)
    value = getattr(turn, column, None)
    return value if value is not None else getattr(turn, ts_key, None)


def _role(turn: Any) -> Any:
    role = _field(turn, "role", "role")
    return role.value if isinstance(role, TurnRole) else role


def pair_transcript_turns(turns: Sequence[Any]) -> list[TranscriptPair]:
    """Port of the pairing loop: an interviewer row opens a pair; a candidate
    row directly after it fills the answer; a candidate row with no preceding
    interviewer row is skipped; an interviewer row with no answer keeps an
    empty `candidateResponse`. Numbering is Q1, Q2, … over the pairs created.
    """
    paired: list[TranscriptPair] = []
    i = 0
    qn = 1
    while i < len(turns):
        t = turns[i]
        if _role(t) != TurnRole.INTERVIEWER.value:
            i += 1
            continue
        question = _field(t, "contentText", "content_text")
        entry: TranscriptPair = {
            "q": f"Q{qn}",
            "question": question if question is not None else "",
            "candidateResponse": "",
            "candidateResponseDelayMs": None,
            "candidateAnswerClassification": None,
        }
        nxt = turns[i + 1] if i + 1 < len(turns) else None
        if nxt is not None and _role(nxt) == TurnRole.CANDIDATE.value:
            answer = _field(nxt, "contentText", "content_text")
            delay = _field(nxt, "responseStartLatencyMs", "response_start_latency_ms")
            entry["candidateResponse"] = answer if answer is not None else ""
            # `typeof … === 'number'` (a bool is not a number in JS).
            entry["candidateResponseDelayMs"] = (
                delay if isinstance(delay, (int, float)) and not isinstance(delay, bool) else None
            )
            entry["candidateAnswerClassification"] = _field(nxt, "answerClassification", "answer_classification")
            i += 2
        else:
            i += 1
        paired.append(entry)
        qn += 1
    return paired


class EvidenceIndexEntry(TypedDict):
    q: str
    topic: str


# JS `/\s+/` — JS's whitespace set, not Python's unicode `\s`.
_WS_RUN_RE = re.compile(JS_WS + "+")


def build_evidence_index(pairs: Sequence[dict[str, Any]]) -> list[EvidenceIndexEntry]:
    """`evidenceIndex`: Q# → the first six words of Buddy's question."""
    out: list[EvidenceIndexEntry] = []
    for p in pairs:
        question = p.get("question")
        words = [w for w in _WS_RUN_RE.split(question if question is not None else "") if w]
        out.append({"q": p.get("q"), "topic": " ".join(words[:6])})  # type: ignore[typeddict-item]
    return out


__all__ = [
    "TranscriptPair",
    "PairableTurn",
    "pair_transcript_turns",
    "EvidenceIndexEntry",
    "build_evidence_index",
]
