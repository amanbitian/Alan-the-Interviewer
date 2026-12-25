"""Local addition: the blueprint interviews of the start page (services/buddy/blueprint/).

    GET  /api/buddy/blueprint/options                          roles, companies, sections, topics and question counts
    GET  /api/buddy/blueprint/counts?company=                  how many of a company's problems are in the bank
    POST /api/buddy/blueprint/preview                          checks a setup and shows the plan, without a model
    POST /api/buddy/blueprint/interviews                       starts or books an interview
    GET  /api/buddy/blueprint/upcoming                         booked interviews
    POST /api/buddy/blueprint/interviews/{id}/reschedule       another start time, or none
    POST /api/buddy/blueprint/interviews/{id}/cancel
    POST /api/buddy/blueprint/interviews/{id}/extra-round      5 minutes on the skill that decided a borderline result
    GET  /api/buddy/blueprint/progress                         the results so far
    GET  /api/buddy/blueprint/preflight                        is everything an interview needs running?
    GET  /api/buddy/mock-interviews/{id}/workspace             the code editor, and .../run and .../save
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from buddy.api.auth import get_current_user
from buddy.api.buddy_sessions import SessionId, service
from buddy.api.common import require_user_id, respond_raw
from buddy.errors import BadRequestError
from buddy.services.buddy import feature_switches
from buddy.services.buddy.blueprint import builder, coding_bank, design_bank, inputs, packs, preflight, rules, sessions, workspace
from buddy.services.buddy.mock_interview import create_mock

router = APIRouter(prefix="/api/buddy")


class SectionChoice(BaseModel):
    section: Literal["coding", "design", "case_study", "projects", "skills", "behaviour"]
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    choice: Optional[str] = Field(default=None, max_length=80)


class Focus(BaseModel):
    """One question the skill map or Pre Buddy wants asked."""

    concept: str = Field(max_length=60)
    family: str = Field(default="", max_length=20)
    reason: str = Field(default="", max_length=200)


class Setup(BaseModel):
    mode: Literal["practice", "hiring"] = "practice"
    inputCase: Literal["resume", "resume_jd", "role", "jd"]
    resumeText: str = Field(default="", max_length=60_000)
    jdText: str = Field(default="", max_length=60_000)
    role: str = Field(default="other", max_length=40)
    roleTitle: str = Field(default="", max_length=120)
    topic: str = Field(default="", max_length=200)
    level: Literal["junior", "mid", "senior"] = "mid"
    company: Optional[str] = Field(default=None, max_length=40)
    companyName: str = Field(default="", max_length=80)
    companyGroup: str = Field(default="", max_length=20)
    durationMinutes: Literal[15, 30, 45, 60, 90] = 45
    questionSource: Literal["company", "random", "blind75", "blind150", "topics"] = "random"
    codingTopics: list[str] = Field(default_factory=list, max_length=20)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    sections: list[SectionChoice] = Field(default_factory=list, max_length=6)
    interviewMode: Literal["learn", "coach", "real"] = "coach"
    interviewerStyle: Literal["", "mentor", "senior", "sceptic", "manager"] = ""
    noMemory: bool = False
    focus: list[Focus] = Field(default_factory=list, max_length=16)
    prepTask: str = Field(default="", max_length=60)      # the Pre Buddy task this interview belongs to


class PreviewBody(BaseModel):
    setup: Setup


class CreateBody(PreviewBody):
    launchId: UUID
    consentSigned: bool
    startAt: Optional[datetime] = None


class TimeBody(BaseModel):
    startAt: Optional[datetime] = None


class LaunchBody(BaseModel):
    launchId: UUID


class CodeBody(BaseModel):
    language: Literal["python", "javascript", "sql"]
    code: str = Field(max_length=100_000)
    problemId: Optional[str] = Field(default=None, max_length=80)


def _hiring_allowed(setup: dict) -> list[dict]:
    if setup["mode"] == "hiring" and not feature_switches.states()[feature_switches.BLUEPRINT_HIRING]:
        return [{"field": "mode", "message": "Hiring mode is switched off. Use practice mode."}]
    return []


# ── the start page ───────────────────────────────────────────────────────────
@router.get("/blueprint/options")
def options(user: dict = Depends(get_current_user)):
    named = lambda names: [{"key": key, "label": label} for key, label in names.items()]  # noqa: E731
    companies = []
    for key, info in packs.load()["companies"].items():
        pack = packs.pack_for(key, None)
        companies.append({"key": key, "label": info["name"], "group": info["group"], "style": info["style"], "aiRule": pack["aiRule"]})
    return respond_raw({
        "roles": named(rules.ROLES), "companies": companies, "groups": named(rules.GROUPS),
        "sections": [{"key": key, "label": label, "minMinutes": rules.MIN_MINUTES[key], "help": rules.SECTION_HELP[key]}
                     for key, label in rules.SECTIONS.items()],
        "topics": named(rules.CODING_TOPICS), "caseTypes": named(rules.CASE_TYPES),
        "counts": {source: coding_bank.counts(source) for source in ("random", "blind75", "blind150")},
        "designTopics": [{"id": item["id"], "label": item["label"]} for item in design_bank.topics()],
        "durations": list(rules.DURATIONS), "hiring": feature_switches.states()[feature_switches.BLUEPRINT_HIRING],
    })


@router.get("/blueprint/counts")
def counts(company: str, user: dict = Depends(get_current_user)):
    return respond_raw(coding_bank.counts("company", company))


@router.post("/blueprint/preview")
def preview(body: PreviewBody, user: dict = Depends(get_current_user)):
    setup = body.setup.model_dump()
    checked = inputs.check(setup)
    out: dict[str, Any] = {
        "errors": [*checked["errors"], *_hiring_allowed(setup)], "warnings": checked["warnings"], "sections": [],
        "suggested": builder.suggest_sections(setup), "dropped": [], "basis": None, "style": "",
        "totalMinutes": setup["durationMinutes"], "roleGuess": inputs.guess_role(setup), "levelNeeded": rules.LEVEL_NEEDED[setup["level"]],
    }
    if not checked["errors"]:
        plan = builder.build(setup)
        # The parts of one design or case question count as one question.
        questions = Counter(section for section, _ in {(stage["section"], stage["group"]) for stage in plan["stages"]})
        out["sections"] = [{**part, "label": rules.SECTIONS[part["section"]], "questions": questions[part["section"]]}
                           for part in plan["frozen"]["sections"]]
        out["dropped"] = [{**part, "label": rules.SECTIONS.get(part["section"], part["section"])} for part in plan["dropped"]]
        out["warnings"] = list(dict.fromkeys([*out["warnings"], *plan["notes"]]))
        out.update(basis={"label": plan["basis"]["label"], "sources": plan["basis"]["sources"]}, style=plan["style"]["text"])
    return respond_raw(out)


@router.post("/blueprint/interviews")
def create(body: CreateBody, user: dict = Depends(get_current_user)):
    if not body.consentSigned:
        raise BadRequestError("Consent is required to start the interview.")
    setup = body.setup.model_dump()
    errors = [*inputs.check(setup)["errors"], *_hiring_allowed(setup)]
    if errors:
        raise BadRequestError(errors[0]["message"], {"errors": errors})
    start = sessions.checked_start(body.startAt)
    sessions.use_memory(require_user_id(user), setup)
    saved = sessions.mock_setup(setup, builder.title_of(setup), start)
    session = create_mock(require_user_id(user), str(body.launchId), saved)
    return respond_raw({"sessionId": session.id, "warning": sessions.clash(start, setup["durationMinutes"], session.id) if start else None})


# ── booked interviews ────────────────────────────────────────────────────────
@router.get("/blueprint/upcoming")
def upcoming(user: dict = Depends(get_current_user)):
    return respond_raw(sessions.upcoming(require_user_id(user)))


@router.post("/blueprint/interviews/{sessionId}/reschedule")
def reschedule(sessionId: SessionId, body: TimeBody, user: dict = Depends(get_current_user)):
    sessions.reschedule(sessionId, require_user_id(user), sessions.checked_start(body.startAt))
    return respond_raw({"sessionId": sessionId})


@router.post("/blueprint/interviews/{sessionId}/cancel")
def cancel(sessionId: SessionId, user: dict = Depends(get_current_user)):
    sessions.cancel(sessionId, require_user_id(user))
    return respond_raw({"sessionId": sessionId})


# ── after an interview ───────────────────────────────────────────────────────
@router.post("/blueprint/interviews/{sessionId}/extra-round")
def extra_round(sessionId: SessionId, body: LaunchBody, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    setup, title = sessions.extra_round_setup(sessionId, user_id)
    return respond_raw({"sessionId": create_mock(user_id, str(body.launchId), sessions.mock_setup(setup, title, None)).id})


@router.get("/blueprint/progress")
def progress(user: dict = Depends(get_current_user)):
    return respond_raw(sessions.progress(require_user_id(user)))


@router.get("/blueprint/preflight")
def check_everything(user: dict = Depends(get_current_user)):
    return respond_raw(preflight.run())


# ── the code editor ──────────────────────────────────────────────────────────
def _own_running(session_id: str, user: dict, *, running: bool = True) -> None:
    session = service("SessionService").load_for_candidate(session_id, require_user_id(user))
    if running and session.status != "in_progress":
        raise BadRequestError("The interview is not running.")


@router.get("/mock-interviews/{sessionId}/workspace")
def get_workspace(sessionId: SessionId, user: dict = Depends(get_current_user)):
    _own_running(sessionId, user, running=False)
    return respond_raw(workspace.view(sessionId))


@router.post("/mock-interviews/{sessionId}/workspace/run")
def run_code(sessionId: SessionId, body: CodeBody, user: dict = Depends(get_current_user)):
    _own_running(sessionId, user)
    return respond_raw(workspace.run(sessionId, body.language, body.code, body.problemId))


@router.post("/mock-interviews/{sessionId}/workspace/save")
def save_code(sessionId: SessionId, body: CodeBody, user: dict = Depends(get_current_user)):
    _own_running(sessionId, user)
    return respond_raw(workspace.save(sessionId, body.language, body.code, body.problemId))
