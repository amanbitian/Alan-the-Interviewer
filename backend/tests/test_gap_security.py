"""B6 (roadmap §2): loopback-only binding, HMAC-signed media URLs, password
login when auth is enabled, and `scripts/create_admin.py`.

Anything that touches the DB or the media directory runs in a subprocess with
a temp `BUDDY_DATABASE_URL` / `BUDDY_DATA_DIR`.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent


# ── bind host ────────────────────────────────────────────────────────────────
def test_loopback_detection():
    from buddy.security import is_loopback_host

    for host in ("127.0.0.1", "127.1.2.3", "localhost", "::1", "[::1]", "LOCALHOST"):
        assert is_loopback_host(host), host
    for host in ("0.0.0.0", "192.168.1.5", "::", "example.com", "10.0.0.1", ""):
        assert not is_loopback_host(host), host


def test_check_bind_host_rules():
    from buddy.security import UnsafeBindError, check_bind_host

    check_bind_host("127.0.0.1", auth_disabled=True, allow_remote=False)
    check_bind_host(None, auth_disabled=True, allow_remote=False)  # unknown → uvicorn's loopback default
    check_bind_host("0.0.0.0", auth_disabled=False, allow_remote=True)
    with pytest.raises(UnsafeBindError, match="auth disabled|BUDDY_AUTH_DISABLED"):
        check_bind_host("0.0.0.0", auth_disabled=True, allow_remote=True)  # never with auth off
    with pytest.raises(UnsafeBindError, match="BUDDY_ALLOW_REMOTE"):
        check_bind_host("0.0.0.0", auth_disabled=False, allow_remote=False)


def test_configured_bind_host_sources(monkeypatch):
    from buddy.security import configured_bind_host

    monkeypatch.delenv("BUDDY_BIND_HOST", raising=False)
    assert configured_bind_host(["uvicorn", "buddy.main:app", "--host", "0.0.0.0"]) == "0.0.0.0"
    assert configured_bind_host(["uvicorn", "--host=10.1.1.1"]) == "10.1.1.1"
    assert configured_bind_host(["pytest"]) is None
    monkeypatch.setenv("BUDDY_BIND_HOST", "192.168.0.2")
    assert configured_bind_host(["uvicorn", "--host", "127.0.0.1"]) == "192.168.0.2"


def test_main_startup_check_reads_buddy_bind_host(monkeypatch):
    from buddy import config
    from buddy.main import check_bind_safety
    from buddy.security import UnsafeBindError

    try:
        monkeypatch.setenv("BUDDY_BIND_HOST", "0.0.0.0")
        monkeypatch.setenv("BUDDY_AUTH_DISABLED", "true")
        monkeypatch.setenv("BUDDY_ALLOW_REMOTE", "true")
        config.get_properties.cache_clear()
        with pytest.raises(UnsafeBindError):
            check_bind_safety()
        monkeypatch.setenv("BUDDY_AUTH_DISABLED", "false")
        monkeypatch.setenv("BUDDY_ALLOW_REMOTE", "false")
        config.get_properties.cache_clear()
        with pytest.raises(UnsafeBindError):
            check_bind_safety()
        monkeypatch.setenv("BUDDY_ALLOW_REMOTE", "true")
        config.get_properties.cache_clear()
        with pytest.raises(UnsafeBindError):  # auth on with the default JWT secret is refused
            check_bind_safety()
        monkeypatch.setenv("JWT_SECRET", "x" * 40)
        config.get_properties.cache_clear()
        check_bind_safety()
        monkeypatch.setenv("BUDDY_BIND_HOST", "127.0.0.1")
        monkeypatch.setenv("BUDDY_AUTH_DISABLED", "true")
        monkeypatch.setenv("BUDDY_ALLOW_REMOTE", "false")
        config.get_properties.cache_clear()
        check_bind_safety()
    finally:
        monkeypatch.undo()
        config.get_properties.cache_clear()


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize(
    "host,env,ok",
    [
        ("127.0.0.1", {}, True),
        ("localhost", {}, True),
        ("0.0.0.0", {"BUDDY_AUTH_DISABLED": "true", "BUDDY_ALLOW_REMOTE": "true"}, False),
        ("0.0.0.0", {"BUDDY_AUTH_DISABLED": "false", "BUDDY_ALLOW_REMOTE": "false"}, False),
        ("0.0.0.0", {"BUDDY_AUTH_DISABLED": "false", "BUDDY_ALLOW_REMOTE": "true"}, True),
    ],
)
def test_run_sh_bind_guard(host, env, ok):
    # BUDDY_RUN_CHECK_ONLY=1 exits right after the bind check (no venv / npm / server).
    full_env = {k: v for k, v in os.environ.items() if not k.startswith(("BUDDY_", "ALAN_"))}
    full_env.update({"HOST": host, "BUDDY_RUN_CHECK_ONLY": "1", **env})
    proc = subprocess.run(["bash", str(ROOT / "run.sh")], env=full_env, capture_output=True, text=True, timeout=30)
    assert (proc.returncode == 0) == ok, proc.stdout + proc.stderr
    if ok:
        assert f"bind ok: {host}" in proc.stdout


# ── media signing ────────────────────────────────────────────────────────────
def test_media_signature_roundtrip_tamper_and_expiry():
    from urllib.parse import parse_qs, urlsplit

    from buddy.security import media_signature, sign_media_path, sign_media_url, verify_media_signature

    url = sign_media_path("sess/recording/a.webm", ttl_seconds=60)
    parts = urlsplit(url)
    assert parts.path == "/api/buddy/media/sess/recording/a.webm"
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert int(q["exp"]) - time.time() <= 61
    assert verify_media_signature("sess/recording/a.webm", q["exp"], q["sig"])
    assert verify_media_signature("/sess/recording/a.webm", q["exp"], q["sig"])  # leading slash ignored
    assert not verify_media_signature("sess/recording/b.webm", q["exp"], q["sig"])  # other object
    assert not verify_media_signature("sess/recording/a.webm", str(int(q["exp"]) + 1), q["sig"])  # exp edited
    assert not verify_media_signature("sess/recording/a.webm", q["exp"], "0" * 64)
    assert not verify_media_signature("sess/recording/a.webm", None, None)
    assert not verify_media_signature("sess/recording/a.webm", "abc", q["sig"])
    old = int(time.time()) - 10
    assert not verify_media_signature("k", str(old), media_signature("k", old))  # expired
    # A stored (unsigned or stale-signed) media URL is re-signed; others pass through.
    resigned = sign_media_url("/api/buddy/media/x/r.pdf?exp=1&sig=dead")
    assert resigned.startswith("/api/buddy/media/x/r.pdf?exp=") and "sig=dead" not in resigned
    assert sign_media_url("https://example.com/a.webm") == "https://example.com/a.webm"
    assert sign_media_url(None) is None


def test_media_ttl_comes_from_settings(monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    from buddy import config
    from buddy.security import sign_media_path

    monkeypatch.setenv("BUDDY_MEDIA_URL_TTL_SECONDS", "120")
    config.get_properties.cache_clear()
    try:
        exp = int(parse_qs(urlsplit(sign_media_path("a/b")).query)["exp"][0])
        assert 115 <= exp - time.time() <= 121
    finally:
        monkeypatch.undo()
        config.get_properties.cache_clear()


SCRIPT = r'''
import time
from pathlib import Path
from fastapi.testclient import TestClient
from buddy.config import get_properties
from buddy.main import app
from buddy.services.buddy.media_service import MediaService
from buddy.security import media_signature, sign_media_path

assert get_properties().auth_disabled is False
media = get_properties().media_dir
(media / "sess" / "recording").mkdir(parents=True, exist_ok=True)
(media / "sess" / "recording" / "a.webm").write_bytes(b"VIDEO")
(media / "icon").mkdir(parents=True, exist_ok=True)
(media / "icon" / "logo.png").write_bytes(b"PNG")

with TestClient(app, raise_server_exceptions=False) as c:
    # ── media: signature required when auth is on ──────────────────────────
    svc = MediaService()
    url = svc.signed("sess/recording/a.webm")
    assert url and "exp=" in url and "sig=" in url, url
    assert svc.signed("sess/recording/missing.webm") is None
    r = c.get(url)
    assert r.status_code == 200 and r.content == b"VIDEO", r.text
    assert c.get("/api/buddy/media/sess/recording/a.webm").status_code == 403          # unsigned
    old = int(time.time()) - 5
    expired = f"/api/buddy/media/sess/recording/a.webm?exp={old}&sig={media_signature('sess/recording/a.webm', old)}"
    assert c.get(expired).status_code == 403                                          # expired
    assert c.get(url.replace("sig=", "sig=0")).status_code == 403                     # tampered
    other = url.replace("a.webm", "b.webm")
    assert c.get(other).status_code == 403                                           # sig is per object
    assert c.get("/api/buddy/media/icon/logo.png").status_code == 200                  # public icon
    # A bearer token does not replace the signature.
    up = svc.upload_recording("sess", b"CHUNK", "video/webm", filename="r.webm")
    assert c.get(up["signedUrl"]).content == b"CHUNK"
    assert all("sig=" in r["url"] for r in svc.list_recordings("sess"))

    # ── login with auth on ─────────────────────────────────────────────────
    assert c.post("/api/local/login", json={}).status_code == 401
    assert c.post("/api/local/login", json={"email": "admin@x.test", "admin": True}).status_code == 401
    import scripts.create_admin as ca
    uid = ca.create_login("admin@x.test", "correct horse", full_name="Ada")
    assert ca.create_login("admin@x.test", "correct horse 2") == uid               # update, same user
    cand = ca.create_login("cand@x.test", "candidate-pw", admin=False)
    assert c.post("/api/local/login", json={"email": "admin@x.test", "password": "correct horse"}).status_code == 401
    r = c.post("/api/local/login", json={"email": "admin@x.test", "password": "correct horse 2", "admin": False})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["userId"] == uid and data["admin"] is True                             # role from the row, not the body
    admin_token = data["token"]
    r = c.post("/api/local/login", json={"email": "cand@x.test", "password": "candidate-pw", "admin": True})
    assert r.status_code == 200 and r.json()["data"]["admin"] is False and r.json()["data"]["userId"] == cand
    cand_token = r.json()["data"]["token"]
    # Admin routes: no token → 401; candidate → 401; admin → 200.
    assert c.get("/api/admin/buddy/policies").status_code == 401
    assert c.get("/api/admin/buddy/policies", headers={"Authorization": f"Bearer {cand_token}"}).status_code == 401
    assert c.get("/api/admin/buddy/policies", headers={"Authorization": f"Bearer {admin_token}"}).status_code == 200
    # An admin may mint a (non-admin by default) token for another user; a candidate may not.
    r = c.post("/api/local/login", json={"userId": cand}, headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200 and r.json()["data"] == {**r.json()["data"], "userId": cand, "admin": False}
    r = c.post("/api/local/login", json={"userId": uid}, headers={"Authorization": f"Bearer {cand_token}"})
    assert r.status_code == 401
    # The CLI validates input.
    assert ca.main(["bad-email", "--password", "longenough"]) == 2
    assert ca.main(["x@y.test", "--password", "short"]) == 2
    assert ca.main(["ops@x.test", "--password", "longenough", "--candidate"]) == 0

    # ── stored media URLs are signed on read ───────────────────────────────
    from buddy.api.local import candidate_view
    from buddy.models.platform import DeveloperDetail, UserListV4
    from buddy.services.buddy.reviewer_service import ReviewerService
    view = candidate_view(UserListV4(id=7, email="z@x.test"), DeveloperDetail(user_id=7, resume="/api/buddy/media/x/r.pdf"))
    assert view["resumeUrl"].startswith("/api/buddy/media/x/r.pdf?exp=") and "sig=" in view["resumeUrl"]
    rec = ReviewerService._recording_url(object(), "/api/buddy/media/sess/recording/a.webm")
    assert c.get(rec).status_code == 200
    assert ReviewerService._recording_url(object(), "https://cdn.example/v.mp4") == "https://cdn.example/v.mp4"
print("OK")
'''


def test_auth_on_media_and_login_end_to_end(tmp_path):
    env = {
        **os.environ,
        "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'alan.db'}",
        "BUDDY_DATA_DIR": str(tmp_path / "data"),
        "BUDDY_AUTH_DISABLED": "false",
        "JWT_SECRET": "test-secret-that-is-long-enough-for-hs256",
        "BUDDY_SKIP_SEED": "1",
        "BUDDY_DISABLE_SWEEPER": "1",
        "BUDDY_DISABLE_JOB_WORKERS": "1",
        "BUDDY_LLM_BASE_URL": "http://127.0.0.1:9/v1",
        "PYTHONPATH": str(BACKEND),
    }
    env.pop("BUDDY_BIND_HOST", None)
    proc = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(SCRIPT)], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0 and proc.stdout.strip().endswith("OK"), proc.stdout[-3000:] + proc.stderr[-6000:]


def test_password_hashing():
    from buddy.security import hash_password, verify_password

    h = hash_password("pw-123456", iterations=1000)
    assert h.startswith("pbkdf2_sha256$1000$") and verify_password("pw-123456", h)
    assert not verify_password("pw-1234567", h)
    assert hash_password("pw-123456", iterations=1000) != h  # salted
    assert not verify_password("x", None) and not verify_password("x", "garbage")
