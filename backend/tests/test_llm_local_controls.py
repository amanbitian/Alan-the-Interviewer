"""Local LLM controls on the Ollama path: keep-alive, the context-window
guard and the evaluator pre-warm.

Why they exist (measured on the recorded local sessions): the model was being
reloaded between a candidate's answers, so the per-turn evaluator re-read its
whole ~3,700-token prompt (22-31 s) instead of reusing the server's cache
(~3 s); and a prompt longer than `num_ctx` is truncated by Ollama without an
error.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy.services.buddy.brain import evaluator_warm_up  # noqa: E402
from buddy.services.buddy.brain.brain_llm_client import (  # noqa: E402
    CTX_OUTPUT_RESERVE_TOKENS,
    BrainCallArgs,
    estimate_prompt_tokens,
    fit_num_ctx,
)
from tests.test_brain_llm_content import Wire, make_client  # noqa: E402

CHAT_REPLY = (200, {"message": {"role": "assistant", "content": '{"ok": true}'}, "prompt_eval_count": 40, "eval_count": 4})


def ollama() -> Wire:
    return Wire({"/api/version": (200, {"version": "0.9.0"}), "/api/chat": CHAT_REPLY})


def text_call(user: str = "USER", call_type: str = "m5_scorer_lightweight", max_tokens: int = 128, model=None) -> BrainCallArgs:
    return BrainCallArgs(model=model, system="SYSTEM", user=user, maxTokens=max_tokens, sessionId="s", callType=call_type)


# ── keep-alive ──────────────────────────────────────────────────────────────


def test_every_ollama_call_asks_the_server_to_keep_the_model_loaded(monkeypatch):
    wire = ollama()
    client, _trace = make_client(monkeypatch, wire, BUDDY_LLM_KEEP_ALIVE="-1")
    client.call(text_call())
    (body,) = wire.bodies("/api/chat")
    # A JSON number, not the string "-1" (which Ollama rejects as a duration).
    assert body["keep_alive"] == -1 and isinstance(body["keep_alive"], int)


@pytest.mark.parametrize("value, sent", [("10m", "10m"), ("300", 300), ("0.5", 0.5)])
def test_keep_alive_durations_and_seconds(monkeypatch, value, sent):
    wire = ollama()
    client, _trace = make_client(monkeypatch, wire, BUDDY_LLM_KEEP_ALIVE=value)
    client.call(text_call())
    assert wire.bodies("/api/chat")[0]["keep_alive"] == sent


# ── context-window guard ────────────────────────────────────────────────────


def test_fit_num_ctx_keeps_the_normal_window_when_the_prompt_fits():
    assert fit_num_ctx(16384, 32768, 5_000, 512) == 16384
    # `num_predict` is a ceiling (M1 asks for 24k); only the reserve counts.
    assert fit_num_ctx(16384, 32768, 16384 - CTX_OUTPUT_RESERVE_TOKENS, 24_000) == 16384


def test_fit_num_ctx_grows_only_as_far_as_needed_and_never_past_the_ceiling():
    assert fit_num_ctx(16384, 32768, 12_000, 24_000) == 32768
    assert fit_num_ctx(8192, 32768, 9_000, 1_000) == 16384
    assert fit_num_ctx(8192, 32768, 20_000, 1_000) == 32768
    assert fit_num_ctx(16384, 32768, 90_000, 8_192) == 32768  # still too big: the ceiling, not more
    assert fit_num_ctx(16384, 24_000, 20_000, 2_000) == 24_000  # a ceiling that is not a doubling


def test_fit_num_ctx_is_off_when_the_ceiling_is_not_above_the_base():
    assert fit_num_ctx(16384, 16384, 90_000, 8_192) == 16384
    assert fit_num_ctx(16384, 4096, 90_000, 8_192) == 16384


def test_prompt_estimate_errs_high_and_reads_text_parts():
    # Recorded: a 15,234 + 854 character evaluator call was 3,712 tokens.
    estimate = estimate_prompt_tokens([{"role": "system", "content": "x" * 15_234}, {"role": "user", "content": "y" * 854}])
    assert 3_712 < estimate < 3_712 * 1.4
    assert estimate_prompt_tokens([{"role": "user", "content": [{"type": "text", "text": "z" * 350}], "images": ["AAAA"]}]) == 116
    assert estimate_prompt_tokens([]) == 0


def test_an_oversized_prompt_gets_a_larger_window_for_that_call_only(monkeypatch, caplog):
    wire = ollama()
    client, _trace = make_client(monkeypatch, wire, BUDDY_LLM_NUM_CTX="8192", BUDDY_LLM_NUM_CTX_MAX="32768")
    client.call(text_call(user="t" * 40_000, call_type="m5_scorer_domain", max_tokens=8_192))  # ~11.4k tokens + reserve
    client.call(text_call())
    big, small = wire.bodies("/api/chat")
    assert big["options"]["num_ctx"] == 32768
    assert small["options"]["num_ctx"] == 8192
    assert "would not fit" in caplog.text


def test_the_window_bump_can_be_switched_off(monkeypatch):
    wire = ollama()
    client, _trace = make_client(monkeypatch, wire, BUDDY_LLM_NUM_CTX="8192", BUDDY_LLM_NUM_CTX_MAX="8192")
    client.call(text_call(user="t" * 40_000))
    assert wire.bodies("/api/chat")[0]["options"]["num_ctx"] == 8192


# ── warm-up ─────────────────────────────────────────────────────────────────


def test_warm_up_primes_the_system_prompt_without_tracing_or_json_mode(monkeypatch):
    wire = ollama()
    client, trace = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="true")
    client.warm_up("m4_domain", "EVALUATOR SYSTEM PROMPT")
    client._warm_up_thread.join(timeout=10)
    (body,) = wire.bodies("/api/chat")
    assert body["model"] == "fast-model"  # the live tier's model, as the real evaluator call resolves it
    assert body["messages"][0] == {"role": "system", "content": "EVALUATOR SYSTEM PROMPT"}
    assert body["options"]["num_predict"] == 1
    assert body["options"]["num_ctx"] == 8192  # same window as the real call, so no reload between them
    assert "format" not in body
    assert trace.rows == []  # not an interview call: nothing in alan_llm_calls


def test_warm_up_does_nothing_when_switched_off_or_for_a_hosted_model(monkeypatch):
    wire = ollama()
    off, _ = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="false")
    off.warm_up("m4_domain", "PROMPT")
    on, _ = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="true", BUDDY_ANTHROPIC_API_KEY="k")
    on.warm_up("m4_domain", "PROMPT", "claude-haiku-4-5")
    on.warm_up("m4_domain", "   ")
    for client in (off, on):
        if client._warm_up_thread is not None:
            client._warm_up_thread.join(timeout=10)
    assert wire.bodies("/api/chat") == []


def test_warm_up_never_raises_when_the_server_is_down(monkeypatch):
    wire = Wire({"/api/version": (200, {"version": "0.9.0"}), "/api/chat": (500, {"error": "boom"})})
    client, _trace = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="true")
    client.warm_up("m4_evaluator_fast", "PROMPT")
    client._warm_up_thread.join(timeout=10)
    assert len(wire.bodies("/api/chat")) == 1


# ── which prompt is warmed for which session ────────────────────────────────


class _Prompt:
    content = "M4 PROMPT TEXT"
    modelName = "pinned-model"


class _Store:
    def __init__(self, found=True):
        self.found, self.asked = found, []

    def try_get_system_prompt_with_model(self, key, track_challenge_id):
        self.asked.append((key, track_challenge_id))
        return _Prompt() if self.found else None


class _Client:
    def __init__(self):
        self.warmed = []

    def warm_up(self, call_type, system, model=None):
        self.warmed.append((call_type, system, model))


def _wire_helper(monkeypatch, store, client, enabled=True):
    class _Llm:
        warm_up = enabled

    class _Props:
        llm = _Llm()

    class _Container:
        @staticmethod
        def get(cls):
            return client if cls.__name__ == "BrainLlmClient" else store

    monkeypatch.setattr(evaluator_warm_up, "get_properties", lambda: _Props())
    monkeypatch.setattr(evaluator_warm_up, "Container", _Container)


def test_the_evaluator_prompt_follows_the_session_track():
    assert evaluator_warm_up.evaluator_prompt_for("domain_expertise_screen") == ("m4_domain", "m4_domain")
    assert evaluator_warm_up.evaluator_prompt_for("non_technical_authenticity_screen") == ("m4_evaluator_fast", "m4_evaluator_fast")
    assert evaluator_warm_up.evaluator_prompt_for(None) == ("m4_evaluator_fast", "m4_evaluator_fast")
    assert evaluator_warm_up.evaluator_prompt_for("technical_interview") is None


def test_a_domain_session_warms_its_challenge_scoped_domain_evaluator(monkeypatch):
    store, client = _Store(), _Client()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator("domain_expertise_screen", 42)
    assert store.asked == [("m4_domain", 42)]
    # Same prompt text and same model the evaluator will send on the first answer.
    assert client.warmed == [("m4_domain", "M4 PROMPT TEXT", "pinned-model")]


def test_the_helper_stays_out_of_the_way(monkeypatch):
    store, client = _Store(), _Client()
    _wire_helper(monkeypatch, store, client, enabled=False)
    evaluator_warm_up.warm_up_evaluator("domain_expertise_screen", 42)
    assert store.asked == [] and client.warmed == []  # off: not even a prompt lookup

    store, client = _Store(found=False), _Client()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator(None, 7)
    assert client.warmed == []  # no active prompt row: nothing to warm

    class _Broken:
        def try_get_system_prompt_with_model(self, *_a):
            raise RuntimeError("db down")

    _wire_helper(monkeypatch, _Broken(), client)
    evaluator_warm_up.warm_up_evaluator(None, 7)  # must not raise
    assert client.warmed == []


# ── several prompts, in order (the follow-up writer's, then the evaluator's) ──


def test_warm_up_sequence_primes_each_prompt_in_the_order_given(monkeypatch):
    wire = ollama()
    client, trace = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="true")
    client.warm_up_sequence(
        [("dynamic_followup", "FOLLOW-UP PROMPT", None), ("m4_evaluator_fast", "EVALUATOR PROMPT", None)]
    )
    client._warm_up_thread.join(timeout=10)
    bodies = wire.bodies("/api/chat")
    # The evaluator's prompt is the last one the server saw: a server that keeps
    # one cached prompt per model is left holding it.
    assert [b["messages"][0]["content"] for b in bodies] == ["FOLLOW-UP PROMPT", "EVALUATOR PROMPT"]
    assert all(b["options"]["num_predict"] == 1 and "format" not in b for b in bodies)
    assert {b["model"] for b in bodies} == {"fast-model"}
    assert trace.rows == []


def test_warm_up_sequence_skips_what_warm_up_would_skip(monkeypatch):
    wire = ollama()
    off, _ = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="false")
    off.warm_up_sequence([("m4_evaluator_fast", "PROMPT", None)])
    assert off._warm_up_thread is None

    on, _ = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="true", BUDDY_ANTHROPIC_API_KEY="k")
    on.warm_up_sequence([("dynamic_followup", "HOSTED", "claude-haiku-4-5"), ("dynamic_followup", "  ", None)])
    assert on._warm_up_thread is None  # nothing left to warm: no thread at all
    on.warm_up_sequence(
        [("dynamic_followup", "HOSTED", "claude-haiku-4-5"), ("m4_evaluator_fast", "LOCAL", None), ("m4_domain", "", None)]
    )
    on._warm_up_thread.join(timeout=10)
    assert [b["messages"][0]["content"] for b in wire.bodies("/api/chat")] == ["LOCAL"]


def test_warm_up_sequence_carries_on_past_a_failed_prompt(monkeypatch):
    replies = iter([(500, {"error": "boom"}), CHAT_REPLY])
    wire = Wire({"/api/version": (200, {"version": "0.9.0"}), "/api/chat": lambda _body: next(replies)})
    client, _trace = make_client(monkeypatch, wire, BUDDY_LLM_WARM_UP="true")
    client.warm_up_sequence([("dynamic_followup", "FIRST", None), ("m4_evaluator_fast", "SECOND", None)])
    client._warm_up_thread.join(timeout=10)
    assert [b["messages"][0]["content"] for b in wire.bodies("/api/chat")] == ["FIRST", "SECOND"]


class _KeyedPrompt:
    def __init__(self, key):
        self.content, self.modelName = f"{key} PROMPT", None


class _KeyedStore:
    """A prompt store that knows some keys and can fail on others."""

    def __init__(self, missing=(), broken=()):
        self.missing, self.broken, self.asked = set(missing), set(broken), []

    def try_get_system_prompt_with_model(self, key, track_challenge_id):
        self.asked.append((key, track_challenge_id))
        if key in self.broken:
            raise RuntimeError("db down")
        return None if key in self.missing else _KeyedPrompt(key)


class _SequenceClient(_Client):
    def __init__(self):
        super().__init__()
        self.sequences = []

    def warm_up_sequence(self, prompts):
        self.sequences.append(list(prompts))


def test_plan_ready_warms_the_follow_up_prompt_first_and_the_evaluator_last(monkeypatch):
    store, client = _KeyedStore(), _SequenceClient()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator("domain_expertise_screen", 42, include_followup=True)
    assert store.asked == [("m4_domain", 42), ("dynamic_followup", 42)]  # both scoped to the challenge
    assert client.sequences == [
        [("dynamic_followup", "dynamic_followup PROMPT", None), ("m4_domain", "m4_domain PROMPT", None)]
    ]
    assert client.warmed == []  # one path, not both


def test_the_evaluator_is_warmed_alone_unless_the_follow_up_is_asked_for(monkeypatch):
    store, client = _KeyedStore(), _SequenceClient()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator(None, 7)  # interview start: unchanged
    assert store.asked == [("m4_evaluator_fast", 7)]
    assert client.sequences == [] and client.warmed == [("m4_evaluator_fast", "m4_evaluator_fast PROMPT", None)]


def test_a_problem_with_the_follow_up_prompt_never_costs_the_evaluator_its_warm_up(monkeypatch):
    # No active follow-up prompt row.
    store, client = _KeyedStore(missing={"dynamic_followup"}), _SequenceClient()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator(None, 7, include_followup=True)
    assert client.sequences == [] and client.warmed == [("m4_evaluator_fast", "m4_evaluator_fast PROMPT", None)]

    # The follow-up prompt lookup fails.
    store, client = _KeyedStore(broken={"dynamic_followup"}), _SequenceClient()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator(None, 7, include_followup=True)
    assert client.sequences == [] and client.warmed == [("m4_evaluator_fast", "m4_evaluator_fast PROMPT", None)]

    # A client that cannot warm a sequence (an older or stand-in client).
    store, client = _KeyedStore(), _Client()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator(None, 7, include_followup=True)
    assert client.warmed == [("m4_evaluator_fast", "m4_evaluator_fast PROMPT", None)]

    # The technical track warms its own prompt elsewhere.
    store, client = _KeyedStore(), _SequenceClient()
    _wire_helper(monkeypatch, store, client)
    evaluator_warm_up.warm_up_evaluator("technical_interview", 7, include_followup=True)
    assert store.asked == [] and client.sequences == [] and client.warmed == []
