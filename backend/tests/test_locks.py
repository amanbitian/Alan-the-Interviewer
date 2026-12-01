"""alan.locks: a lease lock shared through the database."""
from __future__ import annotations

import threading
import time
from datetime import timedelta

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    from alan.db import init_db

    init_db()
    yield


def test_one_holder_at_a_time(db):
    from alan.locks import held

    inside, overlap = [0], []

    def work():
        with held("test-lock-serial", wait_s=10, lease_s=10):
            inside[0] += 1
            overlap.append(inside[0])
            time.sleep(0.05)
            inside[0] -= 1

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert overlap == [1, 1, 1, 1]


def test_expired_lease_is_taken_over_and_a_live_one_times_out(db):
    from alan.db import db_session
    from alan.locks import LockTimeout, _now, held
    from alan.models.alan.alan_lock import AlanLock

    with db_session() as s:  # another process holds it, lease still running
        s.merge(AlanLock(name="test-lock-foreign", owner="other:1", expires_at=_now() + timedelta(seconds=30)))
    with pytest.raises(LockTimeout):
        with held("test-lock-foreign", wait_s=0.2, lease_s=5):
            pass
    with db_session() as s:  # ...then it crashed: the lease has expired
        s.merge(AlanLock(name="test-lock-foreign", owner="other:1", expires_at=_now() - timedelta(seconds=1)))
    with held("test-lock-foreign", wait_s=1, lease_s=5):
        with db_session() as s:
            assert s.get(AlanLock, "test-lock-foreign").owner != "other:1"
    with db_session() as s:
        assert s.get(AlanLock, "test-lock-foreign") is None  # released
