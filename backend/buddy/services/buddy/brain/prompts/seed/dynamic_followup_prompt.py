"""Port of brain/prompts/seed/dynamicFollowup.prompt.ts — Dynamic Follow-up
user-message helper.

Used in two situations:
  1. Legacy / pv1.x — when the candidate's answer doesn't fit any planned
     branch on the current stage.
  2. pv2.0 deep mode — depth 3+ in the deep-probe stage always falls
     through to dynamic Haiku because the M1 plan only authors level-1
     and level-2 branches.

The system prompt itself lives in `alan_brain_prompts` (loaded via
PromptStore at runtime). Only the per-call user-message formatter lives here.

BC-032: in deep mode the caller passes `classificationChain` and
`stageQuestionsSoFar` so Haiku can deduplicate by content, not just by
classification. Both are optional — when absent we render the legacy
v1 user message shape.

VE-4828: the trailing "Rules" block was added on top of BC-032 based on
pilot feedback (May 12). When the AI didn't understand a candidate reply it
would bundle a clarification with a brand-new probe in the same turn ("did
you mean dancer? Also tell me about…"). The rules enforce one-turn-at-a-time:
clarify first, then move on.
"""
from __future__ import annotations

from typing import Optional, TypedDict

from buddy.services.buddy.brain._js_compat import UNDEFINED, js_str, js_trim, js_truthy


class DynamicFollowupUserMessageArgs(TypedDict, total=False):
    conversationTail: str
    classification: str
    claimJson: str
    # M4 evaluator's response-anchored hint for what to probe next, if any.
    followupHint: Optional[str]
    # Deep-mode only: ordered list of classifications already seen in this stage.
    classificationChain: Optional[list[str]]
    # Deep-mode only: every previous question text in this stage.
    stageQuestionsSoFar: Optional[list[str]]


def dynamic_followup_user_message(args: DynamicFollowupUserMessageArgs) -> str:
    sections: list[str] = []
    sections.append(f"Context (last 4 turns):\n{js_str(args.get('conversationTail', UNDEFINED))}")

    classification_chain = args.get("classificationChain")
    if js_truthy(classification_chain) and len(classification_chain) > 1:  # type: ignore[arg-type]
        chain = " → ".join("" if c is None else js_str(c) for c in classification_chain)  # type: ignore[union-attr]
        sections.append(
            f"\nClassification chain in this stage so far: {chain}\n"
            "The chain above shows what we have already probed in this stage — "
            "your follow-up MUST open a new angle, not re-ask anything covered."
        )

    stage_questions = args.get("stageQuestionsSoFar")
    if js_truthy(stage_questions) and len(stage_questions) > 0:  # type: ignore[arg-type]
        joined = "\n".join(f'  {i + 1}. "{js_trim(q)}"' for i, q in enumerate(stage_questions))  # type: ignore[arg-type]
        sections.append(
            "\n[BC-032] Previous questions ALREADY asked in this stage (do NOT repeat or rephrase any of these):\n"
            f"{joined}\n"
            "Your new follow-up must open an authenticity angle that none of the above have covered."
        )

    sections.append(f"\nThe candidate's most recent answer was classified as: {js_str(args.get('classification', UNDEFINED))}")
    sections.append(f"Claim being probed: {js_str(args.get('claimJson', UNDEFINED))}")
    followup_hint = args.get("followupHint")
    hint = js_trim(followup_hint if followup_hint is not None else "")
    if hint:
        sections.append(f"Hint from evaluator: {hint}")
    sections.append(
        """
Generate ONE focused follow-up question.

Rules:
- If the candidate's previous answer was unclear, off-topic, or appears to
  show they misheard the question (for example, replied with a wrong word
  like "dancer" instead of "answer"), ask a single clarification of THAT
  prior answer. Do NOT bundle the clarification with a new probe in the
  same turn. The next turn can move on once the clarification is resolved.
- If the answer was clear but generic or shallow, ask one targeted probe to
  get specifics.
- Never combine a clarification and a new topic in the same message.
- Keep the question short and conversational."""
    )
    return "\n".join(sections)
