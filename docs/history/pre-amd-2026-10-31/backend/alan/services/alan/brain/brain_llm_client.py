"""Port of brain/BrainLlmClient.ts — the single LLM client every Alan step uses.

Same contract as the hosted build: `call(BrainCallArgs) -> BrainCallResult`
with per-callType timeouts and retry counts, a per-provider circuit breaker, a
concurrency semaphore, cross-provider fallback and an `alan_llm_calls` trace.

Providers:
  * local     — any OpenAI-compatible /chat/completions server (Ollama default).
                Used for every model id that is not Claude / hosted GPT.
  * anthropic — only if ALAN_ANTHROPIC_API_KEY is set and a prompt pins a Claude model.
  * openai    — only if OPENAI_ALAN_API_KEY is set and a prompt pins a GPT model.

Model resolution: the caller passes the prompt row's model (from
`alan_brain_prompts.model_id`). The hosted build throws when it is empty; the
local build falls back to ALAN_LLM_FAST_MODEL for hot-path calls and
ALAN_LLM_MODEL for everything else, so a fresh install works with one model.

Local latency controls (conversation/reduce_latency.md, roadmap B2/B12):
  * Ollama native requests carry a per-call `think` flag, `keep_alive` and a
    per-tier `num_ctx` (fast tier: ALAN_LLM_NUM_CTX_FAST).
  * `jsonSchema` on BrainCallArgs constrains the output to a JSON schema
    (Ollama `format`, OpenAI-compatible `response_format: json_schema`).
  * ALAN_LLM_FAST_BASE_URL sends fast-tier (live) calls to their own server.
  * Priority gate: live (fast-tier) and background calls use separate
    semaphores, and a background call waits while a live call is in flight or
    ran within ALAN_LLM_LIVE_PRIORITY_WINDOW_S (at most
    ALAN_LLM_BACKGROUND_MAX_WAIT_S).
  * `warm_up()` primes the server's prompt-prefix cache with a system prompt.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from alan.config import LlmConfig, get_properties
from alan.container import Container
from alan.services.alan.brain.brain_errors import BrainAttemptFailure, BrainUnavailableError
from alan.services.alan.brain.brain_fallback_policy import BrainProvider, infer_provider, resolve_fallback_model
from alan.services.alan.llm_call_log_service import LlmCallLogInput, LlmCallLogService

logger = logging.getLogger("alan.brain_llm")

BrainCallType = Literal[
    "m0_claim_extractor",
    "m1_plan",
    "m4_evaluator_fast",
    "m4_liveness",
    "m5_scorer",
    "m5_scorer_summary",
    "m5_scorer_lightweight",
    "m1_domain",
    "m4_domain",
    "m5_scorer_domain",
    "cx_scorer",
    "evidence_extractor",
    "evidence_consolidator",
    "contradiction_detector",
    "interview_summary",
    "dynamic_followup",
    "classification",
    "tone_check",
    # Alan Tech (coding interview) track.
    "m1_tech",
    "m4_tech",
    "tech_hint",
    "tech_observer",
    "m5_tech",
    "m5_tech_feedback",
]

DEFAULT_TIMEOUT_MS = 60_000
HOT_PATH_TIMEOUT_MS = 15_000

CALL_RETRIES: dict[str, int] = {"m1_plan": 1, "m1_domain": 1, "m1_tech": 1}

CALL_TIMEOUTS_MS: dict[str, int] = {
    "m0_claim_extractor": 60_000,
    "m1_plan": 240_000,
    "m4_evaluator_fast": 15_000,
    "m4_liveness": 15_000,
    "m5_scorer": 60_000,
    "m5_scorer_summary": 120_000,
    "m5_scorer_lightweight": 30_000,
    "m1_domain": 240_000,
    "m4_domain": 15_000,
    "m5_scorer_domain": 90_000,
    "cx_scorer": 60_000,
    "evidence_extractor": 60_000,
    "evidence_consolidator": 60_000,
    "contradiction_detector": 60_000,
    "interview_summary": 60_000,
    "dynamic_followup": 15_000,
    "classification": 5_000,
    "tone_check": 15_000,
    "m1_tech": 120_000,
    "m4_tech": 15_000,
    "tech_hint": 10_000,
    # Background on purpose: it must yield the GPU to the live turn (B12).
    "tech_observer": 30_000,
    "m5_tech": 120_000,
    "m5_tech_feedback": 90_000,
}

# Live (hot-path) call types: fast model, fast server, small context window,
# and priority over background calls.
FAST_TIER_CALL_TYPES = (
    "m4_evaluator_fast",
    "m4_domain",
    "dynamic_followup",
    "classification",
    "tone_check",
    "m4_liveness",
    "m4_tech",
    "tech_hint",
)

# Calls whose answer is free text, not JSON (no JSON mode for these).
TEXT_CALL_TYPES = ("dynamic_followup",)

REASONING_OUTPUT_HEADROOM_TOKENS = 2048

# Priority gate poll interval while a background call waits for live calls.
LIVE_GATE_POLL_S = 0.25


def retries_for(call_type: str, timeout_ms: int) -> int:
    if call_type in CALL_RETRIES:
        return CALL_RETRIES[call_type]
    return 1 if timeout_ms <= HOT_PATH_TIMEOUT_MS else 3


def _is_reasoning_model(model_id: str) -> bool:
    m = model_id.lower()
    return m.startswith(("gpt-5", "o1", "o3", "o4"))


@dataclass
class TokenUsage:
    inputTokens: int = 0
    outputTokens: int = 0
    cacheCreationInputTokens: int | None = None
    cacheReadInputTokens: int | None = None

    def as_dict(self) -> dict:
        return {
            "inputTokens": self.inputTokens,
            "outputTokens": self.outputTokens,
            "cacheCreationInputTokens": self.cacheCreationInputTokens,
            "cacheReadInputTokens": self.cacheReadInputTokens,
        }


@dataclass
class BrainCallArgs:
    model: str | None
    system: str | list[dict]
    user: str
    maxTokens: int
    sessionId: str | None
    callType: str
    temperature: float | None = None
    reasoningEffort: str | None = None
    promptId: str | None = None
    # Local addition: force/disable JSON mode. None = infer from callType.
    expectJson: bool | None = None
    # Local addition (lever L16): JSON schema the output must follow. Used only
    # when JSON output is expected and ALAN_LLM_JSON_SCHEMA is on; otherwise
    # plain JSON mode applies.
    jsonSchema: dict | None = None


@dataclass
class BrainCallResult:
    text: str
    usage: TokenUsage
    latencyMs: int
    model: str
    isFallback: bool = False
    fallbackOf: str | None = None


class BrainCircuitOpenError(Exception):
    def __init__(self, provider: str | None = None):
        self.provider = provider
        self.status = 0
        super().__init__(f"Brain LLM circuit breaker is open{f' for {provider}' if provider else ''}")


class _HttpStatusError(Exception):
    def __init__(self, status: int, body: str):
        self.status = status
        super().__init__(f"HTTP {status}: {body[:500]}")


@dataclass
class _BreakerState:
    consecutive_failures: int = 0
    opened_at: float | None = None


@dataclass
class _ProviderResult:
    text: str
    usage: TokenUsage
    raw_response: Any = field(default=None)


class BrainLlmClient:
    def __init__(self) -> None:
        self.properties = get_properties()
        self.llm_call_log = Container.get(LlmCallLogService)
        cfg = self.properties.llm
        size = max(1, cfg.max_concurrent)
        # B12 priority gate: live (fast-tier) and background calls never compete
        # for the same slots; background calls also yield while a live call is in
        # flight or ran recently (see `_wait_for_live_priority`).
        self._live_semaphore = threading.BoundedSemaphore(size)
        self._background_semaphore = threading.BoundedSemaphore(size)
        self._live_lock = threading.Lock()
        self._live_in_flight = 0
        self._last_live_at: float | None = None  # time.monotonic()
        self._breakers: dict[str, _BreakerState] = {p: _BreakerState() for p in ("anthropic", "openai", "local")}
        self._http = httpx.Client()
        # base URL -> (is Ollama, server root without /v1). One probe per server.
        self._probes: dict[str, tuple[bool, str]] = {}
        self._probe_lock = threading.Lock()
        # Models Ollama rejected `think: true` for ("does not support thinking");
        # they are sent `think: false` from then on.
        self._no_think_models: set[str] = set()
        # Last warm-up thread (lets tests join it).
        self._warm_up_thread: threading.Thread | None = None

    @staticmethod
    def _llm() -> LlmConfig:
        """LLM settings read at call time (the cached `self.properties` would hide
        a reload or a test that switches them)."""
        return get_properties().llm

    # ── public ──────────────────────────────────────────────────────────

    def call(self, args: BrainCallArgs) -> BrainCallResult:
        configured_model = self._require_model(args.model, args.callType)
        fallback_model = resolve_fallback_model(configured_model) if self._llm().fallback_enabled else None
        attempts: list[BrainAttemptFailure] = []
        try:
            return self._call_once(args, configured_model, None)
        except Exception as err:  # noqa: BLE001
            attempts.append(self._describe_attempt(configured_model, err))
            if not fallback_model:
                raise BrainUnavailableError(args.callType, attempts, err) from err
            logger.warning(
                "[BrainLlmClient] %s exhausted its retries for %s; failing over to %s",
                configured_model, args.callType, fallback_model,
            )
        try:
            return self._call_once(args, fallback_model, configured_model)
        except Exception as err:  # noqa: BLE001
            attempts.append(self._describe_attempt(fallback_model, err))
            unavailable = BrainUnavailableError(args.callType, attempts, err)
            logger.error("[BrainLlmClient] fallback model failed too; brain call unavailable: %s", unavailable)
            raise unavailable from err

    def is_circuit_open(self, provider: str | None = None) -> bool:
        if provider is None:
            return any(self.is_circuit_open(p) for p in self._breakers)
        breaker = self._breakers[provider]
        if breaker.opened_at is None:
            return False
        if (time.time() * 1000 - breaker.opened_at) > self._llm().circuit_breaker_window_ms:
            breaker.opened_at = None
            breaker.consecutive_failures = 0
            logger.info("[BrainLlmClient] circuit breaker half-open (probe) provider=%s", provider)
            return False
        return True

    def note_live_activity(self) -> None:
        """Mark a live interview as active without making a call (e.g. a session
        just started, or the candidate is speaking). Background calls then yield
        for ALAN_LLM_LIVE_PRIORITY_WINDOW_S."""
        with self._live_lock:
            self._last_live_at = time.monotonic()

    def warm_up(self, call_type: str, system: str, model: str | None = None) -> None:
        """Prime the server's prompt-prefix (KV) cache with `system` (lever L2 /
        C4): sends it plus a one-word user message with `num_predict: 1` to the
        server `call_type` routes to, on a daemon thread. A no-op unless
        ALAN_LLM_WARM_UP is on and the model is served locally. Never raises and
        is not recorded in `alan_llm_calls`."""
        try:
            cfg = self._llm()
            if not cfg.warm_up:
                return
            if not isinstance(system, str):
                system = self._flatten_system(system)
            if not system.strip():
                return
            model_id = self._require_model(model, call_type)
            if infer_provider(model_id) != "local":
                return
            if call_type in FAST_TIER_CALL_TYPES:
                self.note_live_activity()
            thread = threading.Thread(
                target=self._run_warm_up,
                args=(call_type, system, model_id),
                name=f"alan-llm-warm-up-{call_type}",
                daemon=True,
            )
            self._warm_up_thread = thread
            thread.start()
        except Exception as err:  # noqa: BLE001
            logger.warning("[BrainLlmClient] warm-up not started callType=%s: %s", call_type, err)

    # ── internals ───────────────────────────────────────────────────────

    def _run_warm_up(self, call_type: str, system: str, model_id: str) -> None:
        started = time.time()
        try:
            request = self._build_request(
                BrainCallArgs(
                    model=model_id, system=system, user="Hi", maxTokens=1, sessionId=None,
                    callType=call_type, temperature=0.0, expectJson=False,
                ),
                model_id,
                "local",
            )
            # A cold model load can take far longer than the call itself.
            timeout_ms = max(int(self._timeout_ms(call_type) * self._llm().timeout_multiplier), 120_000)
            result = self._invoke_local(request, timeout_ms, call_type)
            logger.info(
                "[BrainLlmClient] warm-up ok callType=%s model=%s server=%s latencyMs=%s promptTokens=%s",
                call_type, model_id, self._base_url_for(call_type), int((time.time() - started) * 1000),
                result.usage.inputTokens,
            )
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BrainLlmClient] warm-up failed callType=%s model=%s latencyMs=%s: %s",
                call_type, model_id, int((time.time() - started) * 1000), err,
            )

    def _require_model(self, model: str | None, call_type: str) -> str:
        model_id = (model or "").strip()
        if model_id:
            return model_id
        cfg = self._llm()
        return cfg.fast_model if call_type in FAST_TIER_CALL_TYPES else cfg.default_model

    def _timeout_ms(self, call_type: str) -> int:
        return CALL_TIMEOUTS_MS.get(call_type, DEFAULT_TIMEOUT_MS)

    # Priority gate (B12 / C3) ------------------------------------------------

    def _begin_live(self) -> None:
        with self._live_lock:
            self._live_in_flight += 1
            self._last_live_at = time.monotonic()

    def _end_live(self) -> None:
        with self._live_lock:
            self._live_in_flight = max(0, self._live_in_flight - 1)
            self._last_live_at = time.monotonic()

    def _live_busy(self, window_s: float) -> bool:
        with self._live_lock:
            if self._live_in_flight > 0:
                return True
            return self._last_live_at is not None and (time.monotonic() - self._last_live_at) < window_s

    def _wait_for_live_priority(self, call_type: str) -> float:
        """Hold a background call while a live call is in flight or ran within
        the priority window, for at most the max wait. Returns seconds waited."""
        cfg = self._llm()
        window_s = float(cfg.live_priority_window_s or 0)
        max_wait_s = float(cfg.background_max_wait_s or 0)
        if max_wait_s <= 0 or not self._live_busy(window_s):
            return 0.0
        started = time.monotonic()
        deadline = started + max_wait_s
        gave_up = False
        while self._live_busy(window_s):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                gave_up = True
                break
            time.sleep(min(LIVE_GATE_POLL_S, remaining))
        waited = time.monotonic() - started
        if gave_up:
            logger.warning(
                "[BrainLlmClient] background call callType=%s waited %.2fs (max) for live calls; proceeding anyway",
                call_type, waited,
            )
        else:
            logger.info(
                "[BrainLlmClient] background call callType=%s waited %.2fs for live calls", call_type, waited,
            )
        return waited

    def _call_once(self, args: BrainCallArgs, model_id: str, fallback_of: str | None) -> BrainCallResult:
        provider = infer_provider(model_id)
        base_timeout = self._timeout_ms(args.callType)
        # Local models are slower than hosted ones — scale the budget.
        timeout_ms = int(base_timeout * (self._llm().timeout_multiplier if provider == "local" else 1))
        if self.is_circuit_open(provider):
            raise BrainCircuitOpenError(provider)

        request = self._build_request(args, model_id, provider)
        live = args.callType in FAST_TIER_CALL_TYPES
        # The gate only matters for the local GPU; hosted calls never wait.
        if live:
            if provider == "local":
                self._begin_live()
            semaphore = self._live_semaphore
        else:
            if provider == "local":
                self._wait_for_live_priority(args.callType)
            semaphore = self._background_semaphore
        try:
            semaphore.acquire()
            try:
                return self._call_acquired(args, request, provider, model_id, fallback_of, base_timeout, timeout_ms)
            finally:
                semaphore.release()
        finally:
            if live and provider == "local":
                self._end_live()

    def _call_acquired(
        self,
        args: BrainCallArgs,
        request: dict,
        provider: str,
        model_id: str,
        fallback_of: str | None,
        base_timeout: int,
        timeout_ms: int,
    ) -> BrainCallResult:
        started = time.time()
        try:
            result = self._call_with_retry(
                request, provider, timeout_ms, retries_for(args.callType, base_timeout), args.callType,
            )
            latency_ms = int((time.time() - started) * 1000)
            self._breakers[provider].consecutive_failures = 0
            logger.info(
                "[BrainLlmClient] call ok callType=%s model=%s latencyMs=%s in=%s out=%s",
                args.callType, model_id, latency_ms, result.usage.inputTokens, result.usage.outputTokens,
            )
            self.llm_call_log.record(
                LlmCallLogInput(
                    sessionId=args.sessionId, callType=args.callType, provider=provider, model=model_id,
                    promptId=args.promptId, request=request, rawResponse=result.raw_response,
                    usage=result.usage.as_dict(), latencyMs=latency_ms, isError=False,
                )
            )
            return BrainCallResult(
                text=result.text, usage=result.usage, latencyMs=latency_ms, model=model_id,
                isFallback=fallback_of is not None, fallbackOf=fallback_of,
            )
        except Exception as err:
            latency_ms = int((time.time() - started) * 1000)
            status = self._extract_status(err)
            if status >= 500 or status == 429 or status == 0:
                self._record_failure(provider)
            logger.error("[BrainLlmClient] call failed callType=%s model=%s: %s", args.callType, model_id, err)
            self.llm_call_log.record(
                LlmCallLogInput(
                    sessionId=args.sessionId, callType=args.callType, provider=provider, model=model_id,
                    promptId=args.promptId, request=request, rawResponse=None, usage=None,
                    latencyMs=latency_ms, isError=True, err=err,
                )
            )
            raise

    def _call_with_retry(
        self, request: dict, provider: str, timeout_ms: int, retries: int, call_type: str = "",
    ) -> _ProviderResult:
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                if provider == "anthropic":
                    return self._invoke_anthropic(request, timeout_ms)
                if provider == "openai":
                    return self._invoke_openai_responses(request, timeout_ms)
                return self._invoke_local(request, timeout_ms, call_type)
            except Exception as err:  # noqa: BLE001
                last_err = err
                status = self._extract_status(err)
                retriable = status >= 500 or status == 429 or status == 0
                if not retriable or attempt == retries:
                    raise
                time.sleep((200 * (2**attempt) + random.random() * 100) / 1000)
        raise last_err or RuntimeError("BrainLlmClient: retry loop exhausted")

    @staticmethod
    def _flatten_system(system: str | list[dict]) -> str:
        if isinstance(system, str):
            return system
        return "\n\n".join(block.get("text", "") for block in system)

    def _build_request(self, args: BrainCallArgs, model_id: str, provider: str) -> dict:
        system = self._flatten_system(args.system)
        if provider == "anthropic":
            return {
                "model": model_id,
                "max_tokens": args.maxTokens,
                "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                "messages": [{"role": "user", "content": args.user}],
                **({"temperature": args.temperature} if args.temperature is not None else {}),
            }
        if provider == "openai":
            body: dict[str, Any] = {
                "model": model_id,
                "instructions": system,
                "input": args.user,
                "max_output_tokens": args.maxTokens + (REASONING_OUTPUT_HEADROOM_TOKENS if _is_reasoning_model(model_id) else 0),
                "store": False,
            }
            if _is_reasoning_model(model_id):
                body["reasoning"] = {"effort": args.reasoningEffort or "low"}
            elif args.temperature is not None:
                body["temperature"] = args.temperature
            return body

        cfg = self._llm()
        expect_json = args.expectJson
        if expect_json is None:
            expect_json = args.callType not in TEXT_CALL_TYPES
        body = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": args.user},
            ],
            "max_tokens": args.maxTokens,
            "temperature": args.temperature if args.temperature is not None else 0.2,
            "stream": False,
        }
        if expect_json and args.jsonSchema and cfg.json_schema_mode:
            # Lever L16: constrained decoding against the caller's schema. The
            # Ollama native path reads the schema back out of this field.
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "out", "schema": args.jsonSchema},
            }
        elif expect_json and cfg.json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    def _post(self, url: str, headers: dict, body: dict, timeout_ms: int) -> dict:
        try:
            resp = self._http.post(url, headers=headers, json=body, timeout=timeout_ms / 1000)
        except httpx.HTTPError as err:
            raise _HttpStatusError(0, f"{type(err).__name__}: {err}") from err
        if resp.status_code >= 400:
            raise _HttpStatusError(resp.status_code, resp.text)
        return resp.json()

    def _base_url_for(self, call_type: str) -> str:
        """C1: fast-tier (live) calls go to ALAN_LLM_FAST_BASE_URL when it is set,
        so background scoring can never evict the live prompt cache (lever L1)."""
        cfg = self._llm()
        fast_url = (cfg.fast_base_url or "").strip()
        if fast_url and call_type in FAST_TIER_CALL_TYPES:
            return fast_url
        return cfg.base_url

    def _probe(self, base_url: str) -> tuple[bool, str]:
        """Probe each server once: Ollama's OpenAI-compatible /v1 endpoint ignores
        `num_ctx` and silently truncates prompts to its default window (4096
        tokens), which cuts the head of every Alan system prompt. When the server
        is Ollama we use its native /api/chat, which honours `options.num_ctx`.
        Returns (is Ollama, server root). A server that cannot be reached is not
        cached, so it is probed again once it is up."""
        key = base_url.rstrip("/")
        cached = self._probes.get(key)
        if cached is not None:
            return cached
        root = key.removesuffix("/v1")
        try:
            resp = self._http.get(root + "/api/version", timeout=3)
        except Exception:  # noqa: BLE001
            return (False, root)
        try:
            is_ollama = resp.status_code == 200 and "version" in resp.json()
        except Exception:  # noqa: BLE001
            is_ollama = False
        with self._probe_lock:
            self._probes[key] = (is_ollama, root)
        return (is_ollama, root)

    def _num_ctx_for(self, call_type: str) -> int:
        """B2 step 3 / L5: a smaller window for live calls. Ollama reloads a model
        whenever `num_ctx` changes, so the fast window is used only when the live
        tier is isolated (its own server, or its own model); otherwise one
        shared model would thrash between the two sizes."""
        cfg = self._llm()
        if call_type in FAST_TIER_CALL_TYPES:
            isolated = bool((cfg.fast_base_url or "").strip()) or cfg.fast_model != cfg.default_model
            if isolated:
                return cfg.num_ctx_fast
        return cfg.num_ctx

    def _invoke_ollama_native(self, request: dict, timeout_ms: int, call_type: str = "", root: str | None = None) -> _ProviderResult:
        cfg = self._llm()
        if root is None:
            root = self._probe(self._base_url_for(call_type))[1]
        num_ctx = self._num_ctx_for(call_type)
        model_id = request["model"]
        think = call_type in cfg.think_call_types and model_id not in self._no_think_models
        options: dict[str, Any] = {
            "num_ctx": num_ctx,
            # Thinking tokens count against num_predict; leave room for them.
            "num_predict": request["max_tokens"] + (REASONING_OUTPUT_HEADROOM_TOKENS if think else 0),
            "temperature": request["temperature"],
        }
        body: dict[str, Any] = {
            "model": model_id,
            "messages": request["messages"],
            "stream": False,
            # B2: thinking only for the call types that benefit (M1/M5).
            "think": think,
            "options": options,
        }
        keep_alive = _ollama_keep_alive(cfg.keep_alive)
        if keep_alive is not None:
            body["keep_alive"] = keep_alive
        response_format = request.get("response_format")
        if response_format:
            schema = (
                (response_format.get("json_schema") or {}).get("schema")
                if response_format.get("type") == "json_schema"
                else None
            )
            body["format"] = schema if schema else "json"
        url = root + "/api/chat"
        headers = {"Content-Type": "application/json"}
        try:
            data = self._post(url, headers, body, timeout_ms)
        except _HttpStatusError as err:
            # Ollama answers 400 "<model> does not support thinking" when think is
            # true for a model without it: remember that and retry without.
            if not (think and err.status == 400 and "support thinking" in str(err)):
                raise
            logger.warning("[BrainLlmClient] %s does not support thinking; sending think=false from now on", model_id)
            self._no_think_models.add(model_id)
            retry_body = {
                **body,
                "think": False,
                "options": {**options, "num_predict": request["max_tokens"]},
            }
            data = self._post(url, headers, retry_body, timeout_ms)
        text = _strip_think_blocks(((data.get("message") or {}).get("content") or "").strip())
        usage = TokenUsage(inputTokens=data.get("prompt_eval_count") or 0, outputTokens=data.get("eval_count") or 0)
        if usage.inputTokens >= num_ctx - 8:
            logger.warning(
                "[BrainLlmClient] prompt filled the whole %s-token context window (callType=%s); it was probably "
                "truncated. Raise ALAN_LLM_NUM_CTX%s.",
                num_ctx, call_type, "_FAST" if num_ctx == cfg.num_ctx_fast and call_type in FAST_TIER_CALL_TYPES else "",
            )
        return _ProviderResult(text=text, usage=usage, raw_response=data)

    def _invoke_local(self, request: dict, timeout_ms: int, call_type: str = "") -> _ProviderResult:
        cfg = self._llm()
        base_url = self._base_url_for(call_type)
        is_ollama, root = self._probe(base_url)
        if is_ollama:
            return self._invoke_ollama_native(request, timeout_ms, call_type, root)
        data = self._post(
            base_url.rstrip("/") + "/chat/completions",
            {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"},
            request,
            timeout_ms,
        )
        choice = (data.get("choices") or [{}])[0]
        text = ((choice.get("message") or {}).get("content") or "").strip()
        text = _strip_think_blocks(text)
        u = data.get("usage") or {}
        usage = TokenUsage(inputTokens=u.get("prompt_tokens") or 0, outputTokens=u.get("completion_tokens") or 0)
        return _ProviderResult(text=text, usage=usage, raw_response=data)

    def _invoke_anthropic(self, request: dict, timeout_ms: int) -> _ProviderResult:
        key = self._llm().anthropic_api_key
        if not key:
            raise _HttpStatusError(401, "ALAN_ANTHROPIC_API_KEY not set")
        data = self._post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            request,
            timeout_ms,
        )
        u = data.get("usage") or {}
        usage = TokenUsage(
            inputTokens=u.get("input_tokens") or 0,
            outputTokens=u.get("output_tokens") or 0,
            cacheCreationInputTokens=u.get("cache_creation_input_tokens"),
            cacheReadInputTokens=u.get("cache_read_input_tokens"),
        )
        text = next((c.get("text", "") for c in data.get("content", []) if c.get("type") == "text"), "").strip()
        return _ProviderResult(text=text, usage=usage, raw_response=data)

    def _invoke_openai_responses(self, request: dict, timeout_ms: int) -> _ProviderResult:
        key = self._llm().openai_api_key
        if not key:
            raise _HttpStatusError(401, "OPENAI_ALAN_API_KEY not set")
        data = self._post(
            "https://api.openai.com/v1/responses",
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            request,
            timeout_ms,
        )
        text = data.get("output_text") or ""
        if not text:
            parts = []
            for item in data.get("output") or []:
                if item.get("type") and item["type"] != "message":
                    continue
                for block in item.get("content") or []:
                    if block.get("type") == "output_text":
                        parts.append(block.get("text", ""))
            text = "".join(parts)
        u = data.get("usage") or {}
        usage = TokenUsage(
            inputTokens=u.get("input_tokens") or 0,
            outputTokens=u.get("output_tokens") or 0,
            cacheReadInputTokens=(u.get("input_tokens_details") or {}).get("cached_tokens"),
        )
        return _ProviderResult(text=text.strip(), usage=usage, raw_response=data)

    def _record_failure(self, provider: str) -> None:
        breaker = self._breakers[provider]
        breaker.consecutive_failures += 1
        if breaker.consecutive_failures >= self._llm().circuit_breaker_threshold and breaker.opened_at is None:
            breaker.opened_at = time.time() * 1000
            logger.error("[BrainLlmClient] circuit OPENED for %s", provider)

    @staticmethod
    def _extract_status(err: BaseException) -> int:
        return int(getattr(err, "status", 0) or 0)

    def _describe_attempt(self, model_id: str, err: BaseException) -> BrainAttemptFailure:
        return BrainAttemptFailure(
            model=model_id,
            provider=infer_provider(model_id),
            status=self._extract_status(err),
            errorName=type(err).__name__,
            message=str(err),
        )


def _strip_think_blocks(text: str) -> str:
    """Reasoning models served locally (qwen3, deepseek-r1) prepend <think>…</think>."""
    if "<think>" in text and "</think>" in text:
        return text.split("</think>", 1)[1].strip()
    return text


def _ollama_keep_alive(value: str | None) -> int | float | str | None:
    """Ollama parses a JSON number as seconds (negative = keep loaded forever)
    and a string as a Go duration ("5m"); a bare "-1" string is rejected, so
    numeric values are sent as numbers. Empty = leave the server default."""
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return raw
