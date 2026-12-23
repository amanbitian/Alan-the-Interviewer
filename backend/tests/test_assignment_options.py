"""Per-candidate coding round on/off and interview length (assignment_options.py,
brain/interview_time.py)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from buddy.assessment import outcome
from buddy.services.buddy import assignment_options as ao
from buddy.services.buddy.brain import interview_time as it
from buddy.tech.resolver import normalize_tech_config

SPOKEN = {"question_bank": [{"id": f"Q{i}", "question": f"Question {i}?"} for i in range(1, 13)]}
SPOKEN_WITH_ROUND = {**SPOKEN, "coding_round": {"enabled": True, "minutes": 15}}
TECH = {"technical_interview": {"format": "full_loop", "target_level": "L4"}}


def _total(tech: dict) -> float:
    return sum(s["minutes"] for s in normalize_tech_config(tech)["sections"])


def test_nothing_set_changes_nothing():
    assert ao.apply_assignment_options(SPOKEN, {}) is SPOKEN
    assert ao.apply_assignment_options(TECH, {"codingRound": None, "durationMinutes": None}) is TECH


def test_values_are_normalized():
    assert ao.normalize_coding_round("Off") == "off" and ao.normalize_coding_round(True) == "on"
    assert ao.normalize_coding_round("maybe") is None
    assert ao.normalize_minutes("45") == 45 and ao.normalize_minutes(5) is None and ao.normalize_minutes(500) is None


def test_coding_off_turns_a_coding_interview_into_a_spoken_screen():
    out = ao.apply_assignment_options(TECH, {"codingRound": "off"})
    sections = normalize_tech_config(out["technical_interview"])["sections"]
    assert not any(s["type"] in ("coding", "warmup") for s in sections)
    assert any(s["type"] == "experience_deep_dive" for s in sections)
    assert not ao.effective_summary(out)["hasCodingRound"]
    only_coding = ao.apply_assignment_options({"technical_interview": {"format": "coding"}}, {"codingRound": "off"})
    kinds = [s["type"] for s in normalize_tech_config(only_coding["technical_interview"])["sections"]]
    assert "coding" not in kinds and "experience_deep_dive" in kinds          # something spoken is left


def test_coding_off_skips_a_spoken_roles_coding_round():
    out = ao.apply_assignment_options(SPOKEN_WITH_ROUND, {"codingRound": "off"})
    assert "technical_interview" not in out and "coding_round" not in out
    assert SPOKEN_WITH_ROUND["coding_round"]["enabled"] is True                 # the challenge is not modified


def test_coding_on_adds_the_round_and_length_fits_it():
    out = ao.apply_assignment_options(SPOKEN, {"codingRound": "on", "durationMinutes": 45})
    tech = out["technical_interview"]
    assert tech["source"] == "coding_round" and any(s["type"] == "coding" for s in tech["sections"])
    assert abs(_total(tech) - 45) <= 3 and tech["duration_minutes"] == 45
    assert ao.effective_summary(out) == {"hasCodingRound": True, "minutes": 45}


def test_length_rescales_a_coding_interview():
    for minutes in (30, 60, 90):
        tech = ao.apply_assignment_options(TECH, {"durationMinutes": minutes})["technical_interview"]
        assert abs(_total(tech) - minutes) <= 3, (minutes, _total(tech))
    short = ao.apply_assignment_options(TECH, {"durationMinutes": 15})["technical_interview"]
    kinds = [s["type"] for s in normalize_tech_config(short)["sections"]]
    assert "coding" in kinds                                                    # the coding problem stays
    coding = next(s for s in normalize_tech_config(short)["sections"] if s["type"] == "coding")
    assert coding["minutes"] >= 10 and _total(short) <= 16


def test_length_on_a_spoken_interview_is_a_time_budget():
    out = ao.apply_assignment_options(SPOKEN, {"durationMinutes": 20})
    assert out["interview_minutes"] == 20 and "technical_interview" not in out


def _plan(n_stages: int) -> dict:
    stages = [{"stageId": "opening", "stageType": "openingClosing", "primaryQuestion": "Hi"}]
    stages += [{"stageId": f"s{i}", "stageType": "substantive", "primaryQuestion": f"Q{i}?", "depthBudget": 4 if i < 3 else 1}
               for i in range(n_stages)]
    stages.append({"stageId": "closing", "stageType": "openingClosing", "primaryQuestion": "Bye"})
    return {"stages": stages}


def test_time_budget_sizes_the_plan():
    plan = it.apply_time_budget(_plan(10), 15)
    stamp = plan["interviewTuning"]
    assert stamp["minutes"] == 15 and stamp["maxTotalTurns"] == 10
    optional = [s["stageId"] for s in plan["stages"] if s.get("skippable")]
    assert len(optional) == 2 and all(int(s[1:]) >= 3 for s in optional)       # the low-weight stages go first
    assert stamp["globalFollowupCap"] == 0
    required, _ = outcome.stage_coverage(plan, answered_idx=set(), reached_idx=0)
    assert len(required) == 8                                                   # optional stages are not required
    roomy = it.apply_time_budget(_plan(5), 60)["interviewTuning"]
    assert roomy["maxTotalTurns"] == 42 and roomy["globalFollowupCap"] == 35
    assert it.apply_time_budget(_plan(5), None).get("interviewTuning") is None


def test_time_budget_keeps_a_tighter_existing_limit():
    plan = _plan(4)
    plan["interviewTuning"] = {"maxTotalTurns": 6, "globalFollowupCap": 2}
    stamp = it.apply_time_budget(plan, 60)["interviewTuning"]
    assert stamp["maxTotalTurns"] == 6 and stamp["globalFollowupCap"] == 2


def test_over_time_and_the_planner_instruction():
    plan = it.apply_time_budget(_plan(4), 30)
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    assert not it.over_time(plan, now - timedelta(minutes=20), now)
    assert it.over_time(plan, now - timedelta(minutes=29, seconds=30), now)
    assert not it.over_time(_plan(4), now - timedelta(hours=3), now)            # no length set: never
    msg = it.add_time_to_user_message("Plan.\n\nGenerate the full plan now. Output ONLY JSON.", 30)
    assert "INTERVIEW LENGTH: 30 minutes" in msg and msg.endswith("Output ONLY JSON.")


def test_time_budget_never_drops_the_opening_question_or_candidate_questions():
    plan = _plan(10)
    plan["stages"][1]["depthBudget"] = 0                       # the opening question is unscored
    plan["stages"].insert(-1, {"stageId": "candidate_questions", "stageType": "substantive",
                               "primaryQuestion": "Any questions for us?", "depthBudget": 0})
    plan = it.apply_time_budget(plan, 15)
    optional = {s["stageId"] for s in plan["stages"] if s.get("skippable")}
    assert "s0" not in optional and "candidate_questions" not in optional
    required, _ = outcome.stage_coverage(plan, answered_idx=set(), reached_idx=0)
    assert "candidate_questions" not in [r["id"] for r in required]


def test_short_coding_interview_fits_its_frame_exactly():
    tech = {"technical_interview": {"format": "coding", "sections": [
        {"type": "experience_deep_dive", "minutes": 6}, {"type": "coding", "minutes": 20}]}}
    for opts, total in (({"codingRound": "off", "durationMinutes": 15}, 15), ({"durationMinutes": 15}, 15),
                        ({"durationMinutes": 45}, 45)):
        assert _total(ao.apply_assignment_options(tech, opts)["technical_interview"]) == total
