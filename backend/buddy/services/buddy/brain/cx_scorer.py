"""Port of server/services/alan/brain/CxScorer.ts.

Brain Candidate Experience Scorer.

Mirrors `_score_experience` from ai_interviewer_brain/scorer.py:540-580
(SCORER_PROMPT_VERSION SC-1.5). Scores Buddy's interviewer behaviour —
not the candidate — across 5 CX dimensions. Separate pass to avoid
contamination with content scoring.

Output is plumbed into BuddyFinalReport.candidate_experience by the
post-session pipeline; it does NOT feed into routing.

Hosted model: claude-sonnet-4-6, max_tokens=900 (locally: whatever model the
`cx_scorer` prompt row names, else the BrainLlmClient default).
"""
from __future__ import annotations

import logging
from typing import Any, Optional, TypedDict

from buddy.container import Container
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.scoring.m5_aggregator import js_slice
from buddy.services.buddy.brain.types._zod import safe_parse
from buddy.services.buddy.brain.types.score import CandidateExperienceSchema

logger = logging.getLogger("buddy.cx_scorer")


class CxScorerArgs(TypedDict):
    sessionId: str
    #: Full transcript (interviewer + candidate turns).
    transcript: str
    #: Session's track challenge — PromptStore resolves it to the challenge and
    #: loads the active + latest cx_scorer prompt (+ its model) for it, with a
    #: global fallback. None → global prompts.
    trackChallengeId: Optional[int]


class CxScorerOutput(TypedDict):
    cx: dict[str, Any]
    inputTokens: int
    outputTokens: int
    latencyMs: int
    repaired: bool


def _issues(err: Any) -> list[Any]:
    errors = getattr(err, "errors", None)
    if callable(errors):
        try:
            return list(errors())
        except Exception:  # noqa: BLE001
            pass
    return [str(err)]


class CxScorer:
    def __init__(self, brain: Optional[BrainLlmClient] = None, prompt_store: Optional[PromptStore] = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def score(self, args: dict[str, Any]) -> CxScorerOutput:
        from buddy.services.buddy.brain.json_repair import (
            coerce_confidence_deep,
            normalise_enum_values_deep,
            parse_or_repair_plan_json,
            snake_to_camel_deep,
        )

        resolved = self.prompt_store.get_system_prompt_with_model("cx_scorer", args.get("trackChallengeId"))
        system_prompt = resolved.content
        model_name = resolved.modelName
        prompt_id = resolved.promptId

        user_message = f"Evaluate the candidate experience in this interview transcript:\n\n{args['transcript']}"

        result = self.brain.call(
            BrainCallArgs(
                model=model_name,
                system=system_prompt,
                user=user_message,
                maxTokens=900,
                sessionId=args.get("sessionId"),
                callType="cx_scorer",
                promptId=prompt_id,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            raise RuntimeError(f"[brain/CxScorer] returned unparseable JSON for session {args.get('sessionId')}")

        normalised = coerce_confidence_deep(normalise_enum_values_deep(snake_to_camel_deep(parsed["value"])))
        validated = safe_parse(CandidateExperienceSchema, normalised)
        if not validated["success"]:
            logger.error(
                "[brain/CxScorer] CX JSON does not match CandidateExperience schema %s",
                {
                    "err": "CX schema validation failed",
                    "sessionId": args.get("sessionId"),
                    "issues": _issues(validated["error"]),
                    "rawText": js_slice(result.text, 0, 2048),
                },
            )
            raise RuntimeError(f"[brain/CxScorer] schema validation failed for session {args.get('sessionId')}")

        return {
            "cx": validated["data"],
            "inputTokens": result.usage.inputTokens,
            "outputTokens": result.usage.outputTokens,
            "latencyMs": result.latencyMs,
            "repaired": bool(parsed["repaired"]),
        }


__all__ = ["CxScorerArgs", "CxScorerOutput", "CxScorer"]
