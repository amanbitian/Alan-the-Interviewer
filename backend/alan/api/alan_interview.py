"""Alan challenge-launcher routes — port of
`server/router/api/alan_interview/[trackChallengeId]/*` and
`server/router/api/challenge/alan_interview/{active,status}.ts`.
"""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Body, Depends, Path, Request

from alan.api._services import service
from alan.api.auth import get_current_user, require_admin
from alan.api.common import respond
from alan.api.schemas.alan_interview import (
    AlanInterviewSubmitProblemUseCaseReqDto,
    AlanInterviewSubmitProblemUseCaseResDto,
    FetchUserAlanInterviewStatusBody,
    FetchUserAlanInterviewStatusResponse,
    GetAllActiveAlanInterviewResWrapper,
    GetRlhfTestStatusResponse,
    LoadAlanInterviewProblemResponse,
    PostAlanInterviewLoadProblemBody,
)

router = APIRouter(prefix="/api", tags=["Alan Interview"])

TrackChallengeId = Annotated[int, Path(gt=0)]


# ── PUT /alan_interview/:trackChallengeId/load_problem ───────────────────────
@router.put("/alan_interview/{trackChallengeId}/load_problem")
def load_alan_interview_problem(
    request: Request,
    trackChallengeId: TrackChallengeId,
    body: PostAlanInterviewLoadProblemBody = Body(...),
    user: dict = Depends(get_current_user),
):
    result = service("AlanInterviewLoadProblemUseCase").run(
        {
            "trackChallengeId": trackChallengeId,
            "jwk": {"iv": body.iv.strip(), "k": body.k.strip()},
            "userId": user.get("userId"),
        }
    )
    return respond(LoadAlanInterviewProblemResponse, result, request=request)


# ── POST /alan_interview/:trackChallengeId/submit ────────────────────────────
@router.post("/alan_interview/{trackChallengeId}/submit")
def submit_alan_interview_problem(
    request: Request,
    trackChallengeId: TrackChallengeId,
    body: AlanInterviewSubmitProblemUseCaseReqDto = Body(...),
    user: dict = Depends(get_current_user),
):
    result = service("AlanInterviewSubmitProblemUseCase").run(
        {
            "answer": body.answer,
            "challengeId": body.challengeId,
            "finish": body.finish,
            "problemId": body.problemId,
            "inactiveTabTime": body.inactiveTabTime,
            "trackChallengeId": trackChallengeId,
        },
        user,
    )
    return respond(AlanInterviewSubmitProblemUseCaseResDto, result, request=request)


# ── GET /alan_interview/:trackChallengeId/test_status ────────────────────────
@router.get("/alan_interview/{trackChallengeId}/test_status")
def get_alan_interview_test_status(
    request: Request,
    trackChallengeId: TrackChallengeId,
    user: dict = Depends(get_current_user),
):
    result = service("AlanInterviewGetTestStatusUseCase").run(trackChallengeId, user.get("userId"))
    return respond(GetRlhfTestStatusResponse, result, request=request)


# ── GET /alan_interview/:trackChallengeId/mode (local addition) ──────────────
@router.get("/alan_interview/{trackChallengeId}/mode")
def get_alan_interview_mode(trackChallengeId: TrackChallengeId, user: dict = Depends(get_current_user)):
    """`mockInterview`: practice mode (no fullscreen; tab switches and copy /
    paste are allowed and recorded). See alan.mock_mode."""
    from alan.api.common import respond_raw
    from alan.mock_mode import is_mock_challenge

    return respond_raw({"mockInterview": is_mock_challenge(int(trackChallengeId))})


# ── GET /challenges/alan_interview/active (admin) ────────────────────────────
@router.get("/challenges/alan_interview/active")
def get_all_active_alan_interview_challenges(request: Request, user: dict = Depends(require_admin)):
    challenges = service("FetchAllActiveAlanInterviewChallengesForAdminUserUsecase").run()
    return respond(GetAllActiveAlanInterviewResWrapper, {"challenges": challenges}, request=request)


# ── POST /challenges/alan_interview/status ───────────────────────────────────
@router.post("/challenges/alan_interview/status")
def fetch_user_alan_interview_status(
    request: Request,
    body: Optional[FetchUserAlanInterviewStatusBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    filter_ = body.filter.model_dump(exclude_unset=True) if body is not None and body.filter is not None else None
    result = service("FetchUserAlanInterviewStatusUseCase").run(user.get("userId"), filter_)
    return respond(FetchUserAlanInterviewStatusResponse, result, request=request)
