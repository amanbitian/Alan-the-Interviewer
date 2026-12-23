"""End-to-end check of the M5 v4 fraud stack with the REAL ported modules.

The scoring-pipeline parity test compares the port with the original
TypeScript using a canned FraudStackPipeline on both sides. This test covers
the other half: every ported layer wired together for real — prompt-row gates
(`PromptStore`), `FraudStackPipeline` (thread pool), `Tier4Runner` with the
identity / curtain / video / audio pipelines, `buddy_session_media` +
`Tier4MediaSource` reading the snapshots and the profile picture off local
disk, `LocationV2Extractor` + the classifier fed by `developer_detail.country`,
`M5ScorecardWriter`, the R13 / R14 rules and the report projection.

Only `BrainLlmClient.call` is replaced (a dispatcher by call type). Runs in a
subprocess on a throwaway SQLite DB + data dir, with `BUDDY_LLM_VISION_MODEL`
set so the seeder switches the three image checks on.

Three runs over the same completed interview:
  A  everything clean                 → REAL, scorecard written, checks REAL
  B  one curtain frame flagged        → R13: FAKE / fraud ops; the scorecard the
                                        model wrote as REAL is snapped to FAKE
  C  candidate says another country   → R14: Location PROBLEM_1 floors REAL at
                                        UNCERTAIN
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import json, sys, uuid
    from datetime import datetime, timedelta
    from decimal import Decimal

    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_CHALLENGE_NAME, DEMO_USER_ID, seed
    seed()

    from sqlalchemy import select
    from buddy.config import get_properties
    from buddy.container import Container
    from buddy.models.buddy import (BuddyBrainPrompt, BuddyFinalReport, BuddyInterviewPlan, BuddyInterviewSession,
                                  BuddyInterviewTurn, BuddyLivenessResult, BuddyMediaArtifact, BuddyProfileSnapshot,
                                  BuddyTrackScore, BuddyTurnEvaluation)
    from buddy.models.platform import DeveloperDetail, Dv2Challenge, Dv2TrackChallenge
    from buddy.services.buddy.brain import brain_llm_client as blc

    # The seeder switched the image checks on and pinned them to the vision model.
    with db_session() as s:
        rows = {r.prompt_key: r for r in s.scalars(select(BuddyBrainPrompt).where(BuddyBrainPrompt.prompt_key.like("m5_%")))}
        for key in ("m5_tier4_face", "m5_tier4_curtain", "m5_tier4_video"):
            assert rows[key].is_active == 1 and rows[key].model_id is not None, key
        assert rows["m5_scorer_summary"].version == "local-2.0"
        challenge_id = s.scalars(select(Dv2Challenge.challenge_id).where(Dv2Challenge.challenge_name == DEMO_CHALLENGE_NAME)).one()
        tc = s.scalars(select(Dv2TrackChallenge).where(Dv2TrackChallenge.challenge_id == challenge_id,
                                                        Dv2TrackChallenge.user_id == DEMO_USER_ID)).one()
        track_challenge_id = tc.track_challenge_id

    # ── a completed interview ────────────────────────────────────────────
    sid = str(uuid.uuid4())
    stages = [("opening", 0), ("education", 1), ("employment0", 4), ("employment1", 2), ("projectFocus", 2), ("closing", 0)]
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=DEMO_USER_ID, source_types=[], raw_profile={}, checksum=sid)
        s.add(snap); s.flush()
        s.add(BuddyInterviewSession(
            id=sid, user_id=DEMO_USER_ID, profile_snapshot_id=snap.id, submit_id=tc.submit_id if hasattr(tc, "submit_id") else 1,
            track_challenge_id=track_challenge_id, status="processing", biometric_consent=1,
            role_applied="Senior Backend Engineer", browser_metadata={"browserTimezone": "Asia/Kolkata"},
            started_at=datetime(2026, 11, 20, 10, 0, 0), duration_seconds=1500))
        s.add(BuddyInterviewPlan(session_id=sid, prompt_version="p", generated_at=datetime(2026, 11, 20),
                                plan_json={"rationale": "Probe the settlements work.", "stages": [
                                    {"stageId": st, "depthBudget": d, "targetClaim": f"{st} claim",
                                     "primaryQuestion": f"Tell me about {st}?"} for st, d in stages]}))
        seq = 0
        base = datetime(2026, 11, 20, 10, 0, 0)
        for i in range(9):
            st = stages[min(i, len(stages) - 2)][0] if i else "opening"
            seq += 1
            s.add(BuddyInterviewTurn(id=f"{sid}-q{i}", session_id=sid, sequence_num=seq, role="interviewer",
                                    content_text="Where are you based right now?" if i == 0 else f"Question {i} about {st}?"))
            seq += 1
            s.add(BuddyInterviewTurn(id=f"{sid}-a{i}", session_id=sid, sequence_num=seq, role="candidate",
                                    content_text="I am based in Bengaluru, India." if i == 0 else f"Detailed answer {i} about {st}.",
                                    # Human-looking, varied delays: identical ones trip the liveness
                                    # scorer's uniform-cadence penalty (correctly) and soft-lock the verdict.
                                    response_start_latency_ms=[600, 1900, 1100, 2600, 800, 1500, 2200, 950, 1700][i],
                                    answer_classification="specific"))
            if i:
                s.add(BuddyTurnEvaluation(id=f"{sid}-e{i}", turn_id=f"{sid}-a{i}", session_id=sid, classification="specific",
                                         stage_id=st, branch_fired=None, confidence=Decimal("0.80"),
                                         created_at=base + timedelta(minutes=i)))
        seq += 1
        s.add(BuddyInterviewTurn(id=f"{sid}-bye", session_id=sid, sequence_num=seq, role="interviewer",
                                content_text="Thanks, that completes the interview."))
        for j in range(4):
            s.add(BuddyLivenessResult(id=f"{sid}-l{j}", session_id=sid, challenge_type="periodic", outcome="detected",
                                     raw_signal={"clientResult": {"detected": True, "confidence": 0.9}},
                                     confidence=Decimal("0.900"), multiple_faces_seen=0, virtual_background_active=0))

    # Media, through the same services the API routes use.
    from buddy.services.buddy.face_snapshot_service import FaceSnapshotService
    PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                        "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
    snaps = Container.get(FaceSnapshotService)
    t0 = datetime(2026, 11, 20, 10, 1, 0)
    for k in range(7):
        snaps.record_snapshot(sid, {"buffer": PNG, "mimeType": "image/png", "capturedAt": t0 + timedelta(minutes=k)})
    for k in range(3):
        snaps.record_screen_snapshot(sid, {"buffer": PNG, "mimeType": "image/png",
                                           "capturedAt": t0 + timedelta(seconds=10 * k), "sequenceNum": k + 1})
    avatar_dir = get_properties().media_dir / "avatar"
    avatar_dir.mkdir(parents=True, exist_ok=True)
    (avatar_dir / "demo.png").write_bytes(PNG)
    with db_session() as s:
        dev = s.scalars(select(DeveloperDetail).where(DeveloperDetail.user_id == DEMO_USER_ID)).one()
        dev.avatar = "demo.png"
        assert dev.country == "India"

    from buddy.services.buddy.buddy_session_media import get_buddy_session_media
    media = get_buddy_session_media(sid)
    assert media["profilePicUrl"], media
    assert len(media["alanInterview"]["faceSnapshots"]) == 7
    assert [f["timestampSec"] for f in media["alanInterview"]["screenSnapshots"]] == [0, 10, 20]

    # ── the model, by call type ──────────────────────────────────────────
    knobs = {"curtain": "REAL", "said": "IN"}
    calls = []

    def reply(args):
        ct = args.callType
        if ct == "m5_scorer_lightweight":
            return json.dumps({"verdict": "CLEAN", "location_mismatch": False, "candidate_stated_location": "IN",
                               "explicit_abandonment": False, "interview_completion": "completed",
                               "reasoning": "Buddy closed the interview; signals agree."})
        if ct == "m5_scorer":
            payload = json.loads(args.user[args.user.index("{"): args.user.rindex("}") + 1])
            return json.dumps({
                "sessionId": payload["sessionId"],
                "claimAssessments": [{"stageId": t["stageId"], "targetClaim": t["targetClaim"],
                                      "claimImportance": t["claimImportance"], "status": "SUPPORTED",
                                      "evidenceSummary": "Named concrete systems and numbers.",
                                      "reasonBullets": ["Specific and consistent."], "fraudPattern": "NONE",
                                      "clarityStatus": "CLEAR", "clarityReason": ""} for t in payload["claimThreads"]],
                "communicationClarity": {"assessment": "CLEAR", "reasonBullets": ["Clear throughout."]},
                "jobFit": {"rating": "STRONG_FIT", "summary": "Matches the role."},
                "interviewCompletion": {"status": "completed", "reasoning": "Reached the closing."},
                "sessionAssistAssessment": {"assessment": "no_signal", "patternOccurrences": 0, "evidenceStages": [], "reasoning": ""},
                "locationAssessment": {"locationMismatch": False, "canonicalSignals": {}, "reasoning": ""},
            })
        if ct == "cx_scorer":
            return json.dumps({"candidateExperienceScore": 4, "label": "Good",
                               "dimensions": {k: 4 for k in ["singleQuestion", "followUpCoherence", "transitionQuality", "toneSafety", "questionLength"]},
                               "compoundQuestionExamples": [], "jarringTransitionExamples": [], "worstMoment": None, "bestMoment": None})
        if ct == "m5_location_extractor":
            assert "[Q1] BUDDY: Where are you based right now?" in args.user and "Bengaluru" in args.user, args.user
            return json.dumps({"country_iso": knobs["said"], "city": "Bengaluru", "verbatim": "I am based in Bengaluru, India."})
        if ct == "m5_tier4_face":
            return "REASONING: same jawline and eye spacing\nVERDICT: SAME_PERSON"
        if ct == "m5_tier4_curtain":
            return f"REASONING: looked at the wall behind the person\nVERDICT: {knobs['curtain']}"
        if ct == "m5_tier4_video":
            return "CONTENT: the interview page\nREASONING: no assistant visible\nVERDICT: REAL"
        if ct == "m5_scorer_summary":
            card_in = json.loads(args.user[args.user.index("{"): args.user.rindex("}") + 1])
            assert "summaryNarrative" not in card_in and card_in["transcript"][0]["q"] == "Q1", list(card_in)
            return json.dumps({
                "overview": {"result": "REAL", "recommended_action": "proceed_to_next_stage", "fraud_severity": "none",
                             "headline_reason": "", "mean_score": 5,
                             "candidate_summary_bullets": ["Backend engineer, 7 years.", "Complete, specific interview.", "No concerns."]},
                "top_cards": {"fraud_assessment": {"severity_label": "REAL", "concerns": [], "one_line": "No fraud signal."}},
                "concerns_list": [],
                "resume_authenticity": {"fraud_verdict": "REAL", "fraud_summary": "Claims held up."},
                "interview_assessments": [{"category_key": "employment", "label": "PASS", "score": 5,
                                           "summary_bullet": "Described the settlements service in depth.",
                                           "why_concerning_bullet": "", "evidence_refs": [{"q": "Q3", "excerpt": "Detailed answer"}]}],
                "reviewer_notes": "Nothing to verify.",
            })
        raise RuntimeError(f"unexpected LLM call: {ct}")

    def fake_call(self, args):
        calls.append(args)
        return blc.BrainCallResult(text=reply(args), usage=blc.TokenUsage(inputTokens=10, outputTokens=10),
                                   latencyMs=5, model=args.model or "fake", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = fake_call

    from buddy.services.buddy.brain_scoring_pipeline import BrainScoringPipeline

    def run():
        calls.clear()
        BrainScoringPipeline().run(sid)
        with db_session() as s:
            report = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == sid)).one().report
            sess = s.get(BuddyInterviewSession, sid)
            rows = {r.dimension: r for r in s.scalars(select(BuddyTrackScore).where(BuddyTrackScore.session_id == sid))}
            out = (report, sess.recommended_action, sess.recommendation_reason,
                   {d: (r.summary, r.reason_bullets) for d, r in rows.items()})
        return out

    def rules(report):
        return [r["rule"] for r in report["counterRulesApplied"]]

    # ── A: clean ─────────────────────────────────────────────────────────
    report, action, reason, tracks = run()
    types = [c.callType for c in calls]
    assert report["finalVerdict"] == "REAL", (report["finalVerdict"], rules(report), report["tiered"])
    assert action == "proceed_to_next_stage", action
    assert types.count("m5_tier4_face") == 1 and types.count("m5_tier4_curtain") == 5 and types.count("m5_tier4_video") == 3, types
    assert types.count("m5_location_extractor") == 1 and types.count("m5_scorer_summary") == 1, types
    vision = [c for c in calls if c.callType.startswith("m5_tier4_")]
    assert all(c.model == "fake-vision" for c in vision), {c.model for c in vision}
    assert all(isinstance(c.user, list) and any(p["type"] == "image" for p in c.user) for c in vision)
    t4 = report["tier4"]
    assert t4["overallVerdict"] == "REAL", t4
    assert t4["pipelines"]["identity"]["verdict"] == "REAL" and t4["pipelines"]["identity"]["referenceSource"] == "profile_pic_live"
    assert t4["pipelines"]["curtain"]["verdict"] == "REAL" and t4["pipelines"]["video"]["verdict"] == "REAL"
    assert t4["pipelines"]["audio"]["verdict"] == "NOT_CHECKED"
    assert report["tier4Detail"]["pipelines"]["curtain"]["framesTotal"] == 5
    loc = report["locationV2"]
    assert loc["problem"] is None and loc["profileCountry"] == "IN" and loc["candidateSaidCountry"] == "IN", loc
    card = report["scorecard"]
    assert card["overview"]["result"] == "REAL" and card["schema_version"] == "local-2.0"
    assert card["_provenance"]["verdictFieldsSnapped"] == []
    assert "fraudStack.scorecardProjectedToReport" in rules(report) and "fraudStack.locationV2SupersedesLL1" in rules(report)
    assert report["generatedBy"].endswith("(Tier4Runner + LocationV2 + M5ScorecardWriter)")
    assert tracks["employment"][0] == "Described the settlements service in depth."
    assert report["summaryNarrative"]["reviewerFollowups"] == ["Nothing to verify."]

    # ── B: one curtain frame flagged → R13 ───────────────────────────────
    knobs["curtain"] = "FABRIC_CURTAIN"
    report, action, reason, tracks = run()
    assert report["finalVerdict"] == "FAKE" and report["routingDecision"] == "fraudOpsReview", report["finalVerdict"]
    assert action == "fraud_ops_review", action
    assert "fraudStack.tier4FraudEscalation" in rules(report), rules(report)
    assert report["tier4"]["overallVerdict"] == "FRAUD" and report["tier4"]["pipelines"]["curtain"]["verdict"] == "CURTAIN_BACKGROUND"
    assert report["finalVerdictReasonBullets"][0].startswith("Background analysis"), report["finalVerdictReasonBullets"]
    assert reason.startswith("Background analysis"), reason
    card = report["scorecard"]
    assert card["overview"]["result"] == "FAKE" and card["overview"]["recommended_action"] == "fraud_ops_review"
    assert card["top_cards"]["fraud_assessment"]["severity_label"] == "FAKE" and card["resume_authenticity"]["fraud_verdict"] == "FAKE"
    assert "overview.result" in card["_provenance"]["verdictFieldsSnapped"]
    assert "fraudStack.scorecardVerdictSnapped" in rules(report)

    # ── C: said-country ≠ profile country → R14 ──────────────────────────
    knobs["curtain"] = "REAL"
    knobs["said"] = "US"
    report, action, reason, tracks = run()
    assert report["locationV2"]["problem"] == "PROBLEM_1", report["locationV2"]
    assert report["finalVerdict"] == "UNCERTAIN" and action == "recruiter_review", (report["finalVerdict"], action, rules(report))
    assert any(r.startswith("fraudStack.locationV2") for r in rules(report)), rules(report)
    assert report["scorecard"]["overview"]["result"] == "UNCERTAIN"

    print("FRAUD_STACK_E2E_OK")
    '''
)


def test_fraud_stack_runs_end_to_end_with_the_real_layers(tmp_path):
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'fraud.db'}"
    env["BUDDY_DATA_DIR"] = str(tmp_path)
    env["BUDDY_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
    env["BUDDY_LLM_VISION_MODEL"] = "fake-vision"
    env["BUDDY_AUTH_DISABLED"] = "true"
    env["BUDDY_DISABLE_SWEEPER"] = "true"
    env.pop("BUDDY_REALITY_DEFENDER_API_KEY", None)
    env.pop("BUDDY_FACE_MODELS_DIR", None)
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
    )
    assert "FRAUD_STACK_E2E_OK" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-8000:]
