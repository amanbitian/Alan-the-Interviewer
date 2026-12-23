"""Tests for the M1 plan normalisers, the domain candidate_context and the
deterministic resume/claim normalisers.

Ported from vetting_engine test/server/unit/services/alan/M1V10Plan.test.ts and
DomainInterview.test.ts (the parts covering these modules), plus cases derived
from the TS logic of TuringResumeNormalizer / ClaimNormalizer / PlanGenerator.
Tests that need `types.plan` (PlanSchema) skip until that module exists.
"""
from __future__ import annotations

import copy

import pytest

from buddy.services.buddy.brain.domain_candidate_context import (
    candidate_context_paragraph,
    domain_candidate_context,
)
from buddy.services.buddy.brain.m1_domain_normalizer import (
    DOMAIN_CLOSING_MESSAGE_DEFAULT,
    canonical_domain_stage_id,
    is_domain_plan_shape,
    normalize_domain_plan,
)
from buddy.services.buddy.brain.m1_v10_normalizer import (
    CANDIDATE_ADDENDUM_DEFAULT,
    CLOSING_MESSAGE_DEFAULT,
    OPENING_STAGE_DEFAULT_PRIMARY,
    branches_to_record,
    is_v10_plan_shape,
    normalize_v10_plan,
)


def _plan_types():
    return pytest.importorskip("buddy.services.buddy.brain.types.plan")


# ── M1 v10 ────────────────────────────────────────────────────────────────────


def v10_response(**overrides):
    base = {
        "candidateName": "Alex Rivera",
        "role": "Credit Analyst",
        "rationale": "Two differentiated credit roles plus a named thesis.",
        "candidateAddendum": {
            "stageId": "candidateAddendum",
            "primaryQuestion": "Before we finish, is there anything you would like to add?",
        },
        "closingMessage": "Thanks for your time today.",
        "stages": [
            {
                "stageId": "opening",
                "stageLabel": "Welcome",
                "stageType": "openingClosing",
                "targetClaim": None,
                "depthBudget": 0,
                "skippable": False,
                "primaryQuestion": "Hi Alex, thanks for joining me today. Where are you joining us from today?",
                "branches": [{"key": "ifEvasive", "question": "Which city are you in?"}],
            },
            {
                "stageId": "education",
                "stageLabel": "Education",
                "stageType": "substantive",
                "targetClaim": "BSc Economics, LSE",
                "depthBudget": 1,
                "skippable": False,
                "primaryQuestion": "Your thesis looked at sovereign spreads — what did you set out to test?",
                "branches": [
                    {"key": "ifTooGeneric", "question": "Which dataset did you use?"},
                    {"key": "ifKnowledgeThin", "question": "How did you handle outliers?"},
                ],
            },
            {
                "stageId": "employment0",
                "stageLabel": "JPMorgan Chase",
                "stageType": "substantive",
                "targetClaim": "Underwrote 30+ transactions",
                "depthBudget": 4,
                "skippable": False,
                "primaryQuestion": "You've underwritten more than 30 transactions at JPMorgan. Could you walk me "
                "through one that best shows how you assessed the credit?",
                "branches": [
                    {"key": "ifOwnershipUnclear", "question": "Which part did you own?"},
                    {"key": "ifMetricUnverified", "question": "How was the 30 counted?"},
                ],
            },
            {
                "stageId": "closing",
                "stageLabel": "Wrap-up",
                "stageType": "openingClosing",
                "targetClaim": None,
                "depthBudget": 0,
                "skippable": False,
                "primaryQuestion": None,
                "branches": [],
            },
        ],
    }
    base.update(overrides)
    return base


def legacy_response():
    return {
        "candidateName": "Alex Rivera",
        "role": "Credit Analyst",
        "openingMessage": "Hey Alex, thanks for jumping on this call.",
        "closingMessage": "Thanks so much, Alex.",
        "stages": [
            {
                "stageId": "opening",
                "stageLabel": "Welcome",
                "stageType": "openingClosing",
                "targetClaim": None,
                "depthBudget": 0,
                "primaryQuestion": "Could you confirm the city you're currently based in?",
                "branches": {"ifEvasive": "Which city are you in?"},
            },
            {
                "stageId": "closing",
                "stageLabel": "Wrap-up",
                "stageType": "openingClosing",
                "targetClaim": None,
                "depthBudget": 0,
                "primaryQuestion": "Anything you would like to add before we close?",
                "branches": {},
            },
        ],
    }


class TestBranchesToRecord:
    def test_converts_v10_array(self):
        assert branches_to_record(
            [
                {"key": "ifTooGeneric", "question": "One concrete example?"},
                {"key": "ifEvasive", "question": "A non-confidential version?"},
            ]
        ) == {"ifTooGeneric": "One concrete example?", "ifEvasive": "A non-confidential version?"}

    def test_passes_record_through(self):
        record = {"ifTooGeneric": "One concrete example?"}
        assert branches_to_record(record) == record

    def test_empty_for_null_and_scalars(self):
        assert branches_to_record(None) == {}
        assert branches_to_record("ifTooGeneric") == {}
        assert branches_to_record(42) == {}

    def test_drops_unknown_keys(self):
        assert branches_to_record(
            [
                {"key": "ifTooGeneric", "question": "One concrete example?"},
                {"key": "ifDepartureUnclear", "question": "Invented key"},
            ]
        ) == {"ifTooGeneric": "One concrete example?"}

    def test_drops_empty_questions(self):
        assert branches_to_record(
            [
                {"key": "ifTooGeneric", "question": ""},
                {"key": "ifEvasive", "question": "   "},
                {"key": "ifKnowledgeThin", "question": "Which decision was yours?"},
            ]
        ) == {"ifKnowledgeThin": "Which decision was yours?"}

    def test_preserves_nested_shape(self):
        value = {
            "ifTooGeneric": {
                "question": "One concrete example?",
                "branches": {"ifOwnershipUnclear": "Which part was yours?"},
            }
        }
        assert branches_to_record(value) == value

    def test_flattens_depth3_and_array_nested(self):
        assert branches_to_record(
            [
                {
                    "key": "ifTooGeneric",
                    "question": "Q1",
                    "branches": [
                        {"key": "ifEvasive", "question": "Q2", "branches": {"ifEvasive": "Q3"}},
                        {"key": "ifBogus", "question": "dropped"},
                    ],
                }
            ]
        ) == {"ifTooGeneric": {"question": "Q1", "branches": {"ifEvasive": "Q2"}}}

    def test_domain_keys_are_known(self):
        assert branches_to_record({"ifInsufficient": "a", "ifWorkflowFragmented": "b", "ifVerificationSubjective": "c"}) == {
            "ifInsufficient": "a",
            "ifWorkflowFragmented": "b",
            "ifVerificationSubjective": "c",
        }


class TestIsV10PlanShape:
    def test_top_level_addendum(self):
        assert is_v10_plan_shape(v10_response()) is True

    def test_branches_array(self):
        plan = v10_response()
        del plan["candidateAddendum"]
        assert is_v10_plan_shape(plan) is True

    def test_null_closing_question_and_no_opening_message(self):
        plan = v10_response()
        del plan["candidateAddendum"]
        for stage in plan["stages"]:
            stage["branches"] = {}
        assert is_v10_plan_shape(plan) is True

    def test_not_pv2(self):
        assert is_v10_plan_shape(legacy_response()) is False

    def test_not_non_objects(self):
        assert is_v10_plan_shape(None) is False
        assert is_v10_plan_shape([]) is False


class TestNormalizeV10Plan:
    def test_folds_addendum_before_closing(self):
        plan = normalize_v10_plan(v10_response())
        ids = [s["stageId"] for s in plan["stages"]]
        assert ids == ["opening", "education", "employment0", "candidateAddendum", "closing"]
        assert "candidateAddendum" not in plan
        addendum = plan["stages"][3]
        assert addendum["stageType"] == "substantive"
        assert addendum["depthBudget"] == 0
        assert addendum["primaryQuestion"] == "Before we finish, is there anything you would like to add?"
        assert addendum["skippable"] is False

    def test_default_addendum_wording(self):
        plan = normalize_v10_plan(
            v10_response(candidateAddendum={"stageId": "candidateAddendum", "primaryQuestion": ""})
        )
        assert plan["stages"][3]["primaryQuestion"] == CANDIDATE_ADDENDUM_DEFAULT

    def test_appends_addendum_when_no_closing(self):
        source = v10_response()
        source["stages"] = [s for s in source["stages"] if s["stageId"] != "closing"]
        plan = normalize_v10_plan(source)
        assert plan["stages"][-1]["stageId"] == "candidateAddendum"

    def test_does_not_fill_null_closing_question(self):
        plan = normalize_v10_plan(v10_response())
        closing = next(s for s in plan["stages"] if s["stageId"] == "closing")
        assert closing["primaryQuestion"] is None

    def test_does_not_invent_opening_message(self):
        assert "openingMessage" not in normalize_v10_plan(v10_response())

    def test_fills_empty_opening_question(self):
        source = v10_response()
        source["stages"][0]["primaryQuestion"] = ""
        plan = normalize_v10_plan(source)
        assert plan["stages"][0]["primaryQuestion"] == OPENING_STAGE_DEFAULT_PRIMARY

    def test_fills_closing_message_only_when_missing(self):
        assert normalize_v10_plan(v10_response())["closingMessage"] == "Thanks for your time today."
        source = v10_response()
        del source["closingMessage"]
        assert normalize_v10_plan(source)["closingMessage"] == CLOSING_MESSAGE_DEFAULT

    def test_converts_every_branches_array(self):
        for stage in normalize_v10_plan(v10_response())["stages"]:
            assert isinstance(stage["branches"], dict)

    def test_stamps_prompt_shape(self):
        assert normalize_v10_plan(v10_response())["promptShape"] == "v10"

    def test_returns_new_top_level_object(self):
        source = v10_response()
        plan = normalize_v10_plan(source)
        assert plan is not source
        assert "candidateAddendum" in source

    def test_non_object_passthrough(self):
        assert normalize_v10_plan(None) is None
        assert normalize_v10_plan([1]) == [1]


class TestPlanSchemaWithV10Shape:
    def test_validates_normalized_v10_plan(self):
        plan_mod = _plan_types()
        parsed = plan_mod.PlanSchema.model_validate(normalize_v10_plan(v10_response())).model_dump(mode="json")
        assert plan_mod.is_v10_plan(parsed) is True
        assert parsed.get("openingMessage") is None
        closing = next(s for s in parsed["stages"] if s["stageId"] == "closing")
        assert closing["primaryQuestion"] == ""
        assert parsed["stages"][0]["branches"] == {"ifEvasive": "Which city are you in?"}

    def test_still_rejects_non_string_evidence_objective(self):
        plan_mod = _plan_types()
        from buddy.services.buddy.brain.types._zod import safe_parse

        source = v10_response()
        source["stages"][1]["evidenceObjective"] = 42
        assert safe_parse(plan_mod.PlanSchema, normalize_v10_plan(source))["success"] is False


# ── M1 domain ─────────────────────────────────────────────────────────────────

CONTEXT = {
    "candidateName": "Priya Sharma",
    "domain": "Business Intelligence engineering",
    "application": "Apache Superset",
}


def domain_response(**overrides):
    base = {
        "planVersion": "M1_domain_v4",
        "rationale": "Weekly cohort retention dashboard from PostgreSQL fact tables.",
        "sessionMeta": {"domain": "Business Intelligence engineering", "application": "Apache Superset"},
        "stages": [
            {
                "stageId": "background_intro",
                "stageIndex": 1,
                "timeBlock": "0-5min",
                "stageType": "substantive",
                "targetClaim": "8 years in BI engineering",
                "depthBudget": 1,
                "skippable": False,
                "scopeIn": "self-intro, years in BI engineering",
                "scopeOut": "which application they use",
                "primaryQuestion": "Hey Priya — thanks for joining today. Could you walk me through your "
                "background in BI engineering?",
                "evidenceObjective": "Establish years and type of BI work.",
                "minimumSufficientEvidence": "Names a concrete BI responsibility, not a resume restatement.",
                "branches": {
                    "ifInsufficient": "Which BI systems did you own end to end?",
                    "ifEvasive": "Roughly how many years have you worked in BI?",
                },
            },
            {
                "stageId": "practical_workflow",
                "stageIndex": 6,
                "stageType": "substantive",
                "targetClaim": "Builds cohort dashboards in Superset",
                "depthBudget": 3,
                "skippable": False,
                "primaryQuestion": "Walk me through building a weekly cohort retention dashboard in Superset "
                "from PostgreSQL tables.",
                "evidenceObjective": "A complete input → execution → output walkthrough.",
                "minimumSufficientEvidence": "Names SQL Lab, a dataset and a chart, in order.",
                "branches": {
                    "ifWorkflowFragmented": {
                        "question": "How does the SQL Lab query hand off to the chart?",
                        "branches": {
                            "ifWorkflowFragmented": "What changes on the dashboard between the first and last step?"
                        },
                    },
                    "ifInsufficient": "Name one Superset feature you would use there.",
                },
            },
            {
                "stageId": "learning_new_apps",
                "stageType": "substantive",
                "primaryQuestion": "If you had never used Metabase, how would you get productive quickly?",
                "branches": {},
            },
            # Dropped by the normalizer: no question means nothing to ask.
            {"stageId": "edge_cases", "stageType": "substantive", "primaryQuestion": "   ", "branches": {}},
        ],
    }
    base.update(overrides)
    return base


class TestDomainNormalisation:
    def test_detects_domain_shape(self):
        assert is_domain_plan_shape(domain_response()) is True
        assert is_domain_plan_shape({"sessionMeta": {"domain": "a", "application": "b"}}) is True
        assert is_domain_plan_shape({"stages": [{"stageId": "verifying_correctness"}]}) is True
        assert is_domain_plan_shape({"planVersion": "m1-domain-v5"}) is True
        assert (
            is_domain_plan_shape(
                {"candidateName": "Alex", "stages": [{"stageId": "employment0"}, {"stageId": "closing"}]}
            )
            is False
        )
        assert is_domain_plan_shape(None) is False

    def test_canonicalises_stage_ids(self):
        assert canonical_domain_stage_id("practical_workflow") == "practical_workflow"
        assert canonical_domain_stage_id("practicalWorkflow") == "practical_workflow"
        assert canonical_domain_stage_id(" practicalWorkflow ") == "practical_workflow"
        assert canonical_domain_stage_id("employment0") is None
        assert canonical_domain_stage_id(5) is None

    def test_fills_fields_the_prompt_does_not_emit(self):
        plan = normalize_domain_plan(domain_response(), CONTEXT)
        assert plan["candidateName"] == "Priya Sharma"
        assert "Apache Superset" in plan["role"]
        assert plan["role"] == "Business Intelligence engineering · Apache Superset"
        assert plan["closingMessage"] == DOMAIN_CLOSING_MESSAGE_DEFAULT
        assert "openingMessage" not in plan
        assert plan["stages"][0]["stageLabel"] == "Background"
        assert plan["promptShape"] == "domain"

    def test_keeps_evidence_bar(self):
        stage = normalize_domain_plan(domain_response(), CONTEXT)["stages"][0]
        assert "resume restatement" in stage["minimumSufficientEvidence"]
        assert "Establish years" in stage["evidenceObjective"]
        assert "which application" in stage["scopeOut"]

    def test_drops_questionless_stages_and_defaults_skippable(self):
        plan = normalize_domain_plan(domain_response(), CONTEXT)
        assert [s["stageId"] for s in plan["stages"]] == [
            "background_intro",
            "practical_workflow",
            "learning_new_apps",
        ]
        assert plan["stages"][2]["skippable"] is True
        assert plan["stages"][1]["skippable"] is False

    def test_clamps_depth_budget(self):
        response = domain_response()
        response["stages"][0]["depthBudget"] = 9
        response["stages"][1]["depthBudget"] = "2"
        response["stages"][2]["depthBudget"] = "abc"
        plan = normalize_domain_plan(response, CONTEXT)
        assert plan["stages"][0]["depthBudget"] == 3
        assert plan["stages"][1]["depthBudget"] == 2
        assert plan["stages"][2]["depthBudget"] == 1

    def test_clamp_rounds_half_up(self):
        response = domain_response()
        response["stages"][0]["depthBudget"] = 0.5
        response["stages"][1]["depthBudget"] = 1.5
        response["stages"][2]["depthBudget"] = -4
        plan = normalize_domain_plan(response, CONTEXT)
        assert [s["depthBudget"] for s in plan["stages"]] == [1, 2, 0]

    def test_session_meta_single_app(self):
        plan = normalize_domain_plan(domain_response(), CONTEXT)
        assert plan["sessionMeta"] == {
            "domain": "Business Intelligence engineering",
            "application": "Apache Superset",
            "applications": ["Apache Superset"],
        }

    def test_primary_question_from_specific_variant(self):
        plan = normalize_domain_plan(
            {
                "stages": [
                    {
                        "stageId": "practicalWorkflow",
                        "primaryQuestionSpecific": "Walk me through it in Superset.",
                        "primaryQuestionGeneric": 42,
                    }
                ]
            },
            CONTEXT,
        )
        stage = plan["stages"][0]
        assert stage["stageId"] == "practical_workflow"
        assert stage["primaryQuestion"] == "Walk me through it in Superset."
        assert stage["primaryQuestionSpecific"] == "Walk me through it in Superset."
        assert "primaryQuestionGeneric" not in stage
        assert stage["depthTier"] == "handsOn"
        assert stage["targetClaim"] is None
        assert stage["toolSlots"] == []
        assert stage["resumeAlternatives"] == []
        assert stage["jdSiblingTools"] == []

    def test_tool_slots_collapse(self):
        plan = normalize_domain_plan(
            {
                "stages": [
                    {
                        "stageId": "background_intro",
                        "primaryQuestion": "Q",
                        "toolSlot": "Apache Superset",
                        "toolSlots": [
                            {"jobTool": "apache superset"},
                            {"jobTool": " dbt ", "role": "tertiary"},
                            {"jobTool": ""},
                            "Airflow",
                        ],
                        "depthTier": "hands_on",
                        "resumeAlternatives": ["Power BI", " Power BI ", 3, ""],
                    }
                ]
            },
            CONTEXT,
        )
        stage = plan["stages"][0]
        assert "toolSlot" not in stage
        assert stage["toolSlots"] == [
            {"jobTool": "Apache Superset", "role": "primary"},
            {"jobTool": "dbt", "role": "tertiary"},
            {"jobTool": "Airflow", "role": "secondary"},
        ]
        assert stage["depthTier"] == "handsOn"
        assert stage["resumeAlternatives"] == ["Power BI"]

    def test_off_script_stage_ids_kept_or_generated(self):
        plan = normalize_domain_plan(
            {"stages": [{"stageId": "my_custom_stage", "primaryQuestion": "Q1"}, {"primaryQuestion": "Q2"}]},
            CONTEXT,
        )
        assert [s["stageId"] for s in plan["stages"]] == ["my_custom_stage", "domainStage1"]
        assert plan["stages"][0]["stageLabel"] == "My Custom Stage"
        assert plan["stages"][1]["stageLabel"] == "Domain Stage1"

    def test_seeds_applications_from_config(self):
        plan = normalize_domain_plan(
            {
                "sessionMeta": {"domain": "BI engineering", "application": "Superset"},
                "stages": [{"stageId": "background_intro", "primaryQuestion": "Tell me about your background."}],
            },
            {**CONTEXT, "applications": ["Superset", "dbt", "Airflow"]},
        )
        assert plan["sessionMeta"]["applications"] == ["Superset", "dbt", "Airflow"]
        assert plan["sessionMeta"]["application"] == "Superset"

    def test_m1_anchor_set_wins(self):
        plan = normalize_domain_plan(
            {
                "sessionMeta": {
                    "domain": "BI engineering",
                    "application": "Superset",
                    "applications": ["Superset", "Power BI"],
                },
                "stages": [{"stageId": "background_intro", "primaryQuestion": "Background?"}],
            },
            {**CONTEXT, "applications": ["Superset", "dbt"]},
        )
        assert plan["sessionMeta"]["applications"] == ["Superset", "Power BI"]

    def test_primary_application_prepended(self):
        plan = normalize_domain_plan(
            {
                "sessionMeta": {"domain": "BI", "application": "Superset", "applications": ["dbt"]},
                "stages": [],
            },
            CONTEXT,
        )
        assert plan["sessionMeta"]["applications"] == ["Superset", "dbt"]

    def test_passes_plan_schema(self):
        plan_mod = _plan_types()
        parsed = plan_mod.PlanSchema.model_validate(normalize_domain_plan(domain_response(), CONTEXT)).model_dump(
            mode="json"
        )
        assert plan_mod.is_domain_plan(parsed) is True
        stage = next(s for s in parsed["stages"] if s["stageId"] == "practical_workflow")
        assert stage["depthBudget"] == 3


# ── domain candidate_context ──────────────────────────────────────────────────

CLAIMS = {
    "candidateName": "Maya Kongwa",
    "appliedRole": "general",
    "employment": [
        {"title": "Senior FP&A Analyst", "company": "Northstar Software", "startDate": "2022-01", "endDate": None}
    ],
    "education": [{"degree": "Business Analytics", "institution": "University of Washington"}],
}

RAW_PROFILE = {
    "resumeUrl": "https://example.invalid/resume.pdf",
    "linkedinUrl": "https://example.invalid/in/maya",
    "roleApplied": "general",
    "parsedResume": {
        "skills": ["FP&A", "Oracle Manufacturing", "NetSuite", "Anaplan", "SQL"],
        "summary": "Finance and FP&A professional. Hands-on with Oracle Manufacturing.",
        "experiences": [{"description": "Use Oracle Manufacturing as the primary application."}],
    },
}


class TestDomainCandidateContext:
    def test_sends_tool_bearing_fields(self):
        r = domain_candidate_context(RAW_PROFILE, CLAIMS)
        assert r["source"] == "parsedResume"
        for tool in ("Oracle Manufacturing", "NetSuite", "Anaplan"):
            assert tool in r["text"]

    def test_projection_is_compact_js_json(self):
        r = domain_candidate_context(RAW_PROFILE, CLAIMS)
        assert r["text"] == (
            '{"skills":["FP&A","Oracle Manufacturing","NetSuite","Anaplan","SQL"],'
            '"experiences":[{"description":"Use Oracle Manufacturing as the primary application."}],'
            '"accomplishment_projects":[],'
            '"summary":"Finance and FP&A professional. Hands-on with Oracle Manufacturing."}'
        )

    def test_paragraph_fallback_without_snapshot(self):
        r = domain_candidate_context(None, CLAIMS)
        assert r["source"] == "paragraph"
        assert "Senior FP&A Analyst at Northstar Software" in r["text"]
        assert "University of Washington" in r["text"]
        assert "Oracle Manufacturing" not in r["text"]

    def test_empty_snapshot_is_no_snapshot(self):
        assert domain_candidate_context({}, CLAIMS)["source"] == "paragraph"

    def test_drops_pii_and_label_fields(self):
        noisy = {
            **RAW_PROFILE,
            "personal_emails": ["maya@example.invalid"],
            "industry": "Software",
            "current_seniority": "Senior",
            "key_tasks": ["variance analysis"],
            "rawText": "x" * 45_000,
        }
        text = domain_candidate_context(noisy, CLAIMS)["text"]
        assert "Oracle Manufacturing" in text
        assert "maya@example.invalid" not in text
        assert "current_seniority" not in text
        assert "xxxxx" not in text
        assert len(text) < 40_000

    def test_keeps_plain_skills(self):
        r = domain_candidate_context({"parsedResume": {"skills": ["Oracle Manufacturing", "NetSuite"]}}, CLAIMS)
        assert r["source"] == "parsedResume"
        assert "Oracle Manufacturing" in r["text"]

    def test_oversized_falls_back(self):
        r = domain_candidate_context({"parsedResume": {"summary": "y" * 45_000}}, CLAIMS)
        assert r["source"] == "paragraph"

    def test_no_tool_bearing_field_falls_back(self):
        r = domain_candidate_context({"parsedResume": {"city": "Seattle", "industry": "Software"}}, CLAIMS)
        assert r["source"] == "paragraph"

    def test_unserialisable_profile_falls_back(self):
        circular: dict = {"roleApplied": "general"}
        circular["self"] = circular
        assert domain_candidate_context(circular, CLAIMS)["source"] == "paragraph"
        parsed: dict = {"skills": ["a"]}
        parsed["loop"] = parsed
        parsed["summary"] = parsed
        assert domain_candidate_context({"parsedResume": parsed}, CLAIMS)["source"] == "paragraph"

    def test_paragraph_shape(self):
        assert candidate_context_paragraph(CLAIMS) == (
            "Applied role: general. Recent roles: Senior FP&A Analyst at Northstar Software "
            "(2022-01 – present). Education: Business Analytics, University of Washington."
        )
        assert candidate_context_paragraph({}) is None


# ── TuringResumeNormalizer ────────────────────────────────────────────────────


def _turing_profile():
    return {
        "roleApplied": "Credit Analyst",
        "applicationData": {"fullName": "App Name", "summary": "App summary"},
        "parsedResume": {
            "first_name": "Alex",
            "last_name": "Rivera",
            "city": "London",
            "state": " ",
            "country_full_name": "United Kingdom",
            "headline": "Credit analyst",
            "experiences": [
                {
                    "company": "JPMorgan",
                    "title": "Senior Credit Analyst",
                    "starts_at": {"year": 2021, "month": 3},
                    "ends_at": None,
                    "employment_type": "Full-time",
                    "description": "Underwrote 30+ transactions",
                },
                {
                    "company": "Barclays",
                    "title": "Junior Analyst",
                    "starts_at": {"year": "2018", "month": "7"},
                    "ends_at": {"year": 2021},
                    "employment_type": "Contract",
                },
            ],
            "education": [
                {
                    "school": "LSE",
                    "degree_name": "BSc",
                    "field_of_study": "Economics",
                    "starts_at": {"year": 2014},
                    "ends_at": {"year": 2017},
                }
            ],
            "certifications": [{"name": "CFA Level I", "display_source": "CFA Institute", "starts_at": {"year": 2019}}],
        },
    }


class TestTuringResumeNormalizer:
    def _normalize(self, raw):
        mod = pytest.importorskip("buddy.services.buddy.brain.turing_resume_normalizer")
        return mod.TuringResumeNormalizer().normalize(raw)

    def test_returns_none_without_structured_entries(self):
        assert self._normalize({}) is None
        assert self._normalize({"parsedResume": {"full_name": "X"}}) is None
        assert self._normalize({"parsedResume": "not an object"}) is None

    def test_full_normalisation(self):
        out = self._normalize(_turing_profile())
        claims = out["claimsJson"]
        assert claims["candidateName"] == "Alex Rivera"
        assert claims["appliedRole"] == "Credit Analyst"
        assert claims["identity"]["currentLocation"] == "London, United Kingdom"
        # Most recent role (index 0) ends 'present' → still employed.
        assert claims["identity"]["currentRoleStatus"] == "employed"
        assert claims["summary"] == "App summary"
        assert claims["headline"] == "Credit analyst"

        emp0, emp1 = claims["employment"]
        assert emp0["startDate"] == "2021-03" and emp0["endDate"] == "present"
        assert emp0["employmentType"] == "fullTime"
        assert emp0["seniorityLevel"] == "senior"
        assert emp0["importance"] == "high"
        assert emp0["keyResponsibilities"] == "Underwrote 30+ transactions"
        assert emp1["startDate"] == "2018-07" and emp1["endDate"] == "2021"
        assert emp1["employmentType"] == "contract"
        assert emp1["seniorityLevel"] == "junior"
        assert emp1["importance"] == "medium"

        edu = claims["education"][0]
        assert edu["institution"] == "LSE" and edu["startYear"] == 2014 and edu["endYear"] == 2017
        assert claims["credentials"] == [{"name": "CFA Level I", "issuer": "CFA Institute", "year": 2019}]

        llm = out["llmShapeClaims"]
        assert [c["claim_id"] for c in llm] == [
            "clm_employment_01",
            "clm_employment_02",
            "clm_education_01",
            "clm_credential_01",
        ]
        assert llm[0]["claim_text"] == "Senior Credit Analyst at JPMorgan (2021-03 – present)"
        assert llm[0]["category"] == "employment"
        assert llm[2]["claim_text"] == "BSc in Economics at LSE"
        assert llm[3]["claim_text"] == "CFA Level I (CFA Institute)"

        nodes = out["llmShapeTimelineNodes"]
        assert nodes == [
            {
                "node_id": "node_employment_01",
                "type": "employment",
                "label": "Senior Credit Analyst at JPMorgan",
                "start_date": "2021-03",
                "end_date": "present",
            },
            {
                "node_id": "node_employment_02",
                "type": "employment",
                "label": "Junior Analyst at Barclays",
                "start_date": "2018-07",
                "end_date": "2021",
            },
            {
                "node_id": "node_education_01",
                "type": "education",
                "label": "BSc at LSE",
                "start_date": "2014-01",
                "end_date": "2017-12",
            },
        ]

    def test_between_roles_and_name_fallbacks(self):
        raw = _turing_profile()
        pr = raw["parsedResume"]
        pr["experiences"][0]["ends_at"] = {"year": 2024, "month": 1}
        del pr["first_name"], pr["last_name"]
        out = self._normalize(raw)
        assert out["claimsJson"]["identity"]["currentRoleStatus"] == "between_roles"
        assert out["claimsJson"]["candidateName"] == "App Name"

    def test_truncates_long_summary(self):
        raw = _turing_profile()
        raw["parsedResume"]["summary"] = "s" * 700
        out = self._normalize(raw)
        assert out["claimsJson"]["summary"] == "s" * 600 + "…"


# ── ClaimNormalizer pure helpers ──────────────────────────────────────────────


class TestClaimNormalizerHelpers:
    @pytest.fixture()
    def mod(self):
        return pytest.importorskip("buddy.services.buddy.brain.claim_normalizer")

    def test_title_rank(self, mod):
        assert mod._title_rank(None) == 0
        assert mod._title_rank("CTO") == 8
        assert mod._title_rank("Engineering Manager") == 5
        assert mod._title_rank("Sr. Engineer") == 4
        assert mod._title_rank("Software Engineer") == 3
        assert mod._title_rank("Intern") == 1

    def test_seniority_changes(self, mod):
        changes = mod._detect_seniority_changes(
            [
                {"company": "C", "title": "Director", "startDate": "2022-01"},
                {"company": "A", "title": "Intern", "startDate": "2015-01"},
                {"company": "B", "title": "Senior Engineer", "startDate": "2018-01"},
            ]
        )
        assert changes == [
            {"kind": "TITLE_JUMP", "fromCompany": "A", "fromTitle": "Intern", "toCompany": "B", "toTitle": "Senior Engineer"}
        ]
        regress = mod._detect_seniority_changes(
            [
                {"company": "A", "title": "VP Sales", "startDate": "2015-01"},
                {"company": "B", "title": "Account Manager", "startDate": "2018-01"},
            ]
        )
        assert regress[0]["kind"] == "TITLE_REGRESSION"
        assert mod._detect_seniority_changes([{"company": "A", "title": "X", "startDate": None}]) == []

    def test_legacy_type_mapping(self, mod):
        assert mod._map_legacy_type_to_chr_rule("employment_overlap") == "CHR-001"
        assert mod._map_legacy_type_to_chr_rule("concurrent_multi_employment") == "CHR-001"
        assert mod._map_legacy_type_to_chr_rule("concurrent_present_employment") == "CHR-012"
        assert mod._map_legacy_type_to_chr_rule("nope") is None

    def test_field_helpers(self, mod):
        assert mod._string_field({"a": "", "b": "x"}, "a", "b") == "x"
        assert mod._string_field(None, "a") is None
        assert mod._number_field({"y": "2019"}, "y") == 2019
        assert mod._number_field({"y": "2019\n"}, "y") is None
        assert mod._number_field({"y": True}, "y") is None
        assert mod._claim_importance("bogus") == "medium"

    def test_name_from_raw_profile(self, mod):
        assert mod._name_from_raw_profile({"parsedResume": {"first_name": "A", "last_name": ""}}) == "A"
        assert mod._name_from_raw_profile({"applicationData": {"fullName": "B C"}}) == "B C"
        assert mod._name_from_raw_profile(None) is None


# ── PlanGenerator pure helpers ────────────────────────────────────────────────


class TestPlanGeneratorHelpers:
    @pytest.fixture()
    def mod(self):
        _plan_types()
        return pytest.importorskip("buddy.services.buddy.brain.plan_generator")

    def test_token_budget(self, mod):
        assert mod._plan_token_budget(None) == {"first": 24_000, "retry": 32_000}
        assert mod._plan_token_budget("gpt-4o-mini") == {"first": 12_000, "retry": 12_000}
        assert mod._plan_token_budget("Claude-3-5-sonnet") == {"first": 8_192, "retry": 8_192}
        assert mod._plan_token_budget("claude-3-opus") == {"first": 4_096, "retry": 4_096}
        assert mod._plan_token_budget("gpt-4.1") == {"first": 24_000, "retry": 24_000}
        assert mod._plan_token_budget("qwen2.5:14b") == {"first": 24_000, "retry": 32_000}

    def test_first_name(self, mod):
        assert mod._first_name("  Priya  Sharma ") == "Priya"
        assert mod._first_name(None) is None
        assert mod._first_name("   ") is None

    def test_skim_coverage(self, mod):
        long = "x" * 25
        claims = {
            "employment": [
                {"company": "A", "description": long},
                {"company": "B", "description": long},
                {"company": "C", "keyResponsibilities": long},
            ]
        }
        deep_ab = {
            "stages": [
                {"stageId": "employment0", "targetClaim": "a"},
                {"stageId": "employment1", "targetClaim": "B"},
            ]
        }
        assert mod._skim_coverage_ok(deep_ab, claims) is False
        with_skim = copy.deepcopy(deep_ab)
        with_skim["stages"].append({"stageId": "employmentSkim0", "targetClaim": None})
        assert mod._skim_coverage_ok(with_skim, claims) is True
        claims["employment"][2]["keyResponsibilities"] = "short"
        assert mod._skim_coverage_ok(deep_ab, claims) is True
        assert mod._skim_coverage_ok({"stages": []}, {"employment": claims["employment"][:2]}) is True

    def test_metric_claims_and_user_message(self, mod):
        gen = mod.PlanGenerator(brain=object(), prompt_store=object())
        claims = {
            "candidateName": "Alex",
            "employment": [
                {"company": "A", "description": "Grew revenue 30% across 5 markets"},
                {"company": None, "keyResponsibilities": "Served 10k users"},
                {"company": "C", "description": "Led the team"},
            ],
            "seniorityChanges": [
                {"kind": "TITLE_JUMP", "fromTitle": "Intern", "fromCompany": None, "toTitle": "Lead", "toCompany": "B"}
            ],
        }
        assert gen._extract_metric_claims(claims) == [
            {"company": "A", "text": "Grew revenue 30% across 5 markets"},
            {"company": None, "text": "Served 10k users"},
        ]
        msg = gen._build_user_message(
            claims,
            [{"rule": "CHR-002", "severity": "high", "description": "gap", "note": "8 months"}],
            "  ",
            " JD text ",
            "remember",
        )
        assert "- [HIGH] CHR-002: gap (8 months)" in msg
        assert "- unknown: Served 10k users" in msg
        assert "- TITLE_JUMP: Intern at ? → Lead at B" in msg
        assert "ROLE OVERLAY" not in msg
        assert "\nJOB DESCRIPTION:\nJD text" in msg
        assert "REMINDER (this is a retry):\nremember" in msg
        assert msg.endswith("\nGenerate the full plan now. Output ONLY JSON.")
        clean = gen._build_user_message({"employment": []}, [], None, None)
        assert "TIMELINE ARITHMETIC: clean (no flagged gaps or overlaps)" in clean
