"""Thin LLM helper for the tech prompts.

Every tech prompt returns ONE JSON object. This helper resolves the active
prompt (+ its model) from the prompt store, sends the call through
BrainLlmClient (so tracing, timeouts, circuit breaking and the live/background
priority gate all apply), constrains the output with a JSON schema when the
server supports it, and repairs/parses the reply.

It never raises: on any failure it returns `None` and the caller uses its
deterministic fallback. The interview must never stop because a model hiccuped.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Optional

from buddy.container import Container

logger = logging.getLogger("buddy.tech.llm")


@dataclass
class TechLlmResult:
    data: dict[str, Any]
    model: str
    latency_ms: int


def _parse(text: str) -> Optional[dict[str, Any]]:
    from buddy.services.buddy.brain.json_repair import _try_parse, extract_json, repair_truncated_json

    raw = extract_json(text or "")
    parsed = _try_parse(raw)
    if parsed is None:
        parsed = repair_truncated_json(raw)
    return parsed if isinstance(parsed, dict) else None


def system_prompt(prompt_key: str, track_challenge_id: Optional[int]) -> Optional[tuple[str, Optional[str], str]]:
    from buddy.services.buddy.brain.prompt_store import PromptStore

    try:
        cfg = Container.get(PromptStore).try_get_system_prompt_with_model(prompt_key, track_challenge_id)
    except Exception:  # noqa: BLE001
        return None
    if cfg is None:
        return None
    return cfg.content, cfg.modelName, cfg.promptId


_SCOPE_CACHE: dict[str, Optional[int]] = {}


def session_scope(session_id: Optional[str]) -> Optional[int]:
    """The session's track challenge (prompt scope). Local fix: several coding-track
    callers passed None, so challenge-specific prompts were never used; looking
    it up here covers every caller. Cached: a session's challenge never changes."""
    if not session_id:
        return None
    if session_id not in _SCOPE_CACHE:
        try:
            from buddy.db import db_session
            from buddy.models.buddy import BuddyInterviewSession

            with db_session() as s:
                row = s.get(BuddyInterviewSession, session_id)
                _SCOPE_CACHE[session_id] = row.track_challenge_id if row is not None else None
        except Exception:  # noqa: BLE001 - fall back to the global prompt
            return None
    return _SCOPE_CACHE[session_id]


def call_json(
    *,
    prompt_key: str,
    call_type: str,
    payload: dict[str, Any],
    session_id: Optional[str],
    track_challenge_id: Optional[int],
    max_tokens: int,
    schema: Optional[dict[str, Any]] = None,
    temperature: float = 0.2,
    prefix: Optional[str] = None,
    budget_s: Optional[float] = None,
) -> Optional[TechLlmResult]:
    """`prefix` is placed before the JSON payload in the user message. Put the
    content that is stable across a section there (problem, rubric) so the
    server's prefix cache reuses it turn after turn (lever L14)."""
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient

    if track_challenge_id is None:
        track_challenge_id = session_scope(session_id)
    resolved = system_prompt(prompt_key, track_challenge_id)
    if resolved is None:
        logger.info("[TechLlm] no active prompt for %s; using the deterministic fallback", prompt_key)
        return None
    system, model, prompt_id = resolved
    user = (prefix + "\n\n" if prefix else "") + "INPUT:\n" + json.dumps(payload, ensure_ascii=False, default=str)
    kwargs: dict[str, Any] = dict(
        model=model,
        system=system,
        user=user,
        maxTokens=max_tokens,
        sessionId=session_id,
        callType=call_type,
        temperature=temperature,
        promptId=prompt_id,
        expectJson=True,
    )
    fields = {f.name for f in dataclasses.fields(BrainCallArgs)}
    if schema is not None and "jsonSchema" in fields:
        kwargs["jsonSchema"] = schema
    if budget_s and "budgetS" in fields:
        kwargs["budgetS"] = budget_s
    try:
        result = Container.get(BrainLlmClient).call(BrainCallArgs(**kwargs))
    except Exception as err:  # noqa: BLE001
        logger.warning("[TechLlm] %s failed: %s", call_type, err)
        return None
    data = _parse(result.text)
    if data is None:
        logger.warning("[TechLlm] %s returned unparseable output (%s chars)", call_type, len(result.text or ""))
        return None
    return TechLlmResult(data=data, model=result.model, latency_ms=result.latencyMs)


def warm_up(prompt_key: str, call_type: str, track_challenge_id: Optional[int], prefix: str = "",
            session_id: Optional[str] = None) -> None:
    """Prime the live server's prompt cache with the system prompt (+ stable
    prefix) so the first live turn doesn't pay a cold prefill."""
    from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

    if track_challenge_id is None:
        track_challenge_id = session_scope(session_id)
    resolved = system_prompt(prompt_key, track_challenge_id)
    if resolved is None:
        return
    client = Container.get(BrainLlmClient)
    if not hasattr(client, "warm_up"):
        return
    try:
        client.warm_up(call_type, resolved[0] + ("\n\n" + prefix if prefix else ""), resolved[1])
    except Exception as err:  # noqa: BLE001 - a warm-up is optional
        logger.debug("[TechLlm] warm-up skipped for %s: %r", call_type, err)


_WS = re.compile(r"\s+")


def clean_text(value: Any, max_words: int = 60) -> str:
    text = _WS.sub(" ", str(value or "")).strip().strip('"')
    text = re.sub(r"```.*?```", "", text, flags=re.S).strip()
    words = text.split()
    if len(words) > max_words:
        cut = " ".join(words[:max_words])
        end = max(cut.rfind("."), cut.rfind("?"), cut.rfind("!"))
        text = cut[: end + 1] if end > len(cut) // 2 else cut + "…"
    return text
