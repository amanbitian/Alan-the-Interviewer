"""Port of server/services/alan/ContradictionService.ts.

T024 — post-session contradiction detection. Reads claim graph + evidence +
transcript, persists contradictions to `alan_contradictions`. Idempotent per
session.

Prompt + model are DB-driven (PromptStore → `contradiction_detector`, scoped
to the session's challenge); the call runs through the unified BrainLlmClient
(provider inferred from the model id, full trace logged to alan_llm_calls).
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Literal, Optional, TypedDict

from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy.buddy_contradiction import BuddyContradiction
from buddy.models.buddy.buddy_risk_flag import BuddyRiskFlag
from buddy.repositories.buddy import (
    BuddyClaimRepository,
    BuddyContradictionRepository,
    BuddyEvidenceRepository,
    BuddyInterviewSessionRepository,
    BuddyInterviewTurnRepository,
    BuddyRiskFlagRepository,
)
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.json_repair import parse_or_repair_plan_json
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.scoring.m5_aggregator import js_number_str, js_slice
from buddy.services.buddy.types.enums import TurnRole

logger = logging.getLogger("buddy.contradiction_service")


class LlmContradictionItem(TypedDict, total=False):
    contradiction_id: str
    related_claim_ids: list[str]
    type: str
    severity: Literal["low", "medium", "high"]
    description: str
    sources: list[str]
    recommended_followup: Optional[str]


class ContradictionService:
    def __init__(self) -> None:
        self.brain = Container.get(BrainLlmClient)
        self.prompt_store = Container.get(PromptStore)
        self.session_repo = BuddyInterviewSessionRepository()
        self.claim_repo = BuddyClaimRepository()
        self.evidence_repo = BuddyEvidenceRepository()
        self.contradiction_repo = BuddyContradictionRepository()
        self.turn_repo = BuddyInterviewTurnRepository()
        self.risk_flag_repo = BuddyRiskFlagRepository()

    def detect_contradictions(self, session_id: str) -> int:
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            claims = self.claim_repo.find_by_session(db, session_id)
            evidence = self.evidence_repo.find_by_session(db, session_id)
            turns = self.turn_repo.find_by_session(db, session_id)
        if len(claims) == 0:
            return 0

        # `.slice(0, 1000)` counts UTF-16 code units in JS (js_slice).
        transcript = "\n".join(
            f"{'Q' if t.role == TurnRole.INTERVIEWER.value else 'A'}#{js_number_str(t.sequence_num)}: "
            f"{js_slice(t.content_text if t.content_text is not None else '', 0, 1000)}"
            for t in turns
        )
        claim_summary = "\n".join(f"{c.claim_id}: {c.claim_text}" for c in claims)
        evidence_summary = "\n".join(
            f"{e.evidence_id} [{e.direction}/{js_number_str(e.strength)}] → {e.claim_id}: {e.snippet}"
            for e in evidence
        )

        user_prompt = "\n".join(
            [
                "Claim graph:",
                claim_summary,
                "",
                "Evidence:",
                evidence_summary or "(none)",
                "",
                "Transcript:",
                transcript,
            ]
        )

        cfg = self.prompt_store.get_system_prompt_with_model(
            "contradiction_detector",
            session.track_challenge_id if session is not None else None,
        )
        result = self.brain.call(
            BrainCallArgs(
                model=cfg.modelName,
                system=cfg.content,
                user=user_prompt,
                maxTokens=2048,
                temperature=0.2,
                sessionId=session_id,
                callType="contradiction_detector",
                promptId=cfg.promptId,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            raise Exception(f"[BuddyContradiction] unparseable JSON for session {session_id}")
        data: Any = parsed["value"]
        if data is None:
            # TS: `data.contradictions` on null throws a TypeError before the delete.
            raise TypeError("Cannot read properties of null (reading 'contradictions')")
        raw = data.get("contradictions") if isinstance(data, dict) else None
        contradictions: list[dict[str, Any]] = raw if isinstance(raw, list) else []

        with db_session() as db:
            self.contradiction_repo.delete_by(db, session_id=session_id)
            if len(contradictions) == 0:
                return 0
            rows = [
                BuddyContradiction(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    contradiction_id=c.get("contradiction_id"),
                    related_claim_ids=c.get("related_claim_ids"),
                    type=c.get("type"),
                    severity=c.get("severity"),
                    description=c.get("description"),
                    sources=c.get("sources"),
                    recommended_followup=c.get("recommended_followup"),
                )
                for c in contradictions
            ]
            self.contradiction_repo.save_all(db, rows)

        # Each high-severity contradiction also surfaces as a risk flag so the
        # routing engine + reviewer dashboard pick it up without re-deriving.
        high_severity = [c for c in contradictions if c.get("severity") == "high"]
        if len(high_severity) > 0:
            with db_session() as db:
                self.risk_flag_repo.delete_by(
                    db, session_id=session_id, flag="contradiction_high_severity"
                )
                flag_rows = [
                    BuddyRiskFlag(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        flag="contradiction_high_severity",
                        severity=c.get("severity"),
                        description=c.get("description"),
                    )
                    for c in high_severity
                ]
                self.risk_flag_repo.save_all(db, flag_rows)
        logger.info(
            "[BuddyContradiction] persisted %s",
            {
                "sessionId": session_id,
                "count": len(rows),
                "latencyMs": result.latencyMs,
                "tokens": result.usage.inputTokens + result.usage.outputTokens,
            },
        )
        return len(rows)
