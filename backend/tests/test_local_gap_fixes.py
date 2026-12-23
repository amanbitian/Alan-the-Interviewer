"""Small local fixes found by the 27 Nov independent review.

* `has_severe_tone`: lets the interview brain drop an acknowledgement that
  contains an accusatory word instead of losing the whole turn. It must be
  stateless, because `apply_tone_gate` carries regex state between calls and
  the parity suite depends on that state being untouched.
* `.env`: the last assignment of a name wins.
* The context-window guard cannot loop on a zero / negative base window.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy import config  # noqa: E402
from buddy.services.buddy.brain import tone_gate  # noqa: E402
from buddy.services.buddy.brain.brain_llm_client import fit_num_ctx  # noqa: E402


def test_severe_tone_is_detected_on_whole_words_only():
    assert tone_gate.has_severe_tone("Right — you had to prove the ROI to finance.")
    assert tone_gate.has_severe_tone("So did you really own that migration")
    assert tone_gate.has_severe_tone("HOW DO I KNOW that worked")
    for clean in ("Got it — the consumer side, 800 down to 470.", "They approved the design.", "It proved stable.",
                  "That improves throughput.", "", None, 42):
        assert not tone_gate.has_severe_tone(clean), clean


def test_severe_tone_check_does_not_move_the_gate_state():
    tone_gate.reset_tone_gate_state()
    # Leave real state behind, as a previous turn would.
    tone_gate.apply_tone_gate("Can you prove that?")
    before = [rule.pattern.last_index for rule in tone_gate.RULES]
    assert any(before), "the severe rule should have left a non-zero lastIndex"
    for text in ("you had to prove it", "nothing accusatory here", "did you really", ""):
        tone_gate.has_severe_tone(text)
    assert [rule.pattern.last_index for rule in tone_gate.RULES] == before
    tone_gate.reset_tone_gate_state()


def test_last_assignment_in_dotenv_wins_and_the_real_environment_still_overrides(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "# comment\n"
        "BUDDY_TEST_CTX=16384\n"
        "BUDDY_TEST_ONLY_ONCE='abc'\n"
        "\n"
        "BUDDY_TEST_CTX=32768\n"
        "BUDDY_TEST_FROM_SHELL=file\n"
    )
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("BUDDY_TEST_CTX", raising=False)
    monkeypatch.delenv("BUDDY_TEST_ONLY_ONCE", raising=False)
    monkeypatch.setenv("BUDDY_TEST_FROM_SHELL", "shell")
    try:
        config._load_dotenv()
        assert os.environ["BUDDY_TEST_CTX"] == "32768"  # appended line wins
        assert os.environ["BUDDY_TEST_ONLY_ONCE"] == "abc"
        assert os.environ["BUDDY_TEST_FROM_SHELL"] == "shell"
    finally:
        os.environ.pop("BUDDY_TEST_CTX", None)
        os.environ.pop("BUDDY_TEST_ONLY_ONCE", None)


def test_context_guard_returns_at_once_for_a_window_it_cannot_grow():
    assert fit_num_ctx(0, 32768, 9_000, 512) == 0
    assert fit_num_ctx(-1, 32768, 9_000, 512) == -1
    assert fit_num_ctx(16384, 16384, 90_000, 512) == 16384
    assert fit_num_ctx(16384, 32768, 20_000, 512) == 32768
