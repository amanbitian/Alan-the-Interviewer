"""The Quality tab: right numbers from what interviews saved, and "not measured" (None) when there is nothing."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from buddy import db, main
from buddy.api import rooms
from buddy.api.auth import generate_token, get_current_user, require_admin
from buddy.models.buddy import BuddyAuditLog, BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn, BuddyLlmCall
from buddy.models.buddy.buddy_learner import BuddyQuestionCheck
from buddy.models.buddy.buddy_local_turn_timing import BuddyLocalTurnTiming
from buddy.services.buddy import quality_numbers, transcript_check
from buddy.services.buddy.blueprint import talk_bank
from buddy.services.buddy.mock_interview import create_mock
from buddy.timeutil import utc_now


@pytest.fixture
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'quality.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()

    def interview(feedback=None, status="completed", days_ago=1, **setup):
        at, sid = utc_now() - timedelta(days=days_ago), str(uuid4())
        create_mock(601, sid, {"kind": "blueprint", "topic": "Test", "setup": setup})
        with db.db_session() as s:
            row = s.get(BuddyInterviewSession, sid)
            row.status, row.started_at, row.completed_at, row.mock_feedback = status, at, at, feedback
        return sid

    yield SimpleNamespace(interview=interview)
    engine.dispose()


def add(*rows):
    with db.db_session() as s:
        s.add_all(rows)


def report(*questions, clear=None, agreement=None, judged=None):
    return {"result": {"verdict": "pass", "performance": 4}, "questions": list(questions), "judged": judged or {},
            "indicators": {"transcript": {"value": clear}, "agreement": agreement or {}}}


def answer(group, score=4, state="answered", repeats=None):
    return {"id": group, "score": score, "state": state, "repeats": repeats}


def test_nothing_measured_is_not_zero(world):
    found = quality_numbers.numbers(30)
    assert found["scoredAnswers"] is None and found["secondLook"]["share"] is None and found["transcript"]["doubt"] is None
    assert found["backup"]["turns"] is None and found["silence"]["typicalMs"] is None and found["failed"]["interviews"] is None
    assert found["badQuestions"]["reports"] is None


def test_scores_looks_and_transcripts(world):
    looks = {"g1": {"again": [{}]}, "g2": {"again": [{}, {}]}, "g3": {}}
    world.interview(report(answer("g1"), answer("g2"), answer("g3"), answer("g4", None, "failed"), answer("g5", repeats="g1"), clear=90, judged=looks))
    world.interview(report(answer("g1"), clear=70, judged={"g1": {"again": [{}]}}, agreement={"value": 0.8, "questionId": "g1"}))
    world.interview(report(answer("g1")), extraRoundOf="other")      # counted with its first interview
    world.interview(None, status="failed")
    world.interview(report(answer("g1"), clear=10), days_ago=20)
    found = quality_numbers.numbers(7)
    assert (found["interviews"], found["scoredAnswers"]) == (2, 4)
    assert found["secondLook"] == {"answers": 3, "share": 0.75, "differed": 2, "differedShare": 0.6667}
    assert found["transcript"]["doubt"] == 0.2
    assert found["failed"] == {"interviews": 1, "allInterviews": 4, "answers": 1}
    assert quality_numbers.numbers(30)["interviews"] == 3


def test_backup_silence_listens_and_reports(world):
    sid, now, heard = world.interview(report(answer("g1"))), utc_now(), [str(uuid4()) for _ in range(3)]
    add(BuddyInterviewState(session_id=sid, followup_per_stage={"without_model": {"total": 1}}, denied_targets=[], concerns=[]),
        *(BuddyInterviewTurn(session_id=sid, sequence_num=n, role="candidate", content_text="x") for n in (1, 3, 5, 7)),
        *(BuddyInterviewTurn(id=turn, session_id=sid, sequence_num=n, role="interviewer", content_text="x") for n, turn in zip((2, 4, 6), heard)),
        *(BuddyLocalTurnTiming(session_id=sid, interviewer_turn_id=turn, total_silence_ms=ms)
          for turn, ms in zip([*heard, str(uuid4())], (1000, 2000, 9000, 60000))),      # the last reply was taken back
        BuddyLlmCall(session_id=sid, call_type="m4_blueprint_backup", provider="local", model="m", request={}, is_error=0),
        BuddyAuditLog(session_id=sid, actor_type="system", action=transcript_check.ACTION, payload={"total": 6, "unreadable": 1, "answers": [{}]}),
        BuddyQuestionCheck(question="skill:gone", kind="report"), BuddyQuestionCheck(question="skill:gone", kind="report"),
        BuddyQuestionCheck(question="skill:gone", kind="report", created_at=now - timedelta(days=40)))
    found = quality_numbers.numbers(30)
    assert found["backup"] == {"turns": 1, "allTurns": 4, "share": 0.25, "smallModel": 1}
    assert (found["silence"]["replies"], found["silence"]["typicalMs"], found["silence"]["worstMs"], found["silence"]["level"]) == (3, 2000, 9000, "good")
    assert (found["transcript"]["listenedAgain"], found["transcript"]["differedShare"]) == (5, 0.2)
    assert (found["badQuestions"]["reports"], found["badQuestions"]["questions"]) == (2, 1)
    assert found["badQuestions"]["most"] == [{"question": "A question that is no longer in the bank", "reports": 2}]


def test_labels_count_every_question_once(world):
    for bank in quality_numbers.numbers(7)["labels"]:
        assert bank["total"] == sum(row["count"] for row in bank["labels"]) == len(list(talk_bank.every_record(bank["bank"])))


def test_only_an_admin_and_only_known_periods(world):
    app = FastAPI(exception_handlers=main.app.exception_handlers)
    app.include_router(rooms.router)
    client = TestClient(app)
    person = {"Authorization": f"Bearer {generate_token(601)}"}
    assert client.get("/api/buddy/rooms/quality", headers=person).status_code == 401
    app.dependency_overrides[require_admin] = app.dependency_overrides[get_current_user] = lambda: {}
    assert client.get("/api/buddy/rooms/quality?days=90").json()["data"]["days"] == 90
    assert client.get("/api/buddy/rooms/quality?days=8").status_code == 400


def test_live_points_against_the_report():
    plan = {"stages": [{"id": "s1", "points": [{"point": "a"}, {"point": "b"}]}, {"id": "s2", "points": [{"point": "c"}]}], "reserve": []}
    report_ = {"questions": [{"right": [{"point": "a"}, {"point": "b"}], "missing": []}, {"right": [], "missing": ["c"]}]}
    kept = {"practice_1": {"said": [1]}, "practice_2": {"said": []}}
    assert quality_numbers._live_points([(plan, kept, report_)]) == {"points": 3, "share": 0.6667}
    assert quality_numbers._live_points([]) == {"points": None, "share": None}


def test_repeats_and_people(world):
    found = quality_numbers.numbers(30)
    assert found["repeated"]["interviews"] is None and found["people"] == {"buddy": None, "eachOther": None} and found["live"]["share"] is None
    assert quality_numbers._repeated([{"notes": ["You have had every question here, so one is repeated."]}, {}]) == {"interviews": 1, "share": 0.5}
