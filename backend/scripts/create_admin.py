"""Create (or update) a local login for when auth is enabled (roadmap B6).

Usage (from `backend/`):

    ../.venv/bin/python -m scripts.create_admin EMAIL [--password PW] [--name NAME] [--candidate]

* Creates the `user_list_v4` row if the email is new (plus an `admin_user_v4`
  row with the same id for admins, which reviewer dispositions reference).
* Stores a PBKDF2 password hash in `alan_local_credentials`.
* `--candidate` creates a non-admin login instead (a candidate who signs in
  to take an interview).
* Without `--password` the password is read from `BUDDY_ADMIN_PASSWORD`, else
  prompted for (twice).

Then set `BUDDY_AUTH_DISABLED=false` (and a strong `JWT_SECRET`) and sign in
with `POST /api/local/login {"email": ..., "password": ...}`.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path
from typing import Optional

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

MIN_PASSWORD_LENGTH = 8


def create_login(email: str, password: str, *, admin: bool = True, full_name: Optional[str] = None) -> int:
    """Upsert the user + credential. Returns the user id."""
    from sqlalchemy import select

    from buddy.db import db_session, init_db
    from buddy.models.buddy import BuddyLocalCredential
    from buddy.models.platform import AdminUserV4, UserListV4
    from buddy.security import hash_password

    email = email.strip()
    if not email or "@" not in email:
        raise ValueError("a valid email is required")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    init_db()
    with db_session() as s:
        user = s.scalars(select(UserListV4).where(UserListV4.email == email).limit(1)).first()
        if user is None:
            user = UserListV4(email=email, full_name=full_name)
            s.add(user)
            s.flush()
        elif full_name:
            user.full_name = full_name
        if admin and s.get(AdminUserV4, user.id) is None:
            s.add(AdminUserV4(id=user.id))
        cred = s.get(BuddyLocalCredential, user.id)
        if cred is None:
            cred = BuddyLocalCredential(user_id=user.id, password_hash="", is_admin=0)
            s.add(cred)
        cred.password_hash = hash_password(password)
        cred.is_admin = 1 if admin else 0
        return int(user.id)


def _read_password(arg: Optional[str]) -> str:
    if arg:
        return arg
    env = os.environ.get("BUDDY_ADMIN_PASSWORD")
    if env:
        return env
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("passwords do not match")
    return first


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Create a local Buddy login (admin by default).")
    parser.add_argument("email")
    parser.add_argument("--password", default=None)
    parser.add_argument("--name", default=None, help="full name")
    parser.add_argument("--candidate", action="store_true", help="create a non-admin login")
    args = parser.parse_args(argv)
    try:
        user_id = create_login(
            args.email, _read_password(args.password), admin=not args.candidate, full_name=args.name
        )
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    role = "candidate" if args.candidate else "admin"
    print(f"{role} login ready: {args.email} (userId {user_id})")
    from buddy.config import get_properties

    if get_properties().auth_disabled:
        print("note: BUDDY_AUTH_DISABLED=true — set it to false for the password login to be required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
