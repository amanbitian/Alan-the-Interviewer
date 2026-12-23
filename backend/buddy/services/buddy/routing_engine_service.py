"""Port of server/services/alan/RoutingEngineService.ts.

T036 — hardcoded routing ruleset (v1). Maps scored results +
contradictions + risk flags to a `recommended_action`. Persists the
decision back onto the session row. Designed so that v2 (DB-driven via
`alan_policy_configs`) can replace this with the same interface.

Rules evaluated top-down; first match wins:
 1. Any high-severity contradiction or risk flag      → fraud_ops_review
 2. identity_consistency or liveness `high_risk`      → fraud_ops_review
 3. Any `inconsistent` track dimension                → manual_trust_review
 4. Mean score < 2.5 (i.e. 50% on the 0-5 scale)      → recruiter_review
 5. High-severity timeline issue                      → request_additional_documentation
 6. >= 2 medium contradictions                        → followup_interview
 7. Mean score >= 3.5 (i.e. 70% on the 0-5 scale)     → proceed_to_next_stage
 8. Default                                            → recruiter_review
"""
from __future__ import annotations

import logging
from typing import Any, Sequence, TypedDict

from buddy.db import db_session
from buddy.repositories.buddy import (
    BuddyContradictionRepository,
    BuddyInterviewSessionRepository,
    BuddyRiskFlagRepository,
    BuddyTimelineIssueRepository,
    BuddyTrackScoreRepository,
)
from buddy.services.buddy.brain.scoring.m5_aggregator import js_round, js_to_fixed
from buddy.services.buddy.types.enums import (
    ClaimStatus,
    RecommendedAction,
    Severity,
    TrackDimension,
)

logger = logging.getLogger("buddy.routing_engine_service")


class RoutingDecision(TypedDict):
    action: str  # RecommendedAction value
    reason: str


def _js_sum(values: Any) -> float:
    """`arr.reduce((acc, s) => acc + s.score, 0)` — plain left-to-right float
    addition. Python 3.12+ `sum()` uses compensated summation for floats, which
    can differ from JS in the last bit (and so flip a Math.round at .x5)."""
    acc: Any = 0
    for v in values:
        acc = acc + v
    return acc


class RoutingEngineService:
    def __init__(self) -> None:
        self.session_repo = BuddyInterviewSessionRepository()
        self.contradiction_repo = BuddyContradictionRepository()
        self.risk_flag_repo = BuddyRiskFlagRepository()
        self.track_score_repo = BuddyTrackScoreRepository()
        self.timeline_issue_repo = BuddyTimelineIssueRepository()

    def decide(self, session_id: str) -> RoutingDecision:
        with db_session() as db:
            contradictions = self.contradiction_repo.find_by_session(db, session_id)
            risk_flags = self.risk_flag_repo.find_by(db, session_id=session_id)
            scores = self.track_score_repo.find_by_session(db, session_id)
            timeline_issues = self.timeline_issue_repo.find_by_session(db, session_id)

        decision = self._evaluate_rules(contradictions, risk_flags, scores, timeline_issues)

        with db_session() as db:
            self.session_repo.update_by(
                db,
                {"id": session_id},
                {
                    "recommended_action": decision["action"],
                    "recommendation_reason": decision["reason"],
                    "policy_ruleset_id": "alan-routing-v1",
                },
            )
        logger.info(
            "[BuddyRouting] decision persisted %s",
            {"sessionId": session_id, "action": decision["action"]},
        )
        return decision

    def _evaluate_rules(
        self,
        contradictions: Sequence[Any],
        risk_flags: Sequence[Any],
        scores: Sequence[Any],
        timeline_issues: Sequence[Any],
    ) -> RoutingDecision:
        # jobDescriptionScore is INFORMATIONAL ONLY — exclude it from every
        # score-driven routing rule below (the inconsistent-status check and the
        # mean-score thresholds) so it can never influence the verdict on this
        # fallback path, mirroring the CounterRules exclusion on the primary path.
        verdict_scores = [
            s for s in scores if s.dimension != TrackDimension.JOB_DESCRIPTION_SCORE.value
        ]

        high_contradictions = [c for c in contradictions if c.severity == Severity.HIGH.value]
        high_risk_flags = [r for r in risk_flags if r.severity == Severity.HIGH.value]
        if len(high_contradictions) > 0 or len(high_risk_flags) > 0:
            return {
                "action": RecommendedAction.FRAUD_OPS_REVIEW.value,
                "reason": (
                    "High-severity "
                    f"{'contradiction' if len(high_contradictions) > 0 else 'risk flag'} detected"
                ),
            }

        high_risk_dim = next(
            (
                s
                for s in verdict_scores
                if s.status == ClaimStatus.HIGH_RISK.value
                and s.dimension
                in (TrackDimension.IDENTITY_CONSISTENCY.value, TrackDimension.LIVENESS.value)
            ),
            None,
        )
        if high_risk_dim is not None:
            return {
                "action": RecommendedAction.FRAUD_OPS_REVIEW.value,
                "reason": f"{high_risk_dim.dimension} scored high_risk",
            }

        inconsistent = next(
            (s for s in verdict_scores if s.status == ClaimStatus.INCONSISTENT.value), None
        )
        if inconsistent is not None:
            return {
                "action": RecommendedAction.MANUAL_TRUST_REVIEW.value,
                "reason": f"{inconsistent.dimension} flagged inconsistent",
            }

        # Dimension scores are on a 0–5 scale (set by BrainScoringPipeline).
        # Thresholds below are expressed in the same scale: 2.5 = 50%, 3.5 = 70%.
        # Routing compares the SAME rounded-to-one-decimal value that the UI
        # displays via InterviewSummaryService / ReportAssemblerService — so a
        # candidate showing "3.5/5" on the reviewer page actually clears the
        # 3.5 auto-pass threshold instead of being denied because the true mean
        # was 3.45.
        mean_score = (
            js_round((_js_sum(s.score for s in verdict_scores) / len(verdict_scores)) * 10)
            / 10
            if len(verdict_scores) > 0
            else 0
        )
        if mean_score < 2.5 and len(verdict_scores) > 0:
            return {
                "action": RecommendedAction.RECRUITER_REVIEW.value,
                "reason": f"Mean track score {js_to_fixed(mean_score, 1)}/5 below threshold",
            }

        high_timeline_issue = next(
            (i for i in timeline_issues if i.severity == Severity.HIGH.value), None
        )
        if high_timeline_issue is not None:
            return {
                "action": RecommendedAction.REQUEST_ADDITIONAL_DOCUMENTATION.value,
                "reason": "High-severity timeline issue requires documentation",
            }

        medium_contradictions = [
            c for c in contradictions if c.severity == Severity.MEDIUM.value
        ]
        if len(medium_contradictions) >= 2:
            return {
                "action": RecommendedAction.FOLLOWUP_INTERVIEW.value,
                "reason": f"{len(medium_contradictions)} medium contradictions warrant a follow-up",
            }

        if mean_score >= 3.5 and len(verdict_scores) > 0:
            return {
                "action": RecommendedAction.PROCEED_TO_NEXT_STAGE.value,
                "reason": f"Mean track score {js_to_fixed(mean_score, 1)}/5 clears auto-pass threshold",
            }

        return {
            "action": RecommendedAction.RECRUITER_REVIEW.value,
            "reason": "Default routing — recruiter judgment required",
        }
