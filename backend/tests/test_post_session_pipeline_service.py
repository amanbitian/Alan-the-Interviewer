"""Smoke tests for buddy.services.buddy.post_session_pipeline_service.

Runs in a subprocess so it can point `BUDDY_DATABASE_URL` at a throwaway SQLite
file before `buddy.db` is imported, and stub the collaborator services (each
step's own logic is covered by its own module's tests).
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import sys, types, uuid
    from datetime import datetime

    calls = []

    def stub_module(name, cls_name, **methods):
        mod = types.ModuleType(name)
        cls = type(cls_name, (), {k: (lambda f: (lambda self, *a, **kw: f(*a, **kw)))(v) for k, v in methods.items()})
        setattr(mod, cls_name, cls)
        sys.modules[name] = mod
        return mod

    base = "buddy.services.buddy."
    stub_module(base + "audit_log_service", "AuditLogService",
                append=lambda *a, **kw: calls.append(("audit", a[3])))
    mp = stub_module(base + "buddy_mixpanel_service", "BuddyMixpanelService",
                     track=lambda *a, **kw: calls.append(("track", a[0])))
    mp.BUDDY_EVENTS = {"PIPELINE_STARTED": "alan_pipeline_started"}
    stub_module(base + "evidence_extraction_service", "EvidenceExtractionService",
                extract_evidence=lambda sid: calls.append(("evidence", sid)) or 0)
    stub_module(base + "report_assembler_service", "ReportAssemblerService",
                assemble=lambda sid: calls.append(("report", sid)) or {})
    stub_module(base + "routing_engine_service", "RoutingEngineService",
                decide=lambda sid: calls.append(("routing", sid)))
    stub_module(base + "interview_summary_service", "InterviewSummaryService",
                generate=lambda sid: calls.append(("summary", sid)) or {})
    stub_module(base + "dyte_service", "DyteService",
                end_meeting=lambda mid: calls.append(("dyte", mid)))
    stub_module(base + "brain_scoring_pipeline", "BrainScoringPipeline",
                run=lambda sid: calls.append(("brain", sid)))
    stub_module(base + "domain_scoring_pipeline", "DomainScoringPipeline",
                run=lambda sid: calls.append(("domain", sid)))
    ct = types.ModuleType(base + "brain.types.claim_score")
    ct.M5_SUMMARISER_RISK_FLAGS = ["liveness_lock", "location_mismatch"]
    sys.modules[base + "brain.types.claim_score"] = ct

    from buddy.db import db_session, init_db
    init_db()
    from buddy.models.buddy import (BuddyInterviewSession, BuddyProfileSnapshot, BuddyRiskFlag,
                                  BuddyTrackScore)
    from buddy.services.buddy.post_session_pipeline_service import PostSessionPipelineService

    sid = str(uuid.uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
        s.add(snap); s.flush()
        s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=7,
                                   track_challenge_id=3, status="processing",
                                   dyte_meeting_id="local-1"))

    svc = PostSessionPipelineService()
    svc.run(sid)
    kinds = [c[0] for c in calls]
    assert kinds == ["track", "evidence", "brain", "routing", "report", "summary", "dyte", "audit"], kinds
    assert calls[-1] == ("audit", "session.processing_complete")
    with db_session() as s:
        assert s.get(BuddyInterviewSession, sid).status == "completed"

    # rescore: derived artefacts are deleted and the session reset.
    with db_session() as s:
        s.add(BuddyTrackScore(session_id=sid, dimension="education", status="unclear", score=3,
                             confidence=0.5, summary="x", top_evidence=[], top_concerns=[]))
        s.add(BuddyRiskFlag(session_id=sid, flag="track_score_high_risk", severity="high", description="d"))
        s.add(BuddyRiskFlag(session_id=sid, flag="liveness_lock", severity="high", description="d"))
        s.add(BuddyRiskFlag(session_id=sid, flag="other_flag", severity="low", description="d"))
        row = s.get(BuddyInterviewSession, sid); row.recommended_action = "recruiter_review"
    calls.clear()
    svc.reset_derived_artifacts(sid)
    with db_session() as s:
        row = s.get(BuddyInterviewSession, sid)
        assert row.status == "processing" and row.recommended_action is None
        flags = sorted(f.flag for f in s.query(BuddyRiskFlag).filter_by(session_id=sid))
        assert flags == ["other_flag"], flags
        assert s.query(BuddyTrackScore).filter_by(session_id=sid).count() == 0
    assert calls == [("audit", "session.rescore_requested")], calls

    # failure path marks the session FAILED and re-raises.
    sys.modules[base + "brain_scoring_pipeline"].BrainScoringPipeline.run = (
        lambda self, sid: (_ for _ in ()).throw(RuntimeError("boom")))
    from buddy.container import Container
    Container.reset()
    try:
        svc.run(sid)
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected failure")
    with db_session() as s:
        assert s.get(BuddyInterviewSession, sid).status == "failed"
    print("SMOKE_OK")
    '''
)


def test_post_session_pipeline_smoke(tmp_path):
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'smoke.db'}"
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "SMOKE_OK" in proc.stdout, proc.stdout + proc.stderr


BRAIN_SCRIPT = textwrap.dedent(
    r'''
    import sys, types, uuid

    def stub_module(name, **attrs):
        mod = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(mod, k, v)
        sys.modules[name] = mod

    base = "buddy.services.buddy."
    tracked = []
    stub_module(base + "buddy_mixpanel_service",
                BuddyMixpanelService=type("BuddyMixpanelService", (), {"track": lambda self, *a, **kw: tracked.append(a)}))
    prompt_row = types.SimpleNamespace(promptId="p", version="v2.9", content="x", modelName=None)
    def no_call(self, *a, **kw):
        raise AssertionError("no call")
    stub_module(base + "brain.m5_lightweight_scorer",
                M5LightweightScorer=type("M5LightweightScorer", (), {
                    "resolve_prompt": lambda self, t: prompt_row, "score": no_call}))
    # M5 v4 fraud stack: only the scorecard row is active. The session is
    # INCOMPLETE at Tier 1, so nothing may be started and the writer never runs.
    stub_module(base + "fraud_stack_pipeline",
                FraudStackPipeline=type("FraudStackPipeline", (), {
                    "resolve_gates": lambda self, t: {
                        "tier4": {"identity": None, "curtain": None, "video": None},
                        "locationExtractor": None, "scorecard": prompt_row, "enabled": True},
                    "start": no_call, "write_scorecard": no_call}))
    def cx_fail(self, args):
        raise RuntimeError("cx down")
    stub_module(base + "brain.cx_scorer", CxScorer=type("CxScorer", (), {"score": cx_fail}))
    stub_module(base + "brain.m5_claim_scorer",
                M5ClaimScorer=type("M5ClaimScorer", (), {"score": lambda self, a: (_ for _ in ()).throw(AssertionError("no call"))}))

    from buddy.db import db_session, init_db
    init_db()
    from buddy.models.buddy import (BuddyFinalReport, BuddyInterviewSession, BuddyInterviewTurn,
                                  BuddyProfileSnapshot, BuddyTrackScore)
    from buddy.services.buddy.brain_scoring_pipeline import BrainScoringPipeline

    sid = str(uuid.uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
        s.add(snap); s.flush()
        s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=7,
                                   track_challenge_id=3, status="processing", biometric_consent=1))
        s.flush()
        for i, (role, text) in enumerate([("interviewer", "Where are you based?"), ("candidate", "Pune, India")]):
            s.add(BuddyInterviewTurn(session_id=sid, sequence_num=i, role=role, content_text=text,
                                    response_start_latency_ms=1200 if role == "candidate" else None))

    BrainScoringPipeline().run(sid)
    with db_session() as s:
        dims = sorted(r.dimension for r in s.query(BuddyTrackScore).filter_by(session_id=sid))
        assert len(dims) == 7, dims
        report = s.query(BuddyFinalReport).filter_by(session_id=sid).one().report
        sess = s.get(BuddyInterviewSession, sid)
    assert report["finalVerdict"] == "INCOMPLETE", report["finalVerdict"]
    rules = [r["rule"] for r in report["counterRulesApplied"]]
    assert "fraudStack.incompleteShortCircuit" in rules, rules
    assert "fraudStack.incompleteScorecard" in rules, rules
    assert report["tiered"]["shortCircuit"] == "tier1", report["tiered"]
    assert report["tiered"]["tier2"]["verdict"] == "SKIPPED" and report["tiered"]["tier3"]["verdict"] == "SKIPPED"
    card = report["scorecard"]
    assert card["overview"]["result"] == "INCOMPLETE" and card["schema_version"] == "v2.9", card["overview"]
    assert card["_provenance"]["promptId"] == "p"
    assert report["generatedBy"].startswith("brain.M5LightweightScorer")
    assert "brain.FraudStackPipeline" in report["generatedBy"]
    assert sess.recommended_action == "followup_interview", sess.recommended_action
    assert sess.recommendation_reason.startswith("The interview ended before enough candidate turns")
    assert tracked and tracked[-1][0] == "buddy_brain_scored"
    assert tracked[-1][2]["m5_short_circuit"] == "tier1" and tracked[-1][2]["scorecard_skipped"] is True
    print("BRAIN_OK")
    '''
)


def test_brain_scoring_incomplete_short_circuit_smoke(tmp_path):
    """Tiered path, one candidate turn: Tier 1 INCOMPLETE short-circuits Tier 2,
    Tier 3 and the fraud stack (no LLM call at all), the deterministic
    INCOMPLETE scorecard is written, CX failure is non-fatal, and 7 track rows
    + final report + routing are persisted."""
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'brain.db'}"
    proc = subprocess.run(
        [sys.executable, "-c", BRAIN_SCRIPT],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "BRAIN_OK" in proc.stdout, proc.stdout + proc.stderr
