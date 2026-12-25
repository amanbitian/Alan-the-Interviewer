"""The code editor of a blueprint interview: the coding stage that is open now, saved code, test runs."""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import func, select

from buddy.db import db_session
from buddy.errors import BadRequestError, UnprocessableEntityError
from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewState
from buddy.tech import problem_bank
from buddy.tech.config import tech_config
from buddy.tech.models import BuddyCodeRun, BuddyCodeSnapshot
from buddy.tech.sandbox import RunResult, Sandbox


def _stage(session_id: str) -> Optional[dict]:
    from buddy.services.buddy.blueprint.live import all_stages

    with db_session() as s:
        row = s.execute(
            select(BuddyInterviewPlan.plan_json, BuddyInterviewState.stage_idx)
            .join(BuddyInterviewState, BuddyInterviewState.session_id == BuddyInterviewPlan.session_id)
            .where(BuddyInterviewPlan.session_id == session_id)).one_or_none()
    if row is None:
        return None
    return all_stages(row[0])[row[1]]


def _open_stage(session_id: str) -> Optional[dict]:
    stage = _stage(session_id)
    return stage if stage and stage["section"] == "coding" else None


def latest(session_id: str, stage: dict) -> dict:
    """The code as last saved and the last visible run."""
    with db_session() as s:
        code = s.scalars(select(BuddyCodeSnapshot).where(
            BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == stage["id"])
            .order_by(BuddyCodeSnapshot.seq.desc()).limit(1)).first()
        run = s.scalars(select(BuddyCodeRun).where(
            BuddyCodeRun.session_id == session_id, BuddyCodeRun.section_id == stage["id"], BuddyCodeRun.kind == "visible")
            .order_by(BuddyCodeRun.created_at.desc()).limit(1)).first()
    return {"language": code.language if code else "python", "code": code.code if code else "",
            "lastRun": {"passed": run.passed, "total": run.total, "error": run.error, "cases": run.results} if run else None}


def view(session_id: str) -> dict[str, Any]:
    now = _stage(session_id)
    section = now["section"] if now else None      # the room cuts in on long answers only in talk sections
    stage = now if section == "coding" else None
    problem = problem_bank.load_problem(stage["payload"]["problemId"]) if stage else None
    if problem is None:
        return {"active": False, "section": section, "problem": None, "language": "python", "code": "", "lastRun": None}
    public = problem_bank.public_problem(problem)
    saved = latest(session_id, stage)
    language = saved["language"] if saved["code"] else public["languages"][0]
    return {"active": True, "section": section, **saved, "language": language, "problem": {
        key: public[key] for key in ("id", "title", "statement", "constraints", "examples", "functionName", "params",
                                     "languages", "starterCode", "schema")}}


def _coding_stage(session_id: str, language: str, code: str, problem_id: Optional[str]) -> tuple[dict, dict]:
    stage = _open_stage(session_id)
    # A save sent just as Buddy moves on must not land on the next problem.
    if stage is None or problem_id not in (None, stage["payload"]["problemId"]):
        raise UnprocessableEntityError("The coding question has ended.")
    problem = problem_bank.load_problem(stage["payload"]["problemId"])
    if language not in problem_bank.problem_languages(problem):
        raise BadRequestError("This question can't be answered in that language.")
    if len(code.encode()) > tech_config().max_code_bytes:
        raise BadRequestError("The code is too large.")
    return stage, problem


def _store(session_id: str, stage: dict, language: str, code: str, reason: str) -> int:
    from buddy.locks import held

    with held(f"blueprint-code:{session_id}", wait_s=10, lease_s=30), db_session() as s:
        seq = (s.scalar(select(func.max(BuddyCodeSnapshot.seq)).where(
            BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == stage["id"])) or 0) + 1
        s.add(BuddyCodeSnapshot(session_id=session_id, section_id=stage["id"], seq=seq, language=language, code=code, reason=reason))
    return seq


def save(session_id: str, language: str, code: str, problem_id: Optional[str] = None) -> dict:
    stage, _ = _coding_stage(session_id, language, code, problem_id)
    if latest(session_id, stage)["code"] != code:
        _store(session_id, stage, language, code, "debounce")
    return {"ok": True}


def _execute(problem: dict, language: str, code: str, *, visible: bool) -> tuple[RunResult, list]:
    tests = problem_bank.load_tests(problem["id"], visible=visible, version=problem.get("testsVersion"))
    config = tech_config()
    return Sandbox().run(language, code, problem["signature"], tests,
                         config.visible_timeout_s if visible else config.hidden_timeout_s), tests


def _keep_run(session_id: str, stage: dict, seq: Optional[int], kind: str, language: str, result: RunResult, total: int, cases: list[dict]) -> None:
    with db_session() as s:
        s.add(BuddyCodeRun(session_id=session_id, section_id=stage["id"], snapshot_seq=seq, kind=kind, language=language,
                           passed=result.passed, failed=max(0, total - result.passed), total=total,
                           pass_rate=result.passed / total if total else 0, results=cases, error_kind=result.error_kind,
                           error=result.error, runtime_ms=result.runtime_ms))


def run(session_id: str, language: str, code: str, problem_id: Optional[str] = None) -> dict:
    stage, problem = _coding_stage(session_id, language, code, problem_id)
    seq = _store(session_id, stage, language, code, "run")
    result, tests = _execute(problem, language, code, visible=True)
    if result.error_kind == "sandbox_error":
        return {"passed": 0, "total": len(tests), "error": result.error, "cases": []}
    by_index = {case.idx: case for case in result.results}
    cases = [{"name": f"Test {number}", "passed": bool(done and done.passed), "input": test.args, "expected": test.expected,
              "actual": done.actual if done else None, "error": done.error if done else None}
             for number, test in enumerate(tests, 1) for done in [by_index.get(test.idx)]]
    _keep_run(session_id, stage, seq, "visible", language, result, len(tests), cases)
    return {"passed": result.passed, "total": len(tests), "error": result.error, "cases": cases}


def record(session_id: str, stage: dict) -> Optional[dict]:
    """What the scorer gets: the final code with every test run once more, hidden ones included."""
    saved = latest(session_id, stage)
    if not saved["code"].strip():
        return None
    problem = problem_bank.load_problem(stage["payload"]["problemId"])
    out = {"language": saved["language"], "code": saved["code"], "runs": 0}
    with db_session() as s:
        out["runs"] = s.scalar(select(func.count()).select_from(BuddyCodeRun).where(
            BuddyCodeRun.session_id == session_id, BuddyCodeRun.section_id == stage["id"], BuddyCodeRun.kind == "visible"))
    for name, visible in (("visible", True), ("hidden", False)):
        result, tests = _execute(problem, saved["language"], saved["code"], visible=visible)
        # A runner that is down says nothing about the code.
        known = result.error_kind != "sandbox_error"
        out[f"{name}Passed"], out[f"{name}Total"] = (result.passed, len(tests)) if known else (None, None)
        if known and not visible:
            _keep_run(session_id, stage, None, "hidden", saved["language"], result, len(tests), [])
    return out
