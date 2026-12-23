"""Scenario tests for buddy.services.admin.buddy_monitoring_service (port of
server/services/admin/AlanMonitoringService/index.ts).

A throwaway SQLite DB is seeded in a subprocess (so `BUDDY_DATABASE_URL` is set
before `buddy.db` is imported) and `get_overview()` is run over a 2-day window.
Every expected value below is derived by hand from the TS SQL + post-processing
(derivations in the comments), including the MySQL-specific semantics the port
emulates: AVG over INT columns returns a DECIMAL rounded to 4 places,
`datetime(3)` columns round to milliseconds on write, `Math.round` rounds .5
toward +∞, `LIKE` is case-insensitive, `ORDER BY` uses a case-insensitive
collation, and the window is `created_at >= from AND created_at < to`.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import json, uuid
    from datetime import datetime as D

    from buddy.db import db_session, init_db
    init_db()
    from buddy.models.buddy import (BuddyAuditLog, BuddyInterviewSession, BuddyInterviewSessionFeedback,
                                  BuddyInterviewTurn, BuddyLlmCall, BuddyProfileSnapshot)
    from buddy.models.platform import Dv2ChallengeSubmit
    from buddy.services.admin.buddy_monitoring_service import BuddyMonitoringService

    ids = {}
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
        s.add(snap); s.flush()
        s.add_all([Dv2ChallengeSubmit(submit_id=101, user_id=1, challenge_id=1, job_id=7),
                   Dv2ChallengeSubmit(submit_id=102, user_id=1, challenge_id=1, job_id=7),
                   Dv2ChallengeSubmit(submit_id=103, user_id=1, challenge_id=1, job_id=8)])

        def sess(name, created, submit, **kw):
            row = BuddyInterviewSession(id=str(uuid.uuid4()), user_id=1, profile_snapshot_id=snap.id,
                                       submit_id=submit, track_challenge_id=1, created_at=created, **kw)
            s.add(row); ids[name] = row.id
            return row.id

        S1 = sess("S1", D(2026, 10, 1, 10), 101, started_at=D(2026, 10, 1, 10, 0, 5), status="completed",
                  recommended_action="proceed_to_next_stage", duration_seconds=600,
                  plan_generation_status="completed", fullscreen_exit_count=2, tab_switch_count=1,
                  external_screen_count=0)
        S2 = sess("S2", D(2026, 10, 1, 12), 102, started_at=D(2026, 10, 1, 12, 1), status="processing",
                  duration_seconds=300, plan_generation_status="failed", tab_switch_count=3,
                  external_screen_count=1)
        S3 = sess("S3", D(2026, 10, 2, 9), 103, status="created", plan_generation_status="running")
        S4 = sess("S4", D(2026, 10, 2, 23, 59, 59, 999000), 104, started_at=D(2026, 10, 2, 23, 59, 59, 999000),
                  status="in_progress", duration_seconds=301)
        SOUT = sess("SOUT", D(2026, 10, 3, 0, 0, 0), 101, started_at=D(2026, 10, 3, 0, 1),
                    status="completed", duration_seconds=1000)
        SBEFORE = sess("SBEFORE", D(2026, 9, 30, 23, 59, 59, 999000), 101, started_at=D(2026, 9, 30, 23, 59, 59),
                       status="completed", duration_seconds=1000)
        s.flush()

        def call(sid, ct, model, inp, cached, out, lat, err, at):
            s.add(BuddyLlmCall(session_id=sid, call_type=ct, provider="openai", model=model, request={},
                              input_tokens=inp, cache_read_input_tokens=cached, output_tokens=out,
                              latency_ms=lat, is_error=err, created_at=at))
        call(S1, "m1_plan", "gpt-5.4", 10000, 2000, 1000, 1000, 0, D(2026, 10, 1, 10, 1))
        call(S1, "m4_eval", "GPT-5.4-mini-2026", 1000, None, 100, 501, 0, D(2026, 10, 1, 10, 2))
        call(S2, "m4_eval", "claude-3-5-sonnet", 500, 800, None, None, 1, D(2026, 10, 1, 12, 1))
        call(S4, "m4_eval", "gpt-4o-mini", 2000, 0, 500, 300, 0, D(2026, 10, 2, 23, 0))
        call(SOUT, "m1_plan", "gpt-4o", 1000000, None, 0, 2000, 0, D(2026, 10, 2, 1, 0))
        call(S1, "m1_plan", "gpt-5.4", 10 ** 6, 0, 10 ** 6, 5, 0, D(2026, 10, 3, 0, 0, 0))  # excluded (to is exclusive)

        def turn(sid, seq, role, **kw):
            s.add(BuddyInterviewTurn(session_id=sid, sequence_num=seq, role=role, **kw))
        turn(S1, 1, "interviewer", content_text="Hello there", tts_generated_ms=400, tts_provider="cartesia",
             tts_delivery_ms=3000, tts_playback_started_at=D(2026, 10, 1, 10, 0, 10))
        turn(S1, 2, "candidate", content_text="My answer é", answer_duration_ms=20000,
             response_start_latency_ms=800, ended_at=D(2026, 10, 1, 10, 0, 40))
        turn(S1, 3, "interviewer", content_text="Next?", tts_generated_ms=600, tts_provider="",
             tts_delivery_ms=1000, tts_playback_started_at=D(2026, 10, 1, 10, 0, 41, 500400))
        turn(S1, 4, "candidate", content_text="ok", answer_duration_ms=4000, response_start_latency_ms=200)
        turn(S2, 1, "interviewer", content_text="Hi", tts_provider="cartesia")
        turn(S2, 2, "candidate", content_text=None, answer_duration_ms=120000, response_start_latency_ms=1001,
             ended_at=D(2026, 10, 1, 12, 5, 0))
        turn(S2, 3, "interviewer", content_text=None, tts_playback_started_at=D(2026, 10, 1, 12, 5, 0, 250500))
        turn(S4, 1, "candidate", content_text="x" * 10, ended_at=D(2026, 10, 2, 23, 59, 59, 999000))
        turn(S4, 2, "interviewer", content_text="abc", tts_generated_ms=500, tts_provider="openai",
             tts_playback_started_at=D(2026, 10, 3, 0, 1, 30))
        turn(SOUT, 1, "candidate", content_text="zzz", answer_duration_ms=5000)

        def audit(sid, action, at):
            s.add(BuddyAuditLog(session_id=sid, actor_type="system", action=action, created_at=at))
        for sid in (S1, S2, S3, S4):
            audit(sid, "session.created", D(2026, 10, 2, 9, 30) if sid in (S3, S4) else D(2026, 10, 1, 13))
        audit(S1, "session.created", D(2026, 10, 1, 13, 5))
        audit(S1, "session.consent_recorded", D(2026, 10, 1, 10, 0, 1))
        audit(S1, "session.consent_recorded", D(2026, 10, 1, 10, 0, 2))
        audit(S1, "session.device_check_passed", D(2026, 10, 1, 10, 0, 3))
        audit(S1, "session.room_entered", D(2026, 10, 1, 10, 0, 4))
        audit(S4, "session.room_entered", D(2026, 10, 3, 0, 0, 30))
        audit(S1, "session.interview_started", D(2026, 10, 1, 10, 0, 5))
        audit(S2, "session.interview_started", D(2026, 10, 1, 12, 1))
        audit(S1, "session.interview_completed", D(2026, 10, 1, 10, 10))
        audit(S1, "session.interview_completed", D(2026, 10, 1, 10, 11))
        audit(S2, "session.interview_completed", D(2026, 10, 1, 12, 6))
        audit(SOUT, "session.interview_completed", D(2026, 10, 2, 2, 0))
        audit(S1, "session.processing_complete", D(2026, 10, 1, 10, 15))
        audit(S1, "session.feedback_submitted", D(2026, 10, 1, 11))
        audit(S2, "session.feedback_submitted", D(2026, 10, 3, 1))
        audit(SOUT, "session.feedback_submitted", D(2026, 10, 2, 3))
        audit(S2, "session.processing_failed", D(2026, 10, 1, 12, 30))
        audit(S2, "session.processing_failed", D(2026, 10, 1, 12, 31))

        def fb(sid, rating, tags, comment, at):
            s.add(BuddyInterviewSessionFeedback(session_id=sid, rating=rating, tags=tags,
                                               comment=comment, created_at=at))
        fb(S1, 5, ["Felt natural", "Too fast"], "Great", D(2026, 10, 1, 11))
        fb(S2, None, ["Too fast"], "", D(2026, 10, 1, 13))
        fb(S4, 4, None, "meh", D(2026, 10, 3, 0, 10))
        fb(SOUT, 1, ["Too fast"], "bad", D(2026, 10, 3, 1))

    out = BuddyMonitoringService().get_overview({"from": "2026-10-01T00:00:00.000Z", "to": "2026-10-03T00:00:00.000Z"})
    print("@@" + json.dumps({"ids": ids, "out": out}))
    '''
)


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    db = tmp_path_factory.mktemp("mon") / "alan.db"
    env = {
        **os.environ,
        "BUDDY_DATABASE_URL": f"sqlite:///{db}",
        "BUDDY_SKIP_SEED": "1",
        "MATCHING_SERVICE_BASE_URL": "https://match.example/",
    }
    proc = subprocess.run([sys.executable, "-c", SCRIPT], cwd=BACKEND, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr[-4000:]
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith("@@")][-1]
    return json.loads(line[2:])


# Rate constants (rates.ts / sql-fragments.ts)
RTK_SEC = 0.004 / 60 + (0.01 * 2) / 60  # video + recording per second
STT_IN_SEC = (6000 / 60 / 1000000) * 2.5
STT_OUT_CHAR = (1 / 4 / 1000000) * 10
TTS_CHAR = 15 / 1000000

# Per-call LLM cost (LLM_CALL_COST_EXPR):
C1 = (8000 / 1e6) * 2.5 + (2000 / 1e6) * 0.25 + (1000 / 1e6) * 15  # gpt-5.4 -> 0.0355
C2 = (1000 / 1e6) * 0.75 + (100 / 1e6) * 4.5  # 'GPT-5.4-mini-2026' LIKE 'gpt-5.4-mini%' (ci) -> 0.0012
C3 = 0 + (800 / 1e6) * 0.25  # unknown model -> gpt-5.4; GREATEST(500-800,0)=0 -> 0.0002
C4 = (2000 / 1e6) * 0.15 + (500 / 1e6) * 0.6  # gpt-4o-mini -> 0.0006
C5 = (1000000 / 1e6) * 2.5  # gpt-4o, session outside window but call inside -> 2.5

# Per-session voice cost (turns derived table over ALL of a session's turns):
V1 = 600 * RTK_SEC + 24 * STT_IN_SEC + 13 * STT_OUT_CHAR + 16 * TTS_CHAR  # cand 24s, 13 chars (é = 1), int 16 chars
V2 = 300 * RTK_SEC + 120 * STT_IN_SEC + 0 + 2 * TTS_CHAR
V4 = 301 * RTK_SEC + 0 + 10 * STT_OUT_CHAR + 3 * TTS_CHAR


def js_round4(n):
    import math

    x = n * 10000
    r = math.floor(x)
    return (r + 1 if x - r >= 0.5 else r) / 10000


def test_tiles(result):
    t = result["out"]["tiles"]
    total = C1 + C2 + C3 + C4 + C5 + V1 + V2 + V4
    assert t == {
        "sessionsCreated": 4,  # S1..S4 (SOUT at `to` and SBEFORE excluded)
        "sessionsStarted": 3,  # S1, S2, S4
        "sessionsRoomEntered": 2,  # S1, S4 (audit time irrelevant, joined on session window)
        "sessionsCompleted": 2,  # S1 (x2 rows), S2; SOUT's event excluded by the session join
        "sessionsInProgress": 1,
        "sessionsProcessing": 1,
        "sessionsAbandoned": 0,
        "sessionsFailed": 0,
        "completionRate": 2 / 3,
        "passCount": 1,
        "recruiterReviewCount": 0,
        "fraudOpsCount": 0,
        "passRate": 1,  # 1 pass / 1 status=completed
        "avgDurationSeconds": 400.3333,  # MySQL AVG(INT) -> DECIMAL(.,4): 1201/3 -> "400.3333"
        "p75DurationSeconds": 600,  # [300,301,600][min(2, floor(3*.75))]
        "totalCostUsd": js_round4(total),
        "avgCostUsd": js_round4(total / 4),
        "scaffoldFallbackCount": 1,
        "feedbackSubmittedCount": 2,  # audit created_at in window, NOT joined: S1 + SOUT
    }
    assert t["totalCostUsd"] == 3.0543 and t["avgCostUsd"] == 0.7636


def test_funnel(result):
    f = result["out"]["funnel"]
    assert [(x["key"], x["label"], x["count"], x["instrumented"]) for x in f] == [
        ("session_created", "Session created", 4, True),
        ("consent_recorded", "Consent recorded", 1, True),  # distinct sessions
        ("device_check_passed", "Device check passed", 1, True),
        ("interview_started", "Interview started", 2, True),
        ("interview_completed", "Interview completed", 3, True),  # audit-window based: S1, S2, SOUT
        ("processing_complete", "Processing complete", 1, True),
        ("feedback_submitted", "Feedback submitted", 2, True),  # S1, SOUT (S2's row is after `to`)
    ]


def test_cost_breakdown(result):
    rows = {r["surface"]: r for r in result["out"]["costBreakdown"]}
    order = [r["surface"] for r in result["out"]["costBreakdown"]]
    assert order == [
        "brain:m1_plan", "brain:m4_eval",  # ORDER BY totalCostUsd DESC
        "voice:stt_audio_input_minutes", "voice:stt_text_output_chars", "voice:tts_synthesis_chars",
        "recording:rtk_video_minutes", "recording:rtk_recording_minutes", "TOTAL",
    ]
    assert rows["brain:m1_plan"] == {"surface": "brain:m1_plan", "callsOrUnits": 2, "inputTokens": 1010000,
                                     "cachedTokens": 2000, "outputTokens": 1000, "totalCostUsd": 2.5355,
                                     "avgCostPerSession": 0.6339}
    assert rows["brain:m4_eval"] == {"surface": "brain:m4_eval", "callsOrUnits": 3, "inputTokens": 3500,
                                     "cachedTokens": 800, "outputTokens": 600, "totalCostUsd": 0.002,
                                     "avgCostPerSession": 0.0005}
    # candidate seconds 24+120 = 144 -> Math.round(2.4) = 2 minutes, $0.036
    assert rows["voice:stt_audio_input_minutes"]["callsOrUnits"] == 2
    assert rows["voice:stt_audio_input_minutes"]["totalCostUsd"] == 0.036
    assert rows["voice:stt_audio_input_minutes"]["inputTokens"] is None
    assert rows["voice:stt_text_output_chars"]["callsOrUnits"] == 23  # 13 + 0 + 10
    assert rows["voice:stt_text_output_chars"]["totalCostUsd"] == 0.0001  # 5.75e-5
    assert rows["voice:tts_synthesis_chars"]["callsOrUnits"] == 21  # 16 + 2 + 3
    assert rows["voice:tts_synthesis_chars"]["totalCostUsd"] == 0.0003
    assert rows["voice:tts_synthesis_chars"]["avgCostPerSession"] == 0.0001  # 7.875e-5
    assert rows["recording:rtk_video_minutes"]["callsOrUnits"] == 20  # 1201/60
    assert rows["recording:rtk_video_minutes"]["totalCostUsd"] == 0.0801
    assert rows["recording:rtk_recording_minutes"]["totalCostUsd"] == 0.4003
    # TOTAL is the sum of the ALREADY-ROUNDED lines:
    # 2.5355 + 0.002 + 0.036 + 0.0001 + 0.0003 + 0.0801 + 0.4003 = 3.0543
    assert rows["TOTAL"]["totalCostUsd"] == js_round4(
        sum(r["totalCostUsd"] for r in result["out"]["costBreakdown"][:-1])
    ) == 3.0543
    assert rows["TOTAL"]["callsOrUnits"] == 4
    assert rows["TOTAL"]["avgCostPerSession"] == 0.7636


def test_cost_trend(result):
    assert result["out"]["costTrend"] == [
        # 10-01: S1+S2 voice + calls C1,C2,C3
        {"date": "2026-10-01", "sessions": 2, "totalCostUsd": js_round4(V1 + V2 + C1 + C2 + C3),
         "avgCostPerSession": js_round4((V1 + V2 + C1 + C2 + C3) / 2)},
        # 10-02: S3,S4 (23:59:59.999 still 10-02); calls C4, C5
        {"date": "2026-10-02", "sessions": 2, "totalCostUsd": js_round4(V4 + C4 + C5),
         "avgCostPerSession": js_round4((V4 + C4 + C5) / 2)},
    ]


def test_cost_by_job(result):
    assert result["out"]["costByJob"] == [
        # job 7: S1 + S2. brainCost is the non-aggregated `brain.cost` column under
        # GROUP BY cs.job_id -> one session's value (the first, S1: C1+C2).
        {"jobId": 7, "sessionsStarted": 2, "sessionsCompleted": 2, "sessionsInProgress": 0,
         "totalCostUsd": js_round4(C1 + C2 + V1 + V2), "avgCostPerSession": js_round4((C1 + C2 + V1 + V2) / 2)},
        # S4 has no dv2_challenge_submit row -> jobId NULL
        {"jobId": None, "sessionsStarted": 1, "sessionsCompleted": 0, "sessionsInProgress": 1,
         "totalCostUsd": js_round4(C4 + V4), "avgCostPerSession": js_round4(C4 + V4)},
    ]


def test_latency_trend_by_model(result):
    assert result["out"]["latencyTrendByModel"] == [
        # ORDER BY date, model under a case-insensitive collation: 'gpt-5.4' < 'GPT-5.4-mini-2026'
        {"date": "2026-10-01", "model": "gpt-5.4", "avgMs": 1000, "calls": 1},
        {"date": "2026-10-01", "model": "GPT-5.4-mini-2026", "avgMs": 501, "calls": 1},
        {"date": "2026-10-02", "model": "gpt-4o", "avgMs": 2000, "calls": 1},
        {"date": "2026-10-02", "model": "gpt-4o-mini", "avgMs": 300, "calls": 1},
    ]


def test_latency_by_call_type(result):
    assert result["out"]["latencyByCallType"] == [
        # ORDER BY calls DESC. AVG(501,NULL,300)=400.5 -> Math.round 401 (half up, not banker's)
        {"callType": "m4_eval", "callCount": 3, "errorRate": 1 / 3, "cacheHitRate": 1 / 3,
         "avgMs": 401, "p50Ms": 501, "p95Ms": 501},
        {"callType": "m1_plan", "callCount": 2, "errorRate": 0, "cacheHitRate": 0.5,
         "avgMs": 1500, "p50Ms": 2000, "p95Ms": 2000},
    ]


def test_token_usage(result):
    tu = result["out"]["tokenUsage"]
    m1 = C1 + C5
    m4 = C2 + C3 + C4
    assert tu == [
        {"callType": "m1_plan", "callCount": 2, "inputTokens": 1010000, "cachedTokens": 2000,
         "outputTokens": 1000, "inputCostUsd": js_round4(m1 * 1010000 / 1011000),
         "outputCostUsd": js_round4(m1 - m1 * 1010000 / 1011000), "totalCostUsd": js_round4(m1)},
        {"callType": "m4_eval", "callCount": 3, "inputTokens": 3500, "cachedTokens": 800,
         "outputTokens": 600, "inputCostUsd": js_round4(m4 * 3500 / 4100),
         "outputCostUsd": js_round4(m4 - m4 * 3500 / 4100), "totalCostUsd": js_round4(m4)},
    ]
    assert tu[0]["inputCostUsd"] == 2.533 and tu[1]["outputCostUsd"] == 0.0003


def test_voice_latency(result):
    v = result["out"]["voiceLatency"]
    assert v == {
        "avgTtsGeneratedMs": 500,  # AVG(400,600,500) over ALL turns of window sessions
        "avgTtsDeliveryMs": 2000,  # AVG(3000,1000)
        "avgAiToHumanMs": 667,  # AVG(800,200,1001) = "667.0000"
        "p95AiToHumanMs": 1001,
        # pairs (prev.ended_at -> cur.tts_playback_started_at, 0..60s):
        #   S1 2->3: 10:00:40.000 -> 10:00:41.5004 (stored .500) = 1500 ms
        #   S2 2->3: 12:05:00.000 -> 12:05:00.2505 (stored .251) = 251 ms
        #   S4 1->2: 90.001 s -> excluded
        # AVG = 875.5 -> Math.round 876 (without datetime(3) rounding it would be 875)
        "avgHumanToAiMs": 876,
        "p95HumanToAiMs": 1500,
        "p95TtsGeneratedMs": 600,
        "ttsByProvider": [
            {"provider": "cartesia", "turns": 1, "avgTtsGeneratedMs": 400, "ttsCharacters": 11,
             "estimatedCostUsd": 0.0002},
            {"provider": "openai", "turns": 1, "avgTtsGeneratedMs": 500, "ttsCharacters": 3,
             "estimatedCostUsd": 0},
            # NULLIF('', '') -> 'unknown'
            {"provider": "unknown", "turns": 1, "avgTtsGeneratedMs": 600, "ttsCharacters": 5,
             "estimatedCostUsd": 0.0001},
        ],
        "candidateAnswerBuckets": [
            {"key": "lt5", "label": "<5s", "count": 1, "pct": 1 / 3},
            {"key": "5to15", "label": "5-15s", "count": 0, "pct": 0},
            {"key": "15to30", "label": "15-30s", "count": 1, "pct": 1 / 3},
            {"key": "30to60", "label": "30-60s", "count": 0, "pct": 0},
            {"key": "60to110", "label": "60-110s", "count": 0, "pct": 0},
            {"key": "timer", "label": "110s+ (timer)", "count": 1, "pct": 1 / 3},
        ],
        "avgTurnsPerInterview": 1.5,  # 3 answered turns / 2 sessions (S1, S2)
    }


def test_operational_issues(result):
    assert [(i["category"], i["count"]) for i in result["out"]["operationalIssues"]] == [
        ("plan_generation_stuck", 1),  # S3 running, created long before NOW()
        ("plan_generation_scaffold_fallback", 1),
        ("processing_failed", 1),  # distinct sessions
        ("llm_call_errors", 1),
        ("fullscreen_exits", 2),
        ("external_screens", 1),
        ("tab_switches", 4),
    ]
    assert result["out"]["operationalIssues"][0]["description"] == (
        "Sessions with plan_generation_status=running for >5 min — worker hang suspected"
    )


def test_feedback(result):
    ids = result["ids"]
    f = result["out"]["feedback"]
    assert f == {
        "totalResponses": 3,  # joined on session window: S1, S2, S4 (S4's row is after `to`)
        "totalRatings": 2,
        "avgRating": 4.5,
        "distribution": [{"rating": r, "count": c} for r, c in [(1, 0), (2, 0), (3, 0), (4, 1), (5, 1)]],
        "topTags": [{"tag": "Too fast", "count": 2}, {"tag": "Felt natural", "count": 1}],
        "recentComments": [
            {"sessionId": ids["S4"], "rating": 4, "comment": "meh", "createdAt": "2026-10-03T00:10:00.000Z",
             "matchingScoreDetailUrl": f"https://match.example/alan-score-detail/{ids['S4']}"},
            {"sessionId": ids["S1"], "rating": 5, "comment": "Great", "createdAt": "2026-10-01T11:00:00.000Z",
             "matchingScoreDetailUrl": f"https://match.example/alan-score-detail/{ids['S1']}"},
        ],
    }


def test_envelope_and_js_numbers(result):
    out = result["out"]
    assert out["range"] == {"from": "2026-10-01T00:00:00.000Z", "to": "2026-10-03T00:00:00.000Z"}
    assert out["generatedAt"].endswith("Z") and len(out["generatedAt"]) == 24
    assert list(out) == ["range", "generatedAt", "tiles", "funnel", "costBreakdown", "costTrend", "costByJob",
                         "latencyTrendByModel", "latencyByCallType", "tokenUsage", "voiceLatency",
                         "operationalIssues", "feedback"]
    # JSON.stringify prints integral numbers without ".0"
    raw = json.dumps(out)
    assert '"passRate": 1,' in raw and '"estimatedCostUsd": 0}' in raw


def test_empty_window():
    """No rows: SUM -> NULL -> 0, AVG -> NULL -> null, percentile helpers -> null."""
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{d}/a.db", "BUDDY_SKIP_SEED": "1"}
        code = (
            "import json\nfrom buddy.db import init_db\ninit_db()\n"
            "from buddy.services.admin.buddy_monitoring_service import BuddyMonitoringService\n"
            "print('@@'+json.dumps(BuddyMonitoringService().get_overview("
            "{'from':'2026-01-01T00:00:00.000Z','to':'2026-01-02T00:00:00.000Z'})))"
        )
        proc = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr[-3000:]
        out = json.loads([ln for ln in proc.stdout.splitlines() if ln.startswith("@@")][-1][2:])
    t = out["tiles"]
    assert t["sessionsCreated"] == 0 and t["completionRate"] == 0 and t["passRate"] == 0
    assert t["avgDurationSeconds"] is None and t["p75DurationSeconds"] is None
    assert t["totalCostUsd"] == 0 and t["avgCostUsd"] == 0
    assert [r["surface"] for r in out["costBreakdown"]][-1] == "TOTAL"
    assert all(r["avgCostPerSession"] == 0 for r in out["costBreakdown"])
    assert out["costTrend"] == [] and out["costByJob"] == []
    v = out["voiceLatency"]
    assert v["avgTtsGeneratedMs"] is None and v["p95HumanToAiMs"] is None and v["avgTurnsPerInterview"] is None
    assert [b["count"] for b in v["candidateAnswerBuckets"]] == [0] * 6
    assert out["feedback"]["avgRating"] is None
    assert [d["count"] for d in out["feedback"]["distribution"]] == [0] * 5


def test_pure_helpers():
    from buddy.services.admin.buddy_monitoring_service import _js_round, _mysql_avg, round4

    assert _js_round(0.49999999999999994) == 0  # JS Math.round, floor(x+.5) would give 1
    assert _js_round(2.5) == 3 and _js_round(-2.5) == -2 and _js_round(400.5) == 401
    assert round4(0.00005) == 0.0001 and round4(1.23445) == js_round4(1.23445)
    assert _mysql_avg([1, 2, 2]) == 1.6667 and _mysql_avg([None]) is None
    assert _mysql_avg([1, 2]) == 1.5
