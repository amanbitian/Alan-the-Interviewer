"""Scenarios: ClaimExtractionService.extract_claims → chronology → M1 plan, and
DomainTrackResolver gates, on a throwaway SQLite DB with the LLM scripted.

Runs in a subprocess so `BUDDY_DATABASE_URL` points at a temp file before `buddy.db`
is imported. Real PromptStore / ChronologyEngine / ClaimNormalizer / PlanGenerator /
DomainTrackResolver / AuditLog run against seeded rows; only `BrainLlmClient` is fake.
Every expected value is derived from ClaimExtractionService.ts / PlanGenerator.ts /
DomainTrackResolver.ts branch by branch (comments name the TS branch).
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import json, uuid
    from types import SimpleNamespace
    from buddy.db import db_session, init_db
    init_db()
    from sqlalchemy import select
    from buddy.container import Container
    from buddy.models.buddy import (BuddyAuditLog, BuddyBrainPrompt, BuddyClaim, BuddyInterviewPlan,
                                  BuddyInterviewSession, BuddyProfileSnapshot, BuddyRiskFlag,
                                  BuddyTimelineIssue, BuddyTimelineNode)
    from buddy.models.platform import Dv2Challenge, Dv2ChallengeSubmit, Dv2TrackChallenge, Ms2JobDetails
    from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

    # ── scripted LLM ───────────────────────────────────────────────────────
    class FakeBrain:
        def __init__(self):
            self.script, self.calls = [], []
        def call(self, a):
            self.calls.append(a)
            r = self.script.pop(0) if self.script else "THROW"
            if r == "THROW":
                raise RuntimeError("provider down")
            return SimpleNamespace(text=r, usage=SimpleNamespace(inputTokens=100, outputTokens=50), latencyMs=42)
    brain = FakeBrain()
    Container.set(BrainLlmClient, brain)

    from buddy.services.buddy.claim_extraction_service import ClaimExtractionService, process_claim_extraction_job
    from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
    from buddy.services.buddy.brain.prompt_store import PromptStore

    LEGACY_PLAN = {
        "candidateName": "Ada", "role": "Engineer", "openingMessage": "Hi Ada.", "closingMessage": "Thanks.",
        "stages": [
            {"stageId": "opening", "stageLabel": "Welcome", "stageType": "openingClosing", "targetClaim": None,
             "depthBudget": 0, "primaryQuestion": "Where are you based?", "branches": {}},
            {"stageId": "employment0", "stageLabel": "Acme", "stageType": "substantive", "targetClaim": "Acme",
             "depthBudget": 2, "primaryQuestion": "Tell me about Acme.", "branches": {"ifTooGeneric": "Specifics?"}},
            {"stageId": "closing", "stageLabel": "Wrap", "stageType": "openingClosing", "targetClaim": None,
             "depthBudget": 0, "primaryQuestion": "Anything to add?", "branches": {}},
        ],
    }
    DOMAIN_PLAN = {
        "plan_version": "M1_domain_v5.1",
        "stages": [{"stage_id": "background_intro", "primary_question": "Hey Ada — tell me about your BI work.",
                    "depth_budget": 1, "branches": []}],
    }

    # ── seed: two challenges, prompts ─────────────────────────────────────
    with db_session() as s:
        s.add(Dv2Challenge(challenge_id=1, challenge_type_id=1, challenge_name="general",
                           alan_configuration={"embed_job_description": True}))
        s.add(Dv2Challenge(challenge_id=2, challenge_type_id=1, challenge_name="domain",
                           alan_configuration={"domain_interview": {"domain": " Business Intelligence ",
                                                                    "application": "Apache Superset, dbt"}}))
        s.add(Dv2Challenge(challenge_id=3, challenge_type_id=1, challenge_name="domain-unseeded",
                           alan_configuration={"domain_interview": {"domain": "Finance", "application": "NetSuite"}}))
        for key, cid in [("m0_claim_extractor", None), ("m1_plan", None), ("m1_domain", 2), ("m4_domain", 2),
                         ("m5_scorer_domain", 2), ("m1_domain", 3)]:
            s.add(BuddyBrainPrompt(prompt_key=key, category="system_prompt", version="1", content=f"SYS:{key}",
                                  is_active=1, challenge_id=cid))

    tc_seq = [100]
    def make_session(raw_profile, challenge_id=1, interview_type=None, job=None):
        tc_seq[0] += 1
        tc = tc_seq[0]
        sid = str(uuid.uuid4())
        with db_session() as s:
            sub = Dv2ChallengeSubmit(user_id=1, challenge_id=challenge_id, job_id=job)
            s.add(sub); s.flush()
            s.add(Dv2TrackChallenge(track_challenge_id=tc, user_id=1, challenge_id=challenge_id, submit_id=sub.submit_id))
            snap = BuddyProfileSnapshot(user_id=1, source_types=["resume"], raw_profile=raw_profile, checksum=f"c{tc}")
            s.add(snap); s.flush()
            kw = {"interview_type": interview_type} if interview_type else {}
            s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=sub.submit_id,
                                       track_challenge_id=tc, status="created", **kw))
        return sid

    def state(sid):
        with db_session() as s:
            sess = s.get(BuddyInterviewSession, sid)
            claims = s.scalars(select(BuddyClaim).where(BuddyClaim.session_id == sid)).all()
            nodes = s.scalars(select(BuddyTimelineNode).where(BuddyTimelineNode.session_id == sid)).all()
            issues = s.scalars(select(BuddyTimelineIssue).where(BuddyTimelineIssue.session_id == sid)).all()
            flags = s.scalars(select(BuddyRiskFlag).where(BuddyRiskFlag.session_id == sid)).all()
            plan = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first()
            audits = [(a.action, a.payload) for a in s.scalars(select(BuddyAuditLog).where(BuddyAuditLog.session_id == sid)
                      .order_by(BuddyAuditLog.created_at)).all()]
            snap = s.get(BuddyProfileSnapshot, sess.profile_snapshot_id)
            return SimpleNamespace(status=sess.plan_generation_status, error=sess.plan_generation_error,
                                   claims=claims, nodes=nodes, issues=issues, flags=flags, plan=plan,
                                   audits=audits, claims_json=snap.claims_json)

    svc = ClaimExtractionService()

    RESUME = {
        "roleApplied": "Data Scientist",
        "parsedResume": {
            "full_name": "Ada Lovelace",
            "experiences": [
                {"company": "Acme", "title": "Senior Engineer", "starts_at": {"year": 2018, "month": 1},
                 "ends_at": None, "description": "Grew revenue 35% across 3 regions"},
                {"company": "Globex", "title": "Engineer", "starts_at": {"year": 2015, "month": 1},
                 "ends_at": {"year": 2019, "month": 6}},
            ],
            "education": [{"school": "MIT", "degree_name": "BSc", "starts_at": {"year": 2011}, "ends_at": {"year": 2015}}],
            "certifications": [{"name": "AWS SAA", "authority": "Amazon"}],
        },
    }

    # ═ A. deterministic resume path: no M0 call, chronology + plan ══════════
    sid = make_session(RESUME, job=None)
    brain.calls.clear(); brain.script = [json.dumps(LEGACY_PLAN)]
    svc.extract_claims(sid)
    st = state(sid)
    assert [c.callType for c in brain.calls] == ["m1_plan"], [c.callType for c in brain.calls]
    assert sorted(c.claim_id for c in st.claims) == ["clm_credential_01", "clm_education_01",
                                                    "clm_employment_01", "clm_employment_02"]
    assert {c.source_origin for c in st.claims} == {"parsed_resume"}
    assert sorted(n.node_id for n in st.nodes) == ["node_education_01", "node_employment_01", "node_employment_02"]
    assert st.claims_json["candidateName"] == "Ada Lovelace" and st.claims_json["appliedRole"] == "Data Scientist"
    # TS quirk kept: the normalizer writes end_date 'present' for a current role, and
    # ChronologyEngine.parseRange(toMonths('present')) → null drops that node, so Acme
    # never reaches the rules. Globex 2015-01..2019-06 vs MIT 2011-01..2015-12 overlap by
    # 11 months → one MEDIUM education_employment_overlap, no high-severity risk flag.
    assert [(i.type, i.severity, i.description) for i in st.issues] == [(
        "education_employment_overlap", "medium",
        "Full-time Engineer at Globex overlaps full-time BSc at MIT by 11 months")]
    assert st.flags == []
    assert st.status == "ready" and st.error is None
    assert st.plan is not None and st.plan.is_scaffold == 0 and st.plan.input_tokens == 100
    assert [s_["stageId"] for s_ in st.plan.plan_json["stages"]] == ["opening", "employment0", "closing"]
    assert st.audits[-1] == ("session.claims_ready", {"claimCount": 4, "timelineNodeCount": 3,
                                                      "source": "turing_parser_deterministic"})
    # M1 user message reads the snapshot's claims_json (ClaimNormalizer preferred path)
    um = brain.calls[0].user
    assert um.startswith("CANDIDATE PROFILE:\n{\n  \"candidateName\": \"Ada Lovelace\"")
    assert "\nMETRIC CLAIMS DETECTED:\n- Acme: Grew revenue 35% across 3 regions" in um
    assert "TIMELINE ARITHMETIC:\n- [MEDIUM] CHR-006: Full-time Engineer at Globex overlaps" in um
    assert brain.calls[0].system == "SYS:m1_plan" and brain.calls[0].maxTokens == 24000

    # ═ A2. resume path: claims exist → no M0, plan row exists (non-scaffold) → READY, no LLM ═
    brain.calls.clear()
    svc.extract_claims(sid)
    assert brain.calls == [] and state(sid).status == "ready"

    # ═ A3. legacy scaffold row is regenerated ═══════════════════════════════
    with db_session() as s:
        p = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first()
        p.is_scaffold = 1
    brain.script = [json.dumps(LEGACY_PLAN)]
    svc.extract_claims(sid)
    assert [c.callType for c in brain.calls] == ["m1_plan"]
    with db_session() as s:
        plans = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).all()
        assert len(plans) == 1 and plans[0].is_scaffold == 0

    # ═ B. LLM M0 path (no parsedResume) + JD embedded (challenge 1 opts in) ═══
    with db_session() as s:
        s.add(Ms2JobDetails(id=1, job_id=77, summarised_public_description="  Build BI dashboards.  "))
    m0 = {"claims": [
            {"claim_id": "clm_e1", "category": "employment", "subtype": "role", "claim_text": "Eng at Acme",
             "normalized": {"company_name": "Acme", "title": "Engineer", "start_date": "2019-01"},
             "source_origin": "linkedin", "importance": "high"},
            {"claim_id": "clm_ed1", "category": "education", "subtype": "degree", "claim_text": "BSc MIT",
             "normalized": {"institution_name": "MIT", "start_year": "2014"}, "source_origin": "linkedin",
             "importance": "medium"}],
          "timeline_nodes": [
            {"node_id": "n1", "type": "employment", "label": "Eng at Acme", "start_date": "2019-01", "end_date": None},
            {"node_id": "n2", "type": "credential", "label": "AWS", "start_date": None},
            {"node_id": "n3", "type": "employment", "label": "Old", "start_date": ""}]}
    sid = make_session({"linkedinUrl": "x", "resumeText": "Acme 2019 - present"}, job=77)
    brain.calls.clear(); brain.script = [json.dumps(m0), json.dumps(LEGACY_PLAN)]
    svc.extract_claims(sid)
    st = state(sid)
    assert [c.callType for c in brain.calls] == ["m0_claim_extractor", "m1_plan"]
    assert brain.calls[0].maxTokens == 4096 and brain.calls[0].temperature == 0
    assert brain.calls[0].user.startswith("Profile sources may be sparse")
    assert sorted(c.claim_id for c in st.claims) == ["clm_e1", "clm_ed1"]
    assert [n.node_id for n in st.nodes] == ["n1"]  # start_date-less nodes dropped
    assert st.status == "ready"
    assert ("session.claims_ready", {"claimCount": 2, "timelineNodeCount": 3, "latencyMs": 42, "tokens": 150}) in st.audits
    um = brain.calls[1].user
    assert "\nJOB DESCRIPTION:\nBuild BI dashboards.\n" in um
    # Fallback normalizer path (no claims_json): candidate name falls back to 'Candidate'
    assert '"candidateName": "Candidate"' in um and '"startYear": 2014' in um

    # ═ C. M0 unparseable → markFailed + heuristic fallback claims + rethrow ═══
    sid = make_session({"resumeText": "Acme 2019 - present; Globex 2015 to 2018"})
    brain.calls.clear(); brain.script = ["not json at all"]
    try:
        process_claim_extraction_job(sid)
        raise AssertionError("expected raise")
    except RuntimeError as e:
        assert str(e) == f"[ClaimExtraction] unparseable JSON for session {sid}"
    st = state(sid)
    assert st.status == "failed" and st.error == f"[ClaimExtraction] unparseable JSON for session {sid}"
    # extractClaims → markFailed AND the worker processor → markFailed again (as in TS)
    assert [a for a, _ in st.audits].count("session.claim_extraction_failed") == 2
    assert sorted((c.claim_id, c.claim_text) for c in st.claims) == [
        ("clm_employment_fb01", "2019 - present"), ("clm_employment_fb02", "2015 to 2018")]
    assert {c.source_origin for c in st.claims} == {"heuristic"}

    # ═ D. M0 returns bare JSON `null` → parseOrRepairPlanJson → null (TS too) → unparseable;
    #      M0 returns an ARRAY → `[].claims` is undefined → zero claims, extraction "succeeds" ═
    sid = make_session({"resumeText": "nothing"})
    brain.script = ["null"]
    try:
        svc.extract_claims(sid)
        raise AssertionError("expected raise")
    except RuntimeError as e:
        assert "unparseable JSON" in str(e)
    assert state(sid).status == "failed"
    sid = make_session({"resumeText": "nothing"})
    brain.calls.clear(); brain.script = ["[1, 2]", json.dumps(LEGACY_PLAN)]
    svc.extract_claims(sid)
    st = state(sid)
    assert st.claims == [] and st.status == "ready"
    assert ("session.claims_ready", {"claimCount": 0, "timelineNodeCount": 0, "latencyMs": 42, "tokens": 150}) in st.audits

    # ═ E. M1 failure reasons → plan FAILED with the PlanGenerationError reason ═
    for script, reason in [(["garbage", "still garbage"], "unparseable"), (["THROW"], "llm_unavailable"),
                           ([json.dumps({"stages": [{"stageId": "bogus!", "primaryQuestion": 1}]})], "schema_mismatch")]:
        sid = make_session(RESUME)
        brain.calls.clear(); brain.script = list(script)
        svc.extract_claims(sid)  # never raises for M1 failures
        st = state(sid)
        assert st.status == "failed" and st.error == reason, (reason, st.status, st.error)
        assert ("session.plan_generation_failed", {"reason": reason}) in st.audits
        assert st.plan is None
        assert st.audits[-1][0] == "session.claims_ready"  # extraction itself still succeeded
    # unparseable → exactly one truncation retry with the larger budget
    sid = make_session(RESUME)
    brain.calls.clear(); brain.script = ["garbage", json.dumps(LEGACY_PLAN)]
    svc.extract_claims(sid)
    assert [c.maxTokens for c in brain.calls] == [24000, 32000] and state(sid).status == "ready"

    # prompt_load_failed: deactivate the global m1_plan prompt (fresh PromptStore cache)
    with db_session() as s:
        for p in s.scalars(select(BuddyBrainPrompt).where(BuddyBrainPrompt.prompt_key == "m1_plan")).all():
            p.is_active = 0
    Container.get(PromptStore).invalidate()
    sid = make_session(RESUME)
    brain.calls.clear(); brain.script = []
    svc.extract_claims(sid)
    st = state(sid)
    assert st.status == "failed" and st.error == "prompt_load_failed" and brain.calls == []
    with db_session() as s:
        for p in s.scalars(select(BuddyBrainPrompt).where(BuddyBrainPrompt.prompt_key == "m1_plan")).all():
            p.is_active = 1
    Container.get(PromptStore).invalidate()

    # ═ F. domain track: both gates pass → m1_domain prompt + domain INPUT contract ═
    resolver = Container.get(DomainTrackResolver)
    with db_session() as s:
        tc_domain = s.scalars(select(Dv2TrackChallenge).where(Dv2TrackChallenge.challenge_id == 2)).first()
    sid = make_session(RESUME, challenge_id=2, interview_type="domain_expertise_screen")
    brain.calls.clear(); brain.script = [json.dumps(DOMAIN_PLAN)]
    svc.extract_claims(sid)
    st = state(sid)
    assert [c.callType for c in brain.calls] == ["m1_domain"] and brain.calls[0].system == "SYS:m1_domain"
    payload = json.loads(brain.calls[0].user.split("\n\nGenerate the full plan now.")[0])
    assert payload["candidateName"] == "Ada" and payload["domain"] == "Business Intelligence"
    assert payload["application"] == "Apache Superset" and payload["applications"] == ["Apache Superset", "dbt"]
    assert payload["jobDescription"] is None  # challenge 2 has no embed_job_description
    assert json.loads(payload["candidate_context"])["experiences"][0]["company"] == "Acme"  # parsedResume projection
    assert st.status == "ready" and st.plan.plan_json["promptShape"] == "domain"
    assert st.plan.plan_json["sessionMeta"]["application"] == "Apache Superset"

    # same domain challenge, but the session is stamped general → general path
    sid = make_session(RESUME, challenge_id=2)
    brain.calls.clear(); brain.script = [json.dumps(LEGACY_PLAN)]
    svc.extract_claims(sid)
    assert [c.callType for c in brain.calls] == ["m1_plan"]

    # challenge 3: configured for domain but only m1_domain seeded → gate 2 fails → general
    sid = make_session(RESUME, challenge_id=3, interview_type="domain_expertise_screen")
    brain.calls.clear(); brain.script = [json.dumps(LEGACY_PLAN)]
    svc.extract_claims(sid)
    assert [c.callType for c in brain.calls] == ["m1_plan"] and state(sid).status == "ready"

    # ═ G. DomainTrackResolver gates directly ══════════════════════════════
    with db_session() as s:
        tcs = {c: s.scalars(select(Dv2TrackChallenge).where(Dv2TrackChallenge.challenge_id == c)).first().track_challenge_id
               for c in (1, 2, 3)}
    ctx = resolver.resolve(tcs[2])
    assert ctx["domain"] == "Business Intelligence" and ctx["applications"] == ["Apache Superset", "dbt"]
    assert resolver.resolve(tcs[1]) is None          # gate 1: no domain_interview
    assert resolver.resolve(tcs[3]) is None          # gate 2: prompts not all active
    assert resolver.resolve(None) is None
    assert resolver.resolve(999999) is None          # unknown track challenge → no config
    assert resolver.resolve_for_session("non_technical_authenticity_screen", tcs[2]) is None
    assert resolver.resolve_for_session("domain_expertise_screen", tcs[2]) == ctx
    # deactivating one domain prompt flips gate 2
    with db_session() as s:
        p = s.scalars(select(BuddyBrainPrompt).where(BuddyBrainPrompt.prompt_key == "m5_scorer_domain")).first()
        p.is_active = 0
    Container.get(PromptStore).invalidate()
    assert resolver.resolve(tcs[2]) is None
    print("OK")
    '''
)


def test_claim_extraction_and_domain_track_scenarios(tmp_path):
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'alan.db'}", "PYTHONPATH": str(BACKEND)}
    proc = subprocess.run([sys.executable, "-c", SCRIPT], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0 and proc.stdout.strip().endswith("OK"), proc.stdout[-3000:] + proc.stderr[-6000:]
