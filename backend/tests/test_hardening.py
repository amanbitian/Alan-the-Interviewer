"""Security and data-handling fixes from the code review (local additions)."""
from __future__ import annotations

from datetime import timedelta

import pytest


@pytest.fixture
def auth_on(monkeypatch):
    from buddy import config

    monkeypatch.setenv("BUDDY_AUTH_DISABLED", "false")
    monkeypatch.setenv("JWT_SECRET", "s" * 48)
    monkeypatch.setenv("BUDDY_DISABLE_JOB_WORKERS", "true")
    monkeypatch.setenv("BUDDY_DISABLE_SWEEPER", "true")
    monkeypatch.setenv("BUDDY_SKIP_SEED", "true")
    config.get_properties.cache_clear()
    yield
    config.get_properties.cache_clear()


def _client():
    from fastapi.testclient import TestClient

    from buddy.main import app

    return TestClient(app)


def _headers(user_id, admin=False):
    from buddy.api.auth import generate_token

    return {"Authorization": f"Bearer {generate_token(user_id, admin=admin)}"}


def test_candidate_records_are_private(auth_on):
    with _client() as c:
        admin = _headers(1, admin=True)
        a = c.post("/api/local/candidates", json={"email": "a@x.test", "fullName": "A"}, headers=admin).json()["data"]
        b = c.post("/api/local/candidates", json={"email": "b@x.test", "fullName": "B"}, headers=admin).json()["data"]
        me = _headers(a["userId"])
        assert c.get("/api/local/candidates", headers=me).status_code in (401, 403)          # no listing
        assert c.post("/api/local/candidates", json={"email": "c@x.test"}, headers=me).status_code in (401, 403)
        assert c.get(f"/api/local/candidates/{a['userId']}", headers=me).status_code == 200   # own record
        assert c.get(f"/api/local/candidates/{b['userId']}", headers=me).status_code == 403   # someone else's
        assert c.put(f"/api/local/candidates/{b['userId']}", json={"fullName": "X"}, headers=me).status_code == 403
        assert c.get("/api/local/candidates", headers=admin).status_code == 200
        assert c.get("/api/local/jobs", headers=me).status_code in (401, 403)
        # assignments: a candidate sees only their own, whatever userId they ask for
        rows = c.get(f"/api/local/assignments?userId={b['userId']}", headers=me).json()["data"]
        assert all(r["userId"] == a["userId"] for r in rows)
        assert c.get("/api/buddy/_metrics", headers=me).status_code == 403
        assert c.get("/api/buddy/_metrics", headers=admin).status_code == 200


def test_default_or_short_jwt_secret_is_refused_with_auth_on():
    from buddy.security import UnsafeBindError, check_secrets

    check_secrets(auth_disabled=True, jwt_secret="alan-local-dev-secret")  # local mode: allowed
    for secret in ("alan-local-dev-secret", "short"):
        with pytest.raises(UnsafeBindError):
            check_secrets(auth_disabled=False, jwt_secret=secret)
    check_secrets(auth_disabled=False, jwt_secret="k" * 40)


def test_signed_api_path_and_separate_media_key():
    from buddy.security import media_signature, sign_api_path, verify_api_path

    url = sign_api_path("/api/buddy/sessions/s1/turns/t1/tts", ttl_seconds=60)
    path, query = url.split("?")
    q = dict(p.split("=") for p in query.split("&"))
    assert verify_api_path(path, q["exp"], q["sig"])
    assert not verify_api_path("/api/buddy/sessions/s2/turns/t1/tts", q["exp"], q["sig"])  # another session
    assert not verify_api_path(path, q["exp"], "0" * 64)
    assert not verify_api_path(path, "1", q["sig"])  # expired
    from buddy.config import get_properties

    import hashlib
    import hmac

    raw = hmac.new(get_properties().jwt_secret.encode(), b"k\n1", hashlib.sha256).hexdigest()
    assert media_signature("k", 1) != raw  # media links are not signed with the JWT key itself


def test_oversized_request_is_refused_before_it_is_read(monkeypatch):
    from buddy import main

    monkeypatch.setattr(main, "MAX_REQUEST_BYTES", 100)
    with _client() as c:
        r = c.post("/api/local/login", content=b"x" * 500, headers={"content-type": "application/json"})
        assert r.status_code == 413


def test_llm_call_log_single_writer_and_retention():
    from buddy.db import db_session, init_db
    from buddy.models.buddy import BuddyLlmCall
    from buddy.services.buddy.llm_call_log_service import LlmCallLogInput, LlmCallLogService, purge_old_call_bodies
    from buddy.timeutil import utc_now

    init_db()
    svc = LlmCallLogService()
    for i in range(5):
        svc.record(LlmCallLogInput(sessionId="log-test", callType="m4_domain", provider="local", model="m",
                                   request={"messages": [f"résumé {i}"]}, rawResponse={"ok": i}, latencyMs=1,
                                   isError=False))
    svc.flush()
    with db_session() as s:
        rows = s.query(BuddyLlmCall).filter(BuddyLlmCall.session_id == "log-test").all()
        assert len(rows) == 5
        for r in rows:
            r.created_at = utc_now() - timedelta(days=45)
    assert purge_old_call_bodies(30) >= 5
    with db_session() as s:
        rows = s.query(BuddyLlmCall).filter(BuddyLlmCall.session_id == "log-test").all()
        assert all(r.request == {"purged": True} and r.response is None for r in rows)
        assert all(r.latency_ms == 1 for r in rows)  # metadata kept
