"""Assessment V2-lite: completeness + recommendation policy, session manifest,
SQL workspace, typed answers, admission and the strict offline guard."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import uuid
from datetime import timedelta

import pytest

from buddy.assessment import outcome, readiness
from buddy.tech import problem_bank
from buddy.tech.bank.sql_coding import SQL_CODING_PROBLEMS
from buddy.tech.sandbox import SQL_HARNESS, Sandbox
from buddy.tech.sandbox import TestCase as RunCase


# ── recommendation policy (pure) ─────────────────────────────────────────────
def test_missing_required_evidence_makes_the_result_incomplete_not_low():
    d = outcome.decide(unassessed=[{"id": "s2", "label": "Design", "reason": "never reached"}],
                       grading_incomplete=False, track_action="proceed_to_next_stage", track_rule="bar_table")
    assert d["status"] == "incomplete" and d["rule"] == "required_evidence_missing"
    assert d["action"] == "recruiter_review" and d["trackAction"] == "proceed_to_next_stage" and d["overridden"]


def test_review_actions_are_kept_and_complete_results_follow_the_track():
    fraud = outcome.decide(unassessed=[{"id": "x", "label": "x", "reason": "r"}], grading_incomplete=False,
                           track_action="fraud_ops_review")
    assert fraud["action"] == "fraud_ops_review" and not fraud["overridden"]           # never weakened
    graded = outcome.decide(unassessed=[], grading_incomplete=True, track_action="proceed_to_next_stage")
    assert graded["status"] == "review" and graded["action"] == "recruiter_review"
    done = outcome.decide(unassessed=[], grading_incomplete=False, track_action="proceed_to_next_stage")
    assert done == {**done, "status": "complete", "rule": "track_decision", "action": "proceed_to_next_stage", "overridden": False}


def test_policy_is_ordered_and_versioned():
    assert [r["rule"] for r in outcome.POLICY] == ["required_evidence_missing", "grading_incomplete", "track_decision"]
    assert outcome.POLICY_VERSION


def test_stage_coverage_counts_answered_substantive_stages_only():
    plan = {"stages": [
        {"stageId": "opening", "stageType": "openingClosing"},
        {"stageId": "employment0", "stageLabel": "Employment", "stageType": "substantive"},
        {"stageId": "roleCredibility", "stageLabel": "Role credibility"},          # substantive by default
        {"stageId": "jobSpecificFit", "stageLabel": "Job fit", "stageType": "substantive"},
        {"stageId": "candidateAddendum", "stageType": "substantive"},
        {"stageId": "closing", "stageType": "openingClosing"},
    ]}
    required, unassessed = outcome.stage_coverage(plan, answered_idx={0, 1}, reached_idx=2)
    assert [r["id"] for r in required] == ["employment0", "roleCredibility", "jobSpecificFit"]
    assert unassessed == [
        {"id": "roleCredibility", "label": "Role credibility", "reason": "asked, but no answer was recorded"},
        {"id": "jobSpecificFit", "label": "Job fit", "reason": "never reached"},
    ]


def test_unscored_core_dimension_never_passes_the_floor():
    from buddy.tech.scoring import decide_hire_level

    full = {"type": "coding", "minutes": 30, "sectionId": "s1",
            "final": {"problem_solving": 5, "coding": 5, "verification": 5, "complexity": 5, "communication": 5}}
    assert decide_hire_level("L4", [full], [], [])["hireLevel"] in ("strong_hire", "hire")
    missing = {**full, "final": {k: v for k, v in full["final"].items() if k != "problem_solving"}}
    decision = decide_hire_level("L4", [missing], [], [])
    assert decision["hireLevel"] in ("lean_hire", "no_hire")
    assert any(r["rule"] == "core_dimension_not_assessed" for r in decision["rules"])


# ── SQL workspace ────────────────────────────────────────────────────────────
def _run_harness(tmp_path, problem: dict, query: str, cases: list[RunCase]):
    """The SQL harness exactly as the sandbox runs it, without Docker."""
    work = tmp_path / uuid.uuid4().hex
    work.mkdir()
    (work / "harness.py").write_text(SQL_HARNESS, encoding="utf-8")
    (work / "solution.sql").write_text(query, encoding="utf-8")
    (work / "schema.sql").write_text(problem["signature"]["schema"], encoding="utf-8")
    (work / "cases.json").write_text(json.dumps([{"idx": c.idx, "args": c.args} for c in cases]), encoding="utf-8")
    proc = subprocess.run([sys.executable, "-I", "-B", "harness.py", "solution.sql", "cases.json", "schema.sql"],
                          cwd=work, capture_output=True, timeout=120)
    lines = [json.loads(x) for x in proc.stdout.decode().splitlines() if x.strip()]
    fatal = next((ln for ln in lines if ln.get("fatal")), None)
    result = Sandbox._grade(cases, lines, problem["signature"]["compare"])
    if fatal:
        result.error_kind, result.error = fatal["fatal"], fatal.get("error")
    return result


def _cases(problem: dict) -> list[RunCase]:
    out = []
    for idx, t in enumerate(problem["tests"]):
        args = t["gen"]() if callable(t.get("gen")) else t["args"]
        out.append(RunCase(idx, args, problem_bank._expected_from_reference(problem, args), bool(t.get("visible")),
                            t.get("category", "basic")))
    return out


@pytest.mark.parametrize("problem", SQL_CODING_PROBLEMS, ids=lambda p: p["id"])
def test_sql_reference_passes_every_test_through_the_runner(tmp_path, problem):
    assert problem_bank.validate_problem(problem) == []
    cases = _cases(problem)
    result = _run_harness(tmp_path, problem, problem["reference_solution"]["sql"], cases)
    assert result.error_kind is None and result.passed == result.total == len(problem["tests"])
    assert any(c.expected for c in cases), "every expected result is empty"


def test_sql_common_mistakes_fail_hidden_tests(tmp_path):
    convert = next(p for p in SQL_CODING_PROBLEMS if p["id"] == "sql_conversion_by_channel")
    inner_join = ("SELECT s.channel, COUNT(DISTINCT s.user_id), COUNT(DISTINCT p.user_id), "
                  "ROUND(1.0 * COUNT(DISTINCT p.user_id) / COUNT(DISTINCT s.user_id), 2) AS c "
                  "FROM signups s JOIN purchases p ON p.user_id = s.user_id GROUP BY s.channel ORDER BY c DESC, s.channel")
    r = _run_harness(tmp_path, convert, inner_join, _cases(convert))
    assert r.error_kind is None and 0 < r.passed < r.total               # runs, but channels without buyers vanish
    top = next(p for p in SQL_CODING_PROBLEMS if p["id"] == "sql_top_customers")
    with_refunds = "SELECT customer, ROUND(SUM(amount), 2) r FROM orders GROUP BY customer ORDER BY r DESC, customer LIMIT 3"
    assert _run_harness(tmp_path, top, with_refunds, _cases(top)).failed > 0


def test_sql_errors_and_writes_are_reported_not_crashing(tmp_path):
    top = SQL_CODING_PROBLEMS[0]
    cases = _cases(top)[:2]
    bad = _run_harness(tmp_path, top, "SELEC customer FROM orders", cases)
    assert bad.error_kind == "compile_error" and "SQL error" in bad.error
    write = _run_harness(tmp_path, top, "DELETE FROM orders", cases)
    assert write.passed == 0                                              # the database is read-only
    assert _run_harness(tmp_path, top, "   ", cases).error_kind == "compile_error"


def test_problem_languages_and_editor_languages():
    from buddy.tech.brain import section_languages

    sql = {"signature": {"schema": "CREATE TABLE t (x INTEGER);"}}
    code = {"signature": {"python": "f"}}
    assert problem_bank.problem_languages(sql) == ["sql"]
    assert problem_bank.problem_languages(code) == ["python", "javascript"]
    assert section_languages({"languages": ["python", "javascript"]}, sql) == ["sql"]
    assert section_languages({"languages": ["python"]}, code) == ["python"]


def test_analyst_titles_map_to_the_analyst_family():
    from buddy.tech.profile import infer_role_families

    assert infer_role_families("Data Analyst", "SQL, dashboards and KPIs for the sales team")[0] == "analyst"
    assert infer_role_families("Senior Backend Engineer", "Python APIs and Postgres")[0] == "backend"


@pytest.mark.skipif(not shutil.which("docker"), reason="Docker not installed")
def test_sql_runs_in_the_docker_runner():
    runner = Sandbox()
    if runner.cfg.sandbox != "docker" or not runner.readiness()["languages"].get("python"):
        pytest.skip("Docker runner not available")
    top = SQL_CODING_PROBLEMS[0]
    cases = _cases(top)
    r = runner.run("sql", top["reference_solution"]["sql"], top["signature"], cases, 30)
    assert r.error_kind is None and r.passed == r.total


# ── admission and offline guard ──────────────────────────────────────────────
class _Session:
    def __init__(self, status: str = "consent_pending") -> None:
        self.id, self.status = "s-new", status


def test_admission_refuses_when_models_are_down_or_full(monkeypatch):
    from buddy.errors import ServiceUnavailableError

    monkeypatch.setattr(readiness, "active_interviews", lambda exclude_session_id=None: [])
    monkeypatch.setattr(readiness, "models_ready", lambda max_age_s=15.0: {"ready": False, "error": "gateway down"})
    with pytest.raises(ServiceUnavailableError):
        readiness.check_admission(_Session())
    readiness.check_admission(_Session("in_progress"))                    # coming back is never refused

    monkeypatch.setattr(readiness, "models_ready", lambda max_age_s=15.0: {"ready": True, "error": None})
    monkeypatch.setenv("BUDDY_MAX_CONCURRENT_INTERVIEWS", "2")
    monkeypatch.setattr(readiness, "active_interviews", lambda exclude_session_id=None: ["a", "b"])
    assert readiness.admission()["reason"] == "at_capacity"
    monkeypatch.setattr(readiness, "active_interviews", lambda exclude_session_id=None: ["a"])
    assert readiness.admission()["ok"]
    readiness.check_admission(_Session())


def test_offline_guard_blocks_everything_but_this_computer():
    assert readiness.is_local_host("127.0.0.1") and readiness.is_local_host("localhost") and readiness.is_local_host("::1")
    assert not readiness.is_local_host("api.openai.com") and not readiness.is_local_host("8.8.8.8")
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    readiness.install_offline_guard()
    try:
        with pytest.raises(OSError, match="strict offline"):
            socket.create_connection(("example.com", 80), timeout=2)
        with pytest.raises(OSError, match="strict offline"):
            socket.socket().connect(("93.184.216.34", 80))
        local = socket.create_connection(("127.0.0.1", port), timeout=2)   # this computer still works
        local.close()
        assert readiness.guard_status()["blocked"] >= 2
    finally:
        readiness.uninstall_offline_guard()
        server.close()


# ── with a database: outcome, manifest, typed answers ────────────────────────
@pytest.fixture
def store(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from buddy import db

    engine = create_engine(f"sqlite:///{tmp_path / 'v2.db'}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    yield
    engine.dispose()


def _general_session(answered_stage_idx: list[int], stage_idx: int, action: str = "proceed_to_next_stage") -> str:
    from buddy.db import db_session
    from buddy.models.buddy import (
        BuddyFinalReport, BuddyInterviewPlan, BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn,
        BuddyTrackScore, BuddyTurnStateSnapshot,
    )

    sid = str(uuid.uuid4())
    from buddy.timeutil import utc_now

    now = utc_now()
    with db_session() as s:
        s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=str(uuid.uuid4()), track_challenge_id=1, submit_id=1,
                                   status="in_progress", interview_type="non_technical_authenticity_screen",
                                   recommended_action=action, recommendation_reason="track says so"))
        s.flush()
        s.add(BuddyInterviewPlan(session_id=sid, plan_json={"stages": [
            {"stageId": "opening", "stageType": "openingClosing"},
            {"stageId": "employment0", "stageLabel": "Employment", "stageType": "substantive"},
            {"stageId": "roleCredibility", "stageLabel": "Role credibility", "stageType": "substantive"},
            {"stageId": "closing", "stageType": "openingClosing"},
        ]}, prompt_version="test", generated_at=now))
        s.add(BuddyInterviewState(session_id=sid, stage_idx=stage_idx, followup_per_stage={}, denied_targets=[], concerns=[]))
        for n, idx in enumerate(answered_stage_idx):
            tid = str(uuid.uuid4())
            s.add(BuddyInterviewTurn(id=tid, session_id=sid, sequence_num=n + 1, role="candidate",
                                    content_text=f"answer {n}", started_at=now, created_at=now))
            s.flush()
            s.add(BuddyTurnStateSnapshot(session_id=sid, candidate_turn_id=tid, state_json={"stageIdx": idx}))
        s.add(BuddyTrackScore(session_id=sid, dimension="role_credibility", status="verified", score=4.0, confidence=0.8,
                             summary="ok", top_evidence=[], top_concerns=[]))
        s.add(BuddyFinalReport(session_id=sid, schema_version="test", report={"decision": {"reason": "track says so"}},
                              generated_at=now - timedelta(seconds=1)))
    return sid


def _session_row(sid: str):
    from buddy.db import db_session
    from buddy.models.buddy import BuddyFinalReport, BuddyInterviewSession

    with db_session() as s:
        session = s.get(BuddyInterviewSession, sid)
        report = s.query(BuddyFinalReport).filter(BuddyFinalReport.session_id == sid).first().report
        return session.recommended_action, session.recommendation_reason, report, session.assessment_manifest


def test_interview_that_skipped_a_required_stage_goes_to_review(store):
    sid = _general_session(answered_stage_idx=[0, 1], stage_idx=3)        # role credibility never answered
    block = outcome.apply_outcome(sid)
    action, reason, report, manifest = _session_row(sid)
    assert block["status"] == "incomplete" and block["completeness"] == {
        "required": 2, "assessed": 1,
        "unassessed": [{"id": "roleCredibility", "label": "Role credibility", "reason": "asked, but no answer was recorded"}]}
    assert action == "recruiter_review" and reason.startswith("Incomplete: not assessed")
    assert report["assessment"]["recommendation"]["trackAction"] == "proceed_to_next_stage"
    assert manifest["evaluation"]["scoringPolicy"]["assessmentPolicy"] == outcome.POLICY_VERSION
    assert manifest["start"]["reconstructedAtScoring"] is True
    again = outcome.apply_outcome(sid)                                     # a re-run keeps the track's own action
    assert again["recommendation"]["trackAction"] == "proceed_to_next_stage"


def test_complete_interview_keeps_the_track_decision(store):
    sid = _general_session(answered_stage_idx=[0, 1, 2, 3], stage_idx=3)
    block = outcome.apply_outcome(sid)
    action, reason, report, _ = _session_row(sid)
    assert block["status"] == "complete" and block["recommendation"]["rule"] == "track_decision"
    assert action == "proceed_to_next_stage" and reason == "track says so"
    assert report["assessment"]["completeness"]["assessed"] == 2


def test_typed_answers_are_recorded_and_reported(store):
    from buddy.api.buddy_sessions import _mark_typed_answer

    sid = _general_session(answered_stage_idx=[0, 1, 2], stage_idx=3)
    _mark_typed_answer(sid)
    block = outcome.apply_outcome(sid)
    assert block["manifest"]["evaluation"]["inputModes"] == {"voice": 2, "typed": 1}
    assert any("typed" in n for n in block["reliability"]["notes"])


def test_start_manifest_is_written_once(store):
    from buddy.assessment import manifest

    sid = _general_session(answered_stage_idx=[], stage_idx=0)
    manifest.record_start(sid)
    first = _session_row(sid)[3]["start"]
    assert first["plan"]["stages"][1]["stageId"] == "employment0" and first["runtime"]["llmRuntime"]
    manifest.record_start(sid)
    assert _session_row(sid)[3]["start"]["recordedAt"] == first["recordedAt"]


def test_sql_problems_only_go_to_roles_that_write_sql():
    from buddy.tech.bank.coding import CODING_PROBLEMS
    from buddy.tech.bank.role_coding import ROLE_CODING_PROBLEMS

    pool = [{**p, "levels": p.get("levels", []), "topics": p.get("topics", []), "roles": p.get("roles", []),
             "exposureCount": 0} for p in CODING_PROBLEMS + ROLE_CODING_PROBLEMS + SQL_CODING_PROBLEMS]
    section = {"type": "coding", "count": 1}
    is_sql = {p["id"]: problem_bank.problem_languages(p) == ["sql"] for p in pool}
    for seed in ("a", "b", "c", "d"):
        general = problem_bank.choose_from_pool(pool, section, "L4", seed=seed, exclude=set())
        backend = problem_bank.choose_from_pool(pool, section, "L4", seed=seed, exclude=set(), role_families=["backend"])
        assert not is_sql[general[0]] and not is_sql[backend[0]]
        analyst = problem_bank.choose_from_pool(pool, section, "L4", seed=seed, exclude=set(), role_families=["analyst"])
        topic = problem_bank.choose_from_pool(pool, section, "L4", seed=seed, exclude=set(), coding_topics=["sql"])
        assert is_sql[analyst[0]] and is_sql[topic[0]]
