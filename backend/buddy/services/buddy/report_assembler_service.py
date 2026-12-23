"""Port of server/services/alan/ReportAssemblerService.ts.

T035 — assembles the canonical final report JSON from every analysis
output and persists it to `alan_final_reports`. Schema version pinned to
1.0; future shape changes bump the version so consumers can branch.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Optional

from buddy.db import db_session
from buddy.models.buddy.buddy_final_report import BuddyFinalReport
from buddy.services.buddy.brain.scoring.m5_aggregator import js_round
from buddy.repositories.buddy import (
    BuddyClaimRepository,
    BuddyContradictionRepository,
    BuddyEvidenceRepository,
    BuddyFinalReportRepository,
    BuddyInterviewSessionRepository,
    BuddyInterviewSummaryRepository,
    BuddyRiskFlagRepository,
    BuddyTimelineIssueRepository,
    BuddyTimelineNodeRepository,
    BuddyTrackScoreRepository,
)

logger = logging.getLogger("buddy.report_assembler_service")


def _iso(d: Optional[datetime]) -> Optional[str]:
    """JS `Date.toISOString()` for a naive-UTC datetime."""
    if d is None:
        return None
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _js_sum(values: Any) -> float:
    """`arr.reduce((acc, s) => acc + s.score, 0)` — plain left-to-right float
    addition. Python 3.12+ `sum()` uses compensated summation for floats, which
    can differ from JS in the last bit (and so flip a Math.round at .x5)."""
    acc: Any = 0
    for v in values:
        acc = acc + v
    return acc


class ReportAssemblerService:
    def __init__(self) -> None:
        self.session_repo = BuddyInterviewSessionRepository()
        self.claim_repo = BuddyClaimRepository()
        self.evidence_repo = BuddyEvidenceRepository()
        self.contradiction_repo = BuddyContradictionRepository()
        self.timeline_node_repo = BuddyTimelineNodeRepository()
        self.timeline_issue_repo = BuddyTimelineIssueRepository()
        self.track_score_repo = BuddyTrackScoreRepository()
        self.risk_flag_repo = BuddyRiskFlagRepository()
        self.final_report_repo = BuddyFinalReportRepository()
        self.interview_summary_repo = BuddyInterviewSummaryRepository()

    def assemble(self, session_id: str) -> dict[str, Any]:
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            if session is None:
                raise Exception(f"Session {session_id} not found")

            claims = self.claim_repo.find_by_session(db, session_id)
            evidence = self.evidence_repo.find_by_session(db, session_id)
            contradictions = self.contradiction_repo.find_by_session(db, session_id)
            nodes = self.timeline_node_repo.find_by_session(db, session_id)
            issues = self.timeline_issue_repo.find_by_session(db, session_id)
            scores = self.track_score_repo.find_by_session(db, session_id)
            risk_flags = self.risk_flag_repo.find_by(db, session_id=session_id)
            interview_summary = self.interview_summary_repo.find_by_session(db, session_id)

        # One decimal place — see InterviewSummaryService for rationale.
        mean_score = (
            js_round((_js_sum(s.score for s in scores) / len(scores)) * 10) / 10
            if len(scores) > 0
            else None
        )

        report: dict[str, Any] = {
            "schema_version": "1.0",
            "input_summary": {
                "profile_sources": ["profile_snapshot"],
                "role_applied": session.role_applied,
                "interview_type": session.interview_type
                if session.interview_type is not None
                else "profile_validation",
            },
            "session": {
                "id": session.id,
                "user_id": session.user_id,
                "submit_id": session.submit_id,
                "track_challenge_id": session.track_challenge_id,
                "status": session.status,
                "interview_type": session.interview_type,
                "role_applied": session.role_applied,
                "started_at": _iso(session.started_at),
                "completed_at": _iso(session.completed_at),
                "duration_seconds": session.duration_seconds,
                "recommended_action": session.recommended_action,
                "recommendation_reason": session.recommendation_reason,
                "mean_score": mean_score,
            },
            "track_scores": [
                {
                    "dimension": s.dimension,
                    "status": s.status,
                    "score": s.score,
                    "confidence": float(s.confidence) if s.confidence is not None else None,
                    "summary": s.summary,
                    "top_evidence": s.top_evidence,
                    "top_concerns": s.top_concerns,
                }
                for s in scores
            ],
            "claims": [
                {
                    "claim_id": c.claim_id,
                    "category": c.category,
                    "subtype": c.subtype,
                    "claim_text": c.claim_text,
                    "normalized": c.normalized,
                    "importance": c.importance,
                    "source_origin": c.source_origin,
                }
                for c in claims
            ],
            "evidence": [
                {
                    "evidence_id": e.evidence_id,
                    "claim_id": e.claim_id,
                    "direction": e.direction,
                    "strength": e.strength,
                    "snippet": e.snippet,
                    "source_type": e.source_type,
                    "source_ref": e.source_ref,
                }
                for e in evidence
            ],
            "contradictions": [
                {
                    "contradiction_id": c.contradiction_id,
                    "related_claim_ids": c.related_claim_ids,
                    "type": c.type,
                    "severity": c.severity,
                    "description": c.description,
                    "sources": c.sources,
                    "recommended_followup": c.recommended_followup,
                }
                for c in contradictions
            ],
            "timeline": {
                "nodes": [
                    {
                        "node_id": n.node_id,
                        "type": n.type,
                        "label": n.label,
                        "start_date": n.start_date,
                        "end_date": n.end_date,
                    }
                    for n in nodes
                ],
                "issues": [
                    {
                        "issue_id": i.issue_id,
                        "type": i.type,
                        "severity": i.severity,
                        "description": i.description,
                        "related_node_ids": i.related_node_ids,
                    }
                    for i in issues
                ],
            },
            "risk_flags": [
                {"flag": r.flag, "severity": r.severity, "description": r.description}
                for r in risk_flags
            ],
            "interview_summary": interview_summary.summary_data
            if interview_summary is not None
            else None,
            "policy_notes": {
                "auto_decision_used": False,
                "manual_review_required": True,
                "candidate_visible_summary_allowed": False,
                "ruleset_version": "v1",
            },
            "audit": {
                "model_version": session.model_version,
                "prompt_version": session.prompt_version,
                "orchestrator_version": session.orchestrator_version,
                "policy_ruleset_id": session.policy_ruleset_id,
            },
        }

        # Idempotent: delete prior report for this session and re-insert.
        with db_session() as db:
            self.final_report_repo.delete_by(db, session_id=session_id)
            entity = BuddyFinalReport(
                id=str(uuid.uuid4()),
                session_id=session_id,
                schema_version="1.0",
                report=report,
            )
            self.final_report_repo.save(db, entity)
        logger.info("[BuddyReport] persisted final report %s", {"sessionId": session_id})
        return report
