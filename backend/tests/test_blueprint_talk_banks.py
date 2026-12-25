"""The written question banks of the blueprint interview: case study, behaviour, skills and system design."""
from __future__ import annotations

import json
import random
import re
from collections import Counter
from pathlib import Path

import pytest

from buddy.services.buddy.blueprint import checks, design_bank, rules, talk_bank

PACKS = json.loads((Path(__file__).resolve().parents[2] / "docs" / "company-packs.json").read_text(encoding="utf-8"))
JOBS = [role for role in rules.ROLES if role != "other"]
# The first files, written and reviewed by hand. New questions are checked in test_question_factory.py.
CASES, BEHAVIOUR, SKILLS = (talk_bank._read(talk_bank.BANKS / f"{name}.json") for name in ("cases", "behaviour", "skills"))
PARTS = [(case, name, part) for case in CASES for name, part in case["parts"].items()]
# Words that say nothing about the answer, so a follow-up may share them with its point.
_EMPTY = set("""what which would your does this that more from them they with when have been tell could about first make need know
want people there their these those then than will were also into only some such each other very much many like same thing things
where while after before between whom whose says said used uses give gives take takes gets sees look looks find finds asks still
even just both most over here might should something anything everything someone somebody anybody everybody without under well good
better best work works working real really happen happens happened made means done doing goes going come comes back long right part
parts ways names tells keep keeps kept show shows instead place second three number numbers week month next main clear clearly
change changes changed today day time""".split())


def every_text(record: dict) -> list[str]:
    return [record["question"], *([record["notes"]] if record["notes"] else []), *record["examples"].values(), *(p[k] for p in record["points"] for k in ("point", "probe"))]


def telling(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{4,}", text.lower().replace("'", "")) if w not in _EMPTY}


def numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", text)}


def design_stages() -> list[dict]:
    return [stage for q in design_bank._index() for stage in design_bank._stages(q["id"])]


# ── every written record ─────────────────────────────────────────────────────
@pytest.mark.parametrize("record,difficulty", [
    *((part, case["difficulty"]) for case, _, part in PARTS), *((r, r["difficulty"]) for r in [*BEHAVIOUR, *SKILLS]),
])
def test_record_is_complete_and_can_be_spoken(record, difficulty):
    assert len(record["points"]) == rules.POINTS[difficulty]
    assert set(record["examples"]) == {"weak", "good", "excellent"}
    lengths = [len(record["examples"][k].split()) for k in ("weak", "good", "excellent")]
    assert 2 <= lengths[0] < lengths[2]
    # Longer is not better. The scorer read every example, and the excellent one must win (questions/factory.py --label).
    if "id" in record:
        scores = talk_bank.labels()[record["id"]]["results"]
        assert scores["excellent"] > scores["good"] >= 3
    else:       # one part of a case. The case is scored as a whole
        assert lengths[1] < lengths[2]
    assert record["question"].count("?") <= 1 and len(record["question"].split()) <= rules.MAX_QUESTION_WORDS
    assert checks._text_problems(record["question"]) == []
    for point in record["points"]:
        assert point["probe"].count("?") == 1 and point["probe"].endswith("?")
        assert len(point["probe"].split()) <= 30
    assert len({p["probe"] for p in record["points"]}) == len(record["points"])
    for text in every_text(record):
        assert text and text == text.strip()
        assert not re.search(r"[*#_<>{}\[\]()|/\\=+$%&\"“”–—;`~]|\s-|\d-\d|\.\.", text), text
        assert not checks._UNSAFE.search(text), text


@pytest.mark.parametrize("context,record", [
    *((case["parts"]["situation"]["question"], part) for case, _, part in PARTS), *(("", r) for r in [*BEHAVIOUR, *SKILLS]),
])
def test_no_follow_up_gives_its_point_away(context, record):
    for point in record["points"]:
        given = telling(f"{context} {record['question']}")
        assert not (telling(point["point"]) - given) & telling(point["probe"]), point


def test_ids_and_questions_are_unique():
    for records in (CASES, BEHAVIOUR, SKILLS):
        assert len({r["id"] for r in records}) == len(records)
    questions = [part["question"] for _, _, part in PARTS] + [r["question"] for r in [*BEHAVIOUR, *SKILLS]]
    assert len(set(questions)) == len(questions)
    for group in (BEHAVIOUR, SKILLS):
        for i, a in enumerate(group):
            for b in group[:i]:
                assert not checks.is_repeat(a["question"], b["question"]), (a["id"], b["id"])


# ── case study ───────────────────────────────────────────────────────────────
def test_at_least_one_case_for_each_type_and_difficulty():
    counts = talk_bank.case_counts()
    assert set(counts) == set(rules.CASE_TYPES) and all(n >= 1 for c in counts.values() for n in c.values())
    for case in CASES:
        assert list(case["parts"]) == list(talk_bank.CASE_PARTS)
        assert 6 <= len(case["facts"]) <= 12
        assert ("conflict" in case) == (case["difficulty"] == "hard")
        for fact in case["facts"]:
            assert fact["ask"].count("?") == 1 and "?" not in fact["answer"] and len(fact["answer"].split()) <= 45
            assert not re.search(r"[*#_<>()|/=+$%\"]", fact["answer"])
    assert sum(talk_bank.CASE_PARTS.values()) == 20


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case_numbers_fit_together(case):
    known = set()
    for check in case["checks"]:
        left, right = check.rsplit(" = ", 1)
        assert re.fullmatch(r"(?:round|[\d\s.,+*/()-])+", left), check
        assert eval(left) == pytest.approx(float(right), abs=0.051), check  # noqa: S307 - only digits and signs, checked above
        known |= numbers(left) | {abs(float(right))}
    known |= {n for text in [*(f"{f['ask']} {f['answer']}" for f in case["facts"]), *(p["question"] for p in case["parts"].values()),
                             *case["assumed"]] for n in numbers(text)}
    for name, part in case["parts"].items():
        for text in every_text(part):
            assert numbers(text) <= known, (name, numbers(text) - known, text)
    # What the facts say must be used in the sums, not only sit next to them.
    assert len(case["checks"]) >= 2


def test_two_facts_of_a_hard_case_disagree_and_buddy_knows_it():
    for case in (c for c in CASES if c["difficulty"] == "hard"):
        a, b = (case["facts"][n - 1]["answer"] for n in case["conflict"])
        assert a != b
        stage = talk_bank.pick_case(random.Random(1), case["type"], "hard")[0]
        assert "Never point that out first" in stage["notes"]


def test_pick_case_gives_five_parts_with_the_same_facts():
    stages = talk_bank.pick_case(random.Random(3), "product", "medium")
    assert [s["part"] for s in stages] == ["situation", "approach", "details", "twist", "decision"]
    assert sum(s["minutes"] for s in stages) == 20
    assert len({s["group"] for s in stages}) == 1 and {s["group"] for s in stages} == {s["source"]["ref"] for s in stages}
    assert all(s["facts"] == stages[0]["facts"] and s["maxFollowups"] == 2 for s in stages)
    every = {f"case:{c['id']}" for c in talk_bank._bank("cases")}
    assert talk_bank.pick_case(random.Random(3), "product", "medium", exclude=every) == []
    # What one interview changes must not reach the next one.
    stages[0]["facts"].clear()
    stages[0]["points"][0]["point"] = "changed"
    again = talk_bank.pick_case(random.Random(3), "product", "medium")
    assert again[0]["facts"] and again[0]["points"][0]["point"] != "changed"


# ── behaviour and skills ─────────────────────────────────────────────────────
def test_behaviour_covers_every_company_value_at_every_difficulty():
    assert len(BEHAVIOUR) >= 36
    assert min(Counter(r["difficulty"] for r in BEHAVIOUR).values()) >= 12
    counts = talk_bank.behaviour_counts()
    wanted = {value for company in PACKS["companies"].values() for value in company["values"]} | {"Handling conflict", "Failure", "Influence"}
    assert not {(v, d) for v in wanted for d in rules.DIFFICULTIES if not counts.get(v, {}).get(d)}
    assert set(counts) <= wanted  # no value with a typing mistake


def test_pick_behaviour():
    stage = talk_bank.pick_behaviour(random.Random(1), "hard", value="Dive Deep")
    assert stage["skill"] == "Dive Deep" and len(stage["points"]) == 4 and stage["maxFollowups"] == 3
    seen = set()
    while stage := talk_bank.pick_behaviour(random.Random(1), "easy", exclude=seen):
        seen.add(stage["source"]["ref"])
    assert len(seen) == sum(r["difficulty"] == "easy" for r in talk_bank._bank("behaviour"))
    assert talk_bank.pick_behaviour(random.Random(1), "easy", value="Nothing") is None


def test_fifteen_skill_questions_for_each_job():
    for role in JOBS:
        counts = talk_bank.skill_counts(role)
        assert sum(c["easy"] >= 1 and c["medium"] >= 1 and c["hard"] >= 1 for c in counts.values()) >= 5, role
    assert sum(sum(c.values()) for c in talk_bank.skill_counts("other").values()) >= 6


def test_every_stage_has_private_notes():
    for name, section in (("behaviour", "behaviour"), ("skills", "skills")):
        for r in talk_bank._bank(name):
            assert talk_bank._stage("x", r, section=section, skill="x", minutes=5)["notes"]
    assert all(part["notes"] for _, _, part in PARTS)


def test_pick_skill_never_changes_the_subject():
    rng = random.Random(1)
    assert talk_bank.pick_skill(rng, "software_developer", "easy", skill="Data and databases")["skill"] == "Data and databases"
    assert talk_bank.pick_skill(rng, "software_developer", "hard", skill="Debugging")["skill"] == "Debugging and performance"
    assert talk_bank.pick_skill(rng, "software_developer", "easy", skill="Kafka") is None
    assert talk_bank.pick_skill(rng, "software_developer", "easy", skill="") is None
    assert talk_bank.pick_skill(rng, "product_manager", "medium")["section"] == "skills"


# ── system design ────────────────────────────────────────────────────────────
def test_design_questions_are_usable():
    assert len(design_bank._index()) >= 40
    for stage in design_stages():
        problems = checks._text_problems(stage["question"]) + checks._point_problems(stage)
        assert problems == [], (stage["id"], stage["question"], problems)
        assert stage["question"].count("?") == 1 and stage["question"].endswith("?")
        assert not re.search(r"[\"`*“”]", stage["question"]) and stage["minutes"] >= 2
        assert stage["points"] and stage["maxFollowups"] == rules.MAX_FOLLOWUPS[stage["difficulty"]]
        assert len({p["probe"] for p in stage["points"]}) == len(stage["points"]), stage["id"]
        for point in stage["points"]:
            assert point["probe"].count("?") == 1
            assert not telling(point["probe"]) & telling(point["point"]), point


def test_design_parts_carry_the_facts_and_fill_the_time():
    stages = design_bank.pick_design(random.Random(2), "hard", topic="design-social", company="meta")
    assert sum(s["minutes"] for s in stages) == 30
    assert len({s["group"] for s in stages}) == 1 and stages[0]["part"] == "Questions to ask first"
    assert all(s["facts"] == stages[0]["facts"] for s in stages)
    question = design_bank.design_interview.load_question(stages[0]["group"].removeprefix("design:"))
    assert [f["ask"] for f in stages[0]["facts"]][: len(question["clear"])] == [ask for ask, _ in question["clear"]]
    # A point of the first part must not hold the answer, because the report shows it.
    assert not any("your answer" in p["point"] for p in stages[0]["points"])


def test_design_choice_follows_topic_company_and_role():
    companies = {q["id"]: q["companies"] for q in design_bank._index()}
    topics = {t["id"]: t["counts"] for t in design_bank.topics()}
    assert sum(sum(c.values()) for c in topics.values()) == len(companies)

    def picked(**wish) -> set[str]:
        return {design_bank.pick_design(random.Random(i), **wish)[0]["group"].removeprefix("design:") for i in range(60)}

    assert all("netflix" in companies[q] for q in picked(difficulty="hard", company="netflix"))
    assert all(q.startswith("design-orders-") for q in picked(difficulty="medium", topic="design-orders", company="netflix"))
    assert not any(q.startswith("design-ml-") for q in picked(difficulty="hard"))
    for role in design_bank.AI_ROLES:
        for difficulty in ("medium", "hard"):
            assert all(q.startswith("design-ml-") for q in picked(difficulty=difficulty, role=role))
        assert picked(difficulty="easy", role=role)
    assert "design-ml-8" in picked(difficulty="hard", role="ai_engineer")
    every = {f"design:{q}" for q in companies}
    assert design_bank.pick_design(random.Random(1), "hard", exclude=every) == []
