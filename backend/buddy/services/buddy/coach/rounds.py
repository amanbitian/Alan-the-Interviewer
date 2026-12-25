"""Company rounds: two to six interviews for one company, job and level, each on its own day when wanted.

Every round is an ordinary interview in Real mode with its own setup and its own score. Nothing about an earlier round goes
into a later one: the setup is made here from what the person chose at the start, and no score is ever put in it. The total
exists only when every round has ended, and a strong round can't lift a weak one.

The open set is one note (`BuddyLearnerNote`, kind "rounds"), so it survives a restart. Results are always read from the
interviews themselves. That way a new score, an extra round or a deleted interview is right at once.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select

from buddy.db import db_session
from buddy.errors import ConflictError, NotFoundError, UnprocessableEntityError
from buddy.locks import held
from buddy.models.buddy import BuddyInterviewSession
from buddy.models.buddy.buddy_learner import BuddyLearnerNote
from buddy.services.buddy.blueprint import coding_bank, inputs, packs, rules, scoring, sessions
from buddy.services.buddy.types.enums import SessionStatus

KIND = "rounds"
LEAST, MOST = 2, 6
SHORTEST = 30                   # below that an interview gives feedback, but no result
Round = dict[str, Any]

# The packs know more kinds of sources than somebody needs to see. A guide is written by outsiders, like a report.
_SURE = {"official": "official", "official_nearest": "official", "official_general": "official", "guide": "reports", "guide_nearest": "reports",
         "reports": "reports"}
OWN = {"key": "own", "label": "Your own choice", "sources": []}
_KIND_SKILLS = {
    "statistics": "Statistics, Experiment design, Causal inference, Sampling and bias",
    "experiments": "Experiment design, Statistics, Product metrics, Sampling and bias",
    "machine learning": "Model evaluation, Overfitting, Feature engineering, Drift monitoring",
    "reporting": "Dashboards and reporting, KPI design, Data quality, Explaining results",
}
DONE = "done"
# In these states nothing is running and there is no result, so the round can be started (again).
CAN_START = ("open", "missed", "unclear")


# ── which rounds ─────────────────────────────────────────────────────────────
def minutes_for(section: str, wanted: int) -> int:
    """The shortest interview that holds the section and gives a real result."""
    return next((d for d in rules.DURATIONS if d >= max(SHORTEST, wanted) and d - rules.reserved_minutes(d) >= rules.MIN_MINUTES[section]),
                rules.DURATIONS[-1])


def offer(company: str, role: str) -> dict[str, Any]:
    """The rounds of this company for this job, or the usual ones for the job when nobody knows them."""
    if role not in rules.ROLES:
        raise UnprocessableEntityError("Choose a job from the list.")
    pack = packs.pack_for(company, role)
    known = bool(pack and pack["rounds"])
    basis = pack["basis"] if known else {"key": "estimate", "label": "Estimate", "sources": []}
    basis = {**basis, "key": _SURE.get(basis["key"], "estimate")}
    found = pack["rounds"] if known else packs.usual_rounds(role) or [
        {"name": rules.SECTIONS[name], "section": name, "kind": "", "minutes": 45, "count": 1} for name in rules.USUAL_SECTIONS[role]]
    rounds = [{"name": f"{r['name']} {i}" if r["count"] > 1 else r["name"], "section": r["section"], "kind": r["kind"],
               "minutes": minutes_for(r["section"], r["minutes"]), "basis": basis}
              for r in found for i in range(1, r["count"] + 1)]
    name = pack["name"] if pack else " ".join(company.split())[:80]
    return {"company": name, "rounds": rounds[:MOST], "note": pack["note"] if known else "These are the usual rounds for this job.",
            "checked": pack["checked"] if known else None}


def _chosen(offered: list[Round], wanted: Optional[list[Round]]) -> list[Round]:
    """What the person kept, changed or added. Only a round from the pack keeps the label of the pack."""
    if wanted is None:
        return offered
    known = {(r["name"], r["section"], r["kind"]): r for r in offered}
    out = []
    for r in wanted:
        if r["section"] not in rules.SECTIONS:
            raise UnprocessableEntityError("Choose the kind of each round from the list.")
        name = " ".join(str(r.get("name") or "").split())[:60] or rules.SECTIONS[r["section"]]
        same = known.get((name, r["section"], r.get("kind") or ""))
        out.append({"name": name, "section": r["section"], "kind": same["kind"] if same else "", "basis": same["basis"] if same else OWN,
                    "minutes": minutes_for(r["section"], int(r.get("minutes") or 45))})
    return out


def _setup(one: Round, data: dict[str, Any]) -> dict[str, Any]:
    """The setup of one interview, made only from what was chosen at the start."""
    resume, jd, level = data["resumeText"], data["jdText"], data["level"]
    case = "resume_jd" if resume and jd else "resume" if resume else "jd" if jd else "role"
    difficulty, section, kind = rules.LEVEL_NEEDED[level], one["section"], one["kind"]
    choice = rules.KIND_CASE_TYPES.get(kind) if section == "case_study" else None
    setup = {
        "mode": "practice", "inputCase": case, "resumeText": resume, "jdText": jd, "role": data["role"], "roleTitle": data["roleTitle"],
        "topic": _KIND_SKILLS.get(kind, "") if section == "skills" and case == "role" else "", "level": level,
        "company": packs.company_key(data["company"]), "companyName": data["company"], "companyGroup": "",
        "durationMinutes": one["minutes"], "questionSource": "random", "codingTopics": [], "difficulty": difficulty,
        "sections": [{"section": section, "difficulty": difficulty, "choice": choice}], "interviewerStyle": "", "focus": [],
        # Real: no help, and Buddy says and uses nothing from earlier interviews except which questions were already asked.
        "interviewMode": "real", "noMemory": False,
    }
    if section != "coding":
        return setup
    # The company's own list first, then its kind of problem, then any problem that fits the job.
    topics = [t for t in rules.KIND_CODING_TOPICS.get(kind, ()) if t in (rules.ROLE_CODING_TOPICS[data["role"]] or rules.CODING_TOPICS)]
    options = [{"questionSource": "topics", "codingTopics": topics}] if topics else []
    if setup["company"] and any(row[difficulty] for topic, row in coding_bank.counts("company", setup["company"]).items() if topic in topics or not topics):
        options.insert(0, {"questionSource": "company", "codingTopics": topics})
    return next((tried for more in options if not inputs.check(tried := {**setup, **more})["errors"]), setup)


# ── the open set ─────────────────────────────────────────────────────────────
def _lock(user_id: int):
    return held(f"rounds:{user_id}", wait_s=30)


def _newest(s: Any, user_id: int) -> Optional[BuddyLearnerNote]:
    rows = s.scalars(select(BuddyLearnerNote).where(BuddyLearnerNote.user_id == user_id, BuddyLearnerNote.kind == KIND)
                     .order_by(BuddyLearnerNote.created_at.desc(), BuddyLearnerNote.id)).all()
    return next((row for row in rows if (row.data or {}).get("status") == "open"), None)


def _open(s: Any, user_id: int) -> BuddyLearnerNote:
    row = _newest(s, user_id)
    if row is None:
        raise NotFoundError("You have no company rounds open.")
    return row


def _state(session: Optional[BuddyInterviewSession]) -> tuple[str, Optional[dict]]:
    """(state, result) of a round. States: open, scheduled, ready, missed, running, scoring, failed, done, unclear."""
    if session is None or session.status == SessionStatus.ABANDONED.value:
        return "open", None
    if session.status == SessionStatus.IN_PROGRESS.value:
        return "running", None
    if session.status == SessionStatus.PROCESSING.value:
        return "scoring", None
    if session.status == SessionStatus.FAILED.value:
        return "failed", None
    if session.status == SessionStatus.COMPLETED.value:
        result = (session.mock_feedback or {}).get("result") or {}
        if result.get("verdict") in ("pass", "borderline", "not_yet") and result.get("performance") is not None:
            return DONE, result
        return "unclear", result
    return {"scheduled": "scheduled", "missed": "missed"}.get(sessions.schedule_state(session.mock_setup) or "", "ready"), None


def _look(s: Any, user_id: int, data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for number, one in enumerate(data["rounds"], 1):
        session = s.get(BuddyInterviewSession, one["sessionId"]) if one.get("sessionId") else None
        if session is not None and session.user_id != user_id:
            session = None      # it was moved to another profile
        state, result = _state(session)
        out.append({
            "number": number, "name": one["name"], "section": one["section"], "sectionLabel": rules.SECTIONS[one["section"]], "minutes": one["minutes"],
            "basis": one["basis"], "mark": one["mark"], "state": state, "sessionId": session.id if session is not None and state != "open" else None,
            "startAt": sessions.utc_text(sessions.start_at(session.mock_setup)) if session is not None and state in ("scheduled", "ready", "missed") else None,
            "result": {key: result.get(key) for key in ("performance", "verdict", "label")} if result else None,
            "passed": result["verdict"] == "pass" if state == DONE and result else None,
        })
    return out


def total(rounds: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The result of the whole set, or None while a round is still to come."""
    if any(r["state"] not in (DONE, "unclear") for r in rounds):
        return None
    scored = [r for r in rounds if r["state"] == DONE]
    if not scored:
        return {"verdict": "not_enough_evidence", "label": "Not enough evidence", "average": None, "weakest": None,
                "text": "None of the rounds had enough answers for a result. Take them again."}
    weakest = min(scored, key=lambda r: r["result"]["performance"])
    unclear, short = [r["name"] for r in rounds if r["state"] == "unclear"], [r["name"] for r in scored if not r["passed"]]
    verdicts = {r["result"]["verdict"] for r in scored}
    verdict = "not_yet" if "not_yet" in verdicts else "not_enough_evidence" if unclear else "borderline" if "borderline" in verdicts else "pass"
    if verdict == "pass":
        text = f"All {len(rounds)} rounds reached their mark."
    else:
        parts = [f"{rules.join_words(short)} did not reach the mark, and each round has to."] if short else []
        parts += [f"{rules.join_words(unclear)} had too few answers for a result, so take that again."] if unclear else []
        text = " ".join(parts)
    # With a round missing there is no honest average.
    average = None if unclear else scoring.round2(sum(r["result"]["performance"] for r in scored) / len(scored))
    return {"verdict": verdict, "label": scoring.VERDICTS[verdict], "average": average, "text": text,
            "weakest": {"number": weakest["number"], "name": weakest["name"], "performance": weakest["result"]["performance"], "mark": weakest["mark"]}}


def _view(s: Any, user_id: int, row: BuddyLearnerNote) -> dict[str, Any]:
    data, rounds = row.data, _look(s, user_id, row.data)
    outcome = total(rounds)
    if outcome is None:     # like at a real company: the scores come together, at the end
        rounds = [{**r, "result": None, "passed": None} for r in rounds]
    return {"company": data["company"], "role": data["role"], "roleLabel": data["roleTitle"] or rules.ROLES[data["role"]], "level": data["level"],
            "levelLabel": rules.LEVELS[data["level"]], "createdAt": sessions.utc_text(row.created_at), "note": data.get("note") or "", "rounds": rounds,
            "done": sum(r["state"] in (DONE, "unclear") for r in rounds), "count": len(rounds), "total": outcome}


def current(user_id: int) -> Optional[dict[str, Any]]:
    """The open set, or the finished one until the person closes it or starts another."""
    with db_session() as s:
        row = _newest(s, user_id)
        return _view(s, user_id, row) if row else None


def create(user_id: int, *, company: str, role: str, level: str, role_title: str = "", resume: str = "", jd: str = "",
           wanted: Optional[list[Round]] = None) -> dict[str, Any]:
    offered = offer(company, role)
    chosen = _chosen(offered["rounds"], wanted)
    if not offered["company"]:
        raise UnprocessableEntityError("Choose a company, or type its name.")
    if not LEAST <= len(chosen) <= MOST:
        raise UnprocessableEntityError(f"Choose {LEAST} to {MOST} rounds.")
    data = {"status": "open", "company": offered["company"], "role": role, "roleTitle": " ".join(role_title.split())[:120] if role == "other" else "",
            "level": level, "resumeText": resume.strip(), "jdText": jd.strip(), "note": offered["note"]}
    rounds = []
    for one in chosen:
        setup = _setup(one, data)
        if errors := inputs.check(setup)["errors"]:
            if one["section"] == "projects" and not data["resumeText"]:
                raise UnprocessableEntityError(f"{one['name']} is about your own work, so it needs your resume. Add it, or take this round out.")
            raise UnprocessableEntityError(f"{one['name']}: {errors[0]['message']}")
        rounds.append({**one, "mark": rules.PASS_MARK, "sessionId": None, "times": 0})
    with _lock(user_id), db_session() as s:
        if row := _newest(s, user_id):
            if total(_look(s, user_id, row.data)) is None:
                raise ConflictError(f"Your rounds for {row.data['company']} are still open. Finish or stop them first.")
            row.data = {**row.data, "status": "finished", "resumeText": "", "jdText": ""}
        s.add(new := BuddyLearnerNote(user_id=user_id, kind=KIND, text=f"{offered['company']}, {rules.ROLES[role]}", data={**data, "rounds": rounds}))
        s.flush()
        return _view(s, user_id, new)


def start(user_id: int, number: int, start_at: Optional[datetime] = None) -> dict[str, Any]:
    """Starts or books one round. Asking twice gives the same interview."""
    from buddy.services.buddy.mock_interview import create_mock

    with _lock(user_id):
        with db_session() as s:
            row = _open(s, user_id)
            data = row.data
            if not 1 <= number <= len(data["rounds"]):
                raise NotFoundError("There is no such round.")
            seen, one = _look(s, user_id, data)[number - 1], data["rounds"][number - 1]
            if seen["state"] not in CAN_START:
                if seen["state"] in (DONE, "failed"):
                    raise ConflictError("This round is over. Open its report.")
                return {"sessionId": seen["sessionId"], "warning": None}
            missed = seen["sessionId"] if seen["state"] == "missed" else None
            times = one["times"] + 1
            session_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"buddy-round:{row.id}:{number}:{times}"))
            # Saved first: when the computer stops here, the round is simply still open.
            row.data = {**data, "rounds": [{**r, "sessionId": session_id, "times": times} if i == number else r for i, r in enumerate(data["rounds"], 1)]}
        if missed:
            sessions.cancel(missed, user_id)
        setup = _setup(one, data)
        title = f"{data['company']}, round {number} of {len(data['rounds'])}: {one['name']}"
        create_mock(user_id, session_id, sessions.mock_setup(setup, title, start_at))
    return {"sessionId": session_id, "warning": sessions.clash(start_at, one["minutes"], session_id) if start_at else None}


def stop(user_id: int) -> None:
    """Closes the set. Finished interviews keep their reports; rounds that have not begun are cancelled."""
    with _lock(user_id):
        with db_session() as s:
            row = _open(s, user_id)
            waiting = [r["sessionId"] for r in _look(s, user_id, row.data) if r["state"] in ("scheduled", "ready", "missed")]
            # The resume was only kept for rounds that would still come.
            row.data = {**row.data, "status": "stopped", "resumeText": "", "jdText": ""}
        for session_id in waiting:
            try:
                sessions.cancel(session_id, user_id)
            except UnprocessableEntityError:
                pass    # it began this very moment, so it goes on as an ordinary interview
