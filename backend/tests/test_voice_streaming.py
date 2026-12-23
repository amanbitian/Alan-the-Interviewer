"""voice/stream_producer.py: the loop behind the voice server's /synthesize_stream.

It is loaded from its file because voice/ is a separate program (its own
environment, run as a script), not part of the `buddy` package. No model, GPU or
torch is needed: pieces are faked as bytes."""
from __future__ import annotations

import importlib.util
import queue
import threading
import time
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "voice" / "stream_producer.py"
_spec = importlib.util.spec_from_file_location("voice_streaming", _PATH)
streaming = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(streaming)


class CountingLock:
    """A lock that counts how often it was taken."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.taken = 0

    def __enter__(self):
        self._lock.acquire()
        self.taken += 1
        return self

    def __exit__(self, *exc):
        self._lock.release()

    def acquire(self, timeout: float = -1) -> bool:
        return self._lock.acquire(timeout=timeout)

    def release(self) -> None:
        self._lock.release()


def _drain(chunks: "queue.Queue[object]") -> list:
    out = []
    while True:
        item = chunks.get(timeout=3)
        out.append(item)
        if item is None:
            return out


def _run(pieces, generate, chunks, cancelled, lock, **kw) -> threading.Thread:
    t = threading.Thread(target=streaming.produce, args=(pieces, generate, chunks, cancelled, lock), kwargs=kw, daemon=True)
    t.start()
    return t


def test_every_piece_is_queued_in_order_with_gaps_and_the_end_marker():
    chunks: queue.Queue = queue.Queue(maxsize=16)
    t = _run(["a", "b", "c"], lambda i, p: p.encode(), chunks, threading.Event(), threading.Lock(), gap=b"-")
    assert _drain(chunks) == [b"a", b"-", b"b", b"-", b"c", None]
    t.join(2)


def test_the_model_lock_is_taken_once_per_piece_not_once_per_reply():
    lock = CountingLock()
    chunks: queue.Queue = queue.Queue(maxsize=16)
    _run(["a", "b", "c", "d"], lambda i, p: b"x", chunks, threading.Event(), lock)
    _drain(chunks)
    assert lock.taken == 4  # a whole-reply lock would be 1


def test_a_stalled_reader_does_not_keep_the_model_locked():
    # Room for one item only and nobody reading: the producer ends up waiting to
    # push. It must not be holding the lock then, or every other request hangs.
    lock = CountingLock()
    chunks: queue.Queue = queue.Queue(maxsize=1)
    cancelled = threading.Event()
    producer = _run(["a", "b", "c"], lambda i, p: b"x", chunks, cancelled, lock, gap=b"-")
    time.sleep(0.4)  # long enough for it to fill the queue and block on the next push
    assert producer.is_alive()
    assert lock.acquire(timeout=1), "the producer is blocked on a push while holding the model lock"
    lock.release()
    cancelled.set()
    producer.join(2)
    assert not producer.is_alive()


def test_a_reader_that_leaves_stops_the_generation():
    generated: list[int] = []

    def generate(i, piece):
        generated.append(i)
        return b"x"

    chunks: queue.Queue = queue.Queue(maxsize=1)
    cancelled = threading.Event()
    producer = _run([str(n) for n in range(50)], generate, chunks, cancelled, threading.Lock(), gap=b"-")
    time.sleep(0.3)
    cancelled.set()
    producer.join(2)
    assert not producer.is_alive()
    assert len(generated) < 50  # it did not carry on generating for nobody


def test_nothing_is_generated_when_the_reader_is_already_gone():
    generated: list[int] = []
    cancelled = threading.Event()
    cancelled.set()
    chunks: queue.Queue = queue.Queue(maxsize=4)
    streaming.produce(["a", "b"], lambda i, p: generated.append(i) or b"x", chunks, cancelled, threading.Lock())
    assert generated == []


def test_a_response_that_was_never_closed_is_given_up_on():
    chunks: queue.Queue = queue.Queue(maxsize=1)
    cancelled = threading.Event()
    producer = _run(["a", "b", "c"], lambda i, p: b"x", chunks, cancelled, threading.Lock(),
                    idle_limit_s=0.3, poll_s=0.05)
    producer.join(3)
    assert not producer.is_alive()
    assert cancelled.is_set()


def test_a_failure_is_queued_as_the_error_and_the_stream_still_ends():
    boom = RuntimeError("model failed")

    def generate(i, piece):
        if i == 1:
            raise boom
        return b"x"

    chunks: queue.Queue = queue.Queue(maxsize=16)
    _run(["a", "b", "c"], generate, chunks, threading.Event(), threading.Lock(), gap=b"-")
    assert _drain(chunks) == [b"x", boom, None]


def test_the_wait_for_the_model_is_reported_per_piece():
    waits: list[tuple[int, float]] = []
    lock = threading.Lock()
    lock.acquire()  # another request is speaking
    chunks: queue.Queue = queue.Queue(maxsize=16)
    _run(["a"], lambda i, p: b"x", chunks, threading.Event(), lock, on_wait=lambda i, w: waits.append((i, w)))
    time.sleep(0.3)
    lock.release()
    _drain(chunks)
    assert waits and waits[0][0] == 0 and waits[0][1] >= 0.2


def test_a_waiting_request_gets_the_model_before_the_reply_in_progress_takes_it_back():
    # A speaks four pieces; B arrives while A's first is being made. With one lock
    # per piece and a first-come-first-served hand-over, B is next, not last.
    lock = streaming.FairLock()
    order: list[str] = []

    def make(name: str):
        def generate(i, piece):
            order.append(f"{name}{i}")
            time.sleep(0.15)
            return b"x"
        return generate

    a_chunks: queue.Queue = queue.Queue(maxsize=16)
    b_chunks: queue.Queue = queue.Queue(maxsize=16)
    a = _run(["1", "2", "3", "4"], make("A"), a_chunks, threading.Event(), lock)
    time.sleep(0.05)
    b = _run(["1"], make("B"), b_chunks, threading.Event(), lock)
    a.join(5)
    b.join(5)
    assert order == ["A0", "B0", "A1", "A2", "A3"]


def test_the_fair_lock_is_exclusive_and_first_come_first_served():
    lock = streaming.FairLock()
    inside = 0
    peak = 0
    served: list[int] = []
    guard = threading.Lock()

    def worker(n: int):
        nonlocal inside, peak
        with lock:
            with guard:
                inside += 1
                peak = max(peak, inside)
                served.append(n)
            time.sleep(0.02)
            with guard:
                inside -= 1

    holder = threading.Thread(target=lambda: (lock.__enter__(), time.sleep(0.2), lock.__exit__(None, None, None)))
    holder.start()
    time.sleep(0.05)
    threads = []
    for n in range(5):
        t = threading.Thread(target=worker, args=(n,))
        t.start()
        threads.append(t)
        time.sleep(0.01)  # a clear arrival order
    for t in threads + [holder]:
        t.join(5)
    assert peak == 1
    assert served == [0, 1, 2, 3, 4]
    assert not lock.locked()


def test_a_waiter_that_is_interrupted_does_not_block_the_others():
    lock = streaming.FairLock()
    lock.__enter__()
    outcome: dict = {}

    def doomed():
        try:
            with lock:
                outcome["doomed"] = "got it"
        except RuntimeError:
            outcome["doomed"] = "interrupted"

    # Give a waiter a failure while it waits, by making the wait itself raise.
    real_wait = lock._cond.wait
    calls = {"n": 0}

    def flaky_wait(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("interrupted")
        return real_wait(*a, **k)

    lock._cond.wait = flaky_wait  # type: ignore[method-assign]
    t = threading.Thread(target=doomed)
    t.start()
    t.join(2)
    assert outcome["doomed"] == "interrupted"
    lock._cond.wait = real_wait  # type: ignore[method-assign]
    lock.__exit__(None, None, None)
    with lock:  # the failed waiter left nothing behind
        pass


@pytest.mark.parametrize("pieces", [[], ["only"]])
def test_edge_sizes(pieces):
    chunks: queue.Queue = queue.Queue(maxsize=4)
    _run(pieces, lambda i, p: b"x", chunks, threading.Event(), threading.Lock())
    assert _drain(chunks) == ([b"x", None] if pieces else [None])
