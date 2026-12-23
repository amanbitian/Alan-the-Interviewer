"""Local addition — feature switches and the prompt tests behind two of them
(services/buddy/feature_switches.py, services/buddy/prompt_check.py)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field, StrictBool

from buddy.api.auth import require_admin
from buddy.api.common import respond_raw
from buddy.services.buddy import feature_switches, prompt_check

router = APIRouter(prefix="/api/local")


class SwitchBody(BaseModel):
    on: StrictBool


class PromptCheckBody(BaseModel):
    promptKey: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=200_000)
    challengeId: Optional[int] = None
    modelId: Optional[int] = None


@router.get("/features")
def list_features(user: dict = Depends(require_admin)):
    return respond_raw(feature_switches.overview())


@router.get("/features/on")
def features_on():
    """Only which features are on, for the menus. No sign-in: the practice pages
    work without one."""
    return respond_raw(feature_switches.states())


@router.put("/features/{key}")
def set_feature(key: str, body: SwitchBody = Body(...), user: dict = Depends(require_admin)):
    return respond_raw(feature_switches.set_switch(key, body.on))


@router.post("/features/answer_guard/test")
def test_answer_guard(user: dict = Depends(require_admin)):
    return respond_raw(prompt_check.start_trick_test())


@router.post("/prompt_check")
def start_prompt_check(body: PromptCheckBody = Body(...), user: dict = Depends(require_admin)):
    return respond_raw(prompt_check.start(body.promptKey, body.content, body.challengeId, body.modelId))


@router.get("/prompt_check/{jobId}")
def prompt_check_view(jobId: str, user: dict = Depends(require_admin)):
    return respond_raw(prompt_check.view(jobId))
