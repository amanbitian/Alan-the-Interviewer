"""Port of test/server/unit/services/alan/M5ClaimAggregate.test.ts — the parts
that cover M5Aggregator, CounterRules (claimAggregate source) and
LivenessScorer. (The SC-4.0 verdict rule and Rule 6 describes were retired
upstream with the two-call path, Nov 2026.) (Schema describes belong to the types port; the
`buildIdentitySignals` describe belongs to BrainScoringPipeline.)"""
from __future__ import annotations

import pytest

from buddy.services.buddy.brain.counter_rules import COUNTER_RULE_IDS, apply_counter_rules
from buddy.services.buddy.brain.scoring.liveness_scorer import LivenessScorer
from buddy.services.buddy.brain.scoring.m5_aggregator import (
    DEPTH_TO_IMPORTANCE,
    UNDECLARED_DEPTH_IMPORTANCE,
    UNGROUPED_STAGES,
    VERDICT_EXCLUDED_DIMENSIONS,
    VERDICT_EXCLUDED_STAGES,
    claim_mean_score,
    depth_by_stage_from_plan,
    dimension_for_stage,
    importance_of,
    is_claim_thread_stage,
    is_mapped_stage,
)
from buddy.services.buddy.brain.types.score import integrity_score_to_label, liveness_score_to_label


def claim(stage_id, status, **over):
    return {
        "stageId": stage_id,
        "targetClaim": f"{stage_id} claim",
        "claimImportance": "medium",
        "status": status,
        "evidenceSummary": f"{status} on {stage_id}",
        "reasonBullets": [f"{stage_id} bullet"],
        **over,
    }


DEPTHS = {
    "opening": 0,
    "education": 1,
    "employment0": 4,
    "employment1": 2,
    "projectFocus": 2,
    "jobSpecificFit": 2,
}


# ── importance ─────────────────────────────────────────────────────────────


class TestImportanceOf:
    @pytest.mark.parametrize("depth,expected", [(0, "exclude"), (1, "low"), (2, "medium"), (3, "high"), (4, "high")])
    def test_maps(self, depth, expected):
        assert DEPTH_TO_IMPORTANCE[depth] == expected
        assert importance_of("stage", {"stage": depth}) == expected

    def test_undeclared_is_low(self):
        assert importance_of("chronology", {}) == UNDECLARED_DEPTH_IMPORTANCE
        assert UNDECLARED_DEPTH_IMPORTANCE == "low"

    def test_unknown_depth_is_low(self):
        assert importance_of("stage", {"stage": 9}) == "low"

    def test_js_number_keys(self):
        # JS indexes by String(depth): 2.0 hits "2", 2.5 misses, "2" is not a number.
        assert importance_of("stage", {"stage": 2.0}) == "medium"
        assert importance_of("stage", {"stage": 2.5}) == "low"
        assert importance_of("stage", {"stage": "2"}) == "low"
        assert importance_of("stage", {"stage": True}) == "low"


class TestDepthByStageFromPlan:
    def test_indexes(self):
        assert depth_by_stage_from_plan(
            {"stages": [{"stageId": "education", "depthBudget": 1}, {"stageId": "employment0", "depthBudget": 4}]}
        ) == {"education": 1, "employment0": 4}

    def test_skips_bad_stages(self):
        assert (
            depth_by_stage_from_plan(
                {
                    "stages": [
                        {"stageId": "education"},
                        {"stageId": "employment0", "depthBudget": "4"},
                        {"stageId": "", "depthBudget": 2},
                        None,
                        "nonsense",
                    ]
                }
            )
            == {}
        )

    def test_missing_plan(self):
        assert depth_by_stage_from_plan(None) == {}
        assert depth_by_stage_from_plan({}) == {}
        assert depth_by_stage_from_plan({"stages": "not an array"}) == {}


class TestClaimMeanScore:
    def test_average(self):
        assert (
            claim_mean_score(
                [claim("a", "SUPPORTED"), claim("b", "PARTIALLY_SUPPORTED"), claim("c", "CONCERNING")]
            )
            == 3.3
        )

    def test_rounding_half_up(self):
        # (5+5+5+2)/4*10 = 42.5 → Math.round → 43 → 4.3 (Python round() gives 4.2).
        assert claim_mean_score([claim("a", "SUPPORTED")] * 3 + [claim("b", "CONCERNING")]) == 4.3

    def test_none(self):
        assert claim_mean_score([]) is None


# ── stage → dimension mapping ──────────────────────────────────────────────


class TestDimensionForStage:
    @pytest.mark.parametrize(
        "stage_id,dimension",
        [
            ("education", "education"),
            ("education1", "education"),
            ("employment0", "employment"),
            ("employment12", "employment"),
            ("employmentSkim0", "employment"),
            ("chronology", "employment"),
            ("projectFocus", "roleCredibility"),
            ("roleCredibility", "roleCredibility"),
            ("consistencyStressTest", "roleCredibility"),
            ("jobSpecificFit", "jobDescriptionScore"),
        ],
    )
    def test_maps(self, stage_id, dimension):
        assert dimension_for_stage(stage_id) == dimension
        assert is_mapped_stage(stage_id) is True

    @pytest.mark.parametrize("stage_id", ["opening", "identity", "closing", ""])
    def test_no_dimension(self, stage_id):
        assert dimension_for_stage(stage_id) is None
        assert is_claim_thread_stage(stage_id) is False

    @pytest.mark.parametrize("stage_id", ["behavioralPlausibility", "candidateAddendum"])
    def test_ungrouped(self, stage_id):
        assert dimension_for_stage(stage_id) is None
        assert is_claim_thread_stage(stage_id) is True
        assert stage_id in UNGROUPED_STAGES
        assert is_mapped_stage(stage_id) is True

    def test_unknown(self):
        assert dimension_for_stage("somethingNew") == "roleCredibility"
        assert is_claim_thread_stage("somethingNew") is True
        assert is_mapped_stage("somethingNew") is False


# ── applyCounterRules (claimAggregate) ─────────────────────────────────────


def _dim(label, score):
    return {
        "label": label,
        "status": None,
        "score": score,
        "reasonBullets": [f"{label} bullet"],
        "summary": f"{label} summary",
        "topEvidence": [],
        "topConcerns": [],
        "evidenceQuestion": "Where did you study?",
    }


def _integrity(score, dimension):
    return {
        "label": liveness_score_to_label(score) if dimension == "liveness" else integrity_score_to_label(score),
        "reasonBullets": ["integrity bullet"],
        "score": score,
        "status": "unclear",
        "confidence": 0.8,
        "summary": f"{dimension} score {score}",
        "topEvidence": [],
        "topConcerns": [],
        "appliedRules": [],
    }


def claim_aggregate_report(verdict, routing, education="PASS", identity_score=5, liveness_score=5):
    return {
        "fraudSignalsFound": [],
        "evidencePerSignal": {},
        "candidateCorrectionsOfResume": [],
        "trackScores": {
            "education": _dim(education, 5),
            "employment": _dim("PASS", 5),
            "roleCredibility": _dim("PASS", 5),
            "communicationClarity": _dim("PASS", 5),
            "jobDescriptionScore": _dim("PASS", 5),
            "identity": _integrity(identity_score, "identity"),
            "liveness": _integrity(liveness_score, "liveness"),
        },
        "finalVerdict": verdict,
        "finalVerdictConfidence": 0.5,
        "finalVerdictReasonBullets": ["aggregator reason"],
        "routingDecision": routing,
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


CA = {"verdictSource": "claimAggregate"}


def _rules(res):
    return [a["rule"] for a in res["result"]["appliedRules"]]


class TestApplyCounterRulesClaimAggregate:
    def test_keeps_aggregator_verdict(self):
        res = apply_counter_rules(claim_aggregate_report("REAL", "proceedToNextStage", education="UNCERTAIN"), CA)
        assert res["report"]["finalVerdict"] == "REAL"
        assert res["report"]["routingDecision"] == "proceedToNextStage"
        assert len(res["result"]["appliedRules"]) == 0

    def test_routing_lock_step(self):
        res = apply_counter_rules(claim_aggregate_report("FAKE", "proceedToNextStage"), CA)
        assert res["report"]["routingDecision"] == "fraudOpsReview"

    def test_identity_escalation(self):
        res = apply_counter_rules(claim_aggregate_report("REAL", "proceedToNextStage", identity_score=1), CA)
        assert res["report"]["finalVerdict"] == "FAKE"
        assert res["report"]["routingDecision"] == "fraudOpsReview"
        assert COUNTER_RULE_IDS["identityConcern"] in _rules(res)
        assert "identity-consistency" in " ".join(res["report"]["finalVerdictReasonBullets"])
        assert res["report"]["finalVerdictReasonBullets"][-1] == (
            "Escalated on the deterministic identity-consistency score (1/5): identity score 1"
        )
        assert res["result"]["appliedRules"][0]["effect"] == "routing proceedToNextStage → fraudOpsReview"

    def test_identity_binary(self):
        res = apply_counter_rules(claim_aggregate_report("REAL", "proceedToNextStage", identity_score=2), CA)
        assert res["report"]["finalVerdict"] == "FAKE"

    def test_severe_liveness(self):
        res = apply_counter_rules(claim_aggregate_report("REAL", "proceedToNextStage", liveness_score=1), CA)
        assert res["report"]["finalVerdict"] == "FAKE"
        assert res["report"]["routingDecision"] == "fraudOpsReview"
        assert COUNTER_RULE_IDS["severeLiveness"] in _rules(res)

    def test_borderline_liveness(self):
        res = apply_counter_rules(claim_aggregate_report("REAL", "proceedToNextStage", liveness_score=2), CA)
        assert res["report"]["finalVerdict"] == "UNCERTAIN"
        assert res["report"]["routingDecision"] == "recruiterReview"
        assert COUNTER_RULE_IDS["borderlineLiveness"] in _rules(res)
        assert "borderline slow" in " ".join(res["report"]["finalVerdictReasonBullets"])

    def test_mild_liveness(self):
        res = apply_counter_rules(
            claim_aggregate_report("REAL", "proceedToNextStage", identity_score=3, liveness_score=3), CA
        )
        assert res["report"]["finalVerdict"] == "REAL"
        assert res["report"]["routingDecision"] == "proceedToNextStage"
        assert len(res["result"]["appliedRules"]) == 0

    def test_fake_lock(self):
        res = apply_counter_rules(claim_aggregate_report("FAKE", "fraudOpsReview", liveness_score=2), CA)
        assert res["report"]["finalVerdict"] == "FAKE"
        assert res["report"]["routingDecision"] == "fraudOpsReview"

    def test_uncertain_to_fake(self):
        res = apply_counter_rules(claim_aggregate_report("UNCERTAIN", "recruiterReview", liveness_score=1), CA)
        assert res["report"]["finalVerdict"] == "FAKE"

    def test_auto_pass(self):
        res = apply_counter_rules(claim_aggregate_report("REAL", "proceedToNextStage"), CA)
        assert res["report"]["routingDecision"] == "proceedToNextStage"
        assert res["report"]["finalVerdict"] == "REAL"
        assert len(res["result"]["appliedRules"]) == 0

    def test_never_de_escalates(self):
        res = apply_counter_rules(claim_aggregate_report("FAKE", "fraudOpsReview"), CA)
        assert res["report"]["finalVerdict"] == "FAKE"
        assert res["report"]["routingDecision"] == "fraudOpsReview"

    def test_defaults_to_labels(self):
        res = apply_counter_rules(claim_aggregate_report("REAL", "proceedToNextStage", education="UNCERTAIN"), {})
        assert res["report"]["finalVerdict"] == "UNCERTAIN"
        assert COUNTER_RULE_IDS["verdictRecomputedFromLabels"] in _rules(res)


# ── Track C: graded slow-response + §3.6 floor removal ─────────────────────


def liveness_signals(**over):
    f7 = over.get("slowResponseFraction7s", 0)
    f5 = over.get("slowResponseFraction5s", f7)
    f3 = over.get("slowResponseFraction", f5)
    return {
        "tabSwitchAndFullscreenExitCount": 0,
        "durationSeconds": 600,
        "latencyCv": 0.5,
        "networkUnstable": False,
        "numTurns": 10,
        "candidateTurnCount": 10,
        "multipleFacesInstances": 0,
        "virtualBackgroundInstances": 0,
        **over,
        "slowResponseFraction": f3,
        "slowResponseFraction5s": f5,
        "slowResponseFraction7s": f7,
    }


scorer = LivenessScorer()


def _lrules(out):
    return [r["rule"] for r in out["appliedRules"]]


class TestLivenessGraded:
    def test_severe(self):
        out = scorer.score(liveness_signals(slowResponseFraction7s=0.79))
        assert out["score"] == 1
        assert liveness_score_to_label(out["score"]) == "CONCERNING"
        assert "penalty.slowResponses.severe" in _lrules(out)

    def test_borderline(self):
        out = scorer.score(liveness_signals(slowResponseFraction5s=0.78, slowResponseFraction7s=0))
        assert out["score"] == 2
        assert liveness_score_to_label(out["score"]) == "UNCERTAIN"
        assert "penalty.slowResponses.borderline" in _lrules(out)

    def test_mild(self):
        out = scorer.score(liveness_signals(slowResponseFraction=0.96, slowResponseFraction5s=0.22))
        assert out["score"] == 3
        assert liveness_score_to_label(out["score"]) == "PASS"
        assert "penalty.slowResponses.mild" in _lrules(out)

    def test_most_severe_only(self):
        out = scorer.score(
            liveness_signals(slowResponseFraction=0.95, slowResponseFraction5s=0.9, slowResponseFraction7s=0.85)
        )
        assert out["score"] == 1
        rules = _lrules(out)
        assert "penalty.slowResponses.severe" in rules
        assert "penalty.slowResponses.borderline" not in rules
        assert "penalty.slowResponses.mild" not in rules

    def test_exactly_half(self):
        out = scorer.score(liveness_signals(slowResponseFraction=0.5))
        assert out["score"] == 5
        assert "penalty.slowResponses.mild" not in _lrules(out)

    def test_summary_severity(self):
        assert "severe slow-response" in scorer.score(liveness_signals(slowResponseFraction7s=0.8))["summary"]
        assert (
            "borderline slow-response"
            in scorer.score(liveness_signals(slowResponseFraction5s=0.8, slowResponseFraction7s=0))["summary"]
        )
        assert "normal cadence" in scorer.score(liveness_signals())["summary"]

    def test_no_telemetry(self):
        out = scorer.score(liveness_signals(numTurns=0, slowResponseFraction=0))
        assert "note.latencyTelemetryMissing" in _lrules(out)
        assert "no latency telemetry" in out["summary"]

    def test_exact_audit_strings(self):
        out = scorer.score(liveness_signals(slowResponseFraction7s=0.79))
        effects = {r["rule"]: r["effect"] for r in out["appliedRules"]}
        assert effects["penalty.slowResponses.severe"] == "79% turns > 7s (severe) → -4"
        assert effects["floor.removed"] == "1 concern signal → no floor (penalty 4.0 stands)"
        assert out["summary"] == (
            "Liveness 1/5 (severe slow-response, penalty 4.0) over 10 min, 10 turns; "
            "0 tab/fullscreen/external-screen events."
        )
        assert out["topConcerns"] == ["79% of turns took over 7 seconds to start answering (severe)"]
        assert out["topEvidence"] == ["10 candidate turns over 10 min", "Response cadence variable (CV 0.50)"]


class TestLivenessFloorRemoved:
    def test_audit(self):
        out = scorer.score(liveness_signals(slowResponseFraction=0.93))
        rules = _lrules(out)
        assert "floor.removed" in rules
        assert "floor.PRD3.6" not in rules
        assert "floor.lifted" not in rules

    def test_lone_cv_penalty(self):
        assert scorer.score(liveness_signals(latencyCv=0.01))["score"] == 2

    def test_clean(self):
        assert scorer.score(liveness_signals())["score"] == 5

    def test_clamps_at_1(self):
        out = scorer.score(
            liveness_signals(slowResponseFraction7s=0.9, latencyCv=0.01, tabSwitchAndFullscreenExitCount=3)
        )
        assert out["score"] == 1
        assert out["status"] == "highRisk"

    def test_single_tab_switch(self):
        assert scorer.score(liveness_signals(tabSwitchAndFullscreenExitCount=1))["score"] == 4

    def test_missing_proctoring(self):
        out = scorer.score(liveness_signals(tabSwitchAndFullscreenExitCount=None))
        assert out["score"] == 5
        assert out["confidence"] == pytest.approx(0.85 - 0.15)
        assert "confidence.proctoringMissing" in _lrules(out)
        assert out["summary"].endswith("null tab/fullscreen/external-screen events.")


class TestLivenessScoreToLabel:
    @pytest.mark.parametrize(
        "score,expected", [(1, "CONCERNING"), (2, "UNCERTAIN"), (3, "PASS"), (4, "PASS"), (5, "PASS")]
    )
    def test_maps(self, score, expected):
        assert liveness_score_to_label(score) == expected

    def test_identity_binary(self):
        assert integrity_score_to_label(2) == "CONCERNING"
        assert integrity_score_to_label(3) == "PASS"
