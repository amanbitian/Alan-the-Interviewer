"""BrainLlmClient local-latency controls (roadmap B2/B12, reduce_latency C1–C4,
L16): request body per call type, fast-server routing, the live/background
priority gate, warm-up, and the Buddy Tech call-type registry.

HTTP is always faked (`client._http`); no test talks to a real server."""
from __future__ import annotations

import dataclasses
import logging
import threading
import time
import typing

import pytest

from buddy import config
from buddy.services.buddy.brain import brain_llm_client as blc
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient

BASE = "http://base:11434/v1"
FAST = "http://fast:11435/v1"


class _Resp:
    def __init__(self, status: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status
        self._payload = payload or {}
        self.text = text or str(self._payload)

    def json(self) -> dict:
        return self._payload


class FakeHttp:
    """Stands in for httpx.Client. `ollama` decides how /api/version answers;
    `on_post` can block or fail a post."""

    def __init__(self, ollama: bool = True, on_post=None) -> None:
        self.ollama = ollama
        self.on_post = on_post
        self.gets: list[str] = []
        self.posts: list[dict] = []
        self.lock = threading.Lock()

    def get(self, url, timeout=None):
        self.gets.append(url)
        if self.ollama:
            return _Resp(200, {"version": "0.12.0"})
        return _Resp(404, {}, "not found")

    def post(self, url, headers=None, json=None, timeout=None):
        with self.lock:
            self.posts.append({"url": url, "body": json, "time": time.monotonic()})
        if self.on_post is not None:
            out = self.on_post(url, json)
            if out is not None:
                return out
        if url.endswith("/api/chat"):
            return _Resp(200, {"message": {"content": '{"ok": true}'}, "prompt_eval_count": 10, "eval_count": 3})
        return _Resp(200, {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {}})


class FakeLog:
    def __init__(self) -> None:
        self.records: list = []

    def record(self, data) -> None:
        self.records.append(data)


def make_client(monkeypatch, http: FakeHttp | None = None, **llm) -> BrainLlmClient:
    props = config.get_properties()
    llm.setdefault("base_url", BASE)
    llm.setdefault("fast_base_url", None)
    llm.setdefault("default_model", "qwen2.5:7b-instruct")
    llm.setdefault("fast_model", "qwen2.5:7b-instruct")
    llm.setdefault("warm_up", False)
    # Gate off unless a test turns it on (the real 900 s max wait would hang).
    llm.setdefault("live_priority_window_s", 0)
    llm.setdefault("background_max_wait_s", 0)
    patched = dataclasses.replace(props, llm=dataclasses.replace(props.llm, **llm))
    monkeypatch.setattr(blc, "get_properties", lambda: patched)
    monkeypatch.setattr(blc, "LIVE_GATE_POLL_S", 0.02)
    client = BrainLlmClient()
    client._http = http or FakeHttp()
    client.llm_call_log = FakeLog()
    return client


def call(client: BrainLlmClient, call_type: str, **kw) -> blc.BrainCallResult:
    args = dict(model=None, system="SYS", user="USER", maxTokens=100, sessionId="s1", callType=call_type)
    args.update(kw)
    return client.call(BrainCallArgs(**args))


def chat_posts(http: FakeHttp) -> list[dict]:
    return [p for p in http.posts if p["url"].endswith("/api/chat")]


# ── request body per call type (B2 / C2 / L16) ──────────────────────────────


class TestOllamaRequestBody:
    def test_m4_sends_think_false_keep_alive_and_json(self, monkeypatch):
        client = make_client(monkeypatch, keep_alive="-1", num_ctx=16384, num_ctx_fast=8192)
        call(client, "m4_evaluator_fast")
        body = chat_posts(client._http)[0]["body"]
        assert body["think"] is False
        assert body["keep_alive"] == -1  # a number: Ollama rejects the string "-1"
        assert body["format"] == "json"
        assert body["options"]["num_predict"] == 100
        # One shared server + one shared model: the fast window would make
        # Ollama reload the model on every tier switch, so the full one is kept.
        assert body["options"]["num_ctx"] == 16384

    def test_fast_tier_uses_fast_ctx_when_isolated_by_server(self, monkeypatch):
        client = make_client(monkeypatch, fast_base_url=FAST, num_ctx=16384, num_ctx_fast=8192)
        call(client, "m4_evaluator_fast")
        call(client, "m5_scorer")
        fast_body, bg_body = (p["body"] for p in chat_posts(client._http))
        assert fast_body["options"]["num_ctx"] == 8192
        assert bg_body["options"]["num_ctx"] == 16384

    def test_fast_tier_uses_fast_ctx_when_isolated_by_model(self, monkeypatch):
        client = make_client(monkeypatch, fast_model="qwen3:4b", num_ctx=16384, num_ctx_fast=4096)
        call(client, "tech_hint")
        call(client, "m1_plan")
        fast_body, bg_body = (p["body"] for p in chat_posts(client._http))
        assert fast_body["model"] == "qwen3:4b"
        assert fast_body["options"]["num_ctx"] == 4096
        assert bg_body["options"]["num_ctx"] == 16384

    @pytest.mark.parametrize(
        "call_type,think",
        [
            ("m1_plan", True),
            ("m5_scorer", True),
            ("m1_tech", True),
            ("m5_tech", False),  # rubric JSON; off the default think list on purpose (.env.example)
            ("m4_evaluator_fast", False),
            ("m4_tech", False),
            ("tech_observer", False),
            ("evidence_extractor", False),
        ],
    )
    def test_think_flag_per_call_type(self, monkeypatch, call_type, think):
        client = make_client(monkeypatch)
        call(client, call_type)
        body = chat_posts(client._http)[0]["body"]
        assert body["think"] is think
        # Thinking tokens count against num_predict: headroom only when thinking.
        expected = 100 + (blc.REASONING_OUTPUT_HEADROOM_TOKENS if think else 0)
        assert body["options"]["num_predict"] == expected

    def test_think_call_types_come_from_config(self, monkeypatch):
        client = make_client(monkeypatch, think_call_types=("m4_evaluator_fast",))
        call(client, "m4_evaluator_fast")
        call(client, "m1_plan")
        m4, m1 = (p["body"] for p in chat_posts(client._http))
        assert m4["think"] is True and m1["think"] is False

    def test_model_without_thinking_is_retried_with_think_false(self, monkeypatch):
        def on_post(url, body):
            if body.get("think"):
                return _Resp(400, {}, '{"error":"\\"qwen2.5:7b-instruct\\" does not support thinking"}')
            return None

        client = make_client(monkeypatch, http=FakeHttp(on_post=on_post))
        result = call(client, "m1_plan")
        assert result.text == '{"ok": true}'
        first, second = (p["body"] for p in chat_posts(client._http))
        assert first["think"] is True and second["think"] is False
        assert second["options"]["num_predict"] == 100
        # Remembered: the next thinking call type goes straight to think=false.
        call(client, "m5_scorer")
        assert chat_posts(client._http)[-1]["body"]["think"] is False
        assert len(chat_posts(client._http)) == 3

    @pytest.mark.parametrize("value,expected", [("-1", -1), ("300", 300), ("5m", "5m"), ("1.5", 1.5)])
    def test_keep_alive_values(self, monkeypatch, value, expected):
        client = make_client(monkeypatch, keep_alive=value)
        call(client, "m4_evaluator_fast")
        assert chat_posts(client._http)[0]["body"]["keep_alive"] == expected

    def test_empty_keep_alive_is_omitted(self, monkeypatch):
        client = make_client(monkeypatch, keep_alive="")
        call(client, "m4_evaluator_fast")
        assert "keep_alive" not in chat_posts(client._http)[0]["body"]

    def test_json_schema_becomes_ollama_format(self, monkeypatch):
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
        client = make_client(monkeypatch, json_schema_mode=True)
        call(client, "m4_tech", jsonSchema=schema)
        assert chat_posts(client._http)[0]["body"]["format"] == schema

    def test_json_schema_ignored_when_mode_off(self, monkeypatch):
        client = make_client(monkeypatch, json_schema_mode=False)
        call(client, "m4_tech", jsonSchema={"type": "object"})
        assert chat_posts(client._http)[0]["body"]["format"] == "json"

    def test_text_call_type_has_no_format(self, monkeypatch):
        client = make_client(monkeypatch)
        call(client, "dynamic_followup", jsonSchema={"type": "object"})
        assert "format" not in chat_posts(client._http)[0]["body"]

    def test_think_blocks_still_stripped(self, monkeypatch):
        def on_post(url, body):
            return _Resp(200, {"message": {"content": "<think>hmm</think>{\"a\": 1}"}})

        client = make_client(monkeypatch, http=FakeHttp(on_post=on_post))
        assert call(client, "m4_evaluator_fast").text == '{"a": 1}'


class TestOpenAiCompatibleBody:
    def test_json_schema_response_format(self, monkeypatch):
        schema = {"type": "object"}
        client = make_client(monkeypatch, http=FakeHttp(ollama=False))
        call(client, "m5_tech", jsonSchema=schema)
        post = client._http.posts[0]
        assert post["url"] == BASE + "/chat/completions"
        assert post["body"]["response_format"] == {
            "type": "json_schema",
            "json_schema": {"name": "out", "schema": schema},
        }
        assert "think" not in post["body"] and "keep_alive" not in post["body"]

    def test_plain_json_object_without_schema(self, monkeypatch):
        client = make_client(monkeypatch, http=FakeHttp(ollama=False))
        call(client, "m5_tech")
        assert client._http.posts[0]["body"]["response_format"] == {"type": "json_object"}


# ── fast base URL routing (C1) ──────────────────────────────────────────────


class TestFastBaseUrlRouting:
    def test_fast_tier_goes_to_fast_server(self, monkeypatch):
        client = make_client(monkeypatch, fast_base_url=FAST)
        for ct in ("m4_evaluator_fast", "m4_tech", "tech_hint", "m5_scorer", "tech_observer", "m4_evaluator_fast"):
            call(client, ct)
        urls = [p["url"] for p in client._http.posts]
        assert urls == [
            "http://fast:11435/api/chat",
            "http://fast:11435/api/chat",
            "http://fast:11435/api/chat",
            "http://base:11434/api/chat",
            "http://base:11434/api/chat",
            "http://fast:11435/api/chat",
        ]
        # One probe per server, cached.
        assert sorted(client._http.gets) == ["http://base:11434/api/version", "http://fast:11435/api/version"]

    def test_no_fast_url_uses_base_for_everything(self, monkeypatch):
        client = make_client(monkeypatch)
        call(client, "m4_evaluator_fast")
        call(client, "m5_scorer")
        assert {p["url"] for p in client._http.posts} == {"http://base:11434/api/chat"}
        assert client._http.gets == ["http://base:11434/api/version"]

    def test_fast_server_openai_compatible(self, monkeypatch):
        client = make_client(monkeypatch, fast_base_url="http://fast:8080/v1", http=FakeHttp(ollama=False))
        call(client, "m4_evaluator_fast")
        assert client._http.posts[0]["url"] == "http://fast:8080/v1/chat/completions"

    def test_unreachable_server_probe_is_not_cached(self, monkeypatch):
        http = FakeHttp()
        real_get = http.get
        state = {"down": True}

        def get(url, timeout=None):
            if state["down"]:
                http.gets.append(url)
                raise ConnectionError("refused")
            return real_get(url, timeout)

        http.get = get
        client = make_client(monkeypatch, http=http)
        assert client._probe(BASE) == (False, "http://base:11434")
        state["down"] = False
        assert client._probe(BASE) == (True, "http://base:11434")
        assert client._probe(BASE) == (True, "http://base:11434")
        assert len(http.gets) == 2


# ── priority gate (B12 / C3) ─────────────────────────────────────────────────


def _run(fn):
    out: dict = {}

    def target():
        try:
            out["result"] = fn()
        except Exception as err:  # pragma: no cover - surfaced by the assertion
            out["error"] = err

    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, out


class TestPriorityGate:
    def test_background_waits_while_live_call_in_flight(self, monkeypatch):
        release = threading.Event()

        def on_post(url, body):
            if body["model"] == "live-model":
                release.wait(5)
            return None

        client = make_client(
            monkeypatch, http=FakeHttp(on_post=on_post), fast_model="live-model",
            live_priority_window_s=0.15, background_max_wait_s=5,
        )
        live_t, _ = _run(lambda: call(client, "m4_evaluator_fast"))
        time.sleep(0.05)
        bg_t, bg_out = _run(lambda: call(client, "m5_scorer"))
        time.sleep(0.25)
        # Live call still in flight: the background call has not been sent.
        assert [p["body"]["model"] for p in client._http.posts] == ["live-model"]
        released_at = time.monotonic()
        release.set()
        live_t.join(2)
        bg_t.join(3)
        assert "error" not in bg_out
        bg_post = client._http.posts[-1]
        assert bg_post["body"]["model"] == "qwen2.5:7b-instruct"
        # ...and it also sat out the priority window after the live call ended.
        assert bg_post["time"] - released_at >= 0.12

    def test_background_proceeds_after_max_wait(self, monkeypatch, caplog):
        client = make_client(monkeypatch, live_priority_window_s=60, background_max_wait_s=0.2)
        client.note_live_activity()
        caplog.set_level(logging.INFO, logger="buddy.brain_llm")
        started = time.monotonic()
        call(client, "tech_observer")
        elapsed = time.monotonic() - started
        assert 0.18 <= elapsed < 2
        assert len(client._http.posts) == 1
        assert any("waited" in r.getMessage() and "tech_observer" in r.getMessage() for r in caplog.records)

    def test_background_does_not_wait_when_no_live_activity(self, monkeypatch):
        client = make_client(monkeypatch, live_priority_window_s=60, background_max_wait_s=5)
        started = time.monotonic()
        call(client, "m5_scorer")
        assert time.monotonic() - started < 0.15

    def test_live_calls_are_never_gated(self, monkeypatch):
        client = make_client(monkeypatch, live_priority_window_s=60, background_max_wait_s=5)
        client.note_live_activity()
        started = time.monotonic()
        call(client, "m4_evaluator_fast")
        call(client, "m4_evaluator_fast")
        assert time.monotonic() - started < 0.15

    def test_live_call_marks_activity_for_background(self, monkeypatch):
        client = make_client(monkeypatch, live_priority_window_s=60, background_max_wait_s=0.15)
        call(client, "tech_hint")
        started = time.monotonic()
        call(client, "m5_tech_feedback")
        assert time.monotonic() - started >= 0.13

    def test_hosted_background_call_is_not_gated(self, monkeypatch):
        client = make_client(
            monkeypatch, live_priority_window_s=60, background_max_wait_s=5, anthropic_api_key="k",
        )
        client.note_live_activity()

        def on_post(url, body):
            return _Resp(200, {"content": [{"type": "text", "text": "{}"}], "usage": {}})

        client._http.on_post = on_post
        started = time.monotonic()
        call(client, "m5_scorer", model="claude-sonnet-4-5")
        assert time.monotonic() - started < 0.15

    def test_live_and_background_use_separate_slots(self, monkeypatch):
        release = threading.Event()

        def on_post(url, body):
            if body["model"] == "bg-model":
                release.wait(5)
            return None

        client = make_client(
            monkeypatch, http=FakeHttp(on_post=on_post), max_concurrent=1, live_priority_window_s=0,
        )
        assert client._live_semaphore is not client._background_semaphore
        bg_t, _ = _run(lambda: call(client, "m5_scorer", model="bg-model"))
        time.sleep(0.05)
        # The only background slot is taken; a live call still runs at once.
        started = time.monotonic()
        call(client, "m4_evaluator_fast")
        assert time.monotonic() - started < 0.5
        release.set()
        bg_t.join(2)


# ── warm-up (C4) ────────────────────────────────────────────────────────────


def _join_warm_up(client: BrainLlmClient) -> None:
    if client._warm_up_thread is not None:
        client._warm_up_thread.join(3)


class TestWarmUp:
    def test_disabled_is_a_no_op(self, monkeypatch):
        client = make_client(monkeypatch, warm_up=False)
        client.warm_up("m4_evaluator_fast", "SYSTEM")
        assert client._warm_up_thread is None
        assert client._http.posts == [] and client._http.gets == []

    def test_hosted_model_is_a_no_op(self, monkeypatch):
        client = make_client(monkeypatch, warm_up=True)
        client.warm_up("m4_evaluator_fast", "SYSTEM", "claude-haiku-4-5")
        assert client._warm_up_thread is None and client._http.posts == []

    def test_empty_system_is_a_no_op(self, monkeypatch):
        client = make_client(monkeypatch, warm_up=True)
        client.warm_up("m4_evaluator_fast", "   ")
        assert client._warm_up_thread is None and client._http.posts == []

    def test_primes_fast_server_with_one_token(self, monkeypatch):
        client = make_client(monkeypatch, warm_up=True, fast_base_url=FAST, fast_model="m4-model", num_ctx_fast=8192)
        client.warm_up("m4_evaluator_fast", "THE M4 SYSTEM PROMPT")
        _join_warm_up(client)
        (post,) = client._http.posts
        assert post["url"] == "http://fast:11435/api/chat"
        body = post["body"]
        assert body["model"] == "m4-model"
        assert body["messages"][0] == {"role": "system", "content": "THE M4 SYSTEM PROMPT"}
        assert body["options"]["num_predict"] == 1
        # Same num_ctx as the live call, or Ollama would reload the model.
        assert body["options"]["num_ctx"] == 8192
        assert body["think"] is False
        assert "format" not in body
        # Not traced in alan_llm_calls, but it does mark the session live.
        assert client.llm_call_log.records == []
        assert client._last_live_at is not None

    def test_explicit_model_is_used(self, monkeypatch):
        client = make_client(monkeypatch, warm_up=True)
        client.warm_up("m4_evaluator_fast", "SYS", "llama3.1:8b")
        _join_warm_up(client)
        assert client._http.posts[0]["body"]["model"] == "llama3.1:8b"

    def test_never_raises(self, monkeypatch, caplog):
        def on_post(url, body):
            raise RuntimeError("boom")

        client = make_client(monkeypatch, http=FakeHttp(on_post=on_post), warm_up=True)
        caplog.set_level(logging.WARNING, logger="buddy.brain_llm")
        client.warm_up("m4_evaluator_fast", "SYS")
        _join_warm_up(client)
        assert any("warm-up failed" in r.getMessage() for r in caplog.records)

    def test_returns_without_waiting_for_the_server(self, monkeypatch):
        release = threading.Event()
        client = make_client(
            monkeypatch, http=FakeHttp(on_post=lambda url, body: release.wait(5) and None), warm_up=True,
        )
        started = time.monotonic()
        client.warm_up("m4_evaluator_fast", "SYS")
        assert time.monotonic() - started < 0.2
        release.set()
        _join_warm_up(client)


# ── Buddy Tech call types ────────────────────────────────────────────────────


class TestTechCallTypes:
    EXPECTED = {
        "m1_tech": (120_000, False),
        "m4_tech": (15_000, True),
        "tech_hint": (10_000, True),
        "tech_observer": (30_000, False),
        "m5_tech": (120_000, False),
        "m5_tech_feedback": (90_000, False),
    }

    def test_registered(self):
        literal = set(typing.get_args(blc.BrainCallType))
        for call_type, (timeout_ms, fast) in self.EXPECTED.items():
            assert call_type in literal
            assert blc.CALL_TIMEOUTS_MS[call_type] == timeout_ms
            assert (call_type in blc.FAST_TIER_CALL_TYPES) is fast

    def test_m1_tech_retries_once(self):
        assert blc.retries_for("m1_tech", blc.CALL_TIMEOUTS_MS["m1_tech"]) == 1
        assert blc.retries_for("m4_tech", blc.CALL_TIMEOUTS_MS["m4_tech"]) == 1

    def test_fast_tier_defaults_to_fast_model(self, monkeypatch):
        client = make_client(monkeypatch, fast_model="fast-m", default_model="smart-m")
        assert client._require_model(None, "m4_tech") == "fast-m"
        assert client._require_model(None, "tech_hint") == "fast-m"
        assert client._require_model(None, "tech_observer") == "smart-m"
        assert client._require_model(None, "m5_tech") == "smart-m"
