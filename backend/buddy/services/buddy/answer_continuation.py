"""Port of `server/services/alan/AnswerContinuation.ts`.

Answer continuation — the pure half of "the candidate kept talking after
the speech recogniser ended the turn".

The failure this exists for: the recogniser ends a turn the moment a sentence
*sounds* finished. A candidate pauses to think, the half-answer is submitted,
the brain picks Buddy's next question from it, and when the candidate carries
on Buddy talks over them. No turn-detection threshold prevents it — the model
was confident, not uncertain (see turn_detection.py) — so the fix is to
recover after the end, not to delay it.

The browser keeps listening after `turn.end`. If the candidate resumes while
Buddy is still thinking, it re-submits the whole answer with
`supersedesAnswerToTurnId` = the question being answered. The server rolls
the first advance back — deletes the half-answer candidate turn and the
question generated from it, restores the brain state captured just before
that advance — and runs the brain once more on the merged answer. The
candidate never hears the discarded question.

This module decides WHAT to snapshot, WHICH rows a supersede may touch, and
HOW the two transcripts merge. OrchestratorService owns the transaction and
is the only caller.

Python note: snapshots are stored (and restored) keyed by the TS entity
property names (camelCase) so a snapshot row is identical to the hosted
build's. `state_attr_name()` maps such a key to the SQLAlchemy attribute
(the DB column name).
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional, TypedDict, Union

from buddy.config import get_properties
from buddy.services.buddy.brain.scoring.m5_aggregator import js_trim
from buddy.services.buddy.types.enums import TurnRole

# Every column of `alan_interview_states` the brain mutates on an advance.
# Identity (`id`, `sessionId`) and timestamps are deliberately absent: a
# restore writes these columns back onto the existing row, it never swaps the
# row. Adding a column to the entity means adding it here, or a rollback will
# leave that column at its post-advance value — the `restores every mutable
# column` test exists to catch exactly that drift.
STATE_SNAPSHOT_FIELDS = (
    "stageIdx",
    "stageState",
    "pendingBranch",
    "followupPerStage",
    "globalFollowupCount",
    "deniedTargets",
    "concerns",
    "processLog",
    "classificationChain",
    "persistentDeflectionLogged",
    "openingMismatchHandled",
    "mode",
    "activeQuestionText",
    "pendingNextQuestionText",
    "previousQuestionAnswered",
    "consecutiveMetaCount",
    "consecutivePauseCount",
    "consecutiveOffTopicCount",
    "consecutiveProtectedTopicCount",
    "closingMetaTurns",
    "forceCloseAfterNextAnswer",
    "recallAwareAckUsed",
    "priorCandidateMentions",
    "coveredTopics",
    "toolState",
    # Buddy Tech: section / phase / hint / run state of a technical interview.
    # None on general and domain sessions.
    "techState",
)

# B15 (improved mode only): production's list misses `ackState`, so a
# re-answer rollback leaves the acknowledgement planner's state at its
# post-advance value. Improved mode snapshots and restores it too.
# STATE_SNAPSHOT_FIELDS itself stays the production list (parity tests).
IMPROVED_STATE_SNAPSHOT_FIELDS = (*STATE_SNAPSHOT_FIELDS, "ackState")

# A snapshot is a plain dict keyed by STATE_SNAPSHOT_FIELDS.
StateSnapshot = dict

_SNAPSHOT_FIELD_SET = set(STATE_SNAPSHOT_FIELDS)
_IMPROVED_SNAPSHOT_FIELD_SET = set(IMPROVED_STATE_SNAPSHOT_FIELDS)


def state_snapshot_fields() -> tuple[str, ...]:
    """The snapshot field list for the current fidelity mode."""
    return IMPROVED_STATE_SNAPSHOT_FIELDS if get_properties().improved else STATE_SNAPSHOT_FIELDS

_CAMEL_RE = re.compile(r"(?<!^)(?=[A-Z])")


def state_attr_name(field: str) -> str:
    """TS property name (camelCase) → `BuddyInterviewState` attribute (column name)."""
    return _CAMEL_RE.sub("_", field).lower()


def _is_plain_object(value: Any) -> bool:
    return isinstance(value, dict)


def snapshot_interview_state(state: Any) -> StateSnapshot:
    """Deep-copies the mutable columns of a state row. Must be called BEFORE
    `brain.advance()`: the brain mutates the preloaded state object in place
    and hands that same object back as its persist payload, so a copy taken
    afterwards is already the post-advance state."""
    picked: dict[str, Any] = {}
    for field in state_snapshot_fields():
        picked[field] = getattr(state, state_attr_name(field), None)
    # JSON round-trip: the JSON columns are plain data, so this is a faithful
    # deep copy that shares no references with the live entity.
    return json.loads(json.dumps(picked, default=str))


def restorable_state_columns(snapshot: Any) -> Optional[dict[str, Any]]:
    """Turns a stored snapshot back into an UPDATE payload. Only known columns
    are taken, so a snapshot written by an older build (fewer fields) restores
    what it has and a row with unexpected keys cannot write them. Returns None
    when the value is not a snapshot at all, so the caller can fall back rather
    than run an empty UPDATE and believe it rolled back.

    Keys of the returned dict are the TS property names; use
    `state_attr_name()` to assign them onto the entity."""
    if not _is_plain_object(snapshot):
        return None
    allowed = _IMPROVED_SNAPSHOT_FIELD_SET if get_properties().improved else _SNAPSHOT_FIELD_SET
    columns: dict[str, Any] = {}
    found = 0
    for key, value in snapshot.items():
        if key not in allowed:
            continue
        columns[key] = value
        found += 1
    return columns if found > 0 else None


def merge_continuation_transcript(previous: Optional[str], continuation: Optional[str]) -> str:
    """The whole answer, in the order it was spoken. Either half may be empty: a
    candidate can resume after a turn the recogniser closed on silence, or the
    continuation can itself be a stray noise that transcribed to nothing."""
    parts = [js_trim(part if part is not None else "") for part in (previous, continuation)]
    return " ".join(p for p in parts if p)


class AnswerSupersedePlanOk(TypedDict):
    ok: bool  # True
    # The question the candidate is (still) answering.
    interviewerTurn: Any
    # The half-answer to delete.
    candidateTurn: Any
    # The question the brain generated from the half-answer, to delete.
    # None when the brain returned none (the previous advance ended the
    # interview) — there is then nothing to un-ask, only state to restore.
    generatedInterviewerTurn: Any


class AnswerSupersedePlanFail(TypedDict):
    ok: bool  # False
    reason: str


AnswerSupersedePlan = Union[AnswerSupersedePlanOk, AnswerSupersedePlanFail]


def _role(turn: Any) -> str:
    role = turn.role
    return role.value if hasattr(role, "value") else role


def plan_answer_supersede(turns: list, interviewer_turn_id: str) -> AnswerSupersedePlan:
    """Decides whether a continuation may supersede the previous answer, and
    which rows that touches. The invariant it protects: a supersede may only
    ever rewrite the LAST exchange. Once anything exists beyond the question
    the brain generated, the interview has moved on and the half-answer is
    history.

    `turns` is the session's recent tail (any order); only sequence numbers
    and roles are read."""
    interviewer_turn = next(
        (t for t in turns if t.id == interviewer_turn_id and _role(t) == TurnRole.INTERVIEWER.value),
        None,
    )
    if interviewer_turn is None:
        return {
            "ok": False,
            "reason": f"interviewer turn {interviewer_turn_id} is not in this session's recent turns",
        }

    answer_seq = interviewer_turn.sequence_num + 1
    candidate_turn = next(
        (t for t in turns if t.sequence_num == answer_seq and _role(t) == TurnRole.CANDIDATE.value),
        None,
    )
    if candidate_turn is None:
        return {
            "ok": False,
            "reason": f"no answer has been recorded for turn {interviewer_turn_id} yet",
        }

    max_seq = 0
    for t in turns:
        max_seq = max(max_seq, t.sequence_num)
    if max_seq > answer_seq + 1:
        return {
            "ok": False,
            "reason": f"interview has moved on (latest turn #{max_seq}, answer was #{answer_seq})",
        }

    generated_interviewer_turn = next(
        (t for t in turns if t.sequence_num == answer_seq + 1 and _role(t) == TurnRole.INTERVIEWER.value),
        None,
    )

    return {
        "ok": True,
        "interviewerTurn": interviewer_turn,
        "candidateTurn": candidate_turn,
        "generatedInterviewerTurn": generated_interviewer_turn,
    }
