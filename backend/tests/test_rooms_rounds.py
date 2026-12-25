"""Company rounds: separate interviews, no earlier score in a later one, and a total only at the end."""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import db, main
from buddy.api import rooms
from buddy.api.auth import generate_token
from buddy.container import Container
from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewSession
from buddy.models.buddy.buddy_learner import BuddyLearnerNote
from buddy.queues import BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, run_pending
from buddy.services.buddy.blueprint import inputs, rules
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.services.buddy.coach import rounds
from buddy.timeutil import utc_now

RESUME = ("Asha Rao, backend developer\nBuilt the payment retry service at Finly with Kafka and PostgreSQL.\n"
          "Cut failed payments from 4 percent to 1 percent.\nMoved the billing API to Kubernetes.\nSkills: Python, Kafka, PostgreSQL, Docker.")
TWO = [{"name": "Talk", "section": "behaviour", "minutes": 30}, {"name": "Knowledge", "section": "skills", "minutes": 45}]


@pytest.fixture
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'rounds.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()

    def no_model(args):
        raise RuntimeError("model is down")

    monkeypatch.setitem(Container._instances, BrainLlmClient, SimpleNamespace(call=no_model))
    app = FastAPI(exception_handlers=main.app.exception_handlers)
    app.include_router(rooms.router)
    client = TestClient(app)

    def call(method, path="", user=601, fails=None, **body):
        response = client.request(method, f"/api/buddy/rooms/rounds{path}", json=body or None, headers={"Authorization": f"Bearer {generate_token(user)}"})
        assert response.status_code == fails if fails else response.is_success, response.text
        return response.text if fails else response.json()["data"]

    def create(**changes):
        return call("POST", **{"company": "google", "role": "software_developer", "rounds": TWO, **changes})

    def finish(sid, performance, verdict="pass"):
        """What scoring leaves behind."""
        with db.db_session() as s:
            row = s.get(BuddyInterviewSession, sid)
            row.status, row.completed_at = "completed", utc_now()
            row.mock_feedback = {"result": {"verdict": verdict, "label": "SECRET-LABEL", "performance": performance}, "questions": []}

    def play(number, performance, verdict="pass"):
        sid = call("POST", f"/{number}/start", consentSigned=True)["sessionId"]
        finish(sid, performance, verdict)
        return sid

    yield SimpleNamespace(call=call, create=create, finish=finish, play=play)
    engine.dispose()


def setup_of(sid):
    with db.db_session() as s:
        return s.get(BuddyInterviewSession, sid).mock_setup


# ── which rounds ─────────────────────────────────────────────────────────────
def test_every_pack_gives_two_to_six_rounds_that_can_start():
    """Every company with every job, at every level: each round is a setup the engine takes."""
    for company in (*rules.COMPANIES, "Some Small Shop"):
        for role in rules.ROLES:
            offered = rounds.offer(company, role)
            assert rounds.LEAST <= len(offered["rounds"]) <= rounds.MOST, (company, role)
            for level in rules.LEVELS:
                data = {"company": offered["company"], "role": role, "roleTitle": "Data engineer" if role == "other" else "", "level": level,
                        "resumeText": RESUME, "jdText": ""}
                for one in offered["rounds"]:
                    assert one["basis"]["key"] in ("official", "reports", "estimate") and one["minutes"] >= rounds.SHORTEST
                    setup = rounds._setup(one, data)
                    assert not inputs.check(setup)["errors"], (company, role, level, one["name"], inputs.check(setup)["errors"])
                    assert setup["interviewMode"] == "real"


def test_an_unknown_company_is_an_estimate():
    offered = rounds.offer("Some Small Shop", "software_developer")
    assert offered["company"] == "Some Small Shop" and {r["basis"]["key"] for r in offered["rounds"]} == {"estimate"}


def test_only_rounds_of_the_company_keep_its_label(world):
    offered = world.call("GET", "/offer?company=google&role=software_developer")["rounds"]
    view = world.create(rounds=[{**{k: offered[0][k] for k in ("name", "section", "kind", "minutes")}}, {"name": "Mine", "section": "behaviour", "minutes": 30}])
    assert view["rounds"][0]["basis"] == offered[0]["basis"] and view["rounds"][1]["basis"]["key"] == "own"


# ── the open set ─────────────────────────────────────────────────────────────
def test_two_to_six_rounds_and_one_open_set(world):
    assert "2 to 6" in world.call("POST", fails=422, company="google", role="software_developer", rounds=TWO[:1])
    assert "2 to 6" in world.call("POST", fails=422, company="google", role="software_developer", rounds=TWO * 4)
    assert "resume" in world.call("POST", fails=422, company="google", role="software_developer", rounds=[*TWO, {"section": "projects"}])
    assert world.call("GET") is None
    world.create()
    assert "still open" in world.call("POST", fails=409, company="meta", role="software_developer", rounds=TWO)
    assert world.call("GET", user=602) is None          # somebody else sees nothing


def test_a_round_is_an_ordinary_interview_and_a_double_click_makes_one(world):
    world.create()
    world.call("POST", "/1/start", fails=400, consentSigned=False)
    first = world.call("POST", "/1/start", consentSigned=True)["sessionId"]
    assert world.call("POST", "/1/start", consentSigned=True)["sessionId"] == first
    assert run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE]) == 1
    with db.db_session() as s:
        plan = s.scalar(select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == first))
    assert {stage["section"] for stage in plan["stages"]} == {"behaviour"}
    assert [r["state"] for r in world.call("GET")["rounds"]] == ["ready", "open"]
    world.call("POST", "/9/start", fails=404, consentSigned=True)


def test_rounds_can_be_on_different_days(world):
    world.create()
    day = utc_now().replace(microsecond=0) + timedelta(days=1)
    world.call("POST", "/1/start", consentSigned=True, startAt=day.isoformat() + "Z")
    world.call("POST", "/2/start", consentSigned=True, startAt=(day + timedelta(days=1)).isoformat() + "Z")
    view = world.call("GET")["rounds"]
    assert [r["state"] for r in view] == ["scheduled", "scheduled"] and view[0]["startAt"] < view[1]["startAt"]


def test_a_later_round_knows_nothing_about_the_earlier_score(world):
    world.create()
    before = setup_of(world.play(1, 1.7, "not_yet"))
    second = world.call("POST", "/2/start", consentSigned=True)["sessionId"]
    run_pending([BUDDY_CLAIM_EXTRACTION_JOB_QUEUE])
    with db.db_session() as s:
        plan = s.scalar(select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == second))
    text = json.dumps([setup_of(second), plan])
    assert not any(word in text for word in ("SECRET-LABEL", "not_yet", "1.7", before["setup"]["sections"][0]["section"]))
    assert setup_of(second)["setup"]["interviewMode"] == "real"


# ── the total ────────────────────────────────────────────────────────────────
def test_no_total_before_the_last_round(world):
    world.create()
    world.play(1, 4.2)
    view = world.call("GET")
    assert view["total"] is None and view["done"] == 1 and view["rounds"][0]["result"] is None and "4.2" not in json.dumps(view)
    world.play(2, 3.6)
    view = world.call("GET")
    result = view["total"]
    assert [r["result"]["performance"] for r in view["rounds"]] == [4.2, 3.6]
    assert (result["verdict"], result["average"], result["weakest"]["name"]) == ("pass", 3.9, "Knowledge")
    assert "over" in world.call("POST", "/2/start", fails=409, consentSigned=True)


def test_a_strong_round_does_not_lift_a_weak_one(world):
    world.create()
    world.play(1, 5.0)
    world.play(2, 2.6, "not_yet")
    result = world.call("GET")["total"]
    assert result["average"] >= rules.PASS_MARK and result["verdict"] == "not_yet" and "Knowledge did not reach" in result["text"]


def test_a_round_without_enough_answers_can_be_taken_again(world):
    world.create()
    world.play(1, 4.0)
    first = world.play(2, None, "not_enough_evidence")
    result = world.call("GET")["total"]
    assert result["verdict"] == "not_enough_evidence" and result["average"] is None
    again = world.play(2, 4.0)
    assert again != first and world.call("GET")["total"]["verdict"] == "pass"
    # Finished, so another set may start and the old one is closed.
    assert world.create(company="meta")["company"] != "Google"


def test_a_deleted_interview_opens_the_round_again(world):
    world.create()
    sid = world.play(1, 4.0)
    with db.db_session() as s:
        s.delete(s.get(BuddyInterviewSession, sid))
    assert world.call("GET")["rounds"][0]["state"] == "open"
    assert world.call("POST", "/1/start", consentSigned=True)["sessionId"] != sid


def test_stopping_keeps_reports_and_cancels_the_rest(world):
    world.create(resumeText=RESUME)
    done = world.play(1, 4.0)
    waiting = world.call("POST", "/2/start", consentSigned=True)["sessionId"]
    world.call("DELETE")
    assert world.call("GET") is None
    with db.db_session() as s:
        assert s.get(BuddyInterviewSession, done).status == "completed" and s.get(BuddyInterviewSession, waiting).status == "abandoned"
        assert "Finly" not in json.dumps([note.data for note in s.scalars(select(BuddyLearnerNote))])
    world.call("DELETE", fails=404)
    world.create()
