"""An interview about one question of Design practice (design_interview.py and blueprint/design_bank.py)."""
from __future__ import annotations

import json
from uuid import uuid4

import pytest

from buddy.errors import NotFoundError
from buddy.queues import BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, run_pending
from buddy.services.buddy import design_interview as design
from buddy.services.buddy.blueprint import builder, checks, design_bank, inputs, live, rules
from tests.test_blueprint_interview import turn, world  # noqa: F401 - `world` is a fixture

CASE = "design-social-1"  # a full case study
SHORT = "design-reliability-1"


def every_question():
    for path in sorted(design.TOPICS_DIR.glob("*.json")):
        if path.stem != "index":
            for number, question in enumerate(json.loads(path.read_text(encoding="utf-8")), 1):
                yield f"{path.stem}-{number}", question


def test_every_design_question_gives_an_interview():
    seen = set()
    for question_id, question in every_question():
        setup = design_bank.setup_for(question_id)
        assert not inputs.check(setup)["errors"], question_id
        plan = builder.build(setup, exclude={f"design:{question_id}"})      # picked by hand, so it may come again
        assert not checks.check_blueprint(plan), question_id
        assert {x["source"]["ref"] for x in plan["stages"]} == {f"design:{question_id}"} and not plan["dropped"], question_id
        assert all(x["points"] and "`" not in x["question"] for x in plan["stages"]), question_id
        assert builder.title_of(setup) == setup["topic"] == question["title"]
        full = bool(question.get("steps"))
        assert setup["durationMinutes"] in ((45,) if full else (15, 30)) and len(plan["stages"]) >= (3 if full else 2), question_id
        seen.add(full)
    assert seen == {True, False}


def test_a_design_round_never_gets_a_short_question():
    assert not any(q["id"] == SHORT for q in design_bank._index())
    # It is scored as knowledge: nobody loses points because they did not ask for the needs of the CAP theorem.
    stages = design_bank.by_id(SHORT)
    assert {x["section"] for x in stages} == {"skills"} and stages[0]["payload"]["concept"]
    assert {x["section"] for x in design_bank.by_id(CASE)} == {"design"} and not design_bank.by_id("design-social-999")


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


@pytest.fixture
def start(world):
    def start(question_id):
        body = {"questionId": question_id, "launchId": str(uuid4()), "consentSigned": True}
        url = "/api/buddy/design-interviews"
        assert world.client.post(url, json={**body, "consentSigned": False}, headers=world.me).status_code == 400
        sid = world.ok(world.client.post(url, json=body, headers=world.me))["sessionId"]
        assert world.ok(world.client.post(url, json=body, headers=world.me))["sessionId"] == sid
        assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 1
        base = f"/api/buddy/sessions/{sid}"
        world.ok(world.client.post(f"{base}/consent", json={
            "recordingConsent": True, "biometricConsent": False, "consentTextVersion": "mock-1"}, headers=world.me))
        world.ok(world.client.post(f"{base}/device-check", json={
            "cameraAvailable": False, "screenShareAvailable": False, "microphoneAvailable": True}, headers=world.me))
        start.sid, start.turn = sid, world.ok(world.client.post(f"{base}/start", headers=world.me))["turn"]
        return start.turn

    def say(text, *replies):
        world.replies[:] = replies
        start.turn = world.ok(world.client.post(f"/api/buddy/sessions/{start.sid}/utterance", json={
            "audio": "dGVzdA==", "mimeType": "audio/webm", "clientTranscript": text, "answersTurnId": start.turn["turnId"],
        }, headers=world.me))["nextTurn"]
        return start.turn

    start.say = say
    return start


def test_a_short_question_and_its_follow_up(world, start):
    assert "What do you gain by a message queue" in start(SHORT)["contentText"]
    view = world.ok(world.client.get(f"/api/buddy/mock-interviews/{start.sid}", headers=world.me))
    assert view["setup"]["setup"]["designId"] == SHORT and view["setup"]["durationMinutes"] == 15
    asked = start.say("Nobody waits and nothing is lost.", turn("follow_up", "And what is the price of that?", [1, 2], 4))
    assert asked["contentText"] == "And what is the price of that?"
    done = start.say("It is steady, but later and maybe twice.", turn("next", "Okay.", [1, 2, 3, 4]))
    assert "more workers" in done["contentText"]


def test_a_full_question_starts_with_what_to_ask(world, start):
    assert "What would you ask me before you design anything?" in start(CASE)["contentText"]
    asked = start.say("Is it only photos?", turn("answer", "Photos only. What else?", [1], 1))
    assert asked["contentText"] == "Photos only. What else?"
    assert live.needs_patience(start.sid)


def test_an_unknown_question_starts_nothing(world):
    body = {"questionId": "design-social-999", "launchId": str(uuid4()), "consentSigned": True}
    assert world.client.post("/api/buddy/design-interviews", json=body, headers=world.me).status_code == 404


def test_design_interviews_wait_longer_for_a_pause():
    waits = design.patient_endpointing({"adaptive": True, "completeQuietMs": 900, "trailingQuietMs": 6000})
    assert waits["completeQuietMs"] == 2500 and waits["trailingQuietMs"] == 6000 and waits["adaptive"]


def test_a_short_question_counts_for_the_right_idea_and_fills_the_time():
    from buddy.services.buddy.coach import concepts

    known = set(concepts.all_concepts())
    for question_id, question in every_question():
        if not question.get("steps"):
            setup = design_bank.setup_for(question_id)
            plan = builder.build(setup)
            assert {x["payload"]["concept"] for x in plan["stages"]} <= known, question_id
            assert sum(x["minutes"] for x in plan["stages"]) == setup["durationMinutes"] - rules.reserved_minutes(setup["durationMinutes"])
            assert not plan["notes"], question_id
    assert design_bank.by_id("design-data-2")[0]["payload"]["concept"] == "databases-indexes"
