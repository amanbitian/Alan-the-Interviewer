from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from buddy import db
from buddy.api.auth import generate_token
from buddy.container import Container
from buddy.main import app
from buddy.models.buddy import BuddyInterviewSession
from buddy.queues import BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, BUDDY_POST_SESSION_JOB_QUEUE, run_pending
from buddy.services.buddy.abandon_stale_sessions_service import AbandonStaleSessionsService
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.services.buddy.media_service import MediaService
from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService
from buddy.services.buddy.reviewer_service import ReviewerService
from buddy.timeutil import utc_now


@pytest.mark.parametrize("topic", ["PostgreSQL indexing", "Public speaking"])
def test_mock_voice_interview_resumes_and_coaches_from_saved_answers(tmp_path, monkeypatch, topic):
    engine = create_engine(f"sqlite:///{tmp_path / 'mock.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    monkeypatch.setattr(MediaService, "root", lambda self: tmp_path / "media")
    db.init_db()
    feedback_failures = 2 if topic == "Public speaking" else 0
    evaluator_calls = 0
    turn_reads: list[str] = []

    def count_turn_reads(_conn, _cursor, statement, _params, _context, _executemany):
        if statement.startswith("SELECT") and any(
            f"FROM {table}" in statement
            for table in ("alan_interview_turns", "alan_interview_plans", "alan_interview_states")
        ):
            turn_reads.append(statement)

    def model_call(args):
        nonlocal feedback_failures, evaluator_calls
        payload = json.loads(args.user)
        if args.callType == "m1_plan":
            assert payload["setup"]["topic"] == topic
            assert payload["setup"]["focus"] == "Explain trade-offs"
            assert payload["objectiveCount"] == 2
            result = {"objectives": [
                {"label": "Fundamentals", "question": f"How do you approach {topic}?", "evidence": "Concrete example"},
                {"label": "Practical judgment", "question": "When would you change course?", "evidence": "Trade-offs"},
            ]}
        elif args.callType == "m4_evaluator_fast":
            evaluator_calls += 1
            assert "measure the result" in payload["answer"]
            result = {"action": "probe", "question": "What would you measure first?"}
        else:
            assert args.callType == "m5_scorer"
            if feedback_failures:
                feedback_failures -= 1
                raise RuntimeError("Practice model temporarily unavailable")
            answer_id = payload["answers"][0]["answerId"]
            result = {
                "assessedAnswerIds": [answer_id],
                "strengths": [{"answerId": answer_id, "feedback": "You proposed measuring the outcome."}],
                "improvements": [{"answerId": 500, "feedback": "This answer does not exist."}],
                "nextStep": "Practice choosing a concrete measurement.",
            }
        return SimpleNamespace(text=json.dumps(result))

    monkeypatch.setitem(Container._instances, BrainLlmClient, SimpleNamespace(call=model_call))

    def headers(user):
        return {"Authorization": f"Bearer {generate_token(user)}"}

    client = TestClient(app)
    candidate = headers(501)

    def ok(response):
        assert response.is_success, response.text
        return response.json()["data"]

    launch = {
        "launchId": str(uuid4()), "consentSigned": True, "topic": topic,
        "focus": "Explain trade-offs", "difficulty": "beginner", "durationMinutes": 5,
    }
    path = "/api/buddy/mock-interviews"
    assert client.post(path, json={**launch, "topic": "  "}, headers=candidate).status_code == 400
    assert client.post(path, json={**launch, "consentSigned": False}, headers=candidate).status_code == 400
    sid = ok(client.post(path, json=launch, headers=candidate))["sessionId"]
    assert ok(client.post(path, json=launch, headers=candidate))["sessionId"] == sid
    assert client.get(f"{path}/{sid}", headers=headers(502)).status_code == 403
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 1
    status = ok(client.get(f"{path}/{sid}", headers=candidate))
    assert status["planReady"] and status["interviewType"] == "mock_interview"

    session = f"/api/buddy/sessions/{sid}"
    ok(client.post(f"{session}/consent", json={
        "recordingConsent": True, "biometricConsent": False, "consentTextVersion": "mock-1",
    }, headers=candidate))
    check = {"cameraAvailable": False, "screenShareAvailable": False, "microphoneAvailable": False}
    assert ok(client.post(f"{session}/device-check", json=check, headers=candidate))["missing"] == ["microphone"]
    check["microphoneAvailable"] = True
    assert ok(client.post(f"{session}/device-check", json=check, headers=candidate))["ready"]

    start = ok(client.post(f"{session}/start", headers=candidate))
    opening = start["turn"]
    assert topic in opening["contentText"]
    assert 0 < start["remainingMs"] <= 300_000
    assert start["earlierTurns"] == []
    first_status = ok(client.get(f"{path}/{sid}", headers=candidate))
    assert 0 < first_status["remainingMs"] <= start["remainingMs"]

    spoken = "I would start with a concrete example and measure the result."
    utterance = {
        "audio": "dGVzdA==", "mimeType": "audio/webm", "clientTranscript": spoken,
        "answersTurnId": opening["turnId"],
    }
    event.listen(engine, "before_cursor_execute", count_turn_reads)
    try:
        followup = ok(client.post(f"{session}/utterance", json=utterance, headers=candidate))["nextTurn"]
    finally:
        event.remove(engine, "before_cursor_execute", count_turn_reads)
    assert sum("FROM alan_interview_turns" in read for read in turn_reads) == 1
    assert sum("FROM alan_interview_plans" in read for read in turn_reads) == 1
    assert all("JOIN alan_interview_states" in read for read in turn_reads if "FROM alan_interview_plans" in read)
    assert followup["contentText"] == "What would you measure first?"
    resumed_start = ok(client.post(f"{session}/start", headers=candidate))
    resumed = resumed_start["turn"]
    assert resumed["turnId"] == followup["turnId"]
    assert 0 < resumed_start["remainingMs"] <= first_status["remainingMs"]
    # A resumed session shows the conversation so far, without the current question twice.
    assert resumed_start["earlierTurns"] == [
        {"role": "buddy", "text": opening["contentText"]}, {"role": "you", "text": spoken},
    ]
    duplicate = ok(client.post(f"{session}/utterance", json=utterance, headers=candidate))["nextTurn"]
    assert duplicate["turnId"] == resumed["turnId"]

    if topic == "PostgreSQL indexing":
        continued = ok(client.post(f"{session}/utterance", json={
            "audio": utterance["audio"], "mimeType": utterance["mimeType"],
            "supersedesAnswerToTurnId": opening["turnId"],
            "clientTranscript": "I would check the query plan as well.",
        }, headers=candidate))
        assert continued["supersededPreviousAnswer"]
        assert continued["transcript"] == f"{spoken} I would check the query plan as well."
        spoken = continued["transcript"]
        resumed = continued["nextTurn"]
        repeat = {**utterance, "answersTurnId": resumed["turnId"], "clientTranscript": "Could you repeat that?"}
        before_repeat = evaluator_calls
        resumed = ok(client.post(f"{session}/utterance", json=repeat, headers=candidate))["nextTurn"]
        assert resumed["contentText"] == "Sure. What would you measure first?"
        assert evaluator_calls == before_repeat

    with db.db_session() as transaction:
        transaction.get(BuddyInterviewSession, sid).started_at = utc_now() - timedelta(minutes=7)
    if topic == "Public speaking":
        Container.get(AbandonStaleSessionsService).complete_expired_mock_interviews()
    else:
        late = {**utterance, "answersTurnId": resumed["turnId"], "clientTranscript": "A late answer."}
        assert ok(client.post(f"{session}/utterance", json=late, headers=candidate))["nextTurn"] is None

    ok(client.post(f"{session}/complete", headers=candidate))
    if topic == "Public speaking":
        assert run_pending([BUDDY_POST_SESSION_JOB_QUEUE], include_delayed=True) == 2
        failed = ok(client.get(f"{path}/{sid}", headers=candidate))
        assert failed["status"] == "failed" and not failed["retryPending"]
        retry = f"{path}/{sid}/retry-feedback"
        assert client.post(retry, headers=headers(502)).status_code == 403
        ok(client.post(retry, headers=candidate))
        ok(client.post(retry, headers=candidate))
    assert run_pending([BUDDY_POST_SESSION_JOB_QUEUE]) == 1
    done = ok(client.get(f"{path}/{sid}", headers=candidate))
    assert done["status"] == "completed" and done["recommendedAction"] is None
    feedback = done["feedback"]
    assert feedback["answerCount"] == (2 if topic == "PostgreSQL indexing" else 1)
    assert feedback["strengths"][0]["answer"] == spoken
    assert feedback["improvements"] == []
    assert feedback["notAssessed"] == ["Practical judgment"]
    assert Container.get(ReviewerService).list_sessions({"userId": 501})["total"] == 0
    assert Container.get(PostSessionPipelineService).enqueue_rescore_for_targets({"submitIds": [0]})["enqueued"] == 0


def test_mock_question_preparation_can_be_retried_in_the_same_session(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'mock.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    model_up = False

    def model_call(args):
        assert args.callType == "m1_plan"
        if not model_up:
            raise RuntimeError("Practice model temporarily unavailable")
        return SimpleNamespace(text=json.dumps({"objectives": [
            {"label": "Basics", "question": "How would you explain an index?", "evidence": "A clear model"},
            {"label": "Judgment", "question": "When would you drop one?", "evidence": "Trade-offs"},
        ]}))

    monkeypatch.setitem(Container._instances, BrainLlmClient, SimpleNamespace(call=model_call))
    client = TestClient(app)
    candidate = {"Authorization": f"Bearer {generate_token(601)}"}
    stranger = {"Authorization": f"Bearer {generate_token(602)}"}

    def ok(response):
        assert response.is_success, response.text
        return response.json()["data"]

    path = "/api/buddy/mock-interviews"
    sid = ok(client.post(path, json={
        "launchId": str(uuid4()), "consentSigned": True, "topic": "PostgreSQL indexing",
        "focus": "", "difficulty": "beginner", "durationMinutes": 5,
    }, headers=candidate))["sessionId"]
    retry = f"{path}/{sid}/retry-plan"

    # Not failed yet: nothing to retry.
    ok(client.post(retry, headers=candidate))
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE], include_delayed=True) == 3
    failed = ok(client.get(f"{path}/{sid}", headers=candidate))
    assert failed["planFailed"] and not failed["planReady"] and not failed["retryPending"]

    assert client.post(retry, headers=stranger).status_code == 403
    model_up = True
    ok(client.post(retry, headers=candidate))
    ok(client.post(retry, headers=candidate))  # a double click queues one retry
    retrying = ok(client.get(f"{path}/{sid}", headers=candidate))
    assert not retrying["planFailed"] and not retrying["planReady"]

    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 1
    ready = ok(client.get(f"{path}/{sid}", headers=candidate))
    assert ready["planReady"] and not ready["planFailed"]
    ok(client.post(retry, headers=candidate))  # already prepared: a no-op
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 0
