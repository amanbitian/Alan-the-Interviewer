"""Bigger rooms: project deep dive, company rounds, and the Quality tab (services/buddy/coach/project.py and rounds.py).

    POST   /api/buddy/rooms/project/read           files and notes → facts with file and line; nothing is saved
    POST   /api/buddy/rooms/project/start          the interview about them
    GET    /api/buddy/rooms/rounds/offer           the rounds of a company for a job, with how sure Buddy is
    GET    /api/buddy/rooms/rounds                 the open set, or null; POST opens one, DELETE stops it
    POST   /api/buddy/rooms/rounds/{number}/start  starts or books one round
    GET    /api/buddy/rooms/quality?days=          the numbers of the Quality tab (admin)
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from buddy.api.auth import get_current_user, require_admin
from buddy.api.common import require_user_id, respond_raw
from buddy.errors import BadRequestError, UnprocessableEntityError
from buddy.services.buddy import quality_numbers
from buddy.services.buddy.blueprint import rules, sessions
from buddy.services.buddy.coach import project, rounds

router = APIRouter(prefix="/api/buddy/rooms")
Level = Literal["junior", "mid", "senior"]


def _agreed(signed: bool) -> None:
    if not signed:
        raise BadRequestError("Consent is required to start the interview.")


def _role(role: str) -> str:
    if role not in rules.ROLES:
        raise UnprocessableEntityError("Choose a job from the list.")
    return role


# ── project deep dive ────────────────────────────────────────────────────────
class TextFile(BaseModel):
    name: str = Field(max_length=300)
    text: str


class ProjectBody(BaseModel):
    files: list[TextFile] = Field(default_factory=list, max_length=200)     # more than 20 get a friendly answer
    notes: str = ""
    name: str = Field(default="", max_length=200)
    leaveOut: list[str] = Field(default_factory=list, max_length=500)


class ProjectStart(ProjectBody):
    launchId: UUID
    consentSigned: bool
    role: str = Field(default="software_developer", max_length=40)
    level: Level = "mid"
    minutes: Literal[30, 45, 60] = 45
    mode: Literal["coach", "real"] = "coach"
    startAt: Optional[datetime] = None


def _read(body: ProjectBody) -> dict:
    return project.read([f.model_dump() for f in body.files], body.notes, body.name, body.leaveOut)


@router.post("/project/read")
def read_project(body: ProjectBody, user: dict = Depends(get_current_user)):
    found = _read(body)
    return respond_raw({**found, "facts": found["facts"][: project.MAX_SHOWN], "allFacts": len(found["facts"])})


@router.post("/project/start")
def start_project(body: ProjectStart, user: dict = Depends(get_current_user)):
    _agreed(body.consentSigned)
    start = sessions.checked_start(body.startAt)
    session_id = project.start(require_user_id(user), str(body.launchId), _read(body), start,
                               role=_role(body.role), level=body.level, minutes=body.minutes, mode=body.mode)
    return respond_raw({"sessionId": session_id, "warning": sessions.clash(start, body.minutes, session_id) if start else None})


# ── company rounds ───────────────────────────────────────────────────────────
class RoundChoice(BaseModel):
    name: str = Field(default="", max_length=80)
    section: str = Field(max_length=20)
    kind: str = Field(default="", max_length=40)
    minutes: Literal[30, 45, 60, 90] = 45


class RoundsBody(BaseModel):
    company: str = Field(max_length=80)
    role: str = Field(max_length=40)
    roleTitle: str = Field(default="", max_length=120)
    level: Level = "mid"
    resumeText: str = Field(default="", max_length=60_000)
    jdText: str = Field(default="", max_length=60_000)
    rounds: Optional[list[RoundChoice]] = Field(default=None, max_length=20)     # None = the company's own list


class RoundStart(BaseModel):
    consentSigned: bool
    startAt: Optional[datetime] = None


@router.get("/rounds/offer")
def offer(company: str, role: str, user: dict = Depends(get_current_user)):
    return respond_raw(rounds.offer(company[:80], _role(role)))


@router.get("/rounds")
def get_rounds(user: dict = Depends(get_current_user)):
    return respond_raw(rounds.current(require_user_id(user)))


@router.post("/rounds")
def create_rounds(body: RoundsBody, user: dict = Depends(get_current_user)):
    wanted = None if body.rounds is None else [r.model_dump() for r in body.rounds]
    return respond_raw(rounds.create(require_user_id(user), company=body.company, role=_role(body.role), level=body.level, role_title=body.roleTitle,
                                     resume=body.resumeText, jd=body.jdText, wanted=wanted))


@router.delete("/rounds")
def stop_rounds(user: dict = Depends(get_current_user)):
    rounds.stop(require_user_id(user))
    return respond_raw(None)


@router.post("/rounds/{number}/start")
def start_round(number: int, body: RoundStart, user: dict = Depends(get_current_user)):
    _agreed(body.consentSigned)
    return respond_raw(rounds.start(require_user_id(user), number, sessions.checked_start(body.startAt)))


# ── quality ──────────────────────────────────────────────────────────────────
@router.get("/quality")
def quality(days: int = 30, user: dict = Depends(require_admin)):
    if days not in quality_numbers.DAYS:
        raise BadRequestError("Choose 7, 30 or 90 days.")
    return respond_raw(quality_numbers.numbers(days))
