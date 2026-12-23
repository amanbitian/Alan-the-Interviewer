"""API smoke tests: health, local login, candidate / challenge / assignment
CRUD, the seeded demo data, and creating a Buddy session. No LLM is needed —
the LLM base URL points at a closed port and claim extraction is stubbed.

Uses a temp SQLite DB (`BUDDY_DATABASE_URL`) set before `buddy` is imported; if
another test module already imported `buddy.db`, the engine is re-bound.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="buddy-api-smoke-")
os.environ["BUDDY_DATABASE_URL"] = f"sqlite:///{Path(_TMP) / 'alan.db'}"
os.environ["BUDDY_DATA_DIR"] = _TMP
os.environ["BUDDY_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
os.environ["BUDDY_AUTH_DISABLED"] = "true"
os.environ["BUDDY_DISABLE_SWEEPER"] = "true"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from buddy.config import get_properties  # noqa: E402

get_properties.cache_clear()

import buddy.db as _db  # noqa: E402

if not str(_db.engine.url).endswith(str(Path(_TMP) / "alan.db")):
    from sqlalchemy import create_engine

    _db.engine = create_engine(
        os.environ["BUDDY_DATABASE_URL"], future=True, connect_args={"check_same_thread": False, "timeout": 30}
    )
    _db.SessionLocal.configure(bind=_db.engine)

from fastapi.testclient import TestClient  # noqa: E402

from buddy.container import Container  # noqa: E402


class _NoopClaimExtraction:
    def __init__(self) -> None:
        self.enqueued: list[str] = []

    def enqueue(self, session_id: str) -> None:
        self.enqueued.append(session_id)


@pytest.fixture(scope="module")
def client():
    from buddy.main import app
    from buddy.services.buddy.claim_extraction_service import ClaimExtractionService

    Container.reset()
    noop = _NoopClaimExtraction()
    Container.set(ClaimExtractionService, noop)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.noop = noop  # type: ignore[attr-defined]
        yield c
    Container.reset()


def test_health(client):
    r = client.get("/api/local/health")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["llm"]["reachable"] is False
    assert data["llm"]["baseUrl"] == "http://127.0.0.1:9/v1"
    assert "whisperAvailable" in data["stt"]
    assert isinstance(data["prompts"]["activeKeys"], list)
    # The seed loads prompts/defaults/*.md as active global prompts.
    if any((get_properties().prompts_dir).glob("*.md")):
        assert "m1_plan" in data["prompts"]["activeKeys"]


def test_ping_and_metrics(client):
    r = client.get("/api/buddy/_ping")
    assert r.status_code == 200 and r.json() == {"success": True, "data": {"ok": True}}
    assert client.get("/api/buddy/_metrics").status_code == 200


def test_login_and_bad_token(client):
    r = client.post("/api/local/login", json={"email": "someone@local.test", "admin": False})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["token"] and data["userId"] and data["admin"] is False
    # Non-admin token on an admin route → 401 (adminAuth).
    r = client.get("/api/admin/buddy/policies", headers={"Authorization": f"Bearer {data['token']}"})
    assert r.status_code == 401
    assert r.json()["success"] is False and r.json()["error"]["code"] == "UNAUTHORIZED"
    # Garbage token → 401 even with auth disabled (a token, when sent, is verified).
    r = client.get("/api/buddy/_ping", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


def test_seeded_demo_data(client):
    candidates = client.get("/api/local/candidates").json()["data"]
    demo = next(c for c in candidates if c["userId"] == 1)
    assert demo["resumeText"] and "Razorpay" in demo["resumeText"]
    challenges = client.get("/api/local/challenges").json()["data"]
    assert challenges and challenges[0]["jobTitle"]
    assignments = client.get("/api/local/assignments", params={"userId": 1}).json()["data"]
    # The seed also adds the Buddy Tech demo challenges, so order is not fixed.
    assigned = {a["challengeId"] for a in assignments}
    assert assignments and challenges[0]["challengeId"] in assigned
    # The domain-expertise demo challenge is seeded and assigned too.
    domain = [c for c in challenges if (c["alanConfiguration"] or {}).get("domain_interview")]
    assert len(domain) == 1 and domain[0]["jobDescription"] and domain[0]["challengeId"] in assigned
    assert domain[0]["alanConfiguration"]["domain_interview"] == {
        "domain": "Backend data platforms",
        "application": "PostgreSQL, Apache Kafka",
    }
    assert demo["country"] == "India"


def test_health_reports_the_fraud_stack_switches(client):
    data = client.get("/api/local/health").json()["data"]
    fs = data["fraudStack"]
    # Text layers are on with the seeded defaults; the image checks wait for a vision model.
    assert fs["tieredScoring"] and fs["locationV2"] and fs["scorecard"]
    assert fs["visionModel"] is None
    assert not (fs["faceVerification"] or fs["backgroundAnalysis"] or fs["screenRecordingAnalysis"])
    assert fs["voiceAnalysis"]["enabled"] is False and fs["faceModels"]["present"] is False
    # …and an inactive optional vision prompt is not reported as a missing required key.
    assert not [k for k in data["prompts"]["missingKeys"] if k.startswith("m5_tier4_")]
    assert {"m5_location_extractor", "m5_scorer_summary"} <= set(data["prompts"]["activeKeys"])


def test_candidate_profile_picture_upload(client):
    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082"
    )
    r = client.post("/api/local/candidates/1/avatar", files={"file": ("me.png", png, "image/png")})
    assert r.status_code == 200, r.text
    url = r.json()["data"]["avatarUrl"]
    # Buddy Tech signs media URLs handed to the browser (B6).
    assert url.startswith("/api/buddy/media/avatar/1-") and url.split("?")[0].endswith(".png") and "sig=" in url
    assert client.get(url).content == png

    # The Tier 4 media lookup resolves the same column to the same file.
    from buddy.models.platform import DeveloperDetail
    from sqlalchemy import select

    with _db.SessionLocal() as s:
        avatar = s.scalars(select(DeveloperDetail.avatar).where(DeveloperDetail.user_id == 1)).one()
    assert "/" not in avatar  # bare file name, as the hosted platform stores it

    assert client.post("/api/local/candidates/1/avatar", files={"file": ("x.gif", b"GIF89a", "image/gif")}).status_code == 400
    assert client.post("/api/local/candidates/1/avatar", files={"file": ("x.png", b"", "image/png")}).status_code == 400
    assert client.post("/api/local/candidates/999999/avatar", files={"file": ("me.png", png, "image/png")}).status_code == 404


def test_candidate_challenge_assignment_crud(client):
    r = client.post(
        "/api/local/candidates",
        json={"email": "dev@local.test", "fullName": "Dev Person", "resumeText": "Engineer at Acme 2019-2024", "country": "Kenya"},
    )
    assert r.status_code == 200, r.text
    cand = r.json()["data"]
    assert cand["country"] == "Kenya" and cand["resumeText"].startswith("Engineer")

    r = client.put(f"/api/local/candidates/{cand['userId']}", json={"summary": "Backend dev", "yearsOfExperience": 5})
    assert r.status_code == 200 and r.json()["data"]["yearsOfExperience"] == 5

    r = client.post(
        f"/api/local/candidates/{cand['userId']}/resume",
        files={"file": ("resume.txt", b"Jane Doe\nStaff Engineer at Initech 2018-2023\n", "text/plain")},
    )
    assert r.status_code == 200, r.text
    assert "Initech" in r.json()["data"]["resumeText"]

    r = client.post(
        "/api/local/challenges",
        json={"challengeName": "Data Eng screen", "jobTitle": "Data Engineer", "jobDescription": "Spark + Airflow"},
    )
    assert r.status_code == 200, r.text
    ch = r.json()["data"]
    assert ch["jobId"] == ch["challengeId"] and ch["alanConfiguration"] == {"embed_job_description": True}

    r = client.put(f"/api/local/challenges/{ch['challengeId']}", json={"challengeDuration": 30})
    assert r.status_code == 200 and r.json()["data"]["challengeDuration"] == 30

    r = client.post("/api/local/assignments", json={"userId": cand["userId"], "challengeId": ch["challengeId"]})
    assert r.status_code == 200, r.text
    a = r.json()["data"]
    assert a["trackChallengeId"] and a["submitId"] and a["jobId"] == ch["challengeId"]

    r = client.post("/api/local/assignments", json={"userId": 999999, "challengeId": ch["challengeId"]})
    assert r.status_code == 404


def test_request_validation_is_400(client):
    r = client.post("/api/buddy/sessions/not-a-uuid/consent", json={"recordingConsent": True})
    assert r.status_code == 400
    body = r.json()
    assert body["success"] is False and body["error_code"] == "API_VALIDATION_ERROR"


def test_create_buddy_session(client):
    token = client.post("/api/local/login", json={"userId": 1}).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}
    tc = client.get("/api/local/assignments", params={"userId": 1}).json()["data"][0]["trackChallengeId"]

    # Consent checkbox is mandatory.
    r = client.post("/api/buddy/sessions", json={"trackChallengeId": tc}, headers=headers)
    assert r.status_code == 400, r.text

    r = client.post("/api/buddy/sessions", json={"trackChallengeId": tc, "consentSigned": True}, headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["sessionId"] and data["status"]
    assert data["consentRequirements"] == {"recordingConsentRequired": True, "biometricConsentRequired": False}
    assert data["claimExtractionStatus"] == "processing"

    r = client.get(f"/api/buddy/sessions/{data['sessionId']}/status", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["sessionId"] == data["sessionId"]

    # Another user may not read it.
    other = client.post("/api/local/login", json={"email": "intruder@local.test", "admin": False}).json()["data"]
    r = client.get(
        f"/api/buddy/sessions/{data['sessionId']}/status", headers={"Authorization": f"Bearer {other['token']}"}
    )
    assert r.status_code in (403, 404)

    # Reviewer view of the session (admin).
    r = client.get(f"/api/buddy/review/sessions/{data['sessionId']}", headers=headers)
    assert r.status_code == 200, r.text


def test_media_path_traversal_refused(client):
    media = get_properties().media_dir
    (media / "x").mkdir(parents=True, exist_ok=True)
    (media / "x" / "a.txt").write_text("hello")
    assert client.get("/api/buddy/media/x/a.txt").text == "hello"
    r = client.get("/api/buddy/media/..%2F..%2Fetc%2Fpasswd")
    assert r.status_code in (400, 404)


def test_problem_bank_counts_every_test(client):
    from collections import Counter

    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.tech.models import TechProblemTest

    with db_session() as s:
        expected = Counter((t.problem_id, bool(t.visible)) for t in s.scalars(select(TechProblemTest)))
    problems = client.get("/api/admin/tech/problems").json()
    problems = problems.get("data", problems)
    problems = problems if isinstance(problems, list) else problems["problems"]
    assert expected and problems
    for p in problems:
        assert (p["visibleTests"], p["hiddenTests"]) == (expected[p["id"], True], expected[p["id"], False]), p["id"]
