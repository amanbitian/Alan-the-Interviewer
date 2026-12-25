"""Local addition: Pre Buddy, the plan up to the interview (services/buddy/coach/prep.py).

    GET    /api/buddy/prep                       null, or {plan, today, progress}
    POST   /api/buddy/prep {aim}                 makes and saves a plan; the one before it is replaced
    POST   /api/buddy/prep/preview {aim}         the same without saving
    POST   /api/buddy/prep/task/{id}/done        by hand; interviews, solved problems and lessons are ticked off by themselves
    POST   /api/buddy/prep/task/{id}/skip
    POST   /api/buddy/prep/task/{id}/swap        without {option}: {options: [two tasks]}. With it: the tasks change places
    POST   /api/buddy/prep/aim {aim}             only the named fields change
    POST   /api/buddy/prep/answer {choice}       more | later | less
    POST   /api/buddy/prep/quick                 "I only have 10 minutes"
    GET    /api/buddy/prep/ready                 the six measures, the assessment and the readiness report
    POST   /api/buddy/prep/asked {text, outcome} passed | next_round | not_passed | waiting
    DELETE /api/buddy/prep                       ends the plan

Every change answers with {plan, today, progress, why}. A profile is the signed-in candidate.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from buddy.api.auth import get_current_user
from buddy.api.common import require_user_id, respond_raw
from buddy.errors import BadRequestError
from buddy.services.buddy.coach import prep

router = APIRouter(prefix="/api/buddy/prep")


class Round(BaseModel):
    name: str = Field(max_length=60)
    section: Literal["coding", "design", "case_study", "projects", "skills", "behaviour"]
    kind: str = Field(default="", max_length=40)


class OtherInterview(BaseModel):
    """A second interview at another company: one plan with the closer date."""

    role: Optional[str] = Field(default=None, max_length=40)
    level: Optional[Literal["junior", "mid", "senior"]] = None
    company: Optional[str] = Field(default=None, max_length=40)
    interviewOn: Optional[date] = None


class Aim(BaseModel):
    """Everything on the setup screen. The names are those of the interview setup where both have the field."""

    role: Optional[str] = Field(default=None, max_length=40)
    level: Optional[Literal["junior", "mid", "senior"]] = None
    roleTitle: Optional[str] = Field(default=None, max_length=120)
    company: Optional[str] = Field(default=None, max_length=40)
    companyName: Optional[str] = Field(default=None, max_length=80)
    companyGroup: Optional[str] = Field(default=None, max_length=20)
    resumeText: Optional[str] = Field(default=None, max_length=60_000)
    jdText: Optional[str] = Field(default=None, max_length=60_000)
    interviewOn: Optional[date] = None                                        # null = no date yet
    minutesPerDay: Optional[int] = Field(default=None, ge=10, le=240)
    daysOff: Optional[list[int]] = Field(default=None, max_length=7)           # 0 = Monday ... 6 = Sunday
    areas: Optional[dict[str, Literal["new", "some", "strong"]]] = None         # area id of the skill map → where you stand
    special: Optional[str] = Field(default=None, max_length=300)               # "More coding, no SQL"
    rounds: Optional[list[Round]] = Field(default=None, max_length=10)          # your own rounds win over the company pack
    mustHaves: Optional[list[str]] = Field(default=None, max_length=20)         # your own list of concepts
    size: Optional[int] = Field(default=None, ge=3, le=20)                     # a smaller aim: only this many must-haves
    also: Optional[list[OtherInterview]] = Field(default=None, max_length=3)


class AimBody(BaseModel):
    aim: Aim


class SwapBody(BaseModel):
    option: Optional[str] = Field(default=None, max_length=60)


class AnswerBody(BaseModel):
    choice: Literal["more", "later", "less"]


class AskedBody(BaseModel):
    text: str = Field(default="", max_length=6000)
    outcome: Literal["passed", "next_round", "not_passed", "waiting"]


def _me(user: dict = Depends(get_current_user)) -> int:
    if not prep.on():
        raise BadRequestError("Pre Buddy is switched off.")
    return require_user_id(user)


def _named(aim: Aim) -> dict[str, Any]:
    """Only the fields the page sent, so that changing the date does not clear the rest."""
    return aim.model_dump(mode="json", exclude_unset=True)


@router.get("")
def get_plan(user: dict = Depends(get_current_user)):
    return respond_raw(prep.current(require_user_id(user)) if prep.on() else None)


@router.post("")
def create(body: AimBody, me: int = Depends(_me)):
    return respond_raw(prep.create(me, _named(body.aim)))


@router.post("/preview")
def preview(body: AimBody, me: int = Depends(_me)):
    return respond_raw(prep.preview(me, _named(body.aim)))


@router.delete("")
def stop(me: int = Depends(_me)):
    prep.stop(me)
    return respond_raw(None)


@router.post("/task/{taskId}/done")
def task_done(taskId: str, me: int = Depends(_me)):
    return respond_raw(prep.done(me, taskId))


@router.post("/task/{taskId}/skip")
def task_skip(taskId: str, me: int = Depends(_me)):
    return respond_raw(prep.skip(me, taskId))


@router.post("/task/{taskId}/swap")
def task_swap(taskId: str, body: Optional[SwapBody] = None, me: int = Depends(_me)):
    return respond_raw(prep.swap(me, taskId, body.option if body else None))


@router.post("/aim")
def change_aim(body: AimBody, me: int = Depends(_me)):
    return respond_raw(prep.change_aim(me, _named(body.aim)))


@router.post("/answer")
def answer(body: AnswerBody, me: int = Depends(_me)):
    return respond_raw(prep.answer(me, body.choice))


@router.post("/quick")
def quick(me: int = Depends(_me)):
    return respond_raw(prep.quick(me))


@router.get("/ready")
def ready(me: int = Depends(_me)):
    return respond_raw(prep.ready(me))


@router.post("/asked")
def asked(body: AskedBody, me: int = Depends(_me)):
    return respond_raw(prep.asked(me, body.text, body.outcome))
