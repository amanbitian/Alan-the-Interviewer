"""Port of server/services/alan_interview/LoadProblemUsecase/dto.ts."""
from __future__ import annotations

from typing import Any, Optional, TypedDict

from pydantic import BaseModel, ConfigDict


class Jwk(TypedDict):
    """server/services/apt/LoadProblemUsecase/dto.ts Jwk — `iv` is a comma-separated byte list."""

    k: str
    iv: str


class ProblemResponse(TypedDict):
    id: int
    type: int
    content: str
    duration: Optional[int]


class BuddyInterviewLoadProblemParams(TypedDict):
    trackChallengeId: int
    userId: int
    jwk: Jwk


class BuddyInterviewProblemPayload(TypedDict):
    problem: ProblemResponse
    # UserProblemDurationAndSubmitStatusDto[]
    timePassedInfo: list[dict[str, Any]]


class LoadBuddyInterviewProblemResponse(BaseModel):
    """extends LoadAptProblemResponse."""

    model_config = ConfigDict(extra="ignore")

    encryptedProblemData: list[int]
    trackSessionId: Optional[int] = None
    timePassed: Optional[int] = None
    currentStep: int
    bufferTimeForContainerDeletion: Optional[int] = None
