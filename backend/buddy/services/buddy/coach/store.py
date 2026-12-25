"""What Buddy remembers about a profile, in the database: events, facts, notes and the progress of the practice pages.

An event is never changed. A new score adds an event that replaces the old one, and each event has a key, so the same
thing is never counted twice. The skill map is worked out from the events each time (skills.py) and never stored.

Events, and facts from an interview, carry its session id. `privacy.py` deletes every row with that id, so they go
together with the interview.
"""
from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Iterable, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from buddy.db import db_session
from buddy.errors import NotFoundError, UnprocessableEntityError
from buddy.models.buddy import BuddyInterviewSession, BuddyProfileSnapshot
from buddy.models.buddy.buddy_learner import BuddyCandidateFact, BuddyLearnerEvent, BuddyLearnerNote, BuddyPrepPlan, BuddyProfile, BuddyQuestionCheck
from buddy.models.platform import UserListV4
from buddy.services.buddy import feature_switches
from buddy.services.buddy.blueprint import inputs
from buddy.services.buddy.coach import concepts
from buddy.services.buddy.coach import facts as fact_list
from buddy.services.buddy.types.enums import SessionStatus
from buddy.timeutil import local_time, utc_now

logger = logging.getLogger(__name__)

Event = dict[str, Any]
PRACTISED = ("answer", "practice", "learn", "retry")    # after one of these, another question on the concept is a transfer
PROGRESS = "progress"                                   # notes of this kind are the records of the practice pages
_FIELDS = ("kind", "concept", "family", "level", "score", "hints", "explained", "transfer", "question", "mode", "quote",
           "missed", "wrong_core", "session_id", "replaces")


# ── switches ─────────────────────────────────────────────────────────────────
def memory_on(user_id: int) -> bool:
    """The switch of the feature, and the one of this profile."""
    if not feature_switches.states()[feature_switches.MEMORY]:
        return False
    with db_session() as s:
        saved = s.scalar(select(BuddyProfile.settings).where(BuddyProfile.user_id == user_id)) or {}
    return saved.get("memory", True) is not False


# ── events ───────────────────────────────────────────────────────────────────
def _event(row: BuddyLearnerEvent) -> Event:
    return {"id": row.id, "at": row.happened_at, **{name: getattr(row, name) for name in _FIELDS}}


def _new_event(user_id: int, key: str, fields: dict[str, Any]) -> BuddyLearnerEvent:
    fields = {**fields, "happened_at": fields.get("at") or utc_now(), "question_version": _version(fields.get("question") or "")}
    fields.pop("at", None)
    return BuddyLearnerEvent(user_id=user_id, event_key=key[:190], **fields)


def _version(question: str) -> int:
    from buddy.services.buddy.blueprint import talk_bank

    return int(talk_bank.labels().get(question.split(":", 1)[-1], {}).get("version") or 1)


def add_event(user_id: int, *, key: str, **fields: Any) -> bool:
    """False when something with this key was saved before. `at` is the time; the other fields are the columns."""
    try:
        with db_session() as s:
            s.add(_new_event(user_id, key, fields))
        return True
    except IntegrityError:
        return False


def _rows(s: Any, user_id: int) -> list[BuddyLearnerEvent]:
    return list(s.scalars(select(BuddyLearnerEvent).where(BuddyLearnerEvent.user_id == user_id)
                          .order_by(BuddyLearnerEvent.happened_at, BuddyLearnerEvent.event_key)))


def events(user_id: int) -> list[Event]:
    """What counts, oldest first: without replaced events, retired questions, and answers that lost their score."""
    from buddy.services.buddy.coach import skills

    with db_session() as s:
        found = [_event(row) for row in _rows(s, user_id)]
    return [e for e in skills.usable(found) if e["score"] is not None or e["kind"] != "answer"]


def said_concepts(user_id: int) -> set[str]:
    """On the resume, or read in a lesson."""
    with db_session() as s:
        read = set(s.scalars(select(BuddyLearnerEvent.concept).where(
            BuddyLearnerEvent.user_id == user_id, BuddyLearnerEvent.kind == "lesson")))
    return (read | {f["concept"] for f in facts(user_id) if f["source"] == "resume"}) - {""}


def seen_refs(user_id: int) -> set[str]:
    """Every question this person has had, also in interviews that Buddy was asked not to remember."""
    from buddy.services.buddy.blueprint import prepare

    with db_session() as s:
        refs = set(s.scalars(select(BuddyLearnerEvent.question).where(BuddyLearnerEvent.user_id == user_id)))
    return (refs | set(prepare.history(user_id, "")[0])) - {""}


def aim_of(user_id: int) -> tuple[str, str]:
    """(role, level) this person works towards: the Pre Buddy plan, else the last interview."""
    with db_session() as s:
        aim = s.scalar(select(BuddyPrepPlan.aim).where(BuddyPrepPlan.user_id == user_id, BuddyPrepPlan.status == "active")
                       .order_by(BuddyPrepPlan.created_at.desc()).limit(1)) or {}
        if not aim.get("role"):
            saved = s.scalars(select(BuddyInterviewSession.mock_setup).where(
                BuddyInterviewSession.user_id == user_id, BuddyInterviewSession.interview_type == "mock_interview")
                .order_by(BuddyInterviewSession.created_at.desc()).limit(20)).all()
            aim = next((x["setup"] for x in saved if _is_blueprint(x) and x["setup"].get("role")), {})
    return aim.get("role") or "other", aim.get("level") or "mid"


def on_local_days(found: list[dict]) -> list[dict]:
    return [{**e, "at": local_time(e["at"])} for e in found]


def states(user_id: int, role: str, level: str, now: Optional[datetime] = None) -> dict[str, dict]:
    """`now` is UTC like everything that is stored; the days in the result are the person's."""
    from buddy.services.buddy.coach import skills

    return skills.states(on_local_days(events(user_id)), local_time(now or utc_now()), said=said_concepts(user_id), role=role, level=level)


def focus_for(user_id: int, role: str, level: str, count: int) -> list[dict[str, str]]:
    """What the next interview should ask, with a reason. Empty when memory is off or can't be read: the interview
    then runs without it."""
    try:
        if count < 1 or not memory_on(user_id):
            return []
        from buddy.services.buddy.coach import choose, coverage

        now, refs = utc_now(), seen_refs(user_id)
        return choose.pick(states(user_id, role, level, now), role, level, count, now=local_time(now), seed=now.toordinal() + len(refs),
                           
                           # Only a question that can prove something counts: an easy one never makes a must-have solid.
                           unseen=lambda concept, family: any(coverage.unseen(refs, concept, family, d) for d in ("medium", "hard")))
    except Exception:  # noqa: BLE001 - memory helps an interview, it must never stop one
        logger.exception("The memory of profile %s could not be read", user_id)
        return []


# ── a finished interview ─────────────────────────────────────────────────────
def _is_blueprint(saved: Any) -> bool:
    return isinstance(saved, dict) and saved.get("kind") == "blueprint" and isinstance(saved.get("setup"), dict)


def record_interview(session_id: str, happened: Optional[tuple[dict, list[dict]]] = None) -> int:
    """Reads the finished report and keeps one event for each scored question. Returns how many are new. Safe to call
    again. An extra round belongs to its first interview, because both share one report.

    `happened` = the plan and record that were scored (with the extra round added). Without it they are read again, and
    that runs the person's code again. A problem here must never cost anybody a report: it is logged, and that is all."""
    try:
        for _ in range(2):  # once more when the interview was moved or scored again at the same moment
            try:
                return _record(session_id, happened)
            except (IntegrityError, _Changed):
                continue
    except Exception:  # noqa: BLE001
        logger.exception("Interview %s could not be added to the memory", session_id)
    return 0


class _Changed(Exception):
    """The interview was deleted or moved while this ran."""


def _first_of(session: BuddyInterviewSession) -> str:
    return session.mock_setup["setup"].get("extraRoundOf") or session.id


def _record(session_id: str, happened: Optional[tuple[dict, list[dict]]]) -> int:
    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        if session is not None and _is_blueprint(session.mock_setup) and _first_of(session) != session.id:
            session = s.get(BuddyInterviewSession, _first_of(session))
    if session is None or not _is_blueprint(session.mock_setup):
        return 0
    session_id, user_id, setup, report = session.id, session.user_id, session.mock_setup["setup"], session.mock_feedback or {}
    if report.get("judged") is None or setup.get("noMemory") or not memory_on(user_id):
        return 0
    answers = answers_of(*(happened or _happened(session_id, user_id)), report)
    when = session.completed_at or session.started_at or utc_now()
    found = [*fact_list.from_resume(setup.get("resumeText") or ""), *fact_list.from_jd(setup.get("jdText") or ""),
             *fact_list.from_interview(answers)]
    denied = {item["resumeLine"] for item in answers if item["resumeLine"] and any(map(fact_list.denies, item["texts"]))}
    clashes = [clash["first"] for item in answers for clash in item["contradictions"] if clash["resume"]]
    for one in found:
        if one["source"] == "resume" and any(clash in one["sourceLine"] for clash in clashes):
            one["status"] = "disputed"
        if one["source"] == "resume" and setup.get("projectName"):
            one["source"] = "project"       # notes about one project are not a new resume

    for_review = _for_review(report)
    with db_session() as s:
        added = _add_answers(s, user_id, session_id, when, answers)
        s.execute(delete(BuddyQuestionCheck).where(BuddyQuestionCheck.session_id == session_id, BuddyQuestionCheck.kind.in_(("new_topic", "other_way"))))
        s.add_all(BuddyQuestionCheck(question=ref[:190], kind=kind, verdict=kind, note=note, user_id=user_id, session_id=session_id) for kind, ref, note in for_review)
        s.execute(delete(BuddyCandidateFact).where(BuddyCandidateFact.session_id == session_id))
        _add_facts(s, user_id, found, session_id, when)
        for line in denied:
            _forget_line(s, user_id, line)
        s.flush()
        # The deletion above holds the write lock now, so what this reads can't change before everything is saved.
        if s.scalar(select(BuddyInterviewSession.user_id).where(BuddyInterviewSession.id == session_id)) != user_id:
            raise _Changed
    return added


def _for_review(report: dict) -> list[tuple[str, str, str]]:
    """(kind, question, note) for the page "Question check". new_topic = Buddy's map has no place for it. other_way = a good
    answer that left out a main point, so the question may not know every right way."""
    out = []
    for row in report.get("questions") or []:
        if row.get("score") is None or row.get("repeats") is not None or row.get("section") != "skills":
            continue
        if not row.get("concept"):
            out.append(("new_topic", (row.get("skill") or "").strip(), row.get("question") or ""))
        elif row.get("ref") and row["score"] >= fact_list.GOOD and row.get("missingCore"):
            out.append(("other_way", row["ref"], row["missingCore"][0]))
    return [item for item in out if item[1]]


_FROM_ANSWER = ("concept", "family", "level", "score", "hints", "explained", "question", "mode", "quote", "missed", "wrong_core")


def _add_answers(s: Any, user_id: int, session_id: str, when: datetime, answers: list[dict]) -> int:
    rows, added, start = _rows(s, user_id), 0, f"answer:{session_id}:"
    replaced = {row.replaces for row in rows}
    versions: dict[str, list[BuddyLearnerEvent]] = {}
    for row in rows:
        if row.event_key.startswith(start):
            versions.setdefault(re.sub(r":v\d+$", "", row.event_key), []).append(row)

    def add(key: str, fields: dict[str, Any]) -> None:
        nonlocal added
        before = versions.get(key, [])
        old = next((row for row in before if row.id not in replaced), None)
        if old is not None and all(getattr(old, name) == value for name, value in fields.items()):
            return
        at = old.happened_at if old else when
        s.add(_new_event(user_id, f"{key}:v{len(before) + 1}" if before else key, {
            **fields, "at": at, "session_id": session_id, "replaces": old.id if old else None,
            "transfer": _is_transfer(rows, fields["concept"], fields["question"], at, session_id)}))
        added += 1

    kept = set()
    for item in answers:
        key = f"{start}{item['group']}"[:180]
        if item["score"] is None and item["mode"] != "learn":
            continue
        kept.add(key)
        add(key, {**{name: item[name] for name in _FROM_ANSWER}, "kind": "learn" if item["mode"] == "learn" else "answer"})
    # An answer that lost its score (it was not heard well after all) doesn't count any more.
    for key in versions.keys() - kept:
        last = next(row for row in versions[key] if row.id not in replaced)
        add(key, {**{name: getattr(last, name) for name in (*_FROM_ANSWER, "kind")}, "score": None})
    return added


def _is_transfer(rows: list[BuddyLearnerEvent], concept: str, question: str, at: datetime, session_id: Optional[str]) -> bool:
    """A question the person never had, on a concept practised before this interview."""
    earlier = [row for row in rows if row.happened_at <= at and (session_id is None or row.session_id != session_id)]
    return any(row.concept == concept and row.kind in PRACTISED for row in earlier) and all(row.question != question for row in earlier)


def _extra_rounds(s: Any, user_id: int, session_id: str) -> list[BuddyInterviewSession]:
    return [row for row in s.scalars(select(BuddyInterviewSession).where(
        BuddyInterviewSession.user_id == user_id, BuddyInterviewSession.interview_type == "mock_interview")
        .order_by(BuddyInterviewSession.created_at)) if _is_blueprint(row.mock_setup) and row.id != session_id and _first_of(row) == session_id]


def _happened(session_id: str, user_id: int) -> tuple[dict, list[dict]]:
    from buddy.services.buddy.blueprint import report as reports
    from buddy.services.buddy.blueprint import sessions

    with db_session() as s:
        extra = next((row.id for row in _extra_rounds(s, user_id, session_id) if row.mock_feedback), None)
    plan, record = sessions.record_of(session_id)
    if extra:
        plan, record = reports.merge_extra(plan, record, *sessions.record_of(extra))
    return plan, record


# What the general questions about a skill or project test. The others ask for an explanation.
_ANGLE_FAMILY = {"choice": "choose", "why": "choose", "problem": "fix"}
# Only the kinds of case that are always about the same thing.
_CASE_CONCEPT = {"Engineering incident": ("failures", "fix"), "Customer conversation": ("real-need", "build")}


def answers_of(plan: dict, record: list[dict], report: dict) -> list[dict[str, Any]]:
    """The questions of an interview as the memory needs them, from what the scorer kept in the report. No model."""
    from buddy.services.buddy.blueprint import report as reports
    from buddy.services.buddy.blueprint import rules, scoring

    asked = scoring.questions(plan, reports.with_corrections(scoring.with_unique_ids(record), report))
    pool = [answer for group in asked for answer in group["answers"] if answer["kind"] == "answer"]
    marked = []
    for group in asked:
        saved = report["judged"].get(group["group"])
        marked.append(scoring.checked(plan, group, scoring.Judgement.model_validate(saved) if saved else None, pool))
    scoring._mark_repeats(marked)
    # A second look may have changed a score: then the line of the report is right.
    final = {row["id"]: {key: row[key] for key in ("score", "repeats", "wrong") if key in row} for row in report.get("questions") or []}
    marked = [{**item, **final.get(item["group"], {})} for item in marked]
    setup, out = plan["setup"], []
    mode = "real" if rules.no_help(setup) else setup.get("interviewMode") or "coach"
    for item in marked:
        if item["repeats"] is not None or item["state"] in ("no_answer", "unclear"):
            continue
        concept, family = _concept_of(item)
        if not concept:
            continue
        stage = item["stages"][0]
        points = [point for stage in item["stages"] for point in stage.get("points") or []]
        missed = [(not point.get("core"), mark["point"]) for point, mark in zip(points, item["points"]) if not mark["proved"]]
        out.append({
            "group": item["group"], "section": item["section"], "concept": concept, "family": family, "level": item["difficulty"],
            "score": item["score"], "hints": item["hints"], "explained": item["explanations"] > 0, "question": _ref(stage), "mode": mode,
            "quote": _quote(item), "missed": [text for _, text in sorted(missed, key=lambda pair: pair[0])] if item["score"] is not None else [],
            "wrong_core": any(claim["core"] for claim in item["wrong"]), "contradictions": item["contradictions"],
            "texts": [answer["text"] for answer in item["answers"] if answer["kind"] == "answer" and answer["answerId"] not in item["unclear"]],
            "asked": item["question"], "resumeLine": stage["source"]["ref"] if stage["source"].get("type") == "resume" else "",
        })
    return out


def _concept_of(item: dict) -> tuple[Optional[str], str]:
    """(concept, family) of one question; no concept = Buddy's map has nothing that fits, so nothing is kept."""
    from buddy.services.buddy.coach import coverage

    stage, section = item["stages"][0], item["section"]
    payload, skill = stage.get("payload") or {}, stage.get("skill") or ""
    concept, family = payload.get("concept"), payload.get("family") or ""
    if concept not in concepts.all_concepts():
        concept, family = None, ""
        if section == "coding":
            concept = coverage.problem_concept(payload.get("problemId") or _ref(stage))
        elif section == "design":
            concept = concepts.DESIGN_CONCEPT.get(_topic(_ref(stage).split(":", 1)[-1]))
        elif section == "case_study":
            concept, family = _CASE_CONCEPT.get(skill, (None, ""))
        elif section == "behaviour":
            # The name of the value comes last, and only for people concepts: "Attention to detail" is not the
            # attention of a language model.
            concept = coverage.BEHAVIOUR_CONCEPT.get(_ref(stage)) or concepts.find(skill)
            concept = concept if concept and concepts.is_people(concept) else None
        else:
            concept = concepts.find(skill)
    if concept and concepts.is_people(concept):
        return concept, concepts.STORY
    usual = "build" if section in ("coding", "design", "case_study") else _ANGLE_FAMILY.get(payload.get("angle") or "", "explain")
    return concept, family or usual


def _topic(page_or_question: str) -> str:
    """ "design-data-3" → "design-data" """
    return re.sub(r"-\d+$", "", page_or_question)


def _ref(stage: dict) -> str:
    """The bank id of a question, or a short print of its words when it was written for this interview."""
    ref = (stage.get("payload") or {}).get("bankId") or (stage["source"].get("ref") if stage["source"].get("type") == "bank" else "")
    return ref or "text:" + hashlib.sha1((stage.get("question") or "").encode()).hexdigest()[:16]


def _quote(item: dict) -> str:
    proved = next((point["quote"] for point in item["points"] if point["proved"] and point["quote"]), "")
    marks = sorted((mark for mark in item["items"] if mark["score"] is not None and mark["quote"]), key=lambda mark: mark["score"])
    weakest = marks[0]["quote"] if marks else ""
    return (proved or weakest) if (item["score"] or 0) >= fact_list.GOOD else (weakest or proved)


def move_interview(session_id: str, user_id: int, *, owner: Optional[int] = None) -> int:
    """Gives a finished interview, its extra round, events and facts to another profile. Returns the events moved. Both skill
    maps are right at once, because they are worked out from the events. `owner` = who must have it now."""
    with db_session() as s:
        row = s.get(BuddyInterviewSession, session_id)
        if row is not None and _is_blueprint(row.mock_setup):
            row = s.get(BuddyInterviewSession, _first_of(row)) or row
        if row is None or row.interview_type != "mock_interview" or owner not in (None, row.user_id):
            raise NotFoundError("Interview not found.")
        if s.get(UserListV4, user_id) is None:
            raise NotFoundError("This profile no longer exists.")
        if row.status == SessionStatus.IN_PROGRESS.value:
            raise UnprocessableEntityError("Finish the interview first. Then you can move it.")
        if row.user_id == user_id:
            return 0
        family = [row, *_extra_rounds(s, row.user_id, row.id)]
        ids = [x.id for x in family]
        s.execute(update(BuddyProfileSnapshot).where(BuddyProfileSnapshot.id.in_([x.profile_snapshot_id for x in family]),
                                                     BuddyProfileSnapshot.user_id == row.user_id).values(user_id=user_id))
        for x in family:
            x.user_id = user_id
        s.execute(update(BuddyCandidateFact).where(BuddyCandidateFact.session_id.in_(ids)).values(user_id=user_id))
        moved = s.execute(update(BuddyLearnerEvent).where(BuddyLearnerEvent.session_id.in_(ids)).values(user_id=user_id)).rowcount or 0
        s.flush()
        # Whether a question was new depends on the person, not on the answer.
        rows = _rows(s, user_id)
        for event in rows:
            if event.session_id in ids and not event.event_key.startswith("transfer:"):
                event.transfer = _is_transfer(rows, event.concept, event.question, event.happened_at, event.session_id)
    return moved


# ── facts ────────────────────────────────────────────────────────────────────
_STRONGEST = ("disputed", "corrected", "shown", "written", "said")


def _print(what: str, text: str) -> str:
    """A deleted "text" or "line" leaves only this behind, so the next resume can't bring it back and the words are gone."""
    return f"{what}:" + hashlib.sha1(" ".join(text.casefold().split()).encode()).hexdigest()


def _add_facts(s: Any, user_id: int, found: Iterable[dict], session_id: Optional[str], at: datetime) -> int:
    gone = set(s.scalars(select(BuddyCandidateFact.text).where(BuddyCandidateFact.user_id == user_id, BuddyCandidateFact.status == "deleted")))
    where = BuddyCandidateFact.session_id == session_id if session_id else BuddyCandidateFact.session_id.is_(None)
    have = {(row.kind, row.source, row.text) for row in s.scalars(select(BuddyCandidateFact).where(BuddyCandidateFact.user_id == user_id, where))}
    added = 0
    for one in found:
        key = (one["kind"], one["source"], one["text"])
        if one["text"] and key not in have and not gone & {_print("text", one["text"]), _print("line", one.get("sourceLine") or "")}:
            have.add(key)
            s.add(BuddyCandidateFact(user_id=user_id, kind=one["kind"], text=one["text"], source=one["source"], source_line=one.get("sourceLine") or "",
                                     status=one["status"], concept=one.get("concept") or "", session_id=session_id, created_at=at))
            added += 1
    return added


def without_lines(resume: str, lines: Iterable[str]) -> str:
    resume = inputs.clean_text(resume)
    for line in lines:
        # A line of the file may be broken in the middle, so any white space fits between two words.
        resume = re.sub(r"(?:- )?" + r"\s+".join(map(re.escape, line.split())), "", resume)
    return resume


def lines_to_avoid(user_id: int, resume: str) -> tuple[str, list[str]]:
    """(the resume without what this person denied or deleted and with what they corrected, its lines that did not fit with an
    answer). The facts are gone then, but the file still says it, and the next interview reads the file."""
    F = BuddyCandidateFact
    with db_session() as s:
        rows = s.execute(select(F.text, F.source_line, F.status, F.source, F.kind)
                         .where(F.user_id == user_id, F.status.in_(("deleted", "disputed", "corrected")))).all()
    gone = {row.text for row in rows if row.status == "deleted"}
    lines, listed = inputs.usable_lines(resume), inputs.resume_skills(resume)
    drop = {line for line in {*lines, *(x["line"] for x in listed)} if gone & {_print("line", line), _print("text", line)}}
    skills = [re.compile(rf"(?<!\w){re.escape(x['skill'])}(?!\w),?", re.I) for x in listed if _print("text", x["skill"]) in gone]
    # "Built it with and PostgreSQL" can't be read out, so a line about real work goes as a whole.
    drop |= {line for line in lines if any(skill.search(line) for skill in skills)}
    if drop or skills:
        resume = without_lines(resume, drop)
        for skill in skills:
            resume = skill.sub("", resume)
    if fixed := [row.text for row in rows if row.status == "corrected" and row.kind == "project" and row.text not in resume]:
        resume = "\n".join([resume.rstrip(), "Projects", *(f"- {text}" for text in fixed)])
    doubt = {row.source_line for row in rows if row.status == "disputed" and row.source in ("resume", "project")}
    return resume, [line for line in lines if line[:600] in doubt and line not in drop]


def add_facts(user_id: int, found: Iterable[dict], session_id: Optional[str] = None, at: Optional[datetime] = None) -> int:
    """Facts as `facts.py` makes them. What this person deleted is not added again."""
    with db_session() as s:
        return _add_facts(s, user_id, list(found), session_id, at or utc_now())


def facts(user_id: int, *, old: bool = False) -> list[dict[str, Any]]:
    """The fact list, newest first. The same fact from several interviews is one line. With `old`, also the lines that
    are only on an earlier resume (status "old"): they are shown, but Buddy asks nothing about them."""
    with db_session() as s:
        rows = list(s.scalars(select(BuddyCandidateFact).where(BuddyCandidateFact.user_id == user_id, BuddyCandidateFact.status != "deleted")
                              .order_by(BuddyCandidateFact.created_at.desc(), BuddyCandidateFact.id)))
    newest = next((row for row in rows if row.source == "resume"), None)
    on_resume = {row.text for row in rows if row.source == "resume" and row.session_id == newest.session_id}
    groups: dict[tuple[str, str, bool], list[BuddyCandidateFact]] = {}
    for row in rows:
        # What a job asks for never mixes with what the person did.
        groups.setdefault((row.kind, row.text.casefold(), row.source == "jd"), []).append(row)
    out = []
    for same in groups.values():
        best = min(same, key=lambda row: _STRONGEST.index(row.status) if row.status in _STRONGEST else len(_STRONGEST))
        status = "old" if all(row.source == "resume" and row.text not in on_resume for row in same) else best.status
        if status != "old" or old:
            out.append({"id": same[0].id, "kind": best.kind, "text": best.text, "source": best.source, "sourceLine": best.source_line,
                        "status": status, "concept": best.concept, "sessionId": best.session_id, "at": same[0].created_at, "times": len(same)})
    return out


def _forget_fact(s: Any, user_id: int, fact_id: str) -> BuddyCandidateFact:
    row = s.get(BuddyCandidateFact, fact_id)
    if row is None or row.user_id != user_id or row.status == "deleted":
        raise NotFoundError("Buddy doesn't have this any more.")
    same = [x.id for x in s.scalars(select(BuddyCandidateFact).where(BuddyCandidateFact.user_id == user_id, BuddyCandidateFact.kind == row.kind))
            if x.text.casefold() == row.text.casefold()]
    s.execute(delete(BuddyCandidateFact).where(BuddyCandidateFact.id.in_(same)))
    s.add(BuddyCandidateFact(user_id=user_id, kind=row.kind, text=_print("text", row.text), source="person", source_line="", status="deleted"))
    return row


def _forget_line(s: Any, user_id: int, line: str) -> None:
    """ "I never did that": everything that came from this resume line goes."""
    line = " ".join(line.split())[:600]
    s.flush()
    s.execute(delete(BuddyCandidateFact).where(BuddyCandidateFact.user_id == user_id, BuddyCandidateFact.source_line == line))
    s.add(BuddyCandidateFact(user_id=user_id, kind="project", text=_print("line", line), source="person", source_line="", status="deleted"))


def delete_fact(user_id: int, fact_id: str) -> None:
    with db_session() as s:
        _forget_fact(s, user_id, fact_id)


def correct_fact(user_id: int, fact_id: str, text: str) -> str:
    """The person's own words take the place of the fact. Returns the id of the new one."""
    text = " ".join(text.split())[:600]
    if not text:
        raise UnprocessableEntityError("Write what is right, or delete the line.")
    with db_session() as s:
        row = _forget_fact(s, user_id, fact_id)
        new = BuddyCandidateFact(user_id=user_id, kind=row.kind, text=text, source="person", source_line="You corrected this.",
                                 status="corrected", concept=concepts.find(text) or row.concept)
        s.add(new)
        s.flush()
        return new.id


# ── notes ────────────────────────────────────────────────────────────────────
def notes(user_id: int, kind: str) -> list[dict[str, Any]]:
    """Goals, preferences and the like, newest first."""
    with db_session() as s:
        return [{"id": row.id, "kind": row.kind, "text": row.text, "data": row.data, "at": row.created_at} for row in s.scalars(
            select(BuddyLearnerNote).where(BuddyLearnerNote.user_id == user_id, BuddyLearnerNote.kind == kind)
            .order_by(BuddyLearnerNote.created_at.desc(), BuddyLearnerNote.id))]


def add_note(user_id: int, kind: str, text: str, data: Optional[dict] = None) -> str:
    with db_session() as s:
        row = BuddyLearnerNote(user_id=user_id, kind=kind, text=text, data=data)
        s.add(row)
        s.flush()
        return row.id


def delete_note(user_id: int, note_id: str) -> bool:
    with db_session() as s:
        return bool(s.execute(delete(BuddyLearnerNote).where(BuddyLearnerNote.id == note_id, BuddyLearnerNote.user_id == user_id)).rowcount)


def forget_everything(user_id: int) -> dict[str, int]:
    """Erases what Buddy remembers. Interviews and their reports stay. The browser's old progress may not come back."""
    from buddy.services.buddy.coach import profiles

    with db_session() as s:
        out = {name: s.execute(delete(model).where(model.user_id == user_id)).rowcount or 0
               for name, model in (("events", BuddyLearnerEvent), ("facts", BuddyCandidateFact), ("notes", BuddyLearnerNote), ("plans", BuddyPrepPlan))}
    if not profiles.settings(user_id)["browserCopied"]:
        profiles.save_settings(user_id, {"browserCopied": utc_now().isoformat() + "Z"})
    return out


# ── practice pages ───────────────────────────────────────────────────────────
def _time(value: Any) -> Optional[datetime]:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at.astimezone(timezone.utc).replace(tzinfo=None) if at.tzinfo else at


def _record_id(user_id: int, question: str) -> str:
    """The same question of the same person always has the same row, also when two requests arrive together."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"buddy-progress:{user_id}:{question}"))


def progress(user_id: int) -> list[dict[str, Any]]:
    return [{"id": note["text"], **note["data"]} for note in reversed(notes(user_id, PROGRESS)) if note["data"] and not note["data"].get("deleted")]


def save_progress(user_id: int, items: Iterable[dict[str, Any]], from_browser: bool = False) -> int:
    """Keeps the records of the practice pages; returns how many changed. Sending the same again changes nothing, and an
    older record never wins over a newer one. `from_browser` = the one copy of what the browser had: refused once that
    is finished, so old progress can't come back."""
    from buddy.services.buddy.coach import profiles

    if from_browser and profiles.settings(user_id)["browserCopied"]:
        return 0
    items = sorted(items, key=lambda item: str(item.get("firstSolvedAt") or item.get("updatedAt") or ""))
    remember = memory_on(user_id)
    for _ in range(2):  # a second time when another request saved the same question just now
        try:
            return _save_progress(user_id, items, remember)
        except IntegrityError:
            continue
    return 0


def _save_progress(user_id: int, items: list[dict[str, Any]], remember: bool) -> int:
    now, changed = utc_now(), 0
    with db_session() as s:
        events = _rows(s, user_id) if remember and any(item.get("status") == "solved" for item in items) else []
        keys = {event.event_key for event in events}
        for item in items:
            question = str(item["id"])
            new = {key: value for key, value in item.items() if key != "id" and value is not None}
            new["updatedAt"] = new.get("updatedAt") or now.isoformat() + "Z"
            row = s.get(BuddyLearnerNote, _record_id(user_id, question))
            old = (row.data or {}) if row else {}
            if old and (_time(new["updatedAt"]) or now) < (_time(old.get("updatedAt")) or now):
                continue
            if new == old:
                continue
            if row is None:
                s.add(BuddyLearnerNote(id=_record_id(user_id, question), user_id=user_id, kind=PROGRESS, text=question, data=new))
            else:
                row.data = new
            changed += 1
            # Only the moment it gets solved counts. Otherwise a later note on the page would bring back an erased event.
            if remember and new.get("status") == "solved" and old.get("status") != "solved" and f"practice:{question}" not in keys:
                if event := _solved(user_id, question, new, events, now):
                    s.add(event)
                    events.append(event)
                    keys.add(event.event_key)
        s.flush()
        if s.scalar(select(UserListV4.id).where(UserListV4.id == user_id)) is None:
            raise NotFoundError("This profile no longer exists.")
    return changed


def _solved(user_id: int, question: str, record: dict, earlier: list[BuddyLearnerEvent], now: datetime) -> Optional[BuddyLearnerEvent]:
    concept = concepts.of_page(_topic(question))
    if not concept:
        return None
    at = min(_time(record.get("firstSolvedAt")) or _time(record["updatedAt"]) or now, now)
    ref = question_ref(question)
    fields = {"at": at, "concept": concept, "level": question_level(question), "question": ref, "mode": "coach"}
    if _topic(question) in concepts.DESIGN_CONCEPT:
        # A design page has no test: ticking it off means that the answer was read.
        return _new_event(user_id, f"practice:{question}", {**fields, "kind": "lesson", "explained": True})
    hints, opened = int(record.get("hints") or 0), record.get("solutionOpened")
    # Older records don't say whether there was help, so they count as solved with one hint.
    score = 3.5 if hints == 1 or (opened is None and "hints" not in record) else 4.0 if hints == 0 else 3.25
    return _new_event(user_id, f"practice:{question}", {
        **fields, "kind": "practice", "family": "build", "score": score, "hints": hints, "explained": bool(opened),
        "transfer": _is_transfer(earlier, concept, ref, at, None)})


def read_lesson(user_id: int, page: str, minutes: float) -> bool:
    """A lesson that was really read, once a day. A minute or less is only a look."""
    concept = concepts.of_page(page)
    if concept is None:
        raise NotFoundError("There is no lesson with this name.")
    if minutes <= 1 or not memory_on(user_id):
        return False
    return add_event(user_id, key=f"lesson:{page}:{utc_now().date()}", kind="lesson", concept=concept, explained=True, question=f"lesson:{page}")


@lru_cache(maxsize=1)
def _walkthroughs() -> dict[str, str]:
    """Practice question → its Blind walkthrough. The interview has the same problem as "blind:<walkthrough>"."""
    from buddy.services.buddy.blueprint.report import _site

    return {page: guide for guide, pages in _site()["pages"].items() for page in pages}


def question_ref(question: str) -> str:
    """The name of a practice question in an interview, so solving it there again is not "unseen"."""
    if _topic(question) in concepts.DESIGN_CONCEPT:
        return f"design:{question}"
    guide = _walkthroughs().get(question)
    return f"blind:{guide}" if guide else question


@lru_cache(maxsize=1)
def _coding_levels() -> dict[str, str]:
    """Difficulty of each coding question, from the data files of the page (one row for each question, in order)."""
    from buddy.services.buddy.blueprint.report import PAGES

    out = {}
    for path in (PAGES / "practice" / "data").glob("*.ts"):
        text = path.read_text(encoding="utf-8")
        topic = re.search(r"rowsToQuestions\('([\w-]+)'", text)
        rows = re.findall(r"""^\s*\[\s*(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"),\s*'([EMH])',""", text, re.M)
        if topic:
            out |= {f"{topic[1]}-{number}": {"E": "easy", "M": "medium", "H": "hard"}[level] for number, level in enumerate(rows, 1)}
    return out


def question_level(question: str) -> str:
    """ "easy" when it is not known, so that nobody gets more proof than they earned."""
    from buddy.practice.sql_questions import BY_ID

    return BY_ID[question].difficulty.lower() if question in BY_ID else _coding_levels().get(question, "easy")
