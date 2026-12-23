"""Port of `server/services/alan/ClassificationService.ts`.

T007 — per-turn answer classification (legacy circuit-open fallback).

Used by the orchestrator only when the brain advance path fails (e.g. the
unified LLM client's circuit breaker is open). Sub-second target; failures
resolve to `unclear` so the loop can keep moving.

Prompt + model are DB-driven (PromptStore → `classification`, scoped to the
session's challenge); the call runs through the unified BrainLlmClient
(full trace logged to alan_llm_calls).
"""
from __future__ import annotations

import logging
from typing import Any, Optional, TypedDict

from sqlalchemy import select

from buddy.container import Container
from buddy.db import db_session
from buddy.models.buddy import BuddyClaim, BuddyInterviewSession, BuddyInterviewTurn
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.json_repair import parse_or_repair_plan_json
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.types.enums import TurnRole

logger = logging.getLogger("buddy.classification_service")


def _js_slice(s: str, start: int, end: int) -> str:
    """JS `str.slice(start, end)` — UTF-16 code units."""
    return s.encode("utf-16-le", "surrogatepass")[2 * start : 2 * end].decode("utf-16-le", "surrogatepass")


class AnswerClassification(TypedDict):
    # 'specific' | 'generic' | 'contradictory' | 'evasive' | 'unclear'
    classification: str
    keySignals: list[str]
    # [{claimId, direction: supports|contradicts|unclear|requires_followup, snippet}]
    inlineEvidence: list[dict[str, Any]]
    latencyMs: int


class ClassificationService:
    def __init__(self) -> None:
        self.brain: BrainLlmClient = Container.get(BrainLlmClient)
        self.prompt_store: PromptStore = Container.get(PromptStore)

    def classify_answer(self, session_id: str, turn_id: str) -> AnswerClassification:
        with db_session() as s:
            turn = s.get(BuddyInterviewTurn, turn_id)
            if not turn or not turn.content_text:
                return self._unclear(0)

            # Last 3 turns + the candidate answer give the LLM enough context without
            # ballooning input tokens.
            recent = list(
                s.scalars(
                    select(BuddyInterviewTurn)
                    .where(BuddyInterviewTurn.session_id == session_id)
                    .order_by(BuddyInterviewTurn.sequence_num.desc())
                    .limit(6)
                ).all()
            )
            claims = list(s.scalars(select(BuddyClaim).where(BuddyClaim.session_id == session_id)).all())

        ordered = list(reversed(recent))
        interviewer_turns = [t for t in ordered if t.role == TurnRole.INTERVIEWER.value]
        last_question = interviewer_turns[-1] if interviewer_turns else None

        claim_summary = "\n".join(
            f"{c.claim_id} [{c.category}/{c.importance}]: {_js_slice(c.claim_text or '', 0, 200)}" for c in claims
        )

        user_prompt = "\n".join(
            [
                "Claim graph:",
                claim_summary or "(none)",
                "",
                "Recent turns (oldest first):",
                *[f"{t.role}#{t.sequence_num}: {_js_slice(t.content_text or '', 0, 500)}" for t in ordered],
                "",
                f"Question being answered: {(last_question.content_text if last_question and last_question.content_text is not None else '(unknown)')}",
                f"Candidate answer: {turn.content_text}",
            ]
        )

        try:
            with db_session() as s:
                session = s.get(BuddyInterviewSession, session_id)
                track_challenge_id: Optional[int] = session.track_challenge_id if session else None
            cfg = self.prompt_store.get_system_prompt_with_model("classification", track_challenge_id)
            result = self.brain.call(
                BrainCallArgs(
                    model=cfg.modelName,
                    system=cfg.content,
                    user=user_prompt,
                    maxTokens=512,
                    temperature=0,
                    sessionId=session_id,
                    callType="classification",
                    promptId=cfg.promptId,
                )
            )
            parsed = parse_or_repair_plan_json(result.text)
            if parsed is None:
                return self._unclear(result.latencyMs)
            data = parsed["value"]
            if data is None:
                # `data.classification` on null throws in TS → caught below → unclear.
                raise TypeError("Cannot read properties of null (reading 'classification')")
            if not isinstance(data, dict):
                data = {}
            key_signals = data.get("key_signals")
            inline = data.get("inline_evidence")
            inline_evidence = []
            for e in inline if isinstance(inline, list) else []:
                if e is None:
                    # `e.claim_id` on a null entry throws in TS → caught below → unclear.
                    raise TypeError("Cannot read properties of null (reading 'claim_id')")
                e = e if isinstance(e, dict) else {}
                inline_evidence.append(
                    {"claimId": e.get("claim_id"), "direction": e.get("direction"), "snippet": e.get("snippet")}
                )
            return {
                "classification": data.get("classification"),
                "keySignals": key_signals if isinstance(key_signals, list) else [],
                "inlineEvidence": inline_evidence,
                "latencyMs": result.latencyMs,
            }
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddyClassification] llm failed, returning unclear %s",
                {"error": str(err), "sessionId": session_id, "turnId": turn_id},
            )
            return self._unclear(0)

    def _unclear(self, latency_ms: int) -> AnswerClassification:
        return {
            "classification": "unclear",
            "keySignals": [],
            "inlineEvidence": [],
            "latencyMs": latency_ms,
        }
