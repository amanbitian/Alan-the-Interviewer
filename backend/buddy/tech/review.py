"""Reviewer view of a technical interview: decision, score card, code replay,
test runs, hints and the live-decision timeline."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from buddy.db import db_session
from buddy.tech.constants import HIRE_LEVEL_LABELS
from buddy.tech.models import BuddyCodeRun, BuddyCodeSnapshot, BuddyTechDecision, BuddyTechHint, BuddyTechScore, BuddyTechSection


def review_payload(session_id: str) -> dict[str, Any]:
    from buddy.models.buddy import BuddyAuditLog, BuddyFinalReport
    from buddy.tech.plan import load_tech_plan

    plan = load_tech_plan(session_id)
    with db_session() as s:
        decision = s.scalars(select(BuddyTechDecision).where(BuddyTechDecision.session_id == session_id)).first()
        report = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)).first()
        sections = s.scalars(select(BuddyTechSection).where(BuddyTechSection.session_id == session_id).order_by(BuddyTechSection.created_at)).all()
        scores = s.scalars(select(BuddyTechScore).where(BuddyTechScore.session_id == session_id)).all()
        snaps = s.scalars(select(BuddyCodeSnapshot).where(BuddyCodeSnapshot.session_id == session_id).order_by(BuddyCodeSnapshot.section_id, BuddyCodeSnapshot.seq)).all()
        runs = s.scalars(select(BuddyCodeRun).where(BuddyCodeRun.session_id == session_id).order_by(BuddyCodeRun.created_at)).all()
        hints = s.scalars(select(BuddyTechHint).where(BuddyTechHint.session_id == session_id).order_by(BuddyTechHint.created_at)).all()
        events = s.scalars(
            select(BuddyAuditLog)
            .where(BuddyAuditLog.session_id == session_id, BuddyAuditLog.action.like("tech.%"))
            .order_by(BuddyAuditLog.created_at)
        ).all()
        return {
            "plan": {
                "targetLevel": plan["targetLevel"],
                "format": plan["format"],
                "durationMinutes": plan["durationMinutes"],
                "llmPolished": plan.get("llmPolished"),
                "sections": plan["sections"],
            },
            "decision": None if decision is None else {
                "hireLevel": decision.hire_level,
                "hireLevelLabel": HIRE_LEVEL_LABELS.get(decision.hire_level, decision.hire_level),
                "targetLevel": decision.target_level,
                "weightedScore": float(decision.weighted_score),
                "dimensionScores": decision.dimension_scores,
                "rulesApplied": decision.rules_applied,
                "feedback": decision.feedback,
                "provenance": decision.provenance,
            },
            "report": report.report if report is not None else None,
            "sections": [
                {
                    "sectionId": r.section_id, "kind": r.kind, "problemId": r.problem_id, "language": r.language,
                    "startedAt": r.started_at, "endedAt": r.ended_at, "phaseTimes": r.phase_times, "finalCode": r.final_code,
                }
                for r in sections
            ],
            "scores": [
                {
                    "sectionId": r.section_id, "dimension": r.dimension, "llmScore": float(r.llm_score) if r.llm_score is not None else None,
                    "finalScore": float(r.final_score), "evidence": r.evidence, "rationale": r.rationale, "adjustments": r.adjustments,
                }
                for r in scores
            ],
            "snapshots": [
                {
                    "sectionId": r.section_id, "seq": r.seq, "language": r.language, "code": r.code, "reason": r.reason,
                    "charsChanged": r.chars_added, "pasteChars": r.paste_chars, "observer": r.observer, "at": r.created_at,
                }
                for r in snaps
            ],
            "runs": [
                {
                    "sectionId": r.section_id, "kind": r.kind, "language": r.language, "passed": r.passed, "failed": r.failed,
                    "total": r.total, "passRate": float(r.pass_rate), "errorKind": r.error_kind, "error": r.error,
                    "runtimeMs": r.runtime_ms, "results": r.results, "at": r.created_at,
                }
                for r in runs
            ],
            "hints": [
                {"sectionId": r.section_id, "level": r.level, "trigger": r.trigger, "utterance": r.utterance, "penalty": float(r.penalty), "verbatim": r.verbatim, "at": r.created_at}
                for r in hints
            ],
            "timeline": [{"event": e.action, "payload": e.payload, "at": e.created_at} for e in events],
        }
