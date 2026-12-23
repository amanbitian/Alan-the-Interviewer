"""Port of server/services/alan_interview/SubmitProblemUseCase/dto.ts."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict


class BuddyInterviewSubmitProblemUseCaseReqDto(BaseModel):
    model_config = ConfigDict(extra="ignore")

    challengeId: int
    problemId: Optional[int] = None
    answer: Optional[str] = None
    finish: bool
    inactiveTabTime: Optional[float] = None
    trackChallengeId: Optional[int] = None


class BuddyInterviewSubmitProblemUseCaseResDto(BaseModel):
    model_config = ConfigDict(extra="ignore")

    problemSubmitId: int
