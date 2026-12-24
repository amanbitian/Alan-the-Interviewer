"""The coding questions of the blueprint interview: the compiled Blind bank, the SQL questions and `coding_bank`.

The deep check of the Blind bank (random inputs, wrong solutions, speed) is tools/blueprint_bank/verify.py.
"""
from __future__ import annotations

import json
import random

import pytest

from buddy.services.buddy.blueprint import checks, coding_bank, rules
from buddy.tech.bank.blind import BLIND_PROBLEMS
from buddy.tech.bank.sql_interview import SQL_INTERVIEW_PROBLEMS, _core
from buddy.tech.problem_bank import validate_problem
from buddy.tech.sandbox import outputs_match

EVERY = [row[0] for row in coding_bank._pool()]


@pytest.fixture()
def company_list(monkeypatch, tmp_path):
    """Use a small company list, or none at all."""
    def use(data):
        path = tmp_path / "company_questions.json"
        if data is not None:
            path.write_text(json.dumps(data), "utf8")
        monkeypatch.setattr(coding_bank, "COMPANY_LIST", path)
        coding_bank._company_list.cache_clear()

    yield use
    monkeypatch.undo()
    coding_bank._company_list.cache_clear()


def listed(**windows):
    return {"problems": {slug.replace("_", "-"): {"title": slug, "guide": slug.replace("_", "-")} for slug in windows} | {"other": {"title": "no walkthrough"}},
            "companies": {"google": {slug.replace("_", "-"): [window, 1.0] for slug, window in windows.items()} | {"other": ["30d", 9]}, "meta": {}}}


# ── the problems ─────────────────────────────────────────────────────────────
def test_the_blind_lists_are_complete():
    assert len(BLIND_PROBLEMS) == 150
    assert sum(p["extra"]["blind"] == 75 for p in BLIND_PROBLEMS) == 75


def test_every_problem_is_valid_and_has_its_own_id_and_title():
    problems = coding_bank._all()
    assert [(p["id"], errors) for p in problems if (errors := validate_problem(p))] == []
    for key in ("id", "title"):
        assert len({p[key].lower() for p in problems}) == len(problems)
    assert max(len(p["id"]) for p in problems) <= 64


def test_blind_problems_have_hidden_tests_and_wrong_solutions():
    for p in BLIND_PROBLEMS:
        assert sum(bool(t["visible"]) for t in p["tests"]) >= 3 and sum(not t["visible"] for t in p["tests"]) >= 6, p["id"]
        large = [t for t in p["tests"] if callable(t.get("gen"))]
        assert len(large) == 1 and large[0]["gen"]() == large[0]["gen"](), p["id"]
        assert len(p["extra"]["wrongSolutions"]) >= (2 if p["extra"]["blind"] == 75 else 0), p["id"]


@pytest.mark.parametrize("problem", SQL_INTERVIEW_PROBLEMS, ids=lambda p: p["id"])
def test_sql_question(problem):
    """The answer does not depend on the order of the rows, and the tests catch every listed mistake."""
    schema, mode = problem["signature"]["schema"], problem["signature"]["compare"]

    def run(query, tables):
        return _core["_sql_rows"](_core["_sql_db"](schema, tables), query)

    cases = [t["args"][0] for t in problem["tests"]]
    best = [run(problem["reference_solution"]["sql"], case) for case in cases]
    assert best[0] and any(best[2:])
    for case, expected in zip(cases, best):
        assert outputs_match(run(problem["reference_solution"]["sql"], {name: rows[::-1] for name, rows in case.items()}), expected, mode)
    for wrong in problem["extra"]["wrongSolutions"]:
        assert any(not outputs_match(run(wrong["sql"], case), expected, mode) for case, expected in zip(cases, best)), wrong["why"]


def test_sql_has_every_difficulty():
    assert len(SQL_INTERVIEW_PROBLEMS) >= 25
    assert min(coding_bank.counts()["sql"].values()) >= 9


# ── the stage ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("difficulty", rules.DIFFICULTIES)
def test_every_stage_follows_the_rules(difficulty):
    keys = {"id", "group", "part", "section", "difficulty", "minutes", "skill", "mustHave", "question", "points", "examples", "facts", "notes",
            "maxFollowups", "source", "payload"}
    for problem, level, topics in coding_bank._pool():
        if level != difficulty:
            continue
        stage = coding_bank._stage(random.Random(problem["id"]), problem, level, rules.CODING_TOPICS[topics[0]], 20)
        assert set(stage) == keys and json.loads(json.dumps(stage)) == stage
        assert checks.check_question(stage, {"frozen": {"sections": [{"section": "coding", "difficulty": level}]}}, []) == [], problem["id"]
        assert len(stage["points"]) == rules.POINTS[level] and stage["maxFollowups"] == rules.MAX_FOLLOWUPS[level]
        assert not set(stage["question"]) & set("`[]{}()=<>^_*—"), stage["question"]
        assert "the task is called" not in stage["question"], problem["id"]
        assert len(stage["facts"]) >= 4 and stage["payload"] == {"problemId": problem["id"]} and coding_bank.get(problem["id"]) is problem


def test_wrong_solutions_and_brute_force_code_stay_out_of_the_stage():
    stage = coding_bank.pick(random.Random(1), "medium", source="blind75")
    text = json.dumps(stage)
    assert "def " not in text and "wrongSolutions" not in text


# ── picking ──────────────────────────────────────────────────────────────────
def test_counts_and_pick_agree_for_every_topic():
    """A cell with a number gives a question of exactly that topic and difficulty. An empty cell gives None."""
    for source in ("random", "blind75", "blind150"):
        for topic, levels in coding_bank.counts(source).items():
            for difficulty, number in levels.items():
                stage = coding_bank.pick(random.Random(3), difficulty, topics=(topic,), source=source)
                assert (stage is not None) == (number > 0), (source, topic, difficulty)
                if stage:
                    assert (stage["difficulty"], stage["skill"]) == (difficulty, rules.CODING_TOPICS[topic])


def test_difficulty_is_never_swapped():
    used = set()
    while stage := coding_bank.pick(random.Random(len(used)), "hard", topics=("sql",), exclude=used):
        assert coding_bank.get(stage["id"])["difficulty"] >= 4
        used.add(stage["id"])
    assert len(used) == coding_bank.counts()["sql"]["hard"]


def test_blind_75_is_a_part_of_blind_150():
    seen = {source: {coding_bank.pick(random.Random(i), "easy", source=source)["id"] for i in range(200)} for source in ("blind75", "blind150")}
    assert all(coding_bank.get(ref)["extra"]["blind"] == 75 for ref in seen["blind75"])
    assert {coding_bank.get(ref)["extra"]["blind"] for ref in seen["blind150"]} == {75, 150}


@pytest.mark.parametrize("role, only", [("business_analyst", {"SQL"}), ("product_analyst", {"SQL"}), ("software_developer", None), ("ml_engineer", None)])
def test_the_job_decides_about_sql(role, only):
    skills = {coding_bank.pick(random.Random(i), "medium", role=role)["skill"] for i in range(80)}
    assert skills == only if only else "SQL" not in skills


def test_no_sql_question_hides_behind_another_topic():
    for i in range(60):
        assert not coding_bank.pick(random.Random(i), "medium", topics=("maths_metrics",))["id"].startswith("sql_")


def test_the_same_task_never_comes_twice():
    ids = {p["id"] for p in EVERY}
    assert not ids & set(coding_bank.TWINS)
    assert {f"blind:{slug}" for slug in coding_bank.TWINS.values()} <= ids
    used = {"count_islands"}   # asked in an older interview, before the Blind problems existed
    assert "blind:number-of-islands" not in {coding_bank.pick(random.Random(i), "medium", topics=("graphs",), exclude=used)["id"] for i in range(200)}


def test_a_short_slot_gets_a_problem_that_fits():
    for i in range(60):
        assert coding_bank.get(coding_bank.pick(random.Random(i), "hard", minutes=20)["id"])["expected_minutes"] <= 30


def test_the_same_seed_gives_the_same_question():
    assert coding_bank.pick(random.Random(5), "easy") == coding_bank.pick(random.Random(5), "easy")


# ── companies ────────────────────────────────────────────────────────────────
def test_the_newest_company_questions_come_first(company_list):
    company_list(listed(**{"three_sum": "30d", "3sum": "3m", "group-anagrams": "6m", "number-of-islands": "older", "two-sum": "30d"}))
    assert coding_bank.company_basis("google") == "recent"
    used: set[str] = set()
    order = []
    while stage := coding_bank.pick(random.Random(1), "medium", source="company", company="google", exclude=used):
        order.append(stage["id"])
        used.add(stage["id"])
    assert order == ["blind:3sum", "blind:group-anagrams", "blind:number-of-islands"]
    # Nothing hard on the list: the caller hears it and nothing is swapped.
    assert coding_bank.pick(random.Random(1), "hard", source="company", company="google") is None
    assert coding_bank.pick(random.Random(1), "easy", source="company", company="meta") is None
    assert coding_bank.counts("company", "google")["two_pointers"] == {"easy": 0, "medium": 1, "hard": 0}


def test_without_the_company_list_the_tags_are_used(company_list):
    company_list(None)
    assert coding_bank.company_basis("google") == "tags"
    for i in range(40):
        stage = coding_bank.pick(random.Random(i), "medium", source="company", company="google")
        assert "google" in coding_bank.get(stage["id"])["extra"]["companies"]


def test_a_company_without_tags_gets_any_question(company_list):
    company_list(None)
    assert coding_bank.company_basis("nobody") == "random"
    assert coding_bank.pick(random.Random(1), "medium", source="company", company="nobody")
    assert coding_bank.counts("company", "nobody") == coding_bank.counts()


@pytest.mark.parametrize("text", ["", "[]", '{"problems": {}}'])
def test_a_broken_company_list_is_treated_as_missing(company_list, text):
    company_list(None)
    coding_bank.COMPANY_LIST.write_text(text, "utf8")
    assert coding_bank._company_list() is None
