"""Local addition — blind expert ratings and the agreement / fairness report
(buddy/assessment/calibration.py). Admin only."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel, Field

from buddy.api.auth import require_admin
from buddy.api.common import respond_raw
from buddy.assessment import calibration

router = APIRouter(prefix="/api/local/calibration")


class RatingBody(BaseModel):
    rater: str = Field(min_length=1, max_length=80)
    recommendation: str
    overall: Optional[float] = None
    transcriptQuality: Optional[str] = None
    skills: Optional[dict[str, float]] = None
    notes: Optional[str] = Field(default=None, max_length=4000)


@router.get("/queue")
def calibration_queue(rater: Optional[str] = Query(default=None), user: dict = Depends(require_admin)):
    return respond_raw(calibration.queue(rater))


@router.get("/sessions/{sessionId}")
def calibration_material(sessionId: str, user: dict = Depends(require_admin)):
    return respond_raw(calibration.blind_material(sessionId))


@router.post("/sessions/{sessionId}/ratings")
def calibration_rate(sessionId: str, body: RatingBody = Body(...), user: dict = Depends(require_admin)):
    payload: dict[str, Any] = body.model_dump()
    return respond_raw(calibration.save_rating(sessionId, payload.pop("rater"), payload))


@router.get("/reviewers")
def calibration_reviewers(user: dict = Depends(require_admin)):
    """Reviewer decisions next to Buddy's; `on` is false when the switch is off."""
    from buddy.services.buddy import feature_switches as fs

    if not fs.is_on(fs.REVIEWER_TRACKING):
        return respond_raw({"on": False})
    return respond_raw({"on": True, **calibration.reviewer_decisions()})


@router.get("/report")
def calibration_report(user: dict = Depends(require_admin)):
    return respond_raw(calibration.report())
