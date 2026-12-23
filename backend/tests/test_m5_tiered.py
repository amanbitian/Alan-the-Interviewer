"""Port of test/server/unit/services/alan/M5Tiered.test.ts — the parts that
cover M5TieredRules, LocationSignals, M5LightweightScorer, LivenessScorer's
`livenessTriggerReason` and CounterRules. (The `M5ClaimScorerOutputSchema`
describes exercise the types/claim_score port and live with that module's
tests.)

Upstream M5 v4 (SC-6.0) retired the v6.x summariser: the
`buildTieredSummaryPayload`, `M5SummaryOutputSchema` and
`summariserRiskFlagRows` describes are gone from the TS suite along with
M5SummaryWriter.ts, and `livenessTriggerReason` moved to LivenessScorer."""
from __future__ import annotations

import pytest

from buddy.services.buddy.brain.counter_rules import COUNTER_RULE_IDS, apply_counter_rules
from buddy.services.buddy.brain.json_repair import snake_to_camel_deep
from buddy.services.buddy.brain.m5_lightweight_scorer import (
    M5LightweightOutputSchema,
    build_lightweight_user_message,
)
from buddy.services.buddy.brain.scoring.liveness_scorer import (
    LIVENESS_TRIGGER_SLOW_PCT,
    liveness_trigger_reason,
)
from buddy.services.buddy.brain.scoring.location_signals import (
    TURN_SEP,
    build_behavioral_signals,
    build_closing_turns,
    build_opening_turns,
    build_tiered_location_signals,
    country_from_ip_location,
    normalize_country,
    parse_phone_country_code,
    phone_country_from_profile,
    resume_country_from_profile,
    strict_country_code,
)
from buddy.services.buddy.brain.scoring.m5_aggregator import is_mapped_stage
from buddy.services.buddy.brain.scoring.m5_tiered_rules import (
    ABANDON_RE,
    CLARITY_UNCLEAR_COUNT,
    IDENTITY_LOCK_SCORE,
    INCOMPLETE_TURN_COUNT,
    LIVENESS_LOCK_SCORE,
    LIVENESS_SOFT_LOCK_SCORE,
    SESSION_ASSIST_FAKE_COUNT,
    TIERED_EXCLUDED_STAGES,
    VERDICT_SEVERITY,
    aggregate,
    combine_tiers,
    derive_comm_clarity,
    derive_location_block,
    derive_session_assist_block,
    derive_tiered_dimension_from_claims,
    derive_tiered_dimensions,
    dimension_for_stage_tiered,
    is_explicit_abandonment,
    max_severity,
    pre_llm_aggregate,
)
from buddy.services.buddy.brain.types.score import (
    CONVERSATION_DIMENSIONS,
    FRAUD_SIGNALS,
    ROUTING_RANK,
    ROUTING_TO_VERDICT,
    VERDICT_TO_ROUTING,
    integrity_score_to_label,
    liveness_score_to_label,
)


def lw_parse(value):
    return M5LightweightOutputSchema.model_validate(value).model_dump(mode="json")


# ── fixtures ────────────────────────────────────────────────────────────────


def claim(stage_id, status, fraud="NONE", clarity="CLEAR", **over):
    return {
        "stageId": stage_id,
        "targetClaim": f"{stage_id} claim",
        "claimImportance": "medium",
        "status": status,
        "evidenceSummary": f"{status} on {stage_id}",
        "reasonBullets": [f"{stage_id} bullet"],
        "fraudPattern": fraud,
        "clarityStatus": clarity,
        "clarityReason": "",
        **over,
    }


def facts(**over):
    return {
        "sessionId": "s",
        "claimAssessments": [],
        "communicationClarity": {"assessment": "CLEAR", "reasonBullets": []},
        "jobFit": {"rating": "NOT_ASSESSED", "summary": "", "strengths": [], "gaps": [], "notTested": []},
        "interviewCompletion": {"status": "completed", "reasoning": ""},
        "sessionAssistAssessment": {
            "assessment": "no_signal",
            "patternOccurrences": 0,
            "evidenceStages": [],
            "reasoning": "",
        },
        "locationAssessment": {
            "locationMismatch": False,
            "canonicalSignals": {
                "resume": None,
                "phone": None,
                "linkedin": None,
                "device": None,
                "browserTzCountry": None,
                "candidateStated": None,
            },
            "reasoning": "",
        },
        **over,
    }


DEPTHS = {
    "employment0": 4,
    "employment1": 2,
    "employment2": 2,
    "education": 1,
    "jobSpecificFit": 2,
    "chronology": 2,
}

CLEAN = {
    "suspiciousActivity": False,
    "tabSwitchCount": 0,
    "fullscreenExitCount": 0,
    "externalScreenCount": 0,
}


def run(f, **over):
    return aggregate(
        {
            "facts": f,
            "depthByStage": DEPTHS,
            "identityScore": 5,
            "livenessScore": 5,
            "behavioral": CLEAN,
            "locationSignals": None,
            **over,
        }
    )


def pre(**over):
    return pre_llm_aggregate(
        {"identityScore": 5, "livenessScore": 5, "candidateTurnCount": 20, "behavioral": CLEAN, **over}
    )


# ── Tier 1 ──────────────────────────────────────────────────────────────────


class TestPreLlmAggregate:
    def test_d1_short_interview_is_incomplete_first(self):
        out = pre(identityScore=1, candidateTurnCount=4)
        assert out["verdict"] == "INCOMPLETE"
        assert out["rule"] == "D1"
        assert "turn_count=4" in out["trigger"]
        assert INCOMPLETE_TURN_COUNT == 6

    def test_d1_fires_at_6_not_7(self):
        assert pre(candidateTurnCount=6)["verdict"] == "INCOMPLETE"
        assert pre(candidateTurnCount=7) is None

    def test_d1_skipped_when_unknown(self):
        assert pre(candidateTurnCount=None) is None

    @pytest.mark.parametrize("score,verdict,rule", [(2, "FAKE", "D2"), (1, "FAKE", "D2"), (3, None, None)])
    def test_d2(self, score, verdict, rule):
        out = pre(identityScore=score)
        assert (out or {}).get("verdict") == verdict
        assert (out or {}).get("rule") == rule
        assert IDENTITY_LOCK_SCORE == 2

    @pytest.mark.parametrize("score,verdict,rule", [(1, "FAKE", "D3"), (2, "UNCERTAIN", "D4"), (3, None, None)])
    def test_d3_d4(self, score, verdict, rule):
        out = pre(livenessScore=score)
        assert (out or {}).get("verdict") == verdict
        assert (out or {}).get("rule") == rule
        assert LIVENESS_LOCK_SCORE == 1
        assert LIVENESS_SOFT_LOCK_SCORE == 2

    def test_d5_browser_event(self):
        out = pre(behavioral=build_behavioral_signals({"tabSwitchCount": 2}))
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "D5"
        assert out["trigger"] == "browser_activity (tab=2 fs=0 ext=0)"

    def test_clean_session(self):
        assert pre(candidateTurnCount=24) is None

    def test_float_scores_render_like_js(self):
        # `${2.0}` is "2" in JS.
        assert pre(identityScore=2.0)["trigger"] == "identity_lock (identity=2, threshold ≤2)"


# ── Tier 3 rule table ──────────────────────────────────────────────────────


class TestAggregate:
    def test_d2(self):
        out = run(facts(), identityScore=2)
        assert out["verdict"] == "FAKE"
        assert out["rule"] == "D2"
        assert "identity_lock" in out["trigger"]

    def test_d3(self):
        out = run(facts(), livenessScore=1)
        assert out["verdict"] == "FAKE"
        assert "liveness_lock" in out["trigger"]

    def test_d4(self):
        out = run(facts(), livenessScore=2)
        assert out["verdict"] == "UNCERTAIN"
        assert "liveness_soft_lock" in out["trigger"]

    def test_d5(self):
        out = run(facts(), behavioral=build_behavioral_signals({"tabSwitchCount": 2}))
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "D5"

    def test_hl1(self):
        out = run(facts(claimAssessments=[claim("employment0", "CONCERNING"), claim("employment1", "CONCERNING")]))
        assert out["verdict"] == "FAKE"
        assert out["rule"] == "HL1"
        assert "2 non-abuse CONCERNING" in out["trigger"]
        assert out["trigger"].endswith("— employment0, employment1")
        assert out["nonAbuseConcerningCount"] == 2

    def test_hl2(self):
        out = run(facts(claimAssessments=[claim("employment0", "CONCERNING")]))
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "HL2"
        assert "1 non-abuse CONCERNING" in out["trigger"]

    def test_hl3_abuse_caps(self):
        out = run(
            facts(
                claimAssessments=[
                    claim("employment0", "CONCERNING", fraud="ABUSIVE_LANGUAGE"),
                    claim("employment1", "CONCERNING", fraud="ABUSIVE_LANGUAGE"),
                ]
            )
        )
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "HL3"
        assert out["abuseConcerningCount"] == 2
        assert out["nonAbuseConcerningCount"] == 0

    def test_hl4(self):
        out = run(
            facts(
                sessionAssistAssessment={
                    "assessment": "likely",
                    "patternOccurrences": 3,
                    "evidenceStages": ["employment0"],
                    "reasoning": "",
                }
            )
        )
        assert out["verdict"] == "FAKE"
        assert out["rule"] == "HL4"
        assert "session_assist" in out["trigger"]
        assert SESSION_ASSIST_FAKE_COUNT == 3

    def test_hl4_beats_hl2(self):
        out = run(
            facts(
                claimAssessments=[claim("employment0", "CONCERNING")],
                sessionAssistAssessment={
                    "assessment": "likely",
                    "patternOccurrences": 3,
                    "evidenceStages": [],
                    "reasoning": "",
                },
            )
        )
        assert out["verdict"] == "FAKE"
        assert out["rule"] == "HL4"

    def test_hl4_beats_hl5(self):
        out = run(
            facts(
                claimAssessments=[claim("employment5", "CONCERNING", fraud="WRONG_CLAIM")],
                sessionAssistAssessment={
                    "assessment": "likely",
                    "patternOccurrences": 4,
                    "evidenceStages": [],
                    "reasoning": "",
                },
            ),
            depthByStage={},
        )
        assert out["verdict"] == "FAKE"
        assert out["rule"] == "HL4"

    def test_session_assist_count_coercion(self):
        # Number("3.9") → 3.9 → trunc 3; garbage → 0.
        sa = {"assessment": "no_signal", "evidenceStages": [], "reasoning": ""}
        assert run(facts(sessionAssistAssessment={**sa, "patternOccurrences": "3.9"}))["sessionAssistCount"] == 3
        assert run(facts(sessionAssistAssessment={**sa, "patternOccurrences": "x"}))["sessionAssistCount"] == 0
        assert run(facts(sessionAssistAssessment={**sa, "patternOccurrences": -2}))["sessionAssistCount"] == 0

    def test_hl5_low_importance_wrong_claim(self):
        out = run(
            facts(claimAssessments=[claim("employment5", "CONCERNING", fraud="WRONG_CLAIM")]),
            depthByStage={"employment5": 0},
        )
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "HL5"
        assert "WRONG_CLAIM" in out["trigger"]
        assert out["nonAbuseConcerningCount"] == 0
        assert out["discountedConcerns"] == [{"stageId": "employment5", "reason": "lowImportance"}]

    def test_hl5_employment0(self):
        out = run(
            facts(claimAssessments=[claim("employment0", "CONCERNING", fraud="NO_KNOWLEDGE")]),
            depthByStage={"employment0": 0},
        )
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "HL5"
        assert "employment0" in out["trigger"]

    @pytest.mark.parametrize("stage_id", ["jobSpecificFit", "behavioralPlausibility"])
    def test_excluded_stage_never_reaches_verdict(self, stage_id):
        out = run(
            facts(
                claimAssessments=[
                    claim(stage_id, "CONCERNING", fraud="WRONG_CLAIM"),
                    claim(stage_id, "CONCERNING", fraud="IMPERSONATION"),
                ]
            ),
            depthByStage={stage_id: 4},
        )
        assert out["verdict"] == "REAL"
        assert out["nonAbuseConcerningCount"] == 0
        assert out["discountedConcerns"][0] == {"stageId": stage_id, "reason": "informationalStage"}
        assert stage_id in TIERED_EXCLUDED_STAGES

    def test_ll1(self):
        out = run(
            facts(
                locationAssessment={
                    "locationMismatch": True,
                    "canonicalSignals": {
                        "resume": "PK",
                        "phone": "PK",
                        "linkedin": None,
                        "device": "DE",
                        "browserTzCountry": "PK",
                        "candidateStated": None,
                    },
                    "reasoning": "device disagrees",
                }
            ),
            locationSignals={
                "resume_country": "PK",
                "phone_country": "PK",
                "linkedin_country": None,
                "device_country": "DE",
                "browser_timezone": "Asia/Karachi",
            },
        )
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "LL1"
        assert "primary_location_mismatch" in out["trigger"]
        assert "device=DE" in out["trigger"]
        assert out["locationMismatch"] is True
        assert out["trigger"] == "primary_location_mismatch: resume=PK phone=PK device=DE tz=Asia/Karachi"

    def test_ll1_null_signals_render_null(self):
        out = run(facts(locationAssessment={"locationMismatch": True, "canonicalSignals": None, "reasoning": ""}))
        assert out["trigger"] == "primary_location_mismatch: resume=null phone=null device=null tz=null"

    def test_ll1_never_escalates_past_uncertain(self):
        out = run(
            facts(
                claimAssessments=[claim("employment0", "CONCERNING"), claim("employment1", "CONCERNING")],
                locationAssessment={
                    "locationMismatch": True,
                    "canonicalSignals": {
                        "resume": "PK",
                        "phone": None,
                        "linkedin": None,
                        "device": "DE",
                        "browserTzCountry": None,
                        "candidateStated": None,
                    },
                    "reasoning": "",
                },
            )
        )
        assert out["verdict"] == "FAKE"
        assert out["rule"] == "HL1"

    def test_ll2_strict_three(self):
        out = run(
            facts(
                claimAssessments=[
                    claim("employment0", "SUPPORTED", clarity="CONCERNING"),
                    claim("employment1", "SUPPORTED", clarity="CONCERNING"),
                    claim("employment2", "SUPPORTED", clarity="CONCERNING"),
                ]
            )
        )
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "LL2"
        assert out["commClarity"]["assessment"] == "UNCLEAR"
        assert "comm_clarity_unclear" in out["trigger"]
        assert CLARITY_UNCLEAR_COUNT == 3

    def test_ll2_strict_mixed(self):
        out = run(
            facts(
                claimAssessments=[
                    claim("employment0", "SUPPORTED", clarity="CONCERNING"),
                    claim("employment1", "SUPPORTED", clarity="CONCERNING"),
                ]
            )
        )
        assert out["verdict"] == "REAL"
        assert out["commClarity"]["assessment"] == "MIXED"
        assert out["commClarity"]["concerningCount"] == 2

    def test_clarity_clear(self):
        out = run(facts(claimAssessments=[claim("employment0", "SUPPORTED")]))
        assert out["verdict"] == "REAL"
        assert out["commClarity"]["assessment"] == "CLEAR"
        assert "STRICT" in out["commClarity"]["derivation"]
        assert derive_comm_clarity(None)["derivation"] == "per-claim CONCERNING count=0 → CLEAR (STRICT 0/1-2/3+)"

    def test_abd(self):
        out = run(
            facts(
                interviewCompletion={
                    "status": "abandoned_by_candidate",
                    "reasoning": 'Candidate explicitly said "please this has to end now" and refused further questions.',
                }
            )
        )
        assert out["verdict"] == "UNCERTAIN"
        assert out["rule"] == "ABD"
        assert out["explicitAbandonment"] is True

    def test_abd_trigger_truncated_to_120(self):
        reasoning = "Candidate refused to continue. " + "x" * 300
        out = run(facts(interviewCompletion={"status": "completed", "reasoning": reasoning}))
        assert out["trigger"] == "candidate_abandonment: " + reasoning[:120]

    def test_abd_keys_off_reasoning(self):
        out = run(
            facts(
                interviewCompletion={
                    "status": "abandoned_by_candidate",
                    "reasoning": "Transcript ends without a wrap-up turn.",
                }
            )
        )
        assert out["verdict"] == "REAL"
        assert out["explicitAbandonment"] is False

    def test_partially_supported_never_counts(self):
        out = run(
            facts(
                claimAssessments=[
                    claim("employment0", "PARTIALLY_SUPPORTED"),
                    claim("employment1", "PARTIALLY_SUPPORTED"),
                    claim("chronology", "PARTIALLY_SUPPORTED"),
                ]
            )
        )
        assert out["verdict"] == "REAL"
        assert out["rule"] is None

    def test_duplicate_stage_counts_once(self):
        out = run(facts(claimAssessments=[claim("employment0", "CONCERNING"), claim("employment0", "CONCERNING")]))
        assert out["verdict"] == "UNCERTAIN"
        assert out["nonAbuseConcerningCount"] == 1

    def test_job_specific_fit_never_counts(self):
        out = run(
            facts(claimAssessments=[claim("employment0", "PARTIALLY_SUPPORTED"), claim("jobSpecificFit", "CONCERNING")])
        )
        assert out["verdict"] == "REAL"

    def test_default_real(self):
        out = run(facts(claimAssessments=[claim("employment0", "SUPPORTED")]))
        assert out["verdict"] == "REAL"
        assert "no CONCERNING on HIGH/MED" in out["trigger"]


class TestAbandonRe:
    @pytest.mark.parametrize(
        "text",
        [
            "Candidate explicitly stated they did not want to continue.",
            "The candidate clearly indicated the interview should stop.",
            "Hostile refusal to answer any further questions.",
            "Candidate refused to continue after the second question.",
            "Please, this has to end.",
            "candidate explicitly indicated he did not want to proceed",
        ],
    )
    def test_matches(self, text):
        assert ABANDON_RE.search(text) is not None
        assert is_explicit_abandonment({"reasoning": text}) is True

    @pytest.mark.parametrize(
        "text",
        [
            "Transcript does not show a wrap-up turn; treated as completed.",
            "Candidate asked for a minute to think.",
            "",
        ],
    )
    def test_does_not_match(self, text):
        assert is_explicit_abandonment({"reasoning": text}) is False

    def test_none(self):
        assert is_explicit_abandonment(None) is False


# ── Cross-tier combination ─────────────────────────────────────────────────


def tier(t, verdict, trigger=None):
    return {
        "tier": t,
        "verdict": verdict,
        "trigger": trigger if trigger is not None else f"{t} says {verdict}",
        "rule": None,
        "latencyMs": 0,
    }


class TestMaxSeverityCombineTiers:
    def test_fake_wins(self):
        assert max_severity(["CLEAN", "FAKE", "UNCERTAIN"]) == "FAKE"

    def test_incomplete_wins_over_fake(self):
        assert max_severity(["FAKE", "INCOMPLETE"]) == "INCOMPLETE"
        assert VERDICT_SEVERITY["INCOMPLETE"] > VERDICT_SEVERITY["FAKE"]

    def test_error_never_wins(self):
        assert max_severity(["ERROR", "REAL"]) == "REAL"
        assert max_severity(["ERROR"]) == "REAL"
        assert max_severity(["ERROR", "CLEAN"]) == "REAL"
        assert max_severity(["ERROR", "UNCERTAIN"]) == "UNCERTAIN"

    def test_clean_alone_is_real(self):
        assert max_severity(["CLEAN", "CLEAN"]) == "REAL"
        assert max_severity([]) == "REAL"

    def test_case_and_interview_suffix(self):
        assert max_severity(["incomplete_interview", "fake"]) == "INCOMPLETE"
        assert max_severity([None, "uncertain"]) == "UNCERTAIN"

    def test_names_first_tier(self):
        out = combine_tiers([tier("tier1", "CLEAN"), tier("tier2", "UNCERTAIN"), tier("tier3", "REAL")])
        assert out["finalVerdict"] == "UNCERTAIN"
        assert out["finalTier"] == "tier2"
        assert out["routingDecision"] == "recruiterReview"
        assert out["finalTrigger"] == (
            "[tier1:CLEAN] tier1 says CLEAN | [tier2:UNCERTAIN] tier2 says UNCERTAIN | [tier3:REAL] tier3 says REAL"
        )

    def test_real_attributed_to_clean_tier1(self):
        out = combine_tiers([tier("tier1", "CLEAN"), tier("tier2", "CLEAN"), tier("tier3", "REAL")])
        assert out["finalVerdict"] == "REAL"
        assert out["finalTier"] == "tier1"
        assert out["routingDecision"] == "proceedToNextStage"

    def test_tier1_incomplete_beats_tier3_fake(self):
        out = combine_tiers([tier("tier1", "INCOMPLETE"), tier("tier2", "ERROR"), tier("tier3", "FAKE")])
        assert out["finalVerdict"] == "INCOMPLETE"
        assert out["finalTier"] == "tier1"
        assert out["routingDecision"] == "followupInterview"

    def test_tier2_incomplete_beats_tier3_real(self):
        out = combine_tiers(
            [
                tier("tier1", "CLEAN"),
                tier("tier2", "INCOMPLETE", "Buddy was mid-probe when the transcript ended"),
                tier("tier3", "REAL"),
            ]
        )
        assert out["finalVerdict"] == "INCOMPLETE"
        assert out["finalTier"] == "tier2"
        assert out["routingDecision"] == "followupInterview"

    def test_tier2_fake_vetoes_real(self):
        out = combine_tiers([tier("tier1", "CLEAN"), tier("tier2", "FAKE"), tier("tier3", "REAL")])
        assert out["finalVerdict"] == "FAKE"
        assert out["finalTier"] == "tier2"


# ── Signal blocks ──────────────────────────────────────────────────────────


def sig(**over):
    return {
        "resume": None,
        "phone": None,
        "linkedin": None,
        "device": None,
        "browserTzCountry": None,
        "candidateStated": None,
        **over,
    }


class TestSignalBlocks:
    @pytest.mark.parametrize(
        "problem,candidate,device,label",
        [(None, "IN", "IN", "MATCH"), (None, "IN", None, "PARTIAL"),
         ("PROBLEM_2", "BLANK", "IN", "PARTIAL"), ("PROBLEM_1", "US", "US", "MISMATCH")],
    )
    def test_location_v2_controls_legacy_status(self, problem, candidate, device, label):
        legacy = {"locationMismatch": False, "canonicalSignals": sig(resume="IN")}
        location = {"problem": problem, "candidateSaidCountry": candidate, "deviceCountry": device}
        assert derive_location_block(legacy, location_v2=location)["label"] == label

    def test_mismatch(self):
        assert derive_location_block({"locationMismatch": True, "canonicalSignals": sig(resume="PK", device="DE")}) == {
            "label": "MISMATCH",
            "status": "inconsistent",
            "score": 2,
        }

    def test_match(self):
        assert derive_location_block({"locationMismatch": False, "canonicalSignals": sig(device="IN")}) == {
            "label": "MATCH",
            "status": "verified",
            "score": 5,
        }

    def test_partial(self):
        assert derive_location_block({"locationMismatch": False, "canonicalSignals": sig()}) == {
            "label": "PARTIAL",
            "status": "unclear",
            "score": 3,
        }
        assert derive_location_block({"locationMismatch": False, "canonicalSignals": sig(device="")})["label"] == "PARTIAL"

    @pytest.mark.parametrize(
        "assessment,po,label,status,score",
        [
            ("likely", 3, "LIKELY", "inconsistent", 2),
            ("no_signal", 3, "LIKELY", "inconsistent", 2),
            ("possible", 2, "POSSIBLE", "unclear", 3),
            ("no_signal", 1, "POSSIBLE", "unclear", 3),
            ("no_signal", 0, "NO_SIGNAL", "verified", 5),
        ],
    )
    def test_session_assist(self, assessment, po, label, status, score):
        assert derive_session_assist_block({"assessment": assessment, "patternOccurrences": po}) == {
            "label": label,
            "status": status,
            "score": score,
        }


# ── Dimension rollup ───────────────────────────────────────────────────────


class TestDimensionForStageTiered:
    @pytest.mark.parametrize(
        "stage_id,dim",
        [
            ("education", "education"),
            ("education1", "education"),
            ("employment0", "employment"),
            ("employmentSkim2", "employment"),
            ("chronology", "employment"),
            ("consistencyStressTest", "roleCredibility"),
            ("projectFocus", "roleCredibility"),
            ("roleCredibility", "roleCredibility"),
            ("behavioralPlausibility", "roleCredibility"),
            ("jobSpecificFit", "jobDescriptionScore"),
        ],
    )
    def test_maps(self, stage_id, dim):
        assert dimension_for_stage_tiered(stage_id) == dim
        assert is_mapped_stage(stage_id) is True

    @pytest.mark.parametrize("stage_id", ["opening", "identity", "closing", "", "candidateAddendum"])
    def test_no_card(self, stage_id):
        assert dimension_for_stage_tiered(stage_id) is None

    def test_unknown(self):
        assert dimension_for_stage_tiered("somethingNew") == "roleCredibility"
        assert is_mapped_stage("somethingNew") is False


class TestDeriveTieredDimensionFromClaims:
    def test_all_supported(self):
        assert derive_tiered_dimension_from_claims([claim("a", "SUPPORTED")]) == {
            "label": "PASS",
            "score": 5,
            "status": "verified",
        }

    def test_one_partial(self):
        assert derive_tiered_dimension_from_claims([claim("a", "SUPPORTED"), claim("b", "PARTIALLY_SUPPORTED")]) == {
            "label": "PASS",
            "score": 4,
            "status": "likelyTrue",
        }

    def test_more_partial(self):
        assert derive_tiered_dimension_from_claims([claim("a", "PARTIALLY_SUPPORTED")]) == {
            "label": "UNCERTAIN",
            "score": 3,
            "status": "unclear",
        }

    def test_concerning(self):
        assert derive_tiered_dimension_from_claims([claim("a", "CONCERNING"), claim("b", "SUPPORTED")])["score"] == 3
        assert derive_tiered_dimension_from_claims([claim("a", "CONCERNING"), claim("b", "CONCERNING")]) == {
            "label": "CONCERNING",
            "score": 2,
            "status": "inconsistent",
        }

    def test_unprobed(self):
        assert derive_tiered_dimension_from_claims([]) == {"label": "UNCERTAIN", "score": 3, "status": "unclear"}


class TestDeriveTieredDimensions:
    def test_oct20_group_table(self):
        out = derive_tiered_dimensions(
            [
                claim("education", "SUPPORTED"),
                claim("employment0", "SUPPORTED"),
                claim("chronology", "CONCERNING"),
                claim("consistencyStressTest", "CONCERNING"),
                claim("projectFocus", "SUPPORTED"),
                claim("behavioralPlausibility", "CONCERNING"),
                claim("jobSpecificFit", "PARTIALLY_SUPPORTED"),
            ],
            "MIXED",
        )
        assert sorted(out["verdicts"].keys()) == sorted(CONVERSATION_DIMENSIONS)
        assert [c["stageId"] for c in out["claimsByDimension"]["employment"]] == ["employment0", "chronology"]
        assert [c["stageId"] for c in out["claimsByDimension"]["roleCredibility"]] == [
            "consistencyStressTest",
            "projectFocus",
            "behavioralPlausibility",
        ]
        assert out["verdicts"]["employment"] == {"label": "UNCERTAIN", "score": 3, "status": "unclear"}
        assert out["verdicts"]["roleCredibility"] == {"label": "CONCERNING", "score": 2, "status": "inconsistent"}
        assert out["verdicts"]["education"]["score"] == 5
        assert out["verdicts"]["jobDescriptionScore"]["score"] == 3
        assert out["verdicts"]["communicationClarity"] == {"label": "UNCERTAIN", "score": 3, "status": "unclear"}
        assert out["unmappedStageIds"] == []

    @pytest.mark.parametrize("clarity,label,score", [("CLEAR", "PASS", 5), ("MIXED", "UNCERTAIN", 3), ("UNCLEAR", "CONCERNING", 2)])
    def test_clarity(self, clarity, label, score):
        v = derive_tiered_dimensions([], clarity)["verdicts"]["communicationClarity"]
        assert v["label"] == label
        assert v["score"] == score


# ── Location / opening-turn helpers ─────────────────────────────────────────


class TestLocationSignals:
    def test_normalize_country(self):
        assert normalize_country("India") == "IN"
        assert normalize_country("united kingdom") == "GB"
        assert normalize_country("USA") == "US"
        assert normalize_country("IN") == "IN"
        assert normalize_country("in") == "IN"
        assert normalize_country("840") == "US"
        assert normalize_country("356") == "IN"
        assert normalize_country("") is None
        assert normalize_country(None) is None
        assert normalize_country("   ") is None
        assert normalize_country("Deutschland") == "DEUTSCHLAND"
        assert normalize_country(False) is None
        assert normalize_country(840) == "US"  # String(840)

    def test_strict_country_code(self):
        assert strict_country_code("Karnataka") is None
        assert strict_country_code("Texas") == "US"
        assert strict_country_code("pakistan") == "PK"
        assert strict_country_code("ng") == "NG"

    def test_country_from_ip_location(self):
        assert country_from_ip_location("Austin, TX, US") == "US"
        assert country_from_ip_location("Bangalore, KA, IN") == "IN"
        assert country_from_ip_location("Lahore, Pakistan") == "PK"
        assert country_from_ip_location("NG") == "NG"
        assert country_from_ip_location("") is None
        assert country_from_ip_location(None) is None

    def test_parse_phone_country_code(self):
        assert parse_phone_country_code("+919876543210") == "IN"
        assert parse_phone_country_code("+1-555-123-4567") == "US"
        assert parse_phone_country_code("+12461234567") == "BB"
        assert parse_phone_country_code("919876543210") == "IN"
        assert parse_phone_country_code("0092 300 1234567") == "PK"
        assert parse_phone_country_code("") is None
        assert parse_phone_country_code(None) is None

    def test_build_opening_turns(self):
        assert (
            build_opening_turns(["Hi there.", "Yes, I'm from Bangalore.", "Software engineer, 5 years."])
            == f"Hi there.{TURN_SEP}Yes, I'm from Bangalore.{TURN_SEP}Software engineer, 5 years."
        )
        assert build_opening_turns(["one", "two", "three", "four", "five", "six", "seven"], 3) == (
            "one <|turn|> two <|turn|> three"
        )
        assert build_opening_turns(["  hi  ", "bye"]) == "hi <|turn|> bye"
        assert build_opening_turns(["", None, "x"]) == "x"
        assert build_opening_turns([]) == ""
        assert TURN_SEP == " <|turn|> "

    def test_build_closing_turns(self):
        assert build_closing_turns(["q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8"], 3) == "q6 <|turn|> q7 <|turn|> q8"
        assert build_closing_turns(["q1", "q2"]) == "q1 <|turn|> q2"
        assert build_closing_turns([]) == ""
        assert build_closing_turns([" a ", "", None, "b"]) == "a <|turn|> b"

    def test_build_behavioral_signals(self):
        assert (
            build_behavioral_signals(
                {"tabSwitchCount": 0, "fullscreenExitCount": 0, "externalScreenCount": 0}
            )["suspiciousActivity"]
            is False
        )
        sus = build_behavioral_signals({"tabSwitchCount": 2})
        assert sus["suspiciousActivity"] is True
        assert sus["tabSwitchCount"] == 2
        assert build_behavioral_signals({})["suspiciousActivity"] is False
        assert build_behavioral_signals({"externalScreenCount": None})["externalScreenCount"] == 0
        assert build_behavioral_signals({"tabSwitchCount": 2.7})["tabSwitchCount"] == 2
        assert build_behavioral_signals({"tabSwitchCount": "3"})["tabSwitchCount"] == 3

    def test_phone_country_from_profile(self):
        assert phone_country_from_profile({"phone_country_code": "IN"}) == "IN"
        assert phone_country_from_profile({"phone_country_code": "+91"}) == "IN"
        assert phone_country_from_profile({"phone_country_code": "92"}) == "PK"
        assert phone_country_from_profile({"phone_country_code": None, "personal_numbers": ["+92300xxxxxxx"]}) == "PK"
        assert phone_country_from_profile({"personal_numbers": [{"number": "+1 555 123 4567"}]}) == "US"
        assert phone_country_from_profile({"personal_numbers": []}) is None
        assert phone_country_from_profile({"phone_country_code": "xyz"}) is None
        assert phone_country_from_profile(None) is None

    def test_resume_country_from_profile(self):
        assert resume_country_from_profile({"country": "gb", "country_full_name": "United Kingdom"}, None) == "GB"
        assert resume_country_from_profile({"country_full_name": "India"}, "Bangalore, Karnataka, India") == "IN"
        assert resume_country_from_profile(None, "Bangalore, Karnataka, India") == "IN"
        assert resume_country_from_profile(None, "Bangalore, Karnataka") is None
        assert resume_country_from_profile(None, "Austin, Texas") == "US"
        assert resume_country_from_profile({}, None) is None

    def test_build_tiered_location_signals(self):
        assert build_tiered_location_signals(
            {
                "parsedResume": {
                    "country": "IN",
                    "country_full_name": "India",
                    "phone_country_code": "+91",
                    "personal_numbers": ["+91 98765 43210"],
                },
                "resumeCurrentLocation": None,
                "consentIpLocation": "Bangalore, KA, IN",
                "browserTimezone": "Asia/Kolkata",
                "linkedinCountryRaw": "India",
            }
        ) == {
            "resume_country": "IN",
            "phone_country": "IN",
            "linkedin_country": "IN",
            "device_country": "IN",
            "browser_timezone": "Asia/Kolkata",
        }
        assert build_tiered_location_signals(
            {"parsedResume": None, "resumeCurrentLocation": None, "consentIpLocation": None, "browserTimezone": ""}
        ) == {
            "resume_country": None,
            "phone_country": None,
            "linkedin_country": None,
            "device_country": None,
            "browser_timezone": None,
        }


# ── Tier 2 schema + message ────────────────────────────────────────────────


class TestM5LightweightOutputSchema:
    def test_documented_answer(self):
        data = lw_parse(
            snake_to_camel_deep(
                {
                    "verdict": "uncertain",
                    "location_mismatch": True,
                    "candidate_stated_location": "in",
                    "explicit_abandonment": False,
                    "reasoning": "device IP (DE) disagrees with resume and phone (PK)",
                }
            )
        )
        assert data["verdict"] == "UNCERTAIN"
        assert data["locationMismatch"] is True
        assert data["candidateStatedLocation"] == "IN"
        assert data["explicitAbandonment"] is False

    def test_missing_or_unknown_verdict(self):
        assert lw_parse({})["verdict"] == "UNCERTAIN"
        assert lw_parse({"verdict": "REAL"})["verdict"] == "UNCERTAIN"
        assert lw_parse({"verdict": "clean"})["verdict"] == "CLEAN"
        assert lw_parse({"verdict": "incomplete"})["verdict"] == "INCOMPLETE"
        assert lw_parse({"verdict": None})["verdict"] == "UNCERTAIN"

    def test_completion_check(self):
        parsed = lw_parse(
            snake_to_camel_deep(
                {
                    "verdict": "INCOMPLETE",
                    "interview_completion": "Cut Off",
                    "reasoning": "Buddy was mid-probe on the current role.",
                }
            )
        )
        assert parsed["interviewCompletion"] == "cut_off"
        assert lw_parse({})["interviewCompletion"] is None
        assert lw_parse({"interview_completion": "unknown"})["interviewCompletion"] is None

    def test_coercions(self):
        out = lw_parse({"locationMismatch": "yes", "explicitAbandonment": 0, "candidateStatedLocation": "IND", "reasoning": 5})
        assert out["locationMismatch"] is True
        assert out["explicitAbandonment"] is False
        assert out["candidateStatedLocation"] is None
        assert out["reasoning"] == ""

    def test_non_object_rejected(self):
        with pytest.raises(Exception):
            M5LightweightOutputSchema.model_validate("nope")

    def test_user_message_format(self):
        msg = build_lightweight_user_message(
            {
                "locationSignals": {
                    "resume_country": "IN",
                    "phone_country": None,
                    "linkedin_country": None,
                    "device_country": "IN",
                    "browser_timezone": "Asia/Kolkata",
                },
                "openingTurns": "Hi. <|turn|> Bangalore.",
                "closingTurns": "Last question. <|turn|> Thanks for your time today.",
                "candidateTurnCount": 18,
            }
        )
        assert msg == (
            'locationSignals: {"resume_country":"IN","phone_country":null,"linkedin_country":null,'
            '"device_country":"IN","browser_timezone":"Asia/Kolkata"}\n\n'
            "candidateTurnCount: 18\n\n"
            "openingTurns:\nHi. <|turn|> Bangalore.\n\n"
            "closingTurns:\nLast question. <|turn|> Thanks for your time today."
        )


# ── Liveness trigger reason ────────────────────────────────────────────────

QUIET = {
    "slowResponseFraction7s": 0,
    "numTurns": 10,
    "tabSwitchCount": 0,
    "fullscreenExitCount": 0,
    "externalScreenCount": 0,
    "avFailureCount": 0,
    "multipleFacesSeen": False,
    "virtualBackgroundActive": False,
}


class TestLivenessTriggerReason:
    def test_behavioural_latency(self):
        assert (
            liveness_trigger_reason({**QUIET, "slowResponseFraction7s": 0.78})
            == "behavioral_latency: 78% of candidate turns took >7s to start answering"
        )
        assert "behavioral_latency: 70%" in liveness_trigger_reason({**QUIET, "slowResponseFraction7s": 0.7})
        assert liveness_trigger_reason({**QUIET, "slowResponseFraction7s": 0.69}) == "no specific trigger identified"
        assert LIVENESS_TRIGGER_SLOW_PCT == 70

    def test_round_half_up_like_math_round(self):
        # 0.695 * 100 = 69.49999999999999 in binary → 69 (JS agrees); 0.705*100
        # → 70.5 → 71 with Math.round (Python's round() would give 70).
        assert "behavioral_latency: 71%" in liveness_trigger_reason({**QUIET, "slowResponseFraction7s": 0.705})

    def test_ignores_latency_without_turns(self):
        assert (
            liveness_trigger_reason({**QUIET, "slowResponseFraction7s": 1, "numTurns": 0})
            == "no specific trigger identified"
        )

    def test_joins_every_reason(self):
        assert liveness_trigger_reason(
            {
                "slowResponseFraction7s": 0.8,
                "numTurns": 10,
                "tabSwitchCount": 2,
                "fullscreenExitCount": 1,
                "externalScreenCount": 3,
                "avFailureCount": 4,
                "multipleFacesSeen": True,
                "virtualBackgroundActive": True,
            }
        ) == " | ".join(
            [
                "behavioral_latency: 80% of candidate turns took >7s to start answering",
                "tab_switch: candidate switched browser tabs 2 times",
                "fullscreen_exit: candidate exited fullscreen 1 times",
                "external_screen: 3 external screens detected",
                "av_face_detection_failed: 4 failed AV checks",
                "multiple_faces_seen: more than one face detected during the interview",
                "virtual_background_active: candidate used a virtual background",
            ]
        )

    def test_fallback(self):
        assert liveness_trigger_reason(QUIET) == "no specific trigger identified"


# ── Verdict / routing vocabulary ───────────────────────────────────────────


def _dim(label, score):
    return {
        "label": label,
        "status": None,
        "score": score,
        "reasonBullets": [f"{label} bullet"],
        "summary": "",
        "topEvidence": [],
        "topConcerns": [],
        "evidenceQuestion": None,
    }


def _integrity(score, dimension):
    return {
        "label": liveness_score_to_label(score) if dimension == "liveness" else integrity_score_to_label(score),
        "reasonBullets": [],
        "score": score,
        "status": "unclear",
        "confidence": 0.8,
        "summary": "",
        "topEvidence": [],
        "topConcerns": [],
        "appliedRules": [],
    }


def _report(verdict, identity_score=5, liveness_score=5):
    return {
        "fraudSignalsFound": [],
        "evidencePerSignal": {},
        "candidateCorrectionsOfResume": [],
        "trackScores": {
            "education": _dim("UNCERTAIN", 3),
            "employment": _dim("UNCERTAIN", 3),
            "roleCredibility": _dim("UNCERTAIN", 3),
            "communicationClarity": _dim("UNCERTAIN", 3),
            "jobDescriptionScore": _dim("UNCERTAIN", 3),
            "identity": _integrity(identity_score, "identity"),
            "liveness": _integrity(liveness_score, "liveness"),
        },
        "finalVerdict": verdict,
        "finalVerdictConfidence": 0.5,
        "finalVerdictReasonBullets": ["r"],
        "routingDecision": VERDICT_TO_ROUTING[verdict],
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


class TestIncompleteVerdictWiring:
    def test_maps_incomplete(self):
        assert VERDICT_TO_ROUTING["INCOMPLETE"] == "followupInterview"
        assert ROUTING_TO_VERDICT["followupInterview"] == "INCOMPLETE"
        assert ROUTING_RANK["followupInterview"] > ROUTING_RANK["fraudOpsReview"]

    def test_twelve_fraud_signals(self):
        assert len(FRAUD_SIGNALS) == 12
        for s in (
            "sessionAssistPattern",
            "locationMismatch",
            "incompleteInterview",
            "identityLock",
            "livenessLock",
            "noKnowledge",
        ):
            assert s in FRAUD_SIGNALS

    def test_counter_rules_leave_incomplete_alone(self):
        res = apply_counter_rules(_report("INCOMPLETE", 1, 1), {"verdictSource": "claimAggregate"})
        assert res["report"]["finalVerdict"] == "INCOMPLETE"
        assert res["report"]["routingDecision"] == "followupInterview"
        assert len(res["result"]["appliedRules"]) == 0

    def test_counter_rules_noop_on_tiered_fake(self):
        res = apply_counter_rules(_report("FAKE", identity_score=1), {"verdictSource": "claimAggregate"})
        assert res["report"]["finalVerdict"] == "FAKE"
        assert res["report"]["routingDecision"] == "fraudOpsReview"
        assert COUNTER_RULE_IDS["identityConcern"] not in [r["rule"] for r in res["result"]["appliedRules"]]

    def test_counter_rules_catch_real_with_liveness_2(self):
        res = apply_counter_rules(_report("REAL", liveness_score=2), {"verdictSource": "claimAggregate"})
        assert res["report"]["finalVerdict"] == "UNCERTAIN"
        assert res["report"]["routingDecision"] == "recruiterReview"

    def test_seven_row_shape(self):
        r = _report("REAL")
        assert sorted(r["trackScores"].keys()) == sorted([*CONVERSATION_DIMENSIONS, "identity", "liveness"])
        assert "timelineConsistency" not in r["trackScores"]
