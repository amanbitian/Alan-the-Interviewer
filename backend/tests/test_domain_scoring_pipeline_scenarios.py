"""Scenario: DomainScoringPipeline track-score persistence is best-effort.

TS `persistTrackScores`: `trackScoreRepo.delete({sessionId})` auto-commits,
then the rows are built and saved; if that fails (hosted: ENUM migration not
applied yet) the error is logged and swallowed — the old rows stay deleted and
the report / risk flags / routing written around it still land. (End-to-end
parity of the happy and error paths lives in
tests/parity/test_parity_domain_scoring_pipeline.py.)
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import json, uuid
    from datetime import datetime
    from types import SimpleNamespace
    from buddy.db import db_session, init_db
    init_db()
    from sqlalchemy import select
    from buddy.container import Container
    from buddy.models.buddy import (BuddyFinalReport, BuddyInterviewSession, BuddyProfileSnapshot, BuddyRiskFlag,
                                  BuddyTrackScore)
    from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
    from buddy.services.buddy.brain.prompt_store import PromptStore
    from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
    from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService
    import buddy.services.buddy.domain_scoring_pipeline as dsp

    m5 = {
        "auto_disqualifiers": {"any_triggered": False},
        "must_have_signals": {"all_present": True, "background_related_to_domain": True,
                              "hands_on_familiarity_with_application": True,
                              "described_complete_workflow_from_experience": True},
        "dimensions": {"application_proficiency": {"rating": "Weak", "reasoning": "thin"},
                       "workflow_execution": {"rating": "Strong", "reasoning": "ok"},
                       "systematic_decomposition": {"rating": "Strong", "reasoning": "ok"},
                       "output_and_verification": {"rating": "Acceptable", "reasoning": "ok"}},
        "decision": "pass",
    }
    tracked = []
    Container.set(BrainLlmClient, SimpleNamespace(call=lambda a: SimpleNamespace(
        text=json.dumps(m5), usage=SimpleNamespace(inputTokens=1, outputTokens=2), latencyMs=3)))
    Container.set(PromptStore, SimpleNamespace(get_system_prompt_with_model=lambda k, tc: SimpleNamespace(
        content="sys", modelName=None, promptId=None, version=1)))
    Container.set(DomainTrackResolver, SimpleNamespace(resolve_for_session=lambda it, tc: None))
    Container.set(BuddyMixpanelService, SimpleNamespace(track=lambda *a: tracked.append(a)))

    sid = str(uuid.uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
        s.add(snap); s.flush()
        s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=1,
                                   track_challenge_id=1, status="processing",
                                   interview_type="domain_expertise_screen"))
        s.flush()
        s.add(BuddyTrackScore(session_id=sid, dimension="education", status="unclear", score=3,
                             confidence=0.5, summary="old", top_evidence=[], top_concerns=[]))

    # Make building the rows fail, as the hosted ENUM insert would.
    dsp.DIMENSION_TO_DB = {}
    dsp.DomainScoringPipeline().run(sid)

    with db_session() as s:
        assert s.scalars(select(BuddyTrackScore).where(BuddyTrackScore.session_id == sid)).all() == []
        rep = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == sid)).one()
        assert rep.schema_version == "domain-1.0" and rep.report["finalVerdict"] in ("PASS", "FAIL")
        flags = s.scalars(select(BuddyRiskFlag).where(BuddyRiskFlag.session_id == sid)).all()
        assert [f.description for f in flags] == ["application_proficiency rated Weak: thin"]
        row = s.get(BuddyInterviewSession, sid)
        # report.decisionRationale does not exist at the top level, so the TS
        # `String(report.decisionRationale ?? '')` routing reason is always ''.
        assert row.recommendation_reason == ""
        assert row.recommended_action in ("proceed_to_next_stage", "recruiter_review")
    assert tracked and tracked[0][0] == "alan_domain_scored"
    print("OK")
    '''
)


def test_track_score_failure_is_best_effort(tmp_path):
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'scn.db'}", "PYTHONPATH": str(BACKEND)}
    proc = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, cwd=BACKEND, env=env)
    assert proc.returncode == 0, proc.stderr[-4000:]
    assert proc.stdout.strip().endswith("OK")
