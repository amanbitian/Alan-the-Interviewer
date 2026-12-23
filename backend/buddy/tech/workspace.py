"""Shared-editor service: code snapshots, visible test runs, the background
code observer.

Nothing here touches the brain's state row: snapshots and runs go to their
own tables, which TechBrain reads (`load_activity`) when it needs them. So
editor traffic can never race a candidate turn.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError

from buddy.container import Container
from buddy.db import db_session
from buddy.errors import BadRequestError, TooManyRequestsError, UnprocessableEntityError
from buddy.tech import problem_bank
from buddy.tech.config import tech_config
from buddy.tech.constants import CODE_SECTIONS, LANGUAGES
from buddy.tech.llm import call_json, clean_text
from buddy.tech.models import BuddyCodeRun, BuddyCodeSnapshot, BuddyTechSection
from buddy.tech.plan import load_tech_plan
from buddy.tech.sandbox import Sandbox

logger = logging.getLogger("buddy.tech.workspace")

MIN_RUN_GAP_S = 1.5
OBSERVER_SCHEMA = {
    "type": "object",
    "properties": {
        "progress": {"type": "number"},
        "approachDetected": {"type": ["string", "null"]},
        "complexityEstimate": {"type": ["string", "null"]},
        "bugSuspects": {"type": "array", "items": {"type": "string"}},
        "stuck": {"type": "boolean"},
        "pastedSuspected": {"type": "boolean"},
        "notes": {"type": "string"},
    },
    "required": ["progress", "stuck"],
}


class TechWorkspace:
    def __init__(self) -> None:
        self.sandbox = Sandbox()
        self._last_run: dict[str, float] = {}
        self._run_lock = threading.Lock()
        self._observer_busy: set[str] = set()
        self._observer_lock = threading.Lock()
        # Snapshot numbering is `latest + 1`; one writer per section at a time
        # (the unique index on (session, section, seq) backs this up).
        self._snapshot_locks: dict[str, threading.Lock] = {}
        self._snapshot_locks_guard = threading.Lock()

    # ── guards ────────────────────────────────────────────────────────────
    def _current_code_section(self, session_id: str, user_id: int, section_id: Optional[str]) -> tuple[Any, dict, dict]:
        from buddy.services.buddy.session_service import SessionService
        from buddy.services.buddy.types.enums import SessionStatus
        from buddy.tech.brain import TechBrain

        session = Container.get(SessionService).load_for_candidate(session_id, user_id)
        if session.status != SessionStatus.IN_PROGRESS.value:
            raise UnprocessableEntityError(f"Cannot use the editor while the session is {session.status}")
        plan = load_tech_plan(session_id)
        state = Container.get(TechBrain).public_state(session_id, plan=plan)
        current = state["current"]
        if not current["editor"]:
            raise UnprocessableEntityError("The current section has no code editor")
        if section_id and section_id != current["sectionId"]:
            raise UnprocessableEntityError("That section has ended")
        section = plan["sections"][current["index"]]
        return session, plan, section

    # ── snapshots ─────────────────────────────────────────────────────────
    def save_snapshot(
        self,
        session_id: str,
        user_id: int,
        *,
        section_id: Optional[str],
        language: str,
        code: str,
        paste_chars: int = 0,
        keystrokes: int = 0,
        reason: str = "debounce",
    ) -> dict[str, Any]:
        if language not in LANGUAGES:
            raise BadRequestError(f"language must be one of {', '.join(LANGUAGES)}")
        if len(code.encode()) > tech_config().max_code_bytes:
            raise BadRequestError("code is too large")
        _, plan, section = self._current_code_section(session_id, user_id, section_id)
        _check_language(plan, section, language)
        return self._insert_snapshot(session_id, section, language, code, paste_chars, keystrokes, reason)

    def _insert_snapshot(
        self, session_id: str, section: dict, language: str, code: str, paste_chars: int, keystrokes: int, reason: str
    ) -> dict[str, Any]:
        sid = section["sectionId"]
        with self._snapshot_locks_guard:
            lock = self._snapshot_locks.setdefault(f"{session_id}:{sid}", threading.Lock())
        with lock:
            for attempt in range(3):
                try:
                    return self._insert_snapshot_once(session_id, section, language, code, paste_chars, keystrokes, reason)
                except IntegrityError:
                    # Another process took this number first; read the latest again.
                    if attempt == 2:
                        raise
        raise AssertionError("unreachable")

    def _insert_snapshot_once(
        self, session_id: str, section: dict, language: str, code: str, paste_chars: int, keystrokes: int, reason: str
    ) -> dict[str, Any]:
        sid = section["sectionId"]
        with db_session() as s:
            prev = s.scalars(
                select(BuddyCodeSnapshot)
                .where(BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == sid)
                .order_by(desc(BuddyCodeSnapshot.seq)).limit(1)
            ).first()
            if prev is not None and prev.code == code and prev.language == language and reason == "debounce":
                return {"seq": prev.seq, "stored": False}
            seq = (prev.seq + 1) if prev is not None else 1
            changed = _changed_chars(prev.code if prev is not None else "", code)
            snap = BuddyCodeSnapshot(
                session_id=session_id, section_id=sid, seq=seq, language=language, code=code, reason=reason,
                chars_added=changed, paste_chars=max(0, int(paste_chars or 0)), keystrokes=max(0, int(keystrokes or 0)),
            )
            s.add(snap)
            row = s.scalars(
                select(BuddyTechSection).where(BuddyTechSection.session_id == session_id, BuddyTechSection.section_id == sid).limit(1)
            ).first()
            if row is not None and row.language != language:
                row.language = language
        cfg = tech_config()
        if cfg.observer_llm and seq % max(1, cfg.observer_every_n_snapshots) == 0 and changed > 0:
            self._observe_async(session_id, section, seq)
        return {"seq": seq, "stored": True}

    # ── runs ──────────────────────────────────────────────────────────────
    def run_visible(self, session_id: str, user_id: int, *, section_id: Optional[str], language: str, code: str) -> dict[str, Any]:
        if language not in LANGUAGES:
            raise BadRequestError(f"language must be one of {', '.join(LANGUAGES)}")
        if len(code.encode()) > tech_config().max_code_bytes:
            raise BadRequestError("code is too large")
        _, plan, section = self._current_code_section(session_id, user_id, section_id)
        _check_language(plan, section, language)
        now = time.monotonic()
        with self._run_lock:
            previous = self._last_run.get(session_id)
            if previous is not None and now - previous < MIN_RUN_GAP_S:
                raise TooManyRequestsError("Please wait a moment before running again.")
            # Only recent entries matter; do not retain every historical session.
            self._last_run = {sid: at for sid, at in self._last_run.items() if now - at < MIN_RUN_GAP_S}
            self._last_run[session_id] = now
        snap = self._insert_snapshot(session_id, section, language, code, 0, 0, "run")
        problem = problem_bank.section_problem(section) or {}   # the pinned snapshot when there is one
        tests = problem_bank.load_tests(problem["id"], visible=True, version=problem.get("testsVersion"))
        result = self.sandbox.run(language, code, problem.get("signature", {}), tests, tech_config().visible_timeout_s)
        with db_session() as s:
            s.add(
                BuddyCodeRun(
                    session_id=session_id, section_id=section["sectionId"], snapshot_seq=snap["seq"], kind="visible",
                    language=language, passed=result.passed, failed=result.failed, total=result.total,
                    pass_rate=result.pass_rate, results=[_case_view(c) for c in result.results],
                    error_kind=result.error_kind, error=result.error, runtime_ms=result.runtime_ms,
                )
            )
        return {
            "passed": result.passed,
            "failed": result.failed,
            "total": result.total,
            "errorKind": result.error_kind,
            "error": result.error,
            "runtimeMs": result.runtime_ms,
            "results": [_case_view(c) for c in result.results],
        }

    # ── observer ──────────────────────────────────────────────────────────
    def _observe_async(self, session_id: str, section: dict, seq: int) -> None:
        with self._observer_lock:
            if session_id in self._observer_busy:
                return
            self._observer_busy.add(session_id)

        def run() -> None:
            try:
                self.observe(session_id, section, seq)
            except Exception:  # noqa: BLE001
                logger.exception("[TechObserver] failed")
            finally:
                with self._observer_lock:
                    self._observer_busy.discard(session_id)

        threading.Thread(target=run, name="buddy-tech-observer", daemon=True).start()

    def observe(self, session_id: str, section: dict, seq: int) -> Optional[dict[str, Any]]:
        problem = problem_bank.section_problem(section) or {}
        with db_session() as s:
            snap = s.scalars(
                select(BuddyCodeSnapshot).where(
                    BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == section["sectionId"], BuddyCodeSnapshot.seq == seq
                )
            ).first()
            last_run = s.scalars(
                select(BuddyCodeRun)
                .where(BuddyCodeRun.session_id == session_id, BuddyCodeRun.section_id == section["sectionId"])
                .order_by(desc(BuddyCodeRun.created_at)).limit(1)
            ).first()
        if snap is None:
            return None
        res = call_json(
            prompt_key="tech_observer", call_type="tech_observer",
            payload={
                "problem": {"title": problem.get("title"), "statement": problem.get("statement"), "optimalComplexity": problem.get("optimalComplexity")},
                "language": snap.language,
                "code": snap.code[-6000:],
                "lastRun": {"passed": last_run.passed, "failed": last_run.failed, "total": last_run.total, "error": last_run.error} if last_run else None,
            },
            session_id=session_id, track_challenge_id=None, max_tokens=200, schema=OBSERVER_SCHEMA,
        )
        if res is None:
            return None
        d = res.data
        obs = {
            "progress": max(0.0, min(1.0, float(d.get("progress") or 0))),
            "approachDetected": clean_text(d.get("approachDetected"), 8) or None,
            "complexityEstimate": clean_text(d.get("complexityEstimate"), 8) or None,
            "bugSuspects": [clean_text(b, 14) for b in (d.get("bugSuspects") or [])[:3] if b],
            "stuck": bool(d.get("stuck")),
            "pastedSuspected": bool(d.get("pastedSuspected")),
            "notes": clean_text(d.get("notes"), 30),
            "model": res.model,
        }
        with db_session() as s:
            row = s.scalars(
                select(BuddyCodeSnapshot).where(
                    BuddyCodeSnapshot.session_id == session_id, BuddyCodeSnapshot.section_id == section["sectionId"], BuddyCodeSnapshot.seq == seq
                )
            ).first()
            if row is not None:
                row.observer = obs
        return obs


def _check_language(plan: dict, section: dict, language: str) -> None:
    from buddy.tech.brain import section_languages

    allowed = section_languages(plan, problem_bank.section_problem(section))
    if language not in allowed:
        raise BadRequestError(f"This problem is answered in {', '.join(allowed)}")


def _changed_chars(before: str, after: str) -> int:
    """Characters changed between two versions (cheap: common prefix/suffix)."""
    if before == after:
        return 0
    i = 0
    n = min(len(before), len(after))
    while i < n and before[i] == after[i]:
        i += 1
    j = 0
    while j < n - i and before[-1 - j] == after[-1 - j]:
        j += 1
    return max(len(before) - i - j, len(after) - i - j)


def _case_view(c: Any) -> dict[str, Any]:
    return {
        "idx": c.idx, "passed": c.passed, "category": c.category, "visible": c.visible,
        "runtimeMs": round(c.runtime_ms, 2), "error": c.error, "args": c.args, "expected": c.expected,
        "actual": c.actual, "stdout": c.stdout,
    }


def snapshot_count(session_id: str) -> int:
    with db_session() as s:
        return int(s.scalar(select(func.count()).select_from(BuddyCodeSnapshot).where(BuddyCodeSnapshot.session_id == session_id)) or 0)


def is_code_section(section: dict) -> bool:
    return section.get("type") in CODE_SECTIONS
