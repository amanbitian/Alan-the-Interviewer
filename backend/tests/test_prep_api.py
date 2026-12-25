"""The /prep routes: making a plan, ticking off tasks, missed days, changes, and the days after the interview."""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import db, main
from buddy.api import prep as prep_api
from buddy.api.auth import generate_token
from buddy.models.buddy import BuddyInterviewSession
from buddy.models.buddy.buddy_learner import BuddyPrepPlan
from buddy.services.buddy import feature_switches
from buddy.services.buddy.blueprint import rules
from buddy.services.buddy.coach import concepts, plan as planner, prep, profiles, store
from tests.test_coach_store import RESUME

START = datetime(2027, 1, 4, 9)          # a Monday
AIM = {"role": "ai_engineer", "level": "senior", "company": "anthropic", "minutesPerDay": 60, "interviewOn": "2027-02-03", "areas": {a: "some" for a in concepts.areas()}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'prep.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    clock = SimpleNamespace(now=START)
    monkeypatch.setattr(prep, "_now", lambda: clock.now)
    app = FastAPI(exception_handlers=main.app.exception_handlers)
    app.include_router(prep_api.router)
    client = TestClient(app)

    def call(method, path="", body=None, *, user=None, fails=None):
        response = client.request(method, "/api/buddy/prep" + path, json=body, headers={"Authorization": f"Bearer {generate_token(user or me)}"})
        if fails:
            assert response.status_code == fails, response.text
            return response.json()["message"]
        assert response.is_success, response.text
        return response.json()["data"]

    def interview(task="", *, days=0, performance=3.8, status="completed", took=30, **setup):
        """A finished interview, `days` after the clock, with its times in UTC like the real ones."""
        ended = (clock.now + timedelta(days=days)).astimezone(timezone.utc).replace(tzinfo=None)
        with db.db_session() as s:
            s.add(BuddyInterviewSession(
                user_id=me, profile_snapshot_id="none", submit_id=str(uuid.uuid4()), track_challenge_id=str(uuid.uuid4()), interview_type="mock_interview", status=status, started_at=ended - timedelta(minutes=took), completed_at=ended,
                mock_setup={"kind": "blueprint", "setup": {"role": "ai_engineer", "level": "senior", "difficulty": "medium", "durationMinutes": 45, "interviewMode": "real", "prepTask": task, **setup}},
                mock_feedback={"difficulty": "medium", "result": {"performance": performance, "verdict": "pass"}, "sections": [{"section": x, "score": performance} for x in ("coding", "design")]}))

    me = profiles.create("Asha")["userId"]
    yield SimpleNamespace(me=me, other=profiles.create("Ben")["userId"], call=call, clock=clock, interview=interview, monkeypatch=monkeypatch)
    engine.dispose()


def the_tasks(view, *kinds):
    return [(d, t) for d in view["plan"]["days"] for t in d["tasks"] if not kinds or t["kind"] in kinds]


def status(view, task_id):
    return next(t["status"] for _, t in the_tasks(view) if t["id"] == task_id)


def arrive(world, view, *kinds):
    """Goes to the day of the first task of this kind, with everything before it done, so nothing is moved."""
    day, task = next((d, t) for d, t in the_tasks(view, *kinds) if t["concept"] or t["kind"] == "checkpoint")
    with db.db_session() as s:
        row = s.scalar(select(BuddyPrepPlan).where(BuddyPrepPlan.status == "active"))
        days = copy.deepcopy(row.days)
        for t in (t for d in days if d["date"] < day["date"] for t in d["tasks"]):
            t["status"] = "done"
        row.days = days
    world.clock.now = datetime.fromisoformat(day["date"] + "T18:00")
    return task


def test_no_plan_yet(world):
    assert world.call("GET") is None
    assert "no plan" in world.call("POST", "/quick", fails=404)
    assert world.call("GET", "/ready")["assessment"] == "Too early to say"


def test_preview_saves_nothing_and_create_does(world):
    shown = world.call("POST", "/preview", {"aim": AIM})
    assert shown["plan"]["days"] and world.call("GET") is None
    made = world.call("POST", "", {"aim": AIM})
    assert [d["tasks"] for d in made["plan"]["days"]] == [d["tasks"] for d in shown["plan"]["days"]]
    assert set(made) == {"plan", "today", "progress"} and world.call("GET") == made
    assert made["today"]["date"] == "2027-01-04" and made["today"]["daysLeft"] == 30
    assert made["today"]["tasks"][0]["kind"] == "gaps"
    assert made["progress"]["done"] == 0 and made["progress"]["job"]
    assert world.call("GET", user=world.other) is None, "every profile has its own plan"


def test_one_active_plan(world):
    world.call("POST", "", {"aim": AIM})
    world.call("POST", "", {"aim": {**AIM, "minutesPerDay": 30}})
    with db.db_session() as s:
        assert sorted(s.scalars(select(BuddyPrepPlan.status))) == ["active", "replaced"]
    assert world.call("GET")["plan"]["aim"]["minutesPerDay"] == 30
    world.call("DELETE")
    assert world.call("GET") is None


@pytest.mark.parametrize("change", [{"interviewOn": "2026-12-01"}, {"interviewOn": "2027-01-04"}, {"role": "astronaut"}, {"role": "other"}, {"daysOff": [0, 1, 2, 3, 4, 5, 6]}])
def test_a_wrong_aim_gets_a_sentence(world, change):
    message = world.call("POST", "", {"aim": {**AIM, **change}}, fails=400)
    assert message[0].isupper() and message.endswith((".", "?"))
    assert world.call("GET") is None


def test_an_interview_ticks_off_its_task(world):
    first = world.call("POST", "", {"aim": AIM})["today"]["tasks"][0]
    world.interview(first["id"], took=33)
    view = world.call("GET")
    assert status(view, first["id"]) == "done" and view["progress"]["done"] == 1
    task = next(t for _, t in the_tasks(view) if t["id"] == first["id"])
    assert task["took"] == 33 and task["doneAt"].startswith("2027-01-04")


def test_an_unfinished_interview_does_not(world):
    first = world.call("POST", "", {"aim": AIM})["today"]["tasks"][0]
    world.interview(first["id"], status="abandoned")
    assert status(world.call("GET"), first["id"]) == "open"


@pytest.mark.parametrize("kind", ["lesson", "coding"])
def test_a_page_ticks_off_its_task(world, kind):
    task = arrive(world, world.call("POST", "", {"aim": {**AIM, "areas": {a: "new" for a in concepts.areas()}}}), kind)
    assert status(world.call("GET"), task["id"]) == "open"
    at = world.clock.now.astimezone(timezone.utc).replace(tzinfo=None)
    if kind == "lesson":
        page = concepts.lessons(task["concept"])[0]["page"]
        fields = {"kind": "lesson", "question": f"lesson:{page}", "explained": True}
    else:
        fields = {"kind": "practice", "question": "arrays-1", "family": "build", "level": "medium", "score": 4}
    other = next(c for c in concepts.all_concepts() if c != task["concept"] and not concepts.lessons(c))
    store.add_event(world.me, key="other", at=at, concept=other, **{**fields, "question": "other"})
    assert status(world.call("GET"), task["id"]) == "open", "another topic does not count"
    store.add_event(world.me, key="this", at=at, concept=task["concept"], **fields)
    assert status(world.call("GET"), task["id"]) == "done"


def test_done_by_hand_and_skip(world):
    today = world.call("POST", "", {"aim": AIM})["today"]["tasks"]
    view = world.call("POST", f"/task/{today[0]['id']}/done")
    assert status(view, today[0]["id"]) == "done" and view["why"] is not None
    if len(today) > 1:
        assert status(world.call("POST", f"/task/{today[1]['id']}/skip"), today[1]["id"]) == "missed"
    assert world.call("POST", "/task/0000-0-0/done", fails=400)


def test_missed_days_move_when_the_plan_is_opened(world):
    world.call("POST", "", {"aim": AIM})
    world.clock.now = START + timedelta(days=2)
    view = world.call("GET")
    assert view["plan"]["changes"] and view["plan"]["version"] > 1
    assert view["today"]["change"] == view["plan"]["changes"][-1]["why"] != ""
    assert all(d["minutes"] <= 60 for d in view["plan"]["days"]), "moved work is never piled up on one day"
    assert world.call("GET") == view, "opening it twice changes nothing"
    world.clock.now = START + timedelta(days=5)
    view = world.call("GET")
    assert view["today"]["question"] and {c["key"] for c in view["plan"]["choices"] or view["today"]["question"].get("choices", [])} >= {"more", "less"}
    assert world.call("POST", "/answer", {"choice": "less"})["why"]


def test_change_the_date_keeps_the_rest(world):
    world.call("POST", "", {"aim": AIM})
    view = world.call("POST", "/aim", {"aim": {"interviewOn": "2027-01-20"}})
    assert view["why"] and view["plan"]["aim"]["company"] == "anthropic" and view["plan"]["days"][-1]["date"] == "2027-01-19"
    view = world.call("POST", "/aim", {"aim": {"minutesPerDay": 120}})
    assert view["plan"]["aim"]["interviewOn"] == "2027-01-20" and view["plan"]["aim"]["minutesPerDay"] == 120
    view = world.call("POST", "/aim", {"aim": {"interviewOn": None}})
    assert view["plan"]["aim"]["interviewOn"] is None and view["progress"]["daysLeft"] is None


def test_a_smaller_aim(world):
    whole = world.call("POST", "/preview", {"aim": AIM})["plan"]
    small = world.call("POST", "", {"aim": {**AIM, "size": 6}})["plan"]
    assert small["aim"]["size"] == 6 and len(small["notEnoughTimeFor"]) > len(whole["notEnoughTimeFor"])
    world.call("POST", "/aim", {"aim": {"size": 2}}, fails=400)


def test_change_the_job(world):
    world.call("POST", "", {"aim": AIM})
    view = world.call("POST", "/aim", {"aim": {"role": "product_analyst", "level": "junior", "company": None}})
    assert view["plan"]["aim"]["role"] == "product_analyst" and view["plan"]["aim"]["company"] is None
    assert {m["concept"] for m in view["plan"]["mustHaves"]} <= set(planner.needs_of({**view["plan"]["aim"], "jdText": ""}))


def test_swap_and_quick(world):
    world.call("POST", "", {"aim": AIM})
    world.clock.now = START + timedelta(hours=1)
    view = world.call("GET")
    offers = ((t, world.call("POST", f"/task/{t['id']}/swap")) for _, t in the_tasks(view))
    task, offered = next((t, x) for t, x in offers if len(x["options"]) == 2)
    assert world.call("GET") == view, "looking at the options changes nothing"
    changed = world.call("POST", f"/task/{task['id']}/swap", {"option": offered["options"][0]["id"]})
    assert changed["why"] and changed["plan"]["days"] != view["plan"]["days"] and all(d["minutes"] <= 60 for d in changed["plan"]["days"])
    quick = world.call("POST", "/quick")
    assert sum(t["minutes"] for t in quick["today"]["tasks"] if t["status"] == "open") <= 10


def test_a_checkpoint_changes_the_plan(world):
    view = world.call("POST", "", {"aim": AIM})
    calls = []
    real = planner.update
    world.monkeypatch.setattr(planner, "update", lambda *a, **k: calls.append(k["again"]) or real(*a, **k))
    task = arrive(world, view, "checkpoint")
    world.interview(task["id"])
    view = world.call("GET")
    assert calls[0] is True and status(view, task["id"]) == "done"
    calls.clear()
    world.call("GET")
    assert calls == [False], "once is enough"


def test_the_resume_is_never_sent_back_but_reaches_the_interviews(world):
    view = world.call("POST", "", {"aim": {**AIM, "resumeText": RESUME}})
    assert view["plan"]["aim"]["hasResume"] is True and "resumeText" not in view["plan"]["aim"]
    _, checkpoint = the_tasks(view, "checkpoint")[0]
    assert checkpoint["start"]["setup"]["resumeText"].strip() == RESUME.strip()
    assert not [t for _, t in the_tasks(view, "practice", "gaps") if t["start"].get("setup", {}).get("resumeText")]


def test_texts_nobody_can_use_are_left_out(world):
    view = world.call("POST", "/preview", {"aim": {**AIM, "resumeText": "hello", "jdText": "hi"}})
    assert view["plan"]["aim"]["hasResume"] is view["plan"]["aim"]["hasJobDescription"] is False
    assert sum("so the plan goes on without it" in m for m in view["plan"]["messages"]) == 2


@pytest.mark.parametrize("outcome, closed, again", [("passed", True, False), ("next_round", True, True), ("not_passed", True, True), ("waiting", False, False)])
def test_what_did_they_ask(world, outcome, closed, again):
    world.call("POST", "", {"aim": AIM})
    world.clock.now = datetime(2027, 2, 3, 8)
    view = world.call("GET")
    assert view["today"]["report"] and not view["today"]["tasks"]
    world.clock.now = datetime(2027, 2, 4, 8)
    assert world.call("GET")["today"]["question"]["id"] == "asked"
    answer = world.call("POST", "/asked", {"text": "They asked about vector search.", "outcome": outcome})
    assert answer["closed"] == closed and bool(answer["suggestion"]) == again and answer["message"]
    note = store.notes(world.me, "asked")[0]
    assert note["text"] == "They asked about vector search." and note["data"]["checked"] is False and "vector-search" in note["data"]["concepts"]
    if closed:
        assert world.call("GET") is None
    else:
        assert not world.call("GET")["today"]["question"], "it does not ask again each day"
    if again:
        assert world.call("POST", "/preview", {"aim": answer["suggestion"]})["plan"]["days"], "the suggestion can be used as it is"
    if outcome == "not_passed":
        assert answer["suggestion"]["mustHaves"][0] == "vector-search"


def test_ready_uses_the_job_of_the_plan(world):
    world.call("POST", "", {"aim": AIM})
    world.interview(days=0, performance=3.9)
    out = world.call("GET", "/ready")
    assert (out["role"], out["level"]) == ("ai_engineer", "senior") and len(out["measures"]) == 6
    assert next(m for m in out["measures"] if m["id"] == "interviews")["count"] == 1 and out["report"]["message"]


def test_the_switch(world):
    world.call("POST", "", {"aim": AIM})
    world.monkeypatch.setattr(feature_switches, "states", lambda: {feature_switches.PRE_BUDDY: False})
    assert world.call("GET") is None
    assert "switched off" in world.call("POST", "/quick", fails=400)


def test_the_card_on_the_start_page(world):
    assert prep.today(world.me) is None
    world.call("POST", "", {"aim": AIM})
    card = prep.today(world.me)
    assert card["tasks"] and card["daysLeft"] == 30 and card["assessment"] == "Too early to say"


@pytest.mark.parametrize("role", list(rules.ROLES))
def test_every_job_gets_a_plan(world, role):
    aim = {"role": role, "level": "mid", "minutesPerDay": 45, "interviewOn": "2027-01-25", **({"roleTitle": "Support engineer"} if role == "other" else {})}
    view = world.call("POST", "/preview", {"aim": aim})
    assert view["today"]["tasks"] and view["plan"]["mustHaves"]
    assert all(t["start"] for _, t in the_tasks(view))
