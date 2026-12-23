"""Completeness, reliability and one ordered recommendation policy for every
track (PRD §13 and §15, V2-lite).

Each track keeps its own scoring and decision rules (Buddy Tech's bar table,
the domain decision ladder, the general CounterRules). This module runs after
them and answers three questions the tracks answer differently or not at all:

* Completeness — which required parts of the interview were never answered.
  Those are reported as "not assessed"; they are never turned into a low (or a
  default) score, and the result cannot be an automatic decision.
* Reliability — what may make the evidence less trustworthy (code runner
  down, missing model ratings, model errors, unstable network, typed answers).
* Recommendation — the first matching rule of POLICY decides; the track's own
  recommendation is kept alongside, so an override is always visible.

The block is written into the final report as `report["assessment"]` and the
session's recommended action is moved to review when the policy says so.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy import desc, func, select

from buddy.db import db_session

logger = logging.getLogger("buddy.assessment.outcome")

POLICY_VERSION = "v2-lite-1"
# Ordered: the first rule that matches decides. Thresholds and wording are
# provisional (PRD §15); change them only with a new POLICY_VERSION.
POLICY: list[dict[str, str]] = [
    {"rule": "required_evidence_missing", "status": "incomplete",
     "text": "A required part of the interview was never answered. The result is incomplete, so a recruiter decides."},
    {"rule": "grading_incomplete", "status": "review",
     "text": "Automated grading could not finish (missing model ratings, or the code runner was unavailable)."},
    {"rule": "track_decision", "status": "complete",
     "text": "Everything required was assessed; the interview track's own decision rules apply."},
]
REVIEW_ACTIONS = ("recruiter_review", "manual_trust_review", "fraud_ops_review")
NOT_REQUIRED_STAGES = ("opening", "closing", "candidateAddendum", "candidate_questions")


# ── pure policy (unit-tested) ────────────────────────────────────────────────
def decide(*, unassessed: list[dict[str, Any]], grading_incomplete: bool, track_action: Optional[str],
           track_rule: Optional[str] = None) -> dict[str, Any]:
    """→ {status, rule, action, trackAction, overridden, text}."""
    if unassessed:
        rule = POLICY[0]
    elif grading_incomplete:
        rule = POLICY[1]
    else:
        rule = POLICY[2]
    action = track_action
    if rule["status"] != "complete" and track_action not in REVIEW_ACTIONS:
        action = "recruiter_review"
    return {
        "status": rule["status"],
        "rule": rule["rule"],
        "text": rule["text"],
        "action": action,
        "trackAction": track_action,
        "trackRule": track_rule,
        "overridden": action != track_action,
    }


def required_stages(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """General / domain plans: the substantive stages (index, id, label).
    Optional (`skippable`) stages are not required: the plan marks them so,
    including the ones dropped to fit a set interview length."""
    out = []
    for idx, st in enumerate(plan.get("stages") or []):
        if not isinstance(st, dict):
            continue
        if (st.get("stageType", "substantive") != "substantive" or st.get("stageId") in NOT_REQUIRED_STAGES
                or st.get("skippable")):
            continue
        out.append({"index": idx, "id": st.get("stageId") or f"stage{idx}", "label": st.get("stageLabel") or st.get("stageId")})
    return out


def stage_coverage(plan: dict[str, Any], answered_idx: set[int], reached_idx: int) -> tuple[list[dict], list[dict]]:
    """(required, unassessed). A stage counts as assessed when the candidate
    answered while it was the current stage (an answer of "I don't know" is
    valid evidence; it is the scorer's job to rate it)."""
    required = required_stages(plan)
    unassessed = [
        {"id": r["id"], "label": r["label"],
         "reason": "asked, but no answer was recorded" if r["index"] <= reached_idx else "never reached"}
        for r in required if r["index"] not in answered_idx
    ]
    return [{"id": r["id"], "label": r["label"]} for r in required], unassessed


# ── evidence gathering ───────────────────────────────────────────────────────
def _tech_coverage(session_id: str, report: dict[str, Any]) -> tuple[list[dict], list[dict], bool, list[str]]:
    from buddy.tech.constants import PROBLEM_SECTIONS
    from buddy.tech.plan import load_tech_plan

    plan = load_tech_plan(session_id)
    required = [{"id": s["sectionId"], "label": s.get("problemTitle") or s["type"]}
                for s in plan["sections"] if s["type"] in PROBLEM_SECTIONS and s.get("problemId")]
    provenance = report.get("gradingProvenance") or {}
    skipped = set(provenance.get("incomplete") or [])
    unassessed = [{**r, "reason": "reached but not worked on, or never reached"} for r in required if r["id"] in skipped]
    grading_incomplete = bool(provenance.get("missingRatings") or provenance.get("runnerUnavailable"))
    notes = []
    if provenance.get("runnerUnavailable"):
        notes.append(f"The code runner was unavailable for: {', '.join(provenance['runnerUnavailable'])}.")
    if provenance.get("missingRatings"):
        notes.append(f"Model ratings missing for: {', '.join(provenance['missingRatings'][:8])}.")
    if provenance.get("fallbacks"):
        notes.append(f"Fallbacks used while grading: {', '.join(map(str, provenance['fallbacks'][:5]))}.")
    return required, unassessed, grading_incomplete, notes


def _stage_coverage_for(session_id: str) -> tuple[list[dict], list[dict], bool, list[str]]:
    from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewState, BuddyInterviewTurn, BuddyTrackScore, BuddyTurnStateSnapshot

    with db_session() as s:
        plan_row = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == session_id).limit(1)).first()
        plan = plan_row.plan_json if plan_row is not None and isinstance(plan_row.plan_json, dict) else {}
        snapshots = s.execute(
            select(BuddyTurnStateSnapshot.state_json, BuddyInterviewTurn.content_text)
            .join(BuddyInterviewTurn, BuddyInterviewTurn.id == BuddyTurnStateSnapshot.candidate_turn_id)
            .where(BuddyTurnStateSnapshot.session_id == session_id)
        ).all()
        state = s.scalars(select(BuddyInterviewState).where(BuddyInterviewState.session_id == session_id).limit(1)).first()
        reached = int(state.stage_idx or 0) if state is not None else 0
        scores = int(s.scalar(select(func.count()).select_from(BuddyTrackScore).where(BuddyTrackScore.session_id == session_id)) or 0)
    answered: set[int] = set()
    for state_json, text in snapshots:
        idx = (state_json or {}).get("stageIdx")
        if isinstance(idx, int) and (text or "").strip():
            answered.add(idx)
    required, unassessed = stage_coverage(plan, answered, reached)
    notes = [] if scores else ["No dimension scores were written for this interview."]
    return required, unassessed, scores == 0, notes


def _common_notes(session: Any, manifest: Optional[dict[str, Any]]) -> list[str]:
    notes = []
    if getattr(session, "network_unstable", False):
        notes.append("The candidate's network was unstable during the interview.")
    evaluation = (manifest or {}).get("evaluation") or {}
    errors = sum(c.get("errors", 0) for c in evaluation.get("calls", []))
    if errors:
        notes.append(f"{errors} model call(s) failed during the interview or scoring (retried or replaced).")
    typed = (evaluation.get("inputModes") or {}).get("typed", 0)
    if typed:
        notes.append(f"{typed} answer(s) were typed instead of spoken; they are scored by the same standard.")
    return notes


def _track_rule(report: dict[str, Any], session: Any) -> Optional[str]:
    rules = report.get("rulesApplied") or (report.get("decision") or {}).get("appliedRules") or []
    if isinstance(rules, list) and rules:
        last = rules[-1]
        if isinstance(last, dict):
            return str(last.get("rule") or last.get("effect") or "")[:200] or None
    reason = (report.get("decision") or {}).get("reason") or session.recommendation_reason
    return str(reason)[:200] if reason else None


# ── apply ────────────────────────────────────────────────────────────────────
def apply_outcome(session_id: str) -> Optional[dict[str, Any]]:
    """Compute the assessment block, write it into the final report and move the
    session's recommended action to review when the policy requires it."""
    from buddy.assessment.manifest import record_evaluation
    from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSession
    from buddy.tech.constants import BUDDY_TECH_INTERVIEW_TYPE

    manifest = record_evaluation(session_id)
    with db_session() as s:
        session = s.get(BuddyInterviewSession, session_id)
        row = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)
                        .order_by(desc(BuddyFinalReport.generated_at)).limit(1)).first()
        if session is None or row is None:
            return None
        report = dict(row.report or {})
        previous = report.get("assessment") or {}
        is_tech = session.interview_type == BUDDY_TECH_INTERVIEW_TYPE
    if is_tech:
        required, unassessed, grading_incomplete, notes = _tech_coverage(session_id, report)
    else:
        required, unassessed, grading_incomplete, notes = _stage_coverage_for(session_id)
    notes += _common_notes(session, manifest)
    # On a re-run the session already carries our override: decide from the track's own action.
    track_action = (previous.get("recommendation") or {}).get("trackAction") if previous.get("recommendation", {}).get("overridden") \
        else session.recommended_action
    decision = decide(unassessed=unassessed, grading_incomplete=grading_incomplete,
                      track_action=track_action, track_rule=_track_rule(report, session))
    from buddy.assessment.history import version_count

    earlier = version_count(session_id)
    block = {
        "policyVersion": POLICY_VERSION,
        # Report history: this report's version and how many it replaced.
        "reportVersion": earlier + 1,
        "earlierVersions": earlier,
        "status": decision["status"],
        "completeness": {
            "required": len(required),
            "assessed": len(required) - len(unassessed),
            "unassessed": unassessed,
        },
        "reliability": {"notes": notes},
        "recommendation": decision,
        "manifest": manifest,
    }
    with db_session() as s:
        row = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)
                        .order_by(desc(BuddyFinalReport.generated_at)).limit(1)).first()
        if row is not None:
            row.report = {**(row.report or {}), "assessment": block}
        session_row = s.get(BuddyInterviewSession, session_id)
        if session_row is not None and decision["overridden"]:
            session_row.recommended_action = decision["action"]
            missing = ", ".join(u["label"] for u in unassessed[:4])
            session_row.recommendation_reason = (
                f"Incomplete: not assessed — {missing}." if decision["rule"] == "required_evidence_missing"
                else decision["text"]
            )[:1000]
    logger.info("[Assessment] %s", {"sessionId": session_id, "status": decision["status"], "rule": decision["rule"],
                                    "action": decision["action"], "unassessed": len(unassessed)})
    return block
