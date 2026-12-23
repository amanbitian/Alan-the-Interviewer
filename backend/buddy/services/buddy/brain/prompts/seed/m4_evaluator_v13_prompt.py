"""Port of brain/prompts/seed/m4EvaluatorV13.prompt.ts — M4 v13 — ack +
classification evaluator, user-message contract.

The system prompt itself (`prompts/m4_v13.txt` on the brain repo's
`m4-v13-ack-integration` branch) is the current active version of the
`m4_evaluator_fast` row in `alan_brain_prompts`, per challenge, loaded at
runtime by PromptStore like every other brain prompt — the key did not
change, only the prompt text. Only the per-call user-message formatter
lives here.

The user message is the JSON payload the brain team's reference
`build_llm_payload` sends (minus its private `_pyDecisions`), key for key —
the prompt was validated against exactly this shape (32/32 scenario sim), so
it is sent as JSON rather than re-rendered as labelled lines. One reference
key is deliberately absent: `consecutiveLowContentForTarget`, which the brain
team confirmed (2026-10-05) is an M4 v9 vestige the v13 prompt never reads.
"""
from __future__ import annotations

from typing import Literal, Optional, TypedDict

from buddy.services.buddy.brain._js_compat import js_stringify


class M4V13ConversationTurn(TypedDict):
    role: Literal["Buddy", "Candidate"]
    text: str


class M4V13Payload(TypedDict):
    """INPUT contract of the M4 v13 prompt (field names are the wire names).
    Key ORDER matters — it is the order the prompt was validated against."""

    currentQuestion: str
    currentAnswer: str
    targetClaim: str
    evidenceObjective: str
    minimumSufficientEvidence: str
    activeStageId: str
    depthRemaining: int
    # Next stage's primary question; '' when none remains.
    nextPrimaryQuestion: str

    # ── the four orchestrator-decided constraints ──
    preferredAckShape: str  # M4V13AckShape
    availableConnectors: list[str]
    preferredShortNodPhrase: Optional[str]
    preferredOpeningVariant: Optional[str]

    # ── runtime counters (prior turns only) ──
    consecutiveMetaCount: int
    consecutiveProtectedTopicCount: int
    # Last few prior turns for cross-turn checks (may be empty).
    conversationTail: list[M4V13ConversationTurn]


def m4_v13_user_message(payload: M4V13Payload, *, compact: bool = False) -> str:
    # JSON.stringify(payload, null, 2): 2-space indent, `"key": value`,
    # non-ASCII kept as-is (em dashes in connectors), integral floats as ints,
    # undefined members dropped.
    return js_stringify(payload, 0 if compact else 2)  # type: ignore[return-value]
