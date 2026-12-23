"""Port of `server/services/alan/LivenessService.ts`.

Processes liveness challenges. Per design §10.1, liveness is treated as
**signals only** in v1 — no auto-fail. Server-side validation is deferred
(face pose / phrase match / response latency); for now we record the
client-side result verbatim plus an `outcome` summary.
"""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal
from typing import Any, Optional, TypedDict

from buddy.config import get_properties
from buddy.db import db_session
from buddy.services.buddy.brain.scoring.m5_aggregator import js_to_fixed
from buddy.models.buddy.buddy_liveness_result import BuddyLivenessResult

logger = logging.getLogger("buddy.liveness_service")


class LivenessClientResult(TypedDict, total=False):
    detected: bool
    confidence: float
    # Framing telemetry from the candidate-side MediaPipe FaceLandmarker.
    # Stored verbatim in `alan_liveness_results.raw_signal` for reviewer-facing
    # replay; not used in any auto-decision in v1. 'ok' | 'partial' | 'absent'.
    framing: str
    inFrame: bool
    centered: bool
    lookingAway: bool
    # B4 (improved fidelity mode only): 2+ faces in >= 2 frames of the 60-s
    # window, and the provisional virtual-background heuristic.
    multipleFaces: bool
    virtualBackground: bool


# B4 fields the hosted DTO does not accept; production mode drops them so the
# stored raw_signal stays identical to production.
_B4_FIELDS = ("multipleFaces", "virtualBackground")


def _flag(value: Any) -> Optional[int]:
    """bool → 1/0 for the denormalised INT columns; None when not reported."""
    if value is None:
        return None
    return 1 if value else 0


class LivenessChallengePayload(TypedDict, total=False):
    challengeType: str
    promptId: Optional[str]
    clientResult: Optional[LivenessClientResult]


class LivenessService:
    def record_challenge(self, session_id: str, payload: dict) -> BuddyLivenessResult:
        client_result: Optional[dict[str, Any]] = payload.get("clientResult")
        improved = get_properties().fidelity_mode == "improved"
        multiple_faces: Optional[int] = None
        virtual_background: Optional[int] = None
        if client_result is not None:
            if improved:
                # B4: production never writes these columns, so the
                # second-person / virtual-background penalties never fire.
                multiple_faces = _flag(client_result.get("multipleFaces"))
                virtual_background = _flag(client_result.get("virtualBackground"))
            elif any(k in client_result for k in _B4_FIELDS):
                client_result = {k: v for k, v in client_result.items() if k not in _B4_FIELDS}
        detected = (client_result or {}).get("detected")
        if detected is None:
            detected = False
        confidence = (client_result or {}).get("confidence")
        outcome = "detected" if detected else "not_detected"
        entity = BuddyLivenessResult(
            id=str(uuid.uuid4()),
            session_id=session_id,
            challenge_type=payload["challengeType"],
            prompt_id=payload.get("promptId"),
            outcome=outcome,
            raw_signal={"clientResult": client_result if client_result is not None else None},
            # TS: confidence.toFixed(3) into a DECIMAL(4,3) column.
            # (`js_to_fixed`: JS rounds exact ties up, Python's format() to even.)
            confidence=Decimal(js_to_fixed(confidence, 3)) if confidence is not None else None,
            multiple_faces_seen=multiple_faces,
            virtual_background_active=virtual_background,
        )
        with db_session() as s:
            s.add(entity)
        return entity
