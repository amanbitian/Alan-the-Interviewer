"""Port of brain/prompts/seed/m4Evaluator.prompt.ts — M4 per-turn answer
evaluator user-message helper.

The system prompt itself lives in `alan_brain_prompts` (seeded separately, not
from this module) and is fetched at runtime via PromptStore. Only the per-call
user-message formatter lives here.
"""
from __future__ import annotations

from typing import Any

from buddy.services.buddy.brain._js_compat import js_str


def m4_user_message(compact_context: Any, question: Any, answer: Any) -> str:
    """User message template — interpolated at call site."""
    return (
        f"{js_str(compact_context)}\n\nQuestion asked: {js_str(question)}"
        f"\n\nCandidate's answer: {js_str(answer)}\n\nEvaluate."
    )
