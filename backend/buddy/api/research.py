"""Admin API for live question research and the stored question library.

Only `POST /admin/research/runs` with `live: true` goes online, and only for
that run. Everything else reads the local database.
"""
from __future__ import annotations

import shutil
from typing import Optional

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel, Field

from buddy.api.auth import require_admin
from buddy.api.common import respond_raw
from buddy.research import live, service
from buddy.research.search import SEARXNG_PORT, _external_url, ddgs_available

router = APIRouter(prefix="/api", tags=["Research"])


class RunBody(BaseModel):
    company: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=120)
    count: int = Field(default=20, ge=5, le=60)
    # Must be true: the explicit "Go live" choice. Never defaulted.
    live: bool = False


class HiddenBody(BaseModel):
    hidden: bool


@router.get("/admin/research/status")
def research_status(user: dict = Depends(require_admin)):
    return respond_raw({
        "liveEnabled": live.live_research_enabled(),
        "online": live.is_live(),
        "searxng": _external_url() or f"docker (started per run on 127.0.0.1:{SEARXNG_PORT})",
        "dockerInstalled": shutil.which("docker") is not None,
        "ddgsInstalled": ddgs_available(),
    })


@router.post("/admin/research/runs")
def research_start(body: RunBody = Body(...), user: dict = Depends(require_admin)):
    return respond_raw(service.start_run(body.company, body.role, live_requested=body.live,
                                         count=body.count, user_id=user.get("userId")))


@router.get("/admin/research/runs")
def research_runs(user: dict = Depends(require_admin)):
    return respond_raw(service.list_runs())


@router.get("/admin/research/runs/{runId}")
def research_run(runId: str, user: dict = Depends(require_admin)):
    return respond_raw(service.get_run(runId))


@router.get("/admin/research/questions")
def research_questions(
    company: Optional[str] = Query(None), role: Optional[str] = Query(None), user: dict = Depends(require_admin),
):
    return respond_raw(service.list_questions(company, role))


@router.post("/admin/research/questions/{questionId}/hidden")
def research_hide(questionId: str, body: HiddenBody = Body(...), user: dict = Depends(require_admin)):
    return respond_raw(service.set_hidden(questionId, body.hidden))


@router.get("/admin/research/targets")
def research_targets(user: dict = Depends(require_admin)):
    return respond_raw(service.known_targets())
