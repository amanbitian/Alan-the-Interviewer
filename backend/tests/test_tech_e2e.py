"""Buddy Tech end to end, through the HTTP API, in a subprocess (own DB, own
env). The LLM is unreachable on purpose: the interview must still run, and
scoring must preserve the evidence and route the interview to human review."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

DRIVER = Path(__file__).with_name("tech_e2e_driver.py")


@pytest.fixture(scope="module")
def result() -> dict:
    proc = subprocess.run([sys.executable, str(DRIVER)], capture_output=True, text=True, timeout=300)
    line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("E2E_RESULT ")), None)
    assert line, f"driver failed:\n{proc.stdout[-3000:]}\n{proc.stderr[-5000:]}"
    return json.loads(line[len("E2E_RESULT "):])


def _turn(result: dict, you_startswith: str) -> dict:
    return next(t for t in result["turns"] if t["you"].startswith(you_startswith))


def test_session_is_stamped_tech_and_plan_is_ready(result):
    assert result["interviewType"] == "technical_interview" and result["planReady"]


def test_opening_follows_experience_rules(result):
    o = result["opening"].lower()
    assert "priya" in o and "minutes" in o and "hint" in o and "python" in o and "javascript" in o and o.endswith("?")


def test_intro_answer_moves_to_warmup(result):
    t = _turn(result, "I'm a backend engineer")
    assert t["section"] == "warmup_1" and t["phase"] == "clarify" and "on your screen" in t["buddy"]
    assert result["warmupProblem"] == "valid_brackets"


def test_clarification_fast_path_answers_from_table(result):
    assert _turn(result, "Can the string be empty")["buddy"] == "Yes, an empty string counts as balanced."


def test_approach_with_complexity_goes_straight_to_code(result):
    t = _turn(result, "I'd use a stack")
    assert t["phase"] == "code" and "code it up" in t["buddy"]


def test_narration_while_coding_is_silent(result):
    t = _turn(result, "okay so the pop")
    assert t["silent"] and t["buddy"]


def test_done_with_tests_and_complexity_goes_to_follow_up(result):
    t = _turn(result, "I think I'm done")
    assert t["phase"] == "followup" and "?" in t["buddy"]


def test_adaptive_main_problem_after_clean_warmup(result):
    # Warm-up solved fast with no hints → one step above L4's default (3).
    from buddy.tech.bank.coding import CODING_PROBLEMS
    from buddy.tech.bank.role_coding import ROLE_CODING_PROBLEMS
    from buddy.tech.bank.topic_coding import TOPIC_CODING_PROBLEMS

    difficulty = {p["id"]: p["difficulty"] for p in CODING_PROBLEMS + ROLE_CODING_PROBLEMS + TOPIC_CODING_PROBLEMS}
    assert result["mainSection"] == "coding_1" and difficulty[result["mainProblem"]] == 4


def test_hint_button_speaks_ladder_level_one(result):
    assert result["hint"].startswith("Sure. ") and result["hints"] == [[1, "asked"]]


def test_policy_tick_moves_on_at_deadline(result):
    assert result["tickTurn"] and result["afterTick"] == "candidate_questions"


def test_interview_closes_and_scores(result):
    assert result["turns"][-1]["awaiting"] == "interview_complete"
    assert result["finalStatus"] == "completed"
    report = result["gradingReport"]
    assert result["decision"] is None and result["recommendedAction"] == "recruiter_review"
    assert report["gradingStatus"] == "ungraded"
    assert report["hireLevel"] is None and report["weightedScore"] is None
    assert any(r["rule"] == "model_ratings_missing" for r in report["rulesApplied"])


def test_hidden_tests_ran_on_final_code(result):
    assert result["hiddenRuns"] and all(p == t for p, t in result["hiddenRuns"])
    assert result["runs"] == [[3, 3]]


def test_reviewer_endpoints(result):
    assert result["reviewDetail"] == 200
    assert {"fast_path", "code"} <= set(result["timelineVia"])


@pytest.fixture(scope="module")
def screen() -> dict:
    proc = subprocess.run([sys.executable, str(DRIVER), "screen"], capture_output=True, text=True, timeout=300)
    line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("E2E_RESULT ")), None)
    assert line, f"driver failed:\n{proc.stdout[-3000:]}\n{proc.stderr[-5000:]}"
    return json.loads(line[len("E2E_RESULT "):])


def test_verbal_technical_screen_runs_without_editor(screen):
    """tech_screen: a résumé deep dive then two spoken technical topics, no
    code, scored on the deep-dive and discussion rubrics."""
    assert list(dict.fromkeys(screen["sections"])) == ["experience_deep_dive_1", "tech_discussion_1", "tech_discussion_2"]
    assert not screen["editor"]
    hint = next(t for t in screen["turns"] if t["you"] == "Can I get a hint?")
    assert "reason about it" in hint["buddy"]
    assert screen["turns"][-1]["awaiting"] == "interview_complete" and screen["finalStatus"] == "completed"
    assert screen["gradingStatus"] == "ungraded"
    assert screen["scoredTypes"] == ["experience_deep_dive", "tech_discussion"]
    assert screen["dimensions"] == ["communication", "depth", "knowledge", "ownership", "practical_experience", "tradeoffs"]


def test_deep_dive_is_built_from_the_resume(screen):
    lines = " ".join(t["buddy"] or "" for t in screen["turns"])
    # The demo résumé: current role at Razorpay, "Designed an idempotent ledger-posting API".
    assert "Razorpay" in lines
    assert "You mention you designed an idempotent ledger-posting API" in lines


def test_plan_ready_without_waiting_for_the_model(result, screen):
    # The m1_tech polish runs in the background; the deterministic plan is ready at once.
    assert result["planReadySeconds"] < 5 and screen["planReadySeconds"] < 5


def test_offline_probes_target_missed_key_points(screen):
    from buddy.tech.bank.conversational import KEY_POINTS

    human_probes = {p["probe"] for points in KEY_POINTS.values() for p in points}
    spoken = [t["buddy"] for t in screen["turns"] if t["buddy"]]
    assert any(line in human_probes for line in spoken)


def test_planned_interview_keeps_its_problem_version(tmp_path, monkeypatch):
    """A bank edit after planning changes neither the statement nor the tests of a planned interview."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from buddy import db
    from buddy.tech import problem_bank
    from buddy.tech.bank.coding import CODING_PROBLEMS

    engine = create_engine(f"sqlite:///{tmp_path / 'bank.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    original = dict(next(p for p in CODING_PROBLEMS if p["id"] == "pair_sum"))
    problem_bank.upsert_problem(original)
    section = {"problemId": "pair_sum", "pinnedProblem": problem_bank.pinned(problem_bank.load_problem("pair_sum"))}
    pinned_version = section["pinnedProblem"]["testsVersion"]
    before = problem_bank.load_tests("pair_sum", version=pinned_version)

    edited = {**original, "statement": "EDITED statement", "tests": original["tests"][:6]}
    problem_bank.upsert_problem(edited)

    assert problem_bank.load_problem("pair_sum")["statement"] == "EDITED statement"            # the bank changed
    assert problem_bank.section_problem(section)["statement"] == original["statement"]        # the interview did not
    after = problem_bank.load_tests("pair_sum", version=pinned_version)
    assert [t.args for t in after] == [t.args for t in before] and len(after) == len(original["tests"])
    assert len(problem_bank.load_tests("pair_sum")) == 6                                      # new interviews get the edit
    engine.dispose()
