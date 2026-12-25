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


def test_a_stricter_scale_can_still_rank_the_same():
    assert scorer_test.same_ranking([(1, 1), (2, 3), (3, 4), (4, 5)]) == pytest.approx(1)
    assert scorer_test.same_ranking([(4, 1), (3, 2), (2, 3), (1, 4)]) == pytest.approx(-1)
    assert not {r["qid"] for r in scorer_test.saved_answers("locked", 60)} & {r["qid"] for r in scorer_test.saved_answers("locked")}


def test_every_main_point_proved_is_at_least_a_three():
    points = [{"core": True}, {"core": True}, {"core": False}]
    prove = lambda *marks: [{**p, "proved": m} for p, m in zip(points, marks)]  # noqa: E731
    assert scoring.least_score("skills", prove(True, True, False), []) == 3
    assert scoring.least_score("skills", prove(True, True, True), []) == 4
    assert scoring.least_score("skills", prove(True, False, True), []) == 1
    assert scoring.least_score("skills", prove(True, True, True), [{"core": True}]) == 1, "a wrong main idea is never lifted"
    assert scoring.least_score("coding", prove(True, True, True), []) == 1
    assert [scoring._raised("knowledge", x, 4) for x in (None, 1, 2, 3, 5)] == [None, 1, 3, 4, 5]
    assert scoring._raised("communication", 2, 4) == 2


def test_a_good_answer_may_be_as_close_to_a_half_one_as_two_readings_are():
    fine = {"wrong": 1.0, "half": 3.2, "good": 3.0, "excellent": 5.0}
    assert not factory.problems(fine)
    assert factory.problems({**fine, "half": 3.4}) and factory.problems({**fine, "excellent": 4.0, "good": 4.0})
    assert factory.problems({**fine, "wrong": 2.0, "half": 2.0})


def test_a_doubtful_score_gets_a_second_look_and_a_third_when_they_differ():
    stage, plan, record = _interview()
    ask, calls = _asker(_look(stage, 2), _look(stage, 2))
    assert scoring.score(plan, record, ask, second_look=True)["questions"][0]["score"] < 3 and len(calls) == 2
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


def test_the_critic_decides_part_of_the_label(monkeypatch):
    marks = {"key": "x|1", "oneTopic": 2, "level": 2, "real": 2, "exactPoints": 2, "falseStatements": []}
    assert factory.critic_problems(marks) == [] and factory.critic_problems(None)
    assert factory.critic_problems({**marks, "exactPoints": 1}) == ["the points are too general"]
    assert factory.critic_problems({**marks, "oneTopic": 0, "level": 0, "real": 1}) == ["the critic gave 15 of 20"]
    doubt = {**marks, "falseStatements": ["\"6 plus 6 is 13\""]}
    assert factory.critic_problems(doubt) == ["the critic doubts a statement"]
    monkeypatch.setattr(factory, "cleared", lambda: {"x|1": "The sum is right."})
    assert factory.critic_problems(doubt) == []


def test_every_cleared_doubt_has_a_reason():
    assert factory.cleared() and all(len(why) > 15 for why in factory.cleared().values())
