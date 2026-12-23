"""B4 (docs/local-buddy-roadmap.md): `multipleFaces` / `virtualBackground` on the
liveness request reach the `multiple_faces_seen` / `virtual_background_active`
columns in `improved` fidelity mode only; `production` mode keeps the hosted
behaviour (columns never written, extra keys not stored).

The DB is replaced by an in-memory collector so the test does not depend on
which SQLite file another test module bound `buddy.db` to.
"""
from __future__ import annotations

from contextlib import contextmanager

import pytest

from buddy.api.schemas.buddy_sessions import SubmitBuddyLivenessBody
from buddy.services.buddy import liveness_service as mod


@pytest.fixture
def added(monkeypatch):
    rows: list = []

    class _FakeSession:
        def add(self, entity):
            rows.append(entity)

    @contextmanager
    def fake_db_session():
        yield _FakeSession()

    monkeypatch.setattr(mod, "db_session", fake_db_session)
    return rows


def _record(client_result):
    body = SubmitBuddyLivenessBody.model_validate(
        {"challengeType": "periodic_presence_check", "clientResult": client_result}
    )
    return mod.LivenessService().record_challenge(
        "sess-1",
        {
            "challengeType": body.challengeType,
            "promptId": body.promptId,
            "clientResult": body.clientResult.model_dump(exclude_unset=True),
        },
    )


FACE = {"detected": True, "confidence": 0.82, "framing": "ok", "inFrame": True, "centered": True, "lookingAway": False}


def test_schema_accepts_b4_fields():
    body = SubmitBuddyLivenessBody.model_validate(
        {"challengeType": "x", "clientResult": {**FACE, "multipleFaces": True, "virtualBackground": False}}
    )
    assert body.clientResult.multipleFaces is True
    assert body.clientResult.virtualBackground is False


def test_improved_mode_writes_columns(improved_mode, added):
    assert improved_mode.fidelity_mode == "improved"
    r = _record({**FACE, "multipleFaces": True, "virtualBackground": False})
    assert r.multiple_faces_seen == 1
    assert r.virtual_background_active == 0
    assert r.outcome == "detected"
    assert r.raw_signal["clientResult"]["multipleFaces"] is True
    assert added == [r]

    r2 = _record({**FACE, "virtualBackground": True})
    assert r2.multiple_faces_seen is None  # not reported → left NULL
    assert r2.virtual_background_active == 1


def test_improved_mode_four_multiple_face_windows_are_counted(improved_mode, added):
    rows = [_record({**FACE, "multipleFaces": i < 4}) for i in range(6)]
    assert sum(1 for r in rows if r.multiple_faces_seen == 1) == 4


def test_production_mode_keeps_hosted_behaviour(added):
    from buddy.config import get_properties

    get_properties.cache_clear()
    assert get_properties().fidelity_mode == "production"
    r = _record({**FACE, "multipleFaces": True, "virtualBackground": True})
    assert r.multiple_faces_seen is None
    assert r.virtual_background_active is None
    assert r.raw_signal == {"clientResult": FACE}
