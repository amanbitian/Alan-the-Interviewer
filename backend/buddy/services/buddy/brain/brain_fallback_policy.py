"""Port of brain/BrainFallbackPolicy.ts, extended with a `local` provider.

Any model id that is not recognisably Claude or a hosted OpenAI model is
treated as a local model served by the OpenAI-compatible endpoint in
`BUDDY_LLM_BASE_URL` (Ollama, LM Studio, llama.cpp...). Local models have no
cross-provider fallback.
"""
from __future__ import annotations

import re
from typing import Literal

BrainProvider = Literal["anthropic", "openai", "local"]

BRAIN_FALLBACK_MODEL_PAIRS: tuple[tuple[str, str], ...] = (
    ("gpt-5.4", "claude-sonnet-4-6"),
    ("gpt-5.4-mini", "claude-haiku-4-5-20251001"),
)

OPENAI_DEFAULT_FALLBACK = "claude-sonnet-4-6"
OPENAI_SMALL_FALLBACK = "claude-haiku-4-5-20251001"
ANTHROPIC_DEFAULT_FALLBACK = "gpt-5.4"
ANTHROPIC_SMALL_FALLBACK = "gpt-5.4-mini"

_HOSTED_OPENAI = re.compile(r"^(gpt-|o1|o3|o4|chatgpt-)")


def infer_provider(model_id: str) -> BrainProvider:
    m = (model_id or "").lower()
    if m.startswith("claude") or "anthropic" in m:
        return "anthropic"
    if _HOSTED_OPENAI.match(m) and ":" not in m:
        # `gpt-oss:20b` etc. are Ollama tags (contain ':'), so they stay local.
        return "openai"
    return "local"


def _is_small_model(model_id: str) -> bool:
    m = model_id.lower()
    return "mini" in m or "nano" in m or "haiku" in m


def resolve_fallback_model(model_id: str) -> str | None:
    model = (model_id or "").strip()
    if not model:
        return None
    provider = infer_provider(model)
    if provider == "local":
        return None
    lower = model.lower()
    for openai, anthropic in BRAIN_FALLBACK_MODEL_PAIRS:
        if lower == openai.lower():
            return anthropic
        if lower == anthropic.lower():
            return openai
    if provider == "openai":
        candidate = OPENAI_SMALL_FALLBACK if _is_small_model(model) else OPENAI_DEFAULT_FALLBACK
    else:
        candidate = ANTHROPIC_SMALL_FALLBACK if _is_small_model(model) else ANTHROPIC_DEFAULT_FALLBACK
    if infer_provider(candidate) == provider or candidate == model:
        return None
    return candidate
