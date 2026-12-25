"""Pre Buddy between the planner and the database: the running plan of a profile, what was done, and what changed.

A plan is looked at each time it is opened: finished interviews, solved problems and read lessons are ticked off, missed days
are moved, and the later days follow what the person showed. The rules are in plan.py and ready.py, which know no database.

Days are the person's own days, so times from the database (UTC) are turned into local time first.
"""
from __future__ import annotations

import copy
import logging
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any, Callable, Optional

from sqlalchemy import select, update

from buddy.db import db_session
from buddy.errors import BadRequestError, NotFoundError
from buddy.models.buddy import BuddyInterviewSession
from buddy.models.buddy.buddy_learner import BuddyPrepPlan
from buddy.services.buddy import feature_switches
from buddy.services.buddy.coach import concepts, plan as planner, ready as readiness
from buddy.services.buddy.types.enums import SessionStatus
from buddy.timeutil import local_time

logger = logging.getLogger(__name__)

Plan = dict[str, Any]
ACTIVE, DONE, REPLACED = "active", "done", "replaced"
_TEXTS = ("resumeText", "jdText")
_REST = "plan"              # inside the `aim` column: what the plan knows besides its days
_FINISHED = (SessionStatus.COMPLETED.value, SessionStatus.PROCESSING.value)
PACE_AFTER_DAYS, PACE_LEAST = 7, 3
HOW_IT_WENT = {
    "id": "asked", "text": "How did the interview go? What did they ask?",
    "choices": [{"key": "passed", "label": "I passed"}, {"key": "next_round", "label": "There is another round"},
                {"key": "not_passed", "label": "Not this time"}, {"key": "waiting", "label": "I don't know yet"}],
}


def on() -> bool:
    return feature_switches.states()[feature_switches.PRE_BUDDY]


def _now() -> datetime:
    """The time on this computer. A function of its own, so tests can set the day."""
    return datetime.now()


# ── what the planner needs to know ───────────────────────────────────────────
def supply(refs: set[str]) -> planner.Unseen:
    """How many usable questions are left that the person never had, in the form plan.py asks for."""
    from buddy.services.buddy.blueprint import design_bank, talk_bank
    from buddy.services.buddy.coach import coverage

    told = {ref.rsplit("-", 1)[0] for ref in refs if ref.startswith("case:")}

    def count(concept: str, family: str, level: str) -> int:
        if family == concepts.STORY:         # a behaviour question is chosen by the values of the company, so all share one bank
            return sum(r["difficulty"] == level and f"beh:{r['id']}" not in refs for r in talk_bank._bank("behaviour"))
        if concept == "case":                # the causes of one case story count once: hearing one uses up the story
            return len({r.get("story") or r["id"] for r in talk_bank._bank("cases") if (r["type"], r["difficulty"]) == (family, level)
                        and f"case:{r['id']}" not in refs and f"case:{r.get('story')}" not in told})
        if concept == "design":
            return sum(q["difficulty"] == level and f"design:{q['id']}" not in refs for q in design_bank._index())
        return coverage.unseen(refs, concept, family, level)

    return count


def _known(user_id: int, aim: dict, now: datetime) -> tuple[list[dict], dict[str, dict], planner.Unseen]:
    """(events in local time, states for this job, questions that are left)."""
    from buddy.services.buddy.coach import skills, store

    events = store.on_local_days(store.events(user_id))
    states = skills.states(events, now, said=store.said_concepts(user_id), role=aim.get("role") or "other", level=aim.get("level") or "mid")
    return events, states, supply(store.seen_refs(user_id))


def _sessions(user_id: int) -> list[dict[str, Any]]:
    """The finished blueprint interviews, oldest first, with what the plan and the readiness page need."""
    with db_session() as s:
        rows = s.execute(select(BuddyInterviewSession.id, BuddyInterviewSession.status, BuddyInterviewSession.started_at, BuddyInterviewSession.completed_at,
                                BuddyInterviewSession.mock_setup, BuddyInterviewSession.mock_feedback)
                         .where(BuddyInterviewSession.user_id == user_id, BuddyInterviewSession.interview_type == "mock_interview",
                                BuddyInterviewSession.status.in_(_FINISHED)).order_by(BuddyInterviewSession.created_at)).all()
    out = []
    for session_id, _, started, ended, saved, feedback in rows:
        setup = (saved or {}).get("setup") if isinstance(saved, dict) and saved.get("kind") == "blueprint" else None
        if not setup or setup.get("extraRoundOf"):
            continue
        feedback = feedback if isinstance(feedback, dict) else {}
        result, at = feedback.get("result") or {}, ended or started
        out.append({
            "id": session_id, "at": local_time(at) if at else _now(), "task": setup.get("prepTask") or "", "mode": setup.get("interviewMode") or "coach",
            "took": max(1, round((ended - started).total_seconds() / 60)) if started and ended and ended > started else None,
            "role": setup.get("role") or "other", "level": setup.get("level") or "mid", "difficulty": feedback.get("difficulty") or setup.get("difficulty") or "medium",
            "minutes": setup.get("durationMinutes") or 0, "performance": result.get("performance"), "verdict": result.get("verdict") or "",
            # Only rounds with an answer that was scored say something.
            "sections": [x["section"] for x in feedback.get("sections") or [] if x.get("score") is not None],
        })
    return out


# ── reading and saving the plan ──────────────────────────────────────────────
def _row(s: Any, user_id: int) -> Optional[BuddyPrepPlan]:
    return s.scalars(select(BuddyPrepPlan).where(BuddyPrepPlan.user_id == user_id, BuddyPrepPlan.status == ACTIVE)
                     .order_by(BuddyPrepPlan.created_at.desc()).limit(1)).first()


def _read(row: BuddyPrepPlan) -> Plan:
    aim = copy.deepcopy(row.aim)
    rest = aim.pop(_REST, {})
    return {**rest, "id": row.id, "aim": aim, "days": copy.deepcopy(row.days), "changes": list(row.changes), "version": row.version, "start": row.starts_on.isoformat()}


def _columns(plan: Plan) -> dict[str, Any]:
    rest = {k: v for k, v in plan.items() if k not in ("id", "aim", "days", "changes", "version", "start")}
    when = plan["aim"]["interviewOn"]
    return {"version": plan["version"], "aim": {**plan["aim"], _REST: rest}, "days": plan["days"], "changes": plan["changes"],
            "starts_on": date.fromisoformat(plan["start"]), "interview_on": date.fromisoformat(when) if when else None}


def _save(user_id: int, plan: Plan) -> None:
    with db_session() as s:
        row = _row(s, user_id)
        if row is None or row.id != plan["id"]:
            raise NotFoundError("This plan was replaced. Open Pre Buddy again.")
        for name, value in _columns(plan).items():
            setattr(row, name, value)


def _say(call: Callable[[], Any]) -> Any:
    """The planner's ValueErrors are sentences for the person."""
    try:
        return call()
    except ValueError as err:
        raise BadRequestError(str(err)) from err


# ── ticking off what happened ────────────────────────────────────────────────
def _pages(concept: str) -> set[str]:
    return {x["page"] for x in concepts.lessons(concept)} if concept in concepts.all_concepts() else set()


def _fits(task: dict, event: dict) -> bool:
    """Does something the person did on the practice pages finish this task?"""
    if task["kind"] == "lesson" and event["kind"] == "lesson":
        return event["concept"] == task["concept"] or (event.get("question") or "").removeprefix("lesson:") in _pages(task["concept"])
    if task["kind"] in ("coding", "sql") and event["kind"] in ("practice", "lesson") and not (event.get("question") or "").startswith("lesson:"):
        return event["concept"] == task["concept"]        # a problem, also one solved after opening the solution
    return False


def tick_off(plan: Plan, sessions: list[dict], events: list[dict], now: datetime) -> list[dict]:
    """Marks tasks as done and returns them. An interview names its task. A page counts on the day of the task."""
    by_task = {x["task"]: x for x in sessions if x["task"]}
    found, used = [], set()
    for day in plan["days"]:
        todays = [e for e in events if e["at"].date().isoformat() == day["date"]] if day["date"] <= now.date().isoformat() else []
        for task in day["tasks"]:
            if task["status"] in ("done", "moved"):
                continue
            session = by_task.get(task["id"])
            event = next((e for e in todays if e["id"] not in used and task["status"] == "open" and _fits(task, e)), None)
            if session is None and event is None:
                continue
            if event is not None and session is None:
                used.add(event["id"])
            task.update(status="done", doneAt=(session or event)["at"].isoformat(timespec="seconds"), **({"took": session["took"]} if session and session["took"] else {}))
            found.append(task)
    return found


def pace(plan: Plan, now: datetime) -> dict[str, float]:
    """After a week: how long the person really needs, compared with the usual time, for each kind of task."""
    if (now.date() - date.fromisoformat(plan["start"])).days < PACE_AFTER_DAYS:
        return {}
    took: dict[str, list[float]] = {}
    for day in plan["days"]:
        for task in day["tasks"]:
            if task.get("took") and not task.get("part") and task["kind"] in ("practice", "lesson", "coding", "design", "case", "story", "sql"):
                usual = planner.MINUTES[task["kind"]] * max(1, len(task["concepts"]) if task["kind"] == "practice" else 1)
                took.setdefault(task["kind"], []).append(task["took"] / usual)
    return {kind: round(median(found), 2) for kind, found in took.items() if len(found) >= PACE_LEAST}


def _open(user_id: int) -> Optional[tuple[Plan, list[dict], dict[str, dict], list[dict], planner.Unseen]]:
    """The plan as it is today, saved when something changed, with what it was made from."""
    with db_session() as s:
        row = _row(s, user_id)
        plan = _read(row) if row else None
    if plan is None:
        return None
    now = _now()
    events, states, unseen = _known(user_id, plan["aim"], now)
    sessions = _sessions(user_id)
    before = copy.deepcopy(plan)
    done = tick_off(plan, sessions, events, now)
    again = any(t["kind"] in ("checkpoint", "rehearsal") for t in done)
    plan, _ = planner.update(plan, states, now, unseen=unseen, pace=pace(plan, now), again=again)
    plan["id"] = before["id"]
    when = plan["aim"]["interviewOn"]
    if when and date.fromisoformat(when) < now.date() and not plan.get("waiting"):
        plan["question"] = HOW_IT_WENT
    if plan != before:
        _save(user_id, plan)
    return plan, events, states, sessions, unseen


def _need(user_id: int) -> tuple[Plan, list[dict], dict[str, dict], list[dict], planner.Unseen]:
    found = _open(user_id)
    if found is None:
        raise NotFoundError("There is no plan yet.")
    return found


# ── what the pages get ───────────────────────────────────────────────────────
def _with_texts(task: dict, aim: dict) -> dict:
    """The resume and the job description are saved once, and put into a setup only when it is handed out."""
    setup = (task.get("start") or {}).get("setup")
    if task["status"] != "open" or not setup or not (task["kind"] in ("checkpoint", "rehearsal") or any(x["section"] == "projects" for x in setup["sections"])):
        return task
    resume, jd = aim["resumeText"], aim["jdText"] if task["kind"] != "project" else ""
    if not resume and not jd:
        return task
    case = "resume_jd" if resume and jd else "resume" if resume else "jd"
    return {**task, "start": {"setup": {**setup, "inputCase": case, "resumeText": resume, "jdText": jd}}}


def _view(plan: Plan, events: list[dict], states: dict[str, dict], sessions: list[dict], now: datetime) -> dict[str, Any]:
    from buddy.services.buddy.coach import skills

    aim, today = plan["aim"], now.date()
    days = [{**d, "tasks": [_with_texts(t, aim) for t in d["tasks"]]} for d in plan["days"]]
    planned = [t for d in days for t in d["tasks"] if t["status"] != "moved"]
    due = [t for d in days if d["date"] <= today.isoformat() for t in d["tasks"] if t["status"] != "moved"]
    left = (date.fromisoformat(aim["interviewOn"]) - today).days if aim["interviewOn"] else None
    result = readiness.assess(events, states, _reals(sessions, plan), aim["role"], aim["level"], now)
    shown = {k: v for k, v in plan.items() if k not in ("seen", "newUntil", "waiting")}
    return {
        "plan": {**shown, "days": days, "aim": {**{k: v for k, v in aim.items() if k not in _TEXTS}, "hasResume": bool(aim["resumeText"]), "hasJobDescription": bool(aim["jdText"])}},
        "today": _today(plan, days, today, left),
        "progress": {"done": sum(t["status"] == "done" for t in planned), "planned": len(planned), "dueSoFar": len(due), "minutes": sum(t["minutes"] for t in planned if t["status"] == "done"),
                     "daysLeft": left, "job": skills.job_progress(states, aim["role"], aim["level"]), "assessment": result["assessment"], "next": result["next"]},
    }


def _today(plan: Plan, days: list[dict], today: date, left: Optional[int]) -> Optional[dict]:
    day = next((d for d in days if d["date"] == today.isoformat()), None)
    if day is None:
        message = "Today is the day. You are prepared. Good luck!" if left == 0 else "The plan is over."
        return {"date": today.isoformat(), "kind": "off", "theme": "", "minutes": 0, "close": 0, "tasks": [], "daysLeft": left, "message": message, "question": plan.get("question"), "report": left == 0}
    open_ = [t for t in day["tasks"] if t["status"] == "open"]
    tomorrow = next((d for d in days if d["date"] > day["date"] and d["tasks"]), None)
    message = "" if open_ else "Your day off. Enjoy it." if day["kind"] == "off" else "Done for today." + (f" Next: {tomorrow['theme']}." if tomorrow else "")
    change = plan["changes"][-1] if plan["changes"] and plan["changes"][-1]["at"][:10] == today.isoformat() else None
    return {**day, "daysLeft": left, "message": message, "question": plan.get("question"), "change": change["why"] if change else "", "report": day["kind"] == "light"}


def _reals(sessions: list[dict], plan: Optional[Plan]) -> list[dict]:
    """Two halves of one rehearsal carry the same `whole`, so they count as one interview."""
    whole = {t["id"]: t["whole"] for d in plan["days"] for t in d["tasks"] if t.get("whole")} if plan else {}
    return [{**x, "whole": whole.get(x["task"], "")} for x in sessions if x["mode"] == "real"]


def current(user_id: int) -> Optional[dict[str, Any]]:
    """{plan, today, progress}, or None without a running plan."""
    found = _open(user_id)
    if found is None:
        return None
    plan, events, states, sessions, _ = found
    return _view(plan, events, states, sessions, _now())


def today(user_id: int) -> Optional[dict[str, Any]]:
    """Today's tasks for the card on the start page."""
    found = current(user_id)
    return {**found["today"], "assessment": found["progress"]["assessment"]} if found else None


# ── making and changing a plan ───────────────────────────────────────────────
def _clean(aim: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Texts that no interview could use are left out, and the person hears about it."""
    from buddy.services.buddy.blueprint import inputs, rules

    if aim.get("role") and aim["role"] not in rules.ROLES:
        raise BadRequestError("Pick one of the jobs from the list, or choose \"other\" and write its name.")
    aim, notes = {**aim}, []
    resume, jd = (str(aim.get(k) or "").strip() for k in _TEXTS)
    if resume and not inputs.has_projects(inputs.normalise({"inputCase": "resume", "resumeText": resume})):
        aim["resumeText"] = ""
        notes.append("I found no work or project lines in your resume, so the plan goes on without it.")
    if jd and any(e["field"] == "jdText" for e in inputs.check({"inputCase": "jd", "jdText": jd, "role": aim.get("role") or "other", "durationMinutes": 45})["errors"]):
        aim["jdText"] = ""
        notes.append("I found no requirements in the job description, so the plan goes on without it.")
    return aim, notes


def _make(user_id: int, aim: dict[str, Any]) -> tuple[Plan, list[dict], dict[str, dict]]:
    now = _now()
    if (aim.get("role") or "other") == "other" and not (aim.get("roleTitle") or "").strip() and not (aim.get("jdText") or "").strip():
        raise BadRequestError("Which job is it? Pick one, write its name or paste the job description.")
    if aim.get("interviewOn") == now.date().isoformat():
        raise BadRequestError("Your interview is today, so there is nothing left to plan. Tell one good story out loud and go in rested.")
    aim, notes = _clean(aim)
    events, states, unseen = _known(user_id, aim, now)
    plan = _say(lambda: planner.make(aim, states, now, unseen=unseen))
    plan["messages"] = [*notes, *plan["messages"]]
    return plan, events, states


def preview(user_id: int, aim: dict[str, Any]) -> dict[str, Any]:
    """The plan for this aim. Nothing is saved."""
    plan, events, states = _make(user_id, aim)
    return _view(plan, events, states, _sessions(user_id), _now())


def create(user_id: int, aim: dict[str, Any]) -> dict[str, Any]:
    """Saves a new plan. The one before it is kept as history."""
    plan, _, _ = _make(user_id, aim)
    with db_session() as s:
        s.execute(update(BuddyPrepPlan).where(BuddyPrepPlan.user_id == user_id, BuddyPrepPlan.status == ACTIVE).values(status=REPLACED))
        s.add(BuddyPrepPlan(user_id=user_id, status=ACTIVE, **_columns(plan)))
    return current(user_id)


def _change(user_id: int, step: Callable[[Plan, dict[str, dict], datetime, planner.Unseen], tuple[Plan, str]]) -> dict[str, Any]:
    plan, _, states, _, unseen = _need(user_id)
    new, why = _say(lambda: step(plan, states, _now(), unseen))
    _save(user_id, {**new, "id": plan["id"]})
    return {**current(user_id), "why": why}


def change_aim(user_id: int, aim: dict[str, Any]) -> dict[str, Any]:
    """A new date, more time, another job. Only what is named changes, and all proof stays."""
    aim, notes = _clean(aim)
    with db_session() as s:
        row = _row(s, user_id)
        old = _read(row)["aim"] if row else {}
    # The states depend on the job, so they are made for the new one.
    wanted = {**old, **{k: v for k, v in aim.items() if v is not None or k in ("interviewOn", "company")}}

    def step(plan: Plan, states: dict, now: datetime, unseen: planner.Unseen) -> tuple[Plan, str]:
        if (wanted["role"], wanted["level"]) != (plan["aim"]["role"], plan["aim"]["level"]):
            _, states, _ = _known(user_id, wanted, now)
        if wanted["interviewOn"] is None and plan["aim"]["interviewOn"]:
            plan = {**plan, "aim": {**plan["aim"], "interviewOn": None}}
        new, why = planner.update(plan, states, now, unseen=unseen, aim={**wanted, "size": aim.get("size")})
        new["messages"] = [*notes, *new["messages"]]
        return new, why

    return _change(user_id, step)


def answer(user_id: int, choice: str) -> dict[str, Any]:
    """more, later or less: when the plan did not fit, or after three missed days."""
    return _change(user_id, lambda plan, states, now, unseen: planner.answer(plan, choice, states, now, unseen=unseen))


def _mark(user_id: int, task_id: str, status: str) -> dict[str, Any]:
    def step(plan: Plan, states: dict, now: datetime, unseen: planner.Unseen) -> tuple[Plan, str]:
        plan = copy.deepcopy(plan)
        _, task = planner._find(plan, task_id)
        if task["status"] != "done":
            task["status"] = status
            if status == "done":
                task["doneAt"] = now.isoformat(timespec="seconds")
            else:
                task["skipped"] = True
        planner._round_days(plan)
        return planner.update(plan, states, now, unseen=unseen, again=status != "done" or task["kind"] in ("checkpoint", "rehearsal"))

    return _change(user_id, step)


def done(user_id: int, task_id: str) -> dict[str, Any]:
    return _mark(user_id, task_id, "done")


def skip(user_id: int, task_id: str) -> dict[str, Any]:
    """Leaves out one task. Its topic comes back later when it still matters."""
    return _mark(user_id, task_id, "missed")


def swap(user_id: int, task_id: str, option: Optional[str] = None) -> dict[str, Any]:
    """Without an option: the two others Buddy offers. With one: the two tasks change places."""
    if option is None:
        plan, *_ = _need(user_id)
        options = _say(lambda: planner.swap_options(plan, task_id, _now()))
        return {"options": options, "message": "" if options else "Nothing else fits here. You can skip this task."}
    return _change(user_id, lambda plan, states, now, unseen: planner.swap(plan, task_id, option, now))


def quick(user_id: int) -> dict[str, Any]:
    """"I only have 10 minutes": two short reviews, and the rest moves on."""
    return _change(user_id, lambda plan, states, now, unseen: planner.quick(plan, states, now, unseen=unseen))


def stop(user_id: int) -> None:
    with db_session() as s:
        s.execute(update(BuddyPrepPlan).where(BuddyPrepPlan.user_id == user_id, BuddyPrepPlan.status == ACTIVE).values(status=DONE))


# ── ready, and afterwards ────────────────────────────────────────────────────
def ready(user_id: int) -> dict[str, Any]:
    """The readiness page. It also works without a plan, for the job of the last interview."""
    from buddy.services.buddy.coach import skills, store

    now, found = _now(), _open(user_id)
    if found:
        plan, events, states, sessions, _ = found
        role, level = plan["aim"]["role"], plan["aim"]["level"]
    else:
        plan, sessions = None, _sessions(user_id)
        role, level = store.aim_of(user_id)
        events, states, _ = _known(user_id, {"role": role, "level": level}, now)
    stories = [f for f in store.facts(user_id) if f["kind"] == "story"]
    return {"role": role, "level": level, "job": skills.job_progress(states, role, level), **readiness.assess(events, states, _reals(sessions, plan), role, level, now),
            "report": readiness.report(events, states, role, level, now, stories=stories)}


def asked(user_id: int, text: str, outcome: str) -> dict[str, Any]:
    """"What did they ask?" The text goes into the history as an idea for questions, never as a checked company question."""
    from buddy.services.buddy.coach import store

    plan, _, states, _, _ = _need(user_id)
    aim, text = plan["aim"], " ".join(text.split())
    if text:
        store.add_note(user_id, "asked", text, {"outcome": outcome, "role": aim["role"], "level": aim["level"], "company": aim["company"] or aim["companyName"], "interviewOn": aim["interviewOn"],
                                                "concepts": concepts.find_all(text)[:12], "checked": False})
    if outcome == "waiting":
        _save(user_id, {**plan, "waiting": True, "question": None})
        return {"closed": False, "suggestion": None, "message": "Thank you, that is saved. Tell me when you know more."}
    stop(user_id)
    kept = {k: v for k, v in aim.items() if k not in ("interviewOn", "size", "mustHaves", *_TEXTS)}
    if outcome == "passed":
        return {"closed": True, "suggestion": None, "message": "Congratulations! The plan is closed. Your skill map stays, and short reviews are there when you want them."}
    if outcome == "next_round":
        return {"closed": True, "suggestion": {**kept, "interviewOn": None}, "message": "Well done. When is the next round? I make a new plan for it, and everything you showed counts."}
    # What was hard comes first: what they asked, then what is still weak.
    needs = list(planner.needs_of(aim))
    weak = [c for c in needs if (states.get(c) or {}).get("state", "new") in ("new", "learning")]
    order = list(dict.fromkeys([*concepts.find_all(text), *weak, *needs]))[:concepts.MAX_MUST]
    return {"closed": True, "suggestion": {**kept, "interviewOn": None, "mustHaves": order},
            "message": "That is a pity, and it says something about one day only. I can make a new plan that starts with what was hard."}
