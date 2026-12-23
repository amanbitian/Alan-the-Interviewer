"""Deterministic competency coverage for interview plans (improved mode).

The planner model decides the wording; this module decides that every plan
covers what the track must cover, whatever the model wrote:

- Domain track: every must-cover stage of the domain script is present with a
  question and an evidence bar. A missing one is added from a stock question
  (tool-agnostic, so it works whatever tools the job lists).
- General track: every high-importance résumé claim has a stage, plus a
  job-fit stage when a job description is embedded. A missing claim gets a
  stage about the candidate's own part in it. (The four-topic minimum is
  `plan_generator._ensure_min_general_stages`.)
- Both: a stage without a question or evidence bar is repaired, and a stage
  whose question repeats an earlier stage's is dropped.

Depth budgets are left alone on purpose: on the general track a stage's
planned follow-up budget is also its scoring weight. Pure functions; never
raises (a coverage problem is logged, never fatal).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from buddy.services.buddy.brain.conversation_guard import question_similarity
from buddy.services.buddy.brain.domain_interview import DOMAIN_SKIPPABLE_STAGE_IDS, DOMAIN_STAGE_IDS

logger = logging.getLogger("buddy.plan_coverage")

DOMAIN_REQUIRED = tuple(s for s in DOMAIN_STAGE_IDS if s not in DOMAIN_SKIPPABLE_STAGE_IDS)

# Stock questions for a domain stage the planner left out. "{app}" is the job's
# application list. Each asks about the candidate's own work, one thing only.
STOCK_DOMAIN_QUESTIONS: dict[str, tuple[str, str]] = {
    "background_intro": ("Tell me about the kind of hands-on work you do in your current role.",
                         "Describes their own recent hands-on work in the domain."),
    "application_experience": ("Tell me about one recent piece of work where you used {app} yourself.",
                               "Names one real task and what they did with one of the applications."),
    "app_capabilities": ("In that work, which capability of {app} did you rely on most, and why?",
                         "Names one capability they used and why it fitted the task."),
    "input_output": ("For one task you did recently, what went in and what did you hand over at the end?",
                     "Names the inputs and the output artifacts of one real task."),
    "practical_workflow": ("Walk me through one piece of work you did from the first input to the finished output.",
                           "Gives the steps in order, each using what the previous one produced."),
    "feature_to_task": ("Tell me about a task from your own work where you had to choose between two approaches. What did you choose?",
                        "Names the task, the choice made and the reason."),
    "multi_step_workflow": ("Tell me about a harder piece of work that needed several steps. How did each step hand off to the next?",
                            "Describes several steps and how each one's output fed the next."),
    "verifying_correctness": ("How did you check that the result of that work was correct?",
                              "Describes one objective check, such as a reconciliation, a test or known totals."),
    "automated_verification": ("What check or alert have you set up to run automatically, and what does it catch?",
                               "Names one automated check and the problem it catches."),
    "explain_to_engineer": ("Tell me about a time you had to report a problem to an engineer. What did you give them?",
                            "Describes the details they passed on so the problem could be reproduced."),
    "candidate_questions": ("What questions do you have about the role or the process?",
                            "n/a"),
    "final_approach": ("If you had to start using a new application for this work, how would you get productive with it?",
                       "Describes a concrete way to learn a new application and check its results."),
}
_GENERIC_EVIDENCE = "Names their own actions and at least one concrete detail: a step, a number or an artifact."
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _stages(plan: Any) -> list[dict]:
    return [s for s in (plan.get("stages") or []) if isinstance(s, dict)] if isinstance(plan, dict) else []


def _apps(plan: dict) -> str:
    meta = plan.get("sessionMeta") or {}
    apps = meta.get("applications") or ([meta["application"]] if meta.get("application") else [])
    apps = [a for a in apps if isinstance(a, str) and a.strip()]
    if not apps:
        return "the application"
    return apps[0] if len(apps) == 1 else ", ".join(apps[:-1]) + " or " + apps[-1]


def _repair_and_dedupe(stages: list[dict], report: dict) -> list[dict]:
    out: list[dict] = []
    for stage in stages:
        sid = stage.get("stageId") or "?"
        question = stage.get("primaryQuestion")
        if stage.get("stageType", "substantive") == "substantive" and sid not in ("closing", "opening"):
            if not isinstance(question, str) or not question.strip():
                report["dropped"].append({"stageId": sid, "reason": "no question"})
                continue
            if not stage.get("minimumSufficientEvidence"):
                stage = {**stage, "minimumSufficientEvidence": stage.get("targetClaim") or _GENERIC_EVIDENCE}
                report["repaired"].append({"stageId": sid, "field": "minimumSufficientEvidence"})
            earlier = [s.get("primaryQuestion") for s in out if isinstance(s.get("primaryQuestion"), str)]
            if any(question_similarity(question, e) >= 0.8 for e in earlier):
                report["dropped"].append({"stageId": sid, "reason": "repeats an earlier stage's question"})
                continue
        out.append(stage)
    return out


def _domain(plan: dict, report: dict) -> dict:
    stages = _repair_and_dedupe(_stages(plan), report)
    present = {s.get("stageId") for s in stages}
    app = _apps(plan)
    added = []
    for sid in DOMAIN_REQUIRED:
        if sid in present or sid not in STOCK_DOMAIN_QUESTIONS:
            continue
        question, evidence = STOCK_DOMAIN_QUESTIONS[sid]
        added.append({
            "stageId": sid, "depthTier": "surface", "targetClaim": evidence,
            "evidenceObjective": evidence, "minimumSufficientEvidence": evidence, "depthBudget": 1,
            "skippable": False, "primaryQuestion": question.format(app=app), "branches": {},
        })
    if added:
        order = {sid: i for i, sid in enumerate(DOMAIN_STAGE_IDS)}
        stages = sorted(stages + added, key=lambda s: order.get(s.get("stageId"), len(order)))
        report["added"] += [s["stageId"] for s in added]
    report["required"] = list(DOMAIN_REQUIRED)
    report["missing"] = [s for s in DOMAIN_REQUIRED if s not in {x.get("stageId") for x in stages}]
    return {**plan, "stages": stages}


def _claim_text(entry: dict) -> str:
    text = (entry.get("keyResponsibilities") or entry.get("description") or "").strip()
    return _SENTENCE.split(text)[0].rstrip(".") if text else ""


def _general(plan: dict, report: dict, claims: Optional[dict], job_description: Optional[str]) -> dict:
    stages = _repair_and_dedupe(_stages(plan), report)
    claim_targets = " ".join(str(s.get("targetClaim") or "") + " " + str(s.get("primaryQuestion") or "") for s in stages)
    insert_at = next((i for i, s in enumerate(stages) if s.get("stageId") in ("candidateAddendum", "closing")), len(stages))
    branch_list = any(isinstance(s.get("branches"), list) for s in stages)
    added = []
    used_ids = {s.get("stageId") for s in stages}
    for index, entry in enumerate((claims or {}).get("employment") or []):
        if not isinstance(entry, dict) or (entry.get("importance") or "").lower() != "high":
            continue
        company = re.sub(r"^Fictional\s+", "", str(entry.get("company") or "")).strip()
        claim = _claim_text(entry)
        # employment<N> follows the résumé's employment order, as the planner's stages do.
        sid = f"employment{index}"
        if not company or not claim or sid in used_ids or company.lower() in claim_targets.lower():
            continue
        used_ids.add(sid)
        branch_q = "Which part of that did you do or decide yourself?"
        added.append({
            "stageId": sid, "stageLabel": f"Employment - {company}", "stageType": "substantive", "depthBudget": 1,
            "primaryQuestion": f"At {company}, your resume says: {claim[0].lower()}{claim[1:]}. What part of that was yours?",
            "targetClaim": f"{company} - {entry.get('title') or 'role'}; {claim}",
            "evidenceObjective": "Their own part in the claimed work and how the result was measured",
            "minimumSufficientEvidence": "Names their own actions on the claimed work and one concrete result",
            "branches": [{"key": "ifOwnershipUnclear", "question": branch_q}] if branch_list else {"ifOwnershipUnclear": branch_q},
        })
    if (job_description or "").strip() and not any(str(s.get("stageId", "")).startswith("jobSpecificFit") for s in stages):
        branch_q = "What was your own part in that work?"
        added.append({
            "stageId": "jobSpecificFit", "stageLabel": "Job Fit", "stageType": "substantive", "depthBudget": 1,
            "primaryQuestion": "Which part of the work this role involves have you already done in your current job? Walk me through one example.",
            "targetClaim": "Experience with the main duties in the job description",
            "evidenceObjective": "One real example of doing the job's main work, and their part in it",
            "minimumSufficientEvidence": "Describes one real example of the job's work with their own actions",
            "branches": [{"key": "ifTooGeneric", "question": branch_q}] if branch_list else {"ifTooGeneric": branch_q},
        })
    if added:
        stages = [*stages[:insert_at], *added, *stages[insert_at:]]
        report["added"] += [s["stageId"] for s in added]
    return {**plan, "stages": stages}


def enforce_coverage(plan: Any, *, domain: bool, claims: Optional[dict] = None,
                     job_description: Optional[str] = None, session_id: Optional[str] = None) -> tuple[Any, dict]:
    """Returns (plan, report). The report lists what was added, repaired or
    dropped and, on the domain track, any must-cover stage still missing."""
    report: dict[str, Any] = {"track": "domain" if domain else "general", "added": [], "repaired": [], "dropped": [],
                              "missing": []}
    if not isinstance(plan, dict) or not isinstance(plan.get("stages"), list):
        return plan, report
    try:
        out = _domain(plan, report) if domain else _general(plan, report, claims, job_description)
    except Exception as err:  # noqa: BLE001 - coverage must never break planning
        logger.warning("[plan_coverage] check failed; plan kept as written %s", {"sessionId": session_id, "error": repr(err)})
        return plan, report
    if report["added"] or report["repaired"] or report["dropped"] or report["missing"]:
        logger.info("[plan_coverage] plan coverage %s", {"sessionId": session_id, **report})
    return out, report
