"""After the interview: signs, four answers, replay, stronger answer, retry, unseen question, corrected transcript. The model is a fake."""
from __future__ import annotations

import json
import time
import sys
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from buddy import db
from buddy.api import coach_review
from buddy.main import app
from buddy.models.buddy import BuddyInterviewSession, BuddyInterviewTurn
from buddy.services.buddy import coach, transcript_check
from buddy.services.buddy.blueprint import report as reports, scoring, sessions, talk_bank
from buddy.services.buddy.coach import review, skills
from buddy.timeutil import utc_now
from tests.test_blueprint_interview import turn, world  # noqa: F401 - `world` is a fixture
from tests.test_blueprint_scoring import KAFKA, OWN, blueprint, judgement, stage, talk

if not any("/coach/interviews/" in getattr(route, "path", "") for route in app.routes):
    # main.py does this too, once the lead has added it. First, because the last route of the app catches every other address.
    count = len(app.router.routes)
    app.include_router(coach_review.router)
    app.router.routes[:] = [*app.router.routes[count:], *app.router.routes[:count]]

CACHE = "I keep each value for five minutes and then I load it again from the database."
SAVE = "When somebody saves a change I delete the old entry right away."
STEPS = stage(1, "skills", "Caching", points=("Entries expire after a set time", "A write clears the entry"), question="How does your cache stay fresh?")
STEPS = {**STEPS, "payload": {"concept": "caching", "family": "explain", "reason": "You missed this on 24 December."}}
STEPS["points"][0]["probe"], STEPS["points"][1]["probe"] = "What happens to old data?", "And when somebody saves a change?"
OTHER = {**stage(2, "skills", "Kafka", question="When is Kafka wrong?"), "payload": {}}


def judged(quote, score=4, proved=(1, 2), **more):
    marks = judgement(quote, score, items=4, points=2, **more).model_dump()
    for mark in marks["points"]:
        mark.update(proved=mark["point"] in proved, quote=quote if mark["point"] in proved else "")
    return marks


TEXT = {"strengths": [], "improvements": [], "fixes": [], "nextStep": "Practise trade-offs."}


class Store:
    """coach/store.py as the contract describes it."""

    def __init__(self):
        self.rows, self.recorded, self.on, self.seen = {}, [], True, set()

    def focus_for(self, *_):
        return []

    def memory_on(self, user_id):
        return self.on

    def seen_refs(self, user_id):
        return self.seen

    def add_event(self, user_id, *, key, **fields):
        new = key not in self.rows
        self.rows.setdefault(key, {"id": key, "at": utc_now(), **fields})
        return new

    def record_interview(self, session_id, happened=None):
        self.recorded.append(session_id)
        return 1


@pytest.fixture
def done(world):  # noqa: F811
    """A finished interview with two questions; the first answer proves one of two points."""
    store = Store()
    world.monkeypatch.setattr(coach, "store", store, raising=False)

    def finish(**setup):
        plan = blueprint(("skills", 26), stages=[STEPS, OTHER], musts=["Caching"])
        plan["setup"] |= setup
        room = world.start(plan)
        room.say(CACHE, turn("follow_up", "And when somebody saves a change, what happens then?", [1], 2))
        room.say(SAVE, turn("next", "Okay.", [1, 2]))
        room.say(KAFKA, turn("next", "Okay.", [1, 2]))
        with db.db_session() as s:
            row = s.get(BuddyInterviewSession, room.sid)
            row.mock_setup = {**row.mock_setup, "setup": {**row.mock_setup["setup"], **setup}}
        world.replies[:] = [judged("I keep each value for five minutes", 3, proved=(1,)), judged("the nightly batch lost data"), TEXT]
        with db.db_session() as s:
            row = s.get(BuddyInterviewSession, room.sid)
        sessions.generate_feedback(row)
        store.recorded.clear()  # the normal end of an interview; the tests look at what comes after
        world.calls.clear(), world.replies.clear()
        base = f"/api/buddy/coach/interviews/{room.sid}"

        def post(path, body, *model):
            world.replies[:] = list(model)
            return world.client.post(f"{base}/{path}", json=body, headers=world.me)

        def report():
            with db.db_session() as s:
                return s.scalar(select(BuddyInterviewSession.mock_feedback).where(BuddyInterviewSession.id == room.sid))

        def save(value):
            with db.db_session() as s:
                s.get(BuddyInterviewSession, room.sid).mock_feedback = value

        return SimpleNamespace(sid=room.sid, post=post, report=report, save=save, store=store, world=world, ok=world.ok,
                               replay=lambda: world.ok(world.client.get(f"{base}/replay", headers=world.me)))

    return finish


FIRST, SECOND = STEPS["group"], OTHER["group"]


# ── the report ───────────────────────────────────────────────────────────────
def test_the_report_has_four_answers_and_three_signs(done):
    report = done().report()
    know, think, learn, new = report["answers"]
    assert [a["key"] for a in report["answers"]] == ["know", "think", "learn", "new"]
    assert (know["items"][0]["label"], know["items"][0]["quote"]) == ("Queues", "the nightly batch lost data")
    assert learn["items"][0]["text"] == "A write clears the entry" and learn["items"][0]["questionId"] == FIRST
    assert think["items"] == [] and "Not tested yet" in new["text"]
    assert {name: sign["level"] for name, sign in report["indicators"].items()} == {"coverage": "red", "transcript": "green", "agreement": "grey"}
    row = report["questions"][0]
    assert (row["id"], row["concept"], row["family"], row["reason"]) == (FIRST, "caching", "explain", "You missed this on 24 December.")
    assert row["right"][0]["quote"] == "I keep each value for five minutes" and row["missing"] == ["A write clears the entry"]
    json.dumps(report)


def test_wrong_claims_are_what_you_only_think_you_know():
    bp, record, replies = talk(score=4)
    wrong = [{"quote": "the nightly batch lost data", "why": "A restart does not lose data on disk.", "core": True}]
    first, second = replies.values()
    first.wrong = scoring.Judgement(**{**first.model_dump(), "wrong": wrong}).wrong
    report = scoring.score(bp, record, lambda model, kind, system, user, size: reports.ReportText(**TEXT) if model is reports.ReportText
                           else first if "Tell me about the order events" in user.split("Conversation:")[0] else second)
    assert report["questions"][0]["wrong"][0]["core"] and report["answers"][1]["items"][0]["text"].startswith("A restart")


def rows_for(count, *, unclear=(), musts=(), minutes=45, state="answered"):
    stages = [stage(n, "skills", f"Skill {n}") for n in range(1, count + 1)]
    bp = blueprint(("skills", 40), stages=stages, minutes=minutes, musts=musts)
    asked = [{"group": s["group"], "section": "skills", "state": state, "stages": [s], "repeats": None, "scoredAnswers": [n], "unclear": [n] if n in unclear else [],
              "answers": [{"answerId": n}], "score": 3.5, "question": s["question"],
              "items": [{"label": i, "score": 3.5} for i in ("Knowledge", "Real use", "Trade-offs", "Communication")]} for n, s in enumerate(stages, 1)]
    return bp, asked


@pytest.mark.parametrize("asked_of_ten,minutes,open_must,level", [
    (10, 45, False, "green"), (8, 45, False, "green"), (7, 45, False, "red"), (7, 30, False, "yellow"), (6, 30, False, "yellow"),
    (5, 30, False, "red"), (10, 45, True, "red"), (8, 30, False, "green")])
def test_the_coverage_sign(asked_of_ten, minutes, open_must, level):
    bp, asked = rows_for(10, minutes=minutes)
    musts = [{"skill": "Kafka", "mustHave": True, "status": "not_assessed" if open_must else "partial"}]
    sign = reports.coverage_sign(bp, asked[:asked_of_ten], musts)
    assert sign["level"] == level and bool(sign["offer"]) == (level == "red")


def test_coverage_counts_only_main_points_and_never_divides_by_nothing():
    bp, asked = rows_for(2, minutes=30)
    bp["stages"][1]["points"] = [{"point": "a", "core": True}, {"point": "b", "core": False}, {"point": "c", "core": False}]
    assert reports.coverage_sign(bp, asked[:1], [])["value"] == 66
    assert reports.coverage_sign({**bp, "stages": []}, [], [])["level"] == "grey"


@pytest.mark.parametrize("bad,level", [(0, "green"), (1, "green"), (2, "yellow"), (3, "yellow"), (4, "red")])
def test_the_transcript_sign(bad, level):
    _, asked = rows_for(20, unclear=range(1, bad + 1))
    sign = reports.transcript_sign(asked)
    assert sign["level"] == level and sign["provisional"] == (level == "red")
    if level == "red":
        assert sign["check"] == [1, 2, 3] and sign["offer"] == "Please check these three sentences first."
    assert reports.transcript_sign(asked, doubtful=[20])["value"] == 100 * (19 - bad) // 20
    assert reports.transcript_sign([])["level"] == "grey"


@pytest.mark.parametrize("second,performance,level", [
    (3.5, 4.0, "green"), (3.2, 4.0, "green"), (3.0, 4.0, "yellow"), (2.9, 4.0, "yellow"), (2.8, 4.0, "red"), (3.3, 3.5, "red"), (3.8, 3.49, "red")])
def test_the_agreement_sign(second, performance, level):
    bp, asked = rows_for(2)
    sections = [{"section": "skills", "minutes": 40, "items": [{"label": i, "asked": True} for i in ("Knowledge", "Real use", "Trade-offs", "Communication")]}]
    sign = reports.agreement_sign(bp, asked, sections, {"performance": performance}, {asked[0]["group"]: [3.5, second], asked[1]["group"]: [3.5]})
    assert sign["level"] == level
    if level == "red":
        low, high = sign["range"]
        assert low < high and f"{low:g} to {high:g}" in sign["offer"] and sign["questionId"] == asked[0]["group"]
    assert reports.agreement_sign(bp, asked, sections, {"performance": None}, None)["level"] == "grey"


# ── replay ───────────────────────────────────────────────────────────────────
def test_replay_shows_what_was_said_and_why_buddy_asked(done):
    room = done()
    with db.db_session() as s:
        first, second, _ = s.scalars(select(BuddyInterviewTurn).where(
            BuddyInterviewTurn.session_id == room.sid, BuddyInterviewTurn.role == "candidate").order_by(BuddyInterviewTurn.sequence_num)).all()
        number, path = first.sequence_num, f"{room.sid}/one.webm"
        first.audio_gcs_path, second.audio_gcs_path = path, f"{room.sid}/deleted.webm"
    media = review.Container.get(review.MediaService)
    media.upload_buffer(path, b"sound", "audio/webm")
    view = room.replay()
    question = view["questions"][0]
    assert [line["who"] for line in question["lines"]] == ["buddy", "you", "buddy", "you"]
    mine = question["lines"][1]
    assert mine["answerId"] == number and mine["text"] == CACHE and mine["audio"].startswith("/api/buddy/media/")
    assert question["lines"][3]["audio"] is None and question["lines"][0]["why"] == ""
    follow_up = question["lines"][2]
    assert follow_up["move"] == "follow_up" and follow_up["point"] == "A write clears the entry" and "missing" in follow_up["why"]
    assert question["reason"] == "You missed this on 24 December." and question["score"] == 3 and question["can"]["transfer"]
    assert not room.world.calls


def test_a_second_listen_marks_the_words_to_check(done):
    room = done()
    with db.db_session() as s:
        ids = s.scalars(select(BuddyInterviewTurn.id).where(BuddyInterviewTurn.session_id == room.sid, BuddyInterviewTurn.role == "candidate")
                        .order_by(BuddyInterviewTurn.sequence_num)).all()
    room.world.monkeypatch.setattr(transcript_check, "_stored", lambda _: {"answers": [{"turnId": ids[0], "differences": [{"wrote": "five", "heard": "nine"}]}]})
    view = room.replay()
    line = view["questions"][0]["lines"][1]
    assert line["heard"] == [{"wrote": "five", "heard": "nine"}] and view["indicators"]["transcript"]["check"] == [line["answerId"]]
    assert view["indicators"]["transcript"]["provisional"]


def test_an_old_report_still_opens(done):
    room = done()
    old = {key: value for key, value in room.report().items() if key not in ("answers", "indicators", "questions", "mode")}
    room.save(old)
    view = room.replay()
    assert view["questions"][0]["score"] == 3 and view["questions"][0]["missing"] == ["A write clears the entry"]
    assert view["indicators"]["transcript"]["level"] == "green"
    room.save({key: value for key, value in old.items() if key != "judged"})  # older still
    view = room.replay()
    assert view["questions"][0]["score"] is None and view["questions"][0]["lines"][1]["text"] == CACHE
    answer = view["questions"][0]["lines"][1]["answerId"]
    assert room.post("correct", {"answerId": answer, "text": CACHE.replace("five", "nine")}).status_code == 422


def test_an_extra_round_is_part_of_the_same_replay(done):
    room = done()
    world = room.world
    late = {**stage(9, "skills", "Kafka", question="What would you change now?"), "group": "extra-1"}
    extra = world.start(blueprint(("skills", 5), stages=[late], minutes=5))
    answer = "I would add a dead letter topic, because one broken event stopped the whole consumer for an hour."
    extra.say(answer, turn("next", "Okay.", [1, 2]))
    with db.db_session() as s:
        row = s.get(BuddyInterviewSession, extra.sid)
        row.mock_setup = {**row.mock_setup, "setup": {**row.mock_setup["setup"], "extraRoundOf": room.sid}}
    world.replies[:] = [judged("one broken event stopped the whole consumer"), TEXT]
    with db.db_session() as s:
        row = s.get(BuddyInterviewSession, extra.sid)
    sessions.generate_feedback(row)
    view = room.replay()
    for _ in range(40):     # the recording is saved in the background, after the reply
        if view["questions"][2]["lines"][1]["audio"]:
            break
        time.sleep(0.05)
        view = room.replay()
    assert [q["id"] for q in view["questions"]] == [FIRST, SECOND, "extra-1"]
    line = view["questions"][2]["lines"][1]
    assert line["text"] == answer and line["audio"] and line["answerId"] not in [x.get("answerId") for x in view["questions"][0]["lines"]]
    base = f"/api/buddy/coach/interviews/{extra.sid}"  # opened from the extra round, it is the same report
    assert world.ok(world.client.get(f"{base}/replay", headers=world.me))["sessionId"] == room.sid
    room.ok(room.post("correct", {"answerId": line["answerId"], "text": answer.replace("dead letter", "dead-letter error")},
                      judged("one broken event stopped the whole consumer", 5), TEXT))
    with db.db_session() as s:
        assert s.get(BuddyInterviewSession, extra.sid).mock_feedback == room.report()


def test_only_the_owner_and_only_a_finished_report(done):
    from buddy.api.auth import generate_token

    room = done()
    other = {"Authorization": f"Bearer {generate_token(602)}"}
    url = f"/api/buddy/coach/interviews/{room.sid}/replay"
    assert room.world.client.get(url, headers=other).status_code == 404
    room.save(None)
    assert room.world.client.get(url, headers=room.world.me).status_code == 422


# ── a stronger answer ────────────────────────────────────────────────────────
@pytest.mark.parametrize("better", [
    "I keep each value for five minutes. At Netflix I used Redis for it.",
    "I keep each value for five minutes, and it made the site twice as fast.",
    "I led a team at Google. We won an award from the board.",
    "I persuaded the finance director and we shipped worldwide.",
    "", "   ", "Then I asked Priya to check everything."])
def test_awkward_suggestions_never_reach_the_person(done, better):
    room = done()
    out = room.ok(room.post("stronger", {"questionId": FIRST}, {"better": better}))
    assert out["kind"] == "outline" and "[say" in out["text"] and "I keep each value for five minutes" in out["text"]
    assert not any(word in out["text"] for word in ("Netflix", "Redis", "twice", "Google", "award", "Priya", "finance"))


def test_a_stronger_answer_keeps_their_facts_and_leaves_gaps_for_numbers(done):
    room = done()
    better = "I keep each value for five minutes. When somebody saves a change, I delete the entry. That cut the load by 80%."
    out = room.ok(room.post("stronger", {"questionId": FIRST}, {"better": better}))
    assert out["kind"] == "answer" and "five minutes" in out["text"] and "80" not in out["text"]
    calls = len(room.world.calls)
    assert room.ok(room.post("stronger", {"questionId": FIRST})) == out and len(room.world.calls) == calls  # the second click costs nothing
    assert room.replay()["questions"][0]["stronger"] == out


def test_numbers_in_the_rubric_are_no_facts_of_the_person():
    text = review.only_theirs("I cut errors by 40%.", "I cut errors by a lot.", "How did it go?", "Cut errors by 40%")
    assert "40" not in text
    told = "I wrote the consumer myself. The customer renewed and everybody praised the launch. Next time I would test it earlier."
    assert review.only_theirs(told, OWN, "Tell me about it.", "", story=True) == f"I wrote the consumer myself. {review.SAY_WHAT} Next time I would test it earlier."
    assert review.only_theirs("I would let entries expire.", "I keep values in memory.", "How?", "Entries expire") == "I would let entries expire."


STORY = {"section": "behaviour", "question": "Tell me about a hard week.", "skill": "Pressure", "right": [], "wrong": [], "missing": ["The result"]}


def _written(better, *not_said, own="I wrote the consumer myself in one night. The batch lost data."):
    replies = [review.Stronger(better=better), review.NotSaid(not_said=list(not_said))]
    calls = []

    def ask(model, *_):
        calls.append(model)
        return replies[len(calls) - 1]

    mine = ["I wrote the consumer myself in one night."]
    return review.better_answer(STORY, mine, own, STORY["question"], ask), calls


def test_a_story_is_read_again_and_loses_what_was_never_said():
    told = "I wrote the consumer myself. It took one night. Now I always write the consumer in one night."
    assert _written(told, 3)[0] == {"kind": "answer", "text": "I wrote the consumer myself. It took one night."}
    assert _written(told, 9, 0)[0]["text"] == told                       # a number that is no sentence changes nothing
    assert _written(told, 2, 3)[0]["kind"] == "outline"                  # too much was made up


def test_a_story_does_not_borrow_from_another_story():
    out, _ = _written("I wrote the consumer myself. It took me one night. The batch had lost data.")
    assert "batch" not in out["text"] and review.SAY_WHAT in out["text"]


def test_an_answer_about_knowledge_is_not_read_twice():
    row, calls = {**STORY, "section": "skills"}, []
    ask = lambda model, *_: calls.append(model) or review.Stronger(better="I would let entries expire.")  # noqa: E731
    assert review.better_answer(row, ["I keep values in memory."], "I keep values in memory.", "How?", ask)["kind"] == "answer"
    assert calls == [review.Stronger]


def test_without_a_model_the_outline_still_helps(done):
    room = done()
    out = room.ok(room.post("stronger", {"questionId": FIRST}, RuntimeError("gone")))
    assert out["kind"] == "outline" and "after" not in room.report()


# ── the same question again ──────────────────────────────────────────────────
AGAIN = "I keep each value for five minutes, and when somebody saves a change I delete that entry at once."


def test_a_retry_shows_what_changed_and_never_changes_a_state(done):
    room = done()
    before = room.report()
    out = room.ok(room.post("retry", {"questionId": FIRST, "answer": AGAIN}, judged("when somebody saves a change I delete that entry", 5)))
    assert out["score"] == 5 and out["changes"]["scoreBefore"] == 3 and out["changes"]["nowSaid"] == ["A write clears the entry"]
    [event] = room.store.rows.values()
    assert (event["kind"], event["transfer"], event["concept"]) == ("retry", False, "caching")
    assert skills.states([event], utc_now())["caching"]["state"] == "new" and skills.result_of(event) is None
    after = room.report()
    assert {k: v for k, v in after.items() if k != "after"} == before
    room.ok(room.post("retry", {"questionId": FIRST, "answer": AGAIN}))  # a double click
    assert len(room.store.rows) == 1 and len(room.replay()["questions"][0]["retries"]) == 1


def test_a_failed_model_call_changes_nothing(done):
    room = done()
    before = room.report()
    for path, body in (("retry", {"questionId": FIRST, "answer": AGAIN}), ("correct", {"answerId": 2, "text": CACHE.replace("five", "nine")})):
        response = room.post(path, body, RuntimeError("gone"), RuntimeError("gone"), TEXT)
        assert response.status_code == 503 and "report is safe" in response.text
    assert room.report() == before and not room.store.rows and not room.store.recorded
    assert room.post("retry", {"questionId": FIRST, "answer": " ... "}).status_code == 400
    assert room.post("retry", {"questionId": "nothing", "answer": AGAIN}).status_code == 404


def test_nobody_is_slowed_down_while_talking_to_buddy(done):
    room = done()
    room.world.monkeypatch.setattr(transcript_check, "_somebody_is_being_interviewed", lambda: True)
    response = room.post("retry", {"questionId": FIRST, "answer": AGAIN})
    assert response.status_code == 503 and "talking to Buddy" in response.text and not room.world.calls


# ── an unseen question ───────────────────────────────────────────────────────
def bank(*names, difficulty="medium"):
    return [{"id": name, "concept": "caching", "family": "fix", "difficulty": difficulty, "skill": "Caching", "role": "", "roles": [], "notes": "",
             "question": f"Prices are old, case {name}. Where do you look?", "examples": {"weak": "", "good": "", "excellent": "Secret answer."},
             "points": [{"point": "Looks at the age of the entry", "probe": "How old?", "core": True}, {"point": "Clears it on a write", "probe": "And then?", "core": False}]}
            for name in names]


@pytest.fixture
def two_left(monkeypatch):
    records = bank("one", "two", "heard")
    monkeypatch.setattr(talk_bank, "_bank", lambda name: records if name == "skills" else [])
    monkeypatch.setattr(talk_bank, "every_record", lambda name: records if name == "skills" else [])


def test_an_unseen_question_counts_once(done, two_left):
    room = done()
    room.store.seen = {"skill:heard"}
    given = room.ok(room.post("transfer", {"questionId": FIRST}))
    assert given["ref"] in ("skill:one", "skill:two") and "Secret" not in json.dumps(given) and "age of the entry" not in json.dumps(given)
    assert room.ok(room.post("transfer", {"questionId": FIRST})) == given  # a double click uses up no second question
    assert "age of the entry" not in json.dumps(room.report()["after"])
    answer = {"ref": given["ref"], "answer": "First I look at the age of the entry, then I clear it after a write."}
    assert room.post("transfer/answer", answer, RuntimeError("gone")).status_code == 503
    out = room.ok(room.post("transfer/answer", answer, judged("I look at the age of the entry")))
    assert out["result"]["score"] == 4 and out["counted"] is True
    [event] = room.store.rows.values()
    assert (event["kind"], event["transfer"], event["question"], event["hints"], event["family"]) == ("answer", True, given["ref"], 0, "fix")
    assert room.ok(room.post("transfer/answer", {**answer, "answer": "Something better now."})) == out and len(room.store.rows) == 1
    second = room.ok(room.post("transfer", {"questionId": FIRST}))
    assert {given["ref"], second["ref"]} == {"skill:one", "skill:two"}
    room.ok(room.post("transfer/answer", {**answer, "ref": second["ref"]}, judged("I look at the age of the entry")))
    nothing = room.post("transfer", {"questionId": FIRST})
    assert nothing.status_code == 422 and "seen every question" in nothing.text
    assert room.post("transfer/answer", {**answer, "ref": "skill:heard"}).status_code == 404


def test_without_memory_nothing_is_counted(done, two_left):
    room = done()
    room.store.on = False
    given = room.ok(room.post("transfer", {"questionId": FIRST}))
    out = room.ok(room.post("transfer/answer", {"ref": given["ref"], "answer": "I look at the age of the entry first."}, judged("I look at the age of the entry")))
    assert out["counted"] is False and not room.store.rows


# ── wrongly heard words ──────────────────────────────────────────────────────
def answer_of(room, index=0):
    return [line for line in room.replay()["questions"][0]["lines"] if line["who"] == "you"][index]


@pytest.mark.parametrize("mode", ["coach", "real"])
def test_a_correction_scores_one_question_again_and_keeps_both_versions(done, mode):
    room = done(interviewMode=mode)
    old, line = room.report(), answer_of(room, 1)
    text = SAVE.replace("delete", "evict")
    out = room.ok(room.post("correct", {"answerId": line["answerId"], "text": text}, judged("I evict the old entry right away", 5), TEXT))
    assert [call.callType for call in room.world.calls] == ["m5_blueprint", "m5_blueprint_report"]  # the other question is not judged again
    assert (out["scoreBefore"], out["scoreAfter"]) == (3, 5) and out["first"]["performance"] == old["result"]["performance"]
    with db.db_session() as s:
        stored = s.scalar(select(BuddyInterviewTurn.content_text).where(BuddyInterviewTurn.session_id == room.sid, BuddyInterviewTurn.sequence_num == line["answerId"]))
    assert stored == SAVE
    view = room.replay()
    assert answer_of(room, 1)["text"] == text and answer_of(room, 1)["original"] == SAVE
    assert view["mode"] == mode and view["first"]["performance"] == old["result"]["performance"] and view["questions"][0]["firstScore"] == 3
    assert room.report()["judged"][SECOND] == old["judged"][SECOND]
    assert room.store.recorded == [room.sid]  # the store replaces the old event
    room.world.calls.clear()
    assert room.ok(room.post("correct", {"answerId": line["answerId"], "text": text})) == out and not room.world.calls
    assert room.store.recorded == [room.sid]


def test_with_the_real_memory(done, two_left):
    """Events of the real store: a correction replaces one, a retry changes no state, an unseen question counts as transfer."""
    from buddy.services.buddy.coach.store import events, record_interview, states

    room = done()
    room.world.monkeypatch.setattr(coach, "store", sys.modules["buddy.services.buddy.coach.store"])
    record_interview(room.sid)
    first = {e["concept"]: e for e in events(601)}
    assert first["caching"]["score"] == 3 and len(first) == 2
    number = answer_of(room, 1)["answerId"]
    room.ok(room.post("correct", {"answerId": number, "text": SAVE.replace("delete", "evict")}, judged("I evict the old entry right away", 5), TEXT))
    [now] = [e for e in events(601) if e["concept"] == "caching"]
    assert now["score"] == 5 and now["replaces"] == first["caching"]["id"] and "evict" in now["quote"] and len(events(601)) == 2
    before = states(601, "software_developer", "mid")["caching"]
    room.ok(room.post("retry", {"questionId": FIRST, "answer": AGAIN}, judged("when somebody saves a change I delete that entry", 1)))
    after = states(601, "software_developer", "mid")["caching"]
    assert [after[k] for k in ("state", "families", "questions", "latest", "missesInRow")] == [before[k] for k in ("state", "families", "questions", "latest", "missesInRow")]
    given = room.ok(room.post("transfer", {"questionId": FIRST}))
    out = room.ok(room.post("transfer/answer", {"ref": given["ref"], "answer": "I look at the age of the entry first."}, judged("I look at the age of the entry")))
    assert out["counted"] and [e["transfer"] for e in events(601) if e["question"] == given["ref"]] == [True]


def test_a_second_correction_keeps_the_first_words_and_the_first_score(done):
    room = done()
    room.ok(room.post("stronger", {"questionId": FIRST}, {"better": "I keep each value for five minutes."}))
    number = answer_of(room, 1)["answerId"]
    room.ok(room.post("correct", {"answerId": number, "text": SAVE.replace("delete", "evict")}, judged("I evict the old entry right away", 5), TEXT))
    assert room.replay()["questions"][0]["stronger"] is None  # it was made from the wrong words
    out = room.ok(room.post("correct", {"answerId": number, "text": SAVE.replace("delete", "remove")}, judged("I remove the old entry right away", 4), TEXT))
    assert (out["scoreBefore"], out["scoreAfter"]) == (3, 4)
    [entry] = room.report()["corrections"]
    assert entry["before"] == SAVE and "remove" in entry["after"]


def test_a_better_answer_is_no_correction(done):
    room = done()
    before = room.report()
    better = "I use versioned keys with a short lifetime, publish an event on every write, and measure how many readers still get stale values."
    response = room.post("correct", {"answerId": answer_of(room)["answerId"], "text": better})
    assert response.status_code == 400 and "Try again" in response.text and room.report() == before and not room.world.calls


def test_corrections_survive_an_extra_round():
    bp, record, _ = talk()
    before = {"corrections": [{"answerId": 1, "after": "New words."}], "first": {"label": "Borderline"}}
    lines = reports.with_corrections(record, before)[0]["lines"]
    assert [line.get("candidate") for line in lines] == [None, "New words.", OWN]
    assert record[0]["lines"][1]["candidate"] == KAFKA
    assert reports.keep_from(before, {"kind": "blueprint"}) == {"kind": "blueprint", **before}
    assert reports.keep_from(None, {"a": 1}) == {"a": 1}


def test_two_clicks_at_the_same_moment_are_one(done):
    room = done()
    start, out = threading.Barrier(2), []
    room.world.replies[:] = [judged("when somebody saves a change I delete that entry", 5)]

    def click():
        start.wait(5)
        out.append(review.retry(room.sid, 601, FIRST, AGAIN))

    threads = [threading.Thread(target=click) for _ in range(2)]
    [thread.start() for thread in threads], [thread.join(30) for thread in threads]
    assert len(out) == 2 and out[0] == out[1] and len(room.world.calls) == 1 and len(room.store.rows) == 1
