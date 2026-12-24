"""Port of brain/BrainLlmClient.ts — the single LLM client every Buddy step uses.

Same contract as the hosted build: `call(BrainCallArgs) -> BrainCallResult`
with per-callType timeouts and retry counts, a per-provider circuit breaker, a
concurrency semaphore, cross-provider fallback and an `alan_llm_calls` trace.

Providers:
  * local     — any OpenAI-compatible /chat/completions server (Ollama default).
                Used for every model id that is not Claude / hosted GPT.
  * anthropic — only if BUDDY_ANTHROPIC_API_KEY is set and a prompt pins a Claude model.
  * openai    — only if OPENAI_BUDDY_API_KEY is set and a prompt pins a GPT model.

Model resolution: the caller passes the prompt row's model (from
`alan_brain_prompts.model_id`). The hosted build throws when it is empty; the
local build falls back to BUDDY_LLM_FAST_MODEL for hot-path calls and
BUDDY_LLM_MODEL for everything else, so a fresh install works with one model.

Local latency controls (conversation/reduce_latency.md, roadmap B2/B12):
  * Ollama native requests carry a per-call `think` flag, `keep_alive` and a
    per-tier `num_ctx` (fast tier: BUDDY_LLM_NUM_CTX_FAST).
  * `jsonSchema` on BrainCallArgs constrains the output to a JSON schema
    (Ollama `format`, OpenAI-compatible `response_format: json_schema`).
  * BUDDY_LLM_FAST_BASE_URL sends fast-tier (live) calls to their own server.
  * Priority gate: live (fast-tier) and background calls use separate
    semaphores, and a background call waits while a live call is in flight or
    ran within BUDDY_LLM_LIVE_PRIORITY_WINDOW_S (at most
    BUDDY_LLM_BACKGROUND_MAX_WAIT_S).
  * `warm_up()` primes the server's prompt-prefix cache with a system prompt.

Multimodal (upstream M5 v4, Nov 2026): `user` is a string for every text call
or a list of typed content parts (text + base64 images) for the Tier 4 vision
checks — see `brain_llm_content` for the per-provider mapping and the trace
redaction. Locally the parts travel as chat-completions `image_url` data-URI
blocks, or as `images: [base64]` on the message when the server is Ollama's
native `/api/chat`. A vision call with no model on its prompt row falls back
to BUDDY_LLM_VISION_MODEL (then BUDDY_LLM_MODEL); an Ollama model that reports
no `vision` capability is refused up front (HTTP-400-style, not retried, no
breaker hit) so it can never "classify" a frame it was not shown.
"""
from __future__ import annotations

import logging
import ipaddress
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from buddy.config import LlmConfig, get_properties
from buddy.container import Container
from buddy.services.buddy.brain.brain_errors import BrainAttemptFailure, BrainUnavailableError
from buddy.services.buddy.brain.brain_fallback_policy import BrainProvider, infer_provider, resolve_fallback_model
from buddy.services.buddy.brain.brain_llm_content import (
    BrainUserContent,
    chat_messages_to_ollama,
    redact_local_image_payloads,
    to_anthropic_user_content,
    to_chat_completions_user_content,
    to_open_ai_input,
)
from buddy.services.buddy.brain._js_compat import js_stringify
from buddy.services.buddy.llm_call_log_service import LlmCallLogInput, LlmCallLogService

logger = logging.getLogger("buddy.brain_llm")

BrainCallType = Literal[
    "m0_claim_extractor",
    "m1_plan",
    "m4_evaluator_fast",
    "m4_liveness",
    "m5_scorer",
    "m5_scorer_summary",
    "m5_scorer_lightweight",
    # M5 v4 fraud stack (Nov 2026, brain handoff buddy-fraud-stack-tier4-m5v2.7):
    # the Location v2 said-country extractor and the three Tier 4 vision checks
    # (one call per frame / snapshot / photo pair). Each its own callType so
    # cost, latency and failure rate stay separable per layer in the LLM-call
    # trace.
    "m5_location_extractor",
    "m5_tier4_face",
    "m5_tier4_curtain",
    "m5_tier4_video",
    "m1_domain",
    "m1_domain_compact",
    "m4_domain",
    "m4_correctness_review",
    # A turn of a spoken system design interview (design_interview.py).
    "m4_design",
    # A blueprint interview (blueprint/): matching and wording before it, one call per
    # answer (the backup is the small model), scoring and the written feedback after it.
    "m1_blueprint",
    "m4_blueprint",
    "m4_blueprint_backup",
    "m5_blueprint",
    "m5_blueprint_report",
    "m5_answer_rescore",
    "m5_scorer_domain",
    # The score of a design interview. Not one of the thinking calls: its plan of
    # reasons before scores does that work, and thinking used up the whole reply.
    "m5_design",
    "cx_scorer",
    "evidence_extractor",
    "evidence_consolidator",
    "contradiction_detector",
    "interview_summary",
    "dynamic_followup",
    # Prepared follow-ups for question-bank questions (bank_probes.py): written
    # ahead on the background model, chosen live on the fast one.
    "bank_probes",
    "bank_what_if",
    "bank_probe_pick",
    "classification",
    "tone_check",
    # Buddy Tech (coding interview) track.
    "m1_tech",
    "m4_tech",
    "tech_hint",
    "tech_observer",
    "m5_tech",
    "m5_tech_feedback",
]

DEFAULT_TIMEOUT_MS = 60_000
HOT_PATH_TIMEOUT_MS = 15_000

CALL_RETRIES: dict[str, int] = {
    "m1_plan": 1,
    "m1_domain": 1,
    "m1_tech": 1,
    # A failed pick falls back to the live follow-up writer at once.
    "bank_probe_pick": 0,
    # The small model answers instead, then the prepared follow-up.
    "m4_blueprint": 0,
    "m4_blueprint_backup": 0,
    # M5 (Faizan, 2026-11-04): one retry, paired with the 120 s budget below,
    # bounds a scoring call to 4 min per leg / 8 min with the fallback leg —
    # the same worst case as the old 4 × 60 s, with twice the room per attempt.
    "m5_scorer": 1,
}

CALL_TIMEOUTS_MS: dict[str, int] = {
    "m0_claim_extractor": 60_000,
    "m1_plan": 240_000,
    "m4_evaluator_fast": 15_000,
    "m4_liveness": 15_000,
    # 120 s, not 60 s (Faizan, 2026-11-04): over 7 days of prod, 21 % of the
    # successful gpt-5.4 M5 calls ran past 45 s and the mean was 38 s, so the
    # 60 s budget was timing out healthy calls, re-sending the whole prompt up
    # to three more times, and then failing both providers on long transcripts.
    # Nothing waits on M5, so the extra budget costs the candidate nothing.
    "m5_scorer": 120_000,
    "m5_scorer_summary": 120_000,
    "m5_scorer_lightweight": 30_000,
    # One-line JSON over five Q/A pairs.
    "m5_location_extractor": 30_000,
    # One vision call per frame (two photos for the face check); 200-300
    # visible tokens each. Runs in the post-session job alongside the tiers.
    "m5_tier4_face": 60_000,
    "m5_tier4_curtain": 60_000,
    "m5_tier4_video": 60_000,
    "m1_domain": 240_000,
    "m1_domain_compact": 120_000,
    "m4_domain": 15_000,
    "m4_correctness_review": 30_000,
    "m4_design": 15_000,
    "m1_blueprint": 120_000,
    "m4_blueprint": 5_000,  # normally 1 s and at most 2; after this the small model answers
    "m4_blueprint_backup": 6_000,
    "m5_blueprint": 120_000,
    "m5_blueprint_report": 120_000,
    "m5_answer_rescore": 60_000,
    "m5_scorer_domain": 90_000,
    "m5_design": 120_000,
    "cx_scorer": 60_000,
    "evidence_extractor": 60_000,
    "evidence_consolidator": 60_000,
    "contradiction_detector": 60_000,
    "interview_summary": 60_000,
    "dynamic_followup": 15_000,
    "bank_probes": 60_000,
    "bank_what_if": 60_000,
    "bank_probe_pick": 4_000,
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
    "bank_probe_pick",
    "classification",
    "tone_check",
    "m4_liveness",
    "m4_tech",
    "tech_hint",
    "m4_blueprint_backup",
)

# Background-model calls made from inside a live turn: the candidate is waiting
# for them, so they get a short total budget (config.correctness_review_budget_s)
# and neither wait out the live-priority window nor fail over to another model.
# A design interview's turn is the answer itself, not an extra check, so it has
# its own budget. It runs here because the fast model was too weak for it: in 14
# test answers it miscounted the points made and explained one idea wrongly.
LIVE_PATH_BACKGROUND_CALL_TYPES = ("m4_correctness_review", "m4_design", "m4_blueprint")
DESIGN_TURN_BUDGET_S = 20.0
BLUEPRINT_TURN_BUDGET_S = 5.0

# The Tier 4 vision checks (image parts in the user turn).
VISION_CALL_TYPES = ("m5_tier4_face", "m5_tier4_curtain", "m5_tier4_video")

# Calls whose answer is free text, not JSON (no JSON mode for these). The
# vision prompts answer in `REASONING: … / VERDICT: …` lines, so the local
# default-on JSON mode must stay off for them.
TEXT_CALL_TYPES = ("dynamic_followup", *VISION_CALL_TYPES)

# `/json/i` (no `u` flag → ASCII case folding).
_JSON_WORD_RE = re.compile("json", re.IGNORECASE | re.ASCII)

REASONING_OUTPUT_HEADROOM_TOKENS = 2048

# Priority gate poll interval while a background call waits for live calls.
LIVE_GATE_POLL_S = 0.25

# Live-call time budget (BUDDY_LLM_LIVE_DEADLINE): a retry needs at least this
# much of the budget left, and an attempt is never cut shorter than this.
MIN_RETRY_BUDGET_S = 3.0
MIN_ATTEMPT_MS = 2_000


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
    # The user turn: a string for every text call, or typed content parts
    # (text + base64 images) for the Tier 4 vision checks — see
    # `brain_llm_content` for the per-provider mapping and the log redaction.
    user: BrainUserContent
    maxTokens: int
    sessionId: str | None
    callType: str
    temperature: float | None = None
    reasoningEffort: str | None = None
    promptId: str | None = None
    # Local addition: force/disable JSON mode. None = infer from callType.
    expectJson: bool | None = None
    # Local addition (lever L16): JSON schema the output must follow. Used only
    # when JSON output is expected and BUDDY_LLM_JSON_SCHEMA is on; otherwise
    # plain JSON mode applies.
    jsonSchema: dict | None = None
    # Ask the model for a JSON object (OpenAI `text.format.type = json_object`;
    # the reference's chat-completions `response_format`). No Anthropic
    # equivalent — the prompt's own "STRICT JSON" instruction carries it there.
    # On the local provider it switches JSON mode on for a callType that would
    # otherwise be read as free text (unless `expectJson` says otherwise).
    jsonObject: bool | None = None
    # Local addition: a total time budget in seconds for this call (slot wait,
    # attempts and back-off), tighter than the call type's own timeout, for
    # optional work done while something else waits on it (see tech `_give_hint`).
    # No fail-over to a second model. None = the call type's timeout.
    budgetS: float | None = None
    # Local addition: False for a test run of a prompt (prompt_check.py): sent
    # exactly as given and not stored with the interviews' calls.
    trace: bool = True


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


class BrainQueueTimeoutError(Exception):
    """A live call waited its whole time budget for a free slot (status 0, so the
    caller treats it like any other unavailable-model failure)."""

    def __init__(self, call_type: str, waited_s: float):
        self.status = 0
        super().__init__(f"No free live slot for {call_type} after {waited_s:.1f}s")


@dataclass
class _BreakerState:
    consecutive_failures: int = 0
    opened_at: float | None = None


@dataclass
class _ProviderResult:
    text: str
    usage: TokenUsage
    raw_response: Any = field(default=None)
    # Local fix: the request as actually sent (after repeatable decoding and the
    # thinking switch were applied), so the call trace shows what ran.
    sent_request: Any = field(default=None)


# ── Local context-window guard ──────────────────────────────────────────────
# Ollama silently truncates a prompt that does not fit `num_ctx`, so an
# over-long transcript or résumé produced a plan / score from a cut-off prompt
# with nothing but a log line to show for it. Before each native call the
# prompt size is estimated and, when it would not fit, that one call is given
# a larger window (doubling, up to BUDDY_LLM_NUM_CTX_MAX). Ollama reloads the
# model when `num_ctx` changes (a few seconds each way), which is why the
# normal window stays the default and only the rare oversized call pays.

# Conservative on purpose: the recorded local calls ran ~4.2 characters per
# token, so 3.5 over-estimates the prompt by about a fifth.
CTX_CHARS_PER_TOKEN = 3.5
# Room kept for the answer. `num_predict` is a ceiling, not an expectation (M1
# asks for 24k), so the reserve is capped at the size of the largest real
# output (a 17-stage domain plan, ~5k tokens).
CTX_OUTPUT_RESERVE_TOKENS = 6_000


def estimate_prompt_tokens(messages: list) -> int:
    """Rough token count of chat `messages` (text only), erring high."""
    chars = 0
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            chars += len(content)
        elif isinstance(content, list):
            chars += sum(len(part.get("text") or "") for part in content if isinstance(part, dict))
    return int(chars / CTX_CHARS_PER_TOKEN) + 16 * len(messages)


def fit_num_ctx(base: int, ceiling: int, prompt_tokens: int, num_predict: int) -> int:
    """The context window for one call: `base` when the prompt plus the output
    reserve fits, otherwise `base` doubled until it does, never past `ceiling`
    (and never below `base`, so a ceiling under the base switches this off)."""
    if base <= 0 or ceiling <= base:
        return base  # nothing to grow from, or the bump is switched off
    needed = prompt_tokens + max(0, min(num_predict, CTX_OUTPUT_RESERVE_TOKENS))
    ctx = base
    while ctx < needed and ctx < ceiling:
        ctx = min(ctx * 2, ceiling)
    return ctx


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
        self._amd_background = threading.Condition()
        self._amd_background_busy = False
        self._amd_background_waiters: list[tuple[int, object]] = []
        self._live_lock = threading.Lock()
        self._live_in_flight = 0
        self._last_live_at: float | None = None  # time.monotonic()
        self._breakers: dict[str, _BreakerState] = {
            p: _BreakerState() for p in ("anthropic", "openai", "local", "local:live", "local:background")
        }
        self._http = httpx.Client()
        self._resume_http = httpx.Client(trust_env=False, follow_redirects=False)
        self._breakers["local:resume"] = _BreakerState()
        # base URL -> (is Ollama, server root without /v1). One probe per server.
        self._probes: dict[str, tuple[bool, str]] = {}
        self._probe_lock = threading.Lock()
        # Models Ollama rejected `think: true` for ("does not support thinking");
        # they are sent `think: false` from then on.
        self._no_think_models: set[str] = set()
        # "<server root>|<model id>" → whether Ollama lists the `vision` capability.
        self._ollama_vision: dict[str, bool] = {}
        # Last warm-up thread (lets tests join it).
        self._warm_up_thread: threading.Thread | None = None

    @staticmethod
    def _llm() -> LlmConfig:
        """LLM settings read at call time (the cached `self.properties` would hide
        a reload or a test that switches them)."""
        return get_properties().llm

    # ── public ──────────────────────────────────────────────────────────

    def call(self, args: BrainCallArgs) -> BrainCallResult:
        if args.trace:
            from buddy.services.buddy.answer_guard import protect

            args = protect(args)
        configured_model = self._require_model(args.model, args.callType)
        if args.callType.startswith("resume_"):
            host = urlsplit(self._base_url_for(args.callType)).hostname
            try:
                loopback = bool(host and ipaddress.ip_address(host).is_loopback)
            except ValueError:
                loopback = host == "localhost"
            if not loopback or infer_provider(configured_model) != "local":
                raise ValueError("Resume inference requires a local model on a loopback endpoint.")
            return self._call_once(args, configured_model, None)
        fallback_model = resolve_fallback_model(configured_model) if self._llm().fallback_enabled else None
        if self._live_path_budget_s(args.callType) or args.budgetS:
            fallback_model = None  # a second model would run past the budget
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
            return any(self.is_circuit_open(p) for p in self._breakers if p != "local:resume")
        if provider == "local" and self._llm().runtime == "amd_dual_gpu":
            return any(self.is_circuit_open(p) for p in ("local:live", "local:background"))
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
        for BUDDY_LLM_LIVE_PRIORITY_WINDOW_S."""
        with self._live_lock:
            self._last_live_at = time.monotonic()

    def warm_up(self, call_type: str, system: str, model: str | None = None) -> None:
        """Prime the server's prompt-prefix (KV) cache with `system` (lever L2 /
        C4): sends it plus a one-word user message with `num_predict: 1` to the
        server `call_type` routes to, on a daemon thread. A no-op unless
        BUDDY_LLM_WARM_UP is on and the model is served locally. Never raises and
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
                name=f"buddy-llm-warm-up-{call_type}",
                daemon=True,
            )
            self._warm_up_thread = thread
            thread.start()
        except Exception as err:  # noqa: BLE001
            logger.warning("[BrainLlmClient] warm-up not started callType=%s: %s", call_type, err)

    def warm_up_sequence(self, prompts: list) -> None:
        """`warm_up` for several prompts — `(call_type, system, model)` each —
        primed one after another on ONE daemon thread, in the order given. A
        server that keeps a single cached prompt per model ends up holding the
        last one, so the prompt the next live call needs goes last. Same rules
        as `warm_up`: a no-op when BUDDY_LLM_WARM_UP is off, an entry for a
        hosted model or with an empty prompt is skipped, and it never raises."""
        try:
            if not self._llm().warm_up:
                return
            ready: list[tuple[str, str, str]] = []
            for call_type, system, model in prompts:
                try:
                    if not isinstance(system, str):
                        system = self._flatten_system(system)
                    if not system.strip():
                        continue
                    model_id = self._require_model(model, call_type)
                    if infer_provider(model_id) != "local":
                        continue
                    ready.append((call_type, system, model_id))
                except Exception as err:  # noqa: BLE001 — one bad entry must not drop the rest
                    logger.warning("[BrainLlmClient] warm-up skipped callType=%s: %s", call_type, err)
            if not ready:
                return
            if any(call_type in FAST_TIER_CALL_TYPES for call_type, _system, _model in ready):
                self.note_live_activity()

            def _run() -> None:
                for call_type, system, model_id in ready:
                    self._run_warm_up(call_type, system, model_id)

            thread = threading.Thread(target=_run, name="buddy-llm-warm-up-sequence", daemon=True)
            self._warm_up_thread = thread
            thread.start()
        except Exception as err:  # noqa: BLE001
            logger.warning("[BrainLlmClient] warm-up sequence not started: %s", err)

    # ── internals ───────────────────────────────────────────────────────

    def _run_warm_up(self, call_type: str, system: str, model_id: str) -> None:
        started = time.time()
        try:
            from buddy.services.buddy import answer_guard, feature_switches as fs

            # The same prompt the live call will send, or the primed cache is wasted.
            if answer_guard.applies_to(call_type) and fs.is_on(fs.ANSWER_GUARD):
                system = answer_guard.guarded(system)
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
        cfg = self._llm()
        if cfg.runtime == "amd_dual_gpu":
            return cfg.fast_model if call_type in FAST_TIER_CALL_TYPES else cfg.default_model
        model_id = (model or "").strip()
        if model_id:
            return model_id
        cfg = self._llm()
        if call_type in VISION_CALL_TYPES:
            # Local addition: the text default is rarely a vision model, so the
            # Tier 4 checks get their own fallback before the general one.
            vision_model = (getattr(cfg, "vision_model", None) or os.environ.get("BUDDY_LLM_VISION_MODEL") or "").strip()
            if vision_model:
                return vision_model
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

    def _live_path_budget_s(self, call_type: str) -> float:
        """Total seconds a background call made inside a live turn may take; 0 for
        every other call (and when the budget is switched off)."""
        if call_type not in LIVE_PATH_BACKGROUND_CALL_TYPES:
            return 0.0
        if call_type == "m4_design":
            return DESIGN_TURN_BUDGET_S
        if call_type == "m4_blueprint":
            return BLUEPRINT_TURN_BUDGET_S
        return max(0.0, float(self._llm().correctness_review_budget_s or 0))

    def _wait_for_live_priority(self, call_type: str) -> float:
        """Hold a background call while a live call is in flight or ran within
        the priority window, for at most the max wait. Returns seconds waited."""
        cfg = self._llm()
        if cfg.runtime == "amd_dual_gpu":
            # Startup verifies two independently loaded physical GPU lanes.
            # Waiting for the other lane would serialize otherwise independent work.
            return 0.0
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
        private = args.callType.startswith("resume_")
        if private:
            base_timeout = 10_000
        # Local models are slower than hosted ones — scale the budget.
        timeout_ms = int(base_timeout * (self._llm().timeout_multiplier if provider == "local" else 1))
        if self.is_circuit_open(self._breaker_key(provider, args.callType)):
            raise BrainCircuitOpenError(provider)

        request = self._build_request(args, model_id, provider)
        live = args.callType in FAST_TIER_CALL_TYPES
        queued_at = time.monotonic()
        # A background call the candidate is waiting for: one short budget, set
        # by config, instead of the call type's (scaled) timeout.
        bounded_s = self._live_path_budget_s(args.callType)
        if provider == "local" and not live and self._llm().runtime == "amd_dual_gpu":
            # The background model serves one request at a time. Keep pending
            # work in Buddy so report calls can pass optional observations.
            priority = (2 if args.callType == "resume_rewrite" else 3) if private else int(args.callType in {"tech_observer", "m5_scorer_summary"})
            if args.callType in LIVE_PATH_BACKGROUND_CALL_TYPES:
                priority = -1  # someone is waiting for Buddy to speak
            token = (priority, object())
            bg_deadline = queued_at + bounded_s if bounded_s else None
            with self._amd_background:
                self._amd_background_waiters.append(token)
                got_turn = self._amd_background.wait_for(
                    lambda: not self._amd_background_busy
                    and min(self._amd_background_waiters, key=lambda entry: entry[0]) is token,
                    timeout=bounded_s or None,
                )
                self._amd_background_waiters.remove(token)
                if not got_turn:
                    # Leaving the queue may promote the next waiter.
                    self._amd_background.notify_all()
                else:
                    self._amd_background_busy = True
            if not got_turn:
                waited_s = time.monotonic() - queued_at
                logger.warning(
                    "[BrainLlmClient] callType=%s waited %.1fs for the background model; giving up", args.callType, waited_s,
                )
                raise BrainQueueTimeoutError(args.callType, waited_s)
            try:
                return self._call_acquired(
                    args, request, provider, model_id, fallback_of, base_timeout, timeout_ms,
                    queue_ms=int((time.monotonic() - queued_at) * 1000), deadline=bg_deadline,
                )
            finally:
                with self._amd_background:
                    self._amd_background_busy = False
                    self._amd_background.notify_all()
        # The gate only matters for the local GPU; hosted calls never wait.
        if live:
            if provider == "local":
                self._begin_live()
            semaphore = self._live_semaphore
        else:
            if provider == "local" and not bounded_s:
                self._wait_for_live_priority(args.callType)
            semaphore = self._background_semaphore
        # A live call gets one time budget for the wait, every attempt and the
        # back-off between them; everything else keeps the old behaviour.
        if bounded_s:
            deadline = queued_at + bounded_s
        else:
            deadline = queued_at + timeout_ms / 1000 if live and self._llm().live_deadline else None
        if args.budgetS and args.budgetS > 0:
            own = queued_at + float(args.budgetS)
            deadline = own if deadline is None else min(deadline, own)
        try:
            if deadline is None:
                semaphore.acquire()
            elif not semaphore.acquire(timeout=max(0.0, deadline - time.monotonic())):
                waited_s = time.monotonic() - queued_at
                logger.error(
                    "[BrainLlmClient] live call callType=%s waited %.1fs for a free slot; giving up", args.callType, waited_s,
                )
                raise BrainQueueTimeoutError(args.callType, waited_s)
            try:
                return self._call_acquired(
                    args, request, provider, model_id, fallback_of, base_timeout, timeout_ms,
                    queue_ms=int((time.monotonic() - queued_at) * 1000), deadline=deadline,
                )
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
        queue_ms: int = 0,
        deadline: float | None = None,
    ) -> BrainCallResult:
        # What the trace row stores: the request minus inline image bytes.
        private = args.callType.startswith("resume_")
        logged_request = None if private else redact_local_image_payloads(request)
        started = time.time()
        try:
            result = self._call_with_retry(
                request, provider, min(timeout_ms, 45_000) if private else timeout_ms,
                0 if private else retries_for(args.callType, base_timeout), args.callType, deadline,
            )
            latency_ms = int((time.time() - started) * 1000)
            self._breakers[self._breaker_key(provider, args.callType)].consecutive_failures = 0
            logger.info(
                "[BrainLlmClient] call ok callType=%s model=%s latencyMs=%s in=%s out=%s",
                args.callType, model_id, latency_ms, result.usage.inputTokens, result.usage.outputTokens,
            )
            if not private and result.sent_request is not None:
                logged_request = redact_local_image_payloads(result.sent_request)
            if not private and args.trace:
                self.llm_call_log.record(
                    LlmCallLogInput(
                        sessionId=args.sessionId, callType=args.callType, provider=provider, model=model_id,
                        promptId=args.promptId, request=logged_request, rawResponse=result.raw_response,
                        usage=result.usage.as_dict(), latencyMs=latency_ms, queueMs=queue_ms, isError=False,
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
                self._record_failure(self._breaker_key(provider, args.callType))
            if private:
                raise RuntimeError("The local resume model could not complete the request.") from None
            logger.error("[BrainLlmClient] call failed callType=%s model=%s: %s", args.callType, model_id, err)
            if not args.trace:
                raise
            self.llm_call_log.record(
                LlmCallLogInput(
                    sessionId=args.sessionId, callType=args.callType, provider=provider, model=model_id,
                    promptId=args.promptId, request=logged_request, rawResponse=None, usage=None,
                    latencyMs=latency_ms, queueMs=queue_ms, isError=True, err=err,
                )
            )
            raise

    def _call_with_retry(
        self, request: dict, provider: str, timeout_ms: int, retries: int, call_type: str = "",
        deadline: float | None = None,
    ) -> _ProviderResult:
        """`deadline` (time.monotonic) is the end of the call's time budget: an
        attempt never runs past it, and no retry or back-off starts without
        enough left. None = every attempt gets the full `timeout_ms`."""
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            attempt_timeout_ms = timeout_ms
            if deadline is not None:
                remaining_ms = int((deadline - time.monotonic()) * 1000)
                attempt_timeout_ms = max(MIN_ATTEMPT_MS, min(timeout_ms, remaining_ms))
            try:
                if provider == "anthropic":
                    return self._invoke_anthropic(request, attempt_timeout_ms)
                if provider == "openai":
                    return self._invoke_openai_responses(request, attempt_timeout_ms)
                return self._invoke_local(request, attempt_timeout_ms, call_type)
            except Exception as err:  # noqa: BLE001
                last_err = err
                status = self._extract_status(err)
                retriable = status >= 500 or status == 429 or status == 0
                if not retriable or attempt == retries:
                    raise
                delay_s = (200 * (2**attempt) + random.random() * 100) / 1000
                if deadline is not None and deadline - time.monotonic() < delay_s + MIN_RETRY_BUDGET_S:
                    logger.warning(
                        "[BrainLlmClient] callType=%s: not enough of the time budget left to retry; giving up", call_type,
                    )
                    raise
                time.sleep(delay_s)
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
                "messages": [{"role": "user", "content": to_anthropic_user_content(args.user)}],
                **({"temperature": args.temperature} if args.temperature is not None else {}),
            }
        if provider == "openai":
            body: dict[str, Any] = {
                "model": model_id,
                "instructions": system,
                "input": to_open_ai_input(args.user),
                "max_output_tokens": args.maxTokens + (REASONING_OUTPUT_HEADROOM_TOKENS if _is_reasoning_model(model_id) else 0),
                "store": False,
            }
            if _is_reasoning_model(model_id):
                body["reasoning"] = {"effort": args.reasoningEffort or "low"}
            elif args.temperature is not None:
                body["temperature"] = args.temperature
            if args.jsonObject:
                body["text"] = {"format": {"type": "json_object"}}
                # The Responses API 400s on json_object unless the word "json"
                # appears in the INPUT messages — `instructions` (the system
                # prompt) does not count. Add the hint to the user turn when it
                # isn't already there.
                hint = "Respond with a JSON object."
                if isinstance(body["input"], str):
                    if not _JSON_WORD_RE.search(body["input"]):
                        body["input"] = f"{body['input']}\n\n{hint}"
                elif not _JSON_WORD_RE.search(js_stringify(args.user) or ""):
                    body["input"][0]["content"].append({"type": "input_text", "text": hint})
            return body

        cfg = self._llm()
        expect_json = args.expectJson
        if expect_json is None:
            expect_json = True if args.jsonObject else args.callType not in TEXT_CALL_TYPES
        body = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": to_chat_completions_user_content(args.user)},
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
        client = self._http
        if headers.get("X-Buddy-Resume-Private") == "true":
            client = self._resume_http
            headers = {key: value for key, value in headers.items() if key != "X-Buddy-Resume-Private"}
        try:
            resp = client.post(url, headers=headers, json=body, timeout=timeout_ms / 1000)
        except httpx.HTTPError as err:
            raise _HttpStatusError(0, f"{type(err).__name__}: {err}") from err
        if resp.status_code >= 400:
            raise _HttpStatusError(resp.status_code, resp.text)
        return resp.json()

    def _base_url_for(self, call_type: str) -> str:
        """C1: fast-tier (live) calls go to BUDDY_LLM_FAST_BASE_URL when it is set,
        so background scoring can never evict the live prompt cache (lever L1)."""
        cfg = self._llm()
        fast_url = (cfg.fast_base_url or "").strip()
        if fast_url and call_type in FAST_TIER_CALL_TYPES:
            return fast_url
        return cfg.base_url

    def _probe(self, base_url: str) -> tuple[bool, str]:
        """Probe each server once: Ollama's OpenAI-compatible /v1 endpoint ignores
        `num_ctx` and silently truncates prompts to its default window (4096
        tokens), which cuts the head of every Buddy system prompt. When the server
        is Ollama we use its native /api/chat, which honours `options.num_ctx`.
        Returns (is Ollama, server root). A server that cannot be reached is not
        cached, so it is probed again once it is up."""
        if self._llm().runtime == "amd_dual_gpu":
            return False, self._llm().amd_gateway_url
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

    def _ollama_supports_vision(self, model: str, root: str) -> bool | None:
        """Whether Ollama lists the `vision` capability for `model` (`/api/show`,
        cached per server + model). None when the server does not report
        capabilities (older Ollama) or the probe failed — the call then goes
        ahead and the server's own answer stands."""
        key = f"{root}|{model}"
        if key not in self._ollama_vision:
            supported: bool | None = None
            try:
                resp = self._http.post(root + "/api/show", json={"model": model}, timeout=5)
                capabilities = resp.json().get("capabilities") if resp.status_code == 200 else None
                if isinstance(capabilities, list):
                    supported = "vision" in capabilities
            except Exception:  # noqa: BLE001
                supported = None
            if supported is None:
                return None  # not cached: a model pulled later is probed again
            self._ollama_vision[key] = supported
        return self._ollama_vision[key]

    def _invoke_ollama_native(self, request: dict, timeout_ms: int, call_type: str = "", root: str | None = None) -> _ProviderResult:
        cfg = self._llm()
        if root is None:
            root = self._probe(self._base_url_for(call_type))[1]
        messages = chat_messages_to_ollama(request["messages"])
        if any(isinstance(m, dict) and m.get("images") for m in messages):
            # A text-only model silently ignores `images` and answers anyway —
            # a verdict about a frame it never saw. Refuse instead (400: not
            # retried, no circuit-breaker hit); the Tier 4 pipeline records it
            # as that frame's error.
            if self._ollama_supports_vision(request["model"], root) is False:
                raise _HttpStatusError(
                    400,
                    f"model {request['model']} has no vision capability; set a vision model on the prompt row "
                    "or BUDDY_LLM_VISION_MODEL",
                )
        model_id = request["model"]
        base_ctx = self._num_ctx_for(call_type)
        prompt_tokens = estimate_prompt_tokens(messages)
        num_ctx = fit_num_ctx(base_ctx, cfg.num_ctx_max, prompt_tokens, request["max_tokens"])
        if num_ctx != base_ctx:
            logger.warning(
                "[BrainLlmClient] prompt is ~%s tokens and would not fit the %s-token window; using num_ctx=%s "
                "for this call (callType=%s model=%s). The model reloads when the window changes.",
                prompt_tokens, base_ctx, num_ctx, call_type, model_id,
            )
        think = call_type in cfg.think_call_types and model_id not in self._no_think_models
        options: dict[str, Any] = {
            "num_ctx": num_ctx,
            # Thinking tokens count against num_predict; leave room for them.
            "num_predict": request["max_tokens"] + (REASONING_OUTPUT_HEADROOM_TOKENS if think else 0),
            "temperature": request["temperature"],
        }
        if cfg.repeatable:  # same input -> same output (see LlmConfig.repeatable)
            options.update({"temperature": 0.0, "seed": cfg.seed})
        body: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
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
        if call_type.startswith("resume_"):
            headers["X-Buddy-Resume-Private"] = "true"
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
                "truncated. Raise BUDDY_LLM_NUM_CTX_MAX.",
                num_ctx, call_type,
            )
        return _ProviderResult(text=text, usage=usage, raw_response=data)

    def _invoke_local(self, request: dict, timeout_ms: int, call_type: str = "") -> _ProviderResult:
        cfg = self._llm()
        base_url = self._base_url_for(call_type)
        is_ollama, root = self._probe(base_url)
        if is_ollama:
            return self._invoke_ollama_native(request, timeout_ms, call_type, root)
        headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}
        if call_type.startswith("resume_"):
            headers["X-Buddy-Resume-Private"] = "true"
        if cfg.repeatable:
            # Local addition: greedy decoding with a fixed seed, so the same
            # interview gets the same judgement, plan and score every time.
            request = {**request, "temperature": 0.0, "seed": cfg.seed}
        if cfg.runtime == "amd_dual_gpu":
            headers.update({
                "X-DGPU-Connection-Type": "interview",
                "X-DGPU-Task-Label": call_type,
                "X-DGPU-Capture-Content": "false",
                "X-DGPU-No-History": "true",
            })
            if cfg.amd_suppress_thinking and call_type not in cfg.think_call_types:
                # The gateway's coding-agent mode runs the model's native
                # reasoning unless the request opts out; it honours an explicit
                # `reasoning_effort: "none"` / `enable_thinking: false`
                # (dual_gpu_setup/reasoning.py::coding_request). Both are sent:
                # which one a model's chat template reads differs by family.
                request = {
                    **request,
                    "reasoning_effort": "none",
                    "chat_template_kwargs": {**(request.get("chat_template_kwargs") or {}), "enable_thinking": False},
                }
        data = self._post(
            base_url.rstrip("/") + "/chat/completions",
            headers,
            request,
            timeout_ms,
        )
        choice = (data.get("choices") or [{}])[0]
        text = ((choice.get("message") or {}).get("content") or "").strip()
        text = _strip_think_blocks(text)
        u = data.get("usage") or {}
        usage = TokenUsage(inputTokens=u.get("prompt_tokens") or 0, outputTokens=u.get("completion_tokens") or 0)
        return _ProviderResult(text=text, usage=usage, raw_response=data, sent_request=request)

    def _invoke_anthropic(self, request: dict, timeout_ms: int) -> _ProviderResult:
        key = self._llm().anthropic_api_key
        if not key:
            raise _HttpStatusError(401, "BUDDY_ANTHROPIC_API_KEY not set")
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
            raise _HttpStatusError(401, "OPENAI_BUDDY_API_KEY not set")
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

    def _breaker_key(self, provider: str, call_type: str) -> str:
        if provider == "local" and call_type.startswith("resume_"):
            return "local:resume"
        if provider == "local" and self._llm().runtime == "amd_dual_gpu":
            return "local:live" if call_type in FAST_TIER_CALL_TYPES else "local:background"
        return provider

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
