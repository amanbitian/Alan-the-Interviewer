"""Port of server/services/alan_interview/FetchUserAlanInterviewStatusUseCase/dto.ts
(joiful DTOs → pydantic models with the camelCase wire keys)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict


class StateDuration(BaseModel):
    model_config = ConfigDict(extra="ignore")

    total: float
    passed: float


class BuddyInterviewChallengeStateDto(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # UserChallengeState value
    state: Literal["TODO", "IN_PROGRESS", "COMPLETED", "GRADING_SOLUTION"]
    submitTime: Optional[datetime] = None
    durationInSec: StateDuration


class BuddyInterviewChallengeDto(BaseModel):
    model_config = ConfigDict(extra="ignore")

    challengeId: int
    challengeName: str
    challengeDescription: Optional[str]
    icon: Optional[str] = None
    challengeStableId: int
    passed: bool
    currentState: BuddyInterviewChallengeStateDto


class FetchUserBuddyInterviewStatusFilter(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ids: list[int] = []


class FetchUserBuddyInterviewStatusBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    filter: Optional[FetchUserBuddyInterviewStatusFilter] = None


class FetchUserBuddyInterviewStatusResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    challenges: list[BuddyInterviewChallengeDto]
