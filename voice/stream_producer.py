"""The producer side of /synthesize_stream, kept free of torch and numpy so it can
be tested without a GPU or a model.

Two problems with the loop this replaces:

* The model lock was held for a whole multi-sentence reply, so a second request
  (another interview, or a filler clip) waited for every sentence of the first
  before it got a single one. Now the lock is taken one piece at a time.
* The producer pushed into a bounded queue while holding that lock. When the
  listener went away mid-reply the queue filled, the producer blocked inside the
  lock, and every later request waited for ever. Now nothing is pushed while the
  lock is held, a push gives up when the reader is gone, and the reader tells the
  producer to stop when its response ends.
"""
from __future__ import annotations

import collections
import queue
import threading
from typing import Callable, Optional


class FairLock:
    """A lock that hands over in the order requests arrived (threading.Lock does
    not): with the model lock taken once per piece, a reply that is mid-way would
    otherwise be free to take it straight back from a request that has been
    waiting, and the waiting request would gain nothing."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._waiting: "collections.deque[object]" = collections.deque()
        self._held = False

    def __enter__(self) -> "FairLock":
        me = object()
        with self._cond:
            self._waiting.append(me)
            try:
                while self._held or self._waiting[0] is not me:
                    self._cond.wait()
            except BaseException:
                self._waiting.remove(me)
                self._cond.notify_all()
                raise
            self._waiting.popleft()
            self._held = True
        return self

    def __exit__(self, *exc: object) -> None:
        with self._cond:
            self._held = False
            self._cond.notify_all()

    def locked(self) -> bool:
        with self._cond:
            return self._held


# A push waits this long between looks at `cancelled`, and gives up entirely when
# the reader takes nothing for IDLE_LIMIT_S (a response that was never closed).
PUSH_POLL_S = 0.25
IDLE_LIMIT_S = 120.0


def push(chunks: "queue.Queue[object]", item: object, cancelled: threading.Event,
         idle_limit_s: float = IDLE_LIMIT_S, poll_s: float = PUSH_POLL_S) -> bool:
    """Put `item` on the queue. False when the reader is gone (nothing was pushed)."""
    waited = 0.0
    while not cancelled.is_set():
        try:
            chunks.put(item, timeout=poll_s)
            return True
        except queue.Full:
            waited += poll_s
            if waited >= idle_limit_s:
                cancelled.set()
    return False


def produce(
    pieces: list[str],
    generate: Callable[[int, str], bytes],
    chunks: "queue.Queue[object]",
    cancelled: threading.Event,
    lock: threading.Lock,
    gap: bytes = b"",
    on_wait: Optional[Callable[[int, float], None]] = None,
    idle_limit_s: float = IDLE_LIMIT_S,
    poll_s: float = PUSH_POLL_S,
) -> None:
    """Generate each piece under the lock and queue its audio, first piece first.

    `generate(i, piece)` returns that piece's audio (it runs with the lock held and
    must leave the model ready for the next holder). Errors are queued as the
    exception object; the end of the stream is always queued as None."""
    import time

    try:
        for i, piece in enumerate(pieces):
            if cancelled.is_set():
                return
            t_wait = time.time()
            with lock:
                if on_wait is not None:
                    on_wait(i, time.time() - t_wait)
                if cancelled.is_set():
                    return
                audio = generate(i, piece)
            if i and gap and not push(chunks, gap, cancelled, idle_limit_s, poll_s):
                return
            if not push(chunks, audio, cancelled, idle_limit_s, poll_s):
                return
    except Exception as err:  # noqa: BLE001 - the reader aborts the response on it
        push(chunks, err, cancelled, idle_limit_s, poll_s)
    finally:
        push(chunks, None, cancelled, idle_limit_s, poll_s)
