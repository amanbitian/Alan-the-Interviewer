"""Scenario script for the stateful candidate-session services (run in a
subprocess by tests/test_session_orchestrator_scenarios.py so the temp SQLite
DB is bound before `buddy.db` is imported).

Covers SessionService, OrchestratorService (incl. answer continuation),
AbandonStaleSessionsService, LivenessService, FaceSnapshotService and
NetworkTelemetryService. The brain (BrainOrchestrator), Mixpanel, the
post-session queue, the prompt cache and the domain-track resolver are stubbed
through `Container.set`; AuditLogService, metrics, MediaService, DyteService
(local) and the DB are real. Every expected value is derived from the TS source.

Usage: python buddy_session_scenarios.py <tmpdir>  → prints a JSON
{scenario_name: "ok" | "<traceback>"} on the last stdout line.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import traceback
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

TMP = Path(sys.argv[1])
os.environ["BUDDY_DATABASE_URL"] = f"sqlite:///{TMP / 'alan.db'}"
os.environ["BUDDY_DATA_DIR"] = str(TMP)
os.environ["BUDDY_TTS_PROVIDER"] = "browser"
os.environ["BUDDY_STT_PROVIDER"] = "client"
os.environ.pop("BUDDY_TURN_DETECTION", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import literal_column, select  # noqa: E402

from buddy import metrics  # noqa: E402
from buddy.container import Container  # noqa: E402
from buddy.db import db_session, init_db  # noqa: E402
from buddy.errors import (  # noqa: E402
    BadRequestError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    UnprocessableEntityError,
)
from buddy.models.buddy import (  # noqa: E402
    BuddyInterviewSession,
    BuddyInterviewState,
    BuddyInterviewTurn,
    BuddyProfileSnapshot,
)
from buddy.models.buddy.buddy_audit_log import BuddyAuditLog  # noqa: E402
from buddy.models.buddy.buddy_media_artifact import BuddyMediaArtifact  # noqa: E402
from buddy.models.buddy.buddy_turn_evaluation import BuddyTurnEvaluation  # noqa: E402
from buddy.models.buddy.buddy_turn_state_snapshot import BuddyTurnStateSnapshot  # noqa: E402
from buddy.models.platform import DeveloperDetail, Dv2ChallengeSubmit, Dv2TrackChallenge, UserListV4  # noqa: E402
from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService  # noqa: E402
from buddy.services.buddy.brain.brain_errors import (  # noqa: E402
    BrainAttemptFailure,
    BrainUnavailableError,
    PlanUnavailableError,
)
from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator  # noqa: E402
from buddy.services.buddy.brain.prompts.version import PROMPT_VERSION, SCORER_PROMPT_VERSION  # noqa: E402
from buddy.services.buddy.constants import (  # noqa: E402
    BUDDY_CURRENT_INTERVIEW_TYPE,
    BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE,
    BUDDY_INTERVIEWER_UNAVAILABLE_REASON,
)
from buddy.services.buddy.domain_track_resolver import DomainTrackResolver  # noqa: E402
from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService  # noqa: E402
from buddy.services.buddy.prompt_selector_service import PromptSelectorService  # noqa: E402

init_db()

# ── stubs ────────────────────────────────────────────────────────────────────

EVENTS: list[tuple[str, str, dict]] = []
ENQUEUED: list[str] = []
INVALIDATED: list[str] = []


class FakeMixpanel:
    def track(self, event, session_id, props=None):
        EVENTS.append((event, session_id, dict(props or {})))


class FakePostSession:
    def enqueue(self, session_id):
        ENQUEUED.append(session_id)


class FakePrompts:
    def invalidate(self, session_id):
        INVALIDATED.append(session_id)


class FakeDomainTrack:
    result = None

    def resolve(self, track_challenge_id):
        return self.result


class FakeBrain:
    """Stands in for BrainOrchestrator. Behaviour knobs are reset per scenario."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.start_error = None
        self.preload_error = None
        self.advance_error = None
        self.next_question = "auto"
        self.branch = None
        self.is_wait = False
        self.complete = False
        self.eval_row = "auto"
        self.seen_stage_idx: list[int] = []
        self.seen_transcripts: list = []

    def start(self, session_id):
        if self.start_error:
            raise self.start_error
        return {"stageId": "opening", "firstQuestion": "Hi Alex, thanks for joining. Could you confirm the city you're currently based in?"}

    def preload(self, session_id):
        if self.preload_error:
            raise self.preload_error
        with db_session() as s:
            state = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id)).first()
        return {"plan": {"stages": [{"stageId": "opening"}]}, "state": state}

    def advance(self, args):
        state = args["preloadedState"]
        cand = args["candidateTurn"]
        self.seen_stage_idx.append(state.stage_idx)
        self.seen_transcripts.append(cand.content_text)
        if self.advance_error:
            raise self.advance_error
        # The real brain mutates the preloaded state in place.
        state.stage_idx = state.stage_idx + 1
        state.denied_targets = [*state.denied_targets, f"t{state.stage_idx}"]
        state.mode = "afterAnswer"
        cand.answer_classification = "specific"
        if self.eval_row == "auto":
            eval_row = BuddyTurnEvaluation(
                id=str(uuid.uuid4()), turn_id=cand.id, session_id=args["sessionId"],
                classification="specific", confidence=Decimal("0.90"), stage_id="opening",
            )
        else:
            eval_row = self.eval_row(cand) if callable(self.eval_row) else self.eval_row
        nq = f"Next after: {cand.content_text}" if self.next_question == "auto" else self.next_question
        return {
            "branchFired": self.branch,
            "dynamic": self.branch == "dynamic",
            "nextStageId": "s1" if nq else None,
            "classification": "specific",
            "isWait": self.is_wait,
            "interviewComplete": self.complete,
            "nextQuestion": nq,
            "persist": {"evalRow": eval_row, "state": state, "candidateTurn": cand},
        }


BRAIN = FakeBrain()
Container.set(BrainOrchestrator, BRAIN)
Container.set(BuddyMixpanelService, FakeMixpanel())
Container.set(PostSessionPipelineService, FakePostSession())
Container.set(PromptSelectorService, FakePrompts())
Container.set(DomainTrackResolver, FakeDomainTrack())

from buddy.services.buddy.abandon_stale_sessions_service import AbandonStaleSessionsService  # noqa: E402
from buddy.services.buddy.dyte_service import DyteService  # noqa: E402
from buddy.services.buddy.face_snapshot_service import FaceSnapshotService  # noqa: E402
from buddy.services.buddy.liveness_service import LivenessService  # noqa: E402
from buddy.services.buddy.network_telemetry_service import NetworkTelemetryService  # noqa: E402
from buddy.services.buddy.orchestrator_service import OrchestratorService  # noqa: E402
from buddy.services.buddy.session_service import SessionService  # noqa: E402

SVC = Container.get(SessionService)
ORCH = Container.get(OrchestratorService)
DYTE = Container.get(DyteService)

# ── fixtures ─────────────────────────────────────────────────────────────────

_uid = [100]


def new_user() -> int:
    _uid[0] += 1
    with db_session() as s:
        s.add(UserListV4(id=_uid[0], email=f"u{_uid[0]}@x.io", full_name=f"User {_uid[0]}"))
    return _uid[0]


def make_assignment(user_id: int, submit_user: int | None = None, submit_id: int | None = None):
    with db_session() as s:
        sub = Dv2ChallengeSubmit(user_id=submit_user if submit_user is not None else user_id, challenge_id=1)
        s.add(sub)
        s.flush()
        tc = Dv2TrackChallenge(user_id=user_id, challenge_id=1, submit_id=sub.submit_id if submit_id is None else submit_id)
        s.add(tc)
        s.flush()
        return tc.track_challenge_id, sub.submit_id


def make_session(user_id: int, status: str = "in_progress", **kw) -> str:
    sid = str(uuid.uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=user_id, source_types=[], raw_profile={}, checksum=uuid.uuid4().hex)
        s.add(snap)
        s.flush()
        values = dict(id=sid, user_id=user_id, profile_snapshot_id=snap.id, submit_id=1, track_challenge_id=1, status=status)
        values.update(kw)
        s.add(BuddyInterviewSession(**values))
        s.add(BuddyInterviewState(session_id=sid, followup_per_stage={}, denied_targets=[], concerns=[]))
    return sid


def load(sid: str) -> BuddyInterviewSession:
    with db_session() as s:
        return s.get(BuddyInterviewSession, sid)


def turns(sid: str) -> list[BuddyInterviewTurn]:
    with db_session() as s:
        return list(s.scalars(select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == sid).order_by(BuddyInterviewTurn.sequence_num)))


def state_of(sid: str) -> BuddyInterviewState:
    with db_session() as s:
        return s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == sid)).first()


def audits(sid: str) -> list[tuple]:
    with db_session() as s:
        rows = s.scalars(select(BuddyAuditLog).where(BuddyAuditLog.session_id == sid).order_by(literal_column("rowid"))).all()
        return [(r.action, r.payload, r.actor_type, r.actor_id) for r in rows]


def actions(sid: str) -> list[str]:
    return [a[0] for a in audits(sid)]


def events(sid: str) -> list[tuple[str, dict]]:
    return [(e, p) for e, s_, p in EVENTS if s_ == sid]


def counter(prefix: str) -> int:
    return sum(v for k, v in metrics.snapshot()["counters"].items() if k.startswith(prefix))


def raises(cls, fn, *args, match: str | None = None):
    try:
        fn(*args)
    except cls as err:
        msg = getattr(err, "message", str(err))
        if match is not None:
            assert match == msg, f"message {msg!r} != {match!r}"
        return err
    except Exception as err:  # noqa: BLE001
        raise AssertionError(f"expected {cls.__name__}, got {type(err).__name__}: {err}")
    raise AssertionError(f"expected {cls.__name__}, nothing raised")


def with_meeting(sid: str) -> str:
    meeting = DYTE.create_meeting(sid)["meetingId"]
    with db_session() as s:
        s.get(BuddyInterviewSession, sid).dyte_meeting_id = meeting
    return meeting


AUDIO = {"buffer": b"\x1aE\xdf\xa3fake-webm", "mimeType": "audio/webm;codecs=opus"}


def started_session(user: int) -> str:
    sid = make_session(user, "ready", plan_generation_status="ready")
    with_meeting(sid)
    ORCH.start_interview(sid, user)
    return sid


def _attempt(model: str, provider: str) -> BrainAttemptFailure:
    return BrainAttemptFailure(model=model, provider=provider, status=503, errorName="APIError", message="down")


SCENARIOS: dict = {}


def scenario(fn):
    SCENARIOS[fn.__name__] = fn
    return fn


# ═══════════════════════════ SessionService ══════════════════════════════════


@scenario
def scenario_create_session_guards():
    u = new_user()
    raises(BadRequestError, SVC.create_session, u, {"trackChallengeId": 1}, {}, match="Consent is required to start the Buddy interview.")
    raises(BadRequestError, SVC.create_session, u, {}, {"consentSigned": True},
           match="Either submitId or trackChallengeId is required to create a Buddy session.")
    raises(NotFoundError, SVC.create_session, u, {"trackChallengeId": 999999}, {"consentSigned": True},
           match="No track challenge found for track_challenge_id=999999")
    raises(NotFoundError, SVC.create_session, u, {"submitId": 999999}, {"consentSigned": True},
           match="No track challenge found for submit_id=999999")
    other = new_user()
    tc, _ = make_assignment(other)
    raises(ForbiddenError, SVC.create_session, u, {"trackChallengeId": tc}, {"consentSigned": True},
           match="You are not permitted to start a Buddy session for this submission.")
    tc0, _ = make_assignment(u, submit_id=0)
    raises(UnprocessableEntityError, SVC.create_session, u, {"trackChallengeId": tc0}, {"consentSigned": True},
           match="Track challenge has no associated submission yet — call load_problem first.")
    tc_missing, _ = make_assignment(u, submit_id=888888)
    raises(NotFoundError, SVC.create_session, u, {"trackChallengeId": tc_missing}, {"consentSigned": True},
           match="No challenge submission found for submit_id=888888")
    tc_wrong, _ = make_assignment(u, submit_user=other)
    raises(ForbiddenError, SVC.create_session, u, {"trackChallengeId": tc_wrong}, {"consentSigned": True})


@scenario
def scenario_create_session_success_and_idempotency():
    u = new_user()
    with db_session() as s:
        s.add(DeveloperDetail(user_id=u, resume="Resume text", years_of_experience=5, linkedin_url="https://li/x",
                              summary="Backend dev", parsed_resume_data="{}"))
    tc, sub = make_assignment(u)
    payload = {"consentSigned": True, "jobId": 77, "roleApplied": "Backend", "browserMetadata": {"ua": "x"}}
    session = SVC.create_session(u, {"trackChallengeId": tc}, payload)
    assert session.status == "created"
    assert session.plan_generation_status == "queued"
    assert session.consent_signed == 1
    assert session.interview_type == BUDDY_CURRENT_INTERVIEW_TYPE
    assert session.submit_id == sub and session.track_challenge_id == tc
    assert session.prompt_version == PROMPT_VERSION and session.scorer_prompt_version == SCORER_PROMPT_VERSION
    with db_session() as s:
        assert s.get(Dv2ChallengeSubmit, sub).job_id == 77
        snap = s.get(BuddyProfileSnapshot, session.profile_snapshot_id)
    # Platform fallback, TS order: resume, parsedResume ({} is truthy in JS →
    # forwarded and does not add a second 'resume'), linkedin, application_form.
    assert snap.source_types == ["resume", "linkedin", "application_form"], snap.source_types
    profile = snap.raw_profile
    assert profile["parsedResume"] == {}
    assert profile["applicationData"] == {"fullName": f"User {u}", "email": f"u{u}@x.io", "summary": "Backend dev",
                                          "yearsOfExperience": 5, "githubUrl": None}
    # Checksum = sha256(JSON.stringify({userId, profile})) — the TS literal string.
    expected_json = (
        '{"userId":%d,"profile":{"roleApplied":"Backend","resumeUrl":"Resume text","parsedResume":{},'
        '"linkedinUrl":"https://li/x","applicationData":{"fullName":"User %d","email":"u%d@x.io",'
        '"summary":"Backend dev","yearsOfExperience":5,"githubUrl":null}}}' % (u, u, u)
    )
    assert snap.checksum == hashlib.sha256(expected_json.encode()).hexdigest()
    created = [a for a in audits(session.id) if a[0] == "session.created"][0]
    assert created[1] == {"submitId": sub, "trackChallengeId": tc, "jobId": 77, "consentSigned": True,
                          "interviewType": BUDDY_CURRENT_INTERVIEW_TYPE, "domain": None, "application": None}
    assert created[2:] == ("candidate", str(u))
    assert events(session.id)[0] == ("alan_session_created", {
        "user_id": u, "track_challenge_id": tc, "submit_id": sub, "job_id": 77,
        "interview_type": BUDDY_CURRENT_INTERVIEW_TYPE, "domain": None, "application": None})
    # Same user + submit + snapshot, non-terminal → the existing row.
    again = SVC.create_session(u, {"submitId": sub}, payload)
    assert again.id == session.id
    # Terminal → a new session.
    with db_session() as s:
        s.get(BuddyInterviewSession, session.id).status = "abandoned"
    third = SVC.create_session(u, {"trackChallengeId": tc}, payload)
    assert third.id != session.id


@scenario
def scenario_get_status_plan_flags():
    u = new_user()
    expect = {"queued": (False, False), "running": (False, False), "ready": (True, False), "failed": (False, True), None: (True, False)}
    for status, (ready, failed) in expect.items():
        sid = make_session(u, "consent_pending", plan_generation_status=status)
        view = SVC.get_status(sid, u)
        assert (view["planReady"], view["planFailed"]) == (ready, failed), status
        assert view["planGenerationStatus"] == status
        assert view["reportAvailable"] is False
        assert view["interviewType"] == "non_technical_authenticity_screen"
    sid = make_session(u, "completed")
    assert SVC.get_status(sid, u)["reportAvailable"] is True


@scenario
def scenario_load_for_candidate_ownership():
    u = new_user()
    sid = make_session(u)
    raises(NotFoundError, SVC.load_for_candidate, "nope", u, match="Buddy session nope not found")
    raises(ForbiddenError, SVC.load_for_candidate, sid, u + 1000, match="You are not permitted to access this Buddy session.")
    for fn in (ORCH.submit_turn,):
        raises(ForbiddenError, fn, sid, u + 1000, "x", {})
    raises(ForbiddenError, ORCH.start_interview, sid, u + 1000)
    raises(ForbiddenError, ORCH.complete_interview, sid, u + 1000)
    raises(ForbiddenError, ORCH.leave_interview, sid, u + 1000)
    raises(ForbiddenError, ORCH.get_latest_interviewer_turn, sid, u + 1000)


@scenario
def scenario_record_consent():
    u = new_user()
    sid = make_session(u, "created")
    raises(BadRequestError, SVC.record_consent, sid, u, {"recordingConsent": False},
           match="Recording consent is required to proceed with the Buddy interview.")
    saved = SVC.record_consent(sid, u, {"recordingConsent": True, "biometricConsent": True}, {"ipAddress": "8.8.8.8" + "1" * 80})
    assert saved.status == "consent_pending"
    assert saved.recording_consent == 1 and saved.biometric_consent == 1
    assert saved.consent_text_version == "v1.0"
    assert saved.consent_ip_address == ("8.8.8.8" + "1" * 80)[:64]
    a = [x for x in audits(sid) if x[0] == "session.consent_recorded"][-1][1]
    assert a["reAcknowledged"] is False and a["recordingConsent"] is True and a["biometricConsent"] is True
    # Re-acknowledgement while ready: status does not roll back; text version kept as sent.
    with db_session() as s:
        s.get(BuddyInterviewSession, sid).status = "ready"
    saved = SVC.record_consent(sid, u, {"recordingConsent": True, "consentTextVersion": "v0.9"})
    assert saved.status == "ready" and saved.biometric_consent == 0 and saved.consent_text_version == "v0.9"
    assert saved.consent_ip_address is None
    assert [x for x in audits(sid) if x[0] == "session.consent_recorded"][-1][1]["reAcknowledged"] is True
    # Illegal from a terminal state.
    done = make_session(u, "completed")
    raises(UnprocessableEntityError, SVC.record_consent, done, u, {"recordingConsent": True},
           match="Illegal session transition: completed → consent_pending")
    # From preparing → allowed edge.
    prep = make_session(u, "preparing")
    assert SVC.record_consent(prep, u, {"recordingConsent": True}).status == "consent_pending"


@scenario
def scenario_mock_interview_records_but_does_not_count():
    # Mock interview: leaving the tab, fullscreen, switching windows and copy /
    # paste are allowed — recorded in the audit log, never counted.
    import buddy.mock_mode as mock_mode

    u = new_user()
    sid = make_session(u)
    real = mock_mode.is_mock_challenge
    mock_mode.is_mock_challenge = lambda tc: True
    try:
        SVC.record_proctoring_event(sid, u, "tab_switch")
        SVC.record_proctoring_event(sid, u, "fullscreen_exit")
        SVC.record_proctoring_event(sid, u, "paste", "120 characters")
        SVC.record_proctoring_event(sid, u, "window_blur", "window lost focus")
        SVC.record_proctoring_event(sid, u, "camera_disabled")
    finally:
        mock_mode.is_mock_challenge = real
    s = load(sid)
    assert (s.tab_switch_count, s.fullscreen_exit_count) == (None, None)
    assert audits(sid) == [
        ("session.tab_switch", {"mockInterview": True}, "candidate", str(u)),
        ("session.fullscreen_exit", {"mockInterview": True}, "candidate", str(u)),
        ("session.paste", {"mockInterview": True, "detail": "120 characters"}, "candidate", str(u)),
        ("session.window_blur", {"mockInterview": True, "detail": "window lost focus"}, "candidate", str(u)),
        ("session.camera_disabled", {}, "candidate", str(u)),
    ], audits(sid)


@scenario
def scenario_proctoring_counters():
    u = new_user()
    sid = make_session(u)
    SVC.record_proctoring_event(sid, u, "tab_switch")
    SVC.record_proctoring_event(sid, u, "tab_switch", "alt-tab")
    SVC.record_proctoring_event(sid, u, "fullscreen_exit")
    SVC.record_proctoring_event(sid, u, "camera_disabled", "")
    SVC.record_proctoring_event(sid, u, "connection_lost", "offline 3s")
    s = load(sid)
    assert (s.tab_switch_count, s.fullscreen_exit_count, s.external_screen_count) == (2, 1, None)
    assert audits(sid) == [
        ("session.tab_switch", {"count": 1}, "candidate", str(u)),
        ("session.tab_switch", {"count": 2, "detail": "alt-tab"}, "candidate", str(u)),
        ("session.fullscreen_exit", {"count": 1}, "candidate", str(u)),
        ("session.camera_disabled", {}, "candidate", str(u)),
        ("session.connection_lost", {"detail": "offline 3s"}, "candidate", str(u)),
    ], audits(sid)
    assert load(sid).status == "in_progress"


@scenario
def scenario_device_check():
    u = new_user()
    sid = make_session(u, "consent_pending")
    res = SVC.record_device_check(sid, u, {"browser": "Chrome", "cameraAvailable": False, "microphoneAvailable": True,
                                           "screenShareAvailable": False})
    assert res["ready"] is False and res["missing"] == ["camera", "screen_share"] and res["dyteAuthToken"] is None
    assert load(sid).status == "consent_pending"
    md = load(sid).device_metadata
    assert list(md.keys()) == ["browser", "os", "cameraAvailable", "cameraResolution", "microphoneAvailable",
                               "screenShareAvailable", "networkQuality", "recordedAt"]
    assert md["recordedAt"].endswith("Z") and len(md["recordedAt"]) == 24
    assert ("session.device_check_failed", {"missing": ["camera", "screen_share"]}, "candidate", str(u)) in audits(sid)
    assert ("alan_device_check_failed", {"user_id": u, "missing_permissions": ["camera", "screen_share"]}) in events(sid)
    # Undefined (absent) fields are dropped like JSON.stringify does.
    SVC.record_device_check(sid, u, {"cameraAvailable": False})
    assert "browser" not in load(sid).device_metadata and "microphoneAvailable" not in load(sid).device_metadata
    ok = {"browser": "Chrome", "cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True,
          "networkQuality": "good"}
    res = SVC.record_device_check(sid, u, ok)
    assert res["ready"] is True and res["missing"] == [] and res["dyteAuthToken"]
    s = load(sid)
    assert s.status == "ready" and s.dyte_meeting_id and s.dyte_room_name == f"buddy-{sid}"
    assert "session.device_check_passed" in actions(sid)
    # Re-run while ready is allowed (no transition assertion).
    assert SVC.record_device_check(sid, u, ok)["ready"] is True
    # Illegal from created.
    c = make_session(u, "created")
    raises(UnprocessableEntityError, SVC.record_device_check, c, u, ok, match="Illegal session transition: created → device_check")
    # Meeting set-up failure → status reverted to consent_pending, missing ['dyte_meeting'].
    f = make_session(u, "consent_pending")

    class Boom:
        def prepare_dyte_meeting(self, *a):
            raise RuntimeError("dyte down")

    Container.set(OrchestratorService, Boom())
    try:
        res = SVC.record_device_check(f, u, ok)
    finally:
        Container.set(OrchestratorService, ORCH)
    assert res["ready"] is False and res["missing"] == ["dyte_meeting"] and res["dyteAuthToken"] is None
    assert load(f).status == "consent_pending"
    assert ("buddy_dyte_setup_failed", {"user_id": u, "error": "dyte down"}) in events(f)


@scenario
def scenario_feedback_and_room_entered():
    u = new_user()
    sid = make_session(u, "completed")
    out = SVC.record_feedback(sid, u, {"rating": 4, "tags": ["clear", "fast"], "comment": ""})
    assert out["sessionId"] == sid and out["createdAt"].endswith("Z") and len(out["createdAt"]) == 24
    fb = [a for a in audits(sid) if a[0] == "session.feedback_submitted"][0][1]
    assert fb == {"feedbackId": out["feedbackId"], "rating": 4, "tagCount": 2, "hasComment": False}
    out2 = SVC.record_feedback(sid, u, {})
    assert [a for a in audits(sid) if a[0] == "session.feedback_submitted"][1][1]["tagCount"] == 0
    assert out2["feedbackId"] != out["feedbackId"]
    SVC.mark_room_entered(sid, u)
    SVC.mark_room_entered(sid, u)
    assert actions(sid).count("session.room_entered") == 1


@scenario
def scenario_abandon_paths():
    u = new_user()
    sid = make_session(u, "in_progress")
    saved = SVC.abandon_session(sid, u, "candidate_left", 4)
    assert saved.status == "abandoned"
    assert ("session.abandoned", {"reason": "candidate_left", "turn_count": 4}, "candidate", str(u)) in audits(sid)
    assert ("alan_interview_abandoned", {"reason": "candidate_left", "turn_count": 4}) in events(sid)
    done = make_session(u, "processing")
    raises(UnprocessableEntityError, SVC.abandon_session, done, u, "x", match="Illegal session transition: processing → abandoned")
    # Race: row moved on between load and write → no audit, returns the fresh row.
    raced = make_session(u, "in_progress")
    stale = load(raced)
    with db_session() as s:
        s.get(BuddyInterviewSession, raced).status = "completed"
    out = SVC.abandon_stale_session(stale, "timeout", 0)
    assert out.status == "completed" and "session.abandoned" not in actions(raced)


# ═══════════════════════════ OrchestratorService ═════════════════════════════


@scenario
def scenario_prepare_recording():
    u = new_user()
    sid = make_session(u, "consent_pending")
    raises(UnprocessableEntityError, ORCH.prepare_recording, sid, u,
           match="Cannot prepare recording while session is 'consent_pending' (expected ready).")
    r = make_session(u, "ready")
    try:
        ORCH.prepare_recording(r, u)
        raise AssertionError("expected plain Exception")
    except Exception as err:  # noqa: BLE001
        assert str(err) == "Dyte meeting not initialized — device check must complete first"
        assert not isinstance(err, (BadRequestError, UnprocessableEntityError))
    meeting = with_meeting(r)
    out = ORCH.prepare_recording(r, u)
    assert out == {"sessionId": r, "recordingReady": True}
    assert ("session.recording_prepared", {"recordingReady": True, "dyteMeetingId": meeting}, "candidate", str(u)) in audits(r)
    assert ("alan_recording_prepared", {"user_id": u, "recording_ready": True, "dyte_meeting_id": meeting}) in events(r)
    # Idempotent: already active → still true.
    assert ORCH.prepare_recording(r, u)["recordingReady"] is True


@scenario
def scenario_start_interview_gates():
    BRAIN.reset()
    u = new_user()
    cp = make_session(u, "consent_pending")
    raises(UnprocessableEntityError, ORCH.start_interview, cp, u, match="Illegal session transition: consent_pending → in_progress")
    for st in ("queued", "running"):
        sid = make_session(u, "ready", plan_generation_status=st)
        raises(UnprocessableEntityError, ORCH.start_interview, sid, u,
               match=f"Interview plan is still being prepared (status={st}). Please wait a few seconds and try again.")
    before = counter("ve_alan_interviewer_unavailable_count")
    failed = make_session(u, "ready", plan_generation_status="failed")
    err = raises(ServiceUnavailableError, ORCH.start_interview, failed, u, match=BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE)
    assert err.details == {"reason": BUDDY_INTERVIEWER_UNAVAILABLE_REASON, "phase": "plan"}
    assert counter("ve_alan_interviewer_unavailable_count") == before + 1
    assert load(failed).status == "ready"
    # Brain unavailable at start → generic 503, nothing started, MP event with models tried.
    BRAIN.start_error = BrainUnavailableError("m4_turn", [_attempt("m-a", "openai"),
                                                          _attempt("m-b", "anthropic")])
    sid = make_session(u, "ready", plan_generation_status="ready")
    with_meeting(sid)
    err = raises(ServiceUnavailableError, ORCH.start_interview, sid, u, match=BUDDY_INTERVIEWER_UNAVAILABLE_MESSAGE)
    assert err.details == {"reason": BUDDY_INTERVIEWER_UNAVAILABLE_REASON, "phase": "start"}
    assert ("alan_interviewer_unavailable", {"phase": "start", "call_type": "m4_turn", "models_tried": ["m-a", "m-b"]}) in events(sid)
    assert load(sid).status == "ready" and turns(sid) == []
    BRAIN.start_error = PlanUnavailableError(sid, "missing")
    raises(ServiceUnavailableError, ORCH.start_interview, sid, u)
    assert ("alan_interviewer_unavailable", {"phase": "start", "reason": "PlanUnavailableError"}) in events(sid)
    # Any other brain error propagates unchanged.
    BRAIN.start_error = KeyError("boom")
    raises(KeyError, ORCH.start_interview, sid, u)
    BRAIN.reset()
    # No meeting → plain Error AFTER the brain resolved the first question.
    nm = make_session(u, "ready", plan_generation_status="ready")
    try:
        ORCH.start_interview(nm, u)
        raise AssertionError("expected Exception")
    except Exception as e:  # noqa: BLE001
        assert str(e) == "Dyte meeting not initialized — device check must complete first"
    assert load(nm).status == "ready"


@scenario
def scenario_start_interview_success():
    BRAIN.reset()
    u = new_user()
    sid = make_session(u, "ready", plan_generation_status=None)
    meeting = with_meeting(sid)
    out = ORCH.start_interview(sid, u)
    assert out["sessionId"] == sid and out["status"] == "in_progress"
    assert out["recordingStarted"] is True and out["dyteAuthToken"]
    t = out["turn"]
    assert t["sequenceNum"] == 1 and t["role"] == "interviewer" and t["promptId"] == "brain_opening_primary"
    assert t["awaiting"] == "candidate_response" and t["isWait"] is False and t["ttsAudioUrl"] is None
    s = load(sid)
    assert s.status == "in_progress" and s.started_at is not None and s.started_at.microsecond % 1000 == 0
    row = turns(sid)[0]
    assert row.episode_label == "Q1: Hi Alex, thanks for joining. Could"
    assert row.episode_video_offset_ms is not None and row.episode_video_offset_ms >= 0
    # `mode` (fresh | resume | repair) — upstream's idempotent /start, Nov 2026.
    assert ("session.interview_started", {"firstPromptId": "brain_opening_primary", "mode": "fresh"},
            "candidate", str(u)) in audits(sid)
    assert ("alan_interview_started", {"user_id": u, "recording_started": True, "recording_ready": True,
                                       "dyte_meeting_id": meeting, "mode": "fresh"}) in events(sid)
    # A second /start on the in-progress session resumes at the same question:
    # no second turn #1, started_at untouched.
    again = ORCH.start_interview(sid, u)
    assert again["turn"]["turnId"] == t["turnId"] and again["status"] == "in_progress"
    assert len(turns(sid)) == 1 and load(sid).started_at == s.started_at
    assert any(a[0] == "session.interview_resumed" for a in audits(sid))
    latest = ORCH.get_latest_interviewer_turn(sid, u)
    assert latest["turnId"] == row.id and latest["awaiting"] == "candidate_response"


@scenario
def scenario_start_interview_prewarms_the_live_evaluator():
    """Local addition: /start (fresh AND resume) primes the evaluator prompt on
    the LLM server for the session's track, so the first answer is not
    evaluated against a cold prompt cache."""
    from buddy.services.buddy.brain import evaluator_warm_up

    BRAIN.reset()
    seen = []
    original = evaluator_warm_up.warm_up_evaluator
    evaluator_warm_up.warm_up_evaluator = lambda interview_type, track_challenge_id: seen.append(
        (interview_type, track_challenge_id)
    )
    try:
        u = new_user()
        sid = make_session(u, "ready", plan_generation_status=None)
        with_meeting(sid)
        ORCH.start_interview(sid, u)
        ORCH.start_interview(sid, u)  # resume
    finally:
        evaluator_warm_up.warm_up_evaluator = original
    s = load(sid)
    assert seen == [(s.interview_type, s.track_challenge_id)] * 2, seen


@scenario
def scenario_submit_utterance_hands_the_plan_vocabulary_to_speech_recognition():
    """Local addition: with BUDDY_WHISPER_VOCABULARY on, the names in the
    session's interview plan reach the recogniser as `hotwords`. Off (the
    default) the recogniser is called exactly as before."""
    from buddy.models.buddy import BuddyInterviewPlan
    from buddy.services.buddy import orchestrator_service as orch_module
    from buddy.services.buddy import speech_vocabulary
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    plan = {
        "candidateName": "Priya Raman",
        "stages": [
            {
                "stageId": "employment0",
                "stageType": "substantive",
                "primaryQuestion": "At Razorpay you ran the settlements service. Could you tell me about it?",
                "targetClaim": "Razorpay - tech lead for the settlements service (Go, PostgreSQL, Kafka).",
            }
        ],
    }
    with db_session() as s:
        row = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first()
        if row is None:
            s.add(BuddyInterviewPlan(session_id=sid, plan_json=plan, prompt_version="test", generated_at=datetime.utcnow()))
        else:
            row.plan_json = plan

    calls = []

    class _Stt:
        def transcribe(self, buffer, mime_type, **kw):
            calls.append(kw)
            return {"text": "We ran Kafka at Razorpay.", "provider": "whisper", "latencyMs": 5, "audioSeconds": 2.0}

    class _Speech:
        whisper_vocabulary = True

    class _Props:
        speech = _Speech()

    # The orchestrator resolves its recogniser from the container on every use.
    original_stt, original_props = Container.get(SpeechToTextService), speech_vocabulary.get_properties
    Container.set(SpeechToTextService, _Stt())
    try:
        # Off by default: the two-argument call, and no plan read for a hint.
        assert speech_vocabulary.vocabulary_for_session(sid) is None
        res = ORCH.submit_utterance(sid, u, AUDIO, {}, datetime.utcnow(), "browser text")
        assert res["transcript"] == "We ran Kafka at Razorpay." and calls == [{}], calls

        speech_vocabulary.get_properties = lambda: _Props()
        assert orch_module.vocabulary_for_session is speech_vocabulary.vocabulary_for_session
        hint = speech_vocabulary.vocabulary_for_session(sid)
        assert hint == "PostgreSQL, Razorpay, Go, Kafka", hint  # read from this session's plan row
        assert speech_vocabulary.vocabulary_for_session("no-such-session") is None
        ORCH.submit_utterance(sid, u, AUDIO, {}, datetime.utcnow(), "browser text")
        assert calls[1] == {"hotwords": hint}, calls
    finally:
        Container.set(SpeechToTextService, original_stt)
        speech_vocabulary.get_properties = original_props


@scenario
def scenario_submit_utterance_normal_turn():
    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    raises(BadRequestError, ORCH.submit_utterance, sid, u, {"buffer": b"", "mimeType": "audio/webm"}, {}, datetime.utcnow(), "x",
           match="Audio payload is empty")
    before_ok = counter("ve_alan_turn_count{outcome=success}")
    timing = {
        "ttsPlaybackStartedAt": "2026-10-30T10:00:00.000Z",
        "ttsPlaybackEndedAt": "2026-10-30T10:00:04.250Z",
        "candidateResponseStartedAt": "2026-10-30T10:00:05.000Z",
        "startedAt": "2026-10-30T09:59:59.000Z",
        "endedAt": "2026-10-30T10:00:20.500Z",
    }
    res = ORCH.submit_utterance(sid, u, AUDIO, timing, datetime(2026, 10, 30, 10, 0, 21), "  I live in Pune. ")
    assert res["transcript"] == "I live in Pune." and res["supersededPreviousAnswer"] is False
    nt = res["nextTurn"]
    assert nt["sequenceNum"] == 3 and nt["promptId"] == "brain_s1_primary" and nt["contentText"] == "Next after: I live in Pune."
    assert nt["awaiting"] == "candidate_response" and nt["isWait"] is False
    q1, a1, q2 = turns(sid)
    assert q1.tts_delivery_ms == 4250
    assert q1.tts_playback_started_at == datetime(2026, 10, 30, 10, 0, 0)
    assert a1.role == "candidate" and a1.sequence_num == 2
    assert a1.candidate_response_started_at == datetime(2026, 10, 30, 10, 0, 5) == a1.started_at
    assert a1.answer_duration_ms == 15500 and a1.response_start_latency_ms == 750
    assert a1.answer_classification == "specific" and a1.brain_processing_duration_ms is not None
    assert q2.utterance_start == datetime(2026, 10, 30, 10, 0, 21)
    with db_session() as s:
        assert s.scalars(select(BuddyTurnEvaluation).where(BuddyTurnEvaluation.turn_id == a1.id)).first() is not None
        snap = s.scalars(select(BuddyTurnStateSnapshot).where(BuddyTurnStateSnapshot.candidate_turn_id == a1.id)).first()
    # Snapshot = the state BEFORE the advance (camelCase keys, TS property names).
    assert snap.state_json["stageIdx"] == 0 and snap.state_json["deniedTargets"] == [] and snap.state_json["mode"] == "waitingForAnswer"
    assert state_of(sid).stage_idx == 1
    assert ("alan_turn_completed", {"turn_number": 2, "classification": "specific", "answer_duration_ms": 15500}) in events(sid)
    assert counter("ve_alan_turn_count{outcome=success}") == before_ok + 1
    # Fire-and-forget audio upload patches THIS candidate turn by id.
    for _ in range(50):
        path = next(t for t in turns(sid) if t.id == a1.id).audio_gcs_path
        if path:
            break
        time.sleep(0.05)
    assert path and path.startswith(f"{sid}/utterances/") and path.endswith(".webm"), path
    assert (TMP / "media" / path).read_bytes() == AUDIO["buffer"]
    # candidateStartedAt falls back to timing.startedAt when no candidateResponseStartedAt.
    ORCH.submit_utterance(sid, u, AUDIO, {"startedAt": "2026-10-30T10:01:00.000Z", "endedAt": "2026-10-30T10:01:02.000Z"},
                          datetime.utcnow(), "")
    a2 = turns(sid)[3]
    assert a2.content_text == "" and a2.answer_duration_ms == 2000 and a2.response_start_latency_ms is None
    assert turns(sid)[2].tts_delivery_ms is None  # no TTS timing sent → interviewer turn untouched


@scenario
def scenario_submit_turn_and_status_guard():
    BRAIN.reset()
    u = new_user()
    sid = make_session(u, "ready")
    raises(UnprocessableEntityError, ORCH.submit_turn, sid, u, "x", {}, match="Cannot submit a turn while session is ready")
    raises(UnprocessableEntityError, ORCH.submit_utterance, sid, u, AUDIO, {}, datetime.utcnow(), "x",
           match="Cannot submit a turn while session is ready")
    sid = started_session(u)
    # submitTurn: candidateStartedAt ONLY from candidateResponseStartedAt (no startedAt fallback).
    out = ORCH.submit_turn(sid, u, None, {"startedAt": "2026-10-30T10:00:00.000Z", "endedAt": "2026-10-30T10:00:03.000Z"})
    a = turns(sid)[1]
    assert a.content_text is None and a.started_at is None and a.answer_duration_ms is None
    assert out["nextTurn"]["sequenceNum"] == 3
    # Interviewer turn of a submitTurn has no utteranceStart? → TS passes new Date().
    assert turns(sid)[2].utterance_start is not None


@scenario
def scenario_brain_variants_prompt_ids_and_flags():
    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    BRAIN.branch = "dynamic"
    assert ORCH.submit_turn(sid, u, "a", {})["nextTurn"]["promptId"] == "brain_s1_dynamic"
    BRAIN.branch = "tooGeneric"
    BRAIN.is_wait = True
    nt = ORCH.submit_turn(sid, u, "b", {})["nextTurn"]
    assert nt["promptId"] == "brain_s1_tooGeneric" and nt["isWait"] is True
    BRAIN.branch = None
    BRAIN.is_wait = False
    BRAIN.complete = True
    assert ORCH.submit_turn(sid, u, "c", {})["nextTurn"]["awaiting"] == "interview_complete"
    # Evaluation row absent (meta turn) still persists the candidate turn + state.
    BRAIN.complete = False
    BRAIN.eval_row = None
    ORCH.submit_turn(sid, u, "e", {})
    assert turns(sid)[-2].content_text == "e"
    # No next question → nextTurn null, no interviewer turn inserted.
    BRAIN.eval_row = "auto"
    BRAIN.next_question = None
    n_before = len(turns(sid))
    out = ORCH.submit_turn(sid, u, "d", {})
    assert out == {"nextTurn": None, "candidateTurnId": turns(sid)[-1].id}, out
    assert len(turns(sid)) == n_before + 1 and turns(sid)[-1].role == "candidate"
    # TS-faithful edge: the candidate sequence is derived from the last
    # INTERVIEWER turn, so another submit after a terminal (no-question) turn
    # collides on uq_turns_session_seq. With no eval row that is not the
    # dup-eval replay path, so the error propagates (TS: ER_DUP_ENTRY && evalRow
    # === null → rethrow).
    BRAIN.eval_row = None
    from sqlalchemy.exc import IntegrityError

    raises(IntegrityError, ORCH.submit_turn, sid, u, "again", {})
    assert len(turns(sid)) == n_before + 1


@scenario
def scenario_brain_unavailable_mid_turn_persists_nothing():
    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    before = counter("ve_alan_turn_count{outcome=failure}")
    BRAIN.advance_error = BrainUnavailableError("m4_turn", [_attempt("m-a", "openai")])
    err = raises(ServiceUnavailableError, ORCH.submit_utterance, sid, u, AUDIO, {}, datetime.utcnow(), "hello")
    assert err.details == {"reason": BUDDY_INTERVIEWER_UNAVAILABLE_REASON, "phase": "turn"}
    assert len(turns(sid)) == 1 and state_of(sid).stage_idx == 0
    assert counter("ve_alan_turn_count{outcome=failure}") == before + 1
    # Preload failure (no plan) → same mapping.
    BRAIN.reset()
    BRAIN.preload_error = PlanUnavailableError(sid, "missing")
    raises(ServiceUnavailableError, ORCH.submit_turn, sid, u, "x", {})
    # A non-brain error propagates unchanged.
    BRAIN.reset()
    BRAIN.advance_error = ValueError("bug")
    raises(ValueError, ORCH.submit_turn, sid, u, "x", {})
    assert len(turns(sid)) == 1


@scenario
def scenario_duplicate_eval_row_replay_path():
    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    ORCH.submit_turn(sid, u, "first", {})
    first_answer = turns(sid)[1]
    n = len(turns(sid))
    snaps_before = _snap_count(sid)
    # Replay: the eval row collides on uq_turn_eval → state + TTS timing land,
    # INSERTs skipped, no new snapshot; the view is still returned.
    BRAIN.eval_row = lambda cand: BuddyTurnEvaluation(id=str(uuid.uuid4()), turn_id=first_answer.id, session_id=sid,
                                                     classification="specific", confidence=Decimal("0.5"), stage_id="x")
    out = ORCH.submit_turn(sid, u, "replayed", {})
    assert out["nextTurn"] is not None
    assert len(turns(sid)) == n and _snap_count(sid) == snaps_before
    assert state_of(sid).stage_idx == 2  # state persisted on the retry
    # A non-duplicate integrity error is NOT treated as a replay.
    BRAIN.eval_row = lambda cand: BuddyTurnEvaluation(id=str(uuid.uuid4()), turn_id=cand.id, session_id=sid,
                                                     classification=None, confidence=Decimal("0.5"), stage_id="x")
    from sqlalchemy.exc import IntegrityError

    raises(IntegrityError, ORCH.submit_turn, sid, u, "bad", {})
    assert len(turns(sid)) == n


def _snap_count(sid):
    with db_session() as s:
        return len(s.scalars(select(BuddyTurnStateSnapshot).where(BuddyTurnStateSnapshot.session_id == sid)).all())


@scenario
def scenario_answer_continuation_supersede():
    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    q1 = turns(sid)[0]
    ORCH.submit_utterance(sid, u, AUDIO, {"candidateResponseStartedAt": "2026-10-30T10:00:05.000Z"}, datetime.utcnow(),
                          "I was a backend engineer")
    q1_, a1, q2 = turns(sid)
    assert state_of(sid).stage_idx == 1
    res = ORCH.submit_utterance(sid, u, AUDIO, {"candidateResponseStartedAt": "2026-10-30T10:00:30.000Z"}, datetime.utcnow(),
                                "at Acme for 3 years.", {"supersedesAnswerToTurnId": q1.id})
    assert res["supersededPreviousAnswer"] is True
    assert res["transcript"] == "I was a backend engineer at Acme for 3 years."
    # The brain saw the restored (pre-first-advance) state on the re-advance.
    assert BRAIN.seen_stage_idx == [0, 0], BRAIN.seen_stage_idx
    rows = turns(sid)
    assert [r.sequence_num for r in rows] == [1, 2, 3]
    assert a1.id not in {r.id for r in rows} and q2.id not in {r.id for r in rows}
    merged = rows[1]
    assert merged.content_text == "I was a backend engineer at Acme for 3 years."
    # The answer started when the candidate FIRST spoke.
    assert merged.candidate_response_started_at == datetime(2026, 10, 30, 10, 0, 5)
    with db_session() as s:
        assert s.scalars(select(BuddyTurnEvaluation).where(BuddyTurnEvaluation.turn_id == a1.id)).first() is None
        assert s.scalars(select(BuddyTurnStateSnapshot).where(BuddyTurnStateSnapshot.candidate_turn_id == a1.id)).first() is None
    assert state_of(sid).stage_idx == 1 and state_of(sid).denied_targets == ["t1"]
    cont = [a for a in audits(sid) if a[0] == "turn.answer_continued"][0][1]
    assert cont == {"interviewerTurnId": q1.id, "supersededCandidateTurnId": a1.id, "previousTranscript": "I was a backend engineer",
                    "unaskedInterviewerTurnId": q2.id, "unaskedQuestionText": q2.content_text}


@scenario
def scenario_answer_continuation_not_applied():
    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    q1 = turns(sid)[0]
    # Nothing answered yet → plan declines, submitted as a normal turn.
    res = ORCH.submit_utterance(sid, u, AUDIO, {}, datetime.utcnow(), "hello", {"supersedesAnswerToTurnId": q1.id})
    assert res["supersededPreviousAnswer"] is False and res["transcript"] == "hello"
    na = [a for a in audits(sid) if a[0] == "turn.continuation_not_applied"][0][1]
    assert na == {"interviewerTurnId": q1.id, "reason": f"no answer has been recorded for turn {q1.id} yet"}
    # Answer exists but no snapshot row → reason no_state_snapshot.
    q2 = turns(sid)[2]
    ORCH.submit_turn(sid, u, "answer two", {})
    a2 = turns(sid)[3]
    with db_session() as s:
        s.query(BuddyTurnStateSnapshot).filter(BuddyTurnStateSnapshot.candidate_turn_id == a2.id).delete()
    res = ORCH.submit_utterance(sid, u, AUDIO, {}, datetime.utcnow(), "more", {"supersedesAnswerToTurnId": q2.id})
    assert res["supersededPreviousAnswer"] is False and res["transcript"] == "more"
    assert [a for a in audits(sid) if a[0] == "turn.continuation_not_applied"][1][1] == {
        "interviewerTurnId": q2.id, "reason": "no_state_snapshot"}
    # Interview moved on → declined with the TS reason text.
    ORCH.submit_turn(sid, u, "x", {})
    res = ORCH.submit_utterance(sid, u, AUDIO, {}, datetime.utcnow(), "late", {"supersedesAnswerToTurnId": q1.id})
    assert res["supersededPreviousAnswer"] is False
    reason = [a for a in audits(sid) if a[0] == "turn.continuation_not_applied"][-1][1]["reason"]
    # Only the 8-turn tail is fetched; q1 may already be outside it.
    assert reason.startswith("interview has moved on") or reason.startswith(f"interviewer turn {q1.id} is not in"), reason


@scenario
def scenario_complete_interview():
    BRAIN.reset()
    u = new_user()
    r = make_session(u, "ready")
    raises(UnprocessableEntityError, ORCH.complete_interview, r, u, match="Illegal session transition: ready → processing")
    sid = started_session(u)
    meeting = load(sid).dyte_meeting_id
    with db_session() as s:
        s.get(BuddyInterviewSession, sid).started_at = datetime.utcnow() - timedelta(seconds=90, milliseconds=600)
    out = ORCH.complete_interview(sid, u)
    assert out == {"sessionId": sid, "status": "processing"}
    s = load(sid)
    assert s.status == "processing" and s.completed_at is not None and s.duration_seconds in (91, 92), s.duration_seconds
    assert DYTE.is_recording_active(meeting) is False
    assert ENQUEUED[-1] == sid and INVALIDATED[-1] == sid
    assert ("session.interview_completed", None, "candidate", str(u)) in audits(sid)
    assert ("alan_interview_completed", {"user_id": u, "duration_seconds": s.duration_seconds}) in events(sid)
    # Never started → durationSeconds stays whatever the row holds (not written).
    ns = make_session(u, "in_progress", duration_seconds=None)
    ORCH.complete_interview(ns, u)
    assert load(ns).duration_seconds is None
    latest = ORCH.get_latest_interviewer_turn(ns, u)
    assert latest is None


@scenario
def scenario_leave_interview():
    BRAIN.reset()
    u = new_user()
    p = make_session(u, "processing")
    assert ORCH.leave_interview(p, u) == {"sessionId": p, "status": "processing", "abandoned": False}
    assert load(p).status == "processing" and "session.abandoned" not in actions(p)
    sid = started_session(u)
    ORCH.submit_turn(sid, u, "a", {})
    meeting = load(sid).dyte_meeting_id
    out = ORCH.leave_interview(sid, u, "tab_closed")
    assert out == {"sessionId": sid, "status": "abandoned", "abandoned": True}
    assert DYTE.is_recording_active(meeting) is False
    assert ("session.abandoned", {"reason": "tab_closed", "turn_count": 3}, "candidate", str(u)) in audits(sid)
    # Idempotent second call.
    assert ORCH.leave_interview(sid, u)["abandoned"] is False
    # Default reason.
    sid2 = started_session(u)
    ORCH.leave_interview(sid2, u)
    assert ("session.abandoned", {"reason": "candidate_left", "turn_count": 1}, "candidate", str(u)) in audits(sid2)


@scenario
def scenario_latest_turn_after_completion():
    BRAIN.reset()
    u = new_user()
    sid = started_session(u)
    ORCH.submit_turn(sid, u, "a", {})
    with db_session() as s:
        s.get(BuddyInterviewSession, sid).status = "completed"
    v = ORCH.get_latest_interviewer_turn(sid, u)
    assert v["sequenceNum"] == 3 and v["awaiting"] == "interview_complete"


# ═══════════════════════════ AbandonStaleSessionsService ═════════════════════


@scenario
def scenario_abandon_stale_sessions():
    u = new_user()
    now = datetime.utcnow()
    old = make_session(u, "in_progress", created_at=now - timedelta(hours=25))
    edge = make_session(u, "in_progress", created_at=now - timedelta(hours=24) + timedelta(seconds=5))
    fresh = make_session(u, "in_progress", created_at=now - timedelta(hours=2))
    old_ready = make_session(u, "ready", created_at=now - timedelta(days=3))
    with db_session() as s:
        s.add(BuddyInterviewTurn(id=str(uuid.uuid4()), session_id=old, sequence_num=1, role="interviewer", content_text="q"))
    svc = AbandonStaleSessionsService()
    n = svc.abandon_stale_in_progress_sessions(now)
    assert n >= 1
    assert load(old).status == "abandoned"
    assert ("session.abandoned", {"reason": "timeout", "turn_count": 1}, "system", None) in audits(old)
    assert load(edge).status == "in_progress" and load(fresh).status == "in_progress" and load(old_ready).status == "ready"
    assert svc.abandon_stale_in_progress_sessions(now) == 0


@scenario
def scenario_stale_sweep_measures_from_last_turn_in_improved_mode():
    # offline_plan 1.3: a session created long ago but answered recently is
    # not stale; one with no turn for 24 h still is.
    import os
    from buddy import config

    os.environ["BUDDY_FIDELITY_MODE"] = "improved"
    config.get_properties.cache_clear()
    try:
        u = new_user()
        now = datetime.utcnow()
        active = make_session(u, "in_progress", created_at=now - timedelta(hours=30))
        idle = make_session(u, "in_progress", created_at=now - timedelta(hours=30))
        with db_session() as s:
            s.add(BuddyInterviewTurn(id=str(uuid.uuid4()), session_id=active, sequence_num=1, role="interviewer",
                                    content_text="q", created_at=now - timedelta(hours=1)))
            s.add(BuddyInterviewTurn(id=str(uuid.uuid4()), session_id=idle, sequence_num=1, role="interviewer",
                                    content_text="q", created_at=now - timedelta(hours=26)))
        AbandonStaleSessionsService().abandon_stale_in_progress_sessions(now)
        assert load(active).status == "in_progress"
        assert load(idle).status == "abandoned"
    finally:
        os.environ["BUDDY_FIDELITY_MODE"] = "production"
        config.get_properties.cache_clear()


# ═══════════════════════════ Liveness / snapshots / telemetry ═════════════════


@scenario
def scenario_liveness_records():
    u = new_user()
    sid = make_session(u)
    svc = LivenessService()
    r = svc.record_challenge(sid, {"challengeType": "periodic", "clientResult": {"detected": True, "confidence": 0.0625, "framing": "ok"}})
    assert r.outcome == "detected" and Decimal(str(r.confidence)) == Decimal("0.063")  # JS toFixed rounds the exact tie up
    assert r.raw_signal == {"clientResult": {"detected": True, "confidence": 0.0625, "framing": "ok"}}
    r2 = svc.record_challenge(sid, {"challengeType": "identity"})
    assert r2.outcome == "not_detected" and r2.confidence is None and r2.prompt_id is None
    assert r2.raw_signal == {"clientResult": None}


@scenario
def scenario_face_snapshots():
    u = new_user()
    sid = make_session(u)
    svc = FaceSnapshotService()
    raises(BadRequestError, svc.record_snapshot, sid, {"buffer": b"x", "mimeType": "image/gif"}, match="Unsupported snapshot mime type: image/gif")
    a = svc.record_snapshot(sid, {"buffer": b"jpegbytes", "mimeType": "image/jpeg", "capturedAt": datetime(2026, 10, 30, 10, 0, 0, 123456)})
    assert a.sequence_num == 1 and a.type == "snapshot" and a.size_bytes == 9 and a.liveness_result_id is None
    assert a.gcs_path.startswith(f"{sid}/face_snapshots/1793354400123-") and a.gcs_path.endswith(".jpg"), a.gcs_path
    b = svc.record_snapshot(sid, {"buffer": b"p", "mimeType": "image/png", "livenessResultId": "lr-1"})
    assert b.sequence_num == 2 and b.liveness_result_id == "lr-1"
    with db_session() as s:
        for i in range(118):
            s.add(BuddyMediaArtifact(id=str(uuid.uuid4()), session_id=sid, type="snapshot", gcs_bucket="local",
                                    gcs_path=f"x{i}", mime_type="image/png", size_bytes=1, sequence_num=3 + i))
    raises(BadRequestError, svc.record_snapshot, sid, {"buffer": b"x", "mimeType": "image/webp"},
           match="Face snapshot limit reached for this session")


@scenario
def scenario_network_telemetry():
    u = new_user()
    sid = make_session(u)
    svc = NetworkTelemetryService()
    raises(ForbiddenError, svc.record_reading, sid, u + 1, {"downloadMbps": 1})
    svc.record_reading(sid, u, {"downloadMbps": 10.5, "pingMs": 20})
    svc.record_environment(sid, u, {"macAddress": "aa:bb", "networkType": "wifi"}, {"ipAddress": "8.8.8.8"})
    svc.record_reading(sid, u, {"downloadMbps": 9})
    assert load(sid).network_telemetry == {
        "readings": [{"downloadMbps": 10.5, "pingMs": 20}, {"downloadMbps": 9}],
        "ipAddress": "8.8.8.8", "macAddress": "aa:bb", "isVpnDetected": None, "networkType": "wifi",
    }
    s2 = make_session(u)
    svc.record_environment(s2, u, {}, {"ipAddress": None})
    assert load(s2).network_telemetry == {"readings": [], "ipAddress": None, "macAddress": None, "isVpnDetected": None, "networkType": None}
    assert len(svc.probe_download_payload(10)) == 10
    assert len(svc.probe_download_payload(10**9)) == 256 * 1024
    assert svc.probe_download_payload(-5) == b"" and svc.probe_download_payload(0) == b""


# ── runner ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    results = {}
    for name, fn in SCENARIOS.items():
        try:
            fn()
            results[name] = "ok"
        except Exception:  # noqa: BLE001
            results[name] = traceback.format_exc()
    print("\n" + json.dumps(results))
