"""Port of server/services/alan/EvidenceExtractionService.ts.

T023 — post-session evidence extraction. Reads the full transcript + claim
graph, returns evidence rows linked to claims, persists to `alan_evidence`.
Idempotent per session — re-running drops existing evidence first so the
post-session pipeline can be retried safely.

Prompt + model are DB-driven (PromptStore → `evidence_extractor`, scoped to
the session's challenge); the call runs through the unified BrainLlmClient
(provider inferred from the model id, full trace logged to alan_llm_calls).
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Literal, Optional, TypedDict

from alan.container import Container
from alan.db import db_session
from alan.models.alan.alan_evidence import AlanEvidence
from alan.repositories.alan import (
    AlanClaimRepository,
    AlanEvidenceRepository,
    AlanInterviewSessionRepository,
    AlanInterviewTurnRepository,
)
from alan.services.alan.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from alan.services.alan.brain.json_repair import parse_or_repair_plan_json
from alan.services.alan.brain.prompt_store import PromptStore
from alan.services.alan.brain.scoring.m5_aggregator import js_number_str, js_slice
from alan.services.alan.types.enums import TurnRole

logger = logging.getLogger("alan.evidence_extraction_service")


class LlmEvidenceItem(TypedDict, total=False):
    evidence_id: str
    claim_id: str
    source_type: str
    source_ref: Optional[str]
    snippet: str
    direction: Literal["supports", "contradicts", "unclear", "requires_followup"]
    strength: float
    notes: Optional[str]


class EvidenceExtractionService:
    def __init__(self) -> None:
        self.brain = Container.get(BrainLlmClient)
        self.prompt_store = Container.get(PromptStore)
        self.session_repo = AlanInterviewSessionRepository()
        self.turn_repo = AlanInterviewTurnRepository()
        self.claim_repo = AlanClaimRepository()
        self.evidence_repo = AlanEvidenceRepository()

    def extract_evidence(self, session_id: str) -> int:
        with db_session() as db:
            session = self.session_repo.find_by_id(db, session_id)
            turns = self.turn_repo.find_by_session(db, session_id)
            claims = self.claim_repo.find_by_session(db, session_id)
        if len(claims) == 0 or len(turns) == 0:
            return 0

        # `.slice(0, 1000)` counts UTF-16 code units in JS (js_slice).
        transcript = "\n".join(
            f"{'Q' if t.role == TurnRole.INTERVIEWER.value else 'A'}#{js_number_str(t.sequence_num)}: "
            f"{js_slice(t.content_text if t.content_text is not None else '', 0, 1000)}"
            for t in turns
        )
        claim_summary = "\n".join(
            f"{c.claim_id} [{c.category}/{c.importance}]: {c.claim_text}" for c in claims
        )

        user_prompt = "\n".join(
            ["Claim graph:", claim_summary, "", "Full transcript:", transcript]
        )

        cfg = self.prompt_store.get_system_prompt_with_model(
            "evidence_extractor",
            session.track_challenge_id if session is not None else None,
        )
        result = self.brain.call(
            BrainCallArgs(
                model=cfg.modelName,
                system=cfg.content,
                user=user_prompt,
                maxTokens=4096,
                temperature=0.2,
                sessionId=session_id,
                callType="evidence_extractor",
                promptId=cfg.promptId,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            raise Exception(f"[AlanEvidence] unparseable JSON for session {session_id}")
        data: Any = parsed["value"]
        if data is None:
            # TS: `data.evidence` on null throws a TypeError before the delete.
            raise TypeError("Cannot read properties of null (reading 'evidence')")
        evidence_raw = data.get("evidence") if isinstance(data, dict) else None
        evidence: list[dict[str, Any]] = evidence_raw if isinstance(evidence_raw, list) else []
        # Local fix (both fidelity modes: a crash fix, not a behaviour change): one
        # model item without a required field (seen: a null `strength`) used to
        # fail the insert and with it the whole post-session pipeline, so the
        # candidate got no report at all. Drop just that item.
        required = ("evidence_id", "claim_id", "source_type", "snippet", "direction", "strength")
        kept = [e for e in evidence if isinstance(e, dict) and all(e.get(k) not in (None, "") for k in required)
                and isinstance(e.get("strength"), (int, float))]
        if len(kept) != len(evidence):
            logger.warning("[AlanEvidence] dropped malformed evidence items %s",
                           {"sessionId": session_id, "dropped": len(evidence) - len(kept), "kept": len(kept)})
        evidence = [{**e, "strength": int(e["strength"])} for e in kept]

        with db_session() as db:
            # Idempotent rerun: delete prior evidence and re-insert.
            self.evidence_repo.delete_by(db, session_id=session_id)
            if len(evidence) == 0:
                return 0
            rows = [
                AlanEvidence(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    evidence_id=e.get("evidence_id"),
                    claim_id=e.get("claim_id"),
                    source_type=e.get("source_type"),
                    source_ref=e.get("source_ref"),
                    snippet=e.get("snippet"),
                    direction=e.get("direction"),
                    strength=e.get("strength"),
                    notes=e.get("notes"),
                )
                for e in evidence
            ]
            self.evidence_repo.save_all(db, rows)
        logger.info(
            "[AlanEvidence] persisted %s",
            {
                "sessionId": session_id,
                "count": len(rows),
                "latencyMs": result.latencyMs,
                "tokens": result.usage.inputTokens + result.usage.outputTokens,
            },
        )
        return len(rows)
