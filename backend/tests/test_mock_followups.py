"""Mock Interview uses the prepared follow-ups of bank_probes.py for its own questions."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import config, db
from buddy.container import Container
from buddy.models.buddy import BuddyInterviewPlan
from buddy.services.buddy import mock_interview as mock
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.timeutil import utc_now

Q1 = "A report query became slow after a data load. What would you do first?"
Q2 = "Two indexes cover the same filter. When would you drop one?"
PROBE = "What might explain it other than the query itself?"
LIVE = "Can you say more about that?"
OK = {"reveals": False, "unknown": False, "correct": True}
SETUP = mock.MockSetup(topic="PostgreSQL", durationMinutes=5)


@pytest.fixture
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'mock.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    monkeypatch.setenv("BUDDY_FIDELITY_MODE", "improved")
    monkeypatch.setenv("BUDDY_DATA_DIR", str(tmp_path))
    config.get_properties.cache_clear()
    db.init_db()
    calls, broken, missing = [], set(), [1]
    live = [LIVE]

    def call(args):
        calls.append(args)
        if args.callType in broken or any(b in args.user for b in broken):
            raise RuntimeError("down")
        if args.callType == "bank_probes":
            body = {"items": [OK]} if "Follow-up:" in args.user else {"points": [
                {"point": "Compare the plan with table statistics.", "probe": PROBE}]}
        else:
            assert args.callType == "m4_evaluator_fast"  # one call per answer
            body = {"action": "probe", "question": live[0], "missingPoint": missing[0]}
        return NS(text=json.dumps(body), latencyMs=1)

    monkeypatch.setitem(Container._instances, BrainLlmClient, NS(call=call))
    with db.db_session() as s:
        s.add(BuddyInterviewPlan(session_id="m1", prompt_version="mock-1", generated_at=utc_now(), plan_json={
            "stages": [{"label": "a", "question": Q1, "evidence": "e"}, {"label": "b", "question": Q2, "evidence": "e"}]}))
    yield NS(calls=calls, broken=broken, missing=missing, live=live, data=tmp_path)
    config.get_properties.cache_clear()


def _plan():
    with db.db_session() as s:
        return s.scalar(select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == "m1"))


def _answer(followups=None):
    state = NS(stage_idx=0, followup_per_stage=followups or {}, consecutive_meta_count=0, active_question_text=Q1)
    session = NS(id="m1", started_at=None, mock_setup=SETUP.model_dump())
    return mock.MockBrain().advance({"session": session, "preloadedPlan": _plan(), "preloadedState": state,
                                     "candidateTurn": NS(content_text="I would look at the query and make it faster.")})


def test_prepared_follow_up_is_asked_and_kept_in_the_session(world):
    mock._prepare_followups("m1", SETUP)
    assert [s["points"][0]["probe"] for s in _plan()["stages"]] == [PROBE, PROBE]
    assert not (world.data / "bank-probes").exists()  # deleted with the session, not shared with roles
    assert _answer()["nextQuestion"] == PROBE
    evaluator = next(c for c in world.calls if c.callType == "m4_evaluator_fast")
    sent = json.loads(evaluator.user)
    assert "points" not in sent["objective"] and sent["expectedPoints"] == {"1": "Compare the plan with table statistics."}
    # one follow-up per question, as before
    assert _answer({"practice_1": 1})["nextQuestion"].endswith(Q2)


def test_live_follow_up_is_used_until_one_is_prepared(world):
    assert _answer()["nextQuestion"] == LIVE
    world.broken.add(Q1)  # this question cannot be prepared; the next one still is
    mock._prepare_followups("m1", SETUP)
    assert ["points" in s for s in _plan()["stages"]] == [False, True]
    world.broken.clear()
    mock._prepare_followups("m1", SETUP)
    for world.missing[0] in (0, 9, -1):  # nothing missing, or a number that is not on the list
        assert _answer()["nextQuestion"] == LIVE
    world.live[0] = "How would you use the table statistics here?"  # names the expected point
    assert _answer()["nextQuestion"] == PROBE
    mock._prepare_followups("deleted", SETUP)  # no plan any more: nothing to do, no error
