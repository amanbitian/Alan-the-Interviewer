"""Port of the CounterRules parts of
test/server/unit/services/alan/M5ScoringSc30.test.ts (`applyCounterRules
(SC-3.0)` and `location is informational`), plus direct checks of the two
deterministic integrity scorers (IdentityConsistencyScorer has no TS suite;
these pin its audit strings to what the TS code produces)."""
from __future__ import annotations

from buddy.services.buddy.brain.counter_rules import COUNTER_RULE_IDS, apply_counter_rules
from buddy.services.buddy.brain.scoring.identity_consistency_scorer import IdentityConsistencyScorer
from buddy.services.buddy.brain.types.score import (
    derive_final_verdict,
    integrity_score_to_label,
    liveness_score_to_label,
)


def dim(label):
    return {"label": label, "reasonBullets": [f"{label} bullet"], "evidenceQuestion": "Where did you study?"}


def integrity(score, dimension="identity"):
    return {
        "label": liveness_score_to_label(score) if dimension == "liveness" else integrity_score_to_label(score),
        "reasonBullets": ["integrity bullet"],
        "score": score,
        "status": "unclear",
        "confidence": 0.8,
        "summary": f"score {score}",
        "topEvidence": [],
        "topConcerns": [],
        "appliedRules": [],
    }


def track_scores(**over):
    return {
        "education": dim(over.get("education", "PASS")),
        "employment": dim(over.get("employment", "PASS")),
        "roleCredibility": dim(over.get("roleCredibility", "PASS")),
        "communicationClarity": dim(over.get("communicationClarity", "PASS")),
        "jobDescriptionScore": dim(over.get("jobDescriptionScore", "PASS")),
        "identity": integrity(over.get("identityScore", 5), "identity"),
        "liveness": integrity(over.get("livenessScore", 5), "liveness"),
    }


def report(ts):
    return {
        "fraudSignalsFound": [],
        "evidencePerSignal": {},
        "candidateCorrectionsOfResume": [],
        "trackScores": ts,
        "finalVerdict": "REAL",
        "finalVerdictConfidence": 0.9,
        "finalVerdictReasonBullets": ["looks real"],
        "routingDecision": "proceedToNextStage",
        "candidateExperience": {
            "candidateExperienceScore": 3,
            "label": "Mixed",
            "dimensions": {
                "singleQuestion": 3,
                "followUpCoherence": 3,
                "transitionQuality": 3,
                "toneSafety": 3,
                "questionLength": 3,
            },
            "compoundQuestionExamples": [],
            "jarringTransitionExamples": [],
            "worstMoment": None,
            "bestMoment": None,
        },
        "flaggedConcerns": [],
    }


class TestApplyCounterRulesSc30:
    def test_corrects_and_records(self):
        res = apply_counter_rules(report(track_scores(employment="CONCERNING")), {})
        assert res["report"]["finalVerdict"] == "FAKE"
        assert res["report"]["routingDecision"] == "fraudOpsReview"
        assert COUNTER_RULE_IDS["verdictRecomputedFromLabels"] in [a["rule"] for a in res["result"]["appliedRules"]]
        assert res["result"]["appliedRules"][0]["effect"] == "finalVerdict REAL → FAKE (deterministic from labels)"

    def test_correct_verdict_untouched(self):
        res = apply_counter_rules(report(track_scores()), {})
        assert res["report"]["finalVerdict"] == "REAL"
        assert res["report"]["routingDecision"] == "proceedToNextStage"
        assert len(res["result"]["appliedRules"]) == 0

    def test_lock_step(self):
        res = apply_counter_rules(report(track_scores(education="UNCERTAIN")), {})
        assert res["report"]["finalVerdict"] == "UNCERTAIN"
        assert res["report"]["routingDecision"] == "recruiterReview"

    def test_severe_liveness(self):
        res = apply_counter_rules(report(track_scores(livenessScore=1)), {})
        assert res["report"]["trackScores"]["liveness"]["label"] == "CONCERNING"
        assert res["report"]["finalVerdict"] == "FAKE"
        assert res["report"]["routingDecision"] == "fraudOpsReview"

    def test_borderline_liveness(self):
        res = apply_counter_rules(report(track_scores(livenessScore=2)), {})
        assert res["report"]["trackScores"]["liveness"]["label"] == "UNCERTAIN"
        assert res["report"]["finalVerdict"] == "UNCERTAIN"
        assert res["report"]["routingDecision"] == "recruiterReview"

    def test_no_de_escalation(self):
        res = apply_counter_rules(report(track_scores(roleCredibility="CONCERNING")), {})
        assert res["report"]["routingDecision"] == "fraudOpsReview"

    def test_clean_auto_pass(self):
        res = apply_counter_rules(report(track_scores()), None)
        assert res["report"]["routingDecision"] == "proceedToNextStage"
        assert res["report"]["finalVerdict"] == "REAL"
        assert len(res["result"]["appliedRules"]) == 0


class TestLocationInformational:
    def test_keeps_real(self):
        ts = track_scores()
        ts["location"] = {
            "label": "CONCERNING",
            "status": "inconsistent",
            "reasonBullets": ["IP country disagrees with the résumé."],
            "topEvidence": [],
            "topConcerns": ["country mismatch"],
            "appliedRules": [],
        }
        assert derive_final_verdict(ts) == "REAL"
        res = apply_counter_rules(report(ts), {})
        assert res["report"]["finalVerdict"] == "REAL"
        assert res["report"]["routingDecision"] == "proceedToNextStage"


# ── IdentityConsistencyScorer (strings checked against the TS implementation) ──


def identity_signals(**over):
    return {
        "biometricConsent": True,
        "numChecks": 10,
        "faceVisibleRatio": 0.95,
        "avgConfidence": 0.5,
        "multipleFacesInstances": 0,
        "virtualBackgroundInstances": 0,
        **over,
    }


ident = IdentityConsistencyScorer()


class TestIdentityConsistencyScorer:
    def test_consent_gate(self):
        out = ident.score(identity_signals(biometricConsent=False))
        assert out["score"] == 3
        assert out["status"] == "unclear"
        assert out["topConcerns"] == ["Biometric consent not granted"]

    def test_min_checks_gate(self):
        out = ident.score(identity_signals(numChecks=2))
        assert out["appliedRules"] == [{"rule": "gate.minLivenessChecks", "effect": "numChecks=2 < 3 → 3 / unclear"}]

    def test_clean(self):
        out = ident.score(identity_signals())
        assert out["score"] == 5
        assert out["status"] == "verified"
        assert out["appliedRules"][0]["effect"] == "fvr=0.95 → base=5"
        assert out["topEvidence"] == ["Face visible 95% of frames"]
        assert out["confidence"] == min(0.95, 0.5 + 10 * 0.03)
        assert out["summary"] == "Identity consistency 5/5 across 10 liveness checks."

    def test_upgrade_at_4(self):
        out = ident.score(identity_signals(faceVisibleRatio=0.85, avgConfidence=0.8))
        assert out["score"] == 5
        assert "upgrade.gazeHeadConfidence" in [r["rule"] for r in out["appliedRules"]]
        assert out["topEvidence"][1] == "Gaze + head confidence 0.80 — upgrade applied"

    def test_to_fixed_half_up(self):
        # 0.825.toFixed(2) is "0.83" in JS only if the binary value is ≥ .825;
        # it is 0.82499999… so JS prints "0.82" — and so must we.
        out = ident.score(identity_signals(faceVisibleRatio=0.825))
        assert out["appliedRules"][0]["effect"] == "fvr=0.82 → base=4"
        out = ident.score(identity_signals(faceVisibleRatio=0.875))  # exact binary half → JS rounds up
        assert out["appliedRules"][0]["effect"] == "fvr=0.88 → base=4"

    def test_multiple_faces(self):
        out = ident.score(identity_signals(multipleFacesInstances=2, virtualBackgroundInstances=1))
        assert out["score"] == 3
        assert out["topConcerns"] == [
            "Second face detected 2 times (≈ 120 s)",
            "Virtual / OS-level background blur active in 1 checks",
        ]
        assert out["summary"] == (
            "Identity consistency 3/5 across 10 liveness checks; second face seen 2× (~60s each); "
            "virtual background active in 1 checks."
        )
        out = ident.score(identity_signals(multipleFacesInstances=5))
        assert out["score"] == 2
        assert out["status"] == "inconsistent"
