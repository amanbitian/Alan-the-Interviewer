"""Buddy challenge-launcher routes — port of
`server/router/api/alan_interview/[trackChallengeId]/*` and
`server/router/api/challenge/alan_interview/{active,status}.ts`.
"""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Body, Depends, Path, Request

from buddy.api._services import service
from buddy.api.auth import get_current_user, require_admin
from buddy.api.common import respond
from buddy.api.schemas.buddy_interview import (
    BuddyInterviewSubmitProblemUseCaseReqDto,
    BuddyInterviewSubmitProblemUseCaseResDto,
    FetchUserBuddyInterviewStatusBody,
    FetchUserBuddyInterviewStatusResponse,
    GetAllActiveBuddyInterviewResWrapper,
    GetRlhfTestStatusResponse,
    LoadBuddyInterviewProblemResponse,
    PostBuddyInterviewLoadProblemBody,
)

router = APIRouter(prefix="/api", tags=["Buddy Interview"])

TrackChallengeId = Annotated[int, Path(gt=0)]


# ── PUT /buddy_interview/:trackChallengeId/load_problem ───────────────────────
@router.put("/buddy_interview/{trackChallengeId}/load_problem")
def load_buddy_interview_problem(
    request: Request,
    trackChallengeId: TrackChallengeId,
    body: PostBuddyInterviewLoadProblemBody = Body(...),
    user: dict = Depends(get_current_user),
):
    result = service("BuddyInterviewLoadProblemUseCase").run(
        {
            "trackChallengeId": trackChallengeId,
            "jwk": {"iv": body.iv.strip(), "k": body.k.strip()},
            "userId": user.get("userId"),
        }
    )
    return respond(LoadBuddyInterviewProblemResponse, result, request=request)


# ── POST /buddy_interview/:trackChallengeId/submit ────────────────────────────
@router.post("/buddy_interview/{trackChallengeId}/submit")
def submit_buddy_interview_problem(
    request: Request,
    trackChallengeId: TrackChallengeId,
    body: BuddyInterviewSubmitProblemUseCaseReqDto = Body(...),
    user: dict = Depends(get_current_user),
):
    result = service("BuddyInterviewSubmitProblemUseCase").run(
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
    return respond(BuddyInterviewSubmitProblemUseCaseResDto, result, request=request)


# ── GET /buddy_interview/:trackChallengeId/test_status ────────────────────────
@router.get("/buddy_interview/{trackChallengeId}/test_status")
def get_buddy_interview_test_status(
    request: Request,
    trackChallengeId: TrackChallengeId,
    user: dict = Depends(get_current_user),
):
    result = service("BuddyInterviewGetTestStatusUseCase").run(trackChallengeId, user.get("userId"))
    return respond(GetRlhfTestStatusResponse, result, request=request)


# ── GET /buddy_interview/:trackChallengeId/mode (local addition) ──────────────
@router.get("/buddy_interview/{trackChallengeId}/mode")
def get_buddy_interview_mode(trackChallengeId: TrackChallengeId, user: dict = Depends(get_current_user)):
    """`mockInterview`: practice mode (no fullscreen; tab switches and copy /
    paste are allowed and recorded). See buddy.mock_mode."""
    from buddy.api.common import respond_raw
    from buddy.mock_mode import is_mock_challenge

    return respond_raw({"mockInterview": is_mock_challenge(int(trackChallengeId))})


# ── GET /challenges/buddy_interview/active (admin) ────────────────────────────
@router.get("/challenges/buddy_interview/active")
def get_all_active_buddy_interview_challenges(request: Request, user: dict = Depends(require_admin)):
    challenges = service("FetchAllActiveBuddyInterviewChallengesForAdminUserUsecase").run()
    return respond(GetAllActiveBuddyInterviewResWrapper, {"challenges": challenges}, request=request)


# ── POST /challenges/buddy_interview/status ───────────────────────────────────
@router.post("/challenges/buddy_interview/status")
def fetch_user_buddy_interview_status(
    request: Request,
    body: Optional[FetchUserBuddyInterviewStatusBody] = Body(None),
    user: dict = Depends(get_current_user),
):
    filter_ = body.filter.model_dump(exclude_unset=True) if body is not None and body.filter is not None else None
    result = service("FetchUserBuddyInterviewStatusUseCase").run(user.get("userId"), filter_)
    return respond(FetchUserBuddyInterviewStatusResponse, result, request=request)
