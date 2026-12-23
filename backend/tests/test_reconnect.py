"""Safe reconnect: a closed or reloaded page pauses the interview (services/buddy/reconnect.py)."""
from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import db
from buddy.api.auth import generate_token
from buddy.container import Container
from buddy.db import db_session
from buddy.main import app
from buddy.models.buddy import BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn, BuddyProfileSnapshot
from buddy.models.buddy.buddy_audit_log import BuddyAuditLog
from buddy.services.buddy import reconnect
from buddy.services.buddy.mock_interview import MOCK_INTERVIEW_TYPE
from buddy.services.buddy.orchestrator_service import OrchestratorService
from buddy.tech import policy
from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE
from buddy.tech.state import new_state, now_ms, skip_time
from buddy.timeutil import utc_now

USER = 41


@pytest.fixture
def clock(tmp_path, monkeypatch, improved_mode):
    """A temp database and a clock the test can move."""
    engine = create_engine(f"sqlite:///{tmp_path / 'reconnect.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    monkeypatch.delenv("BUDDY_RECONNECT_GRACE_SECONDS", raising=False)
    db.init_db()

    class Clock:
        now = utc_now().replace(microsecond=0)

        def forward(self, seconds: int) -> None:
            self.now += timedelta(seconds=seconds)

    c = Clock()
    monkeypatch.setattr(reconnect, "utc_now", lambda: c.now)
    return c


def make_session(clock, *, status="in_progress", prompt_id="brain_s1_primary", tech_state=None, **kw) -> str:
    sid = str(uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=USER, source_types=[], raw_profile={}, checksum=uuid4().hex)
        s.add(snap)
        s.flush()
        s.add(BuddyInterviewSession(**{
            "id": sid, "user_id": USER, "profile_snapshot_id": snap.id, "submit_id": 1, "track_challenge_id": 7,
            "status": status, "started_at": clock.now - timedelta(minutes=10), **kw,
        }))
        s.flush()
        s.add(BuddyInterviewState(session_id=sid, followup_per_stage={}, denied_targets=[], concerns=[], tech_state=tech_state))
        s.add(BuddyInterviewTurn(
            session_id=sid, sequence_num=1, role="interviewer", prompt_id=prompt_id,
            content_text="Tell me about the cache.", created_at=clock.now - timedelta(seconds=30),
        ))
    return sid


def load(sid: str) -> BuddyInterviewSession:
    with db_session() as s:
        return s.get(BuddyInterviewSession, sid)


def audits(sid: str) -> dict[str, dict]:
    with db_session() as s:
        return {r.action: r.payload for r in s.scalars(select(BuddyAuditLog).where(BuddyAuditLog.session_id == sid))}


def leave(sid: str, **kw) -> dict:
    return Container.get(OrchestratorService).leave_interview(sid, USER, **kw)


def test_reload_pauses_and_the_clock_stops_while_away(clock):
    sid = make_session(clock)
    assert leave(sid, reason="disconnected") == {
        "sessionId": sid, "status": "in_progress", "abandoned": False, "paused": True}
    assert reconnect.resumable(7) == {"secondsLeft": 300}

    clock.forward(200)
    assert reconnect.expire_paused() == 0
    back = reconnect.returned(load(sid))
    assert back.status == "in_progress"
    # The device check gets its own time, added once however often the page is reopened.
    assert reconnect.resumable(7) == {"secondsLeft": 400}
    clock.forward(10)
    reconnect.returned(load(sid))
    assert reconnect.resumable(7) == {"secondsLeft": 390}
    assert reconnect.status_fields(load(sid)) == {"elapsedSeconds": 600}

    clock.forward(30)
    reconnect.resume(load(sid))
    row = load(sid)
    assert (row.paused_at, row.resume_by, row.paused_seconds) == (None, None, 240)
    assert audits(sid)["session.reconnected"] == {"awaySeconds": 240}
    clock.forward(60)
    assert reconnect.status_fields(load(sid)) == {"elapsedSeconds": 660}
    assert reconnect.expire_paused() == 0

    # A second disconnect adds up.
    leave(sid, reason="disconnected")
    clock.forward(15)
    reconnect.resume(load(sid))
    assert load(sid).paused_seconds == 255


def test_two_requests_cannot_both_count_the_time_away(clock):
    sid = make_session(clock)
    leave(sid, reason="disconnected")
    clock.forward(50)
    stale = load(sid)
    reconnect.resume(load(sid))
    reconnect.resume(stale)
    assert load(sid).paused_seconds == 50


def test_not_coming_back_in_time_abandons(clock):
    sid, other = make_session(clock), make_session(clock)
    leave(sid, reason="disconnected")
    clock.forward(301)
    assert reconnect.expire_paused() == 1
    assert load(sid).status == "abandoned"
    assert load(other).status == "in_progress"
    assert audits(sid)["session.abandoned"] == {"reason": "reconnect_timeout", "turn_count": 1}


def test_returning_too_late_before_the_sweep_also_abandons(clock):
    sid = make_session(clock)
    leave(sid, reason="disconnected")
    clock.forward(301)
    assert reconnect.resumable(7) is None
    assert reconnect.returned(load(sid)).status == "abandoned"


def test_the_sweep_keeps_a_candidate_who_got_back_in_meanwhile(clock):
    sid = make_session(clock)
    leave(sid, reason="disconnected")
    clock.forward(301)
    stale = load(sid)
    reconnect.resume(load(sid))
    assert reconnect._expire(stale, clock.now) is False
    assert load(sid).status == "in_progress"


def test_browser_crash_counts_from_when_they_were_last_seen(clock):
    sid = make_session(clock)  # last turn 30 s ago, no page-hide signal
    assert reconnect.resumable(7) == {"secondsLeft": None}
    clock.forward(600)
    reconnect.returned(load(sid))
    reconnect.resume(load(sid))
    assert load(sid).paused_seconds == 630


def test_leave_button_sign_off_and_mock_are_not_paused(clock, monkeypatch):
    sid = make_session(clock)
    assert leave(sid)["abandoned"] is True and load(sid).status == "abandoned"

    closed = make_session(clock, prompt_id="brain_closing_primary")
    orch = Container.get(OrchestratorService)
    monkeypatch.setattr(orch, "complete_interview", lambda s, u: {"sessionId": s, "status": "processing"})
    assert leave(closed, reason="disconnected")["status"] == "processing"
    assert load(closed).paused_at is None

    mock = make_session(clock, interview_type=MOCK_INTERVIEW_TYPE)
    assert reconnect.pause(load(mock)) is False


@pytest.mark.parametrize("off", [{"BUDDY_RECONNECT_GRACE_SECONDS": "0"}, {"BUDDY_FIDELITY_MODE": "production"}])
def test_switched_off_abandons_as_before(clock, monkeypatch, off):
    from buddy import config

    for key, value in off.items():
        monkeypatch.setenv(key, value)
    config.get_properties.cache_clear()
    sid = make_session(clock)
    assert leave(sid, reason="disconnected")["abandoned"] is True
    assert reconnect.resumable(7) is None


def test_technical_sections_do_not_run_while_away(clock):
    t = now_ms() - 20 * 60_000
    ts = new_state(t)
    ts["sections"] = {"c1": {"approachAt": t, "hints": [{"level": 1, "at": t}]}}
    sid = make_session(clock, interview_type=BUDDY_TECH_INTERVIEW_TYPE, tech_state=ts)
    leave(sid, reason="disconnected")
    clock.forward(240)
    reconnect.resume(load(sid))
    with db_session() as s:
        after = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == sid)).first().tech_state
    moved = t + 240_000
    assert after["interviewStartedAt"] == after["sectionStartedAt"] == moved
    assert after["sections"]["c1"]["approachAt"] == after["sections"]["c1"]["hints"][0]["at"] == moved
    assert round(policy.interview_minutes_left({"durationMinutes": 45}, after, now_ms())) == 29


def test_a_turn_finished_after_the_disconnect_is_not_moved_into_the_future():
    ts = new_state(now_ms() - 60_000)
    ts["sectionStartedAt"] = now_ms() - 1_000
    assert skip_time(ts, 240_000)["sectionStartedAt"] <= now_ms()


def test_time_limit_ignores_time_away(clock):
    from buddy.services.buddy.brain.interview_time import over_time

    plan = {"interviewTuning": {"minutes": 15}}
    start = utc_now() - timedelta(minutes=16)
    sid = make_session(clock, started_at=start, paused_seconds=300)
    assert over_time(plan, start) is True
    assert over_time(plan, reconnect.clock_start(load(sid))) is False


def test_routes(clock):
    sid = make_session(clock)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {generate_token(USER, False)}"}
    url = f"/api/buddy/sessions/{sid}"
    assert client.post(f"{url}/leave", headers=headers, json={"reason": "nonsense"}).status_code == 400
    out = client.post(f"{url}/leave", headers=headers, json={"reason": "disconnected"})
    assert out.status_code == 200 and out.json()["data"]["paused"] is True
    clock.forward(45)
    assert client.get(f"{url}/status", headers=headers).json()["data"]["elapsedSeconds"] == 600
    assert client.post(f"{url}/realtime_token", headers=headers).status_code == 200
    assert load(sid).paused_seconds == 45 and load(sid).paused_at is None
    # No body is the Leave button.
    assert client.post(f"{url}/leave", headers=headers).json()["data"]["abandoned"] is True
