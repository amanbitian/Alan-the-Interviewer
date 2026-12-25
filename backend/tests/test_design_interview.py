"""The spoken interview about a Design practice question (design_interview.py)."""
from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import db
from buddy.api.auth import generate_token
from buddy.container import Container
from buddy.errors import NotFoundError
from buddy.main import app
from buddy.models.buddy import BuddyInterviewTurn
from buddy.queues import BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, BUDDY_POST_SESSION_JOB_QUEUE, run_pending
from buddy.services.buddy import design_interview as design
from buddy.services.buddy.blueprint import builder, checks, design_bank, inputs
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.services.buddy.media_service import MediaService

CASE = "design-social-1"  # a full case study
SHORT = "design-reliability-1"


@pytest.fixture
def room(tmp_path, monkeypatch):
    """`room(question)` starts an interview; `say(text)` returns Buddy's next turn."""
    engine = create_engine(f"sqlite:///{tmp_path / 'design.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    monkeypatch.setattr(MediaService, "root", lambda self: tmp_path / "media")
    db.init_db()
    monkeypatch.setattr(design_bank, "setup_for", lambda question_id: None)     # the small talk of this file, also for full questions
    client, me = TestClient(app), {"Authorization": f"Bearer {generate_token(501)}"}
    calls, replies = [], []

    def model_call(args):
        calls.append(args)
        reply = replies.pop(0) if replies else RuntimeError("model is down")
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(text=json.dumps(reply))

    monkeypatch.setitem(Container._instances, BrainLlmClient, SimpleNamespace(call=model_call))

    def ok(response):
        assert response.is_success, response.text
        return response.json()["data"]

    def start(question):
        body = {"questionId": question, "launchId": str(uuid4()), "consentSigned": True}
        assert client.post("/api/buddy/design-interviews", json={**body, "consentSigned": False}, headers=me).status_code == 400
        sid = ok(client.post("/api/buddy/design-interviews", json=body, headers=me))["sessionId"]
        assert ok(client.post("/api/buddy/design-interviews", json=body, headers=me))["sessionId"] == sid
        assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 1
        base = f"/api/buddy/sessions/{sid}"
        ok(client.post(f"{base}/consent", json={
            "recordingConsent": True, "biometricConsent": False, "consentTextVersion": "mock-1"}, headers=me))
        ok(client.post(f"{base}/device-check", json={
            "cameraAvailable": False, "screenShareAvailable": False, "microphoneAvailable": True}, headers=me))
        room.sid, room.turn = sid, ok(client.post(f"{base}/start", headers=me))["turn"]
        return room.turn

    def say(text, *model_replies):
        replies[:] = model_replies
        room.turn = ok(client.post(f"/api/buddy/sessions/{room.sid}/utterance", json={
            "audio": "dGVzdA==", "mimeType": "audio/webm", "clientTranscript": text, "answersTurnId": room.turn["turnId"],
        }, headers=me))["nextTurn"]
        return room.turn

    def finish(*model_replies):
        replies[:] = model_replies
        ok(client.post(f"/api/buddy/sessions/{room.sid}/complete", headers=me))
        run_pending([BUDDY_POST_SESSION_JOB_QUEUE], include_delayed=True)
        return ok(client.get(f"/api/buddy/mock-interviews/{room.sid}", headers=me))

    room = SimpleNamespace(start=start, say=say, finish=finish, calls=calls, client=client, me=me)
    return room


def test_every_design_question_gives_a_plan():
    files = [path for path in design.TOPICS_DIR.glob("*.json") if path.stem != "index"]
    assert len(files) >= 14
    for path in files:
        for number in range(1, len(json.loads(path.read_text(encoding="utf-8"))) + 1):
            question_id = f"{path.stem}-{number}"
            plan = design.build_plan(design.load_question(question_id))
            assert design.setup_for(question_id)["durationMinutes"] in (10, 15, 30)
            assert plan["hint"] and plan["stages"][0]["points"], question_id
            for stage in plan["stages"]:
                assert stage["question"] and "`" not in stage["question"], question_id
                assert stage["kind"] in design.WEIGHTS and stage["kind"] in design.MAX_TURNS


def test_full_questions_use_the_full_interview(room, monkeypatch):
    monkeypatch.undo()
    assert design_bank.setup_for(SHORT) is None
    for question in design_bank._index():
        setup = design_bank.setup_for(question["id"])
        assert not inputs.check(setup)["errors"], question["id"]
        plan = builder.build(setup, exclude={f"design:{question['id']}"})
        assert not checks.check_blueprint(plan), question["id"]
        assert {x["source"]["ref"] for x in plan["stages"]} == {f"design:{question['id']}"}
        assert builder.title_of(setup) == setup["topic"]


@pytest.mark.parametrize("question_id", ["design-social-0", "design-social-999", "index-1", "../index-1", "nope-1", ""])
def test_unknown_questions_are_refused(question_id):
    with pytest.raises(NotFoundError):
        design.load_question(question_id)


@pytest.mark.parametrize(("text", "wanted"), [
    ("Can you give me a hint?", "hint"), ("I'm really stuck here.", "hint"), ("Please help me.", "hint"),
    ("Can you explain it to me?", "teach"), ("Teach me how a CDN works.", "teach"), ("What is the right answer?", "teach"),
    ("Give me a moment to think.", "wait"), ("Let me think.", "wait"), ("Could you repeat the question?", "repeat"),
    ("Let's skip this question.", "next"), ("Let's stop here.", "finish"),
    ("Let me explain it with an example.", None), ("The cache would help me avoid the database.", None),
    ("The worker waits for the queue and then moves on to the next message.", None),
    ("I would explain the numbers first.", None), ("Are photos and videos both allowed?", None),
])
def test_requests_in_plain_words(text, wanted):
    assert design.spoken_request(text) == wanted


def test_a_long_answer_is_never_a_request():
    assert design.spoken_request("I would give the client a hint about the next page. " * 4) is None


def test_buddy_follows_up_helps_and_moves_on(room):
    opening = room.start(CASE)
    assert "500 million people" in opening["contentText"] and "hint" in opening["contentText"]

    reply = room.say("Is it only photos?", {"pointsSaid": [1], "move": "answer", "about": 1, "say": "Photos only. What else?"})
    assert reply["contentText"] == "Photos only. What else?"
    assert room.calls[-1].callType == "m4_design" and "Photos only, or video too?" in room.calls[-1].user

    # The last open question is answered before the next part starts.
    assert design._without_last_question("By time. Rank it later. What else?") == "By time. Rank it later."
    before = len(room.calls)
    assert room.say("Give me a moment to think.")["isWait"]
    assert room.say("Could you repeat that?")["contentText"] == "Sure. Photos only. What else?"
    assert room.say("Let's skip this question.")["promptId"].startswith("brain_practice_2_")
    assert len(room.calls) == before, "plain requests need no model"

    # The candidate asked for a hint, so it is a hint whatever the model prefers.
    hint = room.say("Can you give me a hint?", {"pointsSaid": [], "move": "next", "about": 1, "say": "Use the seconds in a day."})
    assert hint["promptId"] == "brain_practice_2_hint"
    assert hint["contentText"] == "Use the seconds in a day. How would you go on?"
    # Not knowing after a hint gets an explanation.
    lesson = room.say("I don't know.", {"pointsSaid": [], "move": "hint", "about": 1, "say": "A day has 86,400 seconds."})
    assert lesson["promptId"] == "brain_practice_2_teach" and lesson["contentText"].endswith("?")


def test_a_part_ends_when_every_point_was_made_or_it_takes_too_long(room):
    room.start(SHORT)
    follow_up = {"pointsSaid": [1, 2], "move": "follow_up", "about": 3, "say": "And the downside?"}
    assert room.say("Nobody waits and nothing is lost.", follow_up)["promptId"].startswith("brain_practice_1_")
    done = room.say("It is steady, but later and maybe twice.", {**follow_up, "pointsSaid": [3, 4, 99]})
    assert done["promptId"].startswith("brain_practice_2_") and "more workers" in done["contentText"]
    # The second question has no list of points: the limit ends it.
    for ask in ("Which server do you mean?", "When does that happen?", "Who gets the alarm at night?"):
        assert room.say("I would look at the server.", {**follow_up, "say": ask})["contentText"] == ask
    assert room.say("I would look at the server.", follow_up)["awaiting"] == "interview_complete"


def test_buddy_does_not_insist_and_remembers_the_whole_interview(room):
    room.start(CASE)
    ask = {"pointsSaid": [], "move": "follow_up", "about": 1, "say": "How many new photos arrive every second?"}
    room.say("I want to know what a photo weighs.", ask)
    for number in range(2):
        room.say(f"Let us talk about thing number {number} first.", {**ask, "move": "challenge", "say": f"Why {number}?"})
    assert "what a photo weighs" in room.calls[-1].user, "the first answer is still known"
    turn = room.say("Then I store them.", {**ask, "say": "So how many new photos arrive every second?"})
    assert turn["promptId"] == "brain_practice_2_primary" and "new photos" not in turn["contentText"]


def test_the_interview_goes_on_when_the_model_is_down(room):
    room.start(SHORT)
    assert "Think about this" in room.say("Give me a hint please.")["contentText"]
    assert "The sender does not wait" in room.say("Can you explain it to me?")["contentText"]
    assert room.say("So the sender does not wait for the other side.")["promptId"].startswith("brain_practice_2_")


def test_score_counts_help_and_unanswered_parts(room):
    room.start(CASE)
    room.say("Let's skip this question.")
    room.say("Let's skip this question.")
    room.say("Can you give me a hint?", {"pointsSaid": [], "move": "hint", "about": 1, "say": "Where do big files belong?"})
    spoken = "Photos go to object storage and the database keeps the facts."
    room.say(spoken, {"pointsSaid": [1, 2], "move": "challenge", "about": 5, "say": "How is the feed built?"})
    with db.db_session() as s:
        saved = s.execute(select(BuddyInterviewTurn.sequence_num, BuddyInterviewTurn.content_text)
                          .where(BuddyInterviewTurn.session_id == room.sid, BuddyInterviewTurn.role == "candidate")).all()
    assert [text for _, text in saved][-1] == spoken, "everything said is stored"
    answer_id = saved[-1][0]

    done = room.finish({
        "parts": [{"part": 3, "pointsSaid": [1, 2], "reason": "You split photos and facts.", "score": 4},
                  {"part": 1, "pointsSaid": [1], "reason": "Invented.", "score": 5}],
        "communicationReason": "Clear.", "communication": 3,
        "strengths": [{"answerId": answer_id, "feedback": "Good split."}, {"answerId": 999, "feedback": "Not there."}],
        "improvements": [], "nextStep": "Practise the feed.",
    })
    feedback = done["feedback"]
    assert done["status"] == "completed" and done["setup"]["designQuestionId"] == CASE
    parts = {part["label"]: part for part in feedback["parts"]}
    assert parts["The design"]["score"] == 3.75 and parts["The design"]["hints"] == 1
    assert len(parts["The design"]["missed"]) == 4
    assert parts["Questions to ask first"]["score"] == 0, "a skipped part earns nothing, whatever the model says"
    assert feedback["score"] == round(100 * (40 * 3.75 + 10 * 3) / 500)
    assert [item["answer"] for item in feedback["strengths"]] == [spoken]
    assert "Deeper question 1" in feedback["notAssessed"]


def test_an_interview_without_answers_gets_zero_without_a_model(room):
    room.start(SHORT)
    before = len(room.calls)
    feedback = room.finish()["feedback"]
    assert feedback["score"] == 0 and feedback["answerCount"] == 0 and len(room.calls) == before


def test_design_interviews_wait_longer_for_a_pause():
    waits = design.patient_endpointing({"adaptive": True, "completeQuietMs": 900, "trailingQuietMs": 6000})
    assert waits["completeQuietMs"] == 2500 and waits["trailingQuietMs"] == 6000 and waits["adaptive"]


def test_a_topic_interview_cannot_pose_as_a_design_interview(room):
    body = {"topic": "Kafka", "durationMinutes": 5, "launchId": str(uuid4()), "consentSigned": True, "designQuestionId": CASE}
    sid = room.client.post("/api/buddy/mock-interviews", json=body, headers=room.me).json()["data"]["sessionId"]
    status = room.client.get(f"/api/buddy/mock-interviews/{sid}", headers=room.me).json()["data"]
    assert "designQuestionId" not in status["setup"]
