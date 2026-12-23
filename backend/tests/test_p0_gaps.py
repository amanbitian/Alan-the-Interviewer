"""PRD P0 gaps: report history, data retention and deletion, invite links,
expert agreement and fairness."""
from __future__ import annotations

import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from buddy import db
from buddy.assessment import calibration, history
from buddy.timeutil import utc_now


@pytest.fixture
def store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'p0.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    media = tmp_path / "media"
    media.mkdir()
    from buddy import privacy

    monkeypatch.setattr(privacy, "_media_root", lambda: media.resolve())
    monkeypatch.setattr(privacy, "_purge_plan_cache", lambda names: 0)
    yield SimpleNamespace(tmp=tmp_path, media=media)
    engine.dispose()


def _candidate(name: str = "Test Person") -> tuple[int, int]:
    from buddy.models.platform import DeveloperDetail, Dv2ChallengeSubmit, Dv2TrackChallenge, UserListV4

    with db.db_session() as s:
        u = UserListV4(email=f"{uuid.uuid4().hex[:8]}@example.test", full_name=name)
        s.add(u)
        s.flush()
        s.add(DeveloperDetail(user_id=u.id))
        sub = Dv2ChallengeSubmit(user_id=u.id, challenge_id=1, challenge_duration=30)
        s.add(sub)
        s.flush()
        tc = Dv2TrackChallenge(user_id=u.id, challenge_id=1, submit_id=sub.submit_id)
        s.add(tc)
        s.flush()
        return u.id, tc.track_challenge_id


def _session(user_id: int, tc_id: int, *, status: str = "completed", action: str = "proceed_to_next_stage",
             completed_days_ago: int = 0, report: dict | None = None) -> str:
    from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSession, BuddyInterviewTurn

    sid = str(uuid.uuid4())
    done = utc_now() - timedelta(days=completed_days_ago)
    with db.db_session() as s:
        s.add(BuddyInterviewSession(id=sid, user_id=user_id, profile_snapshot_id=str(uuid.uuid4()), track_challenge_id=tc_id,
                                   submit_id=1, status=status, interview_type="non_technical_authenticity_screen",
                                   recommended_action=action, completed_at=done, role_applied="Data Analyst"))
        s.flush()
        s.add(BuddyInterviewTurn(session_id=sid, sequence_num=1, role="interviewer", content_text="Tell me about your work."))
        s.add(BuddyInterviewTurn(session_id=sid, sequence_num=2, role="candidate", content_text="I build SQL reports."))
        if report is not None:
            s.add(BuddyFinalReport(session_id=sid, report=report))
    return sid


# ── report history ───────────────────────────────────────────────────────────
def test_rescoring_keeps_the_replaced_report(store):
    from buddy.models.buddy import BuddyFinalReport

    uid, tc = _candidate()
    sid = _session(uid, tc, report={"assessment": {"status": "complete", "policyVersion": "v2-lite-1"}, "score": 4})
    with db.db_session() as s:
        assert history.archive_reports(s, sid) == 1
        s.query(BuddyFinalReport).filter(BuddyFinalReport.session_id == sid).delete()
    with db.db_session() as s:
        assert history.archive_reports(s, sid) == 0            # nothing left: the second reset path is a no-op
    versions = history.list_versions(sid)
    assert [v["version"] for v in versions] == [1]
    assert versions[0]["recommendedAction"] == "proceed_to_next_stage" and versions[0]["status"] == "complete"
    assert versions[0]["report"]["score"] == 4 and history.version_count(sid) == 1


# ── deletion and retention ───────────────────────────────────────────────────
def test_deleting_a_candidate_removes_everything(store):
    from buddy.models.buddy import BuddyDeletionLog, BuddyInterviewSession, BuddyInterviewTurn
    from buddy.models.buddy.buddy_expert_rating import BuddyExpertRating
    from buddy.models.platform import DeveloperDetail, Dv2TrackChallenge, UserListV4
    from buddy import invites, privacy

    uid, tc = _candidate("Delete Me")
    keep_uid, keep_tc = _candidate("Keep Me")
    sid = _session(uid, tc, report={"x": 1})
    keep_sid = _session(keep_uid, keep_tc)
    (store.media / sid / "recording").mkdir(parents=True)
    (store.media / sid / "recording" / "a.webm").write_bytes(b"x")
    (store.media / "resumes" / str(uid)).mkdir(parents=True)
    (store.media / "resumes" / str(uid) / "cv.pdf").write_bytes(b"x")
    invites.create_invite(tc)
    calibration.save_rating(sid, "AB", {"recommendation": "advance"})

    out = privacy.delete_candidate(uid, actor_user_id=1)
    assert out["interviews"] == 1 and out["files"] == 2 and "Backups" in out["backupNote"]
    with db.db_session() as s:
        assert s.get(UserListV4, uid) is None
        assert s.scalars(select(DeveloperDetail).where(DeveloperDetail.user_id == uid)).first() is None
        assert s.scalars(select(Dv2TrackChallenge).where(Dv2TrackChallenge.user_id == uid)).first() is None
        assert s.get(BuddyInterviewSession, sid) is None
        assert not s.scalars(select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == sid)).all()
        assert not s.scalars(select(BuddyExpertRating).where(BuddyExpertRating.session_id == sid)).all()
        assert s.get(BuddyInterviewSession, keep_sid) is not None           # nobody else's data
        log = s.scalars(select(BuddyDeletionLog)).one()
        assert log.subject == f"candidate #{uid}" and "Delete Me" not in str(log.counts)
    assert not (store.media / sid).exists() and not (store.media / "resumes" / str(uid)).exists()


def test_retention_periods_apply_only_when_set(store, monkeypatch):
    from buddy.models.buddy import BuddyInterviewSession
    from buddy import privacy

    uid, tc = _candidate()
    old = _session(uid, tc, completed_days_ago=40)
    recent = _session(uid, tc, completed_days_ago=5)
    running = _session(uid, tc, status="in_progress", completed_days_ago=90)
    for sid in (old, recent):
        (store.media / sid).mkdir()
        (store.media / sid / "f.webm").write_bytes(b"x")
    assert privacy.purge_expired() == {"interviewsDeleted": 0, "mediaCleared": 0}      # nothing set: keep
    monkeypatch.setenv("BUDDY_RETENTION_MEDIA_DAYS", "30")
    assert privacy.purge_expired()["mediaCleared"] == 1
    assert not (store.media / old).exists() and (store.media / recent).exists()
    monkeypatch.setenv("BUDDY_RETENTION_INTERVIEW_DAYS", "30")
    assert privacy.purge_expired()["interviewsDeleted"] == 1
    with db.db_session() as s:
        assert s.get(BuddyInterviewSession, old) is None
        assert s.get(BuddyInterviewSession, recent) is not None and s.get(BuddyInterviewSession, running) is not None


# ── invite links ─────────────────────────────────────────────────────────────
def test_invite_link_gives_a_candidate_only_login(store):
    from buddy.api.auth import decode_token
    from buddy.errors import UnauthorizedError
    from buddy import invites

    uid, tc = _candidate("Invited Person")
    first = invites.create_invite(tc)
    assert first["path"].startswith(invites.INVITE_PATH) and first["state"] == "not opened"
    secret = first["path"][len(invites.INVITE_PATH):]
    r = invites.redeem(secret)
    claims = decode_token(r["token"])
    assert r["trackChallengeId"] == tc and claims["userId"] == uid and claims["admin"] is False
    assert invites.invite_status(tc)["state"] == "opened" and invites.invite_status(tc)["openCount"] == 1
    invites.redeem(secret)                                                  # reopening (resume) works
    second = invites.create_invite(tc)                                      # a new link revokes the old one
    with pytest.raises(UnauthorizedError):
        invites.redeem(secret)
    invites.revoke_invites(tc)
    with pytest.raises(UnauthorizedError):
        invites.redeem(second["path"][len(invites.INVITE_PATH):])
    with pytest.raises(UnauthorizedError):
        invites.redeem("not-a-real-link-at-all")


def test_expired_invite_is_refused(store, monkeypatch):
    from buddy.errors import UnauthorizedError
    from buddy.models.buddy.buddy_invite import BuddyInvite
    from buddy import invites

    _, tc = _candidate()
    link = invites.create_invite(tc)
    with db.db_session() as s:
        row = s.scalars(select(BuddyInvite)).one()
        row.expires_at = utc_now() - timedelta(minutes=1)
    with pytest.raises(UnauthorizedError, match="expired"):
        invites.redeem(link["path"][len(invites.INVITE_PATH):])
    assert invites.invite_status(tc)["state"] == "expired"


# ── expert agreement and fairness ────────────────────────────────────────────
def test_agreement_statistics():
    assert calibration.majority(["advance", "advance", "review"]) == "advance"
    assert calibration.majority(["advance", "do_not_advance"]) == "review"            # a tie: the middle answer
    assert calibration.cohen_kappa(["advance", "review"] * 5, ["advance", "review"] * 5) == 1.0
    assert calibration.cohen_kappa(["advance", "review", "advance", "review"], ["review", "advance", "review", "advance"]) < 0
    items = [
        {"buddy": {"recommendation": "advance", "overall": 4.0}, "experts": [{"recommendation": "advance", "overall": 4.0}], "groups": {}},
        {"buddy": {"recommendation": "do_not_advance", "overall": 2.0},
         "experts": [{"recommendation": "advance", "overall": 3.5}, {"recommendation": "advance", "overall": 4.5}], "groups": {}},
        {"buddy": {"recommendation": "review", "overall": None}, "experts": [{"recommendation": "review", "overall": 3}], "groups": {}},
    ]
    s = calibration.summarise(items)
    assert s["agreement"] == round(2 / 3, 3) and s["falseNonAdvance"] == 0.5 and s["expertAdvanceCases"] == 2
    assert s["confusion"]["advance"]["do_not_advance"] == 1 and s["overallMeanDiff"] == -1.0
    assert s["raterPairs"] == 1 and s["raterAgreement"] == 1.0


def test_ratings_are_validated_and_reported_by_group(store):
    from buddy.errors import BadRequestError
    from buddy.models.buddy import BuddyInterviewTurn

    uid, tc = _candidate()
    spoken = _session(uid, tc, action="proceed_to_next_stage", report={"assessment": {"status": "complete"}})
    typed = _session(uid, tc, action="recruiter_review", report={"assessment": {"status": "complete"}})
    with db.db_session() as s:
        for t in s.scalars(select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == typed, BuddyInterviewTurn.role == "candidate")):
            t.input_mode = "typed"
    with pytest.raises(BadRequestError):
        calibration.save_rating(spoken, "AB", {"recommendation": "maybe"})
    with pytest.raises(BadRequestError):
        calibration.save_rating(spoken, "", {"recommendation": "advance"})
    calibration.save_rating(spoken, "AB", {"recommendation": "advance", "overall": 4, "transcriptQuality": "accurate"})
    calibration.save_rating(spoken, "AB", {"recommendation": "advance", "overall": 5})       # same rater: replaced
    calibration.save_rating(typed, "AB", {"recommendation": "advance", "overall": 4, "transcriptQuality": "minor_errors"})
    material = calibration.blind_material(spoken)
    assert material["transcript"][1]["text"] == "I build SQL reports." and "report" not in material
    assert [q["ratings"] for q in calibration.queue("AB")] == [1, 1]
    rep = calibration.report()
    assert rep["summary"]["interviews"] == 2 and rep["summary"]["agreement"] == 0.5
    assert rep["verdict"] == "not enough rated interviews yet"
    groups = {g["group"]: g for g in rep["fairness"]["inputMode"]}
    assert groups["spoken"]["agreement"] == 1.0 and groups["typed"]["agreement"] == 0.0     # Buddy harsher on typed here
