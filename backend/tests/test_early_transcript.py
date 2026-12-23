"""Local addition: transcription during the candidate's pauses (early_transcript.py)."""
from __future__ import annotations

import io
import threading
import uuid
import wave

import numpy as np
import pytest

from buddy.services.buddy.early_transcript import EarlyTranscripts

SR = 16_000
CAP = str(uuid.uuid4())


def audio(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes(np.zeros(int(seconds * SR), dtype=np.int16).tobytes())
    return buf.getvalue()


class Stt:
    """Says how many whole seconds it was given."""

    def __init__(self) -> None:
        self.heard: list[float] = []

    def transcribe_samples(self, samples, hotwords=None):
        self.heard.append(round(len(samples) / SR, 1))
        return f"part{len(self.heard)}."


def test_the_text_is_reused_when_nothing_was_said_after_it():
    pytest.importorskip("av")
    early, stt = EarlyTranscripts(), Stt()
    assert early.hear(stt, "s", CAP, 1, audio(5)) == "part1."
    out = early.finish(stt, "s", CAP, 1, audio(6))
    assert out["text"] == "part1." and out["provider"] == "whisper" and stt.heard == [5.0]


def test_speech_after_the_last_request_is_never_lost():
    pytest.importorskip("av")
    early, stt = EarlyTranscripts(), Stt()
    early.hear(stt, "s", CAP, 1, audio(5))
    # The room heard something later, so it names no request (or a newer one):
    # short answers go through the normal full transcription.
    assert early.finish(stt, "s", CAP, None, audio(8)) is None
    assert early.finish(stt, "s", CAP, 2, audio(8)) is None


def test_a_long_answer_keeps_what_was_recognised():
    pytest.importorskip("av")
    early, stt = EarlyTranscripts(), Stt()
    early.hear(stt, "s", CAP, 1, audio(25))
    assert early.hear(stt, "s", CAP, 2, audio(31)) == "part1. part2."
    assert stt.heard == [25.0, 6.2]  # 6 s of new audio and the overlap in the pause
    out = early.finish(stt, "s", CAP, None, audio(34))
    assert out["text"] == "part1. part3." and stt.heard[-1] == 9.2


def test_another_capture_or_session_shares_nothing():
    pytest.importorskip("av")
    early, stt = EarlyTranscripts(), Stt()
    early.hear(stt, "s", CAP, 1, audio(25))
    assert early.finish(stt, "other", CAP, 1, audio(25)) is None
    assert early.finish(stt, "s", str(uuid.uuid4()), 1, audio(25)) is None
    assert early.finish(stt, "s", None, None, audio(25)) is None


def test_a_failure_leaves_the_normal_path():
    early = EarlyTranscripts()
    assert early.hear(Stt(), "s", CAP, 1, b"not audio") is None
    assert early.finish(Stt(), "s", CAP, 1, b"not audio") is None


def test_the_submit_waits_for_a_request_in_progress():
    pytest.importorskip("av")
    early, started, go = EarlyTranscripts(), threading.Event(), threading.Event()

    class Slow(Stt):
        def transcribe_samples(self, samples, hotwords=None):
            started.set()
            go.wait(5)
            return super().transcribe_samples(samples, hotwords)

    stt = Slow()
    t = threading.Thread(target=early.hear, args=(stt, "s", CAP, 1, audio(3)))
    t.start()
    started.wait(5)
    threading.Timer(0.1, go.set).start()
    assert early.finish(stt, "s", CAP, 1, audio(4))["text"] == "part1."
    t.join(5)


def test_switch(improved_mode, monkeypatch):
    from buddy.services.buddy.early_transcript import early_transcript_enabled

    class On:
        def is_enabled(self):
            return True

    assert early_transcript_enabled(On())
    monkeypatch.setenv("BUDDY_EARLY_TRANSCRIPT", "false")
    assert not early_transcript_enabled(On())


# ── what Buddy says ───────────────────────────────────────────────────────────
ANSWER = "I fit transforms only on training folds with a ColumnTransformer, sort on timestamp and keep a holdout month untouched."


@pytest.mark.parametrize("ack,said", [
    ("Right — ColumnTransformer with sorted timestamps and holdout month for leakage prevention.", "Right."),
    ("got it — training folds, ColumnTransformer, holdout month.", "Got it."),
    ("So, transforms fitted on training folds.", ""),
    ("Direct — sample failed journeys.", ""),
    ("Got it — that's the base-rate effect.", "Got it — that's the base-rate effect."),
    ("Understood.", "Understood."),
    ("", ""),
])
def test_an_acknowledgement_does_not_read_the_answer_back(ack, said):
    from buddy.services.buddy.brain.conversation_guard import plain_ack

    assert plain_ack(ack, ANSWER) == said


def test_the_first_acknowledgement_does_not_welcome_the_candidate_again(improved_mode):
    from buddy.services.buddy.brain.m4_v13_ack_planner import m4_v13_opening_variant_for

    for i in range(40):
        line = m4_v13_opening_variant_for(f"s{i}").lower()
        assert "joining" not in line and "making time" not in line and "here" not in line


ORACLE = ("To separate ranking from generation I would first freeze the retrieved passages and then compare answers "
          "built from oracle context with answers from the live retriever.")


@pytest.mark.parametrize("question,replaced", [
    ("Right. How would you compare answers built from oracle context with answers from the live retriever in practice?", True),
    ("What tool did you use to compare answers built from oracle context with the live retriever?", False),
    ("How would you handle queries where the oracle context isn't available?", False),
    ("Why did you freeze the retrieved passages?", False),
])
def test_a_follow_up_that_only_repeats_the_answer_is_replaced(question, replaced):
    from buddy.services.buddy.brain.conversation_guard import replace_echo

    assert (replace_echo(question, ORACLE, True) != question) is replaced


def test_a_request_the_candidate_talked_past_does_not_block_the_last_one():
    pytest.importorskip("av")
    early, started, go = EarlyTranscripts(), threading.Event(), threading.Event()

    class OneSlow(Stt):
        def transcribe_samples(self, samples, hotwords=None):
            if len(samples) / SR < 3:
                started.set()
                go.wait(5)
                return "stale"
            return super().transcribe_samples(samples, hotwords)

    stt = OneSlow()
    t = threading.Thread(target=early.hear, args=(stt, "s", CAP, 1, audio(2)))
    t.start()
    started.wait(5)
    assert early.hear(stt, "s", CAP, 2, audio(5)) == "part1."
    go.set()
    t.join(5)
    assert early.finish(stt, "s", CAP, 2, audio(5))["text"] == "part1."
