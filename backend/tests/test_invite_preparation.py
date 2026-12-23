"""Preparing an interview at invite time (switch `prepare_at_invite`), through
the real routes and jobs with the two model steps counted: with the switch on,
the candidate's own interview makes no model call; anything that changes the
questions afterwards makes it prepare normally. Subprocess, throwaway database."""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent(
    r'''
    import json, threading, time

    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_CHALLENGE_NAME, DEMO_DOMAIN_CHALLENGE_NAME, DEMO_USER_ID, seed
    seed()

    from fastapi.testclient import TestClient
    from sqlalchemy import func, select
    from buddy import queues
    from buddy.main import app
    from buddy.models.buddy import BuddyClaim, BuddyInterviewPlan, BuddyInterviewSession, BuddyTimelineIssue
    from buddy.models.platform import DeveloperDetail, Dv2ChallengeSubmit
    from buddy.services.buddy import feature_switches as fs, invite_preparation
    from buddy.services.buddy.brain import brain_llm_client as blc, plan_generator as pg

    calls = []
    slow = threading.Event(); slow.set()

    def fake_call(self, args):
        calls.append(args.callType)
        slow.wait(20)
        text = json.dumps({
            "claims": [{"claim_id": "clm_1", "category": "employment", "subtype": "role", "claim_text": "Backend engineer at Razorpay",
                        "importance": "high", "confidence": 0.9, "source_origin": "resume", "source_field": "experience",
                        "source_text": "Backend engineer", "normalized": {}, "verification_strategy": []}],
            "timeline_nodes": [{"node_id": "n1", "type": "employment", "label": "Razorpay", "start_date": "2021-01",
                                "end_date": "present"},
                               {"node_id": "n2", "type": "employment", "label": "Zeta", "start_date": "2020-06",
                                "end_date": "2022-06"}]})
        return blc.BrainCallResult(text=text, usage=blc.TokenUsage(), latencyMs=5, model="fake")

    def fake_plan(self, args):
        calls.append("plan")
        return {"plan": {"stages": [{"stageId": "s1"}], "for": args["claims"]}, "repaired": False,
                "inputTokens": 1, "outputTokens": 1, "latencyMs": 20000}

    blc.BrainLlmClient.call = fake_call
    pg.PlanGenerator.generate = fake_plan
    # No ready-made résumé data, so the résumé has to be read by the model too.
    with db_session() as s:
        for d in s.scalars(select(DeveloperDetail)):
            d.parsed_resume_data = None

    client = TestClient(app)      # no worker threads: jobs run when the test says so
    token = client.post("/api/local/login", json={"userId": DEMO_USER_ID}).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}
    names = {c["challengeName"]: c["challengeId"] for c in client.get("/api/local/challenges", headers=headers).json()["data"]}

    def assign(name):
        r = client.post("/api/local/assignments", json={"userId": DEMO_USER_ID, "challengeId": names[name]}, headers=headers)
        return r.json()["data"]["trackChallengeId"]

    def invite(tc):
        return client.post(f"/api/local/assignments/{tc}/invite", headers=headers).json()["data"]["preparation"]

    def interview(tc, name):
        """The candidate opens the interview; returns (plan, model calls it needed)."""
        calls.clear()
        sid = client.post("/api/buddy/sessions", json={"trackChallengeId": tc, "roleApplied": name, "consentSigned": True},
                          headers=headers).json()["data"]["sessionId"]
        for _ in range(200):
            queues.run_pending()
            with db_session() as s:
                plan = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first()
                claims = s.scalar(select(func.count()).select_from(BuddyClaim).where(BuddyClaim.session_id == sid))
            if plan is not None:
                assert claims == 1, claims
                return plan.plan_json, list(calls)
            time.sleep(0.05)
        raise AssertionError(f"no plan; calls={calls}")

    def totals():
        with db_session() as s:
            return [s.scalar(select(func.count()).select_from(m)) for m in
                    (BuddyInterviewSession, Dv2ChallengeSubmit, BuddyClaim, BuddyInterviewPlan)]

    for name in (DEMO_CHALLENGE_NAME, DEMO_DOMAIN_CHALLENGE_NAME):
        # Off: nothing is prepared, and the interview does the work itself.
        fs.set_switch(fs.PREPARE_AT_INVITE, False)
        tc = assign(name)
        assert invite(tc) is None
        calls.clear(); queues.run_pending(); assert not calls, calls

        # On: the invite does the work and leaves no trace of itself.
        fs.set_switch(fs.PREPARE_AT_INVITE, True)
        before = totals()
        assert invite(tc) == "queued"
        assert queues.run_pending() == 1
        assert calls == ["m0_claim_extractor", "plan"], calls
        assert totals() == before, (before, totals())

        plan, needed = interview(tc, name)
        assert needed == [], needed
        assert plan["stages"], plan

        # Inviting someone who has already started does nothing.
        calls.clear()
        assert invite(tc) == "queued"
        queues.run_pending(); assert not calls, calls

    # A setting changed after the invite: the interview is prepared the normal way.
    tc = assign(DEMO_CHALLENGE_NAME)
    from buddy.models.platform import Dv2Challenge
    with db_session() as s:
        ch = s.get(Dv2Challenge, names[DEMO_CHALLENGE_NAME])
        ch.alan_configuration = {**(ch.alan_configuration or {}), "interview_minutes": 17}
    from buddy.container import Container
    from buddy.services.buddy.brain.prompt_store import PromptStore
    for cache in vars(Container.get(PromptStore)).values():
        if isinstance(cache, dict):
            cache.clear()
    _, needed = interview(tc, DEMO_CHALLENGE_NAME)
    assert "plan" in needed, needed

    # The candidate opens the link while the preparation is running: they wait
    # for it instead of doing the same work a second time.
    from buddy.services.buddy.brain import plan_cache
    for f in plan_cache._dir().glob("*.json"):
        f.unlink()
    tc = assign(DEMO_DOMAIN_CHALLENGE_NAME)
    slow.clear(); calls.clear()
    worker = threading.Thread(target=invite_preparation.prepare, args=(tc,)); worker.start()
    while not calls:
        time.sleep(0.02)
    threading.Timer(0.5, slow.set).start()
    sid = client.post("/api/buddy/sessions", json={"trackChallengeId": tc, "roleApplied": DEMO_DOMAIN_CHALLENGE_NAME,
                      "consentSigned": True}, headers=headers).json()["data"]["sessionId"]
    listed = client.get("/api/buddy/review/sessions", headers=headers)
    assert "prepare-" not in listed.text
    from buddy.services.buddy.claim_extraction_service import ClaimExtractionService
    Container.get(ClaimExtractionService).extract_claims(sid)
    worker.join()
    assert calls == ["m0_claim_extractor", "plan"], calls

    # One left behind by a crash is removed by the next preparation.
    with db_session() as s:
        real = s.get(BuddyInterviewSession, sid)
        s.add(BuddyInterviewSession(id="prepare-crashed", user_id=real.user_id, submit_id=real.submit_id,
              track_challenge_id=tc, profile_snapshot_id=real.profile_snapshot_id, status="abandoned",
              interview_type=real.interview_type))
        submit = real.submit_id
    with db_session() as s:      # its own submission, as the real thing has
        extra = Dv2ChallengeSubmit(user_id=DEMO_USER_ID, challenge_id=1); s.add(extra); s.flush()
        s.get(BuddyInterviewSession, "prepare-crashed").submit_id = extra.submit_id
        extra_id = extra.submit_id
    invite_preparation.clean_up()
    with db_session() as s:
        assert s.get(BuddyInterviewSession, "prepare-crashed") is None and s.get(Dv2ChallengeSubmit, extra_id) is None
        assert s.get(Dv2ChallengeSubmit, submit) is not None and s.get(BuddyInterviewSession, sid) is not None
    print("INVITE_PREPARATION_OK")
    '''
)


def test_interview_prepared_at_invite_needs_no_model_call(tmp_path):
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'invite.db'}", "BUDDY_DATA_DIR": str(tmp_path),
           "BUDDY_LLM_BASE_URL": "http://127.0.0.1:9/v1", "BUDDY_LLM_RUNTIME": "default", "BUDDY_AUTH_DISABLED": "true",
           "BUDDY_DISABLE_SWEEPER": "true", "BUDDY_FIDELITY_MODE": "improved", "BUDDY_LLM_WARM_UP": "false"}
    proc = subprocess.run([sys.executable, "-c", SCRIPT], cwd=str(BACKEND), env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=180)
    assert "INVITE_PREPARATION_OK" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-6000:]
