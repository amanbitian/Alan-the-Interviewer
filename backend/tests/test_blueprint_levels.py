"""Coach mode goes one step harder or easier: when, and with which question. No model, no database."""
from __future__ import annotations

from buddy.services.buddy.blueprint import live


def _stage(name, difficulty="medium", *, concept=None, must=False, points=3, core=(1, 2), focus=False):
    return {"id": name, "section": "skills", "difficulty": difficulty, "mustHave": must,
            "points": [{"point": f"p{n}", "probe": "And then?", "core": n in core} for n in range(1, points + 1)],
            "payload": {"concept": concept or name, **({"kind": "focus"} if focus else {})}}


def _memory(said, turns=1, help=()):
    return {"said": list(said), "turns": turns, "help": list(help)}


def _plan(third, reserve, fourth="queues"):
    return {"setup": {"interviewMode": "coach", "mode": "practice"}, "stages": [_stage("a"), _stage("b"), third, _stage("d", concept=fourth)], "reserve": reserve}


def _voice(result):
    return {"streak": [result] * 2, "used": []}


def test_clearly_good_needs_more_than_the_main_points():
    assert live._result(_stage("a"), _memory([1, 2])) == ""                       # two of three
    assert live._result(_stage("a"), _memory([1, 2, 3])) == "good"
    assert live._result(_stage("a", points=4), _memory([1, 2, 4])) == "good"      # three of four, with both main points
    assert live._result(_stage("a", points=4), _memory([1, 3, 4])) == ""          # a main point is missing
    assert live._result(_stage("a"), _memory([1, 2, 3], help=["hint"])) == ""     # not alone
    assert live._result(_stage("a"), _memory([], turns=2)) == "miss"
    assert live._result(_stage("a"), _memory([], turns=1)) == ""


def test_the_harder_question_takes_the_place_of_the_planned_one():
    plan = _plan(_stage("caching"), [_stage("r1", "medium"), _stage("r2", "easy", concept="caching"), _stage("r3", "hard", concept="caching")])
    assert live._other_level(plan, _voice("good"), 2) == 6
    assert live._other_level(plan, _voice("miss"), 2) == 5
    assert live._other_level(plan, _voice(""), 2) is None
    assert live._other_level({**plan, "setup": {**plan["setup"], "interviewMode": "real"}}, _voice("good"), 2) is None


def test_a_must_have_stays_and_no_topic_comes_twice():
    harder = [_stage("r1", "hard", concept="queues")]
    assert live._other_level(_plan(_stage("caching", must=True), harder), _voice("good"), 2) is None
    assert live._other_level(_plan(_stage("caching"), harder), _voice("good"), 2) is None                     # queues comes next anyway
    assert live._other_level(_plan(_stage("caching"), harder, fourth="sql"), _voice("good"), 2) == 4
    assert live._other_level(_plan(_stage("caching", focus=True), harder, fourth="sql"), _voice("good"), 2) is None  # asked for by the skill map


def test_the_words_between_two_questions_never_tell_how_it_went():
    for line in ("Good, that covers the main pieces.", "Nice story. Let's move on.", "Good overview. Let me dig into the details.",
                 "That's a solid approach.", "Let's look at one part."):
        assert live._NOT_NEUTRAL.search(line), line
    for line in ("Okay, one more.", "Thank you.", "Let's keep going.", "I've noted that.", "Understood. Next topic."):
        assert not live._NOT_NEUTRAL.search(line), line


def test_real_mode_reacts_without_praise():
    for said, left in (("Good, you rolled back fast. Now, what had you not asked yourself before?", "You rolled back fast. Now, what had you not asked yourself before?"),
                       ("Real contracts is a good start. But what do the lawyers write down?", "But what do the lawyers write down?"),
                       ("That's fair. Was there ever a moment where you had doubts?", "Was there ever a moment where you had doubts?"),
                       ("A crash during peak hours sounds hard. What came first?", "A crash during peak hours sounds hard. What came first?"),
                       ("That's a good mindset, but I'm curious about a specific moment. Can you think of one?",
                        "I'm curious about a specific moment. Can you think of one?"),
                       ("That's a hard one, but what came first?", "That's a hard one, but what came first?"),
                       ("How good was it?", "How good was it?")):
        assert live.without_praise(said) == left
