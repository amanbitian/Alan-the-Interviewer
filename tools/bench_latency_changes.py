"""Before / after check of the latency changes, without a model or a GPU.

    python tools/bench_latency_changes.py

What is measured and what is not:

* SQLite commit time is real: this machine's disk, WAL, FULL vs NORMAL. It is a
  check that the database is NOT the bottleneck (a commit is a fraction of a
  millisecond), which is why the default stays FULL.
* The live-call budget and the voice-server hand-over run the REAL code
  (BrainLlmClient with a fake HTTP server; voice/stream_producer.py) with the model's
  time replaced by sleeps, scaled down so the run takes seconds. They show what the
  code does when a model is slow or stuck, not how fast a real model is.
* The early follow-up pick is a model of the mechanism with assumed times; the real
  gain depends on whether the inference server can run two requests at once.

None of this replaces the live measurement: run evaluation/latency_report.py on a
real interview, with and without each switch, to see the effect on your models.
"""
from __future__ import annotations

import importlib.util
import queue
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import pytest  # noqa: E402

from buddy.services.buddy.brain import brain_llm_client as blc  # noqa: E402
from buddy.services.buddy.brain.brain_errors import BrainUnavailableError  # noqa: E402
from tests.test_llm_brain_client import FakeHttp, _Resp, call, make_client  # noqa: E402

_spec = importlib.util.spec_from_file_location("stream_producer", ROOT / "voice" / "stream_producer.py")
sp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sp)

LIVE = "m4_evaluator_fast"


def row(name: str, before: str, after: str, note: str = "") -> None:
    print(f"{name:<44}{before:>16}{after:>16}   {note}")


# ── 1. SQLite commit time (real) ──────────────────────────────────────────────


def sqlite_commit_ms(mode: str, n: int = 400) -> tuple[float, float]:
    with tempfile.TemporaryDirectory() as d:
        db = sqlite3.connect(str(Path(d) / "t.db"), isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(f"PRAGMA synchronous={mode}")
        db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, body TEXT)")
        times = []
        for i in range(n):
            t0 = time.perf_counter()
            db.execute("BEGIN")
            db.execute("INSERT INTO t (body) VALUES (?)", ("x" * 2000,))
            db.execute("COMMIT")
            times.append((time.perf_counter() - t0) * 1000)
        db.close()
    times.sort()
    return statistics.median(times), times[int(len(times) * 0.95) - 1]


# ── 2. Live-call time budget (real client, scaled time) ───────────────────────


def _client(**llm):
    mp = pytest.MonkeyPatch()
    llm.setdefault("timeout_multiplier", 1.0)
    llm.setdefault("fallback_enabled", False)
    mp.setitem(blc.CALL_TIMEOUTS_MS, LIVE, 1000)  # the call type's whole time budget: 1 s
    return mp, make_client(mp, http=llm.pop("http"), **llm)


def failing_model_seconds(deadline: bool) -> float:
    """A model that takes 0.5 s to fail each time. Time until the turn gives up."""
    def on_post(url, body):
        if url.endswith("/api/chat"):
            time.sleep(0.5)
            return _Resp(500, {}, "crashed")
        return None

    mp, client = _client(http=FakeHttp(on_post=on_post), live_deadline=deadline)
    t0 = time.monotonic()
    try:
        call(client, LIVE)
    except BrainUnavailableError:
        pass
    finally:
        mp.undo()
    return time.monotonic() - t0


def stuck_slot_seconds(deadline: bool) -> tuple[float, bool]:
    """Another live call holds the only slot for 3 s. (time until this call returns, served?)"""
    release = threading.Event()
    sent = []

    def on_post(url, body):
        if url.endswith("/api/chat"):
            sent.append(1)
            if len(sent) == 1:  # only the first call is stuck; the next one is fast
                release.wait(3.0)
        return None

    mp, client = _client(http=FakeHttp(on_post=on_post), max_concurrent=1, live_deadline=deadline)
    first = threading.Thread(target=lambda: call(client, LIVE), daemon=True)
    first.start()
    time.sleep(0.1)
    t0 = time.monotonic()
    served = True
    try:
        call(client, LIVE)
    except BrainUnavailableError:
        served = False
    waited = time.monotonic() - t0
    release.set()
    first.join(5)
    mp.undo()
    return waited, served


# ── 3. Voice server hand-over (real loop, scaled time) ────────────────────────

PIECE_S = 0.2


def _time_b_waits(reply_lock_mode: str) -> float:
    """Reply A has 4 pieces; request B (1 piece) arrives 0.05 s later. Seconds from B's
    arrival to B's first audio."""
    lock = sp.FairLock() if reply_lock_mode == "per-piece" else threading.Lock()
    a_chunks: queue.Queue = queue.Queue(maxsize=16)
    b_chunks: queue.Queue = queue.Queue(maxsize=16)

    def gen(i, piece):
        time.sleep(PIECE_S)
        return b"x"

    if reply_lock_mode == "per-piece":
        threading.Thread(target=sp.produce, args=(list("1234"), gen, a_chunks, threading.Event(), lock), daemon=True).start()
    else:
        def whole_reply():  # the loop this replaced: one lock for every piece
            with lock:
                for i, piece in enumerate("1234"):
                    a_chunks.put(gen(i, piece))
        threading.Thread(target=whole_reply, daemon=True).start()
    time.sleep(0.05)
    t0 = time.monotonic()
    done = threading.Event()

    def b():
        with lock:
            gen(0, "1")
        done.set()

    threading.Thread(target=b, daemon=True).start()
    done.wait(5)
    return time.monotonic() - t0


# ── 4. Early follow-up pick (model of the mechanism, assumed times) ───────────


def pick_seconds(early: bool, server_slots: int, judge_s: float = 1.4, pick_s: float = 0.5) -> float:
    """Judge then pick, or both started together, on a server with `server_slots`
    parallel slots. Times are assumptions (the judge is the log.md median)."""
    slots = threading.BoundedSemaphore(server_slots)

    def model(seconds):
        with slots:
            time.sleep(seconds)

    t0 = time.monotonic()
    if early:
        t = threading.Thread(target=model, args=(pick_s,))
        t.start()
        model(judge_s)
        t.join()
    else:
        model(judge_s)
        model(pick_s)
    return time.monotonic() - t0


def main() -> None:
    print(f"{'':<44}{'before':>16}{'after':>16}")
    print("-" * 96)
    full_med, full_p95 = sqlite_commit_ms("FULL")
    norm_med, norm_p95 = sqlite_commit_ms("NORMAL")
    row("SQLite commit, median (real disk)", f"{full_med:.2f} ms", f"{norm_med:.2f} ms", "FULL (kept) vs NORMAL (not applied)")
    row("SQLite commit, p95 (real disk)", f"{full_p95:.2f} ms", f"{norm_p95:.2f} ms", "too small to matter: DB is not the bottleneck")

    old, new = failing_model_seconds(False), failing_model_seconds(True)
    row("Model failing slowly: turn gives up after", f"{old:.2f} s", f"{new:.2f} s", "budget 1.0 s; fail 0.5 s each try")
    old_w, old_ok = stuck_slot_seconds(False)
    new_w, new_ok = stuck_slot_seconds(True)
    row("Slot stuck 3 s: caller waits", f"{old_w:.2f} s", f"{new_w:.2f} s",
        f"served: {old_ok} -> {new_ok} (bounded failure, not a speed-up)")

    b_old, b_new = _time_b_waits("whole-reply"), _time_b_waits("per-piece")
    row("Voice: 2nd request waits for first audio", f"{b_old:.2f} s", f"{b_new:.2f} s", "reply A = 4 pieces of 0.2 s")

    for slots in (1, 2):
        before, after = pick_seconds(False, slots), pick_seconds(True, slots)
        row(f"Early pick, server with {slots} slot(s) (model)", f"{before:.2f} s", f"{after:.2f} s",
            "judge 1.4 s + pick 0.5 s (assumed)")
    print("\nReal rows: SQLite. Scaled rows: live-call budget and voice hand-over run the real code with sleeps for the model.")
    print("Modelled rows: early pick, with assumed times: it only helps where the server runs two requests at once.")


if __name__ == "__main__":
    main()
