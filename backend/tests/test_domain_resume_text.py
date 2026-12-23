"""An UPLOADED résumé must reach the domain question planner.

Uploading a PDF / text résumé on the Candidates page stores only
`parsedResume.resume_text` — none of the structured fields (`skills`,
`experiences`) the ported lean projection reads. The planner then got the
one-line paragraph fallback and never saw the candidate's skills, tools or
project descriptions. `local_domain_candidate_context` sends the résumé text
(contact details scrubbed, capped) in that case and leaves every other case
exactly as ported.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from buddy.services.buddy.brain.domain_candidate_context import (  # noqa: E402
    RESUME_TEXT_CONTEXT_MAX_CHARS,
    domain_candidate_context,
    local_domain_candidate_context,
    resume_text_context,
)

BACKEND = Path(__file__).resolve().parents[1]

CLAIMS = {
    "appliedRole": "Data Engineer",
    "employment": [{"title": "Senior Data Engineer", "company": "Flipkart", "startDate": "2021-01", "endDate": None}],
    "education": [{"degree": "B.Tech", "institution": "NIT Trichy"}],
}

RESUME = """Rahul Verma
rahul.verma@example.com | +91 98765 43210 | (415) 555-0134 | https://rahul.dev | linkedin.com/in/rahulverma | github.com/rahulv

Senior Data Engineer - Bengaluru


Experience
Flipkart - Senior Data Engineer (2021 - present)
- Built CDC pipelines from PostgreSQL 14 into Apache Kafka using Debezium; owned 40 topics, 120000 events/s.
Swiggy - Data Engineer (2018 - 2021)
- Ran Redpanda and Airflow 2.3 for delivery-time analytics; wrote dbt models on Snowflake.
Skills: PostgreSQL, Apache Kafka, Debezium, Redpanda, Airflow, dbt, Snowflake, Python
"""


def snapshot(**parsed) -> dict:
    return {"parsedResume": parsed}


class TestResumeTextContext:
    def test_text_only_resume_replaces_the_paragraph(self):
        ported = domain_candidate_context(snapshot(resume_text=RESUME), CLAIMS)
        assert ported["source"] == "paragraph" and "Kafka" not in ported["text"]  # the gap being closed

        local = local_domain_candidate_context(snapshot(resume_text=RESUME, full_name="Rahul Verma"), CLAIMS)
        assert local["source"] == "resumeText"
        for tool in ("PostgreSQL", "Apache Kafka", "Debezium", "Redpanda", "Airflow", "dbt", "Snowflake"):
            assert tool in local["text"]
        assert "Built CDC pipelines" in local["text"]

    def test_contact_details_are_scrubbed_but_dates_and_numbers_survive(self):
        text = resume_text_context(snapshot(resume_text=RESUME))
        for leaked in ("@example.com", "98765", "555-0134", "rahul.dev", "linkedin.com", "github.com", "http"):
            assert leaked not in text, leaked
        # Year ranges, versions and metrics are not phone numbers.
        for kept in ("(2021 - present)", "(2018 - 2021)", "PostgreSQL 14", "Airflow 2.3", "40 topics", "120000 events/s"):
            assert kept in text, kept
        assert "\n\n" not in text and not text.startswith("\n")

    def test_long_text_is_cut_at_a_line_break_under_the_cap(self):
        long = "\n".join(f"Line {i}: built pipeline number {i} on Kafka" for i in range(2_000))
        text = resume_text_context(snapshot(resume_text=long))
        assert len(text) <= RESUME_TEXT_CONTEXT_MAX_CHARS
        assert text.split("\n")[-1].startswith("Line ") and text.endswith("on Kafka")  # no half line
        unbroken = resume_text_context(snapshot(resume_text="x" * 50_000))
        assert len(unbroken) == RESUME_TEXT_CONTEXT_MAX_CHARS

    def test_structured_resume_is_untouched(self):
        structured = snapshot(skills=["NetSuite"], experiences=[{"title": "ERP Lead", "skills": ["Oracle"]}], resume_text=RESUME)
        assert local_domain_candidate_context(structured, CLAIMS) == dict(domain_candidate_context(structured, CLAIMS))
        assert local_domain_candidate_context(structured, CLAIMS)["source"] == "parsedResume"

    def test_no_usable_text_keeps_the_ported_fallback(self):
        for snap in (None, {}, snapshot(), snapshot(resume_text=""), snapshot(resume_text="   \n "), snapshot(resume_text=123),
                     snapshot(resume_text="a@b.co"), {"parsedResume": "not a dict"}):
            assert local_domain_candidate_context(snap, CLAIMS) == dict(domain_candidate_context(snap, CLAIMS)), snap

    def test_a_summary_alone_does_not_hide_the_uploaded_resume(self):
        # The Candidates page copies its Summary field into the parsed résumé.
        snap = snapshot(resume_text=RESUME, summary="Data engineer focused on streaming platforms.")
        assert domain_candidate_context(snap, CLAIMS)["source"] == "parsedResume"  # a summary and two empty lists
        local = local_domain_candidate_context(snap, CLAIMS)
        assert local["source"] == "resumeText"
        assert local["text"].startswith("Summary: Data engineer focused on streaming platforms.\n")
        assert "Debezium" in local["text"] and "Built CDC pipelines" in local["text"]
        # A summary the résumé already contains is not repeated.
        same = local_domain_candidate_context(snapshot(resume_text=RESUME, summary="Senior Data Engineer - Bengaluru"), CLAIMS)
        assert not same["text"].startswith("Summary:")

    def test_date_ranges_ips_and_package_versions_are_not_mistaken_for_contact_details(self):
        kept = [
            "Acme (2019 - 2021 (2 years))", "(2018-2022) 3 years", "2019-03 - 2021-08", "03.2019 - 08.2021",
            "2014-2018 8.7 CGPA", "Migrated 192.168.1.100 to the new subnet", "Upgraded lodash@4.17.21 and react@18.2.0",
            "ASP.NET/C# and Node.js services",
        ]
        text = resume_text_context(snapshot(resume_text="\n".join(kept)))
        for line in kept:
            assert line in text, line

    def test_more_contact_details_are_removed(self):
        raw = "\n".join([
            "Phone: +91\u00a098765\u00a043210", "Alt: 415\u2013555\u20130134 x", "kaggle.com/rahulv",
            "medium.com/@rahul", "bitbucket.org/rahul/repo", "mail: rahul@sub.example.co.in", "Skills: Kafka",
        ])
        text = resume_text_context(snapshot(resume_text=raw))
        for leaked in ("98765", "0134", "kaggle.com", "medium.com", "bitbucket.org", "example.co.in"):
            assert leaked not in text, leaked
        assert "Skills: Kafka" in text

    def test_oversized_structured_resume_falls_back_to_the_text_when_there_is_one(self):
        huge = snapshot(summary="y" * 45_000, resume_text=RESUME)
        assert domain_candidate_context(huge, CLAIMS)["source"] == "paragraph"
        assert local_domain_candidate_context(huge, CLAIMS)["source"] == "resumeText"


# ── End to end: the candidate uploads a résumé file through the local API ────

SCRIPT = textwrap.dedent(
    r'''
    import json, time
    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_DOMAIN_CHALLENGE_NAME, seed
    seed()
    from buddy.services.buddy.brain import brain_llm_client as blc
    from buddy.services.buddy.brain.domain_interview import DOMAIN_STAGE_IDS

    RESUME = """Rahul Verma
    rahul.verma@example.com | +91 98765 43210
    Flipkart - Senior Data Engineer (2021 - present)
    - Built CDC pipelines from PostgreSQL into Apache Kafka using Debezium; owned 40 topics.
    Swiggy - Data Engineer (2018 - 2021)
    - Ran Redpanda and Airflow for delivery-time analytics; wrote dbt models on Snowflake.
    Skills: PostgreSQL, Apache Kafka, Debezium, Redpanda, Airflow, dbt, Snowflake
    """
    calls = []

    def fake_call(self, args):
        calls.append(args)
        if args.callType == "m1_domain":
            p = json.loads(args.user[: args.user.rindex("}") + 1])
            stages = [{"stageId": sid, "depthTier": "surface", "targetClaim": "x", "depthBudget": 0, "skippable": False,
                       "scopeIn": "a", "scopeOut": "b", "primaryQuestion": f"Tell me about {sid}?",
                       "evidenceObjective": "o", "minimumSufficientEvidence": "m", "branches": {}} for sid in DOMAIN_STAGE_IDS]
            text = json.dumps({"planVersion": "p", "rationale": "r", "closingMessage": "Thanks.", "stages": stages,
                               "sessionMeta": {"domain": p["domain"], "application": p["application"], "applications": [p["application"]]}})
        elif args.callType == "m0_claim_extractor":
            text = json.dumps({"claims": [], "timelineNodes": []})
        else:
            raise RuntimeError("unexpected LLM call in this test: " + args.callType)
        return blc.BrainCallResult(text=text, usage=blc.TokenUsage(inputTokens=1, outputTokens=1), latencyMs=1,
                                   model="fake", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = fake_call
    warmed = []
    blc.BrainLlmClient.warm_up = lambda self, call_type, system, model=None: warmed.append((call_type, len(system), model))
    sequences = []
    blc.BrainLlmClient.warm_up_sequence = lambda self, prompts: sequences.append([(c, len(s), m) for c, s, m in prompts])

    from fastapi.testclient import TestClient
    from buddy.main import app
    from buddy.models.buddy import BuddyInterviewSession

    with TestClient(app) as client:
        r = client.post("/api/local/candidates", json={"fullName": "Rahul Verma", "email": "rahul@example.com", "country": "India"})
        assert r.status_code == 200, r.text
        uid = r.json()["data"]["userId"]
        r = client.post(f"/api/local/candidates/{uid}/resume", files={"file": ("resume.txt", RESUME.encode(), "text/plain")})
        assert r.status_code == 200, r.text
        token = client.post("/api/local/login", json={"userId": uid}).json()["data"]["token"]
        headers = {"Authorization": f"Bearer {token}"}
        challenges = {c["challengeName"]: c["challengeId"] for c in client.get("/api/local/challenges", headers=headers).json()["data"]}
        r = client.post("/api/local/assignments", json={"userId": uid, "challengeId": challenges[DEMO_DOMAIN_CHALLENGE_NAME]}, headers=headers)
        assert r.status_code == 200, r.text
        r = client.post("/api/buddy/sessions", json={"trackChallengeId": r.json()["data"]["trackChallengeId"], "consentSigned": True}, headers=headers)
        assert r.status_code == 200, r.text
        sid = r.json()["data"]["sessionId"]
        deadline, status = time.time() + 60, None
        while time.time() < deadline and status not in ("ready", "failed"):
            with db_session() as s:
                status = s.get(BuddyInterviewSession, sid).plan_generation_status
            time.sleep(0.1)
        assert status == "ready", status

    (m1,) = [c for c in calls if c.callType == "m1_domain"]
    sent = json.loads(m1.user[: m1.user.rindex("}") + 1])
    context = sent["candidate_context"]
    for tool in ("PostgreSQL", "Apache Kafka", "Debezium", "Redpanda", "Airflow", "dbt", "Snowflake"):
        assert tool in context, (tool, context)
    assert "Built CDC pipelines" in context and "(2018 - 2021)" in context, context
    assert "@example.com" not in context and "98765" not in context, context
    assert sent["jobDescription"], sent
    # Plan ready → the live prompts are primed on the LLM server, the follow-up
    # writer's first and the domain evaluator's last (the real client methods
    # are replaced above, so nothing goes on the wire).
    (sequence,) = sequences
    assert [c for c, _n, _m in sequence] == ["dynamic_followup", "m4_domain"], sequence
    assert sequence[0][1] > 1_000 and sequence[1][1] > 5_000 and sequence[1][2] is None, sequence
    assert warmed == [], warmed
    print("RESUME_TEXT_E2E_OK", len(context))
    '''
)


def test_an_uploaded_resume_file_reaches_the_domain_planner(tmp_path):
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'resume.db'}"
    env["BUDDY_DATA_DIR"] = str(tmp_path)
    env["BUDDY_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
    env["BUDDY_AUTH_DISABLED"] = "true"
    env["BUDDY_DISABLE_SWEEPER"] = "true"
    env["BUDDY_LLM_WARM_UP"] = "true"
    proc = subprocess.run([sys.executable, "-c", SCRIPT], cwd=str(BACKEND), env=env, capture_output=True, text=True, timeout=180)
    assert "RESUME_TEXT_E2E_OK" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-6000:]
