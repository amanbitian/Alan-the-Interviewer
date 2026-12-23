"""Port of brain/BrainErrors.ts."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass
class BrainAttemptFailure:
    model: str
    provider: str
    status: int
    errorName: str
    message: str


class BrainUnavailableError(Exception):
    """Every model tried for one brain call failed (configured + fallback)."""

    def __init__(self, call_type: str, attempts: list[BrainAttemptFailure], root_cause: BaseException | None = None):
        self.call_type = call_type
        self.attempts = attempts
        self.root_cause = root_cause
        detail = ", ".join(f"{a.model} ({a.errorName}{f' {a.status}' if a.status else ''})" for a in attempts)
        super().__init__(f"[BrainLlmClient] {call_type} unavailable after {detail}")


class PlanUnavailableError(Exception):
    def __init__(self, session_id: str, reason: Literal["missing", "invalid"]):
        self.session_id = session_id
        self.reason = reason
        super().__init__(f"[BrainOrchestrator] no usable plan for session {session_id} ({reason})")


PlanGenerationReason = Literal["prompt_load_failed", "llm_unavailable", "unparseable", "schema_mismatch"]


class PlanGenerationError(Exception):
    def __init__(self, reason: PlanGenerationReason, root_cause: BaseException | None = None):
        self.reason = reason
        self.root_cause = root_cause
        super().__init__(f"[brain/PlanGenerator] plan generation failed: {reason}")


def is_interviewer_unavailable_error(err: BaseException) -> bool:
    return isinstance(err, (BrainUnavailableError, PlanUnavailableError))
