"""TechPlanGenerator — the M1 step of Buddy Tech.

Order of work (tech_interview.md §5.1):

  1. read the challenge's technical_interview config (TechTrackResolver);
  2. select problems in code (problem_bank.select_problems);
  3. build a complete DETERMINISTIC plan from the bank: opening, problem
     intros, prompts, follow-ups filtered by the level's escalation cap,
     closing — an interview can run on this alone;
  4. optionally polish the spoken text with `m1_tech` (BUDDY_TECH_M1_LLM).
     Every LLM field is validated (length, no evaluative words, no solution
     leakage) and dropped back to the deterministic text when it fails.

Runs in the claim-extraction job slot instead of M0 + chronology + M1, so a
tech session is ready in about a second (or one LLM call with the polish).
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import re
import threading
import time
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select, update

from buddy.container import Container
from buddy.db import db_session
from buddy.tech import problem_bank
from buddy.tech.config import tech_config
from buddy.tech.constants import (
    BUDDY_TECH_INTERVIEW_TYPE,
    EVALUATIVE_WORDS,
    LANGUAGE_LABELS,
    LEVEL_DIFFICULTY,
    PROBLEM_SECTIONS,
    SECTION_BEHAVIORAL,
    SECTION_CODING,
    SECTION_DEEP_DIVE,
    SECTION_DESIGN,
    SECTION_DISCUSSION,
    SECTION_WARMUP,
)
from buddy.tech.llm import call_json, clean_text
from buddy.tech.resolver import TechTrackResolver

logger = logging.getLogger("buddy.tech.plan")

PLAN_TRACK = BUDDY_TECH_INTERVIEW_TYPE
PLAN_VERSION = 1


def is_tech_plan(plan: Any) -> bool:
    return isinstance(plan, dict) and plan.get("track") == PLAN_TRACK


def _first_name(full: Optional[str]) -> str:
    name = (full or "").strip().split()
    return name[0] if name else "there"


def _join_languages(langs: list[str]) -> str:
    labels = [LANGUAGE_LABELS.get(lang, lang) for lang in langs]
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " or " + labels[-1]


def _format_sentence(sections: list[dict[str, Any]], duration: int) -> str:
    # One phrase per run of same-type sections (three discussion topics are
    # three sections but one part of the interview).
    merged: list[dict[str, Any]] = []
    for sec in sections:
        if merged and merged[-1]["type"] == sec["type"]:
            merged[-1] = {**merged[-1], "minutes": merged[-1]["minutes"] + sec["minutes"], "count": merged[-1].get("count", 1) + 1}
        else:
            merged.append(dict(sec))
    parts = []
    for s in merged:
        t, m = s["type"], int(round(s["minutes"]))
        if t == SECTION_WARMUP:
            parts.append(f"a short warm-up problem")
        elif t == SECTION_CODING:
            parts.append(f"about {m} minutes on {'a coding problem' if s.get('count', 1) == 1 else 'two coding problems'}")
        elif t == SECTION_DESIGN:
            parts.append(f"about {m} minutes on a system design discussion")
        elif t == SECTION_BEHAVIORAL:
            parts.append(f"about {m} minutes on a few questions about your past work")
        elif t == SECTION_DEEP_DIVE:
            parts.append(f"about {m} minutes going deep on one project from your own work")
        elif t == SECTION_DISCUSSION and s.get("bankQuestion"):
            parts.append(f"about {m} minutes on {s.get('count', 1)} practical questions")
        elif t == SECTION_DISCUSSION:
            parts.append(f"about {m} minutes talking through a few technical topics from your day-to-day work")
    body = ", then ".join(parts) if parts else "a technical discussion"
    return f"Here's how the next {duration} minutes will go: a couple of minutes to get to know you, then {body}, and the last few minutes are yours for questions."


def deterministic_opening(name: str, sections: list[dict[str, Any]], duration: int, languages: list[str]) -> str:
    has_code = any(s["type"] in (SECTION_CODING, SECTION_WARMUP) for s in sections)
    lines = [f"Hi {name}, I'm Buddy, thanks for joining.", _format_sentence(sections, duration)]
    lines.append("Think out loud as much as you like, it helps me follow your reasoning, and clarifying questions are always welcome.")
    if has_code:
        lines.append(
            f"If you get stuck I may offer a hint; that's a normal part of the process. You can code in {_join_languages(languages)}, using the selector in the editor."
        )
    lines.append("To start, could you give me a one-minute overview of your background?")
    return " ".join(lines)


def deterministic_problem_intro(section: dict[str, Any], problem: dict[str, Any], ordinal: int) -> str:
    kind = section["type"]
    if kind == SECTION_BEHAVIORAL:
        lead = "Let's talk about some of your past work." if ordinal == 0 else "Here's another one."
        return f"{lead} {problem['statement']}"
    if kind == SECTION_DEEP_DIVE:
        return problem["statement"]
    if kind == SECTION_DISCUSSION:
        lead = "Let's talk through some technical topics." if ordinal == 0 else "Let's switch topics."
        return f"{lead} {problem['statement']}"
    if kind == SECTION_DESIGN:
        return (
            f"Let's move to the design discussion. The prompt is on your screen: {problem['title'].lower()}. "
            "Start wherever you like; asking about requirements first is a good idea."
        )
    lead = "Let's start with a short warm-up." if kind == SECTION_WARMUP else (
        "Let's move on to the coding problem." if ordinal == 0 else "Let's try one more problem."
    )
    return (
        f"{lead} It's on your screen now: {problem['title'].lower()}. Take a moment to read it, "
        "and feel free to ask any clarifying questions before you start."
    )


def _level_follow_ups(problem: dict[str, Any], level: str) -> list[dict[str, Any]]:
    cap = LEVEL_DIFFICULTY.get(level, LEVEL_DIFFICULTY["L4"])[3]
    return [f for f in problem.get("followUps", []) if int(f.get("escalation", 1)) <= cap]


def build_deterministic_plan(
    *, config: dict[str, Any], candidate_name: str, candidate_summary: str, session_id: str, user_id: Optional[int],
    context: Optional[Any] = None,
) -> tuple[dict[str, Any], list[str]]:
    from buddy.tech.profile import CandidateContext, deep_dive_problem

    context = context or CandidateContext()
    context_text = context.text
    level = config["targetLevel"]
    from buddy.tech.profile import infer_role_families

    # Local addition: the coding problems should fit the role (problem_bank.select_problems).
    role_families = list(config.get("roleFamilies") or []) or infer_role_families(context.job_title, context.job_description)
    # Local addition: chosen coding topics. Each coding section prefers the
    # topic at the front; a topic that was used moves to the back, so a warm-up
    # and a main problem cover two different chosen topics when they can.
    topics_left = list(config.get("codingTopics") or [])
    # Local addition: the spoken parts (deep dive, discussion, design, behavioral)
    # follow the interview layer; coding and the hire decision stay at targetLevel.
    spoken_level = config.get("interviewLevel") or level
    seen = problem_bank.problems_seen_by_user(user_id) if user_id is not None else set()
    used: set[str] = set(seen)
    sections_out: list[dict[str, Any]] = []
    chosen_all: list[str] = []
    counters: dict[str, int] = {}
    for sec in config["sections"]:
        stype = sec["type"]
        if stype not in PROBLEM_SECTIONS:
            counters[stype] = counters.get(stype, 0) + 1
            sections_out.append({"sectionId": stype, "type": stype, "minutes": sec["minutes"]})
            continue
        if stype == SECTION_DEEP_DIVE:
            # Built from the candidate's own résumé, not the bank.
            counters[stype] = counters.get(stype, 0) + 1
            section_id = f"{stype}_{counters[stype]}"
            problem = deep_dive_problem(context, section_id)
            sections_out.append(
                {
                    "sectionId": section_id,
                    "type": stype,
                    "minutes": sec["minutes"],
                    "problemId": problem["id"],
                    "problemTitle": problem["title"],
                    "problemIntro": deterministic_problem_intro(sec, problem, 0),
                    "followUps": _level_follow_ups(problem, spoken_level),
                    "probes": [],
                    "levelNotes": "",
                    "inlineProblem": problem,
                }
            )
            continue
        if stype == SECTION_DISCUSSION and sec.get("questions"):
            # Local addition: recruiter question bank — each question is asked as
            # written, as its own discussion section (scored on its own).
            per_q = sec["minutes"] / len(sec["questions"])
            for ordinal, q in enumerate(sec["questions"]):
                counters[stype] = counters.get(stype, 0) + 1
                section_id = f"{stype}_{counters[stype]}"
                follow = [{"id": f"bank_probe_{ordinal}", "escalation": 1,
                           "spoken": "How would you check that this approach actually works?"}]
                # The full problem shape (as the deep dive's inline problem), so the
                # candidate view and the brain read it like a bank problem.
                problem = {"id": f"bank_{ordinal}", "kind": "discussion", "title": q.get("competency") or f"Question {ordinal + 1}",
                           "statement": q["question"], "constraints": [], "examples": [], "difficulty": 3, "topics": [],
                           "levels": [spoken_level], "expectedMinutes": round(per_q, 1), "optimalComplexity": {}, "clarifications": [],
                           "hintLadder": [], "follow_ups": follow, "followUps": follow, "rubricAnchors": {}, "pitfalls": [],
                           "signature": {}, "starterCode": {}, "referenceSolution": {},
                           "extra": {"competency": "knowledge", "bankQuestionId": q["id"], "source": "question_bank"},
                           "status": "approved", "exposureCount": 0}
                sections_out.append({
                    "sectionId": section_id, "type": stype, "minutes": round(per_q, 1), "problemId": problem["id"],
                    "problemTitle": problem["title"], "bankQuestion": True,
                    "problemIntro": ("Let's go through some practical questions. " if ordinal == 0 else "") + q["question"],
                    "followUps": follow, "probes": [], "levelNotes": "", "inlineProblem": problem,
                })
            continue
        jd_text = context.job_description
        sec_level = level if stype in (SECTION_CODING, SECTION_WARMUP) else spoken_level
        sec_topics = topics_left if stype in (SECTION_CODING, SECTION_WARMUP) else None
        picked = problem_bank.select_problems(sec, sec_level, seed=session_id, exclude=used, context_text=context_text,
                                              jd_text=jd_text, role_families=role_families, coding_topics=sec_topics)
        if not picked:
            # Seen everything: allow repeats rather than failing the interview.
            picked = problem_bank.select_problems(sec, sec_level, seed=session_id, exclude=set(chosen_all),
                                                  context_text=context_text, jd_text=jd_text, role_families=role_families,
                                                  coding_topics=sec_topics)
        if sec_topics:
            from buddy.tech.constants import problem_coding_topics

            for pid in picked:
                covered = problem_coding_topics((problem_bank.load_problem(pid) or {}).get("topics"))
                topics_left = [t for t in topics_left if t not in covered] + [t for t in topics_left if t in covered]
        per_problem_minutes = sec["minutes"] / max(1, len(picked))
        for ordinal, pid in enumerate(picked):
            problem = problem_bank.load_problem(pid)
            if problem is None:
                continue
            used.add(pid)
            chosen_all.append(pid)
            counters[stype] = counters.get(stype, 0) + 1
            sections_out.append(
                {
                    "sectionId": f"{stype}_{counters[stype]}",
                    "type": stype,
                    "minutes": round(per_problem_minutes, 1),
                    "problemId": pid,
                    # Local fix: the problem as it is now (statement, rubric, tests version).
                    "pinnedProblem": problem_bank.pinned(problem),
                    "problemTitle": problem["title"],
                    "problemIntro": deterministic_problem_intro(sec, problem, ordinal),
                    "followUps": _level_follow_ups(problem, sec_level) if stype not in (SECTION_BEHAVIORAL,) else problem.get("followUps", []),
                    "probes": [],
                    "levelNotes": "",
                    "adaptive": stype == SECTION_CODING and not sec.get("problem_ids") and "difficulty" not in sec,
                }
            )
    plan = {
        "track": PLAN_TRACK,
        "version": PLAN_VERSION,
        "candidateName": candidate_name,
        "candidateSummary": candidate_summary[:600],
        "targetLevel": level,
        "interviewLevel": spoken_level,
        "roleFamilies": role_families,
        "codingTopics": list(config.get("codingTopics") or []),
        "format": config["format"],
        "durationMinutes": config["durationMinutes"],
        "languages": config["languages"],
        "policy": config["policy"],
        "candidateFeedback": config["candidateFeedback"],
        "companyFaq": config["companyFaq"],
        "opening": deterministic_opening(candidate_name, sections_out, config["durationMinutes"], config["languages"]),
        "closing": (
            "Thanks so much for your time today, I enjoyed the conversation. The recruiting team will be in touch "
            "with next steps. Have a great rest of your day."
        ),
        "sections": sections_out,
        "llmPolished": False,
    }
    return plan, chosen_all


_EVAL_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in EVALUATIVE_WORDS) + r")\b", re.I)


def _safe_spoken(text: Any, max_words: int, forbidden: list[str]) -> Optional[str]:
    cleaned = clean_text(text, max_words)
    if not cleaned or len(cleaned.split()) < 4:
        return None
    if _EVAL_RE.search(cleaned):
        return None
    lowered = cleaned.lower()
    if any(term and term.lower() in lowered for term in forbidden):
        return None
    return cleaned


def _leak_terms(problem: dict[str, Any]) -> list[str]:
    """Words that would give the approach away if spoken in an intro."""
    approach = (problem.get("referenceSolution") or {}).get("approach", "")
    common = {"hash map", "hashmap", "two pointers", "sliding window", "heap", "deque", "bfs", "dfs", "stack", "sort", "union-find", "topological"}
    return [t for t in common if t in approach.lower()]


def polish_plan(plan: dict[str, Any], session_id: str, track_challenge_id: Optional[int]) -> dict[str, Any]:
    payload_sections = []
    leaks: dict[str, list[str]] = {}
    for sec in plan["sections"]:
        if not sec.get("problemId") or sec.get("inlineProblem"):
            continue
        problem = problem_bank.section_problem(sec) or {}
        leaks[sec["sectionId"]] = _leak_terms(problem)
        payload_sections.append(
            {
                "sectionId": sec["sectionId"],
                "type": sec["type"],
                "minutes": sec["minutes"],
                "problem": {
                    "title": problem.get("title"),
                    "statement": problem.get("statement"),
                    "optimalComplexity": problem.get("optimalComplexity"),
                    "pitfalls": problem.get("pitfalls"),
                },
            }
        )
    result = call_json(
        prompt_key="m1_tech",
        call_type="m1_tech",
        payload={
            "candidateName": plan["candidateName"],
            "targetLevel": plan["targetLevel"],
            "format": plan["format"],
            "durationMinutes": plan["durationMinutes"],
            "languages": plan["languages"],
            "candidateSummary": plan["candidateSummary"],
            "sections": payload_sections,
        },
        session_id=session_id,
        track_challenge_id=track_challenge_id,
        max_tokens=600,
        temperature=0.4,
    )
    if result is None:
        return plan
    data = result.data
    polished = dict(plan)
    # The opening and closing stay deterministic. The opening carries the X1
    # rules (format, exact timing, hints, languages) and small models were
    # seen inventing facts there ("we'll be coding" in a no-code screen, wrong
    # minutes); the closing must never hint at an outcome.
    by_id = {s.get("sectionId"): s for s in data.get("sections", []) if isinstance(s, dict)}
    new_sections = []
    for sec in plan["sections"]:
        sec = dict(sec)
        got = by_id.get(sec["sectionId"])
        if got and sec.get("problemId"):
            intro = _safe_spoken(got.get("problemIntro"), 55, leaks.get(sec["sectionId"], []))
            if intro and sec["type"] not in (SECTION_BEHAVIORAL, SECTION_DISCUSSION):
                sec["problemIntro"] = intro
            probes = [
                p for p in (_safe_spoken(x, 25, leaks.get(sec["sectionId"], [])) for x in (got.get("probes") or [])[:3]) if p
            ]
            sec["probes"] = probes
            notes = clean_text(got.get("levelNotes"), 45)
            sec["levelNotes"] = notes
        new_sections.append(sec)
    polished["sections"] = new_sections
    polished["llmPolished"] = True
    polished["planModel"] = result.model
    return polished


class TechPlanGenerator:
    def prepare(self, session_id: str) -> None:
        """Worker entry point (replaces M0 + chronology + M1 for tech sessions)."""
        from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewSession, BuddyProfileSnapshot
        from buddy.models.platform import UserListV4
        from buddy.services.buddy.audit_log_service import AuditLogService
        from buddy.services.buddy.types.enums import PlanGenerationStatus

        def mark(status: PlanGenerationStatus, error: Optional[str] = None) -> None:
            with db_session() as s:
                s.execute(
                    update(BuddyInterviewSession)
                    .where(BuddyInterviewSession.id == session_id)
                    .values(plan_generation_status=status.value, plan_generation_error=error)
                    .execution_options(synchronize_session=False)
                )

        with db_session() as s:
            existing = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)).first()
            session = s.get(BuddyInterviewSession, session_id)
        if session is None:
            return
        if existing is not None and is_tech_plan(existing.plan_json):
            mark(PlanGenerationStatus.READY)
            return
        mark(PlanGenerationStatus.RUNNING)
        started = time.time()
        try:
            problem_bank.seed_problem_bank()  # no-op unless the bank is empty or stale
            config = Container.get(TechTrackResolver).config_for_session(session.track_challenge_id)
            raw: dict[str, Any] = {}
            with db_session() as s:
                snap = s.get(BuddyProfileSnapshot, session.profile_snapshot_id) if session.profile_snapshot_id else None
                raw = (snap.raw_profile if snap is not None else None) or {}
                user = s.get(UserListV4, session.user_id)
            app = raw.get("applicationData") if isinstance(raw.get("applicationData"), dict) else {}
            from buddy.tech.profile import load_context

            try:
                context = load_context(session)
            except Exception:  # noqa: BLE001 - tailoring is best-effort
                logger.exception("[TechPlan] candidate context failed; selecting without tailoring")
                context = None
            full_name = app.get("fullName") or (user.full_name if user is not None else None)
            summary = str(app.get("summary") or "")
            years = app.get("yearsOfExperience")
            if years:
                summary = f"{years} years of experience. {summary}".strip()
            plan, chosen = build_deterministic_plan(
                config=config,
                candidate_name=_first_name(full_name),
                candidate_summary=summary,
                session_id=session_id,
                user_id=session.user_id,
                context=context,
            )
            with db_session() as s:
                row = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)).first()
                if row is None:
                    row = BuddyInterviewPlan(session_id=session_id, plan_json=plan, prompt_version="tech-1", generated_at=utc_now())
                    s.add(row)
                else:
                    row.plan_json = plan
                    row.generated_at = utc_now()
                row.generation_ms = int((time.time() - started) * 1000)
                row.is_scaffold = 0
            problem_bank.bump_exposure(chosen)
            mark(PlanGenerationStatus.READY)
            if tech_config().m1_llm:
                # The deterministic plan is complete, so the candidate never
                # waits for the model: the polish runs in the background and is
                # merged into sections that haven't started yet.
                threading.Thread(
                    target=polish_in_background, args=(session_id, plan, session.track_challenge_id),
                    name="buddy-tech-polish", daemon=True,
                ).start()
            Container.get(AuditLogService).append(
                session_id, "system", None, "tech.plan_ready",
                {"problems": chosen, "targetLevel": config["targetLevel"], "llmPolished": plan.get("llmPolished")},
            )
            logger.info("[TechPlan] plan ready %s", {"sessionId": session_id, "problems": chosen, "ms": int((time.time() - started) * 1000)})
        except Exception as err:  # noqa: BLE001
            logger.exception("[TechPlan] plan generation failed %s", {"sessionId": session_id})
            mark(PlanGenerationStatus.FAILED, str(err)[:500])


def polish_in_background(session_id: str, base_plan: dict[str, Any], track_challenge_id: Optional[int]) -> None:
    from buddy.models.buddy import BuddyInterviewSession

    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
    if session is None or session.started_at is not None:
        # The interview already started: a polish now would compete with the
        # live turns for the model, for text the candidate may never hear.
        return
    try:
        polished = polish_plan(base_plan, session_id, track_challenge_id)
    except Exception:  # noqa: BLE001 - polish is optional
        logger.exception("[TechPlan] m1_tech polish failed; keeping the deterministic plan")
        return
    if not polished.get("llmPolished"):
        return
    from buddy.tech.brain import TechBrain

    brain = Container.get(TechBrain)
    with brain._lock(session_id):
        current = load_tech_plan(session_id)
        ts = brain._read_tech_state(session_id)
        # Sections up to the current one were already introduced; leave them.
        presented = ts.get("sectionIdx", 0) if isinstance(ts, dict) and ts.get("v") else -1
        by_id = {s["sectionId"]: s for s in polished["sections"]}
        applied = 0
        for i, sec in enumerate(current["sections"]):
            got = by_id.get(sec["sectionId"])
            if i <= presented or got is None or got.get("problemId") != sec.get("problemId"):
                continue
            sec.update(problemIntro=got.get("problemIntro"), probes=got.get("probes", []), levelNotes=got.get("levelNotes", ""))
            applied += 1
        current["llmPolished"] = applied > 0
        current["planModel"] = polished.get("planModel")
        brain._save_plan(session_id, current)
    logger.info("[TechPlan] background polish merged %s", {"sessionId": session_id, "sections": applied})


def load_tech_plan(session_id: str) -> dict[str, Any]:
    from buddy.models.buddy import BuddyInterviewPlan
    from buddy.services.buddy.brain.brain_errors import PlanUnavailableError

    with db_session() as s:
        row = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)).first()
        plan = row.plan_json if row is not None else None
    if not is_tech_plan(plan):
        raise PlanUnavailableError(session_id, "missing" if plan is None else "invalid")
    return plan
