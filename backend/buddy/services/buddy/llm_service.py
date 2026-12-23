"""Port of LlmService.ts — the legacy JSON-schema completion path (used by
ScoringService). Routed through BrainLlmClient so it hits the local model and
gets the same retries / tracing."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from buddy.container import Container
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient


@dataclass
class LlmCallMeta:
    sessionId: str | None = None
    callType: str | None = None


@dataclass
class LlmCompletion:
    data: Any
    latencyMs: int
    tokens: int


def _schema_hint(schema: dict) -> str:
    return (
        "\n\nRespond with a single JSON object (no prose, no code fences) that conforms to this JSON Schema "
        f"named '{schema.get('name')}':\n{json.dumps(schema.get('schema'), indent=2)}"
    )


class LlmService:
    def _complete(self, system_prompt: str, user_prompt: str, schema: dict, max_tokens: int,
                  temperature: float, meta: LlmCallMeta | None, call_type: str) -> LlmCompletion:
        from buddy.services.buddy.brain.json_repair import extract_json

        result = Container.get(BrainLlmClient).call(
            BrainCallArgs(
                model=None,
                system=system_prompt + _schema_hint(schema),
                user=user_prompt,
                maxTokens=max_tokens,
                sessionId=(meta.sessionId if meta else None),
                callType=(meta.callType if meta and meta.callType else call_type),
                temperature=temperature,
                expectJson=True,
            )
        )
        raw = extract_json(result.text) if result.text else "{}"
        data = json.loads(raw) if isinstance(raw, str) else raw
        return LlmCompletion(
            data=data,
            latencyMs=result.latencyMs,
            tokens=result.usage.inputTokens + result.usage.outputTokens,
        )

    def realtime_completion(self, system_prompt: str, user_prompt: str, schema: dict,
                            meta: LlmCallMeta | None = None) -> LlmCompletion:
        return self._complete(system_prompt, user_prompt, schema, 512, 0, meta, "classification")

    def batch_completion(self, system_prompt: str, user_prompt: str, schema: dict, temperature: float | None = None,
                         max_tokens: int | None = None, meta: LlmCallMeta | None = None) -> LlmCompletion:
        return self._complete(system_prompt, user_prompt, schema, max_tokens or 4096,
                              0.2 if temperature is None else temperature, meta, "m5_scorer")
