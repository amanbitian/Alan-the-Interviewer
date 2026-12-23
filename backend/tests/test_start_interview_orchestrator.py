"""Idempotent `POST /start` (StartInterviewMode) in `OrchestratorService`.

Part 1 is the port of
`test/server/unit/services/alan/OrchestratorStartInterview.test.ts`: the
orchestrator runs with hand-rolled collaborators (no database, no recorder) and
the test asserts WHICH writes happen — before this, a second /start on an
in_progress session inserted a second turn #1 and died on
`uq_turns_session_seq` after overwriting `started_at`.

Part 2 replays the same re-entry against a real (temp SQLite) database, where
that unique key actually exists.

Local mapping of the TS collaborators: `sessionRepo.update` →
`OrchestratorService._update_session`; `turnRepo.findOne` →
`_find_latest_interviewer_turn`; `turnRepo.save` → the `db_session().add` in
`_create_interviewer_turn`; `initiateVideoRecording.run` →
`_initiate_video_recording` (local `DyteService.issue_participant_token`).
"""
from __future__ import annotations

import logging
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy.container import Container  # noqa: E402
from buddy.errors import UnprocessableEntityError  # noqa: E402
from buddy.services.buddy import orchestrator_service as orch_mod  # noqa: E402
from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService  # noqa: E402
from buddy.services.buddy.audit_log_service import AuditLogService  # noqa: E402
from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator  # noqa: E402
from buddy.services.buddy.dyte_service import DyteService  # noqa: E402
from buddy.services.buddy.orchestrator_service import OrchestratorService  # noqa: E402
from buddy.services.buddy.session_service import SessionService  # noqa: E402
from buddy.services.buddy.tts.text_to_speech_service import TextToSpeechService  # noqa: E402
from buddy.services.buddy.types.enums import PlanGenerationStatus, SessionStatus, TurnRole  # noqa: E402

USER_ID = 7
SESSION_ID = "11111111-1111-4111-8111-111111111111"
ORIGINAL_STARTED_AT = datetime(2026, 11, 1, 10, 0, 0)
FIRST_QUESTION = "Hi Alex, which city are you based in?"


# ═══════════════ Part 1 — collaborator-mocked (OrchestratorStartInterview.test.ts) ═══════════════
def _base_session(**overrides):
    values = dict(
        id=SESSION_ID,
        status=SessionStatus.IN_PROGRESS.value,
        plan_generation_status=PlanGenerationStatus.READY.value,
        plan_generation_error=None,
        dyte_meeting_id="m1",
        track_challenge_id=99,
        started_at=ORIGINAL_STARTED_AT,
        interview_type=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class _FakeDbSession:
    """Stands in for `db_session()` inside `_create_interviewer_turn` (`turnRepo.save`)."""

    def __init__(self, saved: list) -> None:
        self._saved = saved

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def add(self, entity):
        self._saved.append(entity)


class _HostedTts:
    """A provider that streams server audio, so the turn view carries the
    streaming endpoint URL the TS test asserts."""

    provider = "cartesia"
    generates_audio = True


@pytest.fixture()
def h(monkeypatch):
    saved_instances = dict(Container._instances)
    Container.reset()

    # (`mock.Mock()` refuses attributes named `assert*`, hence the namespace.)
    session = SimpleNamespace(load_for_candidate=mock.Mock(), assert_transition=mock.Mock())
    audit_log = mock.Mock()
    dyte = mock.Mock()
    dyte.is_recording_active.return_value = True
    dyte.issue_participant_token.return_value = {"authToken": "dyte-token"}
    brain = mock.Mock()
    mp = mock.Mock()
    Container.set(SessionService, session)
    Container.set(AuditLogService, audit_log)
    Container.set(DyteService, dyte)
    Container.set(BrainOrchestrator, brain)
    Container.set(BuddyMixpanelService, mp)
    Container.set(TextToSpeechService, _HostedTts())

    update_session = mock.Mock()
    find_latest = mock.Mock(return_value=None)
    saved_turns: list = []
    monkeypatch.setattr(OrchestratorService, "_update_session", staticmethod(update_session))
    monkeypatch.setattr(OrchestratorService, "_find_latest_interviewer_turn", staticmethod(find_latest))
    monkeypatch.setattr(orch_mod, "db_session", lambda: _FakeDbSession(saved_turns))
    media_failure = mock.Mock()
    monkeypatch.setattr(orch_mod, "record_media_failure", media_failure)

    try:
        yield SimpleNamespace(
            orchestrator=OrchestratorService(), session=session, audit=audit_log.append, dyte=dyte, brain=brain,
            mp=mp, update_session=update_session, find_latest=find_latest, saved_turns=saved_turns,
            media_failure=media_failure,
        )
    finally:
        Container.reset()
        Container._instances.update(saved_instances)


def _audit_call(h, action: str):
    return next(c.args for c in h.audit.call_args_list if c.args[3] == action)


def test_resumes_an_in_progress_session_returns_the_latest_question_inserts_nothing_keeps_started_at(h):
    latest = SimpleNamespace(
        id="q3",
        session_id=SESSION_ID,
        sequence_num=5,
        role=TurnRole.INTERVIEWER.value,
        prompt_id="brain_employment_primary",
        content_text="Which services did you own?",
        tts_generated_ms=None,
    )
    h.session.load_for_candidate.return_value = _base_session()
    h.find_latest.return_value = latest

    result = h.orchestrator.start_interview(SESSION_ID, USER_ID)

    assert result["status"] == SessionStatus.IN_PROGRESS.value
    assert result["sessionId"] == SESSION_ID
    turn = result["turn"]
    assert turn["turnId"] == "q3" and turn["sequenceNum"] == 5
    assert turn["contentText"] == "Which services did you own?"
    # Signed (no login token in the URL): the path plus a short-lived signature.
    from urllib.parse import parse_qs, urlsplit

    from buddy.security import verify_api_path

    url = urlsplit(turn["ttsAudioUrl"])
    q = parse_qs(url.query)
    assert url.path == f"/api/buddy/sessions/{SESSION_ID}/turns/q3/tts"
    assert verify_api_path(url.path, q["exp"][0], q["sig"][0])
    assert turn["awaiting"] == "candidate_response"
    assert result["dyteAuthToken"] == "dyte-token"
    assert result["recordingStarted"] is True
    h.find_latest.assert_called_once_with(SESSION_ID)
    # Nothing re-created, nothing re-stamped, the brain not re-started.
    assert h.saved_turns == []
    h.update_session.assert_not_called()
    h.brain.start.assert_not_called()
    resumed = _audit_call(h, "session.interview_resumed")
    assert resumed[:3] == (SESSION_ID, "candidate", USER_ID)
    assert resumed[4] == {"latestTurnId": "q3", "sequenceNum": 5, "recordingReady": True}
    assert not any(c.args[3] == "session.interview_started" for c in h.audit.call_args_list)
    h.mp.track.assert_called_once()
    event, sid, props = h.mp.track.call_args.args
    assert (event, sid) == ("alan_interview_resumed", SESSION_ID)
    assert props == {
        "user_id": USER_ID, "latest_turn_id": "q3", "sequence_num": 5, "recording_started": True,
        "recording_ready": True, "dyte_meeting_id": "m1",
    }


def test_repairs_an_in_progress_session_with_no_interviewer_turn_creates_turn_1_and_keeps_started_at(h, caplog):
    h.session.load_for_candidate.return_value = _base_session()
    h.find_latest.return_value = None
    h.brain.start.return_value = {"stageId": "opening", "firstQuestion": FIRST_QUESTION}

    with caplog.at_level(logging.WARNING, logger="buddy.orchestrator_service"):
        result = h.orchestrator.start_interview(SESSION_ID, USER_ID)

    h.brain.start.assert_called_once_with(SESSION_ID)
    h.update_session.assert_called_once_with(
        SESSION_ID, {"status": SessionStatus.IN_PROGRESS.value, "started_at": ORIGINAL_STARTED_AT}
    )
    assert len(h.saved_turns) == 1
    saved = h.saved_turns[0]
    assert (saved.session_id, saved.sequence_num, saved.role, saved.content_text) == (
        SESSION_ID, 1, TurnRole.INTERVIEWER.value, FIRST_QUESTION,
    )
    assert result["turn"]["sequenceNum"] == 1
    started = _audit_call(h, "session.interview_started")
    assert started[:3] == (SESSION_ID, "candidate", USER_ID)
    assert started[4] == {"firstPromptId": "brain_opening_primary", "mode": "repair"}
    assert h.mp.track.call_args.args[0] == "alan_interview_started"
    assert h.mp.track.call_args.args[2]["mode"] == "repair"
    assert "creating turn #1 without resetting started_at" in caplog.text


def test_starts_a_ready_session_fresh_stamps_started_at_now_and_creates_turn_1(h):
    session = _base_session(status=SessionStatus.READY.value, started_at=None)
    h.session.load_for_candidate.return_value = session
    h.brain.start.return_value = {"stageId": "opening", "firstQuestion": FIRST_QUESTION}

    before = datetime.utcnow().replace(microsecond=0)
    result = h.orchestrator.start_interview(SESSION_ID, USER_ID)

    # A ready session never queries for an existing turn.
    h.find_latest.assert_not_called()
    h.session.assert_transition.assert_called_once_with(SessionStatus.READY.value, SessionStatus.IN_PROGRESS)
    (sid, values), _ = h.update_session.call_args
    assert sid == SESSION_ID and values["status"] == SessionStatus.IN_PROGRESS.value
    assert values["started_at"] >= before
    assert session.started_at == values["started_at"]
    assert len(h.saved_turns) == 1
    assert result["status"] == SessionStatus.IN_PROGRESS.value
    assert result["turn"]["sequenceNum"] == 1
    started = _audit_call(h, "session.interview_started")
    assert started[4] == {"firstPromptId": "brain_opening_primary", "mode": "fresh"}
    assert h.mp.track.call_args.args == (
        "alan_interview_started",
        SESSION_ID,
        {"user_id": USER_ID, "recording_started": True, "recording_ready": True, "dyte_meeting_id": "m1",
         "mode": "fresh"},
    )


def test_does_not_turn_a_token_reissue_failure_into_a_500_the_start_proceeds_with_token_none(h, caplog):
    h.session.load_for_candidate.return_value = _base_session(status=SessionStatus.READY.value, started_at=None)
    h.brain.start.return_value = {"stageId": "opening", "firstQuestion": FIRST_QUESTION}
    h.dyte.issue_participant_token.side_effect = RuntimeError("Request failed with status code 500")

    with caplog.at_level(logging.ERROR, logger="buddy.orchestrator_service"):
        result = h.orchestrator.start_interview(SESSION_ID, USER_ID)

    assert result["dyteAuthToken"] is None
    # The recording was already active, so the start still reports it.
    assert result["recordingStarted"] is True
    assert len(h.saved_turns) == 1
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "Dyte participant token" in errors[0].getMessage() and SESSION_ID in errors[0].getMessage()
    assert isinstance(errors[0].exc_info[1], RuntimeError)
    # Counted as media_failure_count{component="recording", stage="token"}.
    h.media_failure.assert_called_once_with(component="recording", stage="token", provider="dyte")


def test_token_reissue_failure_with_an_inactive_recorder_reports_recording_not_started(h):
    """`recordingStarted = recordingReady || dyteAuthToken !== null` — both false."""
    h.session.load_for_candidate.return_value = _base_session(status=SessionStatus.READY.value, started_at=None)
    h.brain.start.return_value = {"stageId": "opening", "firstQuestion": FIRST_QUESTION}
    h.dyte.issue_participant_token.side_effect = RuntimeError("boom")
    h.dyte.is_recording_active.return_value = False
    h.dyte.start_recording.return_value = {"recordingId": "r1"}
    h.dyte.wait_until_recording_active.return_value = False

    result = h.orchestrator.start_interview(SESSION_ID, USER_ID)

    assert result["dyteAuthToken"] is None and result["recordingStarted"] is False
    assert result["turn"]["sequenceNum"] == 1


def test_still_refuses_a_start_while_the_plan_is_being_generated_422_before_touching_anything(h):
    h.session.load_for_candidate.return_value = _base_session(
        status=SessionStatus.READY.value, started_at=None, plan_generation_status=PlanGenerationStatus.RUNNING.value
    )

    with pytest.raises(UnprocessableEntityError, match="still being prepared"):
        h.orchestrator.start_interview(SESSION_ID, USER_ID)
    assert h.saved_turns == []
    h.update_session.assert_not_called()
    h.dyte.issue_participant_token.assert_not_called()
    h.find_latest.assert_not_called()


def test_a_resume_is_still_refused_without_a_meeting(h):
    """The meeting guard runs for every mode (it sits before the token re-issue)."""
    h.session.load_for_candidate.return_value = _base_session(dyte_meeting_id=None)
    h.find_latest.return_value = SimpleNamespace(id="q1", sequence_num=1)
    with pytest.raises(Exception, match="Dyte meeting not initialized"):
        h.orchestrator.start_interview(SESSION_ID, USER_ID)
    h.audit.assert_not_called()


# ═══════════════════════ Part 2 — the same re-entry on a real database ═══════════════════════
class _Brain:
    def __init__(self) -> None:
        self.starts: list[str] = []

    def start(self, session_id):
        self.starts.append(session_id)
        return {"stageId": "opening", "firstQuestion": FIRST_QUESTION}


class _Mixpanel:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    def track(self, event, session_id, props=None):
        self.events.append((event, session_id, dict(props or {})))


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("buddy-start-interview")
    saved_env = {k: os.environ.get(k) for k in ("BUDDY_DATA_DIR", "BUDDY_TTS_PROVIDER")}
    os.environ.update(BUDDY_DATA_DIR=str(tmp), BUDDY_TTS_PROVIDER="browser")

    from sqlalchemy import create_engine

    import buddy.db as _db
    from buddy.config import get_properties

    get_properties.cache_clear()
    saved_engine = _db.engine
    engine = create_engine(
        f"sqlite:///{tmp / 'alan.db'}", future=True, connect_args={"check_same_thread": False, "timeout": 30}
    )
    _db.engine = engine
    _db.SessionLocal.configure(bind=engine)
    _db.init_db()
    saved_instances = dict(Container._instances)
    Container.reset()
    brain, mp = _Brain(), _Mixpanel()
    Container.set(BrainOrchestrator, brain)
    Container.set(BuddyMixpanelService, mp)
    try:
        yield SimpleNamespace(brain=brain, mp=mp, orchestrator=Container.get(OrchestratorService))
    finally:
        Container.reset()
        Container._instances.update(saved_instances)
        _db.engine = saved_engine
        _db.SessionLocal.configure(bind=saved_engine)
        engine.dispose()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_properties.cache_clear()


def _make_session(status: str, **kw) -> str:
    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewSession, BuddyInterviewState, BuddyProfileSnapshot

    sid = str(uuid.uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=USER_ID, source_types=[], raw_profile={}, checksum=uuid.uuid4().hex)
        s.add(snap)
        s.flush()
        s.add(
            BuddyInterviewSession(
                id=sid, user_id=USER_ID, profile_snapshot_id=snap.id, submit_id=1, track_challenge_id=1,
                status=status, **kw,
            )
        )
        s.add(BuddyInterviewState(session_id=sid, followup_per_stage={}, denied_targets=[], concerns=[]))
    meeting = Container.get(DyteService).create_meeting(sid)["meetingId"]
    with db_session() as s:
        s.get(BuddyInterviewSession, sid).dyte_meeting_id = meeting
    return sid


def _session(sid):
    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewSession

    with db_session() as s:
        return s.get(BuddyInterviewSession, sid)


def _turns(sid):
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewTurn

    with db_session() as s:
        return list(
            s.scalars(
                select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == sid).order_by(BuddyInterviewTurn.sequence_num)
            ).all()
        )


def _audits(sid):
    from sqlalchemy import literal_column, select

    from buddy.db import db_session
    from buddy.models.buddy.buddy_audit_log import BuddyAuditLog

    with db_session() as s:
        rows = s.scalars(
            select(BuddyAuditLog).where(BuddyAuditLog.session_id == sid).order_by(literal_column("rowid"))
        ).all()
        return [(r.action, r.payload, r.actor_type, r.actor_id) for r in rows]


def test_db_second_start_resumes_instead_of_inserting_a_second_turn_1(db):
    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewTurn

    sid = _make_session("ready", plan_generation_status="ready")
    first = db.orchestrator.start_interview(sid, USER_ID)
    started_at = _session(sid).started_at
    assert first["status"] == "in_progress" and first["turn"]["sequenceNum"] == 1 and started_at is not None
    assert db.brain.starts.count(sid) == 1

    # The candidate comes back through the launcher: the Ready screen calls /start again.
    time.sleep(0.01)
    again = db.orchestrator.start_interview(sid, USER_ID)

    assert again["status"] == "in_progress"
    assert again["turn"]["turnId"] == first["turn"]["turnId"] and again["turn"]["sequenceNum"] == 1
    assert again["turn"]["contentText"] == FIRST_QUESTION and again["turn"]["awaiting"] == "candidate_response"
    assert again["recordingStarted"] is True and again["dyteAuthToken"]
    assert len(_turns(sid)) == 1  # no second turn #1 (uq_turns_session_seq)
    assert _session(sid).started_at == started_at  # not overwritten
    assert db.brain.starts.count(sid) == 1  # the brain was not re-started
    actions = [a[0] for a in _audits(sid)]
    assert actions.count("session.interview_started") == 1 and actions.count("session.interview_resumed") == 1
    assert ("session.interview_started", {"firstPromptId": "brain_opening_primary", "mode": "fresh"}, "candidate",
            str(USER_ID)) in _audits(sid)
    assert ("session.interview_resumed", {"latestTurnId": first["turn"]["turnId"], "sequenceNum": 1,
                                         "recordingReady": True}, "candidate", str(USER_ID)) in _audits(sid)
    events = [e for e, s_, _ in db.mp.events if s_ == sid]
    assert events == ["alan_interview_started", "alan_interview_resumed"]

    # Mid-interview: an answer and the next question exist — the resume returns the LATEST question.
    with db_session() as s:
        s.add(BuddyInterviewTurn(id=str(uuid.uuid4()), session_id=sid, sequence_num=2, role="candidate",
                                content_text="Pune."))
        s.add(BuddyInterviewTurn(id="q-latest-" + sid[:8], session_id=sid, sequence_num=3, role="interviewer",
                                prompt_id="brain_employment0_primary", content_text="Tell me about Acme."))
    third = db.orchestrator.start_interview(sid, USER_ID)
    assert third["turn"]["turnId"] == "q-latest-" + sid[:8] and third["turn"]["sequenceNum"] == 3
    assert third["turn"]["promptId"] == "brain_employment0_primary"
    assert len(_turns(sid)) == 3 and _session(sid).started_at == started_at


def test_db_repair_creates_the_missing_turn_1_and_keeps_the_original_started_at(db):
    # An earlier /start flipped the status and then failed before the first turn was saved.
    sid = _make_session("in_progress", plan_generation_status="ready", started_at=ORIGINAL_STARTED_AT)
    assert _turns(sid) == []

    result = db.orchestrator.start_interview(sid, USER_ID)

    assert result["status"] == "in_progress" and result["turn"]["sequenceNum"] == 1
    (turn,) = _turns(sid)
    assert turn.role == "interviewer" and turn.content_text == FIRST_QUESTION
    assert _session(sid).started_at == ORIGINAL_STARTED_AT
    # Chapter offsets are measured from the ORIGINAL start, not from the repair.
    assert turn.episode_video_offset_ms is not None and turn.episode_video_offset_ms > 60_000
    assert ("session.interview_started", {"firstPromptId": "brain_opening_primary", "mode": "repair"}, "candidate",
            str(USER_ID)) in _audits(sid)
    # …and the next /start is a plain resume.
    again = db.orchestrator.start_interview(sid, USER_ID)
    assert again["turn"]["turnId"] == turn.id and len(_turns(sid)) == 1


def test_db_repair_without_any_started_at_falls_back_to_now(db):
    sid = _make_session("in_progress", plan_generation_status="ready")
    assert _session(sid).started_at is None
    db.orchestrator.start_interview(sid, USER_ID)
    assert _session(sid).started_at is not None and len(_turns(sid)) == 1


def test_db_terminal_sessions_are_still_refused(db):
    for status in ("processing", "completed", "abandoned", "failed"):
        sid = _make_session(status, plan_generation_status="ready")
        with pytest.raises(UnprocessableEntityError, match="Illegal session transition"):
            db.orchestrator.start_interview(sid, USER_ID)
        assert _turns(sid) == []


def test_db_token_reissue_failure_is_counted_and_does_not_fail_the_start(db, monkeypatch):
    from buddy import metrics

    key = "ve_alan_media_failure_count{component=recording,provider=dyte,stage=token}"
    before = metrics.snapshot()["counters"].get(key, 0)
    sid = _make_session("ready", plan_generation_status="ready")

    def boom(self, meeting_id, candidate):
        raise RuntimeError("token service down")

    monkeypatch.setattr(DyteService, "issue_participant_token", boom)
    result = db.orchestrator.start_interview(sid, USER_ID)

    assert result["dyteAuthToken"] is None and result["turn"]["sequenceNum"] == 1
    assert result["status"] == "in_progress"
    assert metrics.snapshot()["counters"].get(key, 0) == before + 1
