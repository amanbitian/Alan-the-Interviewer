"""Buddy Tech routes.

Candidate (same auth as the other session routes):
    GET  /api/buddy/sessions/{id}/tech/state      section, phase, problem, time left, editor state
    POST /api/buddy/sessions/{id}/tech/tick       code-loop heartbeat → maybe a Buddy turn
    POST /api/buddy/sessions/{id}/tech/snapshot   debounced code snapshot
    POST /api/buddy/sessions/{id}/tech/run        run the visible tests
    POST /api/buddy/sessions/{id}/tech/hint       "Ask for a hint" button

Reviewer / admin:
    GET  /api/buddy/review/sessions/{id}/tech     score card, code replay, runs, hints
    GET  /api/admin/tech/problems                problem bank list
    GET  /api/admin/tech/problems/{pid}          one problem incl. tests and reference
    PUT  /api/admin/tech/problems/{pid}          create / replace (validated)
    POST /api/admin/tech/problems/{pid}/verify   run the reference solution against every test
    POST /api/admin/tech/problems/{pid}/status   approve / retire / draft
    GET  /api/admin/tech/config                  presets, levels, rubric — for the challenge editor
"""
from __future__ import annotations

from typing import Annotated, Any, Optional

from fastapi import APIRouter, Body, Depends, Path
from pydantic import BaseModel, Field
from sqlalchemy import select

from buddy.api.auth import get_current_user, require_admin
from buddy.api.common import require_user_id, respond_raw
from buddy.api.schemas._types import UUID_PATTERN
from buddy.container import Container
from buddy.db import db_session
from buddy.errors import BadRequestError, NotFoundError

router = APIRouter(prefix="/api", tags=["BuddyTech"])
SessionId = Annotated[str, Path(pattern=UUID_PATTERN)]


class TickBody(BaseModel):
    typing: bool = False
    speaking: bool = False
    alanSpeaking: bool = False
    lastTypingAt: Optional[int] = None
    lastSpeechAt: Optional[int] = None


class SnapshotBody(BaseModel):
    sectionId: Optional[str] = None
    language: str
    code: str = Field(default="", max_length=120_000)
    pasteChars: int = 0
    keystrokes: int = 0
    reason: str = "debounce"


class RunBody(BaseModel):
    sectionId: Optional[str] = None
    language: str
    code: str = Field(default="", max_length=120_000)


class StatusBody(BaseModel):
    status: str


def _brain():
    from buddy.tech.brain import TechBrain

    return Container.get(TechBrain)


def _workspace():
    from buddy.tech.workspace import TechWorkspace

    return Container.get(TechWorkspace)


def _assert_tech(session_id: str, user_id: Optional[int] = None):
    from buddy.models.buddy import BuddyInterviewSession
    from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
    if session is None or (user_id is not None and session.user_id != user_id):
        raise NotFoundError("Session not found")
    if session.interview_type != BUDDY_TECH_INTERVIEW_TYPE:
        raise BadRequestError("This session is not a technical interview")
    return session


# ── candidate ────────────────────────────────────────────────────────────────
@router.get("/buddy/sessions/{sessionId}/tech/state")
def tech_state(sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    _assert_tech(sessionId, user_id)
    return respond_raw(_brain().public_state(sessionId))


@router.post("/buddy/sessions/{sessionId}/tech/tick")
def tech_tick(sessionId: SessionId, body: Optional[TickBody] = Body(None), user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    _assert_tech(sessionId, user_id)
    return respond_raw(_brain().tick(sessionId, user_id, (body or TickBody()).model_dump()))


@router.post("/buddy/sessions/{sessionId}/tech/snapshot")
def tech_snapshot(sessionId: SessionId, body: SnapshotBody = Body(...), user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    _assert_tech(sessionId, user_id)
    reason = body.reason if body.reason in ("debounce", "language", "final") else "debounce"
    return respond_raw(
        _workspace().save_snapshot(
            sessionId, user_id, section_id=body.sectionId, language=body.language, code=body.code,
            paste_chars=body.pasteChars, keystrokes=body.keystrokes, reason=reason,
        )
    )


@router.post("/buddy/sessions/{sessionId}/tech/run")
def tech_run(sessionId: SessionId, body: RunBody = Body(...), user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    _assert_tech(sessionId, user_id)
    return respond_raw(_workspace().run_visible(sessionId, user_id, section_id=body.sectionId, language=body.language, code=body.code))


@router.post("/buddy/sessions/{sessionId}/tech/hint")
def tech_hint(sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    _assert_tech(sessionId, user_id)
    return respond_raw(_brain().request_hint(sessionId, user_id))


@router.post("/buddy/sessions/{sessionId}/tech/done")
def tech_done(sessionId: SessionId, user: dict = Depends(get_current_user)):
    user_id = require_user_id(user)
    _assert_tech(sessionId, user_id)
    return respond_raw(_brain().request_done(sessionId, user_id))


# ── reviewer ─────────────────────────────────────────────────────────────────
@router.get("/buddy/review/sessions/{sessionId}/tech")
def review_tech(sessionId: SessionId, user: dict = Depends(require_admin)):
    from buddy.tech.review import review_payload

    _assert_tech(sessionId)
    return respond_raw(review_payload(sessionId))


# ── admin: problem bank ──────────────────────────────────────────────────────
@router.get("/admin/tech/problems")
def list_problems(user: dict = Depends(require_admin)):
    from buddy.tech.problem_bank import list_problems as _list

    return respond_raw([{k: v for k, v in p.items() if k != "referenceSolution"} for p in _list(include_retired=True)])


@router.get("/admin/tech/problems/{problemId}")
def get_problem(problemId: str, user: dict = Depends(require_admin)):
    from buddy.tech.models import TechProblemTest
    from buddy.tech.problem_bank import load_problem

    problem = load_problem(problemId)
    if problem is None:
        raise NotFoundError("Problem not found")
    with db_session() as s:
        tests = s.scalars(select(TechProblemTest).where(TechProblemTest.problem_id == problemId).order_by(TechProblemTest.idx)).all()
        problem["tests"] = [
            {"idx": t.idx, "args": _preview(t.args), "expected": _preview(t.expected), "visible": t.visible, "category": t.category, "weight": float(t.weight)}
            for t in tests
        ]
    return respond_raw(problem)


@router.put("/admin/tech/problems/{problemId}")
def put_problem(problemId: str, body: dict[str, Any] = Body(...), user: dict = Depends(require_admin)):
    from buddy.tech.problem_bank import load_problem, upsert_problem

    entry = _from_api(body)
    entry["id"] = problemId
    entry["extra"] = {**(entry.get("extra") or {}), "source": "admin"}
    try:
        upsert_problem(entry, replace_tests=bool(entry.get("tests")) or entry.get("kind", "coding") != "coding")
    except ValueError as err:
        raise BadRequestError(str(err)) from err
    return respond_raw(load_problem(problemId))


@router.post("/admin/tech/problems/{problemId}/verify")
def verify_problem(problemId: str, user: dict = Depends(require_admin)):
    from buddy.tech.config import tech_config
    from buddy.tech.problem_bank import load_problem, load_tests
    from buddy.tech.sandbox import Sandbox

    problem = load_problem(problemId)
    if problem is None:
        raise NotFoundError("Problem not found")
    if problem["kind"] != "coding":
        return respond_raw({"ok": True, "note": "Only coding problems have tests."})
    out = {}
    sandbox = Sandbox()
    for language in ("python", "javascript"):
        code = (problem.get("referenceSolution") or {}).get(language)
        if not code:
            continue
        r = sandbox.run(language, code, problem["signature"], load_tests(problemId), tech_config().hidden_timeout_s)
        out[language] = {"passed": r.passed, "total": r.total, "errorKind": r.error_kind, "error": r.error, "runtimeMs": r.runtime_ms}
    return respond_raw({"ok": all(v["passed"] == v["total"] for v in out.values()), "results": out})


@router.post("/admin/tech/problems/{problemId}/status")
def set_status(problemId: str, body: StatusBody = Body(...), user: dict = Depends(require_admin)):
    from buddy.tech.models import TechProblem

    if body.status not in ("draft", "approved", "retired"):
        raise BadRequestError("status must be draft, approved or retired")
    with db_session() as s:
        row = s.get(TechProblem, problemId)
        if row is None:
            raise NotFoundError("Problem not found")
        row.status = body.status
    return respond_raw({"id": problemId, "status": body.status})


@router.get("/admin/tech/config")
def tech_config_reference(user: dict = Depends(require_admin)):
    from buddy.tech import constants as c

    return respond_raw({
        "levels": [{"id": lvl, "label": c.LEVEL_LABELS[lvl], "difficulty": c.LEVEL_DIFFICULTY[lvl][0]} for lvl in c.LEVELS],
        "formats": c.FORMAT_PRESETS,
        "languages": list(c.LANGUAGES),
        "sectionKinds": list(c.SECTION_KINDS),
        "hintPenalty": c.DEFAULT_HINT_PENALTY,
        "barTable": c.BAR_TABLE,
        "example": {
            "technical_interview": {
                "format": "coding",
                "target_level": "L4",
                "languages": ["python", "javascript"],
                "tech_policy": {"hint_penalty": {"nudge": 0, "direction": 0.25, "concrete": 0.75, "solution_reveal": 1.5}},
                "candidate_feedback": False,
            }
        },
    })


def _preview(value: Any, limit: int = 400) -> Any:
    import json

    text = json.dumps(value)
    return value if len(text) <= limit else text[:limit] + f"… ({len(text)} chars)"


def _from_api(body: dict[str, Any]) -> dict[str, Any]:
    """Accept both camelCase (API) and snake_case (bank file) keys."""
    mapping = {
        "expectedMinutes": "expected_minutes", "optimalComplexity": "optimal_complexity", "hintLadder": "hint_ladder",
        "followUps": "follow_ups", "rubricAnchors": "rubric_anchors", "starterCode": "starter_code",
        "referenceSolution": "reference_solution",
    }
    return {mapping.get(k, k): v for k, v in body.items()}
