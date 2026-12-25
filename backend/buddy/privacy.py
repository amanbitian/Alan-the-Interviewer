"""Local addition — candidate data retention and deletion (PRD gap 3).

* `delete_candidate(user_id)` removes everything Buddy holds about one candidate:
  their interviews (every table keyed by `session_id`, found from the schema,
  so a new table is covered without a change here), the session media folders
  (recordings, Buddy's audio, face snapshots), assignments and their settings,
  profile snapshots, login credentials, the uploaded résumé and avatar, what
  Buddy remembers (profile, events, facts, notes, Pre Buddy plans), the résumé
  workspace,
  cached interview plans that name them, and the candidate record itself.
* `purge_expired()` runs once a day (queues janitor):
    BUDDY_RETENTION_MEDIA_DAYS      recordings, audio and snapshots of interviews
                                   that ended more than N days ago (scores and
                                   transcripts stay)
    BUDDY_RETENTION_INTERVIEW_DAYS  whole interviews (everything above) older
                                   than N days
  0 or unset = keep (the default; nothing is deleted until a period is chosen).
* Every deletion is written to `alan_deletion_log`: what kind, which ids, how
  many rows and files, who asked — never names or content.

Backups made before a deletion still hold the data until they expire
(BUDDY_BACKUP_RETENTION_DAYS); the API and the page say so.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import delete, select

from buddy.db import Base, db_session
from buddy.models.buddy.buddy_deletion_log import BuddyDeletionLog
from buddy.timeutil import utc_now

logger = logging.getLogger("buddy.privacy")


def _days(name: str) -> int:
    try:
        return max(0, int(os.environ.get(name) or 0))
    except ValueError:
        return 0


def settings() -> dict[str, Any]:
    from buddy.config import get_properties

    return {
        "mediaDays": _days("BUDDY_RETENTION_MEDIA_DAYS"),
        "interviewDays": _days("BUDDY_RETENTION_INTERVIEW_DAYS"),
        "llmLogDays": _days("BUDDY_LLM_LOG_RETENTION_DAYS") or 30,
        "backupDays": get_properties().backup_retention_days,
    }


# ── pieces ───────────────────────────────────────────────────────────────────
def _session_tables() -> list[Any]:
    import buddy.models.buddy  # noqa: F401 - register every table
    import buddy.tech.models  # noqa: F401

    return [t for t in Base.metadata.sorted_tables
            if "session_id" in t.columns and t.name not in ("alan_interview_sessions", "alan_deletion_log")]


def _media_root() -> Path:
    from buddy.config import get_properties

    return Path(get_properties().media_dir).resolve()


def _remove(path: Path) -> int:
    """Delete a file or folder under the media root; returns files removed."""
    root = _media_root()
    try:
        path = path.resolve()
    except OSError:
        return 0
    if path == root or root not in path.parents or not path.exists():
        return 0
    if path.is_file():
        path.unlink()
        return 1
    n = sum(1 for p in path.rglob("*") if p.is_file())
    shutil.rmtree(path, ignore_errors=True)
    return n


def _delete_session_rows(s: Any, session_ids: list[str]) -> int:
    from buddy.models.buddy import BuddyInterviewSession

    if not session_ids:
        return 0
    rows = 0
    for table in reversed(_session_tables()):
        rows += s.execute(delete(table).where(table.c.session_id.in_(session_ids))).rowcount or 0
    rows += s.execute(delete(BuddyInterviewSession).where(BuddyInterviewSession.id.in_(session_ids))).rowcount or 0
    return rows


def _purge_plan_cache(names: list[str]) -> int:
    """Cached plans are keyed by a hash; remove the ones that name the candidate."""
    from buddy.config import get_properties

    names = [n.strip() for n in names if n and len(n.strip()) >= 3]
    folder = Path(get_properties().data_dir) / "plan-cache"
    if not names or not folder.is_dir():
        return 0
    removed = 0
    for f in folder.glob("*.json"):
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        if any(n in text for n in names):
            f.unlink(missing_ok=True)
            removed += 1
    return removed


def _log(kind: str, subject: str, counts: dict[str, int], actor: Optional[int], session_id: Optional[str] = None) -> None:
    with db_session() as s:
        s.add(BuddyDeletionLog(kind=kind, subject=subject, counts=counts, actor_user_id=actor, session_id=session_id))
    logger.info("[Privacy] %s %s %s", kind, subject, json.dumps(counts))


# ── candidate ────────────────────────────────────────────────────────────────
def delete_candidate(user_id: int, actor_user_id: Optional[int] = None) -> dict[str, Any]:
    from buddy.errors import NotFoundError
    from buddy.models.buddy import BuddyAssignmentDifficulty, BuddyInterviewSession, BuddyLocalCredential, BuddyProfileSnapshot
    from buddy.models.buddy.buddy_learner import (BuddyCandidateFact, BuddyLearnerEvent, BuddyLearnerNote, BuddyPrepPlan, BuddyProfile,
                                                  BuddyQuestionCheck)
    from buddy.models.platform import DeveloperDetail, Dv2ChallengeSubmit, Dv2TrackChallenge, UserListV4
    from buddy.models.resume import ResumeDocument, ResumeMarketSnapshot, ResumeRun, ResumeVersion

    with db_session() as s:
        user = s.get(UserListV4, user_id)
        if user is None:
            raise NotFoundError(f"Candidate {user_id} not found")
        names = [user.full_name or ""]
        detail = s.scalars(select(DeveloperDetail).where(DeveloperDetail.user_id == user_id)).first()
        avatar = getattr(detail, "avatar", None) if detail is not None else None
        session_ids = list(s.scalars(select(BuddyInterviewSession.id).where(BuddyInterviewSession.user_id == user_id)))
        tc_ids = list(s.scalars(select(Dv2TrackChallenge.track_challenge_id).where(Dv2TrackChallenge.user_id == user_id)))
        counts = {"interviews": len(session_ids), "assignments": len(tc_ids)}
        counts["interviewRows"] = _delete_session_rows(s, session_ids)
        rows = 0
        if tc_ids:
            rows += s.execute(delete(BuddyAssignmentDifficulty).where(BuddyAssignmentDifficulty.track_challenge_id.in_(tc_ids))).rowcount or 0
        from buddy.models.buddy.buddy_invite import BuddyInvite

        for model in (BuddyInvite, Dv2TrackChallenge, Dv2ChallengeSubmit, BuddyProfileSnapshot, BuddyLocalCredential,
                      DeveloperDetail, BuddyLearnerEvent, BuddyCandidateFact, BuddyLearnerNote, BuddyPrepPlan, BuddyQuestionCheck,
                      BuddyProfile):
            rows += s.execute(delete(model).where(model.user_id == user_id)).rowcount or 0
        documents = select(ResumeDocument.id).where(ResumeDocument.owner_id == user_id)
        for part in (ResumeRun, ResumeVersion):
            rows += s.execute(delete(part).where(part.document_id.in_(documents))).rowcount or 0
        for owned in (ResumeDocument, ResumeMarketSnapshot):
            rows += s.execute(delete(owned).where(owned.owner_id == user_id)).rowcount or 0
        s.delete(user)
        counts["profileRows"] = rows + 1
    root = _media_root()
    files = sum(_remove(root / sid) for sid in session_ids)
    files += _remove(root / "resumes" / str(user_id))
    if avatar and "/" not in avatar and "\\" not in avatar:
        files += _remove(root / "avatar" / avatar)
    counts["files"] = files
    counts["cachedPlans"] = _purge_plan_cache(names)
    _log("candidate", f"candidate #{user_id}", counts, actor_user_id)
    return {"deleted": user_id, **counts, "backupNote": backup_note()}


def backup_note() -> str:
    return (f"Backups made before now still hold this data until they expire "
            f"(after {settings()['backupDays']} days).")


# ── retention ────────────────────────────────────────────────────────────────
def purge_expired(now: Any = None) -> dict[str, int]:
    """Apply the retention periods. Interviews still running are never touched."""
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.services.buddy.coach import profiles
    from buddy.services.buddy.types.enums import SessionStatus

    profiles.clear_old_guests()  # its own rule: 24 hours after the last use, whatever the periods are
    cfg = settings()
    now = now or utc_now()
    out = {"interviewsDeleted": 0, "mediaCleared": 0}
    live = (SessionStatus.IN_PROGRESS.value, SessionStatus.PROCESSING.value)

    def ended_before(days: int) -> list[tuple[str, Any]]:
        cutoff = now - timedelta(days=days)
        with db_session() as s:
            rows = s.execute(select(BuddyInterviewSession.id, BuddyInterviewSession.completed_at,
                                    BuddyInterviewSession.created_at, BuddyInterviewSession.status)).all()
        return [(sid, done or made) for sid, done, made, status in rows
                if status not in live and (done or made) is not None and (done or made) < cutoff]

    if cfg["interviewDays"]:
        old = [sid for sid, _ in ended_before(cfg["interviewDays"])]
        for sid in old:
            with db_session() as s:
                rows = _delete_session_rows(s, [sid])
            files = _remove(_media_root() / sid)
            _log("retention_interview", f"session {sid}", {"rows": rows, "files": files}, None, sid)
        out["interviewsDeleted"] = len(old)
    if cfg["mediaDays"]:
        for sid, _ in ended_before(cfg["mediaDays"]):
            folder = _media_root() / sid
            if folder.exists():
                files = _remove(folder)
                if files:
                    _log("retention_media", f"session {sid}", {"files": files}, None, sid)
                    out["mediaCleared"] += 1
    return out


def deletion_log(limit: int = 50) -> list[dict[str, Any]]:
    with db_session() as s:
        rows = s.scalars(select(BuddyDeletionLog).order_by(BuddyDeletionLog.at.desc()).limit(limit)).all()
        return [{"at": r.at.isoformat() + "Z", "kind": r.kind, "subject": r.subject, "counts": r.counts,
                 "actorUserId": r.actor_user_id} for r in rows]
