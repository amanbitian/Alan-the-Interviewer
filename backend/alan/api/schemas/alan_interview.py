"""DTOs for the Alan challenge launcher routes — port of
`server/resources/api/alan_interview/[trackChallengeId]/*`,
`server/resources/api/challenge/alan_interview/*` and the use-case DTOs they
re-export (`services/alan_interview/*/dto.ts`, `services/apt/LoadProblemUsecase/dto.ts`
`LoadAptProblemResponse`, `services/rlhf/GetTestStatusUseCase/dto.ts`
`GetRlhfTestStatusResponse`, `services/video/InitiateVideoRecordingUsecase/dto.ts`).
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from alan.api.schemas._types import (  # noqa: F401
    JBool,
    JDate,
    JInt,
    JNum,
    JStr,
    JStrE,
    Num,
    RequestModel,
    ResponseModel,
    joi_array,
    joi_number,
    joi_string,
)


# ── load_problem ─────────────────────────────────────────────────────────────
class PostAlanInterviewLoadProblemBody(RequestModel):
    k: joi_string(trim=True)
    iv: joi_string(trim=True)
    problemId: JNum = None


class LoadAlanInterviewProblemResponse(ResponseModel):
    """`LoadAptProblemResponse` (LoadAlanInterviewProblemResponse extends it)."""
    encryptedProblemData: list[JNum]
    trackSessionId: JNum = None
    timePassed: JNum = None
    currentStep: JNum
    bufferTimeForContainerDeletion: JNum = None


# ── submit ───────────────────────────────────────────────────────────────────
class AlanInterviewSubmitProblemUseCaseReqDto(RequestModel):
    challengeId: JNum
    problemId: JNum = None
    answer: Optional[JStrE] = None
    finish: JBool
    inactiveTabTime: Optional[JNum] = None
    trackChallengeId: JNum = None


class AlanInterviewSubmitProblemUseCaseResDto(ResponseModel):
    problemSubmitId: JNum


# ── test_status (GetRlhfTestStatusResponse) ──────────────────────────────────
class RlhfChallengeInfo(ResponseModel):
    id: JNum = None
    name: JStr
    # Local addition: the description is optional when a challenge is created
    # (Challenges form, /api/local/challenges); a missing one failed this whole
    # response and the candidate saw "Could not load interview details".
    description: Optional[JStr] = None
    totalProblems: JNum
    icon: Optional[JStr] = None
    useProblemDuration: JBool
    useWaitingRoom: JBool
    proctoringType: joi_string(valid=('NONE', 'SCREEN', 'FULL'))


class Duration(ResponseModel):
    total: JNum
    passed: JNum


class TimePassedByProblem(ResponseModel):
    problemId: JNum
    problemDurationInSec: JNum
    secPassed: JNum


class CurrentState(ResponseModel):
    step: JNum
    durationInSec: Duration
    timePassedByProblem: list[TimePassedByProblem]


class InitiateVideoRecordingResponseDTO(ResponseModel):
    token: JStr
    meetingId: JStr
    recordingId: Optional[JStr] = None


class ResumableInterview(ResponseModel):
    secondsLeft: Optional[JNum]


class GetRlhfTestStatusResponse(ResponseModel):
    challenge: RlhfChallengeInfo
    currentState: CurrentState
    problemIds: list[JNum]
    recording: Optional[InitiateVideoRecordingResponseDTO] = None
    autoEvaluationCreditCount: JNum
    # Local addition: an interview in progress that this candidate can return to.
    resumable: ResumableInterview = None


# ── challenges/alan_interview/active ─────────────────────────────────────────
class AlanInterviewChallengeInfo(ResponseModel):
    challengeId: JNum
    challengeStableId: JNum
    challengeTypeId: JNum
    challengeName: JStr
    challengeDescription: Optional[JStr]
    icon: Optional[JStr] = None
    maxScore: Optional[JNum]
    passCriteriaType: Optional[JStr] = None
    challengeVersionId: JNum
    passScoreId: Optional[JNum] = None
    passScore: Optional[JNum] = None
    passProblems: Optional[JNum] = None
    isVetsmithClonedFlowId: Optional[JNum] = None
    typeKey: JStr


class ActiveAlanInterviewChallengeInfoDto(ResponseModel):
    challenge: AlanInterviewChallengeInfo


class GetAllActiveAlanInterviewResWrapper(ResponseModel):
    challenges: list[ActiveAlanInterviewChallengeInfoDto]


# ── challenges/alan_interview/status ─────────────────────────────────────────
class StateDuration(ResponseModel):
    total: JNum
    passed: JNum


class AlanInterviewChallengeStateDto(ResponseModel):
    state: joi_string(valid=('TODO', 'IN_PROGRESS', 'COMPLETED', 'GRADING_SOLUTION'))
    submitTime: Optional[JDate] = None
    durationInSec: StateDuration


class AlanInterviewChallengeDto(ResponseModel):
    challengeId: JNum
    challengeName: JStr
    challengeDescription: Optional[JStr]
    icon: JStr = None
    challengeStableId: JNum
    passed: JBool
    currentState: AlanInterviewChallengeStateDto


class FetchUserAlanInterviewStatusFilter(RequestModel):
    ids: list[JNum] = None


class FetchUserAlanInterviewStatusBody(RequestModel):
    filter: FetchUserAlanInterviewStatusFilter = None


class FetchUserAlanInterviewStatusResponse(ResponseModel):
    challenges: list[AlanInterviewChallengeDto]
