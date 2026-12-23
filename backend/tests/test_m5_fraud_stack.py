"""Port of test/server/unit/services/alan/M5FraudStack.test.ts — the describes
that cover FraudStackRules, ScorecardPostProcess, M5ScorecardWriter, the
M5ScorecardSchema and the M5TieredRules additions (`SKIPPED` tier,
`locationOverride`). The LocationV2 / TranscriptPairs / Tier 4 / BrainLlmContent
describes of that file belong to those modules' own test files.

The TS suite builds its `tier4` fixtures through `compactTier4ForM5(tier4Outcome(…))`;
here the resulting compact blocks are written out literally (captured from the
original TS) so this file depends only on the modules under test.

The `TestM5ScorecardWriter` class has no TS counterpart (upstream only unit-tests
`buildScorecardUserMessage`): it drives `write` with a fake brain client.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import logging
import re
from datetime import datetime
from typing import Any, Optional

import pytest

from buddy.services.buddy.brain import m5_scorecard_writer as writer_mod
from buddy.services.buddy.brain.m5_scorecard_writer import (
    M5_SCORECARD_MAX_TOKENS,
    M5_SUMMARY_PROMPT_KEY,
    M5ScorecardWriter,
    build_scorecard_user_message,
)
from buddy.services.buddy.brain.prompt_store import SystemPromptConfig
from buddy.services.buddy.brain.scoring import scorecard_post_process as post_mod
from buddy.services.buddy.brain.scoring.fraud_stack_rules import (
    FRAUD_STACK_RULE_IDS,
    TIER4_BUSINESS_NAMES,
    apply_fraud_stack_verdict_rules,
    location_v2_aggregate_override,
    location_v2_tier_override,
    scorecard_fields_for_verdict,
    snap_scorecard_to_verdict,
    tier2_is_location_only,
    tier4_escalation_bullets,
    tier4_fraud_pipelines,
)
from buddy.services.buddy.brain.scoring.m5_tiered_rules import (
    VERDICT_SEVERITY,
    aggregate,
    combine_tiers,
    max_severity,
    skipped_tier,
)
from buddy.services.buddy.brain.scoring.scorecard_post_process import (
    INCOMPLETE_SCORECARD_HEADLINE,
    INCOMPLETE_SCORECARD_MODEL,
    SCORECARD_CATEGORY_TO_DIMENSION,
    append_curtain_soft_note,
    apply_scorecard_projection,
    build_incomplete_scorecard,
    project_scorecard,
)
from buddy.services.buddy.brain.types._zod import parse, safe_parse
from buddy.services.buddy.brain.types.fraud_stack import (
    TIER4_FRAUD_VERDICTS,
    TIER4_PIPELINES,
    M5ScorecardSchema,
)

# ── fixtures ────────────────────────────────────────────────────────────────


def clean_block(**over: Any) -> dict[str, Any]:
    return {
        "profileCountry": "IN",
        "candidateSaidCountry": "IN",
        "deviceCountry": "IN",
        "browserTimezone": "Asia/Kolkata",
        "browserTzCountryGuess": "IN",
        "utcOffsetTolerant": False,
        "problem": None,
        "narrative": "Location signals are consistent (said=IN, device=IN, tz=IN).",
        "candidateSaidCity": "Bangalore",
        "candidateSaidVerbatim": "in Bangalore, India",
        **over,
    }


def problem_block() -> dict[str, Any]:
    return clean_block(
        candidateSaidCountry="BLANK",
        problem="PROBLEM_2",
        narrative="Candidate did not state a location in the opening turns.",
    )


AUDIO_NOT_CONFIGURED = "Reality Defender API key not configured (BUDDY_REALITY_DEFENDER_API_KEY)."


def tier4_block(overall: str = "REAL", reason: str = "all pipelines passed", **pipelines: Any) -> dict[str, Any]:
    """`compactTier4ForM5(tier4Outcome(over))` — the compact block of the TS
    suite's default (all-clean) outcome, with per-pipeline overrides."""
    block = {
        "overallVerdict": overall,
        "overallReason": reason,
        "pipelines": {
            "identity": {
                "verdict": "REAL",
                "adaFaceSim": None,
                "adaFaceVerdict": "NOT_AVAILABLE",
                "gptVerdict": "SAME",
                "gptReasoning": "same jawline",
                "referenceSource": "profile_pic_live",
                "evidence": "AdaFace sim=null (NOT_AVAILABLE), GPT=SAME, ref=profile_pic_live",
            },
            "curtain": {
                "verdict": "REAL",
                "framesFlagged": 0,
                "framesTotal": 5,
                "topFlaggedFrames": [],
                "evidence": "0/5 frames flagged",
            },
            "video": {
                "verdict": "REAL",
                "framesFlagged": 0,
                "framesTotal": 10,
                "topFlaggedFrames": [],
                "evidence": "0/10 frames flagged",
            },
            "audio": {"verdict": "NOT_CHECKED", "evidence": AUDIO_NOT_CONFIGURED},
        },
    }
    block["pipelines"].update(pipelines)  # type: ignore[union-attr]
    return block


def fraud_video_block() -> dict[str, Any]:
    return tier4_block(
        "FRAUD",
        "flagged by: video",
        video={
            "verdict": "AI_TOOL_USAGE",
            "framesFlagged": 3,
            "framesTotal": 10,
            "topFlaggedFrames": [
                {"frame": "t006.jpg", "content": "ChatGPT window", "reasoning": "ChatGPT reply visible"},
                {"frame": "t012.jpg", "content": "ChatGPT window", "reasoning": "typing prompt"},
                {"frame": "t024.jpg", "content": "ChatGPT window", "reasoning": "answer pasted"},
            ],
            "evidence": "3/10 frames flagged",
        },
    )


def scorecard(**over: Any) -> dict[str, Any]:
    return parse(
        M5ScorecardSchema,
        {
            "schema_version": "v2.9",
            "overview": {
                "result": "REAL",
                "recommended_action": "proceed_to_next_stage",
                "fraud_severity": "none",
                "headline_reason": "",
                "candidate_summary_bullets": ["a", "b", "c"],
                "candidate_name": "X",
            },
            "top_cards": {"fraud_assessment": {"severity_label": "REAL", "patterns": []}},
            "resume_authenticity": {"fraud_verdict": "REAL", "fraud_summary": "ok"},
            "interview_assessments": [{"category_key": "identity"}],
            "integrity_signals": {"face_visible_ratio": 1},
            **over,
        },
    )


# ── R13 / R14 ───────────────────────────────────────────────────────────────


class TestApplyFraudStackVerdictRules:
    @pytest.mark.parametrize("verdict", ["REAL", "UNCERTAIN"])
    def test_r13_escalates_to_fake_with_a_business_language_bullet(self, verdict):
        d = apply_fraud_stack_verdict_rules({"verdict": verdict, "tier4": fraud_video_block(), "locationV2": None})
        assert d["verdict"] == "FAKE"
        assert d["routing"] == "fraudOpsReview"
        assert [r["rule"] for r in d["appliedRules"]] == [FRAUD_STACK_RULE_IDS["tier4FraudEscalation"]]
        assert d["appliedRules"][0]["effect"] == f"{verdict} → FAKE: Tier 4 overall FRAUD (flagged by: video)"
        assert re.search(r"^Screen recording analysis: .*3 of 10 frames flagged", d["reasonBullets"][0])
        assert not re.search(r"tier ?4", d["reasonBullets"][0], re.I)

    def test_r13_never_overrides_incomplete_and_never_lowers_fake(self):
        inc = apply_fraud_stack_verdict_rules(
            {"verdict": "INCOMPLETE", "tier4": fraud_video_block(), "locationV2": problem_block()}
        )
        assert inc["verdict"] == "INCOMPLETE"
        assert inc["routing"] == "followupInterview"
        assert [r["rule"] for r in inc["appliedRules"]] == [FRAUD_STACK_RULE_IDS["tier4FraudOutrankedByIncomplete"]]
        assert inc["appliedRules"][0]["effect"] == (
            "media checks flagged fraud (video) but INCOMPLETE "
            "outranks FAKE in the tiered severity order; verdict kept INCOMPLETE"
        )
        assert inc["reasonBullets"] == []
        fake = apply_fraud_stack_verdict_rules({"verdict": "FAKE", "tier4": fraud_video_block(), "locationV2": None})
        assert fake["verdict"] == "FAKE"
        assert len(fake["reasonBullets"]) == 1
        assert fake["appliedRules"][0]["effect"] == "already FAKE; Tier 4 overall FRAUD (flagged by: video) corroborates"

    def test_suspicious_falls_through(self):
        # A pipeline errored: overall SUSPICIOUS — no rule, no change.
        block = tier4_block(
            "SUSPICIOUS",
            "errors: curtain",
            curtain={
                "verdict": "INSUFFICIENT_DATA",
                "framesFlagged": 0,
                "framesTotal": 0,
                "topFlaggedFrames": [],
                "evidence": "0/0 frames flagged",
            },
        )
        d = apply_fraud_stack_verdict_rules({"verdict": "REAL", "tier4": block, "locationV2": None})
        assert d["verdict"] == "REAL"
        assert d["routing"] == "proceedToNextStage"
        assert d["appliedRules"] == []

    def test_r14_floors_real_at_uncertain_only(self):
        real = apply_fraud_stack_verdict_rules({"verdict": "REAL", "tier4": None, "locationV2": problem_block()})
        assert real["verdict"] == "UNCERTAIN"
        assert real["routing"] == "recruiterReview"
        assert [r["rule"] for r in real["appliedRules"]] == [FRAUD_STACK_RULE_IDS["locationV2UncertainFloor"]]
        assert real["appliedRules"][0]["effect"] == "REAL → UNCERTAIN: Location v2 PROBLEM_2"
        assert real["reasonBullets"] == [problem_block()["narrative"]]
        assert (
            apply_fraud_stack_verdict_rules({"verdict": "UNCERTAIN", "tier4": None, "locationV2": problem_block()})[
                "appliedRules"
            ]
            == []
        )
        assert (
            apply_fraud_stack_verdict_rules({"verdict": "FAKE", "tier4": None, "locationV2": problem_block()})["verdict"]
            == "FAKE"
        )
        assert (
            apply_fraud_stack_verdict_rules({"verdict": "REAL", "tier4": None, "locationV2": clean_block()})["verdict"]
            == "REAL"
        )

    def test_r13_wins_over_r14(self):
        d = apply_fraud_stack_verdict_rules(
            {"verdict": "REAL", "tier4": fraud_video_block(), "locationV2": problem_block()}
        )
        assert d["verdict"] == "FAKE"
        assert [r["rule"] for r in d["appliedRules"]] == [FRAUD_STACK_RULE_IDS["tier4FraudEscalation"]]

    def test_one_bullet_per_firing_pipeline(self):
        block = fraud_video_block()
        block["pipelines"]["identity"] = {
            **block["pipelines"]["identity"],
            "verdict": "FRAUD_IMPERSONATION",
            "gptVerdict": "DIFFERENT_PERSON",
            "gptReasoning": "nose and jaw differ",
        }
        assert tier4_fraud_pipelines(block) == ["identity", "video"]
        bullets = tier4_escalation_bullets(block)
        assert len(bullets) == 2
        assert bullets[0] == (
            "Face verification: the face on camera does not match the profile picture — nose and jaw differ."
        )
        assert bullets[1] == (
            "Screen recording analysis: an AI chat tool was in active use on screen during the first two "
            "minutes (3 of 10 frames flagged)."
        )

    def test_curtain_and_audio_bullets(self):
        block = tier4_block(
            "FRAUD",
            "flagged by: curtain, audio",
            curtain={"verdict": "CURTAIN_BACKGROUND", "framesFlagged": 2, "framesTotal": 5},
            audio={"verdict": "AI_VOICE", "evidence": "rd score 91"},
        )
        assert tier4_escalation_bullets(block) == [
            "Background analysis: industrial curtain / BPO backdrop detected in the webcam snapshots "
            "(2 of 5 frames flagged).",
            "Voice analysis: signs of AI-synthesised speech detected.",
        ]

    def test_curtain_v2_labels_never_escalate(self):
        # `Tier4Compact` describe, last case: HEAVILY_DARK is a non-fraud label.
        block = tier4_block(
            curtain={
                "verdict": "HEAVILY_DARK",
                "framesFlagged": 2,
                "framesTotal": 3,
                "topFlaggedFrames": [
                    {"frame": "snap_00.jpg", "content": "", "reasoning": "face in deep shadow"},
                    {"frame": "snap_02.jpg", "content": "", "reasoning": "silhouetted"},
                ],
                "evidence": "2/3 frames flagged",
            }
        )
        assert apply_fraud_stack_verdict_rules({"verdict": "REAL", "tier4": block, "locationV2": None})["verdict"] == "REAL"

    def test_registry(self):
        assert list(TIER4_BUSINESS_NAMES) == list(TIER4_PIPELINES) == ["identity", "curtain", "video", "audio"]
        assert TIER4_FRAUD_VERDICTS == {"FRAUD_IMPERSONATION", "CURTAIN_BACKGROUND", "AI_TOOL_USAGE", "AI_VOICE"}
        assert len(FRAUD_STACK_RULE_IDS) == 14
        assert all(v.startswith("fraudStack.") for v in FRAUD_STACK_RULE_IDS.values())


class TestLocationV2SupersedesLegacy:
    def test_location_only_tier2_uncertain(self):
        assert tier2_is_location_only({"verdict": "UNCERTAIN", "explicitAbandonment": False}) is True
        assert tier2_is_location_only({"verdict": "UNCERTAIN", "explicitAbandonment": True}) is False
        assert tier2_is_location_only({"verdict": "FAKE", "explicitAbandonment": False}) is False
        assert tier2_is_location_only({"verdict": "CLEAN", "explicitAbandonment": False}) is False

    def test_block_onto_tier2_verdict_and_ll1_input(self):
        assert location_v2_tier_override(problem_block()) == {
            "verdict": "UNCERTAIN",
            "rule": "PROBLEM_2",
            "trigger": "Location v2 PROBLEM_2: Candidate did not state a location in the opening turns.",
        }
        assert location_v2_tier_override(clean_block()) == {
            "verdict": "CLEAN",
            "rule": "LOCATION_V2_CLEAN",
            "trigger": "Location v2 clean: Location signals are consistent (said=IN, device=IN, tz=IN).",
        }
        assert location_v2_aggregate_override(problem_block())["mismatch"] is True
        assert location_v2_aggregate_override(clean_block())["mismatch"] is False
        assert location_v2_aggregate_override(problem_block())["trigger"].startswith("location_v2_problem_2: ")
        assert location_v2_aggregate_override(clean_block())["trigger"].startswith("location_v2_clean: ")

    @staticmethod
    def _facts(location_mismatch: bool) -> dict[str, Any]:
        return {
            "claimAssessments": [],
            "locationAssessment": {
                "locationMismatch": location_mismatch,
                "canonicalSignals": {
                    "resume": "IN",
                    "phone": "IN",
                    "linkedin": None,
                    "device": "US",
                    "browserTzCountry": "IN",
                    "candidateStated": "IN",
                },
                "reasoning": "",
            },
        }

    BEHAVIORAL = {
        "tabSwitchCount": 0,
        "fullscreenExitCount": 0,
        "externalScreenCount": 0,
        "suspiciousActivity": False,
    }

    def _aggregate(self, location_mismatch: bool, **extra: Any) -> dict[str, Any]:
        return aggregate(
            {
                "facts": self._facts(location_mismatch),
                "depthByStage": {},
                "identityScore": 5,
                "livenessScore": 5,
                "behavioral": self.BEHAVIORAL,
                "locationSignals": None,
                **extra,
            }
        )

    def test_aggregate_override_replaces_call1_location_mismatch(self):
        legacy = self._aggregate(True)
        assert legacy["rule"] == "LL1"
        assert legacy["trigger"] == "primary_location_mismatch: resume=null phone=null device=null tz=null"
        cleared = self._aggregate(True, locationOverride=location_v2_aggregate_override(clean_block()))
        assert cleared["verdict"] == "REAL"
        assert cleared["rule"] is None
        assert cleared["locationMismatch"] is False
        raised = self._aggregate(False, locationOverride=location_v2_aggregate_override(problem_block()))
        assert raised["verdict"] == "UNCERTAIN"
        assert raised["rule"] == "LL1"
        assert raised["trigger"].startswith("location_v2_problem_2")
        assert raised["locationMismatch"] is True

    def test_aggregate_null_override_keeps_the_legacy_input(self):
        assert self._aggregate(True, locationOverride=None)["rule"] == "LL1"
        assert self._aggregate(False, locationOverride=None)["verdict"] == "REAL"


class TestScorecardVerdict:
    def test_overview_triple(self):
        assert scorecard_fields_for_verdict("REAL") == {
            "result": "REAL",
            "recommended_action": "proceed_to_next_stage",
            "fraud_severity": "none",
        }
        assert scorecard_fields_for_verdict("UNCERTAIN") == {
            "result": "UNCERTAIN",
            "recommended_action": "recruiter_review",
            "fraud_severity": "medium",
        }
        assert scorecard_fields_for_verdict("FAKE") == {
            "result": "FAKE",
            "recommended_action": "fraud_ops_review",
            "fraud_severity": "high",
        }
        assert scorecard_fields_for_verdict("INCOMPLETE") is None

    def test_snaps_every_verdict_bearing_field(self):
        sc = scorecard()
        assert snap_scorecard_to_verdict(sc, "REAL") == []
        changed = snap_scorecard_to_verdict(sc, "FAKE")
        assert changed == [
            "overview.result",
            "overview.recommended_action",
            "overview.fraud_severity",
            "top_cards.fraud_assessment.severity_label",
            "resume_authenticity.fraud_verdict",
        ]
        assert sc["overview"]["result"] == "FAKE"
        assert sc["overview"]["recommended_action"] == "fraud_ops_review"
        assert sc["overview"]["fraud_severity"] == "high"
        assert sc["overview"]["candidate_name"] == "X"
        assert sc["top_cards"]["fraud_assessment"]["severity_label"] == "FAKE"
        assert sc["resume_authenticity"]["fraud_verdict"] == "FAKE"

    def test_clears_leftover_headline_and_passes_unknown_keys_through(self):
        sc = scorecard(
            overview={
                "result": "UNCERTAIN",
                "recommended_action": "recruiter_review",
                "fraud_severity": "medium",
                "headline_reason": "Location unstated on camera",
            }
        )
        changed = snap_scorecard_to_verdict(sc, "REAL")
        assert "overview.headline_reason" in changed
        assert sc["overview"]["headline_reason"] == ""
        assert sc["integrity_signals"] == {"face_visible_ratio": 1}
        assert sc["schema_version"] == "v2.9"

    def test_rejects_scorecard_without_overview_object(self):
        assert safe_parse(M5ScorecardSchema, {"schema_version": "v2.9"})["success"] is False
        assert safe_parse(M5ScorecardSchema, {"overview": "nope"})["success"] is False

    def test_schema_defaults_preprocess_and_key_order(self):
        data = parse(
            M5ScorecardSchema,
            {
                "zzz": 1,
                "overview": {"extra": True, "result": "  fake "},
                "resume_authenticity": {"fraud_summary": "s", "fraud_verdict": "real"},
            },
        )
        # shape keys first (shape order, defaults filled in), passthrough keys after
        assert json.dumps(data) == json.dumps(
            {
                "schema_version": "",
                "overview": {"result": "FAKE", "headline_reason": "", "candidate_summary_bullets": [], "extra": True},
                "top_cards": {},
                "resume_authenticity": {"fraud_verdict": "REAL", "fraud_summary": "s"},
                "interview_assessments": [],
                "zzz": 1,
            }
        )
        for bad in (
            {"overview": {}, "top_cards": None},
            {"overview": {}, "resume_authenticity": None},
            {"overview": {"result": None}},
            {"overview": {"candidate_summary_bullets": ["a", 1]}},
            {"overview": {}, "schema_version": 2.9},
        ):
            assert safe_parse(M5ScorecardSchema, bad)["success"] is False, bad


# ── scorecard user message ──────────────────────────────────────────────────


class TestM5ScorecardWriterHelpers:
    def test_user_message_verbatim_from_build_user_message(self):
        msg = build_scorecard_user_message({"finalVerdict": "REAL", "tier4": {"overallVerdict": "REAL"}})
        assert msg.startswith(
            "Produce the scorecard JSON for this session following all rules.\n\nINPUT:\n```json\n{"
        )
        assert msg.endswith("\n```")
        assert json.loads(msg[msg.index("{") : msg.rindex("}") + 1]) == {
            "finalVerdict": "REAL",
            "tier4": {"overallVerdict": "REAL"},
        }
        assert msg == (
            "Produce the scorecard JSON for this session following all rules.\n\n"
            'INPUT:\n```json\n{\n  "finalVerdict": "REAL",\n  "tier4": {\n    "overallVerdict": "REAL"\n  }\n}\n```'
        )

    def test_pretty_print_matches_json_stringify(self):
        msg = build_scorecard_user_message(
            {"b": 1.0, "10": [], "2": {}, "s": "é \n", "n": [None, True, 1e21, 0.1, -0.0], "nested": [[1], {"k": []}]}
        )
        body = msg[len("Produce the scorecard JSON for this session following all rules.\n\nINPUT:\n```json\n") : -4]
        assert body == (
            "{\n"
            '  "2": {},\n'
            '  "10": [],\n'
            '  "b": 1,\n'
            '  "s": "é \\n",\n'
            '  "n": [\n    null,\n    true,\n    1e+21,\n    0.1,\n    0\n  ],\n'
            '  "nested": [\n    [\n      1\n    ],\n    {\n      "k": []\n    }\n  ]\n'
            "}"
        )


# ── M5ScorecardWriter.write with a fake brain client ────────────────────────


class FakeUsage:
    inputTokens = 1200
    outputTokens = 340


class FakeBrain:
    def __init__(self, text: str, model: Optional[str] = None, throws: Optional[str] = None) -> None:
        self.text = text
        self.model = model
        self.throws = throws
        self.calls: list[dict[str, Any]] = []

    def call(self, args: Any) -> Any:
        d = dataclasses.asdict(args)
        self.calls.append(d)
        if self.throws:
            raise RuntimeError(self.throws)

        class Result:
            text = self.text
            usage = FakeUsage()
            latencyMs = 4321
            model = self.model or d["model"]
            isFallback = False
            fallbackOf = None

        return Result()


class FakePromptStore:
    def __init__(self, prompt: Optional[SystemPromptConfig]) -> None:
        self.prompt = prompt
        self.calls: list[tuple[str, Any]] = []

    def try_get_system_prompt_with_model(self, key: str, track_challenge_id: Any) -> Optional[SystemPromptConfig]:
        self.calls.append((key, track_challenge_id))
        return self.prompt


PROMPT = SystemPromptConfig(content="M5 v2.9 SYSTEM PROMPT", modelName="gpt-5.4", promptId="row-29", version="v2.9")

MODEL_CARD = {
    "schema_version": "whatever the model said",
    "overview": {
        "result": " real ",
        "recommended_action": "proceed_to_next_stage",
        "fraud_severity": "none",
        "headline_reason": "",
        "candidate_summary_bullets": ["Senior SWE.", "Walked through the pipeline.", "No concerns."],
        "candidate_name": "Rajeev",
    },
    "top_cards": {"fraud_assessment": {"severity_label": "REAL", "one_line": "Strong on X."}},
    "resume_authenticity": {"fraud_verdict": "REAL", "fraud_summary": "Claims held up."},
    "interview_assessments": [{"category_key": "employment", "summary_bullet": "Named specifics."}],
    "evidence_index": [{"q": "Q1", "topic": "Where are you joining from"}],
}

ARGS = {
    "sessionId": "sess-1",
    "input": {"finalVerdict": "REAL", "tier4": {"overallVerdict": "REAL"}, "transcript": [{"q": "Q1"}]},
    "lockedVerdict": "REAL",
    "trackChallengeId": 77,
}


@pytest.fixture
def frozen_clock(monkeypatch):
    monkeypatch.setattr(writer_mod, "_utc_now", lambda: datetime(2026, 11, 12, 9, 30, 15, 123456))
    monkeypatch.setattr(post_mod, "_utc_now", lambda: datetime(2026, 11, 12, 23, 59, 59, 999000))


class TestM5ScorecardWriter:
    def test_resolve_prompt_reads_the_summary_key(self):
        store = FakePromptStore(PROMPT)
        w = M5ScorecardWriter(brain=FakeBrain(""), prompt_store=store)  # type: ignore[arg-type]
        assert w.resolve_prompt(77) is PROMPT
        assert store.calls == [("m5_scorer_summary", 77)]
        assert M5_SUMMARY_PROMPT_KEY == "m5_scorer_summary"
        assert M5ScorecardWriter(brain=FakeBrain(""), prompt_store=FakePromptStore(None)).resolve_prompt(None) is None  # type: ignore[arg-type]

    def test_agreeing_scorecard_is_stamped_and_not_snapped(self, frozen_clock, caplog):
        brain = FakeBrain("```json\n" + json.dumps(MODEL_CARD) + "\n```")
        store = FakePromptStore(PROMPT)
        with caplog.at_level(logging.WARNING, logger="buddy.m5_scorecard_writer"):
            out = M5ScorecardWriter(brain=brain, prompt_store=store).write(copy.deepcopy(ARGS))  # type: ignore[arg-type]

        assert store.calls == [("m5_scorer_summary", 77)]
        assert len(brain.calls) == 1
        call = brain.calls[0]
        assert call["model"] == "gpt-5.4"
        assert call["system"] == "M5 v2.9 SYSTEM PROMPT"
        assert call["user"] == build_scorecard_user_message(ARGS["input"])
        assert call["maxTokens"] == M5_SCORECARD_MAX_TOKENS == 20_000
        assert call["reasoningEffort"] == "low"
        assert call["temperature"] is None
        assert call["sessionId"] == "sess-1"
        assert call["callType"] == "m5_scorer_summary"
        assert call["promptId"] == "row-29"

        sc = out["scorecard"]
        # the upper/trim preprocess read " real " as REAL, so nothing disagreed
        assert out["modelVerdict"] == "REAL"
        assert out["verdictFieldsSnapped"] == []
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert sc["schema_version"] == "v2.9"  # the prompt row's version, not the model's
        assert sc["overview"]["candidate_name"] == "Rajeev"  # snake_case passthrough, verbatim
        assert sc["evidence_index"] == MODEL_CARD["evidence_index"]
        assert list(sc)[-1] == "_provenance"
        assert sc["_provenance"] == {
            "model": "gpt-5.4",
            "promptId": "row-29",
            "promptVersion": "v2.9",
            "seed": None,
            "systemFingerprint": None,
            "generatedAt": "2026-11-12T09:30:15.123Z",
            "verdictFieldsSnapped": [],
        }
        assert {k: v for k, v in out.items() if k != "scorecard"} == {
            "modelVerdict": "REAL",
            "verdictFieldsSnapped": [],
            "inputTokens": 1200,
            "outputTokens": 340,
            "latencyMs": 4321,
            "repaired": False,
            "promptVersion": "v2.9",
            "modelName": "gpt-5.4",
        }

    def test_disagreeing_scorecard_is_snapped_to_the_locked_verdict(self, frozen_clock, caplog):
        brain = FakeBrain(json.dumps(MODEL_CARD), model="gpt-5.4-fallback")
        with caplog.at_level(logging.WARNING, logger="buddy.m5_scorecard_writer"):
            out = M5ScorecardWriter(brain=brain, prompt_store=FakePromptStore(PROMPT)).write(  # type: ignore[arg-type]
                {**copy.deepcopy(ARGS), "lockedVerdict": "FAKE"}
            )
        snapped = [
            "overview.result",
            "overview.recommended_action",
            "overview.fraud_severity",
            "top_cards.fraud_assessment.severity_label",
            "resume_authenticity.fraud_verdict",
        ]
        assert out["modelVerdict"] == "REAL"
        assert out["verdictFieldsSnapped"] == snapped
        sc = out["scorecard"]
        assert sc["overview"]["result"] == "FAKE"
        assert sc["overview"]["recommended_action"] == "fraud_ops_review"
        assert sc["overview"]["fraud_severity"] == "high"
        assert sc["top_cards"]["fraud_assessment"] == {"severity_label": "FAKE", "one_line": "Strong on X."}
        assert sc["resume_authenticity"]["fraud_verdict"] == "FAKE"
        assert sc["_provenance"]["verdictFieldsSnapped"] == snapped
        assert sc["_provenance"]["model"] == "gpt-5.4-fallback"  # the model that actually answered
        assert out["modelName"] == "gpt-5.4"
        assert any("fields snapped" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)

    def test_incomplete_lock_leaves_the_card_alone(self, frozen_clock):
        out = M5ScorecardWriter(brain=FakeBrain(json.dumps(MODEL_CARD)), prompt_store=FakePromptStore(PROMPT)).write(  # type: ignore[arg-type]
            {**copy.deepcopy(ARGS), "lockedVerdict": "INCOMPLETE"}
        )
        assert out["verdictFieldsSnapped"] == []
        assert out["scorecard"]["overview"]["result"] == "REAL"

    def test_resolved_prompt_skips_the_store(self, frozen_clock):
        store = FakePromptStore(None)
        resolved = SystemPromptConfig(content="OTHER", modelName=None, promptId="row-30", version="v2.15")
        brain = FakeBrain(json.dumps(MODEL_CARD), model="default-model")
        out = M5ScorecardWriter(brain=brain, prompt_store=store).write(copy.deepcopy(ARGS), resolved)  # type: ignore[arg-type]
        assert store.calls == []
        assert brain.calls[0]["model"] is None
        assert brain.calls[0]["system"] == "OTHER"
        assert out["scorecard"]["schema_version"] == "v2.15"
        assert out["promptVersion"] == "v2.15"
        assert out["modelName"] is None
        assert out["scorecard"]["_provenance"]["model"] == "default-model"

    def test_repaired_json_is_reported(self, frozen_clock):
        text = json.dumps(MODEL_CARD)[:-1] + ","  # truncated: no closing brace
        out = M5ScorecardWriter(brain=FakeBrain(text), prompt_store=FakePromptStore(PROMPT)).write(copy.deepcopy(ARGS))  # type: ignore[arg-type]
        assert out["repaired"] is True
        assert out["scorecard"]["overview"]["result"] == "REAL"

    def test_no_active_prompt_raises(self):
        brain = FakeBrain(json.dumps(MODEL_CARD))
        w = M5ScorecardWriter(brain=brain, prompt_store=FakePromptStore(None))  # type: ignore[arg-type]
        with pytest.raises(RuntimeError) as e:
            w.write(copy.deepcopy(ARGS))
        assert str(e.value) == "[brain/M5ScorecardWriter] no active m5_scorer_summary prompt for trackChallengeId=77"
        with pytest.raises(RuntimeError) as e:
            w.write({**copy.deepcopy(ARGS), "trackChallengeId": None})
        assert str(e.value).endswith("trackChallengeId=null")
        assert brain.calls == []

    def test_unparseable_json_raises(self):
        w = M5ScorecardWriter(brain=FakeBrain("I cannot produce that."), prompt_store=FakePromptStore(PROMPT))  # type: ignore[arg-type]
        with pytest.raises(RuntimeError) as e:
            w.write(copy.deepcopy(ARGS))
        assert str(e.value) == "[brain/M5ScorecardWriter] scorecard returned unparseable JSON for session sess-1"

    @pytest.mark.parametrize("payload", [{"schema_version": "v2.9"}, {"overview": "nope"}, [], {"overview": {"result": 5}}])
    def test_schema_violation_raises(self, payload):
        w = M5ScorecardWriter(brain=FakeBrain(json.dumps(payload)), prompt_store=FakePromptStore(PROMPT))  # type: ignore[arg-type]
        with pytest.raises(RuntimeError) as e:
            w.write(copy.deepcopy(ARGS))
        assert str(e.value) == "[brain/M5ScorecardWriter] scorecard schema validation failed for session sess-1"

    def test_brain_failure_propagates(self):
        w = M5ScorecardWriter(brain=FakeBrain("", throws="circuit open"), prompt_store=FakePromptStore(PROMPT))  # type: ignore[arg-type]
        with pytest.raises(RuntimeError, match="circuit open"):
            w.write(copy.deepcopy(ARGS))


# ── scorecard post-processing ───────────────────────────────────────────────


class TestScorecardPostProcess:
    def test_incomplete_card(self, frozen_clock):
        card = build_incomplete_scorecard(
            {
                "sessionId": "sid",
                "userId": 42,
                "candidateName": "Rajeev",
                "roleTitle": "Senior SWE",
                "reason": "cut off after Q3",
                "schemaVersion": "v2.9",
                "promptId": "row-1",
            }
        )
        assert card["overview"]["result"] == "INCOMPLETE"
        assert card["overview"]["recommended_action"] == "followup_interview"
        assert card["overview"]["candidate_user_id"] == "42"
        assert card["overview"]["role_title"] == "Senior SWE"
        assert card["overview"]["headline_reason"] == INCOMPLETE_SCORECARD_HEADLINE
        assert card["overview"]["report_updated"] == "2026-11-12"
        assert card["top_cards"]["fraud_assessment"]["severity_label"] == "INCOMPLETE"
        assert card["concerns_list"][0]["description"] == "cut off after Q3"
        assert card["_provenance"]["model"] == INCOMPLETE_SCORECARD_MODEL
        assert card["_provenance"] == {
            "model": "n/a — INCOMPLETE short-circuit",
            "promptId": "row-1",
            "promptVersion": "v2.9",
            "seed": None,
            "systemFingerprint": None,
            "generatedAt": "2026-11-12T23:59:59.999Z",
            "verdictFieldsSnapped": [],
        }
        assert snap_scorecard_to_verdict(card, "INCOMPLETE") == []
        assert safe_parse(M5ScorecardSchema, card)["success"] is True
        assert list(card) == [
            "schema_version",
            "overview",
            "top_cards",
            "concerns_list",
            "resume_authenticity",
            "interview_assessments",
            "resume_discrepancies",
            "supporting_checks",
            "claims_inventory",
            "integrity_signals",
            "risk_findings",
            "domain_expertise",
            "practical_tasks",
            "fraud_assessment_by_interview",
            "evidence_index",
            "transcript",
            "reviewer_notes",
            "reviewer_notes_evidence_refs",
            "_provenance",
        ]

    def test_incomplete_card_defaults(self, frozen_clock):
        card = build_incomplete_scorecard(
            {
                "sessionId": "sid",
                "userId": None,
                "candidateName": "Rajeev",
                "roleTitle": None,
                "reason": "   ",
                "schemaVersion": "v2.9",
                "promptId": "row-1",
            }
        )
        assert card["overview"]["candidate_user_id"] == ""
        assert card["overview"]["role_title"] == ""
        assert card["concerns_list"][0]["description"] == (
            "Interview ended before enough substantive answers were collected to score."
        )
        assert build_incomplete_scorecard(
            {"sessionId": "s", "userId": 1, "candidateName": "R", "roleTitle": None, "reason": None,
             "schemaVersion": "v", "promptId": "p"}
        )["concerns_list"][0]["description"].startswith("Interview ended before enough")

    def test_curtain_soft_note_on_three_surfaces_once(self):
        sc = scorecard()
        block = tier4_block(
            curtain={
                "verdict": "HEAVILY_BLURRED",
                "framesFlagged": 3,
                "framesTotal": 4,
                "topFlaggedFrames": [],
                "evidence": "3/4 frames flagged",
            }
        )
        assert append_curtain_soft_note(sc, block) == "HEAVILY_BLURRED"
        fraud = sc["top_cards"]["fraud_assessment"]
        assert len(fraud["concerns"]) == 1
        assert fraud["concerns"][0]["pattern"] == "BACKGROUND_INCONCLUSIVE"
        assert fraud["concerns"][0]["signal_type"] == "soft"
        assert fraud["concerns"][0]["observation"].startswith("Background heavily blurred — environment obscured — ")
        assert sc["concerns_list"][0]["severity_icon"] == "info"
        assert sc["concerns_list"][0]["related_dimension"] == "identity"
        assert re.search(r"inconclusive \(heavily blurred\) — not a fraud signal", sc["resume_authenticity"]["fraud_summary"])
        assert sc["resume_authenticity"]["fraud_summary"] == (
            "ok Background check was inconclusive (heavily blurred) — not a fraud signal."
        )
        assert append_curtain_soft_note(sc, tier4_block()) is None
        assert append_curtain_soft_note(sc, None) is None
        # a repeat run does not repeat the résumé sentence
        before = sc["resume_authenticity"]["fraud_summary"]
        assert append_curtain_soft_note(sc, block) == "HEAVILY_BLURRED"
        assert sc["resume_authenticity"]["fraud_summary"] == before

    def test_curtain_soft_note_creates_missing_containers(self):
        sc: dict[str, Any] = {"overview": {}}
        dark = {"pipelines": {"curtain": {"verdict": "HEAVILY_DARK"}}}
        assert append_curtain_soft_note(sc, dark) == "HEAVILY_DARK"
        assert sc["top_cards"]["fraud_assessment"]["concerns"][0]["observation"].startswith("Background too dark to verify — ")
        assert sc["concerns_list"][0]["title"] == "Background too dark to verify"
        assert sc["resume_authenticity"]["fraud_summary"] == (
            "Background check was inconclusive (heavily dark) — not a fraud signal."
        )

    def test_projects_scorecard_prose_onto_dimension_rows_and_recommendation(self):
        sc = scorecard(
            overview={
                "result": "UNCERTAIN",
                "recommended_action": "recruiter_review",
                "fraud_severity": "medium",
                "headline_reason": "Role credibility thin on cloud infra",
                "candidate_summary_bullets": [
                    "Senior SWE, 8 yrs backend.",
                    "Walked through S3 → SQS fan-out.",
                    "One concern on role credibility — reviewer check.",
                ],
            },
            concerns_list=[
                {
                    "severity_icon": "warning",
                    "title": "Thin on cloud",
                    "description": "Named no IAM or VPC detail.",
                },
            ],
            interview_assessments=[
                {"category_key": "identity", "summary_bullet": "Face visible on all checks."},
                {
                    "category_key": "employment",
                    "result": "supported",
                    "summary_bullet": "Named Airlift pipeline specifics.",
                    "why_concerning_bullet": "",
                    "evidence_refs": [{"q": "Q3", "excerpt": "we used SQS"}],
                },
                {
                    "category_key": "role_credibility",
                    "result": "concerning",
                    "summary_bullet": "Vague on cloud infra.",
                    "why_concerning_bullet": "A real owner would name IAM; holding at UNCERTAIN.",
                },
                {
                    "category_key": "job_specific_fit",
                    "result": "concerning",
                    "summary_bullet": "Stack mismatch with JD.",
                },
            ],
            reviewer_notes="Probe IAM in a follow-up.",
        )
        projection = project_scorecard(sc)
        assert projection["recommendationReason"] == (
            "Role credibility thin on cloud infra — One concern on role credibility — reviewer check."
        )
        assert projection["narrative"] == {
            "keyHighlights": ["Senior SWE, 8 yrs backend.", "Walked through S3 → SQS fan-out."],
            "keyConcerns": ["Thin on cloud: Named no IAM or VPC detail."],
            "reviewerFollowups": ["Probe IAM in a follow-up."],
        }
        assert sorted(projection["byDimension"]) == ["employment", "jobDescriptionScore", "roleCredibility"]
        assert projection["byDimension"]["roleCredibility"] == {
            "summary": "Vague on cloud infra.",
            "reasonBullets": ["Vague on cloud infra.", "A real owner would name IAM; holding at UNCERTAIN."],
            "topConcerns": ["A real owner would name IAM; holding at UNCERTAIN."],
            "topEvidence": [],
        }
        assert projection["byDimension"]["employment"]["topEvidence"] == ["we used SQS"]

        def row() -> dict[str, Any]:
            return {
                "label": "PASS",
                "status": "likely_true",
                "score": 4,
                "reasonBullets": ["old"],
                "summary": "old",
                "topEvidence": [],
                "topConcerns": [],
                "evidenceQuestion": None,
            }

        report: dict[str, Any] = {
            "finalVerdict": "UNCERTAIN",
            "finalVerdictReasonBullets": ["claim-derived reason"],
            "trackScores": {
                "employment": row(),
                "education": row(),
                "roleCredibility": row(),
                "communicationClarity": row(),
                "jobDescriptionScore": row(),
                "identity": row(),
                "liveness": row(),
            },
        }
        touched = apply_scorecard_projection(report, projection, ["Screen recording analysis: AI tool in use."])
        assert sorted(touched) == ["employment", "jobDescriptionScore", "roleCredibility"]
        assert report["trackScores"]["roleCredibility"]["summary"] == "Vague on cloud infra."
        assert report["trackScores"]["roleCredibility"]["topConcerns"] == [
            "A real owner would name IAM; holding at UNCERTAIN."
        ]
        assert report["trackScores"]["employment"]["topEvidence"] == ["we used SQS"]
        assert report["trackScores"]["employment"]["topConcerns"] == []
        assert report["trackScores"]["education"]["summary"] == "old"
        assert report["trackScores"]["identity"]["summary"] == "old"
        assert report["finalVerdictReasonBullets"] == [
            "Screen recording analysis: AI tool in use.",
            "Role credibility thin on cloud infra — One concern on role credibility — reviewer check.",
        ]

    def test_falls_back_to_fraud_one_liner_for_real_card_without_headline(self):
        sc = scorecard(
            overview={"result": "REAL", "headline_reason": "", "candidate_summary_bullets": ["a", "b"]},
            top_cards={"fraud_assessment": {"severity_label": "REAL", "one_line": "Strong on X and Y."}},
        )
        assert project_scorecard(sc)["recommendationReason"] == "Strong on X and Y."
        assert project_scorecard(sc)["narrative"]["keyConcerns"] == []

    def test_projection_fallback_chains(self):
        # no headline, no third bullet, no one-liner → reviewer_notes
        assert project_scorecard({"reviewer_notes": " Briefing. "})["recommendationReason"] == "Briefing."
        # key concerns: concerns_list, else the chips, else the fraud observations
        chips = project_scorecard(
            {
                "key_concerns_chips": ["Thin on cloud", "  "],
                "top_cards": {"fraud_assessment": {"concerns": [{"observation": "obs"}]}},
            }
        )
        assert chips["narrative"]["keyConcerns"] == ["Thin on cloud"]
        obs = project_scorecard({"top_cards": {"fraud_assessment": {"concerns": [{"observation": " obs "}, {}]}}})
        assert obs["narrative"]["keyConcerns"] == ["obs"]
        # an empty recommendation leaves the report's reason bullets untouched
        report = {"finalVerdictReasonBullets": ["keep"], "trackScores": {}}
        assert apply_scorecard_projection(report, project_scorecard({}), ["lead"]) == []
        assert report["finalVerdictReasonBullets"] == ["keep"]

    def test_category_mapping(self):
        assert SCORECARD_CATEGORY_TO_DIMENSION == {
            "employment": "employment",
            "education": "education",
            "role_credibility": "roleCredibility",
            "communication_clarity": "communicationClarity",
            "job_specific_fit": "jobDescriptionScore",
        }


# ── INCOMPLETE short-circuit tiers (M5TieredRules) ──────────────────────────


class TestIncompleteShortCircuitTiers:
    def test_skipped_tier_never_wins_and_incomplete_outranks_everything(self):
        assert max_severity(["SKIPPED", "SKIPPED"]) == "REAL"
        assert max_severity(["INCOMPLETE", "SKIPPED", "SKIPPED"]) == "INCOMPLETE"
        combined = combine_tiers(
            [
                {"tier": "tier1", "verdict": "INCOMPLETE", "trigger": "D1", "rule": "D1", "latencyMs": 0},
                skipped_tier("tier2", "Tier 1 INCOMPLETE"),
                skipped_tier("tier3", "Tier 1 INCOMPLETE"),
            ]
        )
        assert combined["finalVerdict"] == "INCOMPLETE"
        assert combined["routingDecision"] == "followupInterview"
        assert combined["finalTier"] == "tier1"
        assert combined["finalTrigger"] == (
            "[tier1:INCOMPLETE] D1 | [tier2:SKIPPED] skipped: Tier 1 INCOMPLETE | "
            "[tier3:SKIPPED] skipped: Tier 1 INCOMPLETE"
        )
        assert skipped_tier("tier2", "x") == {
            "tier": "tier2",
            "verdict": "SKIPPED",
            "trigger": "skipped: x",
            "rule": None,
            "latencyMs": 0,
        }

    def test_skipped_severity(self):
        assert VERDICT_SEVERITY["SKIPPED"] == -1 == VERDICT_SEVERITY["ERROR"]
        assert VERDICT_SEVERITY == {
            "INCOMPLETE": 4,
            "FAKE": 3,
            "UNCERTAIN": 2,
            "REAL": 1,
            "CLEAN": 0,
            "ERROR": -1,
            "SKIPPED": -1,
        }
