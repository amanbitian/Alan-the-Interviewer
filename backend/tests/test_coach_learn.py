"""Learn mode: six steps for one idea, decided by code, with prepared words when no model answers."""
from __future__ import annotations

import pytest

from buddy import db
from buddy.models.buddy import BuddyInterviewState
from buddy.services.buddy.blueprint import live, sessions, talk_bank
from buddy.services.buddy.coach import learn
from tests.test_blueprint_interview import blueprint, stage, turn, world  # noqa: F401 - `world` is a fixture

POINTS = [{"point": "The first word waits for the whole prompt.", "probe": "What happens before the first word?", "core": True},
          {"point": "Later words reuse stored keys and values.", "probe": "Why is word two so quick?", "core": True},
          {"point": "The price is memory.", "probe": "What does it cost?", "core": False}]


def lesson_plan(*more, **setup):
    first = stage(1, question="Why does the first word take two seconds?", points=POINTS, skill="KV cache",
                  examples={"weak": "It is slow.", "good": "It reads the whole prompt first, and then it keeps its results.", "excellent": ""},
                  payload={"kind": "focus", "concept": "kv-cache", "family": "explain", "bankId": "skill:kv-cache-explain-medium-1"})
    return blueprint(first, *more, minutes=15, interviewMode="learn", **setup)


def lesson_of(sid, number=1):
    with db.db_session() as s:
        return s.query(BuddyInterviewState).filter_by(session_id=sid).one().followup_per_stage[f"practice_{number}"]["learn"]


def test_the_six_steps_with_a_model(world):  # noqa: F811
    room = world.start(lesson_plan(stage(2)))
    assert room.first["contentText"].endswith("What do you already know about KV cache? A rough idea is fine.")
    told = "You said it warms up. In fact the model reads the whole prompt first, like a person who reads a letter before answering."
    explained = room.say("I think the model has to warm up.", turn("teach", f"{told} Does that make sense?", [], 1))
    assert explained["contentText"].startswith(told) and "?" not in explained["contentText"]
    assert any(explained["contentText"].endswith(line) for line in learn.BACK)
    gap = "You explained the start, but not the rest. Why is the second word so quick?"
    assert room.say("It reads the prompt first.", turn("follow_up", gap, [1], 2))["contentText"] == gap
    problem = room.say("It keeps what it worked out.", turn("next", "Right, it keeps its results. That is the whole trick.", [1, 2]))["contentText"]
    assert problem.startswith("Right, it keeps its results.") and learn.NEW_PROBLEM in problem
    # Nothing else about this idea is ready in the bank, so the question of the plan is the new problem: it was not asked yet.
    assert problem.endswith(lesson_of(room.sid)["problem"]["question"])
    last = room.say("I would shorten the prompt.", turn("next", "Shortening the prompt works. Also think of the memory.", [1]))
    assert last["awaiting"] == "interview_complete" and "Tomorrow we look at KV cache again" in last["contentText"]
    assert [c.callType for c in world.calls] == ["m4_blueprint"] * 4


def test_the_whole_lesson_without_a_model(world):  # noqa: F811
    room = world.start(lesson_plan())
    said = [room.say(f"This is what I think, part {n}.")["contentText"] for n in range(4)]
    assert said[0].startswith("Here is how I would say it. It reads the whole prompt first") and POINTS[0]["point"] not in said[0]
    assert "One thing is still missing. What happens before the first word?" in said[1]
    assert learn.NEW_PROBLEM in said[2] and "Tomorrow" in said[3]
    assert sum("slow on my side" in line for line in said) == 1


def test_who_knows_it_already_goes_straight_to_the_problem(world):  # noqa: F811
    room = world.start(lesson_plan())
    assert learn.NEW_PROBLEM in room.say("It reads the prompt and then reuses keys and values.", turn("next", "Right.", [1, 2]))["contentText"]


def test_hints_and_explanations_as_often_as_wanted(world):  # noqa: F811
    room = world.start(lesson_plan())
    for _ in range(4):
        assert room.say("Can I get a hint?", turn("hint", "Think about what comes before the first word.", [], 1))["contentText"].endswith("?")
    assert lesson_of(room.sid)["step"] == "ask"
    room.say("I don't know.", turn("teach", "The model reads everything you sent before it can write one single word back to you.", [], 1))
    assert lesson_of(room.sid)["step"] == "back"
    room.say("Can you explain it again?", turn("teach", "Think of a cook who reads the whole recipe before the first cut of the knife.", [], 1))
    assert lesson_of(room.sid)["step"] == "back"
    assert room.say("What is a token?", turn("answer", "A small piece of a word. How would you explain the idea now?"))["contentText"].startswith("A small piece")
    assert lesson_of(room.sid)["step"] == "back"
    _, record = sessions.record_of(room.sid)
    assert (record[0]["hints"], record[0]["explanations"]) == (4, 2)


def test_a_second_idea_only_when_it_was_asked_for(world):  # noqa: F811
    second = stage(2, skill="Caching", payload={"kind": "focus", "concept": "caching", "family": "explain"})
    room = world.start(lesson_plan(stage(3), second))
    assert room.say("Skip this question.")["contentText"].endswith("What do you already know about caching? A rough idea is fine.")
    assert lesson_of(room.sid, 3)["step"] == "ask"
    assert room.say("Skip this question.")["awaiting"] == "interview_complete"


def test_the_report_says_what_was_learned_without_a_score(world):  # noqa: F811
    room = world.start(lesson_plan())
    room.say("It warms up.", turn("teach", "First the model reads the whole prompt, and only then can it write the first word for you.", [], 1))
    room.say("It reads the prompt first.", turn("follow_up", "And after that, why is it quick?", [1], 2))
    report = live.learn_report(room.sid, *sessions.record_of(room.sid))
    [lesson] = report["lessons"]
    assert (report["mode"], report["result"], report["judged"], report["answerCount"]) == ("learn", None, {}, 2)
    assert lesson["idea"] == POINTS[0]["point"] and lesson["explained"] == [POINTS[0]["point"]] and lesson["stillOpen"] == [POINTS[1]["point"]]
    assert not lesson["finished"] and lesson["problem"] is None and lesson["pages"] and "Tomorrow" in report["nextStep"]


def test_real_mode_and_hiring_never_teach():
    assert learn.is_learn({"interviewMode": "learn"})
    assert not learn.is_learn({"interviewMode": "learn", "mode": "hiring"}) and not learn.is_learn({"interviewMode": "real"})


@pytest.mark.parametrize("number", range(0, 80, 4))
def test_prepared_words_fit_every_kind_of_question(number):
    records = [r for r in talk_bank.every_record("skills") if r.get("concept")]
    record = records[number * len(records) // 80]
    one = {**talk_bank._stage("skill", record, section="skills", skill=record["skill"], minutes=5)}
    lesson = learn.start(one)
    for step in ("back", "again", "problem", "done"):
        reply = learn.advance(one, lesson, None, None, seed=number, left_ms=600_000)
        lesson = reply.lesson
        assert lesson["step"] == step and 3 < len(reply.say.split()) <= 160
    assert reply.done and lesson["problem"]["question"] != lesson["question"]


def test_an_idea_explained_back_counts_when_buddy_goes_on_to_the_next_point():
    """The model asked about point 2 but forgot to say that point 1 was explained. Then the report called it still open."""
    lesson = {**learn.start(stage(1, points=POINTS)), "step": "back", "idea": 1}
    own = "It has to read everything I sent before it can write the first word, so a long prompt means a longer wait at the start."

    def after(text, about, said=()):
        found = learn.advance(stage(1, points=POINTS), lesson, live.Turn(**turn("follow_up", "Why is the second word so quick?", list(said), about)),
                              None, seed="x", left_ms=600_000, text=text)
        return found.lesson["explained"]

    assert after(own, 2) == [1] == after(own, 2, [1])
    assert after("Yes, the whole prompt. Got it.", 2) == []      # repeats words only
    assert after(own, 1) == []                                   # Buddy still asks about the same idea


def test_the_lesson_pages_can_be_opened_next_to_the_room(world):  # noqa: F811
    room = world.start(lesson_plan())
    links = sessions.lessons_of(room.sid, {"interviewMode": "learn"})
    assert links and all(link["path"].startswith("/") and link["label"] for link in links)
    assert "/design-practice/design-data" not in [link["path"] for link in links]      # the KV cache has nothing to do with databases
    # The room of this test was set up as an ordinary practice interview: there the pages would give the answers away.
    assert world.ok(world.client.get(f"/api/buddy/mock-interviews/{room.sid}", headers=world.me))["lessons"] == []
