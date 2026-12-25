"""What the next interview asks: shares, reasons and the limits. No model and no database."""
from __future__ import annotations

import random
from collections import Counter

import pytest

from buddy.services.buddy.coach import choose, concepts, skills
from tests.test_coach_skills import at, event, random_history

NEEDS = concepts.job_needs("ai_engineer", "senior")
MUST = list(NEEDS)


def everything(concept, family) -> bool:
    return True


def pick(events, day: int, count: int, *, unseen=everything, role="ai_engineer", level="senior", said=(), seed=0) -> list[dict]:
    now = at(day, 23)
    found = skills.states(events, now, role=role, level=level, said=said)
    return choose.pick(found, role, level, count, unseen=unseen, now=now, seed=seed)


def names(picked) -> list[str]:
    return [x["concept"] for x in picked]


def solid(concept: str, day: int = 0, **more) -> list[dict]:
    return [event(day, "explain", concept=concept, **more), event(day + 3, "choose", concept=concept, transfer=True, **more)]


def missed(concept: str, day: int, family: str = "fix", **more) -> dict:
    return event(day, family, 2.0, concept=concept, transfer=True, **more)


@pytest.mark.parametrize("count, expected", [(0, (0, 0, 0)), (1, (1, 0, 0)), (2, (1, 1, 0)), (3, (2, 1, 0)), (4, (2, 1, 1)), (6, (3, 2, 1)),
                                             (8, (4, 3, 1)), (20, (10, 7, 3))])
def test_the_shares(count, expected):
    assert tuple(choose._split(count).values()) == expected


def test_three_or_more_questions_always_have_a_new_one():
    assert all(choose._split(n)["new"] >= 1 and sum(choose._split(n).values()) == n for n in range(3, 60))


def test_something_new_is_there_for_any_history():
    rng = random.Random(5)
    for _ in range(300):
        events, day, count = random_history(rng), rng.randint(0, 70), rng.randint(3, 8)
        found = skills.states(events, at(day, 23), role="ai_engineer", level="senior")
        assert any(x["family"] not in found[x["concept"]]["families"] for x in pick(events, day, count))


def test_the_first_time_everything_is_new_and_the_most_important_comes_first():
    picked = pick([], 0, 4)
    assert names(picked) == MUST[:4] and [x["family"] for x in picked] == [NEEDS[c][0] for c in MUST[:4]]
    assert picked[0]["reason"] == "Your job needs this, and we have not talked about it yet."
    assert "resume" in pick([], 0, 1, said=[MUST[0]])[0]["reason"]


def test_a_mixed_history():
    """Missed yesterday, due, weak, never asked, solid: each in its place."""
    events = [*solid("guardrails", 0), missed("guardrails", 23), event(18, "build", concept="tool-calling"),
              event(23, "build", 3.2, concept="vector-search"), *solid("grounding", 14), event(20, "fix", concept="grounding", transfer=True)]
    picked = pick(events, 24, 6)
    assert names(picked[:3]) == ["guardrails", "tool-calling", "vector-search"]
    assert picked[0] == {"concept": "guardrails", "family": "fix", "reason": "You missed this on 24 December."}
    assert picked[1]["reason"] == "You last answered this on 19 December. Time to check it again."
    assert names(picked[3:5]) == ["measuring-answers", "splitting-text"]
    assert picked[5] == {"concept": "grounding", "family": "build", "reason": "You know this well. Now one level harder."}


def test_an_open_mistake_comes_before_a_review():
    events = [event(0, "fix", 3.2, concept="batching", missed=["Says when to stop waiting"]), event(0, "explain", concept="tool-calling")]
    first = pick(events, 9, 2)[0]
    assert (first["concept"], first["family"], first["reason"]) == ("batching", "fix", "One point is still open from 1 December.")


def test_what_was_missed_today_waits_when_something_is_due():
    events = [event(0, concept="tool-calling"), missed("grounding", 9)]
    assert names(pick(events, 9, 1)) == ["tool-calling"]
    assert names(pick(events, 10, 1)) == ["grounding"]


def test_a_lesson_read_today_is_asked_tomorrow():
    lesson = [event(0, "", None, concept=MUST[0], kind="lesson")]
    assert MUST[0] not in names(pick(lesson, 0, 5))
    tomorrow = pick(lesson, 1, 3)[0]
    assert (tomorrow["concept"], tomorrow["reason"]) == (MUST[0], "You looked at this before, but have not shown it yet.")


def test_after_two_misses_one_question_goes_to_the_concept_below():
    events = [missed("vector-search", 0), missed("vector-search", 1, "build"), missed("tool-calling", 0), missed("tool-calling", 1, "build")]
    picked = pick(events, 2, 6)
    # Vector search builds on embeddings and splitting text, tool calling on structured output. Only one step down.
    below = [x for x in picked if "builds on this" in x["reason"]]
    assert below == [{"concept": "structured-output", "family": "explain", "reason": "You missed Tool calling twice. It builds on this."}]
    assert picked[0] == below[0] and {"vector-search", "tool-calling"} <= set(names(picked))


def test_no_step_down_when_the_basics_are_fine_or_were_missed_too():
    events = [missed("tool-calling", 5), missed("tool-calling", 6, "build")]
    for basics in (solid("structured-output"), [missed("structured-output", 6)]):
        assert not any("builds on this" in x["reason"] for x in pick(events + basics, 7, 6))
    assert not any("builds on this" in x["reason"] for x in pick(events[:1], 7, 6))


def test_three_misses_stop_the_testing_until_a_lesson():
    events = [missed("batching", day) for day in (0, 1, 2)]
    assert "batching" not in names(pick(events, 3, 8))
    assert "batching" in names(pick([*events, event(3, kind="lesson", concept="batching")], 4, 8))


def test_everything_is_solid():
    """One level harder, and still something new."""
    events = [e for c in MUST for i, f in enumerate([*NEEDS[c], "explain", "run"]) for e in [event(3 * i, f, concept=c, transfer=True)]]
    found = skills.states(events, at(16), role="ai_engineer", level="senior")
    assert {found[c]["state"] for c in MUST} == {"job_ready"}
    picked = pick(events, 12, 6)
    harder = [x for x in picked if x["concept"] in MUST]
    assert harder and all("one level harder" in x["reason"] for x in harder)
    assert any(found[x["concept"]]["state"] == "new" for x in picked)
    assert names(pick(events, 12, 6, seed=1)) != names(picked) and pick(events, 12, 6) == picked


def test_a_family_without_an_unseen_question_is_left_out():
    concept, families = MUST[0], NEEDS[MUST[0]]
    assert pick([], 0, 1, unseen=lambda c, f: (c, f) != (concept, families[0]))[0]["family"] == families[1]
    assert concept not in names(pick([], 0, 5, unseen=lambda c, f: c != concept))
    # A count works like yes or no, and with nothing unseen at all a question may come again.
    assert names(pick([], 0, 3, unseen=lambda c, f: 0)) == MUST[:3]


def test_a_second_question_on_a_concept_only_when_the_others_are_used_up():
    only = {"grounding", "batching"}
    picked = pick([], 0, 4, unseen=lambda c, f: c in only)
    assert Counter(names(picked)) == {"grounding": 2, "batching": 2}
    assert len({(x["concept"], x["family"]) for x in picked}) == 4


def test_another_job_asks_other_things_and_reviews_stay():
    events = [event(0, concept="tool-calling")]
    picked = pick(events, 9, 4, role="data_scientist")
    assert picked[0]["concept"] == "tool-calling" and set(names(picked[1:])) <= set(concepts.job_needs("data_scientist", "senior"))


def test_a_thousand_random_people():
    rng = random.Random(3)
    for n in range(1000):
        events, count = random_history(rng), rng.randint(0, 12)
        closed = {(c, f) for c in concepts.all_concepts() for f in (*concepts.FAMILIES, "story") if rng.random() < 0.3} if n % 2 else set()
        picked = pick(events, rng.randint(0, 70), count, role=rng.choice(["ai_engineer", "software_developer", "other"]),
                      level=rng.choice(["junior", "mid", "senior"]), unseen=lambda c, f: (c, f) not in closed, seed=n)
        assert len(picked) == count
        for x in picked:
            assert set(x) == {"concept", "family", "reason"} and x["concept"] in concepts.all_concepts()
            assert (x["family"] == "story") == concepts.is_people(x["concept"]) and x["family"] in (*concepts.FAMILIES, "story")
            assert (x["concept"], x["family"]) not in closed
            assert 10 < len(x["reason"]) <= 100 and x["reason"].endswith(".")
        assert max(Counter(names(picked)).values(), default=0) <= 2
