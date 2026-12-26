"""The session around a practice interview: resuming, the time limit, and trying again after the model was away."""
from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import event

from buddy import db
from buddy.api.auth import generate_token
from buddy.container import Container
from buddy.models.buddy import BuddyInterviewSession
from buddy.queues import BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, BUDDY_POST_SESSION_JOB_QUEUE, run_pending
from buddy.services.buddy.abandon_stale_sessions_service import AbandonStaleSessionsService
from buddy.services.buddy.blueprint import prepare, scoring
from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService
from buddy.services.buddy.reviewer_service import ReviewerService
from buddy.timeutil import utc_now
from tests.test_blueprint_interview import SETUP, blueprint, stage, turn, world  # noqa: F401 - `world` is a fixture

STRANGER = {"Authorization": f"Bearer {generate_token(602)}"}
SPOKEN = "I keep each value for five minutes and measure the result."


def view(world, sid):
    return world.ok(world.client.get(f"/api/buddy/mock-interviews/{sid}", headers=world.me))


def answer(room, text, **changes):
    return {"audio": "dGVzdA==", "mimeType": "audio/webm", "clientTranscript": text, "answersTurnId": room.turn["turnId"], **changes}


def test_starting_needs_consent_and_the_same_launch_is_one_session(world):
    launch = {"launchId": str(uuid4())}
    assert world.create(consentSigned=False, **launch).status_code == 400
    sid = world.ok(world.create(**launch))["sessionId"]
    assert world.ok(world.create(**launch))["sessionId"] == sid
    assert world.client.get(f"/api/buddy/mock-interviews/{sid}", headers=STRANGER).status_code == 403
    assert world.client.post("/api/buddy/mock-interviews", json={"topic": "Kafka"}, headers=world.me).status_code in (404, 405), "the old way is gone"
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 1
    assert view(world, sid)["interviewType"] == "mock_interview"
    base = f"/api/buddy/sessions/{sid}"
    world.ok(world.client.post(f"{base}/consent", json={
        "recordingConsent": True, "biometricConsent": False, "consentTextVersion": "mock-1"}, headers=world.me))
    check = {"cameraAvailable": False, "screenShareAvailable": False, "microphoneAvailable": False}
    assert world.ok(world.client.post(f"{base}/device-check", json=check, headers=world.me))["missing"] == ["microphone"]


def test_a_reload_goes_on_where_it_stopped_and_an_answer_counts_once(world):
    room = world.start(blueprint(stage(1), stage(2)))
    opening, reads = room.turn, []

    def count(_conn, _cursor, statement, *_):
        if statement.startswith("SELECT") and "FROM alan_interview_plans" in statement:
            reads.append(statement)

    first = world.ok(world.client.post(f"{room.base}/start", headers=world.me))
    assert 0 < first["remainingMs"] <= 30 * 60_000 and first["earlierTurns"] == []
    engine = db.engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        said = answer(room, SPOKEN)
        world.replies[:] = [turn("follow_up", "What would you measure first?", [1], 2)]
        asked = world.ok(world.client.post(f"{room.base}/utterance", json=said, headers=world.me))["nextTurn"]
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert asked["contentText"] == "What would you measure first?" and len(reads) == 1, "the plan is read once for each answer"

    again = world.ok(world.client.post(f"{room.base}/start", headers=world.me))
    assert again["turn"]["turnId"] == asked["turnId"] and 0 < again["remainingMs"] <= first["remainingMs"]
    # The conversation so far, without the open question twice.
    assert again["earlierTurns"] == [{"role": "buddy", "text": opening["contentText"]}, {"role": "you", "text": SPOKEN}]
    twice = world.ok(world.client.post(f"{room.base}/utterance", json=said, headers=world.me))["nextTurn"]
    assert twice["turnId"] == asked["turnId"]

    # They went on talking: both parts are one answer.
    world.replies[:] = [turn("follow_up", "What would you measure first?", [1], 2)]
    more = world.ok(world.client.post(f"{room.base}/utterance", json={
        "audio": "dGVzdA==", "mimeType": "audio/webm", "supersedesAnswerToTurnId": opening["turnId"],
        "clientTranscript": "I would check the logs as well."}, headers=world.me))
    assert more["supersededPreviousAnswer"] and more["transcript"] == f"{SPOKEN} I would check the logs as well."


def test_after_the_time_is_up_an_answer_ends_the_interview(world):
    room = world.start(blueprint(stage(1), stage(2)))
    with db.db_session() as s:
        s.get(BuddyInterviewSession, room.sid).started_at = utc_now() - timedelta(minutes=32)
    assert room.say("A late answer.") is None


def test_the_report_can_be_made_again_when_the_model_was_away(world):
    room = world.start(blueprint(stage(1), stage(2)))
    room.say(SPOKEN, turn("next", "Okay.", [1]))
    with db.db_session() as s:
        s.get(BuddyInterviewSession, room.sid).started_at = utc_now() - timedelta(minutes=32)
    down = [True]

    def score(plan, record, ask, judged=None, second_look=False, pause=None):
        if down[0]:
            raise RuntimeError("Practice model temporarily unavailable")
        return {"kind": "blueprint", "answerCount": len(record), "sections": []}

    world.monkeypatch.setattr(scoring, "score", score)
    Container.get(AbandonStaleSessionsService).complete_expired_mock_interviews()
    assert run_pending([BUDDY_POST_SESSION_JOB_QUEUE], include_delayed=True) == 2, "it tries twice by itself"
    failed = view(world, room.sid)
    assert failed["status"] == "failed" and not failed["retryPending"]
    retry = f"/api/buddy/mock-interviews/{room.sid}/retry-feedback"
    assert world.client.post(retry, headers=STRANGER).status_code == 403
    down[0] = False
    world.ok(world.client.post(retry, headers=world.me))
    world.ok(world.client.post(retry, headers=world.me))    # a double click
    assert run_pending([BUDDY_POST_SESSION_JOB_QUEUE]) == 1
    done = view(world, room.sid)
    assert done["status"] == "completed" and done["feedback"]["kind"] == "blueprint" and done["recommendedAction"] is None
    # Practice never shows up among the real candidates.
    assert Container.get(ReviewerService).list_sessions({"userId": 601})["total"] == 0
    assert Container.get(PostSessionPipelineService).enqueue_rescore_for_targets({"submitIds": [0]})["enqueued"] == 0


def test_preparing_the_questions_can_be_tried_again_in_the_same_session(world):
    build, down = prepare.builder.build, [True]

    def shaky(*args, **kwargs):
        if down[0]:
            raise RuntimeError("no plan")
        return build(*args, **kwargs)

    world.monkeypatch.setattr(prepare.builder, "build", shaky)
    sid = world.ok(world.create(SETUP))["sessionId"]
    retry = f"/api/buddy/mock-interviews/{sid}/retry-plan"
    world.ok(world.client.post(retry, headers=world.me))    # not failed yet: nothing to do
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE], include_delayed=True) == 3
    failed = view(world, sid)
    assert failed["planFailed"] and not failed["planReady"] and not failed["retryPending"]

    assert world.client.post(retry, headers=STRANGER).status_code == 403
    down[0] = False
    world.ok(world.client.post(retry, headers=world.me))
    world.ok(world.client.post(retry, headers=world.me))    # a double click queues one
    assert not view(world, sid)["planFailed"]
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 1
    assert view(world, sid)["planReady"]
    world.ok(world.client.post(retry, headers=world.me))    # already prepared
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 0
