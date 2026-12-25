"""The /coach routes: profiles, settings, skill map, memory page, practice progress (plan section 12, data tests)."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import db, main, privacy
from buddy.api import coach as coach_api
from buddy.api.auth import generate_token
from buddy.models.buddy import BuddyInterviewSession
from buddy.models.buddy.buddy_learner import BuddyLearnerEvent, BuddyPrepPlan
from buddy.models.resume import ResumeDocument
from buddy.services.buddy.blueprint import sessions
from buddy.services.buddy.coach import profiles, store
from buddy.services.buddy.mock_interview import create_mock
from buddy.timeutil import utc_now
from tests.test_coach_store import GOOD, LINE, RESUME, interview, judgement, question

BASE = "/api/buddy/coach"
AT, LATER = "2026-12-20T10:00:00.000Z", "2026-12-21T10:00:00.000Z"


@pytest.fixture
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'coach.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    monkeypatch.setattr(privacy, "_media_root", lambda: tmp_path / "media")
    monkeypatch.setattr(privacy, "_purge_plan_cache", lambda names: 0)
    app = FastAPI(exception_handlers=main.app.exception_handlers)      # the same errors as the real app
    app.include_router(coach_api.router)
    client = TestClient(app)

    def call(method, path, user_id=None, body=None, *, fails=None):
        response = client.request(method, BASE + path, json=body, headers={"Authorization": f"Bearer {generate_token(user_id or me)}"})
        if fails:
            assert response.status_code == fails, response.text
            return response.json()["message"]
        assert response.is_success, response.text
        return response.json()["data"]

    me = profiles.create("Asha")["userId"]
    yield SimpleNamespace(me=me, other=profiles.create("Ben")["userId"], call=call, monkeypatch=monkeypatch)
    engine.dispose()


def solved(name, at=AT, **more):
    return {"id": name, "status": "solved", "firstSolvedAt": at, "updatedAt": at, **more}


# ── profiles ─────────────────────────────────────────────────────────────────
def test_the_picker(world):
    new = world.call("POST", "/profiles", body={"name": "  Chris  "})
    assert (new["name"], new["guest"]) == ("Chris", False)
    assert "already" in world.call("POST", "/profiles", body={"name": "chris"}, fails=400)
    assert world.call("POST", "/profiles", body={"name": " "}, fails=400)
    guest = world.call("POST", "/profiles/guest")
    listed = world.call("GET", "/profiles")
    assert [(one["name"], one["current"], one["guest"]) for one in listed] == [
        ("Asha", True, False), ("Ben", False, False), ("Chris", False, False), ("Guest", False, True)]
    world.call("DELETE", f"/profiles/{guest['userId']}")
    assert world.call("DELETE", f"/profiles/{guest['userId']}", fails=404) and len(world.call("GET", "/profiles")) == 3


def test_clear_guest_removes_everything_at_once(world):
    guest = world.call("POST", "/profiles/guest")["userId"]
    store.record_interview(interview(guest, [question()], [GOOD], [judgement(4)], texts={"resumeText": RESUME}))
    world.call("POST", "/progress", guest, {"items": [solved("arrays-1")]})
    with db.db_session() as s:
        s.add(ResumeDocument(owner_id=guest, filename="cv.pdf"))
    world.call("DELETE", f"/profiles/{guest}")
    with db.db_session() as s:
        tables = [table for table in db.Base.metadata.sorted_tables if {"user_id", "owner_id"} & set(table.columns.keys())]
        left = [table.name for table in tables for column in ("user_id", "owner_id") if column in table.columns
                and s.execute(select(table).where(table.c[column] == guest)).first()]
    assert left == []
    # The tab that is still open gets a clear answer, and writes nothing.
    assert "no longer exists" in world.call("POST", "/progress", guest, {"items": [solved("arrays-2")]}, fails=404)
    assert "no longer exists" in world.call("PUT", "/settings", guest, {"smallTalk": False}, fails=404)


def test_with_a_sign_in_only_the_admin_sees_the_others(world):
    world.monkeypatch.setattr(coach_api, "get_properties", lambda: SimpleNamespace(auth_disabled=False))
    assert [one["name"] for one in world.call("GET", "/profiles")] == ["Asha"]
    assert world.call("DELETE", f"/profiles/{world.other}", fails=403) and world.call("POST", "/profiles", body={"name": "X"}, fails=403)
    world.call("DELETE", f"/profiles/{world.me}")              # your own is yours


def test_two_tabs_with_two_profiles(world):
    """The interview belongs to the one who started it, whatever the other tab does."""
    setup = {"difficulty": "medium", "durationMinutes": 30, "inputCase": "role"}
    ids = {user: create_mock(user, f"00000000-0000-4000-8000-00000000000{user}", sessions.mock_setup(setup, "Backend", None)).id
           for user in (world.me, world.other)}
    world.call("PUT", "/settings", world.other, {"memory": False})
    with db.db_session() as s:
        assert {s.get(BuddyInterviewSession, sid).user_id for sid in ids.values()} == {world.me, world.other}
    mine = interview(world.me, [question()], [GOOD], [judgement(4)])
    world.call("GET", "/memory", world.other)
    assert store.record_interview(mine) == 1
    assert world.call("GET", "/memory")["events"] == 1 and world.call("GET", "/memory", world.other)["events"] == 0


def test_settings(world):
    assert world.call("GET", "/settings") == {"memory": True, "smallTalk": True, "style": "senior", "words": [], "browserCopied": None}
    changed = world.call("PUT", "/settings", body={"style": "mentor", "words": [" Finly ", "Finly", ""], "browserCopied": True})
    assert changed["style"] == "mentor" and changed["words"] == ["Finly"] and changed["browserCopied"]
    assert world.call("PUT", "/settings", body={"browserCopied": None, "memory": False}) == {**changed, "memory": False}
    assert world.call("PUT", "/settings", body={"style": "clown"}, fails=400) and world.call("GET", "/settings", world.other)["memory"]


# ── skill map ────────────────────────────────────────────────────────────────
def test_the_skill_map(world):
    empty = world.call("GET", "/skills?role=software_developer&level=mid")
    assert len(empty["areas"]) == 12 and sum(len(area["concepts"]) for area in empty["areas"]) == 102 and "Coach mode" in empty["advice"]
    for days, family, score in ((9, "explain", 4), (4, "fix", 2)):
        store.record_interview(interview(world.me, [question(days, family=family)], [GOOD], [judgement(score, proved=(1, 2) if score > 3 else ())], days_ago=days))
    view = world.call("GET", "/skills?role=software_developer&level=mid")
    backend = next(area for area in view["areas"] if area["id"] == "backend")
    caching = next(concept for concept in backend["concepts"] if concept["id"] == "caching")
    assert (caching["state"], caching["questions"], caching["families"]) == ("learning", 2, {"explain": "good", "fix": "miss"})
    assert "due" in caching["marks"] and len(caching["mistakes"]) == 2 and caching["lessons"][0]["path"].startswith("/")
    assert backend["first"] > 3.5 > backend["latest"] and view["job"]["must"] == 20 and view["advice"]
    # Without a role in the address, the last interview decides.
    assert (world.call("GET", "/skills")["role"], world.call("GET", "/skills")["level"]) == ("software_developer", "mid")
    assert world.call("GET", "/skills?role=wizard&level=x")["role"] == "software_developer"
    today = world.call("GET", "/today")
    assert today["items"][0]["concept"] == "caching" and today["items"][0]["label"] == "Caching" and today["items"][0]["reason"]
    assert world.call("GET", "/today", world.other)["items"] == []


# ── what Buddy remembers ─────────────────────────────────────────────────────
def test_the_memory_page(world):
    store.record_interview(interview(world.me, [question()], [GOOD], [judgement(4)], texts={"resumeText": RESUME, "jdText": "Requirements:\n- Strong Kafka\n- Python"}))
    goal = store.add_note(world.me, "goal", "Backend job in Pune")
    store.add_note(world.me, "preference", "Shorter explanations")
    with db.db_session() as s:
        plan = BuddyPrepPlan(user_id=world.me, aim={"role": "ai_engineer", "level": "senior", "companyName": "Finly"}, days=[],
                             starts_on=utc_now().date(), interview_on=(utc_now() + timedelta(days=30)).date())
        s.add(plan)
    view = world.call("GET", "/memory")
    assert view["events"] == 1 and view["on"] and {g["text"] for g in view["goals"]} >= {"Backend job in Pune"}
    assert view["goals"][0]["fromPlan"] and "senior, at Finly, interview on" in view["goals"][0]["text"]
    assert all(fact["source"] != "jd" and fact["sourceLine"] for fact in view["facts"]) and [p["text"] for p in view["preferences"]] == ["Shorter explanations"]
    line = next(fact for fact in view["facts"] if fact["text"] == LINE)
    world.call("POST", "/memory/correct", body={"id": line["id"], "text": "Built the refund service at Finly."})
    kafka = next(fact for fact in view["facts"] if fact["text"] == "Kafka")
    assert world.call("DELETE", f"/memory/facts/{kafka['id']}", world.other, fails=404)
    world.call("DELETE", f"/memory/facts/{kafka['id']}")
    assert world.call("DELETE", f"/memory/fact/{kafka['id']}", fails=404) and world.call("DELETE", "/memory/moods/1", fails=404)
    new_goal = world.call("POST", "/memory/correct", body={"kind": "goal", "id": goal, "text": "AI job in Pune"})["id"]
    assert "Pre Buddy" in world.call("DELETE", f"/memory/goal/{plan.id}", fails=422)
    after = world.call("GET", "/memory")
    texts = {fact["text"] for fact in after["facts"]}
    assert "Built the refund service at Finly." in texts and not {LINE, "Kafka"} & texts and "AI job in Pune" in {g["text"] for g in after["goals"]}
    world.call("DELETE", f"/memory/goals/{new_goal}")
    copy = world.call("GET", "/memory/export")
    assert copy["events"][0]["concept"] == "caching" and copy["jobs"] and copy["settings"]["memory"]


def test_erasing_everything_stays_erased(world):
    sid = interview(world.me, [question()], [GOOD], [judgement(4)], texts={"resumeText": RESUME})
    store.record_interview(sid)
    world.call("POST", "/progress", body={"items": [solved("arrays-1")]})
    store.add_note(world.other, "goal", "Mine stays")
    assert world.call("DELETE", "/memory")["events"] == 2
    view = world.call("GET", "/memory")
    assert not any(view[key] for key in ("facts", "goals", "stories", "preferences", "events")) and world.call("GET", "/progress")["items"] == []
    # The browser still has its old copy: it is not read again.
    assert world.call("POST", "/progress", body={"items": [solved("arrays-1")], "fromBrowser": True})["saved"] == 0
    assert world.call("GET", "/memory")["events"] == 0 and len(world.call("GET", "/memory", world.other)["goals"]) == 1
    with db.db_session() as s:
        assert s.get(BuddyInterviewSession, sid) is not None   # the report is still there


# ── practice progress ────────────────────────────────────────────────────────
def test_copying_the_browser_can_be_interrupted(world):
    items = [solved("arrays-1", notes="map first"), solved("trees-2"), {"id": "dp-3", "status": "attempted", "updatedAt": AT, "code": {"python": "x = 1"}}]
    assert world.call("POST", "/progress", body={"items": items[:1], "fromBrowser": True}) == {"saved": 1, "browserCopied": None}
    # Something newer was saved on the page before the copy went on.
    world.call("POST", "/progress", body={"items": [solved("arrays-1", notes="new note", updatedAt=LATER)]})
    done = world.call("POST", "/progress", body={"items": items, "fromBrowser": True, "done": True})
    assert done["saved"] == 2 and done["browserCopied"]
    found = {item["id"]: item for item in world.call("GET", "/progress")["items"]}
    assert set(found) == {"arrays-1", "trees-2", "dp-3"} and found["arrays-1"]["notes"] == "new note" and found["dp-3"]["code"] == {"python": "x = 1"}
    assert world.call("GET", "/memory")["events"] == 2         # nothing twice, nothing lost
    again = world.call("POST", "/progress", body={"items": [*items, solved("graphs-1")], "fromBrowser": True, "done": True})
    assert again == {"saved": 0, "browserCopied": done["browserCopied"]} and len(world.call("GET", "/progress")["items"]) == 3


def test_deleted_progress_does_not_come_back(world):
    world.call("POST", "/progress", body={"items": [solved("arrays-1")], "fromBrowser": True})
    world.call("POST", "/progress", body={"items": [{"id": "arrays-1", "deleted": True, "updatedAt": LATER}]})
    assert world.call("GET", "/progress")["items"] == []
    world.call("POST", "/progress", body={"items": [solved("arrays-1")], "fromBrowser": True})      # the copy starts again
    assert world.call("GET", "/progress")["items"] == []


def test_the_page_can_save_as_often_as_it_likes(world):
    for seconds in (15, 30, 45):
        world.call("POST", "/progress", body={"items": [solved("sql-joins-1", hints=0, solutionOpened=False, seconds=seconds)]})
    assert world.call("GET", "/progress")["items"][0]["seconds"] == 45
    with db.db_session() as s:
        assert len(s.scalars(select(BuddyLearnerEvent)).all()) == 1
    world.call("PUT", "/settings", body={"memory": False})
    world.call("POST", "/progress", body={"items": [solved("sql-joins-2")]})
    assert len(world.call("GET", "/progress")["items"]) == 2 and world.call("GET", "/memory")["events"] == 1


def test_lessons(world):
    assert world.call("POST", "/lesson", body={"page": "llm-rag", "minutes": 8}) == {"saved": True}
    assert world.call("POST", "/lesson", body={"page": "llm-rag", "minutes": 8}) == {"saved": False}
    assert world.call("POST", "/lesson", body={"page": "nothing", "minutes": 8}, fails=404)
    rag = next(area for area in world.call("GET", "/skills")["areas"] if area["id"] == "rag")
    assert [concept["marks"] for concept in rag["concepts"] if concept["id"] == "grounding"] == [["not_shown"]]


# ── moving ───────────────────────────────────────────────────────────────────
def test_an_interview_moves_to_another_profile(world):
    sid = interview(world.me, [question()], [GOOD], [judgement(4)], texts={"resumeText": RESUME})
    store.record_interview(sid)
    assert world.call("POST", f"/interviews/{sid}/move", world.other, {"userId": world.other}, fails=404)       # not theirs to take
    assert world.call("POST", f"/interviews/{sid}/move", body={"userId": 9999}, fails=404)
    assert world.call("POST", f"/interviews/{sid}/move", body={"userId": world.other}) == {"events": 1}
    solid = {user: sum(c["questions"] for area in world.call("GET", "/skills", user)["areas"] for c in area["concepts"]) for user in (world.me, world.other)}
    assert solid == {world.me: 0, world.other: 1} and world.call("GET", "/memory")["facts"] == []
