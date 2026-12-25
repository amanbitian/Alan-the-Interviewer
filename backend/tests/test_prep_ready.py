"""Are you ready? The six measures, the order of the assessments, and the report for the last day."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from buddy.services.buddy.coach import concepts, ready, skills

NOW = datetime(2027, 1, 22, 9)
ROLE, LEVEL = "ai_engineer", "senior"
NEEDS = concepts.job_needs(ROLE, LEVEL)


def event(concept, family, days_ago, score=4.0, n=0, **more):
    return {"id": f"{concept}{family}{days_ago}{n}", "at": NOW - timedelta(days=days_ago), "kind": "answer", "concept": concept, "family": family, "level": "medium",
            "score": score, "hints": 0, "explained": False, "transfer": True, "question": f"skill:{concept}-{family}-{days_ago}{n}", "mode": "coach", "quote": f"I built {concept} and measured it myself.",
            "missed": [], "wrong_core": False, "session_id": None, "replaces": None, **more}


def everything(score=4.0):
    """All needed families shown on three days, a week or more apart."""
    return [event(c, f, 25 - 9 * i, score) for c, families in NEEDS.items() for i, f in enumerate((families * 3)[:3])]


def real(days_ago=3, performance=3.8, **more):
    return {"id": f"r{days_ago}", "at": NOW - timedelta(days=days_ago), "role": ROLE, "level": LEVEL, "difficulty": "medium", "mode": "real", "minutes": 45,
            "sections": ["coding", "design"], "performance": performance, "verdict": "pass" if performance >= 3.5 else "borderline" if performance >= 3.1 else "not_yet", "task": "", **more}


def assess(events, reals, **more):
    states = skills.states(events, NOW, role=ROLE, level=LEVEL)
    return ready.assess(events, states, reals, more.get("role", ROLE), more.get("level", LEVEL), NOW)


def measure(result, name):
    return next(m for m in result["measures"] if m["id"] == name)


def test_ready_needs_all_six():
    result = assess(everything(), [real(12), real(3)])
    assert result["assessment"] == "Ready" and [m["ok"] for m in result["measures"]] == [True] * 6
    assert "practice at this level" in result["note"]
    assert result["next"]["minutes"] and result["next"]["text"].endswith(".")


def test_too_early_comes_first():
    assert assess([], [])["assessment"] == "Too early to say"
    assert assess(everything(), [real()])["assessment"] == "Too early to say"
    few = [e for e in everything() if e["concept"] in list(NEEDS)[:11]]
    assert assess(few, [real(12), real(3)])["assessment"] == "Too early to say"
    assert all(m["ok"] is None for m in assess([], [])["measures"] if m["id"] in ("interviews", "unseen", "memory"))


def test_nearly_ready_with_two_critical_weaknesses():
    a, b = "grounding", "tool-calling"
    bad = [event(c, "fix", d, 2.2, n=9) for c in (a, b) for d in (2, 1)]
    result = assess(everything() + bad, [real(12), real(3)])
    assert result["assessment"] == "Nearly ready"
    assert measure(result, "weaknesses")["value"] == 2 and {w["concept"] for w in result["weaknesses"]} == {a, b}
    assert "two weaknesses" in result["next"]["text"] and result["next"]["minutes"] == 40
    third = bad + [event("guardrails", "fix", d, 2.2, n=9) for d in (2, 1)]
    assert assess(everything() + third, [real(12), real(3)])["assessment"] == "Not yet"


def test_a_wrong_core_idea_is_critical_until_it_is_right():
    wrong = event("grounding", "run", 2, 3.2, n=5, wrong_core=True)
    assert measure(assess(everything() + [wrong], []), "weaknesses")["value"] == 1
    right = event("grounding", "run", 1, 4.0, n=6)
    assert measure(assess(everything() + [wrong, right], []), "weaknesses")["value"] == 0


def test_grey_is_not_red():
    late = [event(c, f, 5 - i * 2) for c, families in NEEDS.items() for i, f in enumerate((families * 3)[:3])]
    result = assess(late, [real(4), real(2)])
    memory = measure(result, "memory")
    assert memory["ok"] is None and memory["state"] == "grey"
    assert result["assessment"] == "Nearly ready" and "not tested" in result["note"]


def test_weak_interviews_mean_not_yet():
    assert assess(everything(), [real(12, 3.0), real(3, 2.9)])["assessment"] == "Not yet"
    assert measure(assess(everything(), [real(12, 3.9), real(8, 3.9), real(3, 2.9)]), "interviews")["ok"] is False


@pytest.mark.parametrize("change, counts", [
    ({}, True), ({"mode": "coach"}, False), ({"role": "ml_engineer"}, False), ({"level": "mid"}, False), ({"difficulty": "easy"}, False), ({"minutes": 15}, False),
    ({"sections": ["coding"]}, False), ({"performance": None}, False), ({"at": NOW - timedelta(days=46)}, False), ({"at": NOW - timedelta(days=45)}, True), ({"sections": ["skills", "behaviour"]}, True)])
def test_which_interviews_are_comparable(change, counts):
    assert bool(ready.comparable([{**real(), **change}], ROLE, LEVEL, NOW)) == counts


def test_a_harder_job_level_counts_and_one_must_be_45_minutes():
    assert ready.comparable([real(level="senior")], ROLE, "mid", NOW)
    assert measure(assess(everything(), [real(12, minutes=30), real(3, minutes=30)]), "interviews")["ok"] is False


def test_two_halves_count_as_one():
    halves = [real(4, 3.6, minutes=30, sections=["coding"], task="0119-1-2", whole="rehearsal-1-1"), real(3, 4.0, minutes=15, sections=["behaviour"], task="0120-1-1", whole="rehearsal-1-1")]
    found = ready.comparable(halves, ROLE, LEVEL, NOW)
    assert len(found) == 1 and found[0]["minutes"] == 45 and found[0]["performance"] == 3.73 and found[0]["sections"] == ["coding", "behaviour"]


def test_unseen_problems_and_memory_need_enough_answers():
    events = everything()
    result = assess(events, [])
    assert measure(result, "unseen")["count"] == len({e["question"] for e in events})
    assert measure(result, "memory")["count"] >= 8
    seen = [{**e, "question": "skill:same"} for e in events]
    assert measure(assess(seen, []), "unseen")["count"] == 1
    lessons = [{**e, "kind": "lesson", "score": None} for e in events]
    assert measure(assess(lessons, []), "unseen")["ok"] is None


@pytest.mark.parametrize("role", ["product_manager", "other", "software_developer", "data_scientist"])
def test_other_jobs_and_no_data(role):
    result = ready.assess([], {}, [], role, "junior", NOW)
    assert result["assessment"] == "Too early to say" and len(result["measures"]) == 6 and result["next"]["text"]


def test_the_report_for_the_last_day():
    events = [*everything(), event("ownership", "story", 2, 4.6, n=1, quote="I took over the payment project when nobody wanted it."),
              *[event("guardrails", "fix", d, 2.0, n=7, missed=["Say what happens when the filter fails."]) for d in (2, 1)]]
    states = skills.states(events, NOW, role=ROLE, level=LEVEL)
    out = ready.report(events, states, ROLE, LEVEL, NOW, stories=[{"text": "Payment retry project"}])
    assert "Guardrails" in [x["label"] for x in out["avoid"]] and out["avoid"][0]["tip"]
    assert 1 <= len(out["strong"]) <= 6 and "Guardrails" not in [x["label"] for x in out["strong"]]
    assert len(out["sentences"]) == 3 and out["sentences"][0]["text"] == "Say what happens when the filter fails."
    assert out["stories"][0]["text"].startswith("I took over") and len(out["stories"]) == 2
    empty = ready.report([], {}, ROLE, LEVEL, NOW)
    assert empty["strong"] == [] and empty["sentences"] == [] and empty["stories"] == [] and empty["message"]
