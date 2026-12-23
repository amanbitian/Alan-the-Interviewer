"""End-to-end check of the DOMAIN-EXPERTISE track on the seeded demo data.

Runs in a subprocess on a throwaway SQLite DB (so it cannot disturb the
in-process engine other test modules bind), with `BrainLlmClient.call`
replaced by a recorder that answers the M1 domain call with a valid 17-stage
plan. Nothing else is stubbed: session creation, the two-gate
`DomainTrackResolver`, claim extraction (deterministic résumé normaliser),
the job-description lookup, `PlanGenerator` and `normalize_domain_plan` are
the real code.

What it proves about a domain session:
  * both gates pass for the seeded demo challenge and the session is stamped
    `domain_expertise_screen` at creation;
  * question planning is ONE `m1_domain` call whose user message carries the
    domain, the application anchor set, the challenge's JOB DESCRIPTION and a
    résumé projection (`candidate_context`: skills / experiences) — i.e. the
    questions are generated from the résumé and the JD;
  * the plan that comes back is normalised and stored with the 17 fixed
    domain stages, and the general-track challenge stays on the general track.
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
    import json, sys, threading, time

    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import (DEMO_CHALLENGE_NAME, DEMO_DOMAIN_CHALLENGE_NAME, DEMO_JOB_DESCRIPTION,
                              DEMO_USER_ID, seed)
    seed()

    from buddy.services.buddy.brain import brain_llm_client as blc
    from buddy.services.buddy.brain.domain_interview import BUDDY_DOMAIN_INTERVIEW_TYPE, DOMAIN_STAGE_IDS

    HANDS_ON = {"app_capabilities", "input_output", "practical_workflow", "capability_mapping", "feature_to_task",
                "multi_step_workflow", "verifying_correctness", "expected_vs_actual", "automated_verification"}
    SKIPPABLE = {"learning_new_apps", "capability_mapping", "expected_vs_actual", "ai_performing_task", "edge_cases"}
    DEPTH = {"background_intro": 1, "application_experience": 1, "app_capabilities": 1, "input_output": 1,
             "practical_workflow": 3, "feature_to_task": 1, "multi_step_workflow": 1, "verifying_correctness": 3}

    def domain_plan(payload):
        stages = []
        for sid in DOMAIN_STAGE_IDS:
            hands_on = sid in HANDS_ON
            stage = {
                "stageId": sid,
                "depthTier": "hands_on" if hands_on else "surface",
                "targetClaim": f"Hands-on {payload['application']} work ({sid})",
                "depthBudget": DEPTH.get(sid, 0),
                "skippable": sid in SKIPPABLE,
                "scopeIn": "what belongs here",
                "scopeOut": "what does not",
                "primaryQuestion": f"Tell me about {sid.replace('_', ' ')} in {payload['application']}?",
                "evidenceObjective": "names concrete steps",
                "minimumSufficientEvidence": "one concrete example with specifics",
                "branches": {"ifInsufficient": {"question": "Can you give one concrete example?"}},
            }
            if hands_on:
                stage["primaryQuestionGeneric"] = f"Tell me about {sid.replace('_', ' ')} in ${{actualTool}}?"
                stage["toolSlots"] = [{"jobTool": a, "role": "data platform"} for a in payload.get("applications") or [payload["application"]]]
                stage["resumeAlternatives"] = ["Redis"]
                stage["jdSiblingTools"] = []
            stages.append(stage)
        return {
            "planVersion": "M1_domain_test_1",
            "rationale": "Settlement pipeline scenario from the job description.",
            "sessionMeta": {"domain": payload["domain"], "application": payload["application"],
                            "applications": payload.get("applications") or [payload["application"]]},
            "closingMessage": "Thanks, that is everything from me.",
            "stages": stages,
        }

    calls = []
    finish_plan = threading.Event()

    def fake_call(self, args):
        calls.append(args)
        if args.callType == "m1_domain":
            assert finish_plan.wait(30), "candidate setup never finished"
            payload = json.loads(args.user[: args.user.rindex("}") + 1])
            text = json.dumps(domain_plan(payload))
        else:
            raise RuntimeError(f"unexpected LLM call in this test: {args.callType}")
        return blc.BrainCallResult(text=text, usage=blc.TokenUsage(inputTokens=10, outputTokens=10),
                                   latencyMs=5, model="fake", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = fake_call

    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from buddy.main import app
    from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewSession

    with TestClient(app) as client:
        token = client.post("/api/local/login", json={"userId": DEMO_USER_ID}).json()["data"]["token"]
        headers = {"Authorization": f"Bearer {token}"}
        assignments = client.get("/api/local/assignments", params={"userId": DEMO_USER_ID}).json()["data"]
        challenges = {c["challengeName"]: c["challengeId"] for c in client.get("/api/local/challenges", headers=headers).json()["data"]}
        by_challenge = {a["challengeId"]: a["trackChallengeId"] for a in assignments}
        domain_tc = by_challenge[challenges[DEMO_DOMAIN_CHALLENGE_NAME]]
        general_tc = by_challenge[challenges[DEMO_CHALLENGE_NAME]]

        # The domain prompt trio is seeded globally and the challenge carries
        # domain_interview config → both gates pass.
        from buddy.container import Container
        from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
        ctx = Container.get(DomainTrackResolver).resolve(domain_tc)
        assert ctx and ctx["domain"] == "Backend data platforms", ctx
        assert ctx["applications"] == ["PostgreSQL", "Apache Kafka"] and ctx["application"] == "PostgreSQL", ctx
        assert Container.get(DomainTrackResolver).resolve(general_tc) is None

        r = client.post("/api/buddy/sessions", json={"trackChallengeId": domain_tc, "consentSigned": True}, headers=headers)
        assert r.status_code == 200, r.text
        sid = r.json()["data"]["sessionId"]

        try:
            base = f"/api/buddy/sessions/{sid}"
            consent = client.post(f"{base}/consent", json={"recordingConsent": True}, headers=headers)
            assert consent.status_code == 200, consent.text
            device = client.post(f"{base}/device-check", json={
                "cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True,
            }, headers=headers)
            assert device.status_code == 200 and device.json()["data"]["ready"], device.text
            early = client.get(f"{base}/status", headers=headers).json()["data"]
            assert early["status"] == "ready" and not early["planReady"], early
            start = client.post(f"{base}/start", headers=headers)
            assert start.status_code == 422, start.text
        finally:
            finish_plan.set()

        deadline = time.time() + 60
        plan = None
        while time.time() < deadline:
            with db_session() as s:
                plan = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first()
                plan_json = plan.plan_json if plan is not None else None
                sess = s.get(BuddyInterviewSession, sid)
                interview_type, gen_status = sess.interview_type, sess.plan_generation_status
            if plan_json:
                break
            time.sleep(0.2)
        assert interview_type == BUDDY_DOMAIN_INTERVIEW_TYPE, interview_type
        assert plan_json, f"no plan stored (plan_generation_status={gen_status}); calls={[c.callType for c in calls]}"

    m1 = [c for c in calls if c.callType == "m1_domain"]
    assert len(m1) == 1, [c.callType for c in calls]
    assert not [c for c in calls if c.callType == "m1_plan"], "general M1 must not run on a domain session"
    sent = json.loads(m1[0].user[: m1[0].user.rindex("}") + 1])
    # Questions are planned from the domain config, the JD and the résumé.
    assert sent["domain"] == "Backend data platforms" and sent["application"] == "PostgreSQL", sent
    assert sent["applications"] == ["PostgreSQL", "Apache Kafka"], sent
    assert sent["jobDescription"] == DEMO_JOB_DESCRIPTION, sent.get("jobDescription")
    assert sent["candidateName"] == "Priya", sent.get("candidateName")
    context = sent["candidate_context"]
    assert isinstance(context, str) and "Razorpay" in context and "Kafka" in context, context[:300]
    assert "priya.raman@example.com" not in context  # lean projection, no personal identifiers

    stage_ids = [st["stageId"] for st in plan_json["stages"]]
    assert stage_ids == list(DOMAIN_STAGE_IDS), stage_ids
    workflow = next(st for st in plan_json["stages"] if st["stageId"] == "practical_workflow")
    assert workflow["depthBudget"] == 3 and "PostgreSQL" in workflow["primaryQuestion"], workflow
    print("DOMAIN_E2E_OK", json.dumps({"calls": [c.callType for c in calls], "stages": len(stage_ids),
                                        "contextChars": len(context)}))
    '''
)


def test_domain_session_plans_questions_from_resume_and_jd(tmp_path):
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'domain.db'}"
    env["BUDDY_DATA_DIR"] = str(tmp_path)
    env["BUDDY_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
    env["BUDDY_AUTH_DISABLED"] = "true"
    env["BUDDY_DISABLE_SWEEPER"] = "true"
    proc = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert "DOMAIN_E2E_OK" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-6000:]
