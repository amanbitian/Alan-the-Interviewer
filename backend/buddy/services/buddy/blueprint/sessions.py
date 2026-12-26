"""Blueprint interviews as sessions: create, schedule, finish, extra round, progress.

A blueprint interview is a mock interview (same room, recording, transcript and time limit) whose
`mock_setup` is {"kind": "blueprint", topic, difficulty, durationMinutes, startAt, setup}.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from sqlalchemy import select

from buddy.db import db_session
from buddy.errors import NotFoundError, UnprocessableEntityError
from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn
from buddy.services.buddy import feature_switches
from buddy.services.buddy.blueprint import live, workspace
from buddy.services.buddy.design_interview import _call, _stage_number, spoken_request
from buddy.services.buddy.types.enums import SessionStatus, TurnRole
from buddy.timeutil import utc_now

logger = logging.getLogger(__name__)

OPENS_BEFORE = timedelta(minutes=10)
MISSED_AFTER = timedelta(minutes=15)
MAX_AHEAD = timedelta(days=90)
_TEXTS = ("resumeText", "jdText", "parentPlan")
_LIVE = SessionStatus.IN_PROGRESS.value
_WAITING = (SessionStatus.CREATED.value, SessionStatus.CONSENT_PENDING.value, SessionStatus.DEVICE_CHECK.value,
            SessionStatus.READY.value, SessionStatus.PREPARING.value)


# ── creating ─────────────────────────────────────────────────────────────────
def mock_setup(setup: dict, title: str, start_at: Optional[datetime]) -> dict:
    return {"kind": "blueprint", "topic": title[:200], "focus": "", "difficulty": setup["difficulty"],
            "durationMinutes": setup["durationMinutes"], "startAt": start_at.isoformat() if start_at else None, "setup": setup}


def public_setup(saved: dict) -> dict:
    """Without the resume and the job description: the page does not need them."""
    return {**saved, "setup": {key: value for key, value in saved["setup"].items() if key not in _TEXTS}}


def checked_start(value: Optional[datetime]) -> Optional[datetime]:
    """The start time in UTC without a zone, as the database keeps times."""
    if value is None:
        return None
    if value.tzinfo is None:
        raise UnprocessableEntityError("The start time needs a time zone.")
    start = value.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    if start < utc_now() - timedelta(minutes=1):
        raise UnprocessableEntityError("That time has already passed. Pick a later one.")
    if start > utc_now() + MAX_AHEAD:
        raise UnprocessableEntityError("Pick a time within the next 90 days.")
    return start


# ── scheduling ───────────────────────────────────────────────────────────────
def start_at(saved: Any) -> Optional[datetime]:
    value = saved.get("startAt") if isinstance(saved, dict) else None
    return datetime.fromisoformat(value) if value else None


def schedule_state(saved: Any) -> Optional[str]:
    """scheduled (too early), open or missed; None for an interview without a start time."""
    planned = start_at(saved)
    if planned is None:
        return None
    now = utc_now()
    return "scheduled" if now < planned - OPENS_BEFORE else "missed" if now > planned + MISSED_AFTER else "open"


def require_open(session: BuddyInterviewSession) -> None:
    """Called before a first start; someone who comes back to a running interview is never refused."""
    if session.status == _LIVE:
        return
    state = schedule_state(getattr(session, "mock_setup", None))
    if state == "scheduled":
        raise UnprocessableEntityError("This interview isn't open yet. You can join 10 minutes before it starts.")
    if state == "missed":
        raise UnprocessableEntityError("The start time has passed. Pick a new time to take this interview.")


def upcoming(user_id: int) -> list[dict]:
    with db_session() as s:
        rows = s.scalars(select(BuddyInterviewSession).where(
            BuddyInterviewSession.user_id == user_id, BuddyInterviewSession.interview_type == "mock_interview",
            BuddyInterviewSession.status.in_(_WAITING)).order_by(BuddyInterviewSession.created_at.desc()).limit(200)).all()
    planned = [row for row in rows if live.is_blueprint(row.mock_setup) and start_at(row.mock_setup)]
    planned.sort(key=lambda row: start_at(row.mock_setup))
    return [{"sessionId": row.id, "title": row.mock_setup["topic"], "startAt": utc_text(start_at(row.mock_setup)),
             "durationMinutes": row.mock_setup["durationMinutes"], "state": schedule_state(row.mock_setup)} for row in planned]


def utc_text(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() + "Z" if value else None


def clash(start: datetime, minutes: int, ignore: str = "") -> Optional[str]:
    """Another booked interview at the same time: both would share one GPU."""
    end = start + timedelta(minutes=minutes)
    with db_session() as s:
        rows = s.scalars(select(BuddyInterviewSession).where(
            BuddyInterviewSession.interview_type == "mock_interview", BuddyInterviewSession.status.in_((*_WAITING, _LIVE)),
            BuddyInterviewSession.id != ignore)).all()
    for row in rows:
        other = start_at(row.mock_setup) if row.status != _LIVE else row.started_at
        if other and other < end and start < other + timedelta(minutes=row.mock_setup["durationMinutes"]):
            return "Another interview is booked at that time. Two at once share the GPU, so Buddy may answer more slowly."
    return None


def _waiting(session_id: str, user_id: int, s: Any) -> BuddyInterviewSession:
    row = s.get(BuddyInterviewSession, session_id)
    if row is None or row.user_id != user_id or not live.is_blueprint(row.mock_setup):
        raise NotFoundError("Interview not found.")
    if row.status not in _WAITING:
        raise UnprocessableEntityError("This interview has already started or ended.")
    return row


def reschedule(session_id: str, user_id: int, start: Optional[datetime]) -> None:
    with db_session() as s:
        row = _waiting(session_id, user_id, s)
        row.mock_setup = {**row.mock_setup, "startAt": start.isoformat() if start else None}


def cancel(session_id: str, user_id: int) -> None:
    with db_session() as s:
        _waiting(session_id, user_id, s).status = SessionStatus.ABANDONED.value


def notes_of(session_id: str) -> list[str]:
    """What the candidate should know about the plan, such as a section left out for time."""
    with db_session() as s:
        plan = s.scalar(select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == session_id))
    return (plan or {}).get("notes") or []


def lessons_of(session_id: str, setup: dict) -> list[dict]:
    """Learn mode: the pages about the ideas of this lesson, to open next to the room."""
    from buddy.services.buddy.blueprint import report

    if not live.learn.is_learn(setup):
        return []
    with db_session() as s:
        plan = s.scalar(select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == session_id))
    found = [link for stage in (plan or {}).get("stages", []) for link in report.lesson_links({"stages": [stage], "section": stage["section"]})]
    return list({link["path"]: link for link in found}.values())[:4]


# ── the finished interview ───────────────────────────────────────────────────
def record_of(session_id: str) -> tuple[dict, list[dict]]:
    """(blueprint, what happened in each stage), the input of the scorer."""
    with db_session() as s:
        plan = s.scalar(select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == session_id))
        state = s.scalar(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id))
        turns = s.scalars(select(BuddyInterviewTurn).where(BuddyInterviewTurn.session_id == session_id)
                          .order_by(BuddyInterviewTurn.sequence_num)).all()
    stages, lines, open_number = live.all_stages(plan), {}, None
    for turn in turns:
        text = (turn.content_text or "").strip()
        if turn.role == TurnRole.INTERVIEWER.value:
            open_number = _stage_number(turn.prompt_id)
            if open_number:
                move = next((name for name in ("hint", "teach", "challenge", "follow_up", "listen", "answer", "accept")
                             if (turn.prompt_id or "").endswith(f"_{name}")), "")
                lines.setdefault(open_number, []).append({"buddy": text, "move": move})
        elif turn.role == TurnRole.CANDIDATE.value and open_number and text and spoken_request(text) is None:
            lines.setdefault(open_number, []).append({
                "answerId": turn.sequence_num, "candidate": text[:6000],
                "seconds": round(turn.answer_duration_ms / 1000, 1) if turn.answer_duration_ms else None})
    record = []
    for number, stage in enumerate(stages, 1):
        if number not in lines or stage["section"] == "closing":
            continue
        moves = [line.get("move") for line in lines[number]]
        memory = live.memory_of(state, number - 1)
        record.append({"stageId": stage["id"], "lines": lines[number], "said": memory["said"], "asked": [*memory["asked"], *memory["said"]],
                       "hints": moves.count("hint"), "explanations": moves.count("teach"),
                       "code": workspace.record(session_id, stage) if stage["section"] == "coding" else None})
    return plan, record


def wait_for_live(session_id: str, limit_s: float = 15 * 60) -> None:
    """Scoring uses the model of the live interview, so it waits while someone else is talking to Buddy."""
    until = time.monotonic() + limit_s
    while time.monotonic() < until:
        recent = utc_now() - timedelta(minutes=3)
        with db_session() as s:
            busy = s.scalar(select(BuddyInterviewTurn.id).join(
                BuddyInterviewSession, BuddyInterviewSession.id == BuddyInterviewTurn.session_id).where(
                BuddyInterviewSession.status == _LIVE, BuddyInterviewSession.id != session_id,
                BuddyInterviewTurn.created_at >= recent).limit(1))
        if busy is None:
            return
        time.sleep(5)


def asker(session_id: str) -> Callable[..., Any]:
    def ask(model: type, call_type: str, system: str, user: str, max_tokens: int) -> Any:
        wait_for_live(session_id)
        with db_session() as s:
            if s.scalar(select(BuddyInterviewSession.id).where(BuddyInterviewSession.id == session_id)) is None:
                raise NotFoundError("This interview was deleted.")
        return _call(session_id, call_type, model, system, user, max_tokens)

    return ask


def generate_feedback(session: BuddyInterviewSession) -> None:
    from buddy.services.buddy.blueprint import report as reports
    from buddy.services.buddy.blueprint import scoring
    from buddy.services.buddy.coach import store

    ask, setup = asker(session.id), session.mock_setup["setup"]
    again = feature_switches.states()[feature_switches.SECOND_LOOK]
    plan, record = record_of(session.id)
    parent_id = setup.get("extraRoundOf")
    if live.learn.is_learn(setup) and not parent_id:
        report = live.learn_report(session.id, plan, record)
    elif parent_id:
        with db_session() as s:
            before = s.scalar(select(BuddyInterviewSession.mock_feedback).where(BuddyInterviewSession.id == parent_id)) or {}
        # Only the new answers are judged. The old judgements stay as they were.
        plan, record = reports.merge_extra(*record_of(parent_id), plan, record)
        record = reports.with_corrections(record, before)
        report = scoring.score(plan, record, ask, judged=before.get("judged"), second_look=again, pause=time.sleep)
        report["extraRound"] = {**(before.get("extraRound") or {}), "available": False, "done": True}
        report = reports.keep_from(before, report)
    else:
        report = scoring.score(plan, record, ask, second_look=again, pause=time.sleep)
    with db_session() as s:
        row = s.get(BuddyInterviewSession, session.id)
        if row is None:
            return  # deleted while this ran: nothing is written
        row.mock_feedback = report
        row.status = SessionStatus.COMPLETED.value
        if parent_id and (parent := s.get(BuddyInterviewSession, parent_id)) is not None:
            parent.mock_feedback = report
    store.record_interview(session.id, (plan, record))


def use_memory(user_id: int, setup: dict) -> None:
    """Coach mode asks what the skill map needs next. The person's own choice of topics (`focus`) always wins, and Real mode
    and "Practise without memory" leave it alone."""
    if setup.get("focus") or setup.get("noMemory") or setup.get("mode") != "practice" or setup.get("interviewMode") != "coach":
        return
    if setup.get("topic"):
        return
    from buddy.services.buddy.coach import store

    # With a resume or a job description most questions stay about those.
    minutes = 30 if setup.get("resumeText") or setup.get("jdText") else 15
    setup["focus"] = store.focus_for(user_id, setup["role"], setup["level"], max(1, setup["durationMinutes"] // minutes))


def extra_round_setup(session_id: str, user_id: int) -> tuple[dict, str]:
    with db_session() as s:
        row = s.get(BuddyInterviewSession, session_id)
        plan = s.scalar(select(BuddyInterviewPlan.plan_json).where(BuddyInterviewPlan.session_id == session_id))
    if row is None or row.user_id != user_id or not live.is_blueprint(row.mock_setup) or plan is None:
        raise NotFoundError("Interview not found.")
    extra = (row.mock_feedback or {}).get("extraRound") or {}
    if not extra.get("available"):
        raise UnprocessableEntityError("There is no extra round for this interview.")
    inner = {key: value for key, value in row.mock_setup["setup"].items() if key not in _TEXTS}
    return {**inner, "durationMinutes": 5, "extraRoundOf": session_id, "extraSkill": extra["skill"], "parentPlan": plan,
            "difficulty": inner["difficulty"]}, f"Extra round: {extra['skill']}"


def progress(user_id: int) -> list[dict]:
    from buddy.services.buddy.blueprint import report as reports

    with db_session() as s:
        rows = s.execute(select(BuddyInterviewSession.id, BuddyInterviewSession.completed_at, BuddyInterviewSession.mock_setup,
                                BuddyInterviewSession.mock_feedback)
                         .where(BuddyInterviewSession.user_id == user_id, BuddyInterviewSession.status == SessionStatus.COMPLETED.value,
                                BuddyInterviewSession.interview_type == "mock_interview")
                         .order_by(BuddyInterviewSession.completed_at.desc()).limit(60)).all()
    out = []
    for session_id, done, saved, feedback in rows:
        if live.is_blueprint(saved) and not saved["setup"].get("extraRoundOf") and isinstance(feedback, dict) and feedback.get("result"):
            out.append({**reports.progress_row(session_id, utc_text(done), feedback), "title": saved["topic"], "difficulty": saved["difficulty"]})
    return out[:20][::-1]
