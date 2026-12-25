"""Local addition: the memory of Buddy as a coach (services/buddy/coach/): profiles, skill map, facts, practice progress.

    GET    /api/buddy/coach/profiles                 who practises here; POST {name} adds one, POST .../guest opens the guest
    DELETE /api/buddy/coach/profiles/{id}            deletes a profile and everything it has
    GET    /api/buddy/coach/settings                 and PUT: memory, small talk, style, own words
    GET    /api/buddy/coach/skills?role=&level=      the skill map
    GET    /api/buddy/coach/today                    what is due, and today's Pre Buddy tasks
    GET    /api/buddy/coach/memory                   what Buddy remembers; .../correct, DELETE one line or everything, .../export
    GET    /api/buddy/coach/progress                 the records of the practice pages; POST saves them
    POST   /api/buddy/coach/lesson                   a lesson was read
    POST   /api/buddy/coach/interviews/{id}/move     a finished interview belongs to another profile

Replay, retry and correcting a transcript are in coach_review.py. A profile is the signed-in candidate.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from buddy.api.auth import get_current_user
from buddy.api.buddy_sessions import SessionId
from buddy.api.common import require_user_id, respond_raw
from buddy.config import get_properties
from buddy.errors import ForbiddenError, NotFoundError, UnprocessableEntityError
from buddy.services.buddy import feature_switches
from buddy.services.buddy.blueprint import rules
from buddy.services.buddy.coach import concepts, profiles, store
from buddy.timeutil import utc_now

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/buddy/coach")

DUE_SHOWN = 5


def _me(user: dict = Depends(get_current_user)) -> int:
    user_id = require_user_id(user)
    profiles.touch(user_id)
    return user_id


def _may_choose(user: dict) -> bool:
    """Without a sign-in everybody at this computer can switch profiles. With one (Buddy on the home network), only the
    admin can: an invited candidate must not see or delete the others."""
    return get_properties().auth_disabled or bool(user.get("admin"))


# ── profiles ─────────────────────────────────────────────────────────────────
class NameBody(BaseModel):
    name: str = Field(max_length=80)


@router.get("/profiles")
def get_profiles(user: dict = Depends(get_current_user)):
    everybody = profiles.listing(require_user_id(user))
    return respond_raw(everybody if _may_choose(user) else [one for one in everybody if one["current"]])


@router.post("/profiles")
def add_profile(body: NameBody, user: dict = Depends(get_current_user)):
    _need_choice(user)
    return respond_raw(profiles.create(body.name))


@router.post("/profiles/guest")
def open_guest(user: dict = Depends(get_current_user)):
    _need_choice(user)
    return respond_raw(profiles.guest())


@router.delete("/profiles/{userId}")
def delete_profile(userId: int, user: dict = Depends(get_current_user)):
    if userId != require_user_id(user):
        _need_choice(user)
    return respond_raw(profiles.clear(userId))


def _need_choice(user: dict) -> None:
    if not _may_choose(user):
        raise ForbiddenError("Only the admin can change profiles here.")


class SettingsBody(BaseModel):
    memory: Optional[bool] = None
    smallTalk: Optional[bool] = None
    style: Optional[Literal[rules.STYLES]] = None
    words: Optional[list[str]] = Field(default=None, max_length=200)
    browserCopied: Optional[datetime | bool] = None


@router.get("/settings")
def get_settings(me: int = Depends(_me)):
    return respond_raw(profiles.settings(me))


@router.put("/settings")
def put_settings(body: SettingsBody, me: int = Depends(_me)):
    changes = {key: value for key, value in body.model_dump(exclude_unset=True).items() if value is not None}
    if changes.pop("browserCopied", None):
        changes["browserCopied"] = profiles.settings(me)["browserCopied"] or utc_now().isoformat() + "Z"
    if "words" in changes:
        changes["words"] = list(dict.fromkeys(word for text in changes["words"] if (word := " ".join(text.split())[:60])))
    return respond_raw(profiles.save_settings(me, changes))


# ── skill map ────────────────────────────────────────────────────────────────
_WELL = {"explain": "explain {} well", "build": "can build {}", "fix": "find faults in {} well", "choose": "choose well when it is about {}",
         "run": "know how to run {}"}
_GAP = {"explain": "Explaining it", "build": "Building it", "fix": "Finding faults in it", "choose": "Comparing options for it",
        "run": "Running it in real life"}


def _job(me: int, role: Optional[str], level: Optional[str]) -> tuple[str, str]:
    usual_role, usual_level = store.aim_of(me)
    return role if role in rules.ROLES else usual_role, level if level in rules.LEVELS else usual_level


def _day(at: Optional[datetime]) -> Optional[str]:
    """Only the day: these times are already on this computer's clock, and everything else that is sent is UTC."""
    return at.date().isoformat() if at else None


def _advice(states: dict[str, dict], focus: list[dict]) -> str:
    """One useful sentence, made from the map."""
    if not any(state["questions"] for state in states.values()):
        return "Nothing here is proved yet. Take one interview in Coach mode, and Buddy fills the map from your answers."
    if not focus:
        return "Nothing is waiting. Try an interview one level harder."
    first = focus[0]
    state, label = states[first["concept"]], concepts.label(first["concept"])
    good = next((family for family, result in state["families"].items() if result == "good" and family in _WELL), None)
    if good and first["family"] in _GAP and state["families"].get(first["family"]) != "good":
        return f"You {_WELL[good].format(label)}. {_GAP[first['family']]} is the gap."
    kind = concepts.FAMILIES.get(first["family"])
    return f"Next: {label}{f' ({kind})' if kind else ''}. {first['reason']}".strip()


@router.get("/skills")
def get_skills(role: Optional[str] = None, level: Optional[str] = None, me: int = Depends(_me)):
    from buddy.services.buddy.coach import skills

    role, level = _job(me, role, level)
    states, needs = store.states(me, role, level), concepts.job_needs(role, level)
    area_of = {concept: info["area"] for concept, info in concepts.all_concepts().items()}
    scores: dict[str, list[float]] = {}
    for event in store.events(me):
        if event["concept"] in area_of and skills.result_of(event) and event["score"] is not None:
            scores.setdefault(area_of[event["concept"]], []).append(event["score"])
    areas = []
    for area, label in concepts.areas().items():
        mine = scores.get(area) or [None]
        areas.append({"id": area, "label": label, "first": mine[0], "latest": mine[-1], "concepts": [
            {"id": concept, "label": concepts.label(concept), "must": concept in needs, "lessons": concepts.lessons(concept),
             **{key: states[concept][key] for key in ("state", "marks", "due", "families", "openFamilies", "questions", "hardest")},
             "last": _day(states[concept]["last"]), "mistakes": [{**m, "at": _day(m["at"])} for m in states[concept]["mistakes"]]}
            for concept in area_of if area_of[concept] == area]})
    return respond_raw({"role": role, "level": level, "areas": areas, "job": skills.job_progress(states, role, level),
                        "advice": _advice(states, store.focus_for(me, role, level, 3))})


@router.get("/today")
def get_today(me: int = Depends(_me)):
    role, level = store.aim_of(me)
    items = []
    if store.memory_on(me):
        states = store.states(me, role, level)
        # Only what was practised before is "waiting". The rest is the next interview's business.
        items = [{**one, "label": concepts.label(one["concept"]), "due": states[one["concept"]]["due"]}
                 for one in store.focus_for(me, role, level, 3 * DUE_SHOWN) if set(states[one["concept"]]["marks"]) & {"due", "check_again"}
                 or states[one["concept"]]["mistakes"]][:DUE_SHOWN]
    return respond_raw({"items": items, "prep": _prep_today(me)})


def _prep_today(me: int) -> Optional[dict]:
    if not feature_switches.states()[feature_switches.PRE_BUDDY]:
        return None
    try:
        from buddy.services.buddy.coach import prep

        return prep.today(me)
    except Exception:  # noqa: BLE001 - the card still shows what is due
        logger.exception("Today's Pre Buddy tasks could not be read")
        return None


# ── what Buddy remembers ─────────────────────────────────────────────────────
class CorrectBody(BaseModel):
    kind: Literal["fact", "facts", "goal", "goals", "story", "stories", "preference", "preferences"] = "fact"
    id: str = Field(max_length=36)
    text: str = Field(min_length=1, max_length=600)


_KINDS = {"facts": "fact", "goals": "goal", "stories": "story", "preferences": "preference"}


def _memory(me: int) -> dict[str, Any]:
    known = store.facts(me, old=True)
    # What a job asks for is not a memory about the person.
    return {"on": store.memory_on(me), "facts": [one for one in known if one["kind"] != "story" and one["source"] != "jd"],
            "goals": [*_plan_goal(me), *store.notes(me, "goal")], "stories": [one for one in known if one["kind"] == "story"],
            "preferences": store.notes(me, "preference"), "events": len(store.events(me))}


def _plan_goal(me: int) -> list[dict[str, Any]]:
    """The goal of the running Pre Buddy plan. It is changed there, not here."""
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy.buddy_learner import BuddyPrepPlan

    with db_session() as s:
        plan = s.scalars(select(BuddyPrepPlan).where(BuddyPrepPlan.user_id == me, BuddyPrepPlan.status == "active")
                         .order_by(BuddyPrepPlan.created_at.desc()).limit(1)).first()
    if plan is None:
        return []
    company = plan.aim.get("companyName") or plan.aim.get("company")
    parts = [rules.ROLES.get(plan.aim.get("role") or "", "Interview"), plan.aim.get("level"), f"at {company}" if company else None,
             f"interview on {plan.interview_on:%d %B %Y}".replace(" on 0", " on ") if plan.interview_on else None]
    return [{"id": plan.id, "kind": "goal", "text": ", ".join(part for part in parts if part), "data": None, "at": plan.created_at, "fromPlan": True}]


@router.get("/memory")
def get_memory(me: int = Depends(_me)):
    return respond_raw(_memory(me))


@router.get("/memory/export")
def export_memory(me: int = Depends(_me)):
    return respond_raw({"exportedAt": utc_now(), "settings": profiles.settings(me), **_memory(me), "events": store.events(me),
                        "jobs": [one for one in store.facts(me, old=True) if one["source"] == "jd"], "progress": store.progress(me)})


@router.post("/memory/correct")
def correct_memory(body: CorrectBody, me: int = Depends(_me)):
    kind = _KINDS.get(body.kind, body.kind)
    if kind in ("fact", "story"):
        return respond_raw({"id": store.correct_fact(me, body.id, body.text)})
    _delete_note(me, kind, body.id)
    return respond_raw({"id": store.add_note(me, kind, " ".join(body.text.split()))})


def _delete_note(me: int, kind: str, note_id: str) -> None:
    if note_id in [one["id"] for one in _plan_goal(me)]:
        raise UnprocessableEntityError("This goal comes from your Pre Buddy plan. Change it there.")
    if note_id not in [one["id"] for one in store.notes(me, kind)] or not store.delete_note(me, note_id):
        raise NotFoundError("Buddy doesn't have this any more.")


@router.delete("/memory/{kind}/{itemId}")
def delete_memory(kind: str, itemId: str, me: int = Depends(_me)):
    kind = _KINDS.get(kind, kind)
    if kind in ("fact", "story"):
        store.delete_fact(me, itemId)
    elif kind in _KINDS.values():
        _delete_note(me, kind, itemId)
    else:
        raise NotFoundError("Buddy doesn't have this any more.")
    return respond_raw({"id": itemId})


@router.delete("/memory")
def erase_memory(me: int = Depends(_me)):
    return respond_raw(store.forget_everything(me))


# ── practice pages ───────────────────────────────────────────────────────────
class ProgressItem(BaseModel):
    """A record of progress.ts. Fields this version doesn't know are kept as they are."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1, max_length=80)
    status: Literal["todo", "attempted", "solved"] = "todo"
    updatedAt: Optional[str] = Field(default=None, max_length=40)
    firstSolvedAt: Optional[str] = Field(default=None, max_length=40)
    hints: Optional[int] = Field(default=None, ge=0, le=20)
    solutionOpened: Optional[bool] = None
    deleted: Optional[bool] = None


class ProgressBody(BaseModel):
    items: list[ProgressItem] = Field(max_length=2000)
    fromBrowser: bool = False     # the one copy of what the browser had
    done: bool = False            # that was the last part: the browser's copy is never read again


class LessonBody(BaseModel):
    page: str = Field(max_length=60)
    minutes: float = Field(default=0, ge=0, le=1440)


@router.get("/progress")
def get_progress(me: int = Depends(_me)):
    return respond_raw({"items": store.progress(me)})


@router.post("/progress")
def post_progress(body: ProgressBody, me: int = Depends(_me)):
    saved = store.save_progress(me, [item.model_dump(exclude_none=True) for item in body.items], body.fromBrowser)
    if body.fromBrowser and body.done and not profiles.settings(me)["browserCopied"]:
        profiles.save_settings(me, {"browserCopied": utc_now().isoformat() + "Z"})
    return respond_raw({"saved": saved, "browserCopied": profiles.settings(me)["browserCopied"]})


@router.post("/lesson")
def post_lesson(body: LessonBody, me: int = Depends(_me)):
    return respond_raw({"saved": store.read_lesson(me, body.page, body.minutes)})


# ── the wrong profile was chosen ─────────────────────────────────────────────
class MoveBody(BaseModel):
    userId: int


@router.post("/interviews/{sessionId}/move")
def move_interview(sessionId: SessionId, body: MoveBody, user: dict = Depends(get_current_user)):
    _need_choice(user)
    if body.userId not in [one["userId"] for one in profiles.listing()]:
        raise NotFoundError("This profile no longer exists.")
    return respond_raw({"events": store.move_interview(sessionId, body.userId, owner=require_user_id(user))})
