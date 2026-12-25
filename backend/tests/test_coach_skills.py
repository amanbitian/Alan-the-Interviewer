"""The skill map: from what happened to New, Learning, Solid and Job-ready. No model and no database.

The expected states of the example and of the three people were written down by hand from the rules of the plan
(section 6), day by day, before the code ran on them.
"""
from __future__ import annotations

import itertools
import random
from datetime import datetime, timedelta

import pytest

from buddy.services.buddy.coach import concepts, coverage, skills

START = datetime(2026, 12, 1)
_ids = itertools.count(1)


def at(day: int, hour: float = 18) -> datetime:
    return START + timedelta(days=day, hours=hour)


def event(day: int, family: str = "explain", score: float | None = 4.0, question: str | None = None, *, concept: str = "splitting-text",
          kind: str = "answer", hour: float = 18, **more) -> dict:
    number = next(_ids)
    return {"id": f"e{number}", "at": at(day, hour), "kind": kind, "concept": concept, "family": family, "level": "medium", "score": score,
            "hints": 0, "explained": False, "transfer": False, "question": f"skill:q{number}" if question is None else question, "mode": "coach",
            "quote": "", "missed": [], "wrong_core": False, "session_id": None, "replaces": None, **more}


def state(events, day: int, concept: str = "splitting-text", *, role: str = "ai_engineer", level: str = "senior", said=()) -> dict:
    return skills.states(events, at(day, 23), said=said, role=role, level=level)[concept]


def due_in(s: dict) -> int | None:
    return None if s["due"] is None else (s["due"] - START.date()).days


def check_days(events, table, last_day: int, concept: str, level: str) -> None:
    """`table` = rows of (first day, state, marks, day of the next review); a row holds until the next one starts."""
    for day in range(last_day + 1):
        _, name, marks, due = [row for row in table if row[0] <= day][-1]
        found = state(events, day, concept, level=level)
        assert (found["state"], found["marks"], due_in(found)) == (name, marks, due), f"day {day}"


# ── one answer ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("change, expected", [
    ({"score": 3.5}, "good"), ({"score": 3.49}, "partly"), ({"score": 3.0}, "partly"), ({"score": 2.99}, "miss"),
    ({"score": 4.5, "hints": 1}, "good"), ({"score": 4.5, "hints": 2}, "partly"), ({"score": 4.5, "explained": True}, "partly"),
    ({"score": 2.0, "hints": 3}, "miss"), ({"score": 4.5, "level": "hard"}, "good"), ({"score": 4.5, "level": "easy"}, "partly"),
    ({"score": None}, None), ({"kind": "lesson"}, None), ({"kind": "retry"}, None), ({"kind": "learn"}, None), ({"mode": "learn"}, None),
    ({"kind": "practice", "score": None}, "good"), ({"kind": "practice", "score": None, "hints": 1}, "good"),
    ({"kind": "practice", "score": None, "hints": 2}, "partly"), ({"kind": "practice", "score": 4.0, "explained": True}, None),
])
def test_result_of_one_answer(change, expected):
    assert skills.result_of({**event(0), **change}) == expected


def test_solved_problems_have_the_scores_of_the_plan():
    scores = [skills.score_of(event(0, kind="practice", score=None, hints=n)) for n in (0, 1, 2)]
    assert scores[:2] == [4.0, 3.5] and 3.0 <= scores[2] < 3.5


def test_a_job_level_works_like_its_difficulty():
    assert [skills.result_of(event(0, level="easy"), level) for level in ("senior", "medium", "easy")] == ["partly", "partly", "good"]


# ── the example of the plan ──────────────────────────────────────────────────
EXAMPLE = [
    (0, "new", ["not_shown"], 1), (1, "learning", [], 4), (4, "learning", [], 5), (5, "solid", [], 8), (8, "solid", [], 15),
    (15, "solid", ["due"], 15), (20, "solid", ["check_again"], 21), (21, "solid", [], 24), (24, "solid", ["due"], 24),
]


def example() -> list[dict]:
    return [
        event(0, "", None, "", kind="lesson"), event(1, "explain", 3.8), event(4, "fix", 2.6, missed=["Did not test on long documents"]),
        event(5, "fix", 3.6, transfer=True), event(8, "choose", 4.0, transfer=True), event(20, "run", 2.8, transfer=True),
        event(21, "fix", 4.1, transfer=True),
    ]


def test_the_example_of_the_plan_day_by_day():
    events = example()
    check_days(events, EXAMPLE, 30, "splitting-text", "senior")
    assert [m["text"] for m in state(events, 4)["mistakes"]] == ["Did not test on long documents"]
    assert state(events, 5)["mistakes"] == []
    end = state(events, 21)
    assert end["families"] == {"explain": "good", "fix": "good", "choose": "good", "run": "miss"}
    assert end["openFamilies"] == ["build"]
    assert (end["questions"], end["hardest"], end["first"], end["latest"], end["last"]) == (6, "medium", 3.8, 4.1, at(21))


# ── three people over 60 days ────────────────────────────────────────────────
# Splitting text, senior: the job needs build, fix and choose. Every review on time.
FAST = [event(0, "explain", 4.0), event(3, "fix", 4.2, transfer=True), event(10, "build", 3.9, transfer=True),
        event(24, "choose", 4.4, transfer=True, level="hard"), event(54, "fix", 4.1, transfer=True)]
FAST_DAYS = [(0, "learning", [], 3), (3, "solid", [], 10), (10, "solid", [], 24), (24, "job_ready", [], 54), (54, "job_ready", [], 114)]

# Tool calling, senior: build, fix and run. Long breaks, two misses, and back.
FORGETS = [
    event(0, "", None, "", kind="lesson"), event(2, "explain", 3.6), event(6, "build", 3.7, transfer=True),
    event(30, "fix", 2.4, transfer=True, missed=["No limit for retries"]), event(33, "fix", 2.7, transfer=True), event(35, "", None, "", kind="lesson"),
    event(36, "fix", 3.9, transfer=True), event(39, "build", 3.2, transfer=True), event(43, "run", 3.8, transfer=True),
    event(55, "build", 3.6, transfer=True),
]
FORGETS_DAYS = [
    (0, "new", ["not_shown"], 1), (1, "new", ["due", "not_shown"], 1), (2, "learning", [], 5), (5, "learning", ["due"], 5),
    (6, "solid", [], 13), (13, "solid", ["due"], 13), (30, "solid", ["check_again"], 31), (31, "solid", ["due", "check_again"], 31),
    (33, "learning", [], 34), (34, "learning", ["due"], 34), (35, "learning", [], 36),
    (36, "learning", [], 39), (39, "learning", [], 42), (42, "learning", ["due"], 42),
    (43, "solid", [], 50), (50, "solid", ["due"], 50), (55, "job_ready", [], 69),
]

# Measuring answers, mid level: build and fix. Several misses on one day, the same question missed twice, a mixed day.
BAD_DAYS = [
    event(0, "build", 3.5, hints=1), event(4, "explain", 4.0, transfer=True),
    event(8, "fix", 2.1, transfer=True, hour=9), event(8, "run", 2.5, transfer=True, hour=10), event(8, "choose", 1.9, transfer=True, hour=11),
    event(9, "fix", 3.6, transfer=True), event(12, "fix", 2.0, "skill:twice", transfer=True), event(13, "fix", 2.2, "skill:twice"),
    event(14, "choose", 3.3, transfer=True), event(20, "explain", 4.0, transfer=True, hour=9), event(20, "run", 2.0, transfer=True, hour=10),
    event(21, "run", 4.0, transfer=True), event(40, "build", 4.0, kind="practice", explained=True),
    event(45, "choose", 2.5, transfer=True), event(47, "explain", 2.9, transfer=True),
]
BAD_DAYS_DAYS = [
    (0, "learning", [], 3), (3, "learning", ["due"], 3), (4, "solid", [], 11), (8, "solid", ["check_again"], 9), (9, "job_ready", [], 12),
    (12, "job_ready", ["check_again"], 13), (13, "job_ready", ["check_again"], 14), (14, "job_ready", ["check_again"], 17),
    (17, "job_ready", ["due", "check_again"], 17), (20, "job_ready", ["check_again"], 21), (21, "job_ready", [], 24),
    (24, "job_ready", ["due"], 24), (40, "job_ready", [], 41), (41, "job_ready", ["due"], 41), (45, "job_ready", ["check_again"], 46),
    (46, "job_ready", ["due", "check_again"], 46), (47, "learning", [], 48), (48, "learning", ["due"], 48),
]


@pytest.mark.parametrize("events, table, concept, level", [
    (FAST, FAST_DAYS, "splitting-text", "senior"), (FORGETS, FORGETS_DAYS, "tool-calling", "senior"),
    (BAD_DAYS, BAD_DAYS_DAYS, "measuring-answers", "mid"),
], ids=["fast", "forgets", "bad days"])
def test_three_people_over_sixty_days(events, table, concept, level):
    check_days([{**e, "concept": concept} for e in events], table, 60, concept, level)


def test_the_details_of_the_three_people():
    fast = [state(FAST, day) for day in (9, 10, 24)]
    assert [s["openFamilies"] for s in fast] == [["build", "choose"], ["choose"], []] and fast[-1]["hardest"] == "hard"
    forgets = [{**e, "concept": "tool-calling"} for e in FORGETS]
    assert [state(forgets, day, "tool-calling")["openFamilies"] for day in (32, 33, 36, 43, 55)] == [
        ["fix", "run"], ["build", "fix", "run"], ["build", "run"], ["build"], []]
    assert [len(state(forgets, day, "tool-calling")["mistakes"]) for day in (30, 33, 36)] == [1, 1, 0]
    bad = [{**e, "concept": "measuring-answers"} for e in BAD_DAYS]
    assert [state(bad, day, "measuring-answers", level="mid")["missesInRow"] for day in (8, 9, 12, 13, 14, 20, 45, 47)] == [1, 0, 1, 1, 0, 0, 1, 2]
    end = state(bad, 60, "measuring-answers", level="mid")
    assert end["families"] == {"explain": "miss", "build": "good", "fix": "miss", "choose": "miss", "run": "good"}
    assert end["openFamilies"] == ["build", "fix"]


# ── the rules one by one ─────────────────────────────────────────────────────
def test_solid_needs_two_families_three_days_and_an_unseen_question():
    first = event(0, "explain")
    assert state([first, event(3, "fix", transfer=True)], 3)["state"] == "solid"
    assert state([first, event(2, "fix", transfer=True)], 2)["state"] == "learning"      # too close
    assert state([first, event(9, "explain", transfer=True)], 9)["state"] == "learning"  # one family
    assert state([first, event(9, "fix")], 9)["state"] == "learning"                     # nothing unseen
    assert state([first, event(9, "fix", 3.4, transfer=True)], 9)["state"] == "learning"  # only partly
    # The unseen one must be one of the two, not a third on the same day.
    assert state([first, event(0, "fix", transfer=True), event(9, "fix")], 9)["state"] == "learning"


def test_solid_is_not_job_ready():
    """Explain 4.5 and Choose 4.0, but Build and Fix were never asked."""
    s = state([event(0, "explain", 4.5), event(5, "choose", 4.0, transfer=True)], 5)
    assert (s["state"], s["openFamilies"]) == ("solid", ["build", "fix"])


def test_a_concept_the_job_does_not_need_is_never_job_ready():
    events = [event(0, "explain", concept="voice-ai"), event(5, "fix", concept="voice-ai", transfer=True)]
    s = state(events, 5, "voice-ai")
    assert (s["state"], s["openFamilies"]) == ("solid", [])


def test_people_concepts_need_two_different_questions():
    def told(*questions):
        return state([event(4 * i, "story", question=q, concept="ownership", transfer=i > 0) for i, q in enumerate(questions)], 8, "ownership")

    assert told("beh:easy-2", "beh:medium-9")["state"] == "job_ready"
    assert told("beh:easy-2", "beh:easy-2")["state"] == "learning"
    assert told("beh:easy-2")["families"] == {"story": "good"}


def test_two_different_problems_make_a_coding_concept_solid():
    def solved(*problems, **more):
        events = [event(4 * i, "build", None, p, concept="trees", kind="practice", transfer=i > 0, **more) for i, p in enumerate(problems)]
        return state(events, 8, "trees", role="software_developer")

    assert solved("blind:a", "blind:b")["state"] == "job_ready"
    assert solved("blind:a", "blind:a")["state"] == "learning"
    assert solved("blind:a", "blind:b", explained=True)["state"] == "new"
    assert solved("blind:a", "blind:b", hints=2)["state"] == "learning"


@pytest.mark.parametrize("kind", ["learn", "lesson", "retry"])
def test_no_proof_but_a_review_tomorrow(kind):
    s = state([event(3, kind=kind, score=5.0, transfer=True)], 3)
    assert (s["state"], s["marks"], due_in(s), s["families"], s["last"], s["first"]) == ("new", ["not_shown"], 4, {}, None, None)
    solid = [event(0), event(3, "fix", transfer=True), event(5, kind=kind, score=1.0)]
    assert (state(solid, 5)["state"], due_in(state(solid, 5))) == ("solid", 6)


def test_an_answer_that_was_not_heard_counts_for_nothing_bad():
    s = state([event(0), event(3, "fix", transfer=True), event(5, "run", None)], 5)
    assert s["state"] == "solid" and "run" not in s["families"] and s["missesInRow"] == 0


def test_not_shown_is_for_the_resume_and_ends_with_the_first_proof():
    assert state([], 0, said=["splitting-text"])["marks"] == ["not_shown"]
    assert state([], 0)["marks"] == [] and state([], 0)["state"] == "new"
    assert state([event(0, score=1.0)], 0, said=["splitting-text"])["marks"] == []


def test_the_review_dates_grow_to_sixty_days():
    day, events, gaps = 0, [], []
    for _ in range(7):
        events.append(event(day))
        gaps.append(due_in(state(events, day)) - day)
        day += gaps[-1]
    assert gaps == [3, 7, 14, 30, 60, 60, 60]


def test_three_good_answers_on_one_day_are_one_step():
    assert due_in(state([event(0, f, hour=h) for h, f in enumerate(("explain", "fix", "run"))], 0)) == 3


def test_back_after_two_months_is_solid_but_due():
    s = state([event(0), event(3, "fix", transfer=True)], 70)
    assert (s["state"], s["marks"]) == ("solid", ["due"])


def test_missed_three_times_waits_for_a_lesson_and_then_a_day():
    misses = [event(day, score=2.0) for day in (0, 1, 2)]
    assert [state(misses, day)["stop"] for day in (1, 2, 9)] == [False, True, True]
    learned = [*misses, event(3, kind="learn", score=None)]
    assert [state(learned, day)["stop"] for day in (3, 4)] == [True, False]
    assert state([*learned, event(4, score=2.0)], 4)["stop"] is True


def test_a_mistake_closes_only_with_another_question_of_the_same_family():
    miss = event(0, "fix", 2.0, "skill:a", missed=["Groups errors by cause"], wrong_core=True)
    assert [(m["text"], m["question"], m["at"], m["core"]) for m in state([miss], 0)["mistakes"]] == [("Groups errors by cause", "skill:a", at(0), True)]
    for later, left in ((event(1, "fix", question="skill:a"), 1), (event(1, "build"), 1), (event(1, "fix", 3.2), 1), (event(1, "fix"), 0),
                        (event(1, "fix", kind="retry"), 1)):
        assert len(state([miss, later], 1)["mistakes"]) == left


def test_the_goal_changes_and_proof_stays():
    events = [event(0, "build"), event(4, "fix", transfer=True), event(8, "choose", transfer=True)]
    found = {role: state(events, 8, role=role) for role in ("ai_engineer", "product_manager")}
    assert found["ai_engineer"]["state"] == "job_ready" and found["product_manager"]["state"] == "solid"
    assert found["ai_engineer"]["families"] == found["product_manager"]["families"]


# ── events that don't count ──────────────────────────────────────────────────
def test_a_new_score_replaces_the_old_one():
    old = event(0, "fix", 2.0, "skill:a", missed=["x"])
    new = {**old, "id": "new", "score": 4.0, "missed": [], "replaces": old["id"]}
    newest = {**new, "id": "newest", "score": 3.2, "replaces": "new"}
    s = state([newest, old, new], 0)
    assert (s["families"], s["questions"], s["latest"], s["mistakes"]) == ({"fix": "partly"}, 1, 3.2, [])


def test_a_retired_question_is_left_out(monkeypatch):
    from buddy.services.buddy.blueprint import talk_bank

    events = [event(0, question="skill:good"), event(3, "fix", transfer=True, question="skill:bad"), event(4, "run", question="case:old:twist")]
    assert state(events, 4)["state"] == "solid"
    monkeypatch.setattr(talk_bank, "labels", lambda: {"bad": {"label": "retired"}, "old": {"label": "retired"}, "good": {"label": "checked"}})
    assert (state(events, 4)["state"], state(events, 4)["families"]) == ("learning", {"explain": "good"})


def test_unknown_concepts_and_the_future_are_left_out():
    found = skills.states([event(0, concept="cobol"), event(9)], at(1), role="nobody")
    assert set(found) == set(concepts.all_concepts()) and found["splitting-text"]["state"] == "new"


def test_progress_of_a_job():
    events = [event(0, "explain"), event(3, "build", transfer=True), event(6, "fix", transfer=True), event(9, "choose", transfer=True),
              event(0, "build", concept="grounding"), event(4, "fix", concept="grounding", transfer=True), event(0, concept="kv-cache", score=2.0),
              event(0, concept="voice-ai")]
    progress = skills.job_progress(skills.states(events, at(9, 23), role="ai_engineer", level="senior"), "ai_engineer", "senior")
    needed = sum(map(len, concepts.job_needs("ai_engineer", "senior").values()))
    assert progress == {"must": 20, "jobReady": 1, "solid": 2, "familiesNeeded": needed, "familiesShown": 5, "new": 17}
    assert skills.job_progress({}, "ai_engineer", "senior")["new"] == 20


# ── anything can happen ──────────────────────────────────────────────────────
CONCEPTS = ("splitting-text", "grounding", "ownership", "trees", "cobol")


def random_history(rng: random.Random) -> list[dict]:
    events = []
    for _ in range(rng.randint(0, 30)):
        events.append(event(
            rng.randint(0, 60), rng.choice([*concepts.FAMILIES, "story", ""]), rng.choice([None, round(rng.uniform(1, 5), 2), round(rng.uniform(3, 5), 2)]),
            rng.choice(["", "skill:a", "skill:b", None, None]), concept=rng.choice(CONCEPTS), hour=rng.randint(0, 22),
            kind=rng.choice(["answer"] * 5 + ["practice", "lesson", "learn", "retry"]), level=rng.choice(concepts.LEVELS), hints=rng.choice([0, 0, 1, 2]),
            explained=rng.random() < 0.1, transfer=rng.random() < 0.6, missed=rng.sample(["x", "y", "z"], rng.randint(0, 2)),
            wrong_core=rng.random() < 0.1, replaces=rng.choice(events)["id"] if events and rng.random() < 0.05 else None))
    return events


def same_day_shuffled(rng: random.Random, events: list[dict]) -> list[dict]:
    """The same events in another order, each at another time of its day."""
    moved = [{**e, "at": e["at"].replace(hour=rng.randint(0, 22))} for e in events]
    rng.shuffle(moved)
    return moved


def test_two_thousand_random_histories():
    rng = random.Random(7)
    for _ in range(2000):
        events, now = random_history(rng), rng.randint(0, 70)
        role, level = rng.choice(["ai_engineer", "software_developer", "other"]), rng.choice(["junior", "mid", "senior"])
        found = skills.states(events, at(now, 23), role=role, level=level)
        needs = concepts.job_needs(role, level)
        assert set(found) == set(concepts.all_concepts())
        for concept in CONCEPTS[:-1]:
            s = found[concept]
            assert s["state"] in ("new", "learning", "solid", "job_ready")
            assert ("check_again" not in s["marks"]) or s["state"] in ("solid", "job_ready")
            assert ("not_shown" not in s["marks"]) or s["state"] == "new"
            assert (s["state"] == "new") == (s["last"] is None) == (s["questions"] == 0) == (s["first"] is None)
            assert s["state"] != "job_ready" or (needs[concept] and not s["openFamilies"])
            assert set(s["openFamilies"]) <= set(needs.get(concept, []))
            assert ("due" in s["marks"]) == (s["due"] is not None and s["due"] <= at(now).date())
            assert not (s["missesInRow"] >= 2 and s["state"] in ("solid", "job_ready"))
        progress = skills.job_progress(found, role, level)
        assert 0 <= progress["jobReady"] <= progress["solid"] <= progress["must"] - progress["new"]
        assert 0 <= progress["familiesShown"] <= progress["familiesNeeded"]

        other = skills.states(same_day_shuffled(rng, events), at(now, 23), role=role, level=level)
        for concept in CONCEPTS[:-1]:
            keys = [k for k in found[concept] if k not in ("last", "mistakes")]   # these two show the time itself
            assert {k: found[concept][k] for k in keys} == {k: other[concept][k] for k in keys}
            assert {m["text"] for m in found[concept]["mistakes"]} == {m["text"] for m in other[concept]["mistakes"]}


def test_solid_agrees_with_comparing_every_pair():
    """Without misses nothing moves back, so solid means: two good answers that fit the rule exist."""
    rng, seen = random.Random(8), set()
    for _ in range(500):
        events = [event(rng.randint(0, 9), rng.choice(["explain", "fix"]), rng.choice([3.2, 4.0]), transfer=rng.random() < 0.3) for _ in range(rng.randint(1, 5))]
        good = [e for e in events if e["score"] >= 3.5]
        pair = any(a["family"] != b["family"] and abs((a["at"].date() - b["at"].date()).days) >= 3 and (a["transfer"] or b["transfer"])
                   for a, b in itertools.combinations(good, 2))
        assert (state(events, 10)["state"] == "solid") == pair
        seen.add(pair)
    assert seen == {True, False}


# ── the coverage map ─────────────────────────────────────────────────────────
def test_the_coverage_map_counts_what_exists():
    found = coverage.table()
    assert len(found["concepts"]) == len(concepts.all_concepts())
    rows = {row["id"]: row["families"] for row in found["concepts"]}
    assert set(rows["ownership"]) == {"story"} and rows["trees"]["build"]["medium"]["usable"] > 0
    for concept, families in rows.items():
        for family, levels in families.items():
            for level, place in levels.items():
                assert place["usable"] == coverage.unseen(set(), concept, family, level)
    needs = concepts.job_needs("ai_engineer", "senior")
    for gap in found["gaps"]["ai_engineer"]:
        assert gap["family"] in needs[gap["concept"]] and gap["count"] == coverage.unseen(set(), gap["concept"], gap["family"], gap["level"]) < 2
    counts = [gap["count"] for gap in found["gaps"]["ai_engineer"]]
    assert counts == sorted(counts)


def test_unseen_leaves_out_what_was_heard():
    before = coverage.unseen(set(), "trees", "build")
    assert coverage.unseen({"blind:maximum-depth-of-binary-tree"}, "trees", "build") == before - 1
    assert coverage.unseen({"tree_max_depth"}, "trees", "build") == before - 1     # the same task under its older name
    assert coverage.unseen({"beh:easy-2"}, "ownership") == coverage.unseen(set(), "ownership") - 1
    assert coverage.unseen(set(), "cobol") == 0


def test_every_problem_and_sorted_story_has_a_concept():
    from buddy.services.buddy.blueprint import coding_bank, talk_bank

    assert all(coverage.problem_concept(problem["id"]) in concepts.all_concepts() for problem, _, _ in coding_bank._pool())
    assert coverage.problem_concept("sql_second_salary_by_dept") == "sql-windows" and coverage.problem_concept("nothing") is None
    ids = {f"beh:{r['id']}" for r in talk_bank.every_record("behaviour")}
    assert set(coverage.BEHAVIOUR_CONCEPT) <= ids and all(map(concepts.is_people, coverage.BEHAVIOUR_CONCEPT.values()))
