"""Profiles without a login: a profile is a candidate, picked at the top of the page.

The guest is an ordinary profile with one rule: its data goes 24 hours after it was last used, or at once with "Clear
guest". An interview counts as use, so nobody has to tell this module about it.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, select

from buddy.db import db_session
from buddy.errors import BadRequestError, NotFoundError
from buddy.models.buddy import BuddyDeletionLog, BuddyInterviewSession
from buddy.models.buddy.buddy_learner import BuddyProfile
from buddy.models.platform import DeveloperDetail, UserListV4
from buddy.services.buddy.types.enums import SessionStatus
from buddy.timeutil import utc_now

logger = logging.getLogger(__name__)

GUEST_KEEPS = timedelta(hours=24)
PRACTICE_ACCOUNT = "practice@alan.local"   # the shared account from before there were profiles
DEFAULTS: dict[str, Any] = {"memory": True, "smallTalk": True, "style": "senior", "words": [], "browserCopied": None}


# ── the picker ───────────────────────────────────────────────────────────────
def _name(user: UserListV4, profile: Optional[BuddyProfile]) -> str:
    if profile:
        return profile.name
    return user.full_name or ("You" if user.email == PRACTICE_ACCOUNT else user.email.split("@")[0])


def listing(current: Optional[int] = None) -> list[dict[str, Any]]:
    """Everybody who practises: with a profile, or with a practice interview. Other candidates (hiring, tests) don't
    show up. The guest comes last."""
    clear_old_guests()
    with db_session() as s:
        saved = {row.user_id: row for row in s.scalars(select(BuddyProfile))}
        practised = set(s.scalars(select(BuddyInterviewSession.user_id).where(BuddyInterviewSession.interview_type == "mock_interview").distinct()))
        users = s.scalars(select(UserListV4).where(UserListV4.id.in_({*saved, *practised, current or 0})).order_by(UserListV4.id)).all()
    out = [{"userId": user.id, "name": _name(user, saved.get(user.id)), "guest": bool(user.id in saved and saved[user.id].guest),
            "current": user.id == current, "email": user.email} for user in users]
    return sorted(out, key=lambda one: one["guest"])


def _add(name: str, guest: bool) -> dict[str, Any]:
    with db_session() as s:
        # SQLite gives the number of a deleted person to the next one. A tab that is still open as the old guest would
        # then act as the new profile, so a number is never used twice.
        gone = [int(n) for text in s.scalars(select(BuddyDeletionLog.subject).where(BuddyDeletionLog.kind == "candidate")) for n in re.findall(r"#(\d+)$", text)]
        user = UserListV4(id=max([s.scalar(select(func.max(UserListV4.id))) or 0, *gone]) + 1, full_name=name,
                          email=f"{'guest' if guest else 'profile'}-{uuid.uuid4().hex[:12]}@buddy.local")
        s.add(user)
        s.flush()
        s.add(DeveloperDetail(user_id=user.id))
        s.add(BuddyProfile(user_id=user.id, name=name, guest=guest, settings={}))
    return {"userId": user.id, "name": name, "guest": guest, "current": False, "email": user.email}


def create(name: str) -> dict[str, Any]:
    name = " ".join(name.split())[:80]
    if not name:
        raise BadRequestError("Give the profile a name.")
    if name.casefold() in [one["name"].casefold() for one in listing()] or name.casefold() == "guest":
        raise BadRequestError("There is already a profile with this name.")
    return _add(name, False)


def guest() -> dict[str, Any]:
    """The guest who is still here, or a new one."""
    there = next((one for one in listing() if one["guest"]), None)
    if there is None:
        return _add("Guest", True)
    touch(there["userId"])
    return there


def touch(user_id: int) -> None:
    """This profile is in use. Written at most every five minutes."""
    now = utc_now()
    with db_session() as s:
        row = s.get(BuddyProfile, user_id)
        if row and now - row.used_at > timedelta(minutes=5):
            row.used_at = now


# ── settings ─────────────────────────────────────────────────────────────────
def settings(user_id: int) -> dict[str, Any]:
    with db_session() as s:
        saved = s.scalar(select(BuddyProfile.settings).where(BuddyProfile.user_id == user_id)) or {}
    return {key: saved.get(key, usual) for key, usual in DEFAULTS.items()}


def save_settings(user_id: int, changes: dict[str, Any]) -> dict[str, Any]:
    """Changes only the settings that are given. The browser's progress is copied once, so that mark is never taken back."""
    changes = {key: value for key, value in changes.items() if key in DEFAULTS and (key != "browserCopied" or value)}
    with db_session() as s:
        row = s.get(BuddyProfile, user_id)
        if row is None:
            user = s.get(UserListV4, user_id)
            if user is None:
                raise NotFoundError("This profile no longer exists.")
            row = BuddyProfile(user_id=user_id, name=_name(user, None)[:80], guest=False, settings={})
            s.add(row)
        row.settings = {**(row.settings or {}), **changes}
    return settings(user_id)


# ── deleting ─────────────────────────────────────────────────────────────────
def clear(user_id: int) -> dict[str, Any]:
    """Deletes the profile and everything it has: interviews, facts, events, notes, plans. Only for people in the picker."""
    if user_id not in [one["userId"] for one in listing()]:
        raise NotFoundError("This profile no longer exists.")
    return _delete(user_id)


def _delete(user_id: int) -> dict[str, Any]:
    from buddy.privacy import delete_candidate

    return delete_candidate(user_id)


def _last_used(s: Any, row: BuddyProfile) -> datetime:
    sessions = s.execute(select(BuddyInterviewSession.status, BuddyInterviewSession.created_at, BuddyInterviewSession.started_at,
                                BuddyInterviewSession.completed_at).where(BuddyInterviewSession.user_id == row.user_id)).all()
    last = max([row.used_at, *(at for _, *times in sessions for at in times if at)])
    # An interview that runs or is being scored gets one more day. One that hangs must not keep a guest for ever.
    running = any(status in (SessionStatus.IN_PROGRESS.value, SessionStatus.PROCESSING.value) for status, *_ in sessions)
    return last + GUEST_KEEPS if running else last


def clear_old_guests(now: Optional[datetime] = None) -> int:
    """Called when Buddy starts, from the daily clean-up and whenever somebody opens the picker."""
    now, cleared = now or utc_now(), 0
    with db_session() as s:
        guests = {row.user_id: _last_used(s, row) for row in s.scalars(select(BuddyProfile).where(BuddyProfile.guest.is_(True)))}
    for user_id, used in guests.items():
        if now - used <= GUEST_KEEPS:
            continue
        try:
            _delete(user_id)
            cleared += 1
        except NotFoundError:
            pass  # another request was faster
        except Exception:  # noqa: BLE001 - the next clean-up tries again
            logger.exception("Guest %s could not be deleted", user_id)
    return cleared
