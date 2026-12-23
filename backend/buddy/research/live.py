"""The live window: the one switch that lets Buddy use the internet.

Every outgoing web request in this package calls `require_live()` first. The
window is opened only by a research run the operator started with "Go live",
and closed when that run ends, whatever happens. Outside it, a search or page
fetch raises `OfflineError` instead of touching the network — so a bug, a
leftover thread or a stray call can never quietly go online.

`BUDDY_LIVE_RESEARCH=false` removes the option altogether.
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Iterator


class OfflineError(RuntimeError):
    """A web request was attempted while Buddy is offline."""


_lock = threading.Lock()
_open = False
# The thread running the live search. Strict offline mode (BUDDY_OFFLINE_STRICT)
# lets this thread, and only while the window is open, reach the internet;
# every other thread (interviews, scoring) stays limited to this computer.
_thread = threading.local()
# One live run at a time: research is an operator action, not background work.
_run_lock = threading.Lock()


def live_research_enabled() -> bool:
    return os.environ.get("BUDDY_LIVE_RESEARCH", "true").strip().lower() not in ("0", "false", "no", "off")


def is_live() -> bool:
    with _lock:
        return _open


def thread_may_go_online() -> bool:
    """True on the research thread while its live window is open."""
    return bool(getattr(_thread, "online", False)) and is_live()


def require_live() -> None:
    if not is_live():
        raise OfflineError("Buddy is offline. Press 'Go live' to search the internet.")


def try_claim_run() -> bool:
    """Reserve the single live slot; False when a run is already going."""
    return _run_lock.acquire(blocking=False)


def release_run() -> None:
    if _run_lock.locked():
        _run_lock.release()


@contextmanager
def live_window() -> Iterator[None]:
    """Open the window for the duration of one run; always closes it."""
    global _open
    if not live_research_enabled():
        raise OfflineError("Live research is switched off (BUDDY_LIVE_RESEARCH=false).")
    with _lock:
        _open = True
    _thread.online = True
    try:
        yield
    finally:
        _thread.online = False
        with _lock:
            _open = False
