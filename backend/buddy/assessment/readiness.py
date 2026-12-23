"""Before an interview starts: are the models up, and is there room for it?
(PRD §18-19, V2-lite). Plus the strict offline guard.

`check_admission(session)` runs on a FIRST start only (a candidate coming back
to an interview already under way is never refused). It refuses when

* the local model gateway is not ready (amd_dual_gpu runtime), or
* BUDDY_MAX_CONCURRENT_INTERVIEWS interviews are already active (a turn in the
  last BUDDY_ACTIVE_INTERVIEW_WINDOW_MIN minutes). Default 2: both GPUs serve
  every interview, and the tested load is one or two at a time.

It is better to ask a candidate to come back in a few minutes than to start an
interview that then stalls.

`install_offline_guard()` (BUDDY_OFFLINE_STRICT=true) makes this process refuse
any network connection or name lookup that is not to this computer, so a
missing local dependency fails loudly instead of quietly reaching a cloud
service. Hosts in BUDDY_OFFLINE_ALLOW_HOSTS (comma-separated) are allowed too.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import socket
import threading
import time
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import func, select

from buddy.db import db_session
from buddy.timeutil import utc_now

logger = logging.getLogger("buddy.assessment.readiness")

_probe_cache: dict[str, Any] = {"at": 0.0, "value": None}
_probe_lock = threading.Lock()


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name) or default))
    except ValueError:
        return default


def max_concurrent() -> int:
    """0 = no limit. The default limit (2) applies to the local dual-GPU runtime,
    whose capacity was measured; other runtimes are unlimited unless set."""
    from buddy.config import get_properties

    default = 2 if get_properties().llm.runtime == "amd_dual_gpu" else 0
    return _int_env("BUDDY_MAX_CONCURRENT_INTERVIEWS", default)


def active_window_min() -> int:
    return _int_env("BUDDY_ACTIVE_INTERVIEW_WINDOW_MIN", 10)


def active_interviews(exclude_session_id: Optional[str] = None) -> list[str]:
    """In-progress interviews with a turn in the last few minutes (abandoned
    tabs stop counting once they go quiet)."""
    from buddy.models.buddy import BuddyInterviewSession, BuddyInterviewTurn
    from buddy.services.buddy.types.enums import SessionStatus

    since = utc_now() - timedelta(minutes=active_window_min())
    with db_session() as s:
        rows = s.execute(
            select(BuddyInterviewTurn.session_id)
            .join(BuddyInterviewSession, BuddyInterviewSession.id == BuddyInterviewTurn.session_id)
            .where(BuddyInterviewSession.status == SessionStatus.IN_PROGRESS.value)
            .group_by(BuddyInterviewTurn.session_id)
            .having(func.max(BuddyInterviewTurn.created_at) >= since)
        ).all()
    return [r[0] for r in rows if r[0] != exclude_session_id]


def models_ready(max_age_s: float = 15.0) -> dict[str, Any]:
    """{"ready", "error", "skipped"?} — the local gateway probe, cached briefly."""
    from buddy.config import get_properties

    cfg = get_properties().llm
    if cfg.runtime != "amd_dual_gpu":
        return {"ready": True, "skipped": True, "error": None}
    with _probe_lock:
        now = time.monotonic()
        if _probe_cache["value"] is not None and now - _probe_cache["at"] < max_age_s:
            return _probe_cache["value"]
        from buddy.amd_runtime import probe_amd

        result = probe_amd(cfg, timeout=3.0)
        value = {"ready": bool(result.get("ready")), "error": result.get("error")}
        _probe_cache.update(at=now, value=value)
        return value


def admission(session_id: Optional[str] = None) -> dict[str, Any]:
    """{"ok", "reason", "message", "active", "limit", "models"} — no side effects."""
    models = models_ready()
    active = active_interviews(exclude_session_id=session_id)
    limit = max_concurrent()
    out = {"ok": True, "reason": None, "message": None, "active": len(active), "limit": limit, "models": models}
    if not models["ready"]:
        out.update(ok=False, reason="models_unavailable",
                   message="Buddy's interview models are not running right now. Please try again in a few minutes.")
    elif limit and len(active) >= limit:
        out.update(ok=False, reason="at_capacity",
                   message="Buddy is already running as many interviews as it can. Please try again in a few minutes.")
    return out


def check_admission(session: Any) -> None:
    """Raise ServiceUnavailableError when a new interview should not start."""
    from buddy.errors import ServiceUnavailableError
    from buddy.services.buddy.types.enums import SessionStatus

    if session.status == SessionStatus.IN_PROGRESS.value:   # coming back: never refused
        return
    result = admission(session.id)
    if not result["ok"]:
        logger.warning("[Admission] start refused %s", {"sessionId": session.id, "reason": result["reason"],
                                                         "active": result["active"], "limit": result["limit"],
                                                         "modelError": result["models"].get("error")})
        raise ServiceUnavailableError(result["message"], {"reason": result["reason"], "phase": "admission"})


# ── strict offline ───────────────────────────────────────────────────────────
_guard: dict[str, Any] = {"installed": False, "blocked": 0, "last": None}
_LOCAL_NAMES = {"localhost", "localhost.localdomain", "host.docker.internal"}


def _allowed_hosts() -> set[str]:
    raw = os.environ.get("BUDDY_OFFLINE_ALLOW_HOSTS") or ""
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def is_local_host(host: Any) -> bool:
    if host is None:
        return True
    name = str(host).strip("[]").lower()
    if not name or name in _LOCAL_NAMES or name.endswith(".localhost") or name in _allowed_hosts():
        return True
    try:
        return ipaddress.ip_address(name.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def offline_strict() -> bool:
    return os.environ.get("BUDDY_OFFLINE_STRICT", "").strip().lower() in ("1", "true", "yes", "on")


def guard_status() -> dict[str, Any]:
    return {"strict": offline_strict(), "installed": _guard["installed"], "blocked": _guard["blocked"],
            "lastBlocked": _guard["last"]}


def _live_research_thread() -> bool:
    """The one exception to strict offline: the thread of a research run the
    operator started with "Go live", while its window is open (buddy.research.live)."""
    try:
        from buddy.research.live import thread_may_go_online

        return thread_may_go_online()
    except Exception:  # noqa: BLE001
        return False


def _refuse(host: Any, what: str) -> None:
    _guard["blocked"] += 1
    _guard["last"] = str(host)
    logger.error("[Offline] blocked %s to %s (BUDDY_OFFLINE_STRICT is on)", what, host)
    raise OSError(f"strict offline mode: {what} to {host} is not allowed")


def install_offline_guard() -> bool:
    """Patch this process's sockets to refuse non-local connections and lookups."""
    if _guard["installed"]:
        return True
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def _host(address: Any) -> Any:
        return address[0] if isinstance(address, tuple) and address else None

    def connect(self, address):  # noqa: ANN001
        if self.family in (socket.AF_INET, socket.AF_INET6) and not is_local_host(_host(address)) \
                and not _live_research_thread():
            _refuse(_host(address), "connection")
        return real_connect(self, address)

    def connect_ex(self, address):  # noqa: ANN001
        if self.family in (socket.AF_INET, socket.AF_INET6) and not is_local_host(_host(address)) \
                and not _live_research_thread():
            _refuse(_host(address), "connection")
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kwargs):  # noqa: ANN001
        if not is_local_host(host) and not _live_research_thread():
            _refuse(host, "name lookup")
        return real_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = connect          # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex    # type: ignore[method-assign]
    socket.getaddrinfo = getaddrinfo         # type: ignore[assignment]
    _guard.update(installed=True, restore=(real_connect, real_connect_ex, real_getaddrinfo))
    logger.info("[Offline] strict offline guard installed: only this computer can be reached")
    return True


def uninstall_offline_guard() -> None:
    """Tests only."""
    if not _guard["installed"]:
        return
    real_connect, real_connect_ex, real_getaddrinfo = _guard.pop("restore")
    socket.socket.connect = real_connect          # type: ignore[method-assign]
    socket.socket.connect_ex = real_connect_ex    # type: ignore[method-assign]
    socket.getaddrinfo = real_getaddrinfo         # type: ignore[assignment]
    _guard.update(installed=False)
