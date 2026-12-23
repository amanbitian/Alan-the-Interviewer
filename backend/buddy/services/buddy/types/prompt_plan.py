"""Port of server/services/alan/types/prompt-plan.ts.

Pre-computed interview prompt plan. Generated at session start from the
claim graph and cached (Redis in the hosted build) so the orchestrator can
answer most turns without calling the LLM. Documentation-only TypedDicts.
"""
from __future__ import annotations

from typing import List, Optional, TypedDict

from buddy.services.buddy.types.enums import ClaimCategory


class PromptPlanFollowup(TypedDict, total=False):
    when: str
    nextPromptId: str


class PromptPlanNode(TypedDict, total=False):
    promptId: str
    claimId: Optional[str]
    claimCategory: Optional[ClaimCategory]
    stage: str
    text: str
    expectedSignalTypes: List[str]
    followups: List[PromptPlanFollowup]


class PromptPlan(TypedDict, total=False):
    version: str
    generatedAt: str
    nodes: List[PromptPlanNode]
    entryPromptId: str
