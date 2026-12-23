"""Tests for buddy.services.buddy.brain_scoring_pipeline.

Ports the `buildIdentitySignals` block of
test/server/unit/services/alan/M5ClaimAggregate.test.ts (Track A: the identity
not_detected fix), plus a few pure-helper checks.
"""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from buddy.services.buddy.brain_scoring_pipeline import (
    build_identity_signals,
    country_code_from_location,
    claim_derived_narrative,
    compose_final_report_blob,
    without_keys,
)


def session(**over):
    base = {"biometric_consent": 1}
    base.update(over)
    return SimpleNamespace(**base)


def sample(**over):
    base = {
        "outcome": "detected",
        "confidence": Decimal("0.900"),
        "raw_signal": None,
        "multiple_faces_seen": None,
        "virtual_background_active": None,
        "challenge_type": "periodic_presence_check",
    }
    base.update(over)
    return SimpleNamespace(**base)


def client_result(detected: bool) -> dict:
    """The payload the candidate UI actually POSTs on a presence check."""
    return {
        "clientResult": {
            "detected": detected,
            "confidence": 0.8 if detected else 0.1,
            "framing": "ok" if detected else "absent",
            "inFrame": detected,
            "centered": detected,
            "lookingAway": not detected,
        }
    }


def test_scores_an_absent_face_as_not_visible():
    # Session ab2247a2: 1 identity_check_face detected + 20 periodic checks
    # not_detected. Stored 5/5 PASS "Face visible 100% of frames" before the fix.
    samples = [
        sample(
            challenge_type="identity_check_face",
            outcome="detected",
            confidence=Decimal("1.000"),
            raw_signal=client_result(True),
        ),
        *[
            sample(outcome="not_detected", confidence=Decimal("0.100"), raw_signal=client_result(False))
            for _ in range(20)
        ],
    ]
    signals = build_identity_signals(session(), samples)
    assert signals["numChecks"] == 21
    assert signals["faceVisibleRatio"] == pytest.approx(1 / 21, abs=1e-4)


def test_ignores_nonzero_confidence_on_explicitly_not_detected_row():
    # Fallback path: no clientResult payload, only outcome + confidence columns.
    signals = build_identity_signals(
        session(),
        [
            sample(outcome="not_detected", confidence=Decimal("0.100"), raw_signal=None),
            sample(outcome="not_detected", confidence="0.100", raw_signal=None),
        ],
    )
    assert signals["faceVisibleRatio"] == 0
    assert signals["avgConfidence"] == pytest.approx(0.1, abs=1e-4)


def test_counts_detected_fallback_row_at_exactly_half_confidence():
    # The FE floors a detected face at 0.5, so a bare `c > 0.5` test would
    # drop a genuinely visible face that happened to be looking away.
    signals = build_identity_signals(
        session(), [sample(outcome="detected", confidence=Decimal("0.500"), raw_signal=None)]
    )
    assert signals["faceVisibleRatio"] == 1


def test_counts_fully_visible_session_as_100_percent():
    signals = build_identity_signals(
        session(),
        [
            sample(raw_signal=client_result(True)),
            sample(raw_signal=client_result(True)),
            sample(raw_signal=client_result(True)),
        ],
    )
    assert signals["faceVisibleRatio"] == 1
    assert signals["avgConfidence"] == pytest.approx(0.8, abs=1e-4)


def test_reads_denormalised_multi_face_and_virtual_background_columns():
    signals = build_identity_signals(
        session(),
        [
            sample(multiple_faces_seen=1, virtual_background_active=1),
            sample(multiple_faces_seen=1, virtual_background_active=0),
            sample(),
        ],
    )
    assert signals["multipleFacesInstances"] == 2
    assert signals["virtualBackgroundInstances"] == 1


def test_carries_biometric_consent_through():
    assert build_identity_signals(session(), [])["biometricConsent"] is True
    assert build_identity_signals(session(biometric_consent=0), [])["biometricConsent"] is False


def test_zero_ratio_rather_than_nan_with_no_samples():
    signals = build_identity_signals(session(), [])
    assert signals["faceVisibleRatio"] == 0
    assert signals["avgConfidence"] == 0


# ── helpers ─────────────────────────────────────────────────────────────────


def test_country_code_from_location():
    assert country_code_from_location("Bengaluru, Karnataka, in") == "IN"
    assert country_code_from_location("Somewhere, KA") == "KA"
    assert country_code_from_location("Karnataka") is None
    assert country_code_from_location(None) is None
    assert country_code_from_location("") is None


def test_claim_derived_narrative_keeps_concerns_empty_on_real_and_fills_otherwise():
    claims = [
        {"stageId": "employment1", "status": "CONCERNING", "evidenceSummary": "could not name the team",
         "reasonBullets": [], "targetClaim": "Led payments at Acme"},
        {"stageId": "education", "status": "SUPPORTED", "evidenceSummary": "named the thesis",
         "reasonBullets": [], "targetClaim": "MSc"},
    ]
    real = claim_derived_narrative(claims, "REAL")
    assert real["keyConcerns"] == []
    assert real["keyHighlights"] == ["education: named the thesis"]
    assert real["reviewerFollowups"] == ["Re-probe Led payments at Acme — still concerning."]
    fake = claim_derived_narrative(claims, "FAKE")
    assert fake["keyConcerns"] == ["employment1: could not name the team"]
    assert claim_derived_narrative([], "UNCERTAIN") == {
        "keyHighlights": [], "keyConcerns": [], "reviewerFollowups": []}


def test_compose_final_report_blob_names_the_fraud_stack_and_protects_fixed_keys():
    report = {"finalVerdict": "REAL", "trackScores": {}}
    rules = [{"rule": "r", "effect": "e"}]
    plain = compose_final_report_blob(report, rules, {})
    assert plain["generatedBy"].startswith("brain.Scorer") and "FraudStack" not in plain["generatedBy"]
    tiered = compose_final_report_blob(report, rules, {"tiered": {}, "scorecard": {}, "counterRulesApplied": "x"})
    assert tiered["generatedBy"].startswith("brain.M5LightweightScorer")
    assert tiered["generatedBy"].endswith("(Tier4Runner + LocationV2 + M5ScorecardWriter)")
    # extras are spread before the fixed keys, so they can never overwrite them
    assert tiered["counterRulesApplied"] == rules
    assert without_keys(tiered, ("scorecard", "missing")).keys() == {
        "finalVerdict", "trackScores", "tiered", "counterRulesApplied", "generatedBy"}
