"""B20: a device-check re-run after a mid-interview reload must not roll an
in-progress session back to `ready` (improved mode); production keeps doing it."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from buddy.services.buddy.session_service import SessionService
from buddy.services.buddy.types.enums import SessionStatus

PAYLOAD = {"cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True}


@pytest.fixture
def svc(monkeypatch):
    s = SessionService.__new__(SessionService)
    session = SimpleNamespace(id="s1", status=SessionStatus.IN_PROGRESS.value, device_metadata=None)
    updates: list[dict] = []
    s.audit_log = SimpleNamespace(append=lambda *a, **k: None)
    s.mp = SimpleNamespace(track=lambda *a, **k: None)
    monkeypatch.setattr(s, "load_for_candidate", lambda sid, uid: session)
    monkeypatch.setattr(s, "_find_by_id", lambda sid: session)

    def update(criteria, values):
        updates.append(values)
        for k, v in values.items():
            setattr(session, k, v)
        return 1

    monkeypatch.setattr(s, "_update_session", update)
    from buddy.services.buddy import orchestrator_service

    fake = SimpleNamespace(prepare_dyte_meeting=lambda sid, uid: "tok")
    monkeypatch.setattr(orchestrator_service, "OrchestratorService", type("O", (), {}))
    from buddy.container import Container

    monkeypatch.setattr(Container, "get", lambda cls: fake)
    return s, session, updates


def test_improved_mode_keeps_in_progress(svc, improved_mode):
    s, session, updates = svc
    out = s.record_device_check("s1", 1, PAYLOAD)
    assert out["ready"] and out["dyteAuthToken"] == "tok"
    assert session.status == SessionStatus.IN_PROGRESS.value
    assert all("status" not in u for u in updates)


def test_production_mode_still_rolls_back(svc):
    s, session, _ = svc
    s.record_device_check("s1", 1, PAYLOAD)
    assert session.status == SessionStatus.READY.value
