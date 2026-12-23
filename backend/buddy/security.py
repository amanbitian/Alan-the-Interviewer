"""Local hardening helpers (roadmap B6). No TS equivalent.

* Bind-host check: Buddy listens on loopback unless `BUDDY_ALLOW_REMOTE=true`,
  and never on a non-loopback address with auth disabled.
* Media URL signing: `/api/buddy/media/<key>?exp=<unix>&sig=<hex>` where
  `sig = HMAC-SHA256(JWT_SECRET, "<key>\\n<exp>")`. Like a GCS v4 signed URL
  it works in `<audio>/<video>/<img>` (no bearer header) and expires.
* Password hashing for local login credentials (PBKDF2-SHA256, stdlib only).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import time
from typing import Optional
from urllib.parse import quote, unquote, urlsplit

from buddy.config import get_properties
from buddy.old_names import current_media_url

MEDIA_URL_PREFIX = "/api/buddy/media/"
LOOPBACK_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}


# ── bind host ────────────────────────────────────────────────────────────────
def is_loopback_host(host: Optional[str]) -> bool:
    if host is None:
        return True
    h = host.strip().strip("[]").lower()
    if not h:
        return False
    if h in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


class UnsafeBindError(RuntimeError):
    pass


def check_bind_host(host: Optional[str], *, auth_disabled: bool, allow_remote: bool) -> None:
    """Raises UnsafeBindError when listening on `host` is not allowed."""
    if host is None or is_loopback_host(host):
        return
    if auth_disabled:
        raise UnsafeBindError(
            f"Refusing to listen on non-loopback address {host!r} with BUDDY_AUTH_DISABLED=true. "
            "Enable auth (BUDDY_AUTH_DISABLED=false, set JWT_SECRET, run scripts/create_admin.py) "
            "or bind 127.0.0.1."
        )
    if not allow_remote:
        raise UnsafeBindError(
            f"Refusing to listen on non-loopback address {host!r}. Set BUDDY_ALLOW_REMOTE=true "
            "to expose Buddy beyond this machine."
        )


def check_secrets(*, auth_disabled: bool, jwt_secret: str) -> None:
    """Local fix: with auth on, the JWT secret must not be the local default
    (anyone could mint admin tokens) and must be long enough to resist guessing."""
    from buddy.config import DEV_JWT_SECRET

    if auth_disabled:
        return
    if jwt_secret == DEV_JWT_SECRET or len(jwt_secret or "") < 32:
        raise UnsafeBindError(
            "Refusing to start with BUDDY_AUTH_DISABLED=false and the default or a short JWT_SECRET. "
            "Set JWT_SECRET to a random value of at least 32 characters."
        )


def configured_bind_host(argv: Optional[list[str]] = None) -> Optional[str]:
    """`BUDDY_BIND_HOST` (exported by run.sh), else uvicorn's `--host` argument,
    else None (unknown — uvicorn's own default is 127.0.0.1)."""
    env = os.environ.get("BUDDY_BIND_HOST")
    if env:
        return env
    args = list(argv) if argv is not None else []
    for i, a in enumerate(args):
        if a == "--host" and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--host="):
            return a.split("=", 1)[1]
    return None


# ── media URL signing ────────────────────────────────────────────────────────
def _media_key(path: str) -> str:
    return path.lstrip("/")


def _media_key_bytes() -> bytes:
    props = get_properties()
    if props.media_secret:
        return props.media_secret.encode()
    # Derived, so a media signature never equals anything signed with the JWT key.
    return hmac.new(props.jwt_secret.encode(), b"alan-media-url-signing", hashlib.sha256).digest()


def media_signature(path: str, exp: int, secret: Optional[str] = None) -> str:
    key = secret.encode() if secret is not None else _media_key_bytes()
    msg = f"{_media_key(path)}\n{int(exp)}".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def sign_media_path(path: str, ttl_seconds: Optional[int] = None, now: Optional[float] = None) -> str:
    """Object key → signed `/api/buddy/media/<key>?exp=&sig=` URL."""
    ttl = int(ttl_seconds if ttl_seconds is not None else get_properties().media_url_ttl_seconds)
    exp = int((now if now is not None else time.time()) + max(1, ttl))
    key = _media_key(path)
    return f"{MEDIA_URL_PREFIX}{quote(key, safe='/')}?exp={exp}&sig={media_signature(key, exp)}"


def sign_media_url(url: Optional[str], ttl_seconds: Optional[int] = None) -> Optional[str]:
    """Signs a stored `/api/buddy/media/...` URL (any old query is dropped);
    any other value is returned unchanged."""
    if not url or not isinstance(url, str):
        return url
    url = current_media_url(url)
    if not url.startswith(MEDIA_URL_PREFIX):
        return url
    key = unquote(urlsplit(url).path[len(MEDIA_URL_PREFIX):])
    return sign_media_path(key, ttl_seconds)


def verify_media_signature(path: str, exp: Optional[str], sig: Optional[str], now: Optional[float] = None) -> bool:
    if not exp or not sig:
        return False
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_i < int(now if now is not None else time.time()):
        return False
    return hmac.compare_digest(media_signature(path, exp_i), sig)


# ── passwords ────────────────────────────────────────────────────────────────
_PBKDF2_ITERATIONS = 260_000


def hash_password(password: str, iterations: int = _PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: Optional[str]) -> bool:
    try:
        algo, iterations, salt_hex, digest_hex = (stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def sign_api_path(path: str, ttl_seconds: Optional[int] = None, now: Optional[float] = None) -> str:
    """Local fix: a short-lived signed URL for an API path that a browser loads
    without headers (<audio src>), instead of putting the login token in the URL."""
    ttl = int(ttl_seconds if ttl_seconds is not None else get_properties().media_url_ttl_seconds)
    exp = int((now if now is not None else time.time()) + max(1, ttl))
    sig = hmac.new(_media_key_bytes(), f"api:{path}|{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{path}?exp={exp}&sig={sig}"


def verify_api_path(path: str, exp: Optional[str], sig: Optional[str], now: Optional[float] = None) -> bool:
    if not exp or not sig:
        return False
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_i < (now if now is not None else time.time()):
        return False
    want = hmac.new(_media_key_bytes(), f"api:{path}|{exp_i}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig)
