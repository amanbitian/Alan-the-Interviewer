"""Port of server/services/alan/ScoringService.ts.

T032 — seven-dimension scoring via the legacy JSON-schema LLM path
(`LlmService.batch_completion`). One LLM call per session (rather than per
dimension — single call is much cheaper and the model sees full
cross-dimension context). Persists to `alan_track_scores`, idempotent per
session. Retired on the brain path (brain/scorer.py et al.) but kept as the
legacy scorer.
"""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal
from typing import Any, Optional, TypedDict

from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy import BuddyRiskFlag, BuddyTrackScore
from buddy.repositories.buddy.buddy_claim_repository import BuddyClaimRepository
from buddy.repositories.buddy.buddy_contradiction_repository import BuddyContradictionRepository
from buddy.repositories.buddy.buddy_evidence_repository import BuddyEvidenceRepository
from buddy.repositories.buddy.buddy_interview_turn_repository import BuddyInterviewTurnRepository
from buddy.repositories.buddy.buddy_risk_flag_repository import BuddyRiskFlagRepository
from buddy.repositories.buddy.buddy_timeline_issue_repository import BuddyTimelineIssueRepository
from buddy.repositories.buddy.buddy_timeline_node_repository import BuddyTimelineNodeRepository
from buddy.repositories.buddy.buddy_track_score_repository import BuddyTrackScoreRepository
from buddy.services.buddy.brain.scoring.m5_aggregator import js_slice, js_string, js_to_fixed
from buddy.services.buddy.llm_service import LlmCallMeta, LlmService
from buddy.services.buddy.types.enums import Severity, TrackDimension, TurnRole

logger = logging.getLogger("buddy.scoring_service")

DIMENSIONS: list[str] = [
    TrackDimension.IDENTITY_CONSISTENCY.value,
    TrackDimension.LIVENESS.value,
    TrackDimension.EDUCATION.value,
    TrackDimension.EMPLOYMENT.value,
    TrackDimension.TIMELINE_CONSISTENCY.value,
    TrackDimension.ROLE_CREDIBILITY.value,
    TrackDimension.COMMUNICATION_CLARITY.value,
]

SYSTEM_PROMPT = """You are the seven-dimension track scorer for the Turing Buddy AI Interviewer. For each requested dimension, output: status, score (0-100), confidence (0.0-1.0), summary (≤ 240 chars), top_evidence (≤ 3 strings), top_concerns (≤ 3 strings).

Dimensions:
  identity_consistency  = is the candidate who they say they are (name, location, work auth)?
  liveness              = is the candidate present, attentive, themselves on camera?
  education             = are stated degrees + institutions corroborated?
  employment            = are stated employments corroborated?
  timeline_consistency  = does the chronology hold up under questioning?
  role_credibility      = can the candidate credibly do the role applied for?
  communication_clarity = how clearly did they communicate?

Status tiers (apply to score):
  verified      = 80-100 (high confidence positive)
  likely_true   = 60-79
  unclear       = 40-59
  inconsistent  = 20-39
  high_risk     = 0-19

Rules:
- top_evidence are short candidate-facing strings ("Cited specific clients at Acme 2022-2024").
- top_concerns are short reviewer-facing strings ("Could not recall manager name at Acme").

FAIRNESS REQUIREMENTS (mandatory):
- Do NOT penalize non-native English, accents, or grammar imperfections. Score communication_clarity on clarity of meaning, not linguistic perfection.
- Do NOT conflate nervousness, pauses, or filler words with deception. These are separate signals.
- The communication_clarity dimension MUST be interpreted independently of all fraud dimensions. A low communication score must never elevate fraud risk scores.
- When in doubt, score conservatively (closer to 50) rather than aggressively low or high.
- If you have insufficient evidence to score a dimension confidently, return score: 50 and confidence: "low".

- Output JSON only, conforming to the schema."""

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["scores"],
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "dimension",
                    "status",
                    "score",
                    "confidence",
                    "summary",
                    "top_evidence",
                    "top_concerns",
                ],
                "properties": {
                    "dimension": {
                        "type": "string",
                        "enum": list(DIMENSIONS),
                    },
                    "status": {
                        "type": "string",
                        "enum": [
                            "verified",
                            "likely_true",
                            "unclear",
                            "inconsistent",
                            "high_risk",
                        ],
                    },
                    "score": {"type": "integer", "minimum": 0, "maximum": 100},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "summary": {"type": "string"},
                    "top_evidence": {
                        "type": "array",
                        "items": {"type": "string"},
                        "maxItems": 3,
                    },
                    "top_concerns": {
                        "type": "array",
                        "items": {"type": "string"},
                        "maxItems": 3,
                    },
                },
            },
        },
    },
}


class LlmTrackScoreItem(TypedDict):
    dimension: str
    status: str  # 'verified' | 'likely_true' | 'unclear' | 'inconsistent' | 'high_risk'
    score: float
    confidence: float
    summary: str
    top_evidence: list[str]
    top_concerns: list[str]


def _s(v: Any) -> str:
    """Template-literal interpolation of an entity attribute (`${x}`)."""
    return js_string(v)


class ScoringService:
    def __init__(self, llm: Optional[LlmService] = None) -> None:
        self.llm = llm or Container.get(LlmService)
        self.claim_repo = Container.get(BuddyClaimRepository)
        self.evidence_repo = Container.get(BuddyEvidenceRepository)
        self.contradiction_repo = Container.get(BuddyContradictionRepository)
        self.turn_repo = Container.get(BuddyInterviewTurnRepository)
        self.timeline_node_repo = Container.get(BuddyTimelineNodeRepository)
        self.timeline_issue_repo = Container.get(BuddyTimelineIssueRepository)
        self.track_score_repo = Container.get(BuddyTrackScoreRepository)
        self.risk_flag_repo = Container.get(BuddyRiskFlagRepository)

    def score_session(self, session_id: str) -> int:
        with db_session() as db:
            claims = self.claim_repo.find_by_session(db, session_id)
            evidence = self.evidence_repo.find_by_session(db, session_id)
            contradictions = self.contradiction_repo.find_by_session(db, session_id)
            turns = self.turn_repo.find_by_session(db, session_id)
            nodes = self.timeline_node_repo.find_by_session(db, session_id)
            issues = self.timeline_issue_repo.find_by_session(db, session_id)

        transcript = "\n".join(
            f"{'Q' if t.role == TurnRole.INTERVIEWER.value else 'A'}#{_s(t.sequence_num)}: "
            f"{js_slice(t.content_text if t.content_text is not None else '', 0, 800)}"
            for t in turns
        )
        claim_summary = "\n".join(
            f"{_s(c.claim_id)} [{_s(c.category)}/{_s(c.importance)}]: {_s(c.claim_text)}" for c in claims
        )
        evidence_summary = "\n".join(
            f"{_s(e.evidence_id)} [{_s(e.direction)}/{_s(e.strength)}] → {_s(e.claim_id)}: {_s(e.snippet)}"
            for e in evidence
        )
        contradiction_summary = "\n".join(
            f"{_s(c.contradiction_id)} [{_s(c.severity)}] {_s(c.type)}: {_s(c.description)}" for c in contradictions
        )
        timeline_summary = "\n".join(
            [
                *(
                    f"{_s(n.node_id)} [{_s(n.type)}] {_s(n.label)} {_s(n.start_date)}→"
                    f"{_s(n.end_date if n.end_date is not None else 'present')}"
                    for n in nodes
                ),
                *(
                    f"issue {_s(i.issue_id)} [{_s(i.severity)}] {_s(i.type)}: {_s(i.description)}"
                    for i in issues
                ),
            ]
        )

        user_prompt = "\n".join(
            [
                f"Score these dimensions: {', '.join(DIMENSIONS)}",
                "",
                "Claim graph:",
                claim_summary or "(none)",
                "",
                "Evidence:",
                evidence_summary or "(none)",
                "",
                "Contradictions:",
                contradiction_summary or "(none)",
                "",
                "Timeline:",
                timeline_summary or "(none)",
                "",
                "Transcript:",
                transcript or "(none)",
            ]
        )

        # communication_clarity is scored alongside other dimensions but MUST NOT
        # influence them. The fairness section in the prompt makes this explicit.
        # v2 will split this into a separate call to eliminate cross-dimension bias.
        completion = self.llm.batch_completion(
            SYSTEM_PROMPT,
            user_prompt,
            {"name": "track_scoring", "schema": RESPONSE_SCHEMA},
            temperature=0.3,
            max_tokens=4096,
            meta=LlmCallMeta(sessionId=session_id, callType="track_scoring"),
        )
        data = completion.data
        latency_ms = completion.latencyMs
        tokens = completion.tokens

        with db_session() as db:
            self.track_score_repo.delete_by(db, session_id=session_id)
        scores: list[dict[str, Any]] = data["scores"]
        if len(scores) == 0:
            return 0
        rows = [
            BuddyTrackScore(
                id=str(uuid.uuid4()),
                session_id=session_id,
                dimension=s["dimension"],
                status=s["status"],
                # Brain integration: column is decimal(2,1) on the 0-5 brain rubric.
                # Legacy LLM prompt still emits 0-100 (status tiers verified=80-100
                # etc). Scale here at the boundary; this service is retired when
                # brain Scorer ships in Phase 4. Clamp defensively in case the
                # LLM violates its own [0, 100] constraint.
                score=max(0, min(5, float(js_to_fixed(s["score"] / 20, 1)))),
                confidence=Decimal(js_to_fixed(s["confidence"], 3)),
                summary=s["summary"],
                top_evidence=s["top_evidence"],
                top_concerns=s["top_concerns"],
            )
            for s in scores
        ]
        with db_session() as db:
            self.track_score_repo.save_all(db, rows)

        # Any HIGH_RISK dimension is a risk flag — the routing engine reads these
        # to short-circuit to fraud_ops_review.
        high_risk_dims = [s for s in scores if s["status"] == "high_risk" or s["score"] < 20]
        if len(high_risk_dims) > 0:
            with db_session() as db:
                self.risk_flag_repo.delete_by(db, session_id=session_id, flag="track_score_high_risk")
            flag_rows = [
                BuddyRiskFlag(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    flag="track_score_high_risk",
                    severity=Severity.HIGH.value,
                    description=(
                        f"{_s(d['dimension'])} scored {_s(d['score'])} ({_s(d['status'])}): "
                        f"{js_slice(d['summary'], 0, 200)}"
                    ),
                )
                for d in high_risk_dims
            ]
            with db_session() as db:
                self.risk_flag_repo.save_all(db, flag_rows)
        logger.info(
            "[BuddyScoring] persisted %s",
            {"sessionId": session_id, "count": len(rows), "latencyMs": latency_ms, "tokens": tokens},
        )
        return len(rows)


__all__ = ["DIMENSIONS", "SYSTEM_PROMPT", "RESPONSE_SCHEMA", "LlmTrackScoreItem", "ScoringService"]
