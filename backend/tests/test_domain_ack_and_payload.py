"""Port of the 'domain acknowledgement planner' and 'M4 domain payload
adaptation' blocks of test/server/unit/services/alan/DomainInterview.test.ts
(the rest of that file covers modules owned by other porters)."""
from buddy.services.buddy.brain.domain_ack_planner import plan_domain_ack
from buddy.services.buddy.brain.domain_evaluator_payload import adapt_domain_evaluator_payload


def test_never_repeats_connector_across_consecutive_turns():
    for turn in range(12):
        a = plan_domain_ack({"stageId": "app_capabilities", "stageIdx": turn, "globalFollowupCount": 0})
        b = plan_domain_ack({"stageId": "app_capabilities", "stageIdx": turn + 1, "globalFollowupCount": 0})
        assert a["availableConnectors"][0] != b["availableConnectors"][0]


def test_mixes_shapes():
    shapes = [
        plan_domain_ack({"stageId": "input_output", "stageIdx": i, "globalFollowupCount": 0})["preferredAckShape"]
        for i in range(24)
    ]
    assert len(set(shapes)) > 2
    assert "skip" in shapes


def test_forces_connector_on_background_intro():
    d = plan_domain_ack({"stageId": "background_intro", "stageIdx": 2, "globalFollowupCount": 5})
    assert d["preferredAckShape"] == "connector"


def test_rekeys_ack():
    out = adapt_domain_evaluator_payload(
        {
            "chosenShape": "connector",
            "ack": "Got it — eight years across Superset and dbt.",
            "acknowledgement": None,
            "classification": "specific",
        }
    )
    assert out["acknowledgement"] == "Got it — eight years across Superset and dbt."


def test_skip_turn_becomes_none():
    out = adapt_domain_evaluator_payload({"chosenShape": "skip", "ack": "", "acknowledgement": None})
    assert out["acknowledgement"] is None


def test_leaves_correct_payload_alone():
    out = adapt_domain_evaluator_payload({"acknowledgement": "Right.", "ack": "ignored"})
    assert out["acknowledgement"] == "Right."


def test_domain_followup_detects_repeated_question_after_acknowledgement():
    from buddy.services.buddy.brain.brain_orchestrator import _repeats_domain_followup

    previous = ["That helps. Can you name a specific pandas function you use for data cleaning?"]
    assert _repeats_domain_followup("Can you name a specific Pandas function you use for data cleaning?", previous)
    assert not _repeats_domain_followup("How do you check that the cleaned data is complete?", previous)


def test_compact_domain_plan_preserves_order_budgets_and_tool_variants():
    from buddy.services.buddy.brain.compact_domain_plan import expand_domain_questions
    from buddy.services.buddy.brain.domain_interview import DOMAIN_HANDS_ON_STAGE_IDS, DOMAIN_STAGE_IDS
    from buddy.services.buddy.brain.m1_domain_normalizer import normalize_domain_plan
    from buddy.services.buddy.brain.types.plan import PlanSchema

    questions = {
        stage: {"q": f"How would you handle {stage} in [TOOL]?", "e": "Names a specific module.", "tool": 0}
        if stage in DOMAIN_HANDS_ON_STAGE_IDS else {"q": f"Could you explain {stage}?", "e": "Gives a concrete example."}
        for stage in DOMAIN_STAGE_IDS
    }
    context = {"domain": "Data science", "application": "pandas", "candidateName": "Nikhil Rao"}
    compact = expand_domain_questions(questions, ["pandas"], "Nikhil")
    assert compact is not None
    plan = PlanSchema.model_validate(normalize_domain_plan(compact, context))
    assert tuple(stage.stageId for stage in plan.stages) == DOMAIN_STAGE_IDS
    assert sum(stage.depthBudget for stage in plan.stages) == 12
    workflow = next(stage for stage in plan.stages if stage.stageId == "practical_workflow")
    assert "pandas" in workflow.primaryQuestion
    assert "${actualTool}" in workflow.primaryQuestionGeneric
    assert "ifWorkflowFragmented" in workflow.branches
    questions["practical_workflow"]["tool"] = 99
    assert expand_domain_questions(questions, ["pandas"], "Nikhil") is None
