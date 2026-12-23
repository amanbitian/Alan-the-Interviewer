"""Port of server/services/alan_interview/FetchAllActiveAlanInterviewChallengesForAdminUserUsecase/dto.ts
(joiful response DTOs → pydantic models with the camelCase wire keys)."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict


class BuddyInterviewChallengeInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")  # NewResponseBuilder strips unknown keys

    challengeId: int
    challengeStableId: int
    challengeTypeId: int
    challengeName: str
    challengeDescription: Optional[str]
    icon: Optional[str] = None
    maxScore: Optional[int]
    passCriteriaType: Optional[str] = None
    challengeVersionId: int
    passScoreId: Optional[int] = None
    passScore: Optional[int] = None
    passProblems: Optional[int] = None
    isVetsmithClonedFlowId: Optional[int] = None
    typeKey: str


class ActiveBuddyInterviewChallengeInfoDto(BaseModel):
    model_config = ConfigDict(extra="ignore")

    challenge: BuddyInterviewChallengeInfo
