"""How the questions of a blueprint are worded: the model first, a prepared line last. No model: `_call` is replaced."""
from __future__ import annotations

import random
import re

import pytest

from buddy.services.buddy.blueprint import builder, prepare

SETUP = {"mode": "practice", "inputCase": "role", "role": "other", "level": "mid", "interviewMode": "coach", "difficulty": "medium",
         "durationMinutes": 15, "topic": "PostgreSQL indexing", "sections": [{"section": "skills", "difficulty": "medium", "choice": None}]}
IDEAS = ("a composite index beats two single ones", "a partial index saves space on old orders", "the planner ignores an index and scans the table",
         "too many indexes slow down every insert", "an index-only scan answers a report", "a unique index stops a double booking",
         "an expression index helps a search by lower-case email", "a rebuild of a bloated index blocks the writers")


def _write(monkeypatch, refused: set[str]):
    """The model writes a good question for every task except the refused ones, where it asks two things."""
    seen: dict[str, int] = {}

    def call(_session, _kind, shape, _system, user, _tokens):
        if shape is not prepare.Questions:
            raise RuntimeError("only the writer is here")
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
    # The same line in the skills part is still the same line. A line of the job is asked about in many ways anyway.
    assert prepare._side({**stages[2], "section": "skills"}, [*stages[:2], {**stages[2], "section": "skills"}])
    assert prepare._side(stages[2], [{**x, "source": {**x["source"], "type": "jd"}} for x in stages]) == ""


def test_a_second_question_is_cut_off():
    cut = prepare.one_question
    assert cut("With those three source teams, which one pushed back hardest — and what did you have to give up?") == "With those three source teams, which one pushed back hardest?"
    assert cut("How did you pick the baseline for the forecast at GreenBasket? What would you use today?") == "How did you pick the baseline for the forecast at GreenBasket?"
    whole = "How did you decide what to cache and for how long in the availability search?"
    assert cut(whole) == whole and cut("Why? And how did you do it?") == "Why? And how did you do it?"


RESUME = """Lead Product Manager, Payments, Orbita Marketplace, 2020 - Present
- Stopped a loyalty wallet project after six months because sellers did not use it
- Lead two product managers
Product Manager, Fernway Travel, 2016 - 2020
- Rebuilt the refund flow, support tickets about refunds went down by a third"""


def _stage(kind: str, ref: str, question: str) -> dict:
    return {"section": "projects", "source": {"type": kind, "ref": ref}, "skill": "", "payload": {}, "question": question}


def test_work_is_not_moved_to_another_employer():
    wallet = "Stopped a loyalty wallet project after six months because sellers did not use it"
    assert prepare.inputs.job_of(RESUME, wallet).startswith("Lead Product Manager, Payments, Orbita")
    wrong = lambda kind, ref, text: prepare.checks.invented(_stage(kind, ref, text), RESUME, RESUME)  # noqa: E731
    assert "Fernway" in wrong("resume", wallet, "You stopped the loyalty wallet at Fernway. What did you learn?")
    assert wrong("resume", wallet, "You stopped the loyalty wallet at Orbita. What did you learn?") == ""
    assert wrong("resume", wallet, "Launching the loyalty wallet took a while. What told you to stop?") == ""
    # A line of the job may start from the resume, not from nothing.
    assert wrong("jd", "Own the refund process", "You rebuilt the refund flow at Fernway. Who had to agree?") == ""
    assert "nobody mentioned" in wrong("jd", "Own the budget", "You built the budget model last year. Who had to agree?")


def test_a_hidden_claim_is_refused(monkeypatch):
    found = prepare.Claims(claims=[prepare.Claim(id="s1", claim="the queue fell behind", in_resume=False), prepare.Claim(id="s2", claim="built it", in_resume=True)])
    monkeypatch.setattr(prepare, "_call", lambda *_: found)
    written = [prepare.Written(id="s1", question="How did you handle it when the queue fell behind?", points=[prepare.WrittenPoint(point="x", probe="y")])]
    assert prepare._hidden_claims("s", written, RESUME) == {"s1": "the queue fell behind"}
    monkeypatch.setattr(prepare, "_call", lambda *_: 1 / 0)
    assert prepare._hidden_claims("s", written, RESUME) == {}


def test_habits_that_sound_like_a_machine_are_noticed():
    line = "Mapped the claims process and removed two approval steps, average handling time went from 11 to 7 days"
    stage = {"id": "s4", "source": {"type": "resume", "ref": line}}
    others = [{"id": "s1", "question": "Tell me about X"}, {"id": "s2", "question": "Tell me about Y at ten times the size"}, {"id": "s4", "question": None}]
    assert prepare._habits("Two approval steps went away in your claims process. How did you pick those two?", stage, others) == []
    assert "reads" in prepare._habits("You mapped the claims process and removed two approval steps. How?", stage, others)[0]
    assert "growing" in prepare._habits("What breaks in the claims process when it grows tenfold?", stage, others)[0]
    assert "starts" in prepare._habits("Tell me about the claims process.", stage, others)[0]
    # A line of the job is short and may be named as it is.
    assert prepare._habits("You mapped the claims process and removed two approval steps. How?", {**stage, "source": {"type": "jd", "ref": line}}, others) == []


def test_a_habit_is_no_reason_to_ask_a_prepared_line_in_the_end(monkeypatch):
    """Refused twice for its first words, asked the third time: still better than a line that fits anybody."""
    tries = []

    def call(_session, _kind, shape, _system, user, _tokens):
        if shape is not prepare.Questions:
            raise RuntimeError("only the writer is here")
        ids = re.findall(r"^- id: (\S+)", user, re.M)
        tries.append(len(ids))
        return prepare.Questions(questions=[prepare.Written(
            id=task, question=f"Tell me about PostgreSQL when {IDEAS[(int(task[1:]) - 1 + (4 if task[0] == 'r' else 0)) % len(IDEAS)]}.",
            points=[prepare.WrittenPoint(point="Names the cause", probe="What happens first?")] * 3) for task in ids])

    monkeypatch.setattr(prepare, "_call", call)
    monkeypatch.setattr(prepare.builder, "from_bank", lambda *a, **k: None)
    plan = builder.build(SETUP, seed=4)
    made = prepare.write_questions("s", plan, random.Random(4), [], frozenset())
    assert made["written"] == 2 and made["rewritten"] >= 1 and made["prepared"] == 0


def test_the_model_reads_the_whole_resume_and_what_the_level_means():
    plan = {"title": "Business analyst", "setup": {"level": "senior"}}
    text = prepare._about(plan, "Dorota, claims system", "Build reports")
    assert "Dorota, claims system" in text and "Build reports" in text and "Never a definition" in text
    assert "you know nothing about the person's past" in prepare._about({**plan, "setup": {"level": "junior"}}, "", "")


def test_a_prepared_line_about_a_duty_is_a_sentence():
    lead = lambda skill: builder._lead_in({"section": "skills", "skill": skill, "source": {"type": "jd", "ref": skill}, "payload": {}})  # noqa: E731
    assert lead("Review code") == "In this job you would review code." and lead("Map processes") == "In this job you would map processes."
    assert lead("Stakeholder management") == "This job asks for stakeholder management." and lead("SQL") == "This job asks for SQL."


@pytest.mark.parametrize("level, question, fits", [
    ("senior", "How do you use Airflow to run the nightly load?", False),
    ("senior", "Which risk of the nightly load did you accept on purpose?", True),
    ("junior", "How did you win the leadership for the nightly load?", False),
    ("junior", "How did you check that the nightly load was complete?", True),
    ("mid", "How do you use Airflow to run the nightly load?", True)])
def test_a_question_fits_the_level(level, question, fits):
    assert (prepare.level_problem(question, level, "Built the nightly load in Airflow") == "") is fits


def test_what_the_resume_says_is_never_too_big():
    assert prepare.level_problem("How did the budget for the club change?", "junior", "Kept the budget of a student club") == ""


def test_a_right_question_with_a_bad_habit_comes_before_a_prepared_line(monkeypatch):
    """The stricter level rule doubled the prepared lines, because later tries failed for another reason."""
    calls = []

    def call(_session, _kind, shape, _system, user, _tokens):
        if shape is not prepare.Questions or calls:
            raise RuntimeError("away")
        calls.append(user)
        return prepare.Questions(questions=[
            prepare.Written(id=task, question=f"Suppose {IDEAS[n]} in PostgreSQL. What do you do first?", points=[prepare.WrittenPoint(point="Names the cause", probe="What happens first?")] * 3)
            for n, task in enumerate(re.findall(r"^- id: (\S+)", user, re.M))])

    monkeypatch.setattr(prepare, "_call", call)
    monkeypatch.setattr(prepare.builder, "from_bank", lambda *a, **k: None)
    monkeypatch.setattr(prepare, "_habits", lambda *a: ["sounds like a machine"])
    plan = builder.build(SETUP, seed=4)
    prepare.write_questions("s", plan, random.Random(4), [], frozenset())
    assert plan["stages"][0]["question"].startswith("Suppose") and sum(x["question"].startswith("Suppose") for x in plan["stages"]) >= 2




def test_checking_a_skill_under_another_name_comes_to_an_end():
    """"postgres" is read as PostgreSQL, and a resume from a PDF without spaces has it inside a longer word. Crossing it out never ended."""
    stage = {"section": "projects", "question": "How did you use postgres in the reporting work there?", "payload": {}, "skill": "Reports",
             "source": {"type": "resume", "ref": "Reports with usedPostgreSQLand more"}}
    assert prepare.checks.invented(stage, "Reports with usedPostgreSQLand more", "Reports with usedPostgreSQLand more") == ""
    stage["question"] = "How did you use postgres and Mercedes in the reporting work there?"
    assert "Mercedes" in prepare.checks.invented(stage, "Reports with usedPostgreSQLand more", "Reports with usedPostgreSQLand more")
