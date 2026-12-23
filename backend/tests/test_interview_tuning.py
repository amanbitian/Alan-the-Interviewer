"""Per-challenge interview tuning: question difficulty and follow-up depth.

`alan_configuration.interview_tuning = {"difficulty", "depth"}` (see
buddy/services/buddy/brain/interview_tuning.py). Covered here:

  * reading the setting, spelling variants, and `auto` from the job description;
  * the instruction the plan writer receives, and that a challenge WITHOUT the
    setting sends exactly the message it always did;
  * depth applied in code (light / deep) as a separate follow-up map plus two
    session limits the interview brain reads back, so optional stages are
    dropped (light) or always asked (deep);
  * `depthBudget` is NEVER rewritten: on the background-screen track it is the
    stage's scoring weight, so the verdict must not depend on the depth setting.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy.services.buddy.brain import interview_tuning as it  # noqa: E402
from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator  # noqa: E402
from buddy.services.buddy.brain.domain_interview import DOMAIN_STAGE_IDS  # noqa: E402
from buddy.services.buddy.brain.plan_generator import PlanGenerator  # noqa: E402
from buddy.services.buddy.brain.scoring.m5_aggregator import depth_by_stage_from_plan  # noqa: E402

SENIOR_JD = "Senior Data Engineer. 6+ years building streaming platforms on PostgreSQL and Apache Kafka."
JUNIOR_JD = "Junior analyst, 0-2 years of experience. Training provided."
MID_JD = "Data engineer with 3-5 years of experience in SQL and Python."


# ── configuration ───────────────────────────────────────────────────────────


def test_a_challenge_without_the_setting_has_no_tuning():
    for config in (None, {}, {"embed_job_description": True}, {"interview_tuning": None}, {"interview_tuning": "hard"},
                   {"interview_tuning": {}}, {"interview_tuning": {"difficulty": "nonsense", "depth": 7}}):
        assert it.resolve_interview_tuning(config, SENIOR_JD) is None, config


@pytest.mark.parametrize("typed, canonical", [
    ("easy", "easy"), ("Easy", "easy"), (" HARD ", "hard"), ("intermediate", "intermediate"),
    ("intermidiate", "intermediate"), ("medium", "intermediate"), ("advanced", "hard"), ("junior", "easy"),
])
def test_difficulty_spellings(typed, canonical):
    tuning = it.resolve_interview_tuning({"interview_tuning": {"difficulty": typed, "depth": "standard"}}, None)
    assert tuning == {"difficulty": canonical, "depth": "standard", "source": {"difficulty": "set", "depth": "set"}}


def test_a_missing_or_unknown_half_reads_as_auto():
    tuning = it.resolve_interview_tuning({"interview_tuning": {"difficulty": "hard"}}, JUNIOR_JD)
    assert tuning["difficulty"] == "hard" and tuning["source"]["difficulty"] == "set"
    assert tuning["depth"] == "light" and tuning["source"]["depth"] == "job_description"


@pytest.mark.parametrize("jd, level", [
    (SENIOR_JD, "hard"), (JUNIOR_JD, "easy"), (MID_JD, "intermediate"),
    ("Staff engineer to own our payments platform.", "hard"),
    ("Summer internship in the analytics team.", "easy"),
    ("You will lead a team of analysts and report to the director.", "intermediate"),  # about others, not this role
    ("Sr. Data Engineer wanted.", "hard"),
    ("Lead Data Engineer for our platform team.", "hard"),
    ("Principal Engineer. Contract extendable to 2 years.", "hard"),  # a contract length is not experience
    ("Equity vests over 4 years. Senior Staff Engineer.", "hard"),
    ("Must be 18 years of age. Support staff role.", "intermediate"),  # neither an age nor "support staff"
    ("Up to 10 years of experience welcome.", "intermediate"),  # an upper bound
    ("Analyst with a minimum of 7 years in reporting.", "hard"),
    ("Backend developer, 4 years of experience with Python.", "intermediate"),
    ("You will lead projects end to end.", "intermediate"),  # "lead" as a verb is not seniority
    ("We were founded 10 years ago. Backend developer wanted.", "intermediate"),  # not an experience requirement
    ("2+ years of Kafka and 8+ years of software engineering overall.", "hard"),  # the largest minimum decides
    ("Junior role working alongside senior engineers.", "intermediate"),  # mixed signals
])
def test_auto_reads_the_level_from_the_job_description(jd, level):
    assert it.infer_level_from_job_description(jd) == level
    tuning = it.resolve_interview_tuning({"interview_tuning": {"difficulty": "auto", "depth": "auto"}}, jd)
    assert tuning["difficulty"] == level and tuning["depth"] == it.DEPTH_FOR_DIFFICULTY[level]
    assert tuning["source"] == {"difficulty": "job_description", "depth": "job_description"}


@pytest.mark.parametrize("jd", [None, "", "   "])
def test_auto_without_a_job_description_uses_the_defaults(jd):
    assert it.infer_level_from_job_description(jd) is None
    tuning = it.resolve_interview_tuning({"interview_tuning": {"difficulty": "auto", "depth": "auto"}}, jd)
    assert tuning == {"difficulty": "intermediate", "depth": "standard", "source": {"difficulty": "default", "depth": "default"}}


# ── the instruction ─────────────────────────────────────────────────────────


def test_the_instruction_names_both_settings_and_has_no_braces():
    tuning = it.resolve_interview_tuning({"interview_tuning": {"difficulty": "hard", "depth": "light"}}, None)
    block = it.tuning_instruction(tuning)
    assert block.startswith("INTERVIEW TUNING") and "HARD (senior)" in block and "LIGHT." in block
    assert "{" not in block and "}" not in block
    assert it.tuning_instruction(None) is None


def test_the_block_goes_before_the_final_output_line_of_a_domain_message():
    tuning = it.resolve_interview_tuning({"interview_tuning": {"difficulty": "easy", "depth": "deep"}}, None)
    message = '{\n  "domain": "BI"\n}\n\nGenerate the full plan now. Output ONLY JSON.'
    out = it.add_tuning_to_user_message(message, tuning)
    assert out.endswith("\n\nGenerate the full plan now. Output ONLY JSON.")
    assert json.loads(out[: out.rindex("}") + 1]) == {"domain": "BI"}
    assert out.index("INTERVIEW TUNING") > out.rindex("}")
    assert it.add_tuning_to_user_message("general message", tuning).startswith("general message\n\nINTERVIEW TUNING")
    assert it.add_tuning_to_user_message(message, None) == message


# ── depth on a plan ─────────────────────────────────────────────────────────


def stage(stage_id, budget, skippable=False, question="Q?", stage_type="substantive"):
    return {"stageId": stage_id, "stageType": stage_type, "depthBudget": budget, "skippable": skippable,
            "primaryQuestion": question}


def sample_plan():
    return {"stages": [
        stage("opening", 0, stage_type="openingClosing"),
        stage("a", 1), stage("b", 3), stage("opt1", 0, skippable=True), stage("c", 1), stage("d", 2),
        stage("opt2", 1, skippable=True), stage("e", 1), stage("f", 1), stage("g", 1), stage("h", 3),
        stage("closing", 0, question="", stage_type="openingClosing"),
    ]}


def budgets(plan):
    """The plan's own `depthBudget` per stage — the scoring weights."""
    return {s["stageId"]: s.get("depthBudget") for s in plan["stages"]}


def followups(plan):
    return plan["interviewTuning"]["followupBudgets"]


def tuning(depth, difficulty="intermediate"):
    return {"difficulty": difficulty, "depth": depth, "source": {"difficulty": "set", "depth": "set"}}


def test_no_tuning_leaves_the_plan_alone():
    plan = sample_plan()
    before = copy.deepcopy(plan)
    assert it.apply_interview_tuning(plan, None, domain=True) is plan and plan == before


def test_standard_only_records_the_choice():
    plan = sample_plan()
    before = budgets(plan)
    it.apply_interview_tuning(plan, tuning("standard", "hard"), domain=True)
    assert budgets(plan) == before
    assert plan["interviewTuning"] == {"difficulty": "hard", "depth": "standard", "source": {"difficulty": "set", "depth": "set"}}
    assert it.tuning_limit(plan, "globalFollowupCap") is None and it.tuning_limit(plan, "maxTotalTurns") is None


@pytest.mark.parametrize("depth", ["light", "standard", "deep"])
def test_depth_never_changes_the_scoring_weights(depth):
    plan = sample_plan()
    stages_before = copy.deepcopy(plan["stages"])
    weights_before = depth_by_stage_from_plan(plan)
    it.apply_interview_tuning(plan, tuning(depth), domain=False, standard_followup_cap=11)
    assert plan["stages"] == stages_before  # no stage field is touched, `depthBudget` included
    assert depth_by_stage_from_plan(plan) == weights_before  # what M5 reads as importance


def test_light_keeps_one_follow_up_on_the_six_most_valued_stages():
    plan = sample_plan()
    it.apply_interview_tuning(plan, tuning("light"), domain=True)
    # Largest original budget first (b, h = 3; d = 2), then plan order (a, c, e); f and g lose theirs.
    assert followups(plan) == {"opening": 0, "a": 1, "b": 1, "opt1": 0, "c": 1, "d": 1, "opt2": 0, "e": 1, "f": 0,
                               "g": 0, "h": 1, "closing": 0}
    assert plan["interviewTuning"]["globalFollowupCap"] == 6
    # 9 required stages carry a question (opening + a..h); the silent closing does not count.
    assert plan["interviewTuning"]["maxTotalTurns"] == 9 + 2


def test_light_drops_every_optional_stage_and_no_required_one():
    plan = sample_plan()
    it.apply_interview_tuning(plan, tuning("light"), domain=True)
    max_turns = BrainOrchestrator._max_total_turns(None, plan)
    assert max_turns == plan["interviewTuning"]["maxTotalTurns"]
    stages = plan["stages"]
    for idx, s in enumerate(stages):
        # The fewest turns the brain can have counted on reaching `idx`: no
        # follow-ups, and every stage before it (its "rough turn count").
        turns_used = idx
        skipped = BrainOrchestrator._should_skip_stage(None, plan, idx, turns_used, max_turns)
        assert skipped is bool(s.get("skippable")), (s["stageId"], skipped)


def test_light_drops_consecutive_optional_stages_too():
    # While the brain walks past optional stages it has not advanced, so its
    # turn count stays at the last ASKED stage: the tightest case for the rule.
    plan = {"stages": [stage("a", 1), stage("opt1", 0, skippable=True), stage("opt2", 0, skippable=True), stage("b", 1)]}
    it.apply_interview_tuning(plan, tuning("light"), domain=True)
    max_turns = BrainOrchestrator._max_total_turns(None, plan)
    assert max_turns == 2 + 2
    turns_used_after_a = 1  # no follow-ups; stages[0:1]
    assert BrainOrchestrator._should_skip_stage(None, plan, 1, turns_used_after_a, max_turns) is True
    assert BrainOrchestrator._should_skip_stage(None, plan, 2, turns_used_after_a, max_turns) is True
    assert BrainOrchestrator._should_skip_stage(None, plan, 3, turns_used_after_a, max_turns) is False


def test_deep_goes_one_level_deeper_and_raises_the_session_cap():
    plan = sample_plan()  # its own budgets add up to 14
    it.apply_interview_tuning(plan, tuning("deep"), domain=True, standard_followup_cap=12)
    # Raised in plan order until the session total reaches 18: a, c, d and opt2
    # go one level deeper (b and h are already at the domain maximum of 3);
    # e, f and g would pass the ceiling and keep their own budget. Stages with
    # no follow-ups of their own are not listed.
    assert followups(plan) == {"a": 2, "b": 3, "c": 2, "d": 3, "opt2": 2, "e": 1, "f": 1, "g": 1, "h": 3}
    assert sum(followups(plan).values()) == it.DEEP_MAX_FOLLOWUPS_TOTAL == 18
    assert plan["interviewTuning"]["globalFollowupCap"] == 18
    assert BrainOrchestrator._global_followup_cap(None, plan, True) == 18
    assert plan["interviewTuning"]["maxTotalTurns"] == 12 + 18 + 6


def test_deep_never_drops_an_optional_stage():
    plan = sample_plan()
    it.apply_interview_tuning(plan, tuning("deep"), domain=True)
    max_turns = BrainOrchestrator._max_total_turns(None, plan)
    cap = plan["interviewTuning"]["globalFollowupCap"]
    for idx in range(len(plan["stages"])):
        # The most turns the brain can have counted: every follow-up spent.
        assert BrainOrchestrator._should_skip_stage(None, plan, idx, cap + idx, max_turns) is False


def test_deep_uses_the_general_plan_budget_set():
    plan = {"stages": [stage("x", 1), stage("y", 2), stage("z", 4), stage("w", 0)]}
    it.apply_interview_tuning(plan, tuning("deep"), domain=False)
    assert followups(plan) == {"x": 2, "y": 4, "z": 4}  # 3 is not a general-plan budget
    assert budgets(plan) == {"x": 1, "y": 2, "z": 4, "w": 0}


def test_deep_cap_stays_between_the_standard_cap_and_eighteen():
    small = {"stages": [stage("x", 1), stage("y", 1)]}  # raised to 2 + 2 = 4 follow-ups
    it.apply_interview_tuning(small, tuning("deep"), domain=False, standard_followup_cap=11)
    assert sum(followups(small).values()) == 4
    assert small["interviewTuning"]["globalFollowupCap"] == 11  # never below the track's normal cap
    big = {"stages": [stage(f"s{i}", 4) for i in range(6)]}  # the plan's own budgets already add up to 24
    it.apply_interview_tuning(big, tuning("deep"), domain=False, standard_followup_cap=11)
    assert big["interviewTuning"]["globalFollowupCap"] == 18  # never above the deep ceiling
    assert big["interviewTuning"]["maxTotalTurns"] == 6 + 18 + 6


def test_a_stage_without_a_budget_counts_as_the_runtime_default_of_one():
    plan = {"stages": [{"stageId": "x", "stageType": "substantive", "primaryQuestion": "Q?"},
                       {"stageId": "o", "stageType": "openingClosing", "primaryQuestion": "Hi?"}]}
    it.apply_interview_tuning(plan, tuning("light"), domain=False)
    assert followups(plan) == {"x": 1, "o": 0} and plan["interviewTuning"]["globalFollowupCap"] == 1
    assert "depthBudget" not in plan["stages"][0]


def test_the_brain_reads_the_follow_up_count_and_scoring_keeps_the_weight():
    stored = sample_plan()
    it.apply_interview_tuning(stored, tuning("light"), domain=False)
    # What `_load_plan` does: parse the stored JSON through the schema (which
    # drops unknown keys; simulated by a copy without the stamp), then attach.
    parsed = {"stages": copy.deepcopy(stored["stages"])}
    assert it.attach_interview_tuning(parsed, stored) is parsed
    assert parsed["interviewTuning"] == stored["interviewTuning"]
    by_id = {s["stageId"]: s for s in parsed["stages"]}
    # b: weight 3 (high) in scoring, one follow-up in the conversation.
    assert by_id["b"]["depthBudget"] == 3 and by_id["b"]["followupBudget"] == 1
    assert BrainOrchestrator._stage_depth_budget(None, by_id["b"], True) == 1
    # f: weight 1 in scoring, no follow-up under light.
    assert by_id["f"]["depthBudget"] == 1 and BrainOrchestrator._stage_depth_budget(None, by_id["f"], True) == 0
    assert depth_by_stage_from_plan(stored)["b"] == 3 and depth_by_stage_from_plan(stored)["f"] == 1
    # Without a stamp nothing is attached and the plan's own budget is used.
    plain = {"stages": [stage("p", 2)]}
    assert it.attach_interview_tuning(plain, {"stages": [stage("p", 2)]}) is plain
    assert "followupBudget" not in plain["stages"][0]
    assert BrainOrchestrator._stage_depth_budget(None, plain["stages"][0], True) == 2
    assert it.stage_followup_budget({"followupBudget": True}) is None and it.stage_followup_budget({"followupBudget": -1}) is None


def test_limits_fall_back_to_the_normal_ones_without_a_stamp():
    assert it.tuning_limit({}, "maxTotalTurns") is None
    assert it.tuning_limit({"interviewTuning": {"maxTotalTurns": "30"}}, "maxTotalTurns") is None
    assert it.tuning_limit({"interviewTuning": {"maxTotalTurns": True}}, "maxTotalTurns") is None
    assert it.tuning_limit({"interviewTuning": {"maxTotalTurns": -1}}, "maxTotalTurns") is None
    plain_domain = {"promptShape": "domain", "stages": []}
    assert BrainOrchestrator._max_total_turns(None, plain_domain) == 32
    assert BrainOrchestrator._global_followup_cap(None, plain_domain, True) == 12


# ── through the plan generator ──────────────────────────────────────────────

DEPTH = {"background_intro": 1, "application_experience": 1, "app_capabilities": 1, "input_output": 1,
         "practical_workflow": 3, "feature_to_task": 1, "multi_step_workflow": 1, "verifying_correctness": 3}
SKIPPABLE = {"learning_new_apps", "capability_mapping", "expected_vs_actual", "ai_performing_task", "edge_cases"}


def domain_plan_json(payload):
    stages = [{
        "stageId": sid, "depthTier": "surface", "targetClaim": f"claim {sid}", "depthBudget": DEPTH.get(sid, 0),
        "skippable": sid in SKIPPABLE, "scopeIn": "in", "scopeOut": "out",
        "primaryQuestion": f"Tell me about {sid.replace('_', ' ')}?", "evidenceObjective": "objective",
        "minimumSufficientEvidence": "one concrete example",
        "branches": {"ifInsufficient": {"question": "Can you give one concrete example?"}} if DEPTH.get(sid) else {},
    } for sid in DOMAIN_STAGE_IDS]
    return json.dumps({
        "planVersion": "M1_domain_test_1", "rationale": "r", "closingMessage": "Thanks.", "stages": stages,
        "sessionMeta": {"domain": payload["domain"], "application": payload["application"],
                        "applications": [payload["application"]]},
    })


class FakeBrain:
    def __init__(self):
        self.calls = []

    def call(self, args):
        self.calls.append(args)
        payload = json.loads(args.user[: args.user.rindex("}") + 1])
        return SimpleNamespace(text=domain_plan_json(payload), latencyMs=5,
                               usage=SimpleNamespace(inputTokens=10, outputTokens=10))


class FakeStore:
    def __init__(self, config):
        self.config = config

    def get_system_prompt_with_model(self, _key, _track_challenge_id):
        return SimpleNamespace(content="SYSTEM", modelName=None, promptId="p1")

    def get_challenge_buddy_configuration(self, _track_challenge_id):
        return self.config


def generate(config, job_description=SENIOR_JD):
    brain = FakeBrain()
    out = PlanGenerator(brain=brain, prompt_store=FakeStore(config)).generate({
        "sessionId": "s1", "trackChallengeId": 3, "claims": {"candidateName": "Priya Raman"}, "timelineIssues": [],
        "roleOverlay": None, "jobDescription": job_description, "profileSnapshot": None,
        "domain": {"domain": "Backend data platforms", "application": "PostgreSQL", "applications": ["PostgreSQL"],
                   "hiringPolicy": {}},
    })
    return out["plan"], brain.calls[0].user


def test_generator_without_the_setting_is_unchanged():
    plan, message = generate({"embed_job_description": True})
    assert "INTERVIEW TUNING" not in message and "interviewTuning" not in plan
    assert message.endswith("\n\nGenerate the full plan now. Output ONLY JSON.")


def test_generator_applies_light_and_tells_the_plan_writer():
    base, _ = generate({"embed_job_description": True})
    plan, message = generate({"embed_job_description": True, "interview_tuning": {"difficulty": "easy", "depth": "light"}})
    assert "INTERVIEW TUNING" in message and "EASY (early-career)" in message and "LIGHT." in message
    assert json.loads(message[: message.rindex("}") + 1])["domain"] == "Backend data platforms"
    base_budgets = budgets(base)
    assert budgets(plan) == base_budgets  # the plan's own budgets (scoring weights) are untouched
    new_followups = followups(plan)
    assert set(new_followups) == set(base_budgets)
    assert all(count <= 1 for count in new_followups.values())
    assert all(new_followups[sid] == 0 for sid in new_followups if not base_budgets[sid])
    positive = [sid for sid, b in base_budgets.items() if b and sid not in SKIPPABLE]
    assert sum(new_followups.values()) == min(len(positive), it.LIGHT_MAX_FOLLOWUPS_TOTAL)
    assert plan["interviewTuning"]["difficulty"] == "easy" and plan["interviewTuning"]["depth"] == "light"
    assert plan["interviewTuning"]["globalFollowupCap"] == sum(new_followups.values())


def test_generator_auto_reads_the_job_description_even_when_it_is_not_embedded():
    plan, message = generate({"embed_job_description": False, "interview_tuning": {"difficulty": "auto", "depth": "auto"}})
    assert plan["interviewTuning"]["difficulty"] == "hard" and plan["interviewTuning"]["depth"] == "deep"
    assert plan["interviewTuning"]["source"] == {"difficulty": "job_description", "depth": "job_description"}
    assert "inferred from the job description" in message
    base, _ = generate({"embed_job_description": False})
    base_budgets = budgets(base)
    assert budgets(plan) == base_budgets
    new_followups = followups(plan)
    assert set(new_followups) == {sid for sid, b in base_budgets.items() if b}
    assert all(base_budgets[sid] <= count <= 3 for sid, count in new_followups.items())
    total = sum(new_followups.values())
    assert total > sum(b or 0 for b in base_budgets.values())
    # Never below the domain track's normal cap of 12, never above 18.
    assert plan["interviewTuning"]["globalFollowupCap"] == min(18, max(total, 12))
