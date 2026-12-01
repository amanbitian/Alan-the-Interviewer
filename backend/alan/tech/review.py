"""Reviewer view of a technical interview: decision, score card, code replay,
test runs, hints and the live-decision timeline."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from alan.db import db_session
from alan.tech.constants import HIRE_LEVEL_LABELS
from alan.tech.models import AlanCodeRun, AlanCodeSnapshot, AlanTechDecision, AlanTechHint, AlanTechScore, AlanTechSection


def review_payload(session_id: str) -> dict[str, Any]:
    from alan.models.alan import AlanAuditLog, AlanFinalReport
    from alan.tech.plan import load_tech_plan

    plan = load_tech_plan(session_id)
    with db_session() as s:
        decision = s.scalars(select(AlanTechDecision).where(AlanTechDecision.session_id == session_id)).first()
        report = s.scalars(select(AlanFinalReport).where(AlanFinalReport.session_id == session_id)).first()
        sections = s.scalars(select(AlanTechSection).where(AlanTechSection.session_id == session_id).order_by(AlanTechSection.created_at)).all()
        scores = s.scalars(select(AlanTechScore).where(AlanTechScore.session_id == session_id)).all()
        snaps = s.scalars(select(AlanCodeSnapshot).where(AlanCodeSnapshot.session_id == session_id).order_by(AlanCodeSnapshot.section_id, AlanCodeSnapshot.seq)).all()
        runs = s.scalars(select(AlanCodeRun).where(AlanCodeRun.session_id == session_id).order_by(AlanCodeRun.created_at)).all()
        hints = s.scalars(select(AlanTechHint).where(AlanTechHint.session_id == session_id).order_by(AlanTechHint.created_at)).all()
        events = s.scalars(
            select(AlanAuditLog)
            .where(AlanAuditLog.session_id == session_id, AlanAuditLog.action.like("tech.%"))
            .order_by(AlanAuditLog.created_at)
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
