"""Local addition — candidate invite links (PRD gap 4).

An admin creates a link for one assignment: `/interview/invite/<secret>`. The
candidate opens it and gets a candidate-only login for that one candidate,
then lands on their interview — no admin access, no other candidate's data
(every candidate route checks the session belongs to the logged-in user).

* The secret is 32 random bytes; only its SHA-256 is stored.
* A new link for the same assignment revokes the previous one; "Revoke" ends it.
* It works until it expires (BUDDY_INVITE_DAYS, default 7) or the interview is
  finished, so a candidate whose tab closed can reopen it and resume.
* Each open is counted (first and last time) for the recruiter.
"""
from __future__ import annotations

import hashlib
import os
import secrets
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import select

from buddy.db import db_session
from buddy.errors import NotFoundError, UnauthorizedError
from buddy.timeutil import utc_now

INVITE_PATH = "/interview/invite/"


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def invite_days() -> int:
    try:
        return max(1, min(60, int(os.environ.get("BUDDY_INVITE_DAYS") or 7)))
    except ValueError:
        return 7


def _iso(dt: Any) -> Optional[str]:
    return dt.isoformat() + "Z" if dt is not None else None


def _view(row: Any, now: Any) -> dict[str, Any]:
    state = ("revoked" if row.revoked_at else "expired" if row.expires_at <= now
             else "opened" if row.first_opened_at else "not opened")
    return {"state": state, "createdAt": _iso(row.created_at), "expiresAt": _iso(row.expires_at),
            "firstOpenedAt": _iso(row.first_opened_at), "lastOpenedAt": _iso(row.last_opened_at),
            "openCount": row.open_count}


def create_invite(track_challenge_id: int, created_by: Optional[int] = None) -> dict[str, Any]:
    """A fresh link (any earlier one for this assignment stops working)."""
    from buddy.models.buddy.buddy_invite import BuddyInvite
    from buddy.models.platform import Dv2TrackChallenge

    secret = secrets.token_urlsafe(32)
    now = utc_now()
    with db_session() as s:
        tc = s.get(Dv2TrackChallenge, track_challenge_id)
        if tc is None:
            raise NotFoundError(f"Assignment {track_challenge_id} not found")
        for old in s.scalars(select(BuddyInvite).where(BuddyInvite.track_challenge_id == track_challenge_id,
                                                      BuddyInvite.revoked_at.is_(None))):
            old.revoked_at = now
        row = BuddyInvite(token_hash=_hash(secret), track_challenge_id=track_challenge_id, user_id=tc.user_id,
                         expires_at=now + timedelta(days=invite_days()), created_by=created_by)
        s.add(row)
        s.flush()
        view = _view(row, now)
    return {**view, "path": INVITE_PATH + secret}


def revoke_invites(track_challenge_id: int) -> int:
    from buddy.models.buddy.buddy_invite import BuddyInvite

    now = utc_now()
    with db_session() as s:
        rows = list(s.scalars(select(BuddyInvite).where(BuddyInvite.track_challenge_id == track_challenge_id,
                                                       BuddyInvite.revoked_at.is_(None))))
        for r in rows:
            r.revoked_at = now
    return len(rows)


def invite_status(track_challenge_id: int) -> Optional[dict[str, Any]]:
    """The latest link's state (never the link itself: only its hash is kept)."""
    from buddy.models.buddy.buddy_invite import BuddyInvite

    with db_session() as s:
        row = s.scalars(select(BuddyInvite).where(BuddyInvite.track_challenge_id == track_challenge_id)
                        .order_by(BuddyInvite.created_at.desc()).limit(1)).first()
        return _view(row, utc_now()) if row is not None else None


def redeem(secret: str) -> dict[str, Any]:
    """Open a link → a candidate-only token for its candidate and assignment."""
    from buddy.api.auth import generate_token
    from buddy.models.buddy.buddy_invite import BuddyInvite
    from buddy.models.platform import Dv2TrackChallenge, UserListV4

    invalid = UnauthorizedError("This interview link is not valid. Ask the recruiter for a new one.")
    if not secret or len(secret) > 200:
        raise invalid
    now = utc_now()
    with db_session() as s:
        row = s.scalars(select(BuddyInvite).where(BuddyInvite.token_hash == _hash(secret)).limit(1)).first()
        if row is None or row.revoked_at is not None:
            raise invalid
        if row.expires_at <= now:
            raise UnauthorizedError("This interview link has expired. Ask the recruiter for a new one.")
        tc = s.get(Dv2TrackChallenge, row.track_challenge_id)
        user = s.get(UserListV4, row.user_id)
        if tc is None or user is None or tc.user_id != row.user_id:
            raise invalid
        row.first_opened_at = row.first_opened_at or now
        row.last_opened_at = now
        row.open_count = (row.open_count or 0) + 1
        out = {"trackChallengeId": row.track_challenge_id, "userId": row.user_id,
               "name": user.full_name, "email": user.email}
    return {**out, "token": generate_token(out["userId"], admin=False), "admin": False}
