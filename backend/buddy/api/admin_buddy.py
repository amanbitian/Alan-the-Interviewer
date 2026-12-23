"""Admin Buddy routes — port of `server/router/api/admin/alan/{policies,prompts,monitoring/overview}.ts`
and `server/router/api/admin/alan_prompts/*.ts`. All are `auth` + `adminAuth`.

The TS policy / prompt-library routes did their repository work inline; that
logic lives in `BuddyPolicyService` / `BuddyPromptLibraryService` here.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Request

from buddy.api._services import service
from buddy.api.auth import require_admin
from buddy.api.common import respond
from buddy.api.schemas.admin_buddy import (
    CopyBuddyAiPromptsBody,
    CopyBuddyAiPromptsResponse,
    CreateBuddyAiPromptBody,
    CreateBuddyAiPromptResponse,
    CreateBuddyPolicyBody,
    CreateBuddyPolicyResponse,
    CreateBuddyPromptBody,
    CreateBuddyPromptResponse,
    GetBuddyAiModelsResponse,
    GetBuddyAiPromptsListBody,
    GetBuddyAiPromptsListResponse,
    GetBuddyChallengesResponse,
    ListBuddyPoliciesResponse,
    ListBuddyPromptsResponse,
    MonitoringOverviewBody,
    MonitoringOverviewResponseDto,
    UpdateBuddyAiPromptBody,
    UpdateBuddyAiPromptResponse,
)
from buddy.errors import UnauthorizedError

router = APIRouter(prefix="/api", tags=["Buddy Admin"])


def _body(model) -> dict:
    """The validated `req.body`: keys the caller omitted stay absent."""
    return model.model_dump(exclude_unset=True, by_alias=True)


# ── /admin/buddy/policies ─────────────────────────────────────────────────────
@router.get("/admin/buddy/policies")
def list_buddy_policies(request: Request, user: dict = Depends(require_admin)):
    return respond(ListBuddyPoliciesResponse, service("BuddyPolicyService").list_policies(), request=request)


@router.post("/admin/buddy/policies")
def create_buddy_policy(
    request: Request, body: CreateBuddyPolicyBody = Body(...), user: dict = Depends(require_admin)
):
    admin_id = user.get("userId")
    if not admin_id:
        raise UnauthorizedError("Missing admin identity on token")
    result = service("BuddyPolicyService").create_policy(_body(body), admin_id)
    return respond(CreateBuddyPolicyResponse, result, request=request)


# ── /admin/buddy/prompts ──────────────────────────────────────────────────────
@router.get("/admin/buddy/prompts")
def list_buddy_prompts(request: Request, user: dict = Depends(require_admin)):
    return respond(ListBuddyPromptsResponse, service("BuddyPromptLibraryService").list_prompts(), request=request)


@router.post("/admin/buddy/prompts")
def create_buddy_prompt(
    request: Request, body: CreateBuddyPromptBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("BuddyPromptLibraryService").create_prompt(_body(body))
    return respond(CreateBuddyPromptResponse, result, request=request)


# ── POST /admin/buddy/monitoring/overview ─────────────────────────────────────
@router.post("/admin/buddy/monitoring/overview")
def buddy_monitoring_overview(
    request: Request, body: MonitoringOverviewBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("BuddyMonitoringService").get_overview({"from": body.from_, "to": body.to})
    return respond(MonitoringOverviewResponseDto, result, request=request)


# ── /admin/*buddy_ai_prompt* (BuddyAiPromptService) ────────────────────────────
@router.post("/admin/get_buddy_ai_prompts")
def get_buddy_ai_prompts(
    request: Request, body: GetBuddyAiPromptsListBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("BuddyAiPromptService").get_prompts(_body(body))
    return respond(GetBuddyAiPromptsListResponse, result, request=request)


@router.get("/admin/get_buddy_ai_models")
def get_buddy_ai_models(request: Request, user: dict = Depends(require_admin)):
    return respond(GetBuddyAiModelsResponse, service("BuddyAiPromptService").get_models(), request=request)


@router.post("/admin/get_buddy_challenges_for_prompts")
def get_buddy_challenges_for_prompts(request: Request, user: dict = Depends(require_admin)):
    challenges = service("BuddyAiPromptService").get_buddy_challenges()
    return respond(GetBuddyChallengesResponse, {"challenges": challenges}, request=request)


@router.post("/admin/create_buddy_ai_prompt")
def create_buddy_ai_prompt(
    request: Request, body: CreateBuddyAiPromptBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("BuddyAiPromptService").create_prompt(_body(body), user.get("userId"))
    return respond(CreateBuddyAiPromptResponse, result, request=request)


@router.put("/admin/update_buddy_ai_prompt")
def update_buddy_ai_prompt(
    request: Request, body: UpdateBuddyAiPromptBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("BuddyAiPromptService").update_prompt(_body(body), user.get("userId"))
    return respond(UpdateBuddyAiPromptResponse, result, request=request)


@router.post("/admin/copy_buddy_ai_prompts")
def copy_buddy_ai_prompts(
    request: Request, body: CopyBuddyAiPromptsBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("BuddyAiPromptService").copy_prompts(_body(body), user.get("userId"))
    return respond(CopyBuddyAiPromptsResponse, result, request=request)
