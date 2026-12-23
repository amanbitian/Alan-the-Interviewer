"""Local addition: run the live judge while the candidate is still pausing.

After an answer ends, Buddy waits about 1.2 s (a finished sentence) to 2.2 s before
deciding the candidate is done. The judge (M4) only starts after that, so this wait
and the model call add up. The room already sends the answer so far at each short
pause (`early_transcript.py`); with BUDDY_LLM_SPECULATIVE_JUDGE on, a text that looks
like a finished sentence also starts the judge right away, using exactly the input
the real turn would send.

The rule that keeps this safe: a speculative result is used only when the input the
real turn is about to send is IDENTICAL to the one it was computed from (same answer
text, question, stage, counters, ack plan, conversation tail). Anything else, such as
the candidate going on or the state having moved, is a miss and the turn runs the
judge as usual. A speculative run writes nothing: it only reads state and calls the
model. A wasted run costs one model call.

This module is the bookkeeping (no model, no database), so it can be tested alone.
"""
from __future__ import annotations

import copy
import json
import logging
import re
import threading
import time
from typing import Any, Optional

logger = logging.getLogger("buddy.speculative_judge")

MAX_RUNS_PER_TURN = 4        # started per session before the real turn takes one
MAX_IN_FLIGHT = 2            # not yet finished, per session
MAX_KEPT = 3                 # finished or running entries kept to match against
ENTRY_TTL_S = 120.0
MAX_SESSIONS = 256
KEY_WAIT_S = 2.0             # the key is known as soon as the input is built
MIN_WORDS = 6

_FINISHED = re.compile(r"[.?!][\"')\]]*\s*$")


def looks_finished(text: str) -> bool:
    """A finished sentence of some length: the only text worth judging early."""
    text = (text or "").strip()
    return len(text.split()) >= MIN_WORDS and bool(_FINISHED.search(text))


def key_of(args: dict) -> str:
    """The judge input as one comparable string. Equal strings mean the model is
    sent the same thing; anything that cannot be rendered stably simply never
    matches (a miss, never a wrong hit)."""
    return json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)


class Run:
    def __init__(self, session_id: str, text: str) -> None:
        self.session_id = session_id
        self.text = text
        self.started = time.monotonic()
        self.key: Optional[str] = None
        self.key_ready = threading.Event()
        self.done = threading.Event()
        self.result: Any = None
        self.pick: Any = None        # (recruiter points, probe or None) when worked out
        self.error: Optional[str] = None

    def set_key(self, key: str) -> None:
        self.key = key
        self.key_ready.set()

    def succeed(self, result: Any, pick: Any = None) -> None:
        self.result, self.pick = result, pick
        self.done.set()

    def fail(self, error: str) -> None:
        self.error = error
        self.key_ready.set()
        self.done.set()


class SpeculativeJudges:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, list[Run]] = {}
        self._starts: dict[str, int] = {}
        self.stats = {"started": 0, "hit": 0, "miss": 0, "failed": 0, "none": 0}

    def _purge(self, now: float) -> None:
        for sid in [s for s, runs in self._runs.items() if all(now - r.started > ENTRY_TTL_S for r in runs)]:
            self._runs.pop(sid, None)
            self._starts.pop(sid, None)
        while len(self._runs) > MAX_SESSIONS:
            oldest = min(self._runs, key=lambda s: min(r.started for r in self._runs[s]))
            self._runs.pop(oldest, None)
            self._starts.pop(oldest, None)

    def begin(self, session_id: str, text: str) -> Optional[Run]:
        """A run to fill in, or None when one is not worth starting."""
        text = (text or "").strip()
        if not looks_finished(text):
            return None
        now = time.monotonic()
        with self._lock:
            self._purge(now)
            runs = self._runs.setdefault(session_id, [])
            runs[:] = [r for r in runs if now - r.started <= ENTRY_TTL_S]
            if any(r.text == text for r in runs):
                return None
            if self._starts.get(session_id, 0) >= MAX_RUNS_PER_TURN:
                return None
            if sum(1 for r in runs if not r.done.is_set()) >= MAX_IN_FLIGHT:
                return None
            run = Run(session_id, text)
            runs.append(run)
            del runs[:-MAX_KEPT]
            self._starts[session_id] = self._starts.get(session_id, 0) + 1
            self.stats["started"] += 1
            return run

    def take(self, session_id: str, key: str, wait_s: float) -> Optional[Run]:
        """The finished run whose input was exactly `key`, else None. Ends this
        turn's speculation either way."""
        with self._lock:
            runs = self._runs.pop(session_id, None)
            self._starts.pop(session_id, None)
        if not runs:
            return None
        deadline = time.monotonic() + KEY_WAIT_S
        for run in reversed(runs):
            run.key_ready.wait(max(0.0, deadline - time.monotonic()))
            if run.key != key:
                continue
            if not run.done.wait(wait_s) or run.error is not None or run.result is None:
                with self._lock:
                    self.stats["failed"] += 1
                logger.info("[speculative-judge] matching run unusable %s",
                            {"sessionId": session_id, "error": run.error, "finished": run.done.is_set()})
                return None
            with self._lock:
                self.stats["hit"] += 1
            return run
        with self._lock:
            self.stats["miss"] += 1
        return None

    def forget(self, session_id: str) -> None:
        with self._lock:
            self._runs.pop(session_id, None)
            self._starts.pop(session_id, None)

    @staticmethod
    def result_of(run: Run) -> Any:
        return copy.deepcopy(run.result)


speculative_judges = SpeculativeJudges()
