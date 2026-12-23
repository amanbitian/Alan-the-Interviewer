"""Recruiter question bank for the domain track (improved mode only).

A challenge can list the questions it wants asked, in order:

    alan_configuration.question_bank = [
        {"id": "Q01", "question": "...", "competency": "Judge calibration"},
        "a bare question string also works",
    ]

When it does, the plan is built here, without an LLM call: a short background
opener, one `bankN` stage per listed question (asked verbatim, with Buddy's own
live follow-ups and judging), then the candidate's questions. The tool-centred
17-stage domain script and its tool-proficiency must-have do not apply to such
an interview, so the verdict comes from the answer scores instead (see
`bank_decision`). Without a bank nothing here runs.
"""
from __future__ import annotations

import re
import statistics
from typing import Any, Iterable, Optional

BANK_STAGE_RE = re.compile(r"^bank\d+\Z", re.ASCII)
BANK_PLAN_VERSION = "M1_domain_bank_1"
MAX_BANK_QUESTIONS = 40
# One live follow-up per question by default: enough to probe a thin answer
# without doubling the interview.
DEFAULT_BANK_FOLLOWUPS = 1
# Mean answer score (1-5 rubric) at or above which a bank interview passes.
# Scores are the weighted live + background answer scores (answer_rescorer.combine),
# which read accurately for weak and middling candidates and ~0.1 low for strong
# ones; on that scale 3.3 matches the reviewers' 3.5 bar best (eval workbook, 69
# candidates: 82.6% agreement, and none the reviewers passed fails).
BANK_PASS_SCORE = 3.3
# A pass this close to the bar goes to a recruiter instead of straight to the
# next stage (eval workbook: 24 automatic passes, 21 of them reviewer passes;
# 22 borderline passes to a recruiter).
BANK_REVIEW_BAND = 0.3

CANDIDATE_QUESTIONS = "What questions do you have about the role or the process?"

# `question_bank: "auto"`: the bank is written from the job description by the
# background model (plan_generator._auto_question_bank).
AUTO_BANK_SYSTEM = (
    "You write a spoken screening interview for the job described. Return exactly the requested number of "
    "questions that test the skills this job needs, the way a senior practitioner would. Rules: each question is "
    "a practical case or a concrete decision from the job's own work (numbers or a specific situation where they "
    "help) in at most 40 words, answerable by speaking for one to two minutes; one ask per question; no trivia, no definitions, no "
    "'which feature of tool X' questions, no yes/no questions, nothing personal. Cover a spread: fundamentals "
    "applied to a case, a practical investigation, a calculation or estimate where the job uses one, a change "
    "of constraints, verifying a result before acting, and a decision or handoff to a stakeholder. Pitch them at "
    "the stated level. Speak to the candidate as \"you\". Return only JSON: "
    '{"questions": [{"competency": "short skill name", "question": "the question"}]}'
)
_AUTO_BAD = re.compile(r"\b(which (feature|function|library|module|command)|what is the definition|define the term|"
                       r"how many years|tell me about yourself)\b", re.IGNORECASE)


def clean_auto_bank(raw: Any) -> list[dict[str, str]]:
    """The usable questions from the model's bank: one ask, a sane length, no trivia."""
    items = raw.get("questions") if isinstance(raw, dict) else None
    out: list[dict[str, str]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        q = " ".join(str(item.get("question") or "").split())
        if not (25 <= len(q) <= 400) or q.count("?") > 1 or _AUTO_BAD.search(q):
            continue
        out.append({"question": q, "competency": " ".join(str(item.get("competency") or "").split())[:60]})
    return out


def is_bank_stage(stage_id: Any) -> bool:
    return isinstance(stage_id, str) and bool(BANK_STAGE_RE.match(stage_id))


def is_bank_plan(plan: Any) -> bool:
    """The plan schema keeps only known keys, so the marker is the stage ids."""
    return isinstance(plan, dict) and (
        plan.get("planVersion") == BANK_PLAN_VERSION
        or any(isinstance(s, dict) and is_bank_stage(s.get("stageId")) for s in plan.get("stages") or [])
    )


def question_bank(buddy_config: Any) -> list[dict[str, str]]:
    """The configured questions, cleaned; empty when none are set (or outside
    improved mode)."""
    from buddy.config import get_properties

    if not get_properties().improved or not isinstance(buddy_config, dict):
        return []
    raw = buddy_config.get("question_bank") or buddy_config.get("questionBank")
    if raw == "trending":
        # Local addition: questions stored by live research (buddy.research),
        # chosen with `trending: {company, role, count, round_types}`.
        from buddy.research.service import bank_from_spec

        raw = bank_from_spec(buddy_config.get("trending"))
    if not isinstance(raw, list):
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        if isinstance(item, str):
            item = {"question": item}
        if not isinstance(item, dict):
            continue
        question = " ".join(str(item.get("question") or "").split())
        if not question or question.casefold() in seen:
            continue
        seen.add(question.casefold())
        out.append({
            "id": str(item.get("id") or f"Q{i + 1:02d}"),
            "question": question,
            "competency": " ".join(str(item.get("competency") or "").split()),
        })
        if len(out) >= MAX_BANK_QUESTIONS:
            break
    return out


def _followups(buddy_config: Any) -> int:
    value = (buddy_config or {}).get("question_bank_followups") if isinstance(buddy_config, dict) else None
    return value if type(value) is int and 0 <= value <= 3 else DEFAULT_BANK_FOLLOWUPS


def build_bank_plan(
    bank: list[dict[str, str]],
    *,
    domain: Optional[str],
    tools: Iterable[str],
    first_name: Optional[str],
    buddy_config: Any = None,
) -> dict[str, Any]:
    """The raw domain-shaped plan for a question bank (run it through the domain
    normaliser like any other domain plan)."""
    tools = [t for t in tools if isinstance(t, str) and t.strip()]
    field = (domain or "").strip()
    if field and not field[:2].isupper():
        field = field[0].lower() + field[1:]
    where = f" in {field}" if field else ""
    stages: list[dict[str, Any]] = [{
        "stageId": "background_intro",
        "primaryQuestion": (
            f"Hi {first_name or 'there'}, thanks for joining. To start, give me a short overview of your "
            f"background and the kind of work you do{where}."
        ),
        "targetClaim": "Relevant background for the role.",
        "evidenceObjective": "A short overview of their background and recent work.",
        "minimumSufficientEvidence": "Names their recent role and the kind of work they own.",
        "depthBudget": 0,
        "skippable": False,
        "depthTier": "surface",
        "branches": {},
    }]
    followups = _followups(buddy_config)
    for n, item in enumerate(bank):
        competency = item.get("competency") or "the question asked"
        stages.append({
            "stageId": f"bank{n}",
            "stageLabel": item.get("competency") or f"Question {n + 1}",
            "bankQuestionId": item["id"],
            "primaryQuestion": item["question"],
            "targetClaim": competency,
            "evidenceObjective": f"{competency}: a correct, specific answer to the question asked.",
            "minimumSufficientEvidence": (
                "Answers the question asked with a sound method, the specific steps or numbers it needs, "
                "and how they would check the result."
            ),
            "depthBudget": followups,
            "skippable": False,
            "depthTier": "surface",
            "branches": {},
        })
    stages.append({
        "stageId": "candidate_questions",
        "primaryQuestion": CANDIDATE_QUESTIONS,
        "targetClaim": None,
        "evidenceObjective": "Invite their own questions about the role or the process.",
        "minimumSufficientEvidence": "Any question, or none.",
        "depthBudget": 1,
        "skippable": False,
        "depthTier": "surface",
        "branches": {},
    })
    return {
        "planVersion": BANK_PLAN_VERSION,
        "sessionMeta": {"domain": domain, "application": tools[0] if tools else None, "applications": tools},
        "stages": stages,
    }


def bank_format_line(count: int, domain: Optional[str]) -> str:
    field = (domain or "").strip()
    if field and not field[:2].isupper():
        field = field[0].lower() + field[1:]
    about = f" on {field}" if field else ""
    return (
        f"Here's how this will go: I'll ask you {count} questions{about}, mostly practical cases, "
        "and keep a few minutes at the end for your questions."
    )


FOLLOWUP_LIFT = 1  # how far a follow-up answer may raise a question's score


def question_score(answers: list[Any]) -> Optional[float]:
    """One question's score from its answers in turn order. Each item is a score
    or (score, is_answer_to_the_question): an answer to the bank question itself
    (the first one, or the same question asked again after an off-target or
    recycled answer) can set the score; an answer to a follow-up probe may lift
    it by at most FOLLOWUP_LIFT and never lowers it (a thin "nothing more to add"
    after a good answer costs nothing).

    Local change after the eval run: taking the best answer in the stage let a
    probed follow-up carry a weak first answer all the way up, which put live
    question scores ~0.2 above the reviewers' (who grade the answer to the
    question asked) and most verdict errors were false passes."""
    base: Optional[float] = None
    best_probe: Optional[float] = None
    for n, item in enumerate(answers):
        score, direct = item if isinstance(item, tuple) else (item, n == 0)
        if not isinstance(score, (int, float)):
            continue
        if direct or base is None:
            base = float(score) if base is None else max(base, float(score))
        else:
            best_probe = float(score) if best_probe is None else max(best_probe, float(score))
    if base is None:
        return None
    if best_probe is not None and best_probe > base:
        return min(best_probe, base + FOLLOWUP_LIFT)
    return base


def stage_scores(plan: dict[str, Any], scored_turns: Iterable[tuple]) -> list[dict[str, Any]]:
    """Per bank stage, the question score (`question_score`) from the answers
    given in that stage. `scored_turns` is (stageId, score) or (stageId, score,
    is_answer_to_the_question) in turn order; without the flag the first answer
    in the stage is the answer to the question."""
    by_stage: dict[str, list[Any]] = {}
    for turn in scored_turns:
        stage_id, score = turn[0], turn[1]
        if is_bank_stage(stage_id):
            score = score if isinstance(score, (int, float)) else None
            by_stage.setdefault(stage_id, []).append((score, turn[2]) if len(turn) > 2 else score)
    out = []
    for stage in plan.get("stages") or []:
        sid = stage.get("stageId")
        if is_bank_stage(sid):
            out.append({"stageId": sid, "question": stage.get("primaryQuestion"),
                        "competency": stage.get("stageLabel"), "score": question_score(by_stage.get(sid, []))})
    return out


# Skips that were Buddy's choice, not the candidate's: no time left, or the
# question had already been covered (reasons in the state's process log).
_NOT_THE_CANDIDATE = frozenset({"turnBudget", "interviewLengthUsed", "alreadyAsked", "alreadyAnswered"})


def dropped_stages(plan: Any, process_log: Any) -> set[str]:
    """Bank stages Buddy left out himself: skipped for time or as already covered,
    or marked optional when the interview was shortened for this candidate. A
    question dropped after a run of "I don't know" answers is not one of them."""
    reasons: dict[str, str] = {}
    for entry in process_log if isinstance(process_log, list) else []:
        if isinstance(entry, dict) and entry.get("phase") == "stage_skipped":
            reasons[str(entry.get("stageId"))] = str(entry.get("reason"))
    stamp = plan.get("interviewTuning") if isinstance(plan, dict) else None
    optional = stamp.get("optionalForTime") if isinstance(stamp, dict) else None
    out = {sid for sid, reason in reasons.items() if reason in _NOT_THE_CANDIDATE}
    out |= {str(sid) for sid in (optional if isinstance(optional, list) else []) if str(sid) not in reasons}
    return {sid for sid in out if is_bank_stage(sid)}


def bank_decision(stages: list[dict[str, Any]], dropped: Iterable[str] = ()) -> dict[str, Any]:
    """Pass when the mean of the bank answer scores reaches BANK_PASS_SCORE. A
    question that was never answered (the candidate left early) scores 1; one
    that Buddy dropped (`dropped_stages`) is left out of the mean. A pass that
    rests on fewer than half of the questions goes to a recruiter."""
    if not stages:
        return {"decision": "fail", "reason": "question bank: no questions were asked", "score": None}
    dropped = set(dropped)
    counted = [s for s in stages if s["score"] is not None or s.get("stageId") not in dropped]
    left_out = len(stages) - len(counted)
    if not any(s["score"] is not None for s in counted):
        # Nothing was answered: there is no evidence to pass on, whoever skipped it.
        counted, left_out = stages, 0
    scores = [s["score"] if s["score"] is not None else 1.0 for s in counted]
    mean = round(statistics.mean(scores), 2)
    unanswered = sum(1 for s in counted if s["score"] is None)
    low = sum(1 for x in scores if x <= 2)
    decision = "pass" if mean >= BANK_PASS_SCORE else "fail"
    near = decision == "pass" and mean < BANK_PASS_SCORE + BANK_REVIEW_BAND
    thin = decision == "pass" and left_out > 0 and (len(counted) - unanswered) * 2 < len(stages)
    borderline = near or thin
    reason = (
        f"question bank: mean answer score {mean} / 5 across {len(counted)} questions "
        f"(pass at {BANK_PASS_SCORE}); {low} answered at 2 or below"
        + (f"; {unanswered} not reached" if unanswered else "")
        + (f"; borderline pass (below {BANK_PASS_SCORE + BANK_REVIEW_BAND:g}), a recruiter confirms" if near else "")
        + (f"; {left_out} left out by Buddy (time or already covered), not scored" if left_out else "")
        + ("; fewer than half of the questions were answered, a recruiter confirms" if thin else "")
    )
    return {"decision": decision, "reason": reason, "score": mean, "borderline": borderline, "appliedRules": [
        {"rule": "questionBank.mean_answer_score", "effect": reason}]}
