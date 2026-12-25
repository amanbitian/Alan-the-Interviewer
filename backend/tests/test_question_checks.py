"""The question factory, the scorer test sets, the 40 answers for people and the admin page "Question check"."""
import json

import pytest

from buddy.errors import NotFoundError
from buddy.services.buddy.blueprint import scoring, talk_bank
from buddy.services.buddy.questions import factory, judge, ratings, scorer_test


@pytest.fixture()
def bank(tmp_path, monkeypatch):
    """A copy of the banks, so that no test writes a label into the real folder."""
    import shutil

    shutil.copytree(talk_bank.BANKS, tmp_path / "banks")
    monkeypatch.setattr(talk_bank, "BANKS", tmp_path / "banks")
    talk_bank.reload()
    yield tmp_path / "banks"
    monkeypatch.undo()
    talk_bank.reload()


def test_everything_about_one_topic_or_story_stays_in_one_test_set():
    for kind, about in (("skills", lambda r: r["concept"]), ("cases", lambda r: r["id"].rsplit("-", 1)[0])):
        seen = {}
        for record in factory.new_records(kind):
            assert seen.setdefault(about(record), scorer_test.set_of(kind, record)) == scorer_test.set_of(kind, record)
    assert not {r["id"] for _, r in scorer_test.test_questions("development")} & {r["id"] for _, r in scorer_test.test_questions("locked")}


def test_the_locked_answers_come_only_from_group_four_and_share_no_question():
    sets = {name: {row["question"] for row in scorer_test.saved_answers(name)} for name in scorer_test.SETS}
    assert {row["group"] for row in scorer_test.saved_answers("locked")} == {"fold4"}
    assert not sets["locked"] & (sets["development"] | sets["choice"]) and not sets["development"] & sets["choice"]


@pytest.mark.parametrize("scores, fine", [
    ({"wrong": 1.2, "half": 2.6, "short": 4.0, "excellent": 4.8}, True),
    ({"wrong": 3.0, "half": 2.6, "short": 4.0, "excellent": 4.8}, False),
    ({"wrong": 1.2, "half": 2.6, "short": 2.9, "excellent": 4.8}, False),
    ({"wrong": 1.2, "half": None, "short": 4.0, "excellent": 4.8}, False),
    ({"right": 4.2, "wrong": 1.5, "jump": 1.2}, True),
    ({"right": 3.4, "wrong": 2.8, "jump": 1.2}, False),
])
def test_a_question_is_good_when_it_tells_the_answers_apart(scores, fine):
    assert (factory.problems(scores) == []) is fine


def _look(stage, score, *, proved=None, core=False, text="I group the errors by cause and check the biggest group first."):
    n = len(stage["points"])
    proved = n if proved is None else proved
    return scoring.Judgement.model_validate({
        "unclear": [], "points": [{"point": i + 1, "quote": "group the errors by cause", "proved": i < proved} for i in range(n)],
        "wrong": [{"quote": "check the biggest group first", "why": "That is not true.", "core": core}] if core else [],
        "items": [{"item": i, "asked": True, "quote": "group the errors by cause", "reason": "Fine.", "score": score} for i in range(1, 5)],
        "skills": [], "contradictions": []})


def _interview(answer="I group the errors by cause and check the biggest group first."):
    stage, _ = factory.stage_of("skills", factory.new_records("skills")[0])
    plan = judge.mini_plan(stage)
    record = [{"stageId": stage["id"], "lines": [{"buddy": stage["question"], "move": ""}, {"answerId": 1, "candidate": answer, "seconds": None}],
               "said": [], "hints": 0, "explanations": 0, "code": None}]
    return stage, plan, record


def _asker(*looks):
    left, calls = list(looks), []

    def ask(model, *_):
        if model is not scoring.Judgement:
            raise RuntimeError("no text")
        calls.append(1)
        return left.pop(0) if len(left) > 1 else left[0]

    return ask, calls


def test_a_short_answer_that_proves_everything_is_right_and_complete():
    stage, plan, record = _interview()
    ask, _ = _asker(_look(stage, 3))
    question = scoring.score(plan, record, ask)["questions"][0]
    assert question["score"] >= 3.8
    ask, _ = _asker(_look(stage, 3, proved=1))
    assert scoring.score(plan, record, ask)["questions"][0]["score"] == 3


def test_a_doubtful_score_gets_a_second_look_and_a_third_when_they_differ():
    stage, plan, record = _interview()
    ask, calls = _asker(_look(stage, 2), _look(stage, 2))
    assert scoring.score(plan, record, ask, second_look=True)["questions"][0]["score"] == 2 and len(calls) == 2
    ask, calls = _asker(_look(stage, 2), _look(stage, 5), _look(stage, 5))
    report = scoring.score(plan, record, ask, second_look=True)
    assert report["questions"][0]["score"] == 5 and len(calls) == 3
    assert report["indicators"]["agreement"]["level"] == "red"
    # A saved report gives the same result again, without the model.
    again = scoring.score(plan, record, _asker(_look(stage, 1))[0], judged=json.loads(json.dumps(report["judged"])), second_look=True)
    assert again["questions"][0]["score"] == 5


def test_a_wrong_main_idea_is_only_told_when_both_looks_see_it():
    stage, plan, record = _interview()
    ask, _ = _asker(_look(stage, 2, proved=1, core=True), _look(stage, 2, proved=1))
    assert scoring.score(plan, record, ask, second_look=True)["questions"][0]["wrong"] == []
    ask, _ = _asker(_look(stage, 2, proved=1, core=True), _look(stage, 2, proved=1, core=True))
    assert scoring.score(plan, record, ask, second_look=True)["questions"][0]["wrong"]


def test_other_answers_are_looked_at_again_only_for_the_sign():
    stage, plan, record = _interview()
    ask, calls = _asker(_look(stage, 5), _look(stage, 1, proved=0))
    report = scoring.score(plan, record, ask, second_look=True)
    assert len(calls) == 2 and report["questions"][0]["score"] == 5 and report["indicators"]["agreement"]["level"] == "red"
    ask, calls = _asker(_look(stage, 5))
    scoring.score(plan, record, ask)
    assert len(calls) == 1


def test_labels_decide_what_an_interview_may_use(bank):
    record = factory.new_records("skills")[0]
    (bank / "labels.json").unlink(missing_ok=True)
    talk_bank.reload()
    assert record["id"] not in {r["id"] for r in talk_bank._bank("skills")}
    talk_bank.set_label(record["id"], "live")
    assert record["id"] in {r["id"] for r in talk_bank._bank("skills")}
    first = talk_bank._read(bank / "skills.json")[0]["id"]
    talk_bank.set_label(first, "retired", "too vague")
    assert first not in {r["id"] for r in talk_bank._bank("skills")}
    factory.write_labels()
    assert talk_bank.labels()[record["id"]]["label"] == "live" and talk_bank.labels()[first]["label"] == "retired"


def test_forty_answers_for_two_people_who_do_not_see_each_other():
    answers = ratings.items()
    assert len(answers) == 40 and len({a["record"] for a in answers}) == 40
    shown = ratings.sheet("Ana")
    assert shown["result"] is None and all(item["score"] is None for item in shown["items"])
    assert not {"test", "record", "kind"} & set(shown["items"][0])
    for name, score in (("Ana", 3.0), ("Ben", 4.0)):
        for item in answers:
            ratings.save(item["id"], name, score, "")
    assert all(item["score"] == 3.0 for item in ratings.sheet("Ana")["items"])
    assert ratings.sheet("Ana")["result"]["people"]["distance"] == 1.0


def test_the_admin_page(bank):
    from buddy.api import questions as api

    listed = json.loads(api.get_list(q="", area="rag", user={}).body)
    items = (listed.get("data") or listed)["items"]
    assert items and all(item["question"] and item["points"] for item in items)
    user = {"id": 1, "userId": 1}
    api.review(items[0]["id"], api.ReviewBody(verdict="would_not_ask", note="unclear"), user)
    assert talk_bank.labels()[items[0]["id"]]["label"] == "retired"
    api.report(f"skill:{items[1]['id']}", api.ReportBody(note="strange"), user)
    assert api._said(("report",))[f"skill:{items[1]['id']}"][0]["note"] == "strange"
    with pytest.raises(NotFoundError):
        api.review("nothing", api.ReviewBody(verdict="would_ask"), user)
