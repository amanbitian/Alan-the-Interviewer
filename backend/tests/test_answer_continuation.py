"""Port of `test/server/unit/services/alan/AnswerContinuation.test.ts` (every case).

Entities are stand-in objects carrying the attribute names the Python port
reads (`id`, `sequence_num`, `role`, `content_text`; snapshot fields as the
SQLAlchemy column attribute names).
"""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from buddy.api.schemas.buddy_sessions import SubmitBuddyUtteranceBody
from buddy.services.buddy.answer_continuation import (
    STATE_SNAPSHOT_FIELDS,
    merge_continuation_transcript,
    plan_answer_supersede,
    restorable_state_columns,
    snapshot_interview_state,
    state_attr_name,
)
from buddy.models.buddy.buddy_interview_state import BrainStageState
from buddy.services.buddy.types.enums import TurnRole


def turn(id_: str, sequence_num: int, role: TurnRole, content_text: str | None = None):
    return SimpleNamespace(
        id=id_,
        sequence_num=sequence_num,
        role=role.value,
        content_text=content_text if content_text is not None else f"turn {sequence_num}",
    )


Q1 = turn("q1", 1, TurnRole.INTERVIEWER, "Tell me about your last role.")
A1 = turn("a1", 2, TurnRole.CANDIDATE, "I was a backend engineer")
Q2 = turn("q2", 3, TurnRole.INTERVIEWER, "Which services did you own?")


# ── planAnswerSupersede ──────────────────────────────────────────────────────


def test_finds_the_half_answer_and_the_question_generated_from_it():
    plan = plan_answer_supersede([Q2, A1, Q1], "q1")
    assert plan == {
        "ok": True,
        "interviewerTurn": Q1,
        "candidateTurn": A1,
        "generatedInterviewerTurn": Q2,
    }


def test_is_order_independent_the_orchestrator_fetches_desc():
    assert plan_answer_supersede([Q1, A1, Q2], "q1") == plan_answer_supersede([Q2, A1, Q1], "q1")


def test_allows_a_supersede_when_the_brain_generated_no_next_question():
    # The previous advance ended the interview (closing turn absent). There
    # is nothing to un-ask, only state to restore and the answer to redo.
    plan = plan_answer_supersede([A1, Q1], "q1")
    assert plan["ok"] is True
    assert plan["generatedInterviewerTurn"] is None


def test_declines_when_no_answer_to_that_question_has_been_recorded_yet():
    # Normal first submit that happened to carry the flag, or the previous
    # request never committed — either way there is nothing to roll back.
    plan = plan_answer_supersede([Q1], "q1")
    assert plan["ok"] is False
    assert "no answer" in plan["reason"]


def test_declines_once_the_interview_has_moved_past_the_generated_question():
    # A supersede may only ever rewrite the LAST exchange.
    a2 = turn("a2", 4, TurnRole.CANDIDATE)
    plan = plan_answer_supersede([a2, Q2, A1, Q1], "q1")
    assert plan["ok"] is False
    assert "moved on" in plan["reason"]


def test_declines_an_id_that_is_not_an_interviewer_turn_in_the_tail():
    assert plan_answer_supersede([Q2, A1, Q1], "a1")["ok"] is False
    assert plan_answer_supersede([Q2, A1, Q1], "nope")["ok"] is False


# ── mergeContinuationTranscript ──────────────────────────────────────────────


def test_joins_the_halves_in_spoken_order_with_a_single_space():
    assert (
        merge_continuation_transcript("I was a backend engineer", "at Acme for 3 years.")
        == "I was a backend engineer at Acme for 3 years."
    )


def test_tolerates_an_empty_or_missing_half_on_either_side():
    assert merge_continuation_transcript(None, "only now") == "only now"
    assert merge_continuation_transcript("only before", "") == "only before"
    assert merge_continuation_transcript("  padded  ", "  too  ") == "padded too"
    assert merge_continuation_transcript(None, None) == ""


# ── state snapshot / restore ─────────────────────────────────────────────────

# TS-shaped state literal (camelCase keys), as in the TS fixture.
_STATE_TS = {
    "id": "state-1",
    "sessionId": "sess-1",
    "stageIdx": 2,
    "stageState": BrainStageState.BRANCH.value,
    "pendingBranch": "tooGeneric",
    "followupPerStage": {"s2": 1},
    "globalFollowupCount": 3,
    "deniedTargets": ["x"],
    "concerns": [],
    "processLog": [{"step": "a"}],
    "classificationChain": {"s2": ["specific"]},
    "persistentDeflectionLogged": None,
    "openingMismatchHandled": 1,
    "mode": "waitingForAnswer",
    "activeQuestionText": "Q?",
    "pendingNextQuestionText": None,
    "previousQuestionAnswered": 0,
    "consecutiveMetaCount": 0,
    "consecutivePauseCount": 1,
    "consecutiveOffTopicCount": 0,
    "consecutiveProtectedTopicCount": 0,
    "closingMetaTurns": 0,
    "forceCloseAfterNextAnswer": 0,
    "recallAwareAckUsed": 0,
    "priorCandidateMentions": ["Kafka"],
    "coveredTopics": ["employment"],
    "toolState": {"k": 1},
    "createdAt": datetime(2026, 10, 1),
    "updatedAt": datetime(2026, 10, 1),
}


def state():
    """The entity object: attributes are the column names (snake_case)."""
    return SimpleNamespace(**{state_attr_name(k): json.loads(json.dumps(v, default=str)) for k, v in _STATE_TS.items()})


def test_snapshots_every_mutable_column_and_nothing_else():
    snap = snapshot_interview_state(state())
    assert sorted(snap.keys()) == sorted(STATE_SNAPSHOT_FIELDS)
    assert "id" not in snap
    assert "sessionId" not in snap
    assert "updatedAt" not in snap


def test_restores_every_mutable_column_of_the_entity_guards_against_column_drift():
    # Every column the brain can mutate must be in STATE_SNAPSHOT_FIELDS, or a
    # rollback silently leaves it at its post-advance value. This derives the
    # expected list from the TS fixture's shape (as the TS test does).
    business_columns = [k for k in _STATE_TS if k not in ("id", "sessionId", "session", "createdAt", "updatedAt")]
    from tests.buddy_tech_extensions import EXTRA_STATE_FIELDS

    assert sorted(STATE_SNAPSHOT_FIELDS) == sorted([*business_columns, *EXTRA_STATE_FIELDS])


def test_is_a_deep_copy_that_the_brain_cannot_mutate_afterwards():
    live = state()
    snap = snapshot_interview_state(live)
    live.followup_per_stage["s2"] = 99
    live.denied_targets.append("y")
    live.stage_idx = 7
    assert snap["followupPerStage"] == {"s2": 1}
    assert snap["deniedTargets"] == ["x"]
    assert snap["stageIdx"] == 2


def test_round_trips_through_restorable_state_columns():
    snap = snapshot_interview_state(state())
    restore = restorable_state_columns(json.loads(json.dumps(snap)))
    assert restore == snap


def test_ignores_unknown_keys_and_refuses_non_snapshots():
    assert restorable_state_columns({"stageIdx": 1, "id": "evil", "sessionId": "evil"}) == {"stageIdx": 1}
    assert restorable_state_columns({"id": "only-identity"}) is None
    assert restorable_state_columns(None) is None
    assert restorable_state_columns("{}") is None
    assert restorable_state_columns([1, 2]) is None


# ── SubmitBuddyUtteranceBody.supersedesAnswerToTurnId ─────────────────────────

_BASE = {"audio": "AAAA", "mimeType": "audio/webm", "clientTranscript": "hello"}


def test_supersedes_answer_to_turn_id_is_optional():
    SubmitBuddyUtteranceBody.model_validate(_BASE)


def test_supersedes_answer_to_turn_id_must_be_a_uuid_when_present():
    SubmitBuddyUtteranceBody.model_validate({**_BASE, "supersedesAnswerToTurnId": "b6c1aaf1-e201-426c-9724-c2b0c009f1a4"})
    with pytest.raises(ValidationError):
        SubmitBuddyUtteranceBody.model_validate({**_BASE, "supersedesAnswerToTurnId": "not-a-uuid"})
