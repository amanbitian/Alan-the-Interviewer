"""Local addition (improved mode): transcribe an answer while the candidate pauses.

Without this, recognition starts only after the silence that ends a turn, so the
candidate waits for both. The room now sends the answer recorded so far at each
short pause (about half a second). Two things follow:

* when the pause turns out to be the end, the text is already there, so a more
  accurate and slower speech model costs no extra waiting;
* the room can read the text. Whisper leaves out the full stop when a sentence
  was cut short, which tells a thinking pause from a finished answer
  (frontend lib/endOfTurn.ts).

A long answer is recognised in parts: once 20 s or more have been transcribed up
to a pause, that text is kept and later requests only do the rest. On the
recorded answers a 107 s answer finished in 0.9 s instead of 5.7 s with the same
word error. Cutting at every short pause was tried and dropped: it raised the
word error from 16% to 24%.

Nothing here can lose words: the room names the request that covered everything
it heard (`seq`), and any mismatch makes the server transcribe the full audio.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Optional

from buddy.config import get_properties
from buddy.services.buddy.speech_to_text_service import WHISPER_SAMPLE_RATE, SpeechToTextService, decode_audio

logger = logging.getLogger("buddy.early_transcript")

KEEP_AFTER_SECONDS = 20
OVERLAP_SAMPLES = WHISPER_SAMPLE_RATE // 5  # the pause itself, so no word is cut
MAX_ENTRIES = 200
PENDING_WAIT_SECONDS = 20
ENTRY_TTL_SECONDS = 30 * 60


def early_transcript_enabled(stt: SpeechToTextService) -> bool:
    on = (os.environ.get("BUDDY_EARLY_TRANSCRIPT") or "true").strip().lower() not in ("0", "false", "no", "off")
    return on and get_properties().improved and stt.is_enabled()


class _Entry:
    def __init__(self, capture_id: str) -> None:
        self.capture_id = capture_id
        self.lock = threading.Lock()
        self.pending: dict[int, threading.Event] = {}
        self.touched = time.monotonic()
        self.kept_text = ""
        self.kept_samples = 0
        self.seq: Optional[int] = None
        self.text = ""


class EarlyTranscripts:
    """One entry per session: only one answer is being spoken at a time."""

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}
        self._lock = threading.Lock()

    def _entry(self, session_id: str, capture_id: str, create: bool) -> Optional[_Entry]:
        with self._lock:
            now = time.monotonic()
            for key in [k for k, e in self._entries.items() if now - e.touched > ENTRY_TTL_SECONDS]:
                del self._entries[key]
            entry = self._entries.get(session_id)
            if entry is not None and entry.capture_id != capture_id:
                entry = None
            if entry is None and create:
                if session_id not in self._entries and len(self._entries) >= MAX_ENTRIES:
                    del self._entries[min(self._entries, key=lambda k: self._entries[k].touched)]
                entry = self._entries[session_id] = _Entry(capture_id)
            if entry is not None:
                entry.touched = now
            return entry

    def hear(
        self, stt: SpeechToTextService, session_id: str, capture_id: str, seq: int, audio: bytes,
        hotwords: Optional[str] = None,
    ) -> Optional[str]:
        """The text of the answer so far, or None when it could not be recognised."""
        entry = self._entry(session_id, capture_id, create=True)
        assert entry is not None
        with entry.lock:
            if entry.seq is not None and seq <= entry.seq:
                return entry.text  # a retry, or requests that arrived out of order
            kept = (entry.kept_text, entry.kept_samples)
            done = entry.pending.setdefault(seq, threading.Event())
        # Not under the lock: a request the candidate talked past must not hold up
        # the one that covers the end of their answer.
        try:
            out = self._recognise(stt, kept, audio, hotwords)
            if out is None:
                return None
            text, samples = out
            with entry.lock:
                if entry.seq is None or seq > entry.seq:
                    entry.seq, entry.text = seq, text
                if samples - entry.kept_samples >= KEEP_AFTER_SECONDS * WHISPER_SAMPLE_RATE:
                    entry.kept_text, entry.kept_samples = text, samples
            return text
        finally:
            with entry.lock:
                entry.pending.pop(seq, None)
            done.set()

    def finish(
        self, stt: SpeechToTextService, session_id: str, capture_id: Optional[str], seq: Optional[int], audio: bytes,
        hotwords: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """The transcript of the submitted answer, shaped like
        `SpeechToTextService.transcribe`. None: nothing to reuse, transcribe as usual."""
        entry = self._entry(session_id, capture_id, create=False) if capture_id else None
        if entry is None:
            return None
        started = time.monotonic()
        with entry.lock:
            pending = entry.pending.get(seq) if seq is not None else None
        if pending is not None:
            pending.wait(PENDING_WAIT_SECONDS)  # still being recognised
        with entry.lock:
            reused = seq is not None and entry.seq == seq
            text: Optional[str] = entry.text if reused else None
            kept = (entry.kept_text, entry.kept_samples)
        if not reused:
            out = self._recognise(stt, kept, audio, hotwords) if kept[1] else None
            if out is None:
                return None
            text = out[0]
        latency_ms = int((time.monotonic() - started) * 1000)
        logger.info("[BuddyStt] early transcript used %s", {"sessionId": session_id, "reused": reused, "latencyMs": latency_ms})
        return {"text": text, "provider": "whisper", "latencyMs": latency_ms, "audioSeconds": None}

    @staticmethod
    def _recognise(
        stt: SpeechToTextService, kept: tuple[str, int], audio: bytes, hotwords: Optional[str]
    ) -> Optional[tuple[str, int]]:
        """The whole text and the number of samples it covers; `kept` is done already."""
        try:
            samples = decode_audio(audio)
            start = max(0, kept[1] - OVERLAP_SAMPLES)
            rest = samples[start:]
            part = stt.transcribe_samples(rest, hotwords) if len(rest) else ""
        except Exception as err:  # noqa: BLE001 - the normal path still has the audio
            logger.warning("[BuddyStt] early transcription failed %s", {"error": str(err)})
            return None
        if part is None:
            return None
        return " ".join(t for t in (kept[0], part) if t), len(samples)


early_transcripts = EarlyTranscripts()
