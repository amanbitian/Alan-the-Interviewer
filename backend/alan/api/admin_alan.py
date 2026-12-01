"""Admin Alan routes — port of `server/router/api/admin/alan/{policies,prompts,monitoring/overview}.ts`
and `server/router/api/admin/alan_prompts/*.ts`. All are `auth` + `adminAuth`.

The TS policy / prompt-library routes did their repository work inline; that
logic lives in `AlanPolicyService` / `AlanPromptLibraryService` here.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Request

from alan.api._services import service
from alan.api.auth import require_admin
from alan.api.common import respond
from alan.api.schemas.admin_alan import (
    CopyAlanAiPromptsBody,
    CopyAlanAiPromptsResponse,
    CreateAlanAiPromptBody,
    CreateAlanAiPromptResponse,
    CreateAlanPolicyBody,
    CreateAlanPolicyResponse,
    CreateAlanPromptBody,
    CreateAlanPromptResponse,
    GetAlanAiModelsResponse,
    GetAlanAiPromptsListBody,
    GetAlanAiPromptsListResponse,
    GetAlanChallengesResponse,
    ListAlanPoliciesResponse,
    ListAlanPromptsResponse,
    MonitoringOverviewBody,
    MonitoringOverviewResponseDto,
    UpdateAlanAiPromptBody,
    UpdateAlanAiPromptResponse,
)
from alan.errors import UnauthorizedError

router = APIRouter(prefix="/api", tags=["Alan Admin"])


def _body(model) -> dict:
    """The validated `req.body`: keys the caller omitted stay absent."""
    return model.model_dump(exclude_unset=True, by_alias=True)


# ── /admin/alan/policies ─────────────────────────────────────────────────────
@router.get("/admin/alan/policies")
def list_alan_policies(request: Request, user: dict = Depends(require_admin)):
    return respond(ListAlanPoliciesResponse, service("AlanPolicyService").list_policies(), request=request)


@router.post("/admin/alan/policies")
def create_alan_policy(
    request: Request, body: CreateAlanPolicyBody = Body(...), user: dict = Depends(require_admin)
):
    admin_id = user.get("userId")
    if not admin_id:
        raise UnauthorizedError("Missing admin identity on token")
    result = service("AlanPolicyService").create_policy(_body(body), admin_id)
    return respond(CreateAlanPolicyResponse, result, request=request)


# ── /admin/alan/prompts ──────────────────────────────────────────────────────
@router.get("/admin/alan/prompts")
def list_alan_prompts(request: Request, user: dict = Depends(require_admin)):
    return respond(ListAlanPromptsResponse, service("AlanPromptLibraryService").list_prompts(), request=request)


@router.post("/admin/alan/prompts")
def create_alan_prompt(
    request: Request, body: CreateAlanPromptBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("AlanPromptLibraryService").create_prompt(_body(body))
    return respond(CreateAlanPromptResponse, result, request=request)


# ── POST /admin/alan/monitoring/overview ─────────────────────────────────────
@router.post("/admin/alan/monitoring/overview")
def alan_monitoring_overview(
    request: Request, body: MonitoringOverviewBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("AlanMonitoringService").get_overview({"from": body.from_, "to": body.to})
    return respond(MonitoringOverviewResponseDto, result, request=request)


# ── /admin/*alan_ai_prompt* (AlanAiPromptService) ────────────────────────────
@router.post("/admin/get_alan_ai_prompts")
def get_alan_ai_prompts(
    request: Request, body: GetAlanAiPromptsListBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("AlanAiPromptService").get_prompts(_body(body))
    return respond(GetAlanAiPromptsListResponse, result, request=request)


@router.get("/admin/get_alan_ai_models")
def get_alan_ai_models(request: Request, user: dict = Depends(require_admin)):
    return respond(GetAlanAiModelsResponse, service("AlanAiPromptService").get_models(), request=request)


@router.post("/admin/get_alan_challenges_for_prompts")
def get_alan_challenges_for_prompts(request: Request, user: dict = Depends(require_admin)):
    challenges = service("AlanAiPromptService").get_alan_challenges()
    return respond(GetAlanChallengesResponse, {"challenges": challenges}, request=request)


@router.post("/admin/create_alan_ai_prompt")
def create_alan_ai_prompt(
    request: Request, body: CreateAlanAiPromptBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("AlanAiPromptService").create_prompt(_body(body), user.get("userId"))
    return respond(CreateAlanAiPromptResponse, result, request=request)


@router.put("/admin/update_alan_ai_prompt")
def update_alan_ai_prompt(
    request: Request, body: UpdateAlanAiPromptBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("AlanAiPromptService").update_prompt(_body(body), user.get("userId"))
    return respond(UpdateAlanAiPromptResponse, result, request=request)


@router.post("/admin/copy_alan_ai_prompts")
def copy_alan_ai_prompts(
    request: Request, body: CopyAlanAiPromptsBody = Body(...), user: dict = Depends(require_admin)
):
    result = service("AlanAiPromptService").copy_prompts(_body(body), user.get("userId"))
    return respond(CopyAlanAiPromptsResponse, result, request=request)
