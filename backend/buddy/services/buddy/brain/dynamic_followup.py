"""Port of brain/DynamicFollowup.ts — Brain Dynamic Follow-up. Mirrors
`_dynamic_followup` from ai_interviewer_brain/prompt_plan_generator.py:399-435.

Slow-path question generator: invoked when the candidate's last answer
doesn't fit any planned branch on the current stage, or when the planned
branch question contains unresolved {{placeholders}}.

Output is plain text (a single question), NOT JSON.

Model: the `dynamic_followup` prompt row's model (hosted: claude-haiku-4-5),
max_tokens=1024.

Failure mode: raises. BrainLlmClient has already retried the configured
model and failed over to the other provider's paired model, so a failure
here means neither provider could generate the question — the turn fails
and the candidate gets the generic "technical issue" message rather than
a canned static follow-up.
"""
from __future__ import annotations

import logging
from typing import Optional, TypedDict

from buddy.container import Container
from buddy.services.buddy.brain._js_compat import UNDEFINED, js_regex, js_trim
from buddy.services.buddy.brain.brain_errors import BrainAttemptFailure, BrainUnavailableError
from buddy.services.buddy.brain.brain_fallback_policy import infer_provider
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.prompts.seed.dynamic_followup_prompt import dynamic_followup_user_message

logger = logging.getLogger("buddy.dynamic_followup")

# `/^["']|["']$/g` — strip ONE leading and ONE trailing quote char.
_EDGE_QUOTES = js_regex(r"^[\"']|[\"']$", "g")


class DynamicFollowupArgs(TypedDict, total=False):
    sessionId: str
    # Recent conversation context (last 4 turns, formatted).
    conversationTail: str
    # M4 evaluator classification (camelCase wire value).
    classification: str
    # Brief description of the claim being probed (JSON-stringified).
    claimJson: str
    # M4 evaluator's response-anchored followupHint for this turn, if any.
    # Surfaced to the model as a soft steer toward the aspect the evaluator
    # wants probed next (ownership, metric basis, tool detail, timeline, …).
    # Optional — None renders no hint line (legacy behaviour).
    followupHint: Optional[str]
    # Session's track challenge — PromptStore resolves it to the challenge and
    # loads the active + latest dynamic_followup prompt (+ its model) for it,
    # with a global fallback. None → global prompts.
    trackChallengeId: Optional[int]
    # Deep-mode (pv2.0) — ordered list of classifications already seen in
    # this stage. Surfaced so it opens a NEW angle at depth 3+.
    # Optional; pv1.x callers pass nothing.
    classificationChain: Optional[list[str]]
    # Deep-mode (pv2.2 BC-032) — every previous question text in this stage.
    # The model dedupes by content, not just by classification.
    stageQuestionsSoFar: Optional[list[str]]


class DynamicFollowupOutput(TypedDict):
    question: str
    inputTokens: int
    outputTokens: int
    latencyMs: int


class DynamicFollowup:
    def __init__(self, brain: BrainLlmClient | None = None, prompt_store: PromptStore | None = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def generate(self, args: DynamicFollowupArgs) -> DynamicFollowupOutput:
        session_id = args.get("sessionId")
        try:
            cfg = self.prompt_store.get_system_prompt_with_model("dynamic_followup", args.get("trackChallengeId"))
            system_prompt = cfg.content
            # `cfg.modelName ?? undefined` → `model: modelOverride ?? null`
            model_override = cfg.modelName
            prompt_id = cfg.promptId
        except Exception as err:
            logger.error(
                "[brain/DynamicFollowup] system prompt load failed; follow-up cannot be generated %s",
                {"sessionId": session_id},
                exc_info=err,
            )
            raise

        user_message = dynamic_followup_user_message(
            {
                "conversationTail": args.get("conversationTail", UNDEFINED),
                "classification": args.get("classification", UNDEFINED),
                "claimJson": args.get("claimJson", UNDEFINED),
                "followupHint": args.get("followupHint"),
                "classificationChain": args.get("classificationChain"),
                "stageQuestionsSoFar": args.get("stageQuestionsSoFar"),
            }
        )

        try:
            result = self.brain.call(
                BrainCallArgs(
                    model=model_override,
                    system=system_prompt,
                    user=user_message,
                    maxTokens=1024,
                    sessionId=session_id,
                    callType="dynamic_followup",
                    promptId=prompt_id,
                )
            )
            cleaned = _EDGE_QUOTES.sub("", js_trim(result.text))
            if len(cleaned) == 0:
                # The provider answered but produced nothing usable — same outcome
                # for the candidate as an outage, so surface it the same way.
                raise BrainUnavailableError(
                    "dynamic_followup",
                    [
                        BrainAttemptFailure(
                            model=result.model,
                            provider=infer_provider(result.model),
                            status=0,
                            errorName="EmptyOutput",
                            message="model returned an empty follow-up question",
                        )
                    ],
                )
            return {
                "question": cleaned,
                "inputTokens": result.usage.inputTokens,
                "outputTokens": result.usage.outputTokens,
                "latencyMs": result.latencyMs,
            }
        except Exception as err:
            logger.error(
                "[brain/DynamicFollowup] follow-up unavailable on the configured model and its fallback; "
                "turn cannot continue %s",
                {"sessionId": session_id},
                exc_info=err,
            )
            raise
