"""Locks that hold across threads AND processes (local addition).

An in-process `threading.Lock` only protects one API process. With a second
worker or process on the same database, two copies of the same answer could
both advance the interview, or two sessions could both write the same job's
question bank. `held(name)` takes a per-process lock first (cheap, keeps
threads of one process in order), then a lease row in `alan_locks`:

* acquire: insert the row; if it exists, take it over only when its lease has
  expired (a crashed holder never blocks for longer than `lease_s`);
* release: delete the row if it is still ours.

Waiting is bounded (`wait_s`); on timeout `LockTimeout` is raised, so a stuck
holder surfaces as an error instead of a hang. Never used for long work:
leases are a minute by default and the holder keeps no database session open.
"""
from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

_LOCAL: dict[str, threading.Lock] = {}
_LOCAL_GUARD = threading.Lock()


class LockTimeout(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _local(name: str) -> threading.Lock:
    with _LOCAL_GUARD:
        return _LOCAL.setdefault(name, threading.Lock())


def _try_acquire(name: str, owner: str, lease_s: float) -> bool:
    from buddy.db import db_session
    from buddy.models.buddy.buddy_lock import BuddyLock

    expires = _now() + timedelta(seconds=lease_s)
    try:
        with db_session() as s:
            s.add(BuddyLock(name=name, owner=owner, expires_at=expires))
        return True
    except IntegrityError:
        pass
    with db_session() as s:
        res = s.execute(
            update(BuddyLock)
            .where(BuddyLock.name == name, BuddyLock.expires_at < _now())
            .values(owner=owner, expires_at=expires)
            .execution_options(synchronize_session=False)
        )
        return (res.rowcount or 0) == 1


def _release(name: str, owner: str) -> None:
    from buddy.db import db_session
    from buddy.models.buddy.buddy_lock import BuddyLock

    with db_session() as s:
        s.execute(delete(BuddyLock).where(BuddyLock.name == name, BuddyLock.owner == owner))


@contextmanager
def held(name: str, *, wait_s: float = 120.0, lease_s: float = 60.0) -> Iterator[None]:
    """Hold the named lock across threads and processes for the `with` block."""
    local = _local(name)
    if not local.acquire(timeout=wait_s):
        raise LockTimeout(f"lock {name!r} busy in this process")
    owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    try:
        deadline = time.time() + wait_s
        while not _try_acquire(name, owner, lease_s):
            if time.time() > deadline:
                raise LockTimeout(f"lock {name!r} held by another process")
            time.sleep(0.05)
        try:
            yield
        finally:
            try:
                _release(name, owner)
            except Exception:  # noqa: BLE001 - the lease expires on its own
                pass
    finally:
        local.release()
