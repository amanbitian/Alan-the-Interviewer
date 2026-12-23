"""Scenario tests (temp SQLite DB) for the reviewer / admin / launcher services
against TS-derived expectations:

* ReviewerService            (server/services/alan/ReviewerService.ts)
* BuddyAiPromptService        (server/services/admin/AlanAiPromptService/index.ts)
* BuddyPolicyService / BuddyPromptLibraryService (inline route logic of
  server/router/api/admin/alan/{policies,prompts}/index.ts)
* buddy_interview use cases   (server/services/alan_interview/**)

The DB is seeded and every service call is made in a SUBPROCESS (so
`BUDDY_DATABASE_URL` is set before `buddy.db` is imported and no other test
module's engine is touched); the subprocess prints one JSON document of
results, and the expectations below are worked out by hand from the TS — the
derivations are in the comments.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import json, sys, traceback
    from datetime import datetime as D

    from buddy.db import db_session, init_db
    init_db()
    from buddy.models.buddy import (BuddyInterviewSession, BuddyInterviewTurn, BuddyLlmCall, BuddyProfileSnapshot,
                                  BuddyRiskFlag, BuddyReviewerDisposition, BuddyMediaArtifact, BuddyLivenessResult,
                                  BuddyAiModel, BuddyAuditLog)
    from buddy.models.platform import (Dv2ChallengeSubmit, Ms2Job, UserListV4, Dv2Challenge, Dv2ChallengeType,
                                      Dv2TrackChallenge, Dv2TrackChallengeSession, VideoRecording)
    from buddy.services.buddy.reviewer_service import ReviewerService
    from buddy.services.admin.buddy_ai_prompt_service import BuddyAiPromptService
    from buddy.services.admin.buddy_policy_service import BuddyPolicyService
    from buddy.services.admin.buddy_prompt_library_service import BuddyPromptLibraryService
    from buddy.services.admin.buddy_monitoring_service.sql_fragments import llm_call_cost_usd

    out = {}

    def call(name, fn):
        try:
            out[name] = {"ok": fn()}
        except Exception as e:  # noqa
            out[name] = {"err": type(e).__name__, "msg": str(e),
                         "status": getattr(e, "status_code", None)}

    S1, S2, S3, S4 = ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222",
                      "33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444")
    with db_session() as s:
        s.add_all([UserListV4(id=1, email="alice@x.com", full_name="Alice Smith"),
                   UserListV4(id=2, email="Bob@Example.com", full_name=None),
                   Ms2Job(id=7, public_title="Engineer")])
        s.add_all([Dv2ChallengeSubmit(submit_id=101, user_id=1, challenge_id=1, job_id=7),
                   Dv2ChallengeSubmit(submit_id=102, user_id=2, challenge_id=1, job_id=None)])
        snap = BuddyProfileSnapshot(user_id=1, source_types=["resume"], raw_profile={"name": "Alice"}, checksum="c")
        s.add(snap); s.flush()
        def sess(sid, user, created, submit, **kw):
            s.add(BuddyInterviewSession(id=sid, user_id=user, profile_snapshot_id=snap.id, submit_id=submit,
                                       track_challenge_id=50, created_at=created, **kw))
        sess(S1, 1, D(2026, 10, 1, 10), 101, status="completed", completed_at=D(2026, 10, 1, 10, 30),
             started_at=D(2026, 10, 1, 10, 0, 5), duration_seconds=600)
        sess(S2, 2, D(2026, 10, 2, 9), 102, status="in_progress")
        # 0.6 ms → a MySQL datetime(3) column stores .001
        sess(S3, 1, D(2026, 10, 3, 8, 0, 0, 600), 999, status="completed", completed_at=D(2026, 10, 3, 8, 10),
             duration_seconds=120)
        sess(S4, 2, D(2026, 9, 1), 999, status="created")
        s.flush()
        s.add_all([
            BuddyInterviewTurn(session_id=S1, sequence_num=1, role="interviewer", content_text="Q1?",
                              started_at=D(2026, 10, 1, 10, 0, 6)),
            BuddyInterviewTurn(session_id=S1, sequence_num=2, role="candidate", content_text="hello",
                              answer_duration_ms=30000, started_at=D(2026, 10, 1, 10, 0, 10),
                              audio_gcs_path="buddy/s1/a2.webm"),
            BuddyInterviewTurn(session_id=S1, sequence_num=3, role="interviewer", content_text=None,
                              episode_video_offset_ms=777, tts_audio_gcs_path="buddy/s1/tts/3.mp3"),
            BuddyInterviewTurn(session_id=S1, sequence_num=4, role="candidate", content_text="wörld\U0001F600",
                              answer_duration_ms=45000, started_at=D(2026, 10, 1, 10, 0, 1)),
        ])
        for ct, model, i, c, o in [("m4_evaluator", "gpt-4o", 1000, 200, 300),
                                   ("m4_evaluator", "gpt-4o-mini", 5000, None, 100),
                                   ("m1_plan", "unknown-model", 20000, 0, 4000)]:
            s.add(BuddyLlmCall(session_id=S1, call_type=ct, provider="openai", model=model, request={},
                              input_tokens=i, cache_read_input_tokens=c, output_tokens=o))
        s.add_all([BuddyRiskFlag(session_id=S1, flag="a", severity="low", description="d"),
                   BuddyRiskFlag(session_id=S1, flag="b", severity="low", description="d"),
                   BuddyRiskFlag(session_id=S2, flag="c", severity="low", description="d"),
                   BuddyReviewerDisposition(session_id=S1, reviewer_user_id=9, action="approve_proceed")])
        live = BuddyLivenessResult(session_id=S1, challenge_type="periodic_presence_check", outcome="detected",
                                  created_at=D(2026, 10, 1, 10, 1, 5, 400000))
        s.add(live); s.flush()
        s.add_all([
            BuddyMediaArtifact(session_id=S1, type="snapshot", gcs_bucket="local",
                              gcs_path="buddy/s1/face_snapshots/1790000000123-abc.jpg", mime_type="image/jpeg",
                              liveness_result_id=live.id, sequence_num=1, size_bytes=2048,
                              created_at=D(2026, 10, 1, 10, 1, 6)),
            BuddyMediaArtifact(session_id=S1, type="snapshot", gcs_bucket="local", gcs_path="legacy.jpg",
                              mime_type="image/jpeg", created_at=D(2026, 10, 1, 9, 59, 59, 500000)),
            BuddyMediaArtifact(session_id=S3, type="snapshot", gcs_bucket="local",
                              gcs_path="buddy/s3/face_snapshots/99999999999999999-x.jpg", mime_type="image/jpeg",
                              created_at=D(2026, 10, 3, 8, 1)),
        ])

    rs = ReviewerService()
    def ids(r):
        return [x["sessionId"] for x in r["sessions"]]
    call("list_default", lambda: rs.list_sessions({}))
    call("list_name", lambda: ids(rs.list_sessions({"nameFilter": "  ALICE "})))
    call("list_email", lambda: ids(rs.list_sessions({"emailFilter": "example"})))
    call("list_blank_name", lambda: ids(rs.list_sessions({"nameFilter": "   "})))
    call("list_completed_asc", lambda: ids(rs.list_sessions({"sortBy": "completedAt", "sortDir": "ASC"})))
    call("list_duration_desc", lambda: ids(rs.list_sessions({"sortBy": "durationSeconds", "sortDir": "DESC"})))
    call("list_bad_dir", lambda: ids(rs.list_sessions({"sortDir": "asc"})))
    call("list_bad_sort", lambda: ids(rs.list_sessions({"sortBy": "nope"})))
    call("list_page2", lambda: (lambda r: [ids(r), r["total"], r["page"], r["pageSize"]])(
        rs.list_sessions({"page": 2, "pageSize": 3})))
    call("list_pagesize_cap", lambda: rs.list_sessions({"pageSize": 500})["pageSize"])
    call("list_dates", lambda: ids(rs.list_sessions({"dateFrom": "2026-10-02T00:00:00.000Z",
                                                     "dateTo": "2026-10-02T09:00:00.000Z"})))
    call("list_user_status", lambda: ids(rs.list_sessions({"userId": 1, "status": "completed"})))
    call("get_session_s1", lambda: rs.get_session(S1))
    call("get_session_missing", lambda: rs.get_session("99999999-9999-4999-8999-999999999999"))
    call("cost_s1", lambda: rs.get_session_cost_breakdown(S1))
    call("cost_missing", lambda: rs.get_session_cost_breakdown("99999999-9999-4999-8999-999999999999"))
    call("faces_s1", lambda: rs.get_face_snapshots(S1))
    call("faces_s3", lambda: rs.get_face_snapshots(S3))
    call("transcript_s1", lambda: rs.get_transcript(S1))
    call("profile_s1", lambda: rs.get_profile_snapshot(S1))
    call("disp_dup", lambda: rs.record_disposition(S1, 5, {"action": "reject"}).id)
    call("disp_bad_action", lambda: rs.record_disposition(S2, 5, {"action": "bogus"}).id)
    call("disp_ok", lambda: rs.record_disposition(S2, 5, {"action": "reject", "notes": "n" * 199 + "\U0001F600xyz"}).action)
    def audit_notes():
        with db_session() as s:
            row = s.query(BuddyAuditLog).filter(BuddyAuditLog.session_id == S2,
                                               BuddyAuditLog.action == "disposition.submitted").one()
            return row.payload if hasattr(row, "payload") else row.details
    call("disp_audit", audit_notes)
    out["llm_costs"] = [llm_call_cost_usd("gpt-4o", 1000, 200, 300), llm_call_cost_usd("gpt-4o-mini", 5000, None, 100),
                        llm_call_cost_usd("unknown-model", 20000, 0, 4000)]

    # ── BuddyAiPromptService ────────────────────────────────────────────────
    with db_session() as s:
        s.add(Dv2ChallengeType(challenge_type_id=9, type_name="Buddy", type_key="ALAN_INTERVIEW"))
        s.add_all([Dv2Challenge(challenge_id=5, challenge_type_id=9, challenge_name="gamma", active=1),
                   Dv2Challenge(challenge_id=6, challenge_type_id=9, challenge_name="Beta", active=1),
                   Dv2Challenge(challenge_id=7, challenge_type_id=9, challenge_name="alpha", active=1),
                   Dv2Challenge(challenge_id=8, challenge_type_id=9, challenge_name="inactive", active=0),
                   BuddyAiModel(id=1, model_name="gpt-4o", provider="openai", is_active=1),
                   BuddyAiModel(id=2, model_name="Claude-x", provider="Anthropic", is_active=1),
                   BuddyAiModel(id=3, model_name="b-model", provider="anthropic", is_active=1),
                   BuddyAiModel(id=4, model_name="off", provider="openai", is_active=0)])
    ps = BuddyAiPromptService()
    call("challenges", lambda: [c["challengeName"] for c in ps.get_buddy_challenges()])
    call("models", lambda: [m["modelName"] for m in ps.get_models()["models"]])
    call("create_v1", lambda: ps.create_prompt({"promptKey": "m1_plan", "version": "1", "content": "c1"}, 3)["prompt"])
    call("create_dup", lambda: ps.create_prompt({"promptKey": "m1_plan", "version": "1", "content": "x"}, 3))
    call("create_bad_challenge", lambda: ps.create_prompt({"promptKey": "k", "version": "1", "content": "x",
                                                            "challengeId": 999}, 3))
    call("create_bad_model", lambda: ps.create_prompt({"promptKey": "k", "version": "1", "content": "x",
                                                        "modelId": 42}, 3))
    call("create_v2", lambda: ps.create_prompt({"promptKey": "m1_plan", "version": "2", "content": "c2",
                                                 "modelId": 1, "description": ""}, None)["prompt"])
    call("create_other", lambda: ps.create_prompt({"promptKey": "A_key", "version": "1", "content": "a",
                                                    "isActive": False}, 3)["prompt"]["isActive"])
    call("list_all", lambda: [(p["promptKey"], p["version"], p["isActive"]) for p in
                              ps.get_prompts({"limit": 0, "offset": 0})["prompts"]])
    call("list_active", lambda: [(p["promptKey"], p["version"]) for p in
                                 ps.get_prompts({"limit": 10, "offset": 0, "filterActiveOnly": True})["prompts"]])
    call("list_page", lambda: (lambda r: [[p["version"] for p in r["prompts"]], r["total"]])(
        ps.get_prompts({"limit": 1, "offset": 1, "filterPromptKey": "m1_plan"})))
    def v_ids():
        r = ps.get_prompts({"limit": 10, "offset": 0, "filterPromptKey": "m1_plan"})["prompts"]
        return {p["version"]: p["id"] for p in r}
    call("update_collision", lambda: ps.update_prompt({"id": v_ids()["2"], "version": "1"}, 3))
    call("update_blank_version", lambda: ps.update_prompt({"id": v_ids()["2"], "version": "  "}, 3))
    call("update_ok", lambda: ps.update_prompt({"id": v_ids()["1"], "isActive": True, "description": "",
                                                "content": None, "version": " 1b "}, 3)["prompt"])
    call("after_update_active", lambda: [(p["version"], p["isActive"]) for p in
                                         ps.get_prompts({"limit": 10, "offset": 0, "filterPromptKey": "m1_plan"})["prompts"]])
    call("update_missing", lambda: ps.update_prompt({"id": "nope"}, 3))
    call("copy_same", lambda: ps.copy_prompts({"sourceChallengeId": 5, "targetChallengeId": 5}, 3))
    call("copy_1", lambda: ps.copy_prompts({"targetChallengeId": 5}, 3))
    call("copy_2", lambda: ps.copy_prompts({"targetChallengeId": 5}, 3))
    call("copy_3", lambda: ps.copy_prompts({"targetChallengeId": 5, "overwrite": True, "activeOnly": False}, 3))

    # ── policies / prompt library ──────────────────────────────────────────
    pol = BuddyPolicyService()
    call("pol_1", lambda: pol.create_policy({"rulesetId": "r", "rules": {"a": 1}}, 4)["policy"])
    call("pol_2", lambda: pol.create_policy({"rulesetId": "r", "rules": {}, "isActive": True}, 4)["policy"]["version"])
    call("pol_3", lambda: pol.create_policy({"rulesetId": "other", "rules": {}, "isActive": True, "version": 7}, 4)["policy"]["version"])
    call("pol_list", lambda: [(p["rulesetId"], p["version"], p["isActive"]) for p in pol.list_policies()["policies"]])
    lib = BuddyPromptLibraryService()
    call("lib_1", lambda: lib.create_prompt({"promptId": "p", "interviewStage": "b", "goal": "g", "promptText": "t",
                                             "expectedSignalTypes": ["x"]})["prompt"])
    call("lib_2", lambda: lib.create_prompt({"promptId": "p", "interviewStage": "A", "goal": "g", "promptText": "t",
                                             "expectedSignalTypes": [], "isActive": False})["prompt"])
    call("lib_list", lambda: [(p["interviewStage"], p["version"], p["isActive"]) for p in lib.list_prompts()["prompts"]])

    # ── buddy_interview ─────────────────────────────────────────────────────
    from buddy.services.buddy_interview import _platform
    from buddy.services.buddy_interview.fetch_user_buddy_interview_status_use_case import FetchUserBuddyInterviewStatusUseCase
    from buddy.services.buddy_interview.get_test_status_use_case import BuddyInterviewGetTestStatusUseCase
    with db_session() as s:
        s.add_all([Dv2ChallengeSubmit(submit_id=301, user_id=1, challenge_id=5, challenge_duration=None),
                   Dv2TrackChallenge(track_challenge_id=401, user_id=1, challenge_id=5, submit_id=301,
                                     solution_submitted=None, current_step=2, bypass=0),
                   Dv2ChallengeSubmit(submit_id=302, user_id=1, challenge_id=6, challenge_duration=60),
                   Dv2TrackChallenge(track_challenge_id=402, user_id=1, challenge_id=6, submit_id=302,
                                     solution_submitted=0, current_step=1, bypass=0),
                   Dv2TrackChallengeSession(track_challenge_id=402, start_at=D.utcnow())])
        c5 = s.get(Dv2Challenge, 5); c5.proctoring_type = "NONE"; c5.icon = None
        c6 = s.get(Dv2Challenge, 6); c6.challenge_duration = 30; c6.icon = "beta.png"
        c7 = s.get(Dv2Challenge, 7); c7.challenge_duration = None
    def status_for(cid, uid):
        with db_session() as s:
            return _platform.get_challenge_status_for_user(s, {"challengeId": cid, "challengeDuration": None,
                                                               "challengeTypeId": 9}, uid)
    call("status_null_solution", lambda: status_for(5, 1))
    call("status_in_progress", lambda: {k: v for k, v in status_for(6, 1).items() if k != "timePassedInSec"})
    call("status_todo", lambda: status_for(7, 1))
    call("fetch_status", lambda: FetchUserBuddyInterviewStatusUseCase().run(1, {"ids": [5, 6, 7, 5]}))
    call("test_status_401", lambda: BuddyInterviewGetTestStatusUseCase().run(401, 1))

    print("@@JSON@@" + json.dumps(out, default=str))
    '''
)


@pytest.fixture(scope="module")
def results():
    tmp = tempfile.mkdtemp(prefix="buddy-reviewer-admin-")
    env = dict(os.environ)
    env.update(
        {
            "BUDDY_DATABASE_URL": f"sqlite:///{tmp}/alan.db",
            "BUDDY_DATA_DIR": tmp,
            "BUDDY_SKIP_SEED": "1",
            "BUDDY_DISABLE_SWEEPER": "1",
            "MATCHING_SERVICE_BASE_URL": "https://match.example.com/",
            "PYTHONPATH": str(BACKEND),
        }
    )
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=str(BACKEND), env=env, capture_output=True, text=True, timeout=180
    )
    assert "@@JSON@@" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-5000:]
    return json.loads(proc.stdout.split("@@JSON@@", 1)[1])


S1, S2, S3, S4 = (
    "11111111-1111-4111-8111-111111111111",
    "22222222-2222-4222-8222-222222222222",
    "33333333-3333-4333-8333-333333333333",
    "44444444-4444-4444-8444-444444444444",
)

# sql-fragments.ts constants (verified bit-identical by test_parity_monitoring_rates).
from buddy.services.admin.buddy_monitoring_service.sql_fragments import (  # noqa: E402
    RTK_RECORDING_COST_PER_SECOND,
    RTK_VIDEO_COST_PER_SECOND,
    STT_INPUT_COST_PER_SECOND,
    STT_OUTPUT_COST_PER_CHAR,
    TTS_COST_PER_CHAR,
)


def _round4(n: float) -> float:
    import math

    x = n * 10000
    r = math.floor(x)
    return (r + 1 if x - r >= 0.5 else r) / 10000


def ok(results, key):
    entry = results[key]
    assert "ok" in entry, entry
    return entry["ok"]


def err(results, key):
    entry = results[key]
    assert "err" in entry, entry
    return entry


# ── ReviewerService ──────────────────────────────────────────────────────────
def test_list_sessions_default_sort_and_shape(results):
    r = ok(results, "list_default")
    # ORDER BY s.createdAt DESC: S3 (10-03) > S2 (10-02) > S1 (10-01) > S4 (09-01)
    assert [s["sessionId"] for s in r["sessions"]] == [S3, S2, S1, S4]
    assert (r["total"], r["page"], r["pageSize"]) == (4, 1, 20)
    by = {s["sessionId"]: s for s in r["sessions"]}
    # S1: user 1 full_name; job 7 → public_title 'Engineer'; trailing '/' of the base url stripped
    assert by[S1]["candidateName"] == "Alice Smith"
    assert by[S1]["jobId"] == 7 and by[S1]["matchingJobName"] == "Engineer"
    assert by[S1]["matchingJobUrl"] == "https://match.example.com/job/7"
    assert by[S1]["matchingScoreDetailUrl"] == f"https://match.example.com/alan-score-detail/{S1}"
    assert (by[S1]["riskFlagCount"], by[S1]["dispositionCount"]) == (2, 1)
    assert by[S1]["completedAt"] == "2026-10-01T10:30:00.000Z"
    # S2: full_name NULL → `fullName ?? email`; submit 102 has job_id NULL → null job fields
    assert by[S2]["candidateName"] == "Bob@Example.com"
    assert (by[S2]["jobId"], by[S2]["matchingJobName"], by[S2]["matchingJobUrl"]) == (None, None, None)
    assert by[S2]["completedAt"] is None and by[S2]["riskFlagCount"] == 1 and by[S2]["dispositionCount"] == 0
    # S3: created_at 08:00:00.000600 → datetime(3) stores .001 (rounded half up)
    assert by[S3]["createdAt"] == "2026-10-03T08:00:00.001Z"
    # S3 has no submit row (999) → jobId null
    assert by[S3]["jobId"] is None


def test_list_session_cost_total(results):
    r = ok(results, "list_default")
    brain = sum(results["llm_costs"])
    # candidateSec = (30000 + 45000) / 1000 = 75; candidateChars = len('hello') + CHAR_LENGTH('wörld😀') = 5 + 6
    # interviewerChars = len('Q1?') + COALESCE(NULL, 0) = 3; meeting = 600 s
    expected = _round4(
        brain
        + 600 * RTK_VIDEO_COST_PER_SECOND
        + 600 * RTK_RECORDING_COST_PER_SECOND
        + 75 * STT_INPUT_COST_PER_SECOND
        + 11 * STT_OUTPUT_COST_PER_CHAR
        + 3 * TTS_COST_PER_CHAR
    )
    by = {s["sessionId"]: s for s in r["sessions"]}
    assert by[S1]["totalCostUsd"] == pytest.approx(expected, abs=1e-12)
    # S3: no turns / calls; 120 s of meeting
    assert by[S3]["totalCostUsd"] == pytest.approx(
        _round4(120 * RTK_VIDEO_COST_PER_SECOND + 120 * RTK_RECORDING_COST_PER_SECOND), abs=1e-12
    )
    assert by[S2]["totalCostUsd"] == 0


def test_list_sessions_filters_sorting_paging(results):
    # LIKE '%ALICE%' on full_name (trimmed, case-insensitive collation)
    assert ok(results, "list_name") == [S3, S1]
    assert ok(results, "list_email") == [S2, S4]  # created DESC: 10-02 before 09-01
    # whitespace-only filter → `params.nameFilter.trim()` falsy → no filter
    assert ok(results, "list_blank_name") == [S3, S2, S1, S4]
    # completedAt ASC: NULLs first (S2, S4 in created order is undefined → by insertion), then 10-01, 10-03
    first_two = ok(results, "list_completed_asc")[:2]
    assert sorted(first_two) == sorted([S2, S4]) and ok(results, "list_completed_asc")[2:] == [S1, S3]
    # any entity property is a valid TypeORM sort key: duration DESC → 600, 120, then NULLs last
    assert ok(results, "list_duration_desc")[:2] == [S1, S3]
    # TypeORM orderBy only accepts exactly 'ASC' / 'DESC'; unknown property → query error (500)
    assert err(results, "list_bad_dir")["err"] == "RuntimeError"
    assert err(results, "list_bad_sort")["err"] == "RuntimeError"
    # page 2 of size 3 → the 4th row; total counts all matches
    assert ok(results, "list_page2") == [[S4], 4, 2, 3]
    assert ok(results, "list_pagesize_cap") == 100
    # createdAt >= 10-02T00:00Z AND createdAt <= 10-02T09:00Z (inclusive) → S2 only
    assert ok(results, "list_dates") == [S2]
    assert ok(results, "list_user_status") == [S3, S1]


def test_get_session(results):
    item = ok(results, "get_session_s1")
    listed = {s["sessionId"]: s for s in ok(results, "list_default")["sessions"]}[S1]
    assert item == listed
    e = err(results, "get_session_missing")
    assert e["status"] == 404 and e["msg"] == "Buddy session 99999999-9999-4999-8999-999999999999 not found"


def test_cost_breakdown(results):
    r = ok(results, "cost_s1")
    gpt4o, mini, unknown = results["llm_costs"]
    brain_lines = [b for b in r["breakdown"] if b["surface"].startswith("brain:")]
    # GROUP BY call_type ORDER BY totalCostUsd DESC
    by_type = {"m4_evaluator": gpt4o + mini, "m1_plan": unknown}
    expected_order = sorted(by_type, key=lambda k: by_type[k], reverse=True)
    assert [b["surface"] for b in brain_lines] == [f"brain:{k}" for k in expected_order]
    m4 = next(b for b in brain_lines if b["surface"] == "brain:m4_evaluator")
    # SUM(COALESCE(x,0)) per type; calls = COUNT(*)
    assert (m4["callsOrUnits"], m4["inputTokens"], m4["cachedTokens"], m4["outputTokens"]) == (2, 6000, 200, 400)
    voice = r["breakdown"][len(brain_lines):]
    assert [v["surface"] for v in voice] == [
        "voice:stt_audio_input_minutes",
        "voice:stt_text_output_chars",
        "voice:tts_synthesis_chars",
        "recording:rtk_video_minutes",
        "recording:rtk_recording_minutes",
    ]
    # Math.round(75/60 = 1.25) = 1; 11 chars; 3 chars; Math.round(600/60) = 10 (twice)
    assert [v["callsOrUnits"] for v in voice] == [1, 11, 3, 10, 10]
    assert all(v["inputTokens"] is None and v["outputTokens"] is None for v in voice)
    brain = gpt4o + mini + unknown
    voice_cost = 75 * STT_INPUT_COST_PER_SECOND + 11 * STT_OUTPUT_COST_PER_CHAR + 3 * TTS_COST_PER_CHAR
    rec = 600 * RTK_VIDEO_COST_PER_SECOND + 600 * RTK_RECORDING_COST_PER_SECOND
    assert r["brainCostUsd"] == pytest.approx(_round4(brain), abs=1e-12)
    assert r["voiceCostUsd"] == pytest.approx(_round4(voice_cost), abs=1e-12)
    assert r["recordingCostUsd"] == pytest.approx(_round4(rec), abs=1e-12)
    assert r["totalCostUsd"] == pytest.approx(_round4(brain + voice_cost + rec), abs=1e-12)
    assert err(results, "cost_missing")["status"] == 404


def test_face_snapshots(results):
    r = ok(results, "faces_s1")
    snaps = {s["gcsPath"]: s for s in r["snapshots"]}
    a1 = snaps["buddy/s1/face_snapshots/1790000000123-abc.jpg"]
    # capturedAt = new Date(1790000000123).toISOString()
    assert a1["capturedAt"] == datetime.fromtimestamp(1790000000.123, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.123Z"
    )
    # linked check created 10:01:05.400, interview started 10:00:05 → Math.round(60.4) = 60
    assert (a1["challengeType"], a1["faceDetected"], a1["secondsFromStart"]) == ("periodic_presence_check", True, 60)
    assert a1["sizeBytes"] == 2048 and a1["sequenceNum"] == 1
    legacy = snaps["legacy.jpg"]
    # unlinked → artifact createdAt 09:59:59.500 → Math.round(-5.5) = -5 (JS rounds .5 toward +∞)
    assert (legacy["capturedAt"], legacy["challengeType"], legacy["faceDetected"]) == (None, None, None)
    assert legacy["secondsFromStart"] == -5
    # a 17-digit epoch (> 8.64e15 ms) is an Invalid Date → toISOString() throws RangeError → 500
    assert "err" in results["faces_s3"]


def test_transcript(results):
    r = ok(results, "transcript_s1")
    t = {x["sequenceNum"]: x for x in r["turns"]}
    # origin = session.startedAt 10:00:05 → offsets max(0, start - origin)
    assert t[1]["episodeVideoOffsetMs"] == 1000 and t[2]["episodeVideoOffsetMs"] == 5000
    # turn 4 started BEFORE the origin → clamped to 0; turn 3 has no startedAt → stored offset
    assert t[4]["episodeVideoOffsetMs"] == 0 and t[3]["episodeVideoOffsetMs"] == 777
    # questionText of a candidate turn = interviewer turn at sequenceNum - 1 (`?? null`)
    assert t[2]["questionText"] == "Q1?" and t[4]["questionText"] is None
    assert t[2]["answerText"] == "hello" and t[1]["answerText"] is None
    assert t[2]["audioPlaybackUrl"] == "buddy/s1/a2.webm" and t[3]["audioPlaybackUrl"] == "buddy/s1/tts/3.mp3"


def test_profile_snapshot(results):
    r = ok(results, "profile_s1")
    assert r["rawProfile"] == {"name": "Alice"} and r["sessionId"] == S1


def test_dispositions(results):
    # existing disposition is checked BEFORE the action is validated
    e = err(results, "disp_dup")
    assert e["status"] == 422 and e["msg"] == "A disposition already exists for this session. Override is required."
    e = err(results, "disp_bad_action")
    assert e["status"] == 422 and e["msg"] == "Unsupported reviewer action: bogus"
    assert ok(results, "disp_ok") == "reject"
    payload = ok(results, "disp_audit")
    # notes.slice(0, 200) counts UTF-16 units: 199 'n' + the high surrogate of 😀
    assert payload["notes"] == "n" * 199 + "\ud83d"


# ── BuddyAiPromptService ──────────────────────────────────────────────────────
def test_buddy_challenges_and_models_sorting(results):
    # ORDER BY challengeName ASC under a case-insensitive collation; inactive excluded
    assert ok(results, "challenges") == ["alpha", "Beta", "gamma"]
    # ORDER BY provider ASC, modelName ASC (ci): anthropic/Anthropic tie → model b-model < Claude-x
    assert ok(results, "models") == ["b-model", "Claude-x", "gpt-4o"]


def test_prompt_create_rules(results):
    p1 = ok(results, "create_v1")
    assert (p1["isActive"], p1["createdBy"], p1["challengeId"], p1["modelName"]) == (1, "3", None, None)
    e = err(results, "create_dup")
    assert e["status"] == 422
    assert e["msg"] == "A prompt already exists for key='m1_plan' challenge=global version='1'."
    assert err(results, "create_bad_challenge")["msg"] == "Challenge 999 not found."
    assert err(results, "create_bad_model")["msg"] == "Model id 42 is not in the allowed model list."
    p2 = ok(results, "create_v2")
    # description '' → `|| null`; createdBy undefined → null; model joined
    assert (p2["description"], p2["createdBy"], p2["modelName"]) == (None, None, "gpt-4o")
    assert ok(results, "create_other") == 0


def test_prompt_listing(results):
    # limit 0 → TypeORM take(0) adds no LIMIT; default order promptKey ASC (ci), version DESC;
    # creating v2 active deactivated v1
    assert [tuple(x) for x in ok(results, "list_all")] == [("A_key", "1", 0), ("m1_plan", "2", 1), ("m1_plan", "1", 0)]
    assert [tuple(x) for x in ok(results, "list_active")] == [("m1_plan", "2")]
    assert ok(results, "list_page") == [["1"], 2]


def test_prompt_update_rules(results):
    e = err(results, "update_collision")
    assert e["msg"] == "Another prompt already exists for key='m1_plan' challenge=global version='1'."
    assert err(results, "update_blank_version")["msg"] == "Version cannot be empty."
    p = ok(results, "update_ok")
    # version trimmed; content null → untouched; description '' → null; activation
    assert (p["version"], p["content"], p["description"], p["isActive"]) == ("1b", "c1", None, 1)
    # activating 1b deactivates the other active row for the same key + challenge
    assert sorted(map(tuple, ok(results, "after_update_active"))) == [("1b", 1), ("2", 0)]
    assert err(results, "update_missing")["msg"] == "Prompt not found"


def test_prompt_copy_rules(results):
    assert err(results, "copy_same")["msg"] == "Source and target challenge must be different."
    # active global rows only: m1_plan@1b (the only active one)
    assert ok(results, "copy_1") == {"copiedCount": 1, "skippedCount": 0, "overwrittenCount": 0, "skippedKeys": []}
    assert ok(results, "copy_2") == {
        "copiedCount": 0,
        "skippedCount": 1,
        "overwrittenCount": 0,
        "skippedKeys": ["m1_plan@1b"],
    }
    r = ok(results, "copy_3")
    # activeOnly false → all 3 global rows; 1b collides → overwritten; 2 and A_key@1 copied
    assert (r["copiedCount"], r["overwrittenCount"], r["skippedCount"]) == (2, 1, 0)


# ── policies / prompt library ────────────────────────────────────────────────
def test_policy_versioning(results):
    p1 = ok(results, "pol_1")
    assert (p1["version"], p1["isActive"], p1["createdBy"], p1["description"]) == (1, False, 4, None)
    assert p1["createdAt"].endswith("Z") and len(p1["createdAt"]) == 24
    assert ok(results, "pol_2") == 2  # max(existing for ruleset) + 1
    assert ok(results, "pol_3") == 7
    pols = [tuple(x) for x in ok(results, "pol_list")]
    # newest first; publishing an active version deactivates every other active row
    assert pols == [("other", 7, True), ("r", 2, False), ("r", 1, False)]


def test_prompt_library(results):
    l1 = ok(results, "lib_1")
    assert (l1["version"], l1["isActive"], l1["claimCategory"], l1["followupLogic"]) == (1, True, None, None)
    l2 = ok(results, "lib_2")
    assert (l2["version"], l2["isActive"]) == (2, False)
    # ORDER BY interviewStage ASC (case-insensitive), promptId ASC
    assert [tuple(x) for x in ok(results, "lib_list")] == [("A", 2, False), ("b", 1, True)]


# ── buddy_interview ───────────────────────────────────────────────────────────
def test_challenge_status_for_user(results):
    st = ok(results, "status_null_solution")
    # solution_submitted NULL: `null == false` is false → COMPLETED; duration NULL → `null * 60` = 0
    assert st["state"] == "COMPLETED" and st["challengeDurationInSec"] == 0 and "submitTime" in st
    st = ok(results, "status_in_progress")
    assert st["state"] == "IN_PROGRESS" and st["challengeDurationInSec"] == 3600 and "submitTime" not in st
    st = ok(results, "status_todo")
    # never attempted: `challenge.challengeDuration * 60` with null → 0; submitTime/submitId undefined
    assert st == {"challengeDurationInSec": 0, "timePassedInSec": 0, "state": "TODO", "passed": False}


def test_fetch_user_status(results):
    r = ok(results, "fetch_status")["challenges"]
    # _.uniq keeps first occurrence order: 5, 6, 7
    assert [c["challengeId"] for c in r] == [5, 6, 7]
    by = {c["challengeId"]: c for c in r}
    assert "icon" not in by[5] and by[6]["icon"].endswith("/icon/beta.png")
    assert "submitTime" not in by[6]["currentState"] and by[5]["currentState"]["durationInSec"]["total"] == 0
    assert by[7]["currentState"]["state"] == "TODO" and by[7]["passed"] is False


def test_get_test_status(results):
    r = ok(results, "test_status_401")
    # submit 301 has challenge_duration NULL → `null * 60` = 0; challenge 5 has no icon → key absent
    assert r["currentState"]["durationInSec"]["total"] == 0
    assert "icon" not in r["challenge"]
    assert r["recording"] is None and r["currentState"]["step"] == 2
