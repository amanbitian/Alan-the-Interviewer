"""How the questions of a blueprint are worded: the model first, a prepared line last. No model: `_call` is replaced."""
from __future__ import annotations

import random
import re

from buddy.services.buddy.blueprint import builder, prepare

SETUP = {"mode": "practice", "inputCase": "role", "role": "other", "level": "mid", "interviewMode": "coach", "difficulty": "medium",
         "durationMinutes": 15, "topic": "PostgreSQL indexing", "sections": [{"section": "skills", "difficulty": "medium", "choice": None}]}
IDEAS = ("a composite index beats two single ones", "a partial index saves space on old orders", "the planner ignores an index and scans the table",
         "too many indexes slow down every insert", "an index-only scan answers a report", "a unique index stops a double booking",
         "an expression index helps a search by lower-case email", "a rebuild of a bloated index blocks the writers")


def _write(monkeypatch, refused: set[str]):
    """The model writes a good question for every task except the refused ones, where it asks two things."""
    seen: dict[str, int] = {}

    def call(_session, _kind, _shape, _system, user, _tokens):
        out = []
        for task in re.findall(r"^- id: (\S+)", user, re.M):
            seen[task] = seen.get(task, 0) + 1
            idea = IDEAS[(int(task[1:]) - 1 + (4 if task[0] == "r" else 0)) % len(IDEAS)]
            question = "What is it? And why? And how?" if task in refused else f"Suppose {idea} in PostgreSQL. What would you do?"
            out.append(prepare.Written(id=task, question=question, points=[prepare.WrittenPoint(point="Names the cause", probe="What happens first?")] * 3))
        return prepare.Questions(questions=out)

    monkeypatch.setattr(prepare, "_call", call)
    monkeypatch.setattr(prepare.builder, "from_bank", lambda *a, **k: None)
    plan = builder.build(SETUP, seed=4)
    return plan, seen, prepare.write_questions("s", plan, random.Random(4), [], frozenset())


def test_a_refused_question_is_tried_three_times_and_gives_way_to_a_written_reserve_question(monkeypatch):
    plan, seen, made = _write(monkeypatch, {"s1"})
    assert seen["s1"] == prepare.TRIES and seen["s2"] == 1
    assert made["prepared"] == 1
    assert all(stage["question"].startswith("Suppose") for stage in plan["stages"])
    assert [x["question"].startswith("Let's talk about") for x in plan["reserve"]].count(True) == 1
    asked = [x["question"] for x in [*plan["stages"], *plan["reserve"]]]
    assert len(set(asked)) == len(asked)


def test_without_a_written_reserve_question_the_prepared_line_is_asked(monkeypatch):
    everything = {f"{letter}{n}" for letter in "sr" for n in range(1, 12)}
    plan, _, made = _write(monkeypatch, everything)
    assert made["written"] == 0 and all(stage["question"] for stage in [*plan["stages"], *plan["reserve"]])


def test_a_project_line_that_is_used_twice_gets_a_question_from_another_side():
    """Eight lines, nine questions: "how did you decide on 200 metres" came twice in other words."""
    lines = ["sent the position after 200 metres", "chose PostgreSQL", "sent the position after 200 metres", "chose PostgreSQL"]
    stages = [{"id": f"s{n}", "section": "projects", "source": {"type": "resume", "ref": line}, "skill": line, "difficulty": "medium"}
              for n, line in enumerate(lines, 1)]
    sides = [prepare._side(x, stages) for x in stages]
    assert sides[:2] == ["", ""] and sides[2] and sides[3] and sides[2] != sides[3]
    assert sides[2] in prepare._task(stages[2], [], sides[2]) and "Ask only" not in prepare._task(stages[0], [])
    assert prepare._side({**stages[2], "section": "skills"}, [{**x, "section": "skills"} for x in stages]) == ""
