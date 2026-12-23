"""Port of server/services/alan/brain/scoring/IdentityConsistencyScorer.ts.

Track A — Identity Consistency scorer.

Deterministic. No LLM. Reference: brain 1B Integrity Scoring doc.

Pipeline:
  1. Hard gates (override all scoring):
       - biometricConsent = false              → 3 / unclear
       - numChecks < 3                          → 3 / unclear
  2. Base score from face_visible_ratio:
       ≥ 0.92 → 5
       ≥ 0.82 → 4
       ≥ 0.68 → 3
       ≥ 0.50 → 2
       <  0.50 → 1
  3. Confidence upgrade: avgConfidence ≥ 0.78 AND base = 4 → +1
     (no degrade — looking away while thinking is normal).
  4. Multiple-face penalty (multipleFacesInstances; each ≈ 60 s):
       1 instance  → note only, no score change
       2-3         → -2
       ≥ 4         → cap final score at 2
  5. Confidence baseline = clamp(0.50 + numChecks × 0.03, 0, 0.95).
     Virtual-background active → confidence -= 0.20 (no score deduction).

Maps final score 1..5 → status:
  5 → verified · 4 → likelyTrue · 3 → unclear · 2 → inconsistent · 1 → highRisk

Input is an `IdentitySignals` dict and the result an `IntegrityScoreResult`
dict (TS keys). Number formatting goes through the JS-semantics helpers so
the reviewer-facing audit strings match the TS build exactly.
"""
from __future__ import annotations

from typing import Any

from buddy.services.buddy.brain.scoring.m5_aggregator import js_number_str, js_to_fixed


class IdentityConsistencyScorer:
    def score(self, signals: dict[str, Any]) -> dict[str, Any]:
        applied: list[dict[str, str]] = []
        evidence: list[str] = []
        concerns: list[str] = []

        # ── Step 1: hard gates ──────────────────────────────────────────────────
        if not signals.get("biometricConsent"):
            applied.append({"rule": "gate.biometricConsent", "effect": "override → 3 / unclear"})
            return _finalise(
                {
                    "score": 3,
                    "status": "unclear",
                    "confidence": 0.5,
                    "topEvidence": [],
                    "topConcerns": ["Biometric consent not granted"],
                    "summary": "Biometric consent gate — score forced to unclear.",
                    "appliedRules": applied,
                }
            )
        num_checks = signals["numChecks"]
        if num_checks < 3:
            applied.append(
                {
                    "rule": "gate.minLivenessChecks",
                    "effect": f"numChecks={js_number_str(num_checks)} < 3 → 3 / unclear",
                }
            )
            return _finalise(
                {
                    "score": 3,
                    "status": "unclear",
                    "confidence": 0.5,
                    "topEvidence": [],
                    "topConcerns": [f"Only {js_number_str(num_checks)} liveness checks recorded"],
                    "summary": "Insufficient liveness samples — score forced to unclear.",
                    "appliedRules": applied,
                }
            )

        # ── Step 2: base score from faceVisibleRatio ────────────────────────────
        fvr = signals["faceVisibleRatio"]
        if fvr >= 0.92:
            base = 5
        elif fvr >= 0.82:
            base = 4
        elif fvr >= 0.68:
            base = 3
        elif fvr >= 0.5:
            base = 2
        else:
            base = 1
        applied.append({"rule": "base.faceVisibleRatio", "effect": f"fvr={js_to_fixed(fvr, 2)} → base={base}"})
        evidence.append(f"Face visible {js_to_fixed(fvr * 100, 0)}% of frames")

        # ── Step 3: gaze + head confidence upgrade (+1 only when base=4) ────────
        score: Any = base
        avg_confidence = signals["avgConfidence"]
        if avg_confidence >= 0.78 and base == 4:
            score = 5
            applied.append(
                {
                    "rule": "upgrade.gazeHeadConfidence",
                    "effect": f"avgConfidence={js_to_fixed(avg_confidence, 2)} ≥ 0.78 AND base=4 → +1",
                }
            )
            evidence.append(f"Gaze + head confidence {js_to_fixed(avg_confidence, 2)} — upgrade applied")
        elif avg_confidence >= 0.78:
            evidence.append(f"Gaze + head confidence {js_to_fixed(avg_confidence, 2)} (no upgrade — base ≠ 4)")

        # ── Step 4: multiple-face penalty / cap ─────────────────────────────────
        mfi = signals["multipleFacesInstances"]
        if mfi == 1:
            applied.append({"rule": "note.multipleFaces", "effect": "1 instance → note only"})
            concerns.append("Second face detected once (≈ 60 s)")
        elif 2 <= mfi <= 3:
            score = max(1, score - 2)
            applied.append(
                {
                    "rule": "penalty.multipleFaces",
                    "effect": f"{js_number_str(mfi)} instances → -2 → score={js_number_str(score)}",
                }
            )
            concerns.append(f"Second face detected {js_number_str(mfi)} times (≈ {js_number_str(mfi * 60)} s)")
        elif mfi >= 4:
            score = min(score, 2)
            applied.append(
                {
                    "rule": "cap.multipleFaces",
                    "effect": f"{js_number_str(mfi)} instances ≥ 4 → cap at 2 → score={js_number_str(score)}",
                }
            )
            concerns.append(
                f"Second face detected {js_number_str(mfi)} times (≈ {js_number_str(mfi * 60)} s) — sustained presence"
            )

        # ── Step 5: confidence ─────────────────────────────────────────────────
        confidence = min(0.95, 0.5 + num_checks * 0.03)
        vbi = signals["virtualBackgroundInstances"]
        if vbi > 0:
            confidence = max(0, confidence - 0.2)
            applied.append(
                {
                    "rule": "confidence.virtualBackground",
                    "effect": f"{js_number_str(vbi)} instances → confidence -0.20",
                }
            )
            concerns.append(f"Virtual / OS-level background blur active in {js_number_str(vbi)} checks")

        return _finalise(
            {
                "score": _clamp_score(score),
                "status": _score_to_status(_clamp_score(score)),
                "confidence": confidence,
                "topEvidence": evidence[0:3],
                "topConcerns": concerns[0:3],
                "summary": _build_summary(_clamp_score(score), signals),
                "appliedRules": applied,
            }
        )


# ───── helpers ──────────────────────────────────────────────────────────────


def _clamp_score(s: Any) -> Any:
    if s < 1:
        return 1
    if s > 5:
        return 5
    return s


def _score_to_status(score: Any) -> str:
    if score >= 5:
        return "verified"
    if score >= 4:
        return "likelyTrue"
    if score >= 3:
        return "unclear"
    if score >= 2:
        return "inconsistent"
    return "highRisk"


def _finalise(r: dict[str, Any]) -> dict[str, Any]:
    return r


def _build_summary(score: Any, s: dict[str, Any]) -> str:
    parts: list[str] = [
        f"Identity consistency {js_number_str(score)}/5 across {js_number_str(s['numChecks'])} liveness checks"
    ]
    if s["multipleFacesInstances"] > 0:
        parts.append(f"second face seen {js_number_str(s['multipleFacesInstances'])}× (~60s each)")
    if s["virtualBackgroundInstances"] > 0:
        parts.append(f"virtual background active in {js_number_str(s['virtualBackgroundInstances'])} checks")
    return "; ".join(parts) + "."


__all__ = ["IdentityConsistencyScorer"]
