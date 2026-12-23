"""Python twins of driver.ts's FakeBrain / FakePromptStore (same canned usage,
latency, model fallback and prompt-config shape)."""
from __future__ import annotations

from typing import Any

from buddy.services.buddy.brain.brain_llm_client import BrainCallResult, TokenUsage
from buddy.services.buddy.brain.prompt_store import SystemPromptConfig


class FakeBrain:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.queue: dict[str, list[str]] = {}

    def call(self, a: Any) -> BrainCallResult:
        self.calls.append(
            {
                "callType": a.callType,
                "model": a.model,
                "system": a.system,
                "user": a.user,
                "maxTokens": a.maxTokens,
                "reasoningEffort": a.reasoningEffort,
                "temperature": a.temperature,
                "promptId": a.promptId,
            }
        )
        q = self.queue.get(a.callType)
        if not q:
            raise RuntimeError(f"no canned output for {a.callType}")
        text = q.pop(0)
        return BrainCallResult(
            text=text,
            usage=TokenUsage(inputTokens=11, outputTokens=7, cacheCreationInputTokens=0, cacheReadInputTokens=3),
            latencyMs=42,
            model=a.model if a.model is not None else "default-model",
        )


class FakePromptStore:
    def __init__(self, models: dict | None = None) -> None:
        self.loads: list[dict] = []
        self.models = models or {}

    def get_system_prompt_with_model(self, key: str, track_challenge_id: Any) -> SystemPromptConfig:
        self.loads.append({"key": key, "trackChallengeId": track_challenge_id})
        return SystemPromptConfig(
            content=f"SYSTEM PROMPT FOR {key}",
            modelName=self.models.get(key),
            promptId=f"pid-{key}",
            version="1",
        )
