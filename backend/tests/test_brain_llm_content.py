"""Multimodal user content: `brain_llm_content` + the `BrainLlmClient` wiring.

* Ports of the "BrainLlmContent" cases of
  test/server/unit/services/alan/M5FraudStack.test.ts.
* Multimodal request building for EVERY provider path the local client has —
  Ollama native `/api/chat`, OpenAI-compatible `/chat/completions`, hosted
  Anthropic Messages, hosted OpenAI Responses — observed on the wire through
  an `httpx.MockTransport`, plus what lands in the LLM-call trace (inline
  image bytes redacted).
* The upstream client diff: `jsonObject`, the four new call types with their
  budgets, `m5_scorer` 60 s → 120 s with one retry.
* A string `user` builds exactly the request it always did.
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy.config import Properties  # noqa: E402
from buddy.services.buddy.brain import brain_llm_client as client_module  # noqa: E402
from buddy.services.buddy.brain.brain_errors import BrainUnavailableError  # noqa: E402
from buddy.services.buddy.brain.brain_llm_client import (  # noqa: E402
    CALL_RETRIES,
    CALL_TIMEOUTS_MS,
    TEXT_CALL_TYPES,
    VISION_CALL_TYPES,
    BrainCallArgs,
    BrainLlmClient,
    retries_for,
)
from buddy.services.buddy.brain.brain_llm_content import (  # noqa: E402
    chat_messages_to_ollama,
    has_image_parts,
    image_media_type_from_path,
    image_part,
    redact_image_payloads,
    redact_local_image_payloads,
    text_part,
    to_anthropic_user_content,
    to_chat_completions_user_content,
    to_open_ai_input,
)

JPEG = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 4
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(255, -1, -1)) * 3
JPEG_B64 = base64.b64encode(JPEG).decode()
PNG_B64 = base64.b64encode(PNG).decode()
MARKER_PREFIX = "<inline image omitted from log: ~"


def vision_parts() -> list[dict]:
    return [
        text_part("PROMPT"),
        text_part("Photo A (Buddy interview):"),
        image_part(JPEG, "image/jpeg"),
        text_part("Photo B (Turing profile pic):"),
        image_part(PNG, "image/png; charset=binary"),
    ]


# ════════════════════════════════════════════════════════════════════════════
# Port of M5FraudStack.test.ts — "BrainLlmContent"
# ════════════════════════════════════════════════════════════════════════════

PARTS = [text_part("Photo A:"), image_part(b"jpegbytes", "image/jpeg; charset=binary")]
JPEGBYTES_B64 = base64.b64encode(b"jpegbytes").decode()


def test_keeps_plain_strings_and_maps_parts_per_provider():
    assert to_open_ai_input("hello") == "hello"
    assert to_open_ai_input(PARTS) == [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "Photo A:"},
                {"type": "input_image", "image_url": f"data:image/jpeg;base64,{JPEGBYTES_B64}"},
            ],
        }
    ]
    assert to_anthropic_user_content("hello") == "hello"
    assert to_anthropic_user_content(PARTS) == [
        {"type": "text", "text": "Photo A:"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": JPEGBYTES_B64}},
    ]


def test_redacts_inline_image_bytes_from_the_logged_request_on_both_providers():
    import re

    openai = redact_image_payloads({"model": "gpt-5.4", "input": to_open_ai_input(PARTS)})
    assert re.fullmatch(r"<inline image omitted from log: ~\d+ bytes>", openai["input"][0]["content"][1]["image_url"])
    assert openai["input"][0]["content"][0] == {"type": "input_text", "text": "Photo A:"}
    anthropic = redact_image_payloads({"messages": [{"role": "user", "content": to_anthropic_user_content(PARTS)}]})
    assert anthropic["messages"][0]["content"][1]["source"]["data"].startswith("<inline image omitted")
    assert anthropic["messages"][0]["content"][1]["source"]["media_type"] == "image/jpeg"
    assert redact_image_payloads({"input": "plain"}) == {"input": "plain"}


def test_infers_image_media_types_from_object_keys_falling_back_to_jpeg():
    assert image_media_type_from_path("buddy/x/face_snapshots/1-2.png?X-Goog=1") == "image/png"
    assert image_media_type_from_path("a.webp") == "image/webp"
    assert image_media_type_from_path("a.bin") is None
    fallback = image_part(b"\x00", "application/octet-stream")
    assert fallback["mediaType"] == "image/jpeg"


# ════════════════════════════════════════════════════════════════════════════
# Local provider mappings (pure)
# ════════════════════════════════════════════════════════════════════════════


def test_redaction_does_not_mutate_what_is_sent_and_reports_the_payload_size():
    request = {"model": "m", "input": to_open_ai_input(vision_parts())}
    snapshot = json.dumps(request)
    logged = redact_image_payloads(request)
    assert json.dumps(request) == snapshot  # the wire request still carries the bytes
    markers = [c["image_url"] for c in logged["input"][0]["content"] if c["type"] == "input_image"]
    # ~bytes = floor(base64 length × 3 / 4), the data-URI prefix not counted.
    assert markers == [
        f"{MARKER_PREFIX}{len(JPEG_B64) * 3 // 4} bytes>",
        f"{MARKER_PREFIX}{len(PNG_B64) * 3 // 4} bytes>",
    ]
    assert JPEG_B64 not in json.dumps(logged)


def test_chat_completions_content_and_ollama_messages():
    assert to_chat_completions_user_content("hello") == "hello"
    content = to_chat_completions_user_content(vision_parts())
    assert content == [
        {"type": "text", "text": "PROMPT"},
        {"type": "text", "text": "Photo A (Buddy interview):"},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{JPEG_B64}"}},
        {"type": "text", "text": "Photo B (Turing profile pic):"},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG_B64}"}},
    ]

    system = {"role": "system", "content": "SYSTEM"}
    text_user = {"role": "user", "content": "plain"}
    converted = chat_messages_to_ollama([system, text_user])
    # Text-only messages are passed through untouched — the very same objects.
    assert converted[0] is system and converted[1] is text_user

    converted = chat_messages_to_ollama([system, {"role": "user", "content": content}])
    assert converted[0] is system
    assert converted[1] == {
        "role": "user",
        "content": "PROMPT\n\nPhoto A (Buddy interview):\n\nPhoto B (Turing profile pic):",
        # Ollama wants bare base64 payloads, in order, not data URIs.
        "images": [JPEG_B64, PNG_B64],
    }
    # A parts list with no image has no `images` key at all.
    assert chat_messages_to_ollama([{"role": "user", "content": [{"type": "text", "text": "only text"}]}]) == [
        {"role": "user", "content": "only text"}
    ]

    assert has_image_parts("string") is False
    assert has_image_parts([text_part("a")]) is False
    assert has_image_parts(vision_parts()) is True


def test_local_redaction_covers_chat_completions_and_ollama_shapes():
    content = to_chat_completions_user_content(vision_parts())
    body = {"model": "llava", "messages": [{"role": "system", "content": "S"}, {"role": "user", "content": content}]}
    # Upstream's redaction does not know the chat-completions shape…
    assert JPEG_B64 in json.dumps(redact_image_payloads(body))
    # …the local one does, and keeps everything else verbatim.
    logged = redact_local_image_payloads(body)
    dumped = json.dumps(logged)
    assert JPEG_B64 not in dumped and PNG_B64 not in dumped
    assert logged["messages"][0] == {"role": "system", "content": "S"}
    assert logged["messages"][1]["content"][0] == {"type": "text", "text": "PROMPT"}
    assert logged["messages"][1]["content"][2] == {
        "type": "image_url",
        "image_url": {"url": f"{MARKER_PREFIX}{len(JPEG_B64) * 3 // 4} bytes>"},
    }
    assert JPEG_B64 in json.dumps(body)  # not mutated

    ollama = {"model": "llava", "messages": chat_messages_to_ollama(body["messages"]), "stream": False}
    logged = redact_local_image_payloads(ollama)
    assert logged["messages"][1] == {
        "role": "user",
        "content": "PROMPT\n\nPhoto A (Buddy interview):\n\nPhoto B (Turing profile pic):",
        "images": [f"{MARKER_PREFIX}{len(JPEG_B64) * 3 // 4} bytes>", f"{MARKER_PREFIX}{len(PNG_B64) * 3 // 4} bytes>"],
    }
    # A real http(s) image URL is a reference, not a payload.
    remote = {"type": "image_url", "image_url": {"url": "https://x/a.jpg"}}
    assert redact_local_image_payloads(remote) == remote
    # And it is a superset of the upstream redaction.
    hosted = {"input": to_open_ai_input(PARTS), "messages": [{"role": "user", "content": to_anthropic_user_content(PARTS)}]}
    assert redact_local_image_payloads(hosted) == redact_image_payloads(hosted)
    assert redact_local_image_payloads({"input": "plain", "n": 1, "x": None}) == {"input": "plain", "n": 1, "x": None}


# ════════════════════════════════════════════════════════════════════════════
# BrainLlmClient on the wire
# ════════════════════════════════════════════════════════════════════════════


class TraceRecorder:
    def __init__(self):
        self.rows = []

    def record(self, row):
        self.rows.append(row)


class Wire:
    """A fake network: routes by URL path, records every request body."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.requests: list[tuple[str, str, dict | None, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, str(request.url), body, dict(request.headers)))
        route = self.routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, json={"error": "not found"})
        if callable(route):
            route = route(body)
        status, payload = route
        return httpx.Response(status, json=payload)

    def bodies(self, path_suffix: str) -> list[dict]:
        return [body for _m, url, body, _h in self.requests if httpx.URL(url).path.endswith(path_suffix)]

    def headers(self, path_suffix: str) -> dict:
        return next(h for _m, url, _b, h in self.requests if httpx.URL(url).path.endswith(path_suffix))


def make_client(monkeypatch, wire: Wire, **env) -> tuple[BrainLlmClient, TraceRecorder]:
    defaults = {
        "BUDDY_LLM_BASE_URL": "http://llm.test:11434/v1",
        "BUDDY_LLM_API_KEY": "local-key",
        "BUDDY_LLM_MODEL": "text-model",
        "BUDDY_LLM_FAST_MODEL": "fast-model",
        "BUDDY_LLM_JSON_MODE": "true",
        "BUDDY_LLM_NUM_CTX": "8192",
        "BUDDY_BRAIN_FALLBACK_ENABLED": "false",
    }
    for key in ("BUDDY_LLM_VISION_MODEL", "BUDDY_ANTHROPIC_API_KEY", "OPENAI_BUDDY_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    for key, value in {**defaults, **env}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)  # no retry backoff in tests
    client = BrainLlmClient()
    client.properties = Properties()  # a fresh read of the environment above
    # Buddy Tech: the client reads its LLM settings at call time (`_llm()` →
    # `get_properties()`), not off `self.properties`.
    fresh = client.properties
    monkeypatch.setattr(client_module, "get_properties", lambda: fresh)
    client._http = httpx.Client(transport=httpx.MockTransport(wire))
    trace = TraceRecorder()
    client.llm_call_log = trace
    return client, trace


def vision_args(call_type="m5_tier4_face", model="llava:13b", **over) -> BrainCallArgs:
    return BrainCallArgs(
        model=model,
        system="You are a strict image reviewer. Follow the format exactly.",
        user=vision_parts(),
        maxTokens=300,
        sessionId="sid-1",
        callType=call_type,
        promptId="row-1",
        **over,
    )


OLLAMA_REPLY = (200, {"message": {"role": "assistant", "content": " REASONING: same\nVERDICT: SAME_PERSON "},
                      "prompt_eval_count": 812, "eval_count": 21})


def ollama_wire(capabilities=("completion", "vision"), chat=OLLAMA_REPLY) -> Wire:
    show = (200, {"capabilities": list(capabilities)}) if capabilities is not None else (200, {"details": {}})
    return Wire({"/api/version": (200, {"version": "0.9.0"}), "/api/show": show, "/api/chat": chat})


def test_ollama_native_sends_images_on_the_message_and_logs_them_redacted(monkeypatch):
    wire = ollama_wire()
    client, trace = make_client(monkeypatch, wire)
    result = client.call(vision_args())
    assert result.text == "REASONING: same\nVERDICT: SAME_PERSON"
    assert (result.model, result.usage.inputTokens, result.usage.outputTokens) == ("llava:13b", 812, 21)

    (body,) = wire.bodies("/api/chat")
    # Buddy Tech latency controls ride on every native Ollama request (B2 / L5).
    assert body.pop("think") is False and body.pop("keep_alive") == -1
    assert body == {
        "model": "llava:13b",
        "messages": [
            {"role": "system", "content": "You are a strict image reviewer. Follow the format exactly."},
            {
                "role": "user",
                "content": "PROMPT\n\nPhoto A (Buddy interview):\n\nPhoto B (Turing profile pic):",
                "images": [JPEG_B64, PNG_B64],
            },
        ],
        "stream": False,
        # 0.2 is the local default temperature; no `format: json` — the vision
        # prompts answer in REASONING / VERDICT lines.
        "options": {"num_ctx": 8192, "num_predict": 300, "temperature": 0.2},
    }
    assert wire.bodies("/api/show") == [{"model": "llava:13b"}]

    (row,) = trace.rows
    assert (row.sessionId, row.callType, row.provider, row.model, row.promptId, row.isError) == (
        "sid-1", "m5_tier4_face", "local", "llava:13b", "row-1", False,
    )
    dumped = json.dumps(row.request)
    assert JPEG_B64 not in dumped and PNG_B64 not in dumped and dumped.count(MARKER_PREFIX) == 2
    assert row.request["messages"][1]["content"][0] == {"type": "text", "text": "PROMPT"}
    assert row.request["messages"][1]["content"][4] == {
        "type": "image_url",
        "image_url": {"url": f"{MARKER_PREFIX}{len(PNG_B64) * 3 // 4} bytes>"},
    }

    # The capability probe is cached per model.
    client.call(vision_args(call_type="m5_tier4_curtain"))
    assert len(wire.bodies("/api/show")) == 1 and len(wire.bodies("/api/chat")) == 2


def test_ollama_model_without_vision_is_refused_up_front_not_silently_answered(monkeypatch):
    wire = ollama_wire(capabilities=("completion", "tools"))
    client, trace = make_client(monkeypatch, wire)
    with pytest.raises(BrainUnavailableError) as raised:
        client.call(vision_args(model="qwen2.5:7b-instruct"))
    assert raised.value.attempts[0].status == 400
    assert "has no vision capability" in raised.value.attempts[0].message
    # Never sent to the model, not retried, and no circuit-breaker hit.
    assert wire.bodies("/api/chat") == []
    assert client._breakers["local"].consecutive_failures == 0 and client.is_circuit_open("local") is False
    (row,) = trace.rows
    assert row.isError is True and JPEG_B64 not in json.dumps(row.request)

    # Text calls to the same model are unaffected and never probe /api/show.
    shows = len(wire.bodies("/api/show"))
    wire.routes["/api/chat"] = (200, {"message": {"content": '{"ok": true}'}, "prompt_eval_count": 3, "eval_count": 2})
    text = client.call(
        BrainCallArgs(model="qwen2.5:7b-instruct", system="S", user="hello", maxTokens=64, sessionId=None,
                      callType="m5_scorer_lightweight")
    )
    assert text.text == '{"ok": true}' and len(wire.bodies("/api/show")) == shows
    assert wire.bodies("/api/chat")[-1]["messages"][1] == {"role": "user", "content": "hello"}


def test_ollama_without_capability_reporting_lets_the_server_answer(monkeypatch):
    wire = ollama_wire(capabilities=None)  # older Ollama: /api/show has no `capabilities`
    client, _trace = make_client(monkeypatch, wire)
    assert client.call(vision_args()).text.endswith("VERDICT: SAME_PERSON")
    assert wire.bodies("/api/chat")[0]["messages"][1]["images"] == [JPEG_B64, PNG_B64]


def chat_completions_wire(reply=None) -> Wire:
    ok = (200, {"choices": [{"message": {"content": "REASONING: wall\nVERDICT: REAL"}}],
                "usage": {"prompt_tokens": 700, "completion_tokens": 12}})
    # No /api/version → not Ollama → the OpenAI-compatible endpoint.
    return Wire({"/v1/chat/completions": reply or ok})


def test_openai_compatible_chat_completions_sends_image_url_data_uris(monkeypatch):
    wire = chat_completions_wire()
    client, trace = make_client(monkeypatch, wire)
    result = client.call(vision_args(call_type="m5_tier4_curtain", model="llava-v1.6"))
    assert result.text == "REASONING: wall\nVERDICT: REAL" and result.usage.inputTokens == 700

    (body,) = wire.bodies("/chat/completions")
    assert body == {
        "model": "llava-v1.6",
        "messages": [
            {"role": "system", "content": "You are a strict image reviewer. Follow the format exactly."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "PROMPT"},
                    {"type": "text", "text": "Photo A (Buddy interview):"},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{JPEG_B64}"}},
                    {"type": "text", "text": "Photo B (Turing profile pic):"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG_B64}"}},
                ],
            },
        ],
        "max_tokens": 300,
        "temperature": 0.2,
        "stream": False,
    }
    assert "response_format" not in body
    assert wire.headers("/chat/completions")["authorization"] == "Bearer local-key"

    (row,) = trace.rows
    dumped = json.dumps(row.request)
    assert JPEG_B64 not in dumped and dumped.count(MARKER_PREFIX) == 2
    assert row.request["model"] == "llava-v1.6" and row.request["max_tokens"] == 300


def test_openai_compatible_server_rejecting_images_surfaces_as_brain_unavailable(monkeypatch):
    wire = chat_completions_wire(reply=(500, {"error": {"message": "image input is not supported by this model"}}))
    client, trace = make_client(monkeypatch, wire)
    with pytest.raises(BrainUnavailableError) as raised:
        client.call(vision_args(call_type="m5_tier4_video", model="text-only-model"))
    assert raised.value.attempts[0].status == 500 and "image input is not supported" in raised.value.attempts[0].message
    # 60 s budget → the standard 3 retries.
    assert len(wire.bodies("/chat/completions")) == 4
    assert trace.rows[0].isError is True and JPEG_B64 not in json.dumps(trace.rows[0].request)


def test_hosted_anthropic_gets_base64_image_sources(monkeypatch):
    wire = Wire({"/v1/messages": (200, {"content": [{"type": "text", "text": "VERDICT: REAL"}],
                                         "usage": {"input_tokens": 900, "output_tokens": 9}})})
    client, trace = make_client(monkeypatch, wire, BUDDY_ANTHROPIC_API_KEY="sk-ant-test")
    result = client.call(vision_args(model="claude-sonnet-4-6", temperature=0))
    assert result.text == "VERDICT: REAL"

    (method, url, body, headers) = wire.requests[0]
    assert (method, url) == ("POST", "https://api.anthropic.com/v1/messages")
    assert headers["x-api-key"] == "sk-ant-test"
    assert body == {
        "model": "claude-sonnet-4-6",
        "max_tokens": 300,
        "system": [{"type": "text", "text": "You are a strict image reviewer. Follow the format exactly.",
                    "cache_control": {"type": "ephemeral"}}],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "PROMPT"},
                    {"type": "text", "text": "Photo A (Buddy interview):"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": JPEG_B64}},
                    {"type": "text", "text": "Photo B (Turing profile pic):"},
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG_B64}},
                ],
            }
        ],
        "temperature": 0,
    }
    (row,) = trace.rows
    assert row.provider == "anthropic"
    image = row.request["messages"][0]["content"][2]
    assert image["source"] == {"type": "base64", "media_type": "image/jpeg", "data": f"{MARKER_PREFIX}{len(JPEG_B64) * 3 // 4} bytes>"}
    assert JPEG_B64 not in json.dumps(row.request)
    assert row.request["system"] == body["system"]


def responses_wire() -> Wire:
    return Wire({"/v1/responses": (200, {"output_text": "VERDICT: FAKE", "usage": {"input_tokens": 1000, "output_tokens": 8}})})


def test_hosted_openai_responses_gets_input_image_blocks(monkeypatch):
    wire = responses_wire()
    client, trace = make_client(monkeypatch, wire, OPENAI_BUDDY_API_KEY="sk-openai-test")
    result = client.call(vision_args(call_type="m5_tier4_video", model="gpt-5.4"))
    assert result.text == "VERDICT: FAKE"

    (method, url, body, headers) = wire.requests[0]
    assert (method, url) == ("POST", "https://api.openai.com/v1/responses")
    assert headers["authorization"] == "Bearer sk-openai-test"
    assert body == {
        "model": "gpt-5.4",
        "instructions": "You are a strict image reviewer. Follow the format exactly.",
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": "PROMPT"},
                    {"type": "input_text", "text": "Photo A (Buddy interview):"},
                    {"type": "input_image", "image_url": f"data:image/jpeg;base64,{JPEG_B64}"},
                    {"type": "input_text", "text": "Photo B (Turing profile pic):"},
                    {"type": "input_image", "image_url": f"data:image/png;base64,{PNG_B64}"},
                ],
            }
        ],
        "max_output_tokens": 300 + 2048,
        "store": False,
        "reasoning": {"effort": "low"},
    }
    (row,) = trace.rows
    assert row.provider == "openai"
    assert row.request["input"][0]["content"][2] == {
        "type": "input_image", "image_url": f"{MARKER_PREFIX}{len(JPEG_B64) * 3 // 4} bytes>",
    }
    assert row.request["input"][0]["content"][0] == {"type": "input_text", "text": "PROMPT"}
    assert JPEG_B64 not in json.dumps(row.request)


def build(client: BrainLlmClient, model: str, **kwargs) -> dict:
    from buddy.services.buddy.brain.brain_fallback_policy import infer_provider

    args = BrainCallArgs(
        model=model, system=kwargs.pop("system", "SYSTEM"), user=kwargs.pop("user", "USER TURN"),
        maxTokens=kwargs.pop("maxTokens", 500), sessionId=None, callType=kwargs.pop("callType", "m5_scorer"), **kwargs,
    )
    return client._build_request(args, model, infer_provider(model))


def test_json_object_flag_on_the_hosted_openai_path(monkeypatch):
    client, _trace = make_client(monkeypatch, responses_wire(), OPENAI_BUDDY_API_KEY="k")
    hint = "Respond with a JSON object."

    # Off by default: no `text` block, the input untouched.
    plain = build(client, "gpt-5.4", user="Five Q/A pairs")
    assert "text" not in plain and plain["input"] == "Five Q/A pairs"

    # A string turn that never says "json" gets the hint appended…
    body = build(client, "gpt-5.4", user="Five Q/A pairs", jsonObject=True)
    assert body["text"] == {"format": {"type": "json_object"}}
    assert body["input"] == f"Five Q/A pairs\n\n{hint}"
    assert list(body.keys())[-1] == "text"
    # …one that already does (any casing) is left alone.
    for user in ("Return STRICT JSON only.", "answer in Json", "see jsonl", "…as JSON."):
        assert build(client, "gpt-5.4", user=user, jsonObject=True)["input"] == user

    # Content parts: the hint becomes one more input_text block.
    body = build(client, "gpt-5.4", user=[text_part("Classify this frame."), image_part(JPEG, "image/jpeg")], jsonObject=True)
    assert body["text"] == {"format": {"type": "json_object"}}
    assert [c["type"] for c in body["input"][0]["content"]] == ["input_text", "input_image", "input_text"]
    assert body["input"][0]["content"][-1] == {"type": "input_text", "text": hint}
    body = build(client, "gpt-5.4", user=[text_part("Reply as JSON."), image_part(JPEG, "image/jpeg")], jsonObject=True)
    assert [c["type"] for c in body["input"][0]["content"]] == ["input_text", "input_image"]

    # No Anthropic equivalent: the flag changes nothing there.
    assert build(client, "claude-sonnet-4-6", jsonObject=True) == build(client, "claude-sonnet-4-6")


def test_json_mode_on_the_local_path(monkeypatch):
    client, _trace = make_client(monkeypatch, chat_completions_wire())
    json_format = {"type": "json_object"}
    # JSON call types keep JSON mode (incl. the new one-line-JSON extractor)…
    assert build(client, "local-model", callType="m5_scorer")["response_format"] == json_format
    assert build(client, "local-model", callType="m5_location_extractor")["response_format"] == json_format
    # …free-text ones do not: the follow-up writer and the three vision checks.
    assert TEXT_CALL_TYPES == ("dynamic_followup", "m5_tier4_face", "m5_tier4_curtain", "m5_tier4_video")
    for call_type in TEXT_CALL_TYPES:
        assert "response_format" not in build(client, "local-model", callType=call_type)
    # `jsonObject` asks for JSON where the callType alone would not…
    assert build(client, "local-model", callType="m5_tier4_video", jsonObject=True)["response_format"] == json_format
    # …and an explicit `expectJson` still has the last word.
    assert "response_format" not in build(client, "local-model", callType="m5_tier4_video", jsonObject=True, expectJson=False)
    assert "response_format" not in build(client, "local-model", callType="m5_scorer", expectJson=False)
    assert build(client, "local-model", callType="dynamic_followup", expectJson=True)["response_format"] == json_format

    off, _ = make_client(monkeypatch, chat_completions_wire(), BUDDY_LLM_JSON_MODE="false")
    assert "response_format" not in build(off, "local-model", callType="m5_scorer", jsonObject=True)


def test_string_user_requests_are_unchanged_on_every_provider(monkeypatch):
    client, _trace = make_client(monkeypatch, chat_completions_wire(), BUDDY_ANTHROPIC_API_KEY="a", OPENAI_BUDDY_API_KEY="o")
    system_blocks = [{"type": "text", "text": "PART ONE"}, {"type": "text", "text": "PART TWO", "cache_control": {"type": "ephemeral"}}]

    local = build(client, "local-model", system=system_blocks, user="USER TURN", temperature=0.7)
    assert local == {
        "model": "local-model",
        "messages": [
            {"role": "system", "content": "PART ONE\n\nPART TWO"},
            {"role": "user", "content": "USER TURN"},
        ],
        "max_tokens": 500,
        "temperature": 0.7,
        "stream": False,
        "response_format": {"type": "json_object"},
    }
    assert list(local.keys()) == ["model", "messages", "max_tokens", "temperature", "stream", "response_format"]

    anthropic = build(client, "claude-sonnet-4-6", user="USER TURN")
    assert anthropic == {
        "model": "claude-sonnet-4-6",
        "max_tokens": 500,
        "system": [{"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": "USER TURN"}],
    }

    openai = build(client, "gpt-5.4", user="USER TURN", reasoningEffort="medium")
    assert openai == {
        "model": "gpt-5.4",
        "instructions": "SYSTEM",
        "input": "USER TURN",
        "max_output_tokens": 500 + 2048,
        "store": False,
        "reasoning": {"effort": "medium"},
    }
    assert build(client, "gpt-4o-mini", user="USER TURN", temperature=0.1) == {
        "model": "gpt-4o-mini",
        "instructions": "SYSTEM",
        "input": "USER TURN",
        "max_output_tokens": 500,
        "store": False,
        "temperature": 0.1,
    }
    # What is logged for a text call is what was sent.
    for request in (local, anthropic, openai):
        assert redact_local_image_payloads(request) == request
        assert json.dumps(redact_local_image_payloads(request)) == json.dumps(request)


def test_text_call_on_ollama_native_is_what_it_always_was(monkeypatch):
    wire = ollama_wire(chat=(200, {"message": {"content": '<think>hm</think>{"verdict": "CLEAN"}'},
                                   "prompt_eval_count": 40, "eval_count": 6}))
    client, trace = make_client(monkeypatch, wire)
    result = client.call(
        BrainCallArgs(model=None, system="SYSTEM", user="USER TURN", maxTokens=128, sessionId="s", callType="m5_scorer_lightweight")
    )
    assert result.text == '{"verdict": "CLEAN"}' and result.model == "text-model"
    (body,) = wire.bodies("/api/chat")
    # Buddy Tech latency controls ride on every native Ollama request (B2 / L5).
    assert body.pop("think") is False and body.pop("keep_alive") == -1
    assert body == {
        "model": "text-model",
        "messages": [{"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "USER TURN"}],
        "stream": False,
        "options": {"num_ctx": 8192, "num_predict": 128, "temperature": 0.2},
        "format": "json",
    }
    assert wire.bodies("/api/show") == []
    assert trace.rows[0].request == {
        "model": "text-model",
        "messages": [{"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "USER TURN"}],
        "max_tokens": 128,
        "temperature": 0.2,
        "stream": False,
        "response_format": {"type": "json_object"},
    }


def test_new_call_types_budgets_and_the_m5_scorer_change():
    assert CALL_TIMEOUTS_MS["m5_location_extractor"] == 30_000
    assert CALL_TIMEOUTS_MS["m5_tier4_face"] == 60_000
    assert CALL_TIMEOUTS_MS["m5_tier4_curtain"] == 60_000
    assert CALL_TIMEOUTS_MS["m5_tier4_video"] == 60_000
    assert VISION_CALL_TYPES == ("m5_tier4_face", "m5_tier4_curtain", "m5_tier4_video")
    # M5: 60 s → 120 s, with ONE retry instead of the default three.
    assert CALL_TIMEOUTS_MS["m5_scorer"] == 120_000
    # bank_probe_pick (local addition): no retry, the live follow-up writer takes over.
    assert CALL_RETRIES == {"m1_plan": 1, "m1_domain": 1, "m1_tech": 1, "m5_scorer": 1, "bank_probe_pick": 0,
                            "m4_blueprint": 0, "m4_blueprint_backup": 0}
    assert retries_for("m5_scorer", CALL_TIMEOUTS_MS["m5_scorer"]) == 1
    # The new ones follow the general rule: > 15 s budget → 3 retries.
    for call_type in ("m5_location_extractor", *VISION_CALL_TYPES):
        assert retries_for(call_type, CALL_TIMEOUTS_MS[call_type]) == 3
    # Untouched neighbours.
    assert CALL_TIMEOUTS_MS["m5_scorer_summary"] == 120_000 and CALL_TIMEOUTS_MS["m5_scorer_lightweight"] == 30_000
    assert retries_for("m4_evaluator_fast", CALL_TIMEOUTS_MS["m4_evaluator_fast"]) == 1
    import typing

    assert set(typing.get_args(client_module.BrainCallType)) == set(CALL_TIMEOUTS_MS.keys())


def test_vision_calls_fall_back_to_the_vision_model_when_the_prompt_row_pins_none(monkeypatch):
    client, _trace = make_client(monkeypatch, chat_completions_wire())
    # No vision model configured: the general default, as for any other call.
    assert client._require_model(None, "m5_tier4_face") == "text-model"
    client, _trace = make_client(monkeypatch, chat_completions_wire(), BUDDY_LLM_VISION_MODEL="llava:13b")
    for call_type in VISION_CALL_TYPES:
        assert client._require_model(None, call_type) == "llava:13b"
        assert client._require_model("", call_type) == "llava:13b"
        # A model pinned on the prompt row always wins.
        assert client._require_model("gpt-5.4", call_type) == "gpt-5.4"
    # Text calls are unaffected.
    assert client._require_model(None, "m5_scorer") == "text-model"
    assert client._require_model(None, "m4_evaluator_fast") == "fast-model"
    assert client._require_model(None, "m5_location_extractor") == "text-model"


def test_nobody_waits_longer_than_five_seconds_for_either_model():
    client = client_module.BrainLlmClient.__new__(client_module.BrainLlmClient)
    assert client._live_path_budget_s("m4_blueprint") == client._live_path_budget_s("m4_blueprint_backup") == 5
