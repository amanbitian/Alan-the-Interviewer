"""Prepared follow-ups for question-bank questions (bank_probes.py)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from alan.services.alan.brain import bank_probes as bp

Q = ("Group A had 100 new accounts and 58 activated. Group B had 300 and 204 activated. What are the two rates and the "
     "difference in points? What would you check before crediting the new process?")


@pytest.fixture
def improved(monkeypatch, tmp_path):
    from alan import config

    monkeypatch.setenv("ALAN_FIDELITY_MODE", "improved")
    monkeypatch.setenv("ALAN_DATA_DIR", str(tmp_path))
    config.get_properties.cache_clear()
    bp._memory.clear()
    yield tmp_path
    bp._memory.clear()
    config.get_properties.cache_clear()


class Brain:
    """Replies in order; keeps what it was asked."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def call(self, args):
        self.calls.append(args)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return NS(text=reply if isinstance(reply, str) else json.dumps(reply), latencyMs=1)


OK = {"reveals": False, "unknown": False, "correct": True}
GOOD = "Before crediting the process, what else could explain that gap?"


@pytest.mark.parametrize("point,probe,problem", [
    ("The groups may differ in size or customer type.", GOOD, None),
    ("The totals should match the ledger.", "How would you check that the totals are right?", "generic"),
    ("The difference is 10 points.", "Is the difference 10 points?", "reveals"),
    ("Compare the customer segments and acquisition channel.", "Could the acquisition channel or customer segments matter?",
     "reveals"),
    ("Isolate each input.", "How did you isolate those inputs?", "assumes"),
    ("Check the mix.", "Tell me about the mix.", "length"),
])
def test_probe_problem(point, probe, problem):
    assert bp.probe_problem(Q, point, probe) == problem


def test_rejected_probe_is_rewritten_once_and_wrong_points_are_dropped(improved):
    brain = Brain(
        {"points": [{"point": "The difference is 10 percentage points.", "probe": "What is the gap between the two rates?"},
                    {"point": "The groups may differ in customer type.", "probe": "How would you check the groups?"},
                    {"point": "Group A did better overall.", "probe": "Which group would you back, and why?"},
                    {"point": "Run a controlled test before rollout.", "probe": "What would you do next?"}]},
        {"items": [OK, OK, {**OK, "correct": False}, {**OK, "reveals": True}]},
        {"probes": [GOOD, "How would you verify it?"]},
        {"items": [OK]},
    )
    points = bp.write_points(brain, Q)
    # the judgement first, the arithmetic last; a probe that fails twice is left empty
    assert points == [{"point": "The groups may differ in customer type.", "probe": GOOD},
                      {"point": "Run a controlled test before rollout.", "probe": ""},
                      {"point": "The difference is 10 percentage points.", "probe": "What is the gap between the two rates?"}]
    assert {c.callType for c in brain.calls} == {"bank_probes"} and not brain.replies


def test_questions_about_their_own_project_are_left_to_the_live_writer(improved):
    brain = Brain()
    assert bp.write_points(brain, "On the project you listed, what did you personally do?") == [] and not brain.calls


def test_prepare_stores_once_and_survives_a_restart(improved):
    replies = [{"points": [{"point": "The groups may differ in customer type.", "probe": GOOD}]}, {"items": [OK]}]
    brain = Brain(RuntimeError("down"), *replies)
    assert bp.prepare(brain, [Q], "Analytics") == 0 and bp.points_for(Q, "Analytics") is None
    assert bp.prepare(brain, [Q], "Analytics") == 1
    bp._memory.clear()
    assert bp.points_for(Q, "Analytics")[0]["probe"] == GOOD
    assert bp.prepare(brain, [Q], "Analytics") == 0 and bp.points_for(Q, "Finance") is None
    assert len(list((improved / "bank-probes").glob("*"))) == 1


POINTS = [{"point": "The groups may differ in customer type.", "probe": GOOD},
          {"point": "Run a controlled test.", "probe": "What would you want to see before a wider rollout?"},
          {"point": "The difference is 10 percentage points.", "probe": "What is the gap between the two rates?"}]


@pytest.mark.parametrize("covered,answer,expected", [
    ({"1": "no", "2": "no", "3": "no"}, "58 and 68.", GOOD),
    ({"1": "yes", "2": "partly", "3": "yes"}, "58 and 68, so 10 points.", POINTS[1]["probe"]),
    # the model says the difference was given; the answer never says it
    ({"1": "yes", "2": "yes", "3": "yes"}, "58 and 68.", POINTS[2]["probe"]),
    ({"1": "yes", "2": "yes", "3": "no"}, "A gap of 10 points.", None),
    ({"1": "no", "2": "no"}, "58 and 68.", None),
    (["no", "no", "no"], "58 and 68.", None),
])
def test_choose(covered, answer, expected):
    chosen = bp.choose(POINTS, covered, Q, answer)
    assert (chosen and chosen["probe"]) == expected


def test_pick_skips_what_was_asked_and_falls_back(improved, monkeypatch):
    no = {"1": "no", "2": "no", "3": "no"}
    assert bp.pick_probe(Brain(), question=Q, answer="58 and 68.") is None  # nothing prepared, no call
    bp._memory[bp._key(Q, "")] = POINTS
    assert bp.pick_probe(Brain(no), question=Q, answer="58 and 68.") == GOOD
    assert bp.pick_probe(Brain(no), question=Q, answer="58.", asked=[f"Right. {GOOD}"]) == POINTS[1]["probe"]
    assert bp.pick_probe(Brain(RuntimeError("slow")), question=Q, answer="58.") is None
    assert bp.pick_probe(Brain("not json"), question=Q, answer="58.") is None
    monkeypatch.setenv("ALAN_PREPARED_FOLLOWUPS", "false")
    assert bp.pick_probe(Brain(), question=Q, answer="58.") is None


E2E = textwrap.dedent(
    r'''
    import json, os, time
    OWN = os.environ.get("TEST_OWN_PROBE")
    from alan.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_DOMAIN_CHALLENGE_NAME, DEMO_USER_ID, seed
    seed()
    from alan.services.alan.brain import brain_llm_client as blc

    Q1 = "A report shows sales up but refunds doubled. What would you tell the sales lead?"
    Q2 = "Two warehouses disagree on stock for one item. What would you do before the next order?"
    PROBE = "What would change your advice if this continued for a quarter?"
    calls = []

    def fake_call(self, args):
        calls.append(args.callType)
        if args.callType == "bank_probes":
            text = ({"items": [{"reveals": False, "unknown": False, "correct": True}]} if "Follow-up:" in args.user else
                    {"points": [{"point": "Net revenue matters, not gross.", "probe": PROBE}]})
        elif args.callType == "bank_probe_pick":
            text = {"1": "no"}
        elif args.callType == "m4_domain":
            weak = "activeStageId: bank0" in args.user and "depthRemaining: 1" in args.user
            text = {"nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
                    "classification": "insufficient" if weak else "specific", "confidence": 0.8, "needsFollowup": weak,
                    "followupHint": "more", "chosenShape": "connector", "ackReasoning": "x",
                    "ack": "Got it.", "reasoning": "t", "toolStatuses": []}
        else:
            raise RuntimeError("unexpected LLM call: " + args.callType)
        return blc.BrainCallResult(text=json.dumps(text), usage=blc.TokenUsage(inputTokens=1, outputTokens=1),
                                   latencyMs=5, model="fake", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = fake_call
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from alan.main import app
    from alan.models.alan import AlanInterviewPlan
    from alan.services.alan.brain import bank_probes as bp

    with TestClient(app) as client:
        admin = {"Authorization": "Bearer " + client.post("/api/local/login", json={"userId": 1, "admin": True}).json()["data"]["token"]}
        H = {"Authorization": "Bearer " + client.post("/api/local/login", json={"userId": DEMO_USER_ID, "admin": False}).json()["data"]["token"]}
        ch = next(c for c in client.get("/api/local/challenges", headers=admin).json()["data"]
                  if c["challengeName"] == DEMO_DOMAIN_CHALLENGE_NAME)
        own = [{"question": Q1, "points": [{"point": "Say what to do next.", "probe": OWN}]}, Q2] if OWN else [Q1, Q2]
        cfg = {**ch["alanConfiguration"], "question_bank": own}
        denied = client.post("/api/local/question_review", headers=H, json={"alanConfiguration": cfg}).status_code
        r = client.put(f"/api/local/challenges/{ch['challengeId']}", headers=admin, json={"alanConfiguration": cfg})
        assert r.status_code == 200, r.text
        domain = cfg["domain_interview"]["domain"]
        end = time.time() + 30
        while time.time() < end and not ((OWN or bp.points_for(Q1, domain)) and bp.points_for(Q2, domain)):
            time.sleep(0.1)
        prepared_on_save = calls.count("bank_probes")
        tc = next(a["trackChallengeId"] for a in client.get("/api/local/assignments", params={"userId": DEMO_USER_ID}).json()["data"]
                  if a["challengeId"] == ch["challengeId"])
        sid = client.post("/api/alan/sessions", json={"trackChallengeId": tc, "consentSigned": True}, headers=H).json()["data"]["sessionId"]
        base = f"/api/alan/sessions/{sid}"
        client.post(f"{base}/consent", json={"recordingConsent": True}, headers=H)
        client.post(f"{base}/device-check", json={"cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True}, headers=H)
        plan, end = None, time.time() + 60
        while plan is None and time.time() < end:
            with db_session() as s:
                row = s.scalars(select(AlanInterviewPlan).where(AlanInterviewPlan.session_id == sid)).first()
                plan = row.plan_json if row else None
            time.sleep(0.1)
        r = client.post(f"{base}/start", headers=H)
        said, bodies = [r.json()["data"]["turn"]["contentText"]], [r.text]
        for a in ["I have spent five years as an analyst at a retailer, mostly on weekly sales reports.",
                  "I would say that sales are up and the campaign is clearly working for the team.",
                  "I would move the conversation to revenue after refunds and ask which products come back.",
                  ]:
            r = client.post(f"{base}/turns", json={"transcriptText": a}, headers=H)
            assert r.status_code == 200, r.text
            said.append((r.json()["data"]["nextTurn"] or {}).get("contentText")); bodies.append(r.text)
    print("BANK_E2E", json.dumps({"said": said, "calls": calls, "saved": prepared_on_save, "denied": denied,
                                  "leak": any("Net revenue matters" in b for b in bodies) or "Net revenue matters" in json.dumps(plan)}))
    '''
)


def _interview(tmp_path, **extra):
    env = {**os.environ, "ALAN_DATABASE_URL": f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}", "ALAN_DATA_DIR": str(tmp_path),
           "ALAN_FIDELITY_MODE": "improved", "ALAN_LLM_RUNTIME": "default", "ALAN_LLM_WARM_UP": "false",
           "ALAN_VOICE_STORE_DIR": str(tmp_path / "voices"), "ALAN_VOICE_IMPORT_LEGACY": "false", "PYTHONUTF8": "1", **extra}
    out = subprocess.run([sys.executable, "-c", E2E], cwd=Path(__file__).resolve().parents[1], env=env,
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    line = next((x for x in out.stdout.splitlines() if x.startswith("BANK_E2E")), None)
    assert line, out.stdout[-2000:] + out.stderr[-4000:]
    return json.loads(line.split(" ", 1)[1])


def test_prepared_follow_up_is_asked_in_the_interview(tmp_path):
    result = _interview(tmp_path)
    assert "refunds doubled" in result["said"][1]
    assert "continued for a quarter" in result["said"][2]
    assert "Two warehouses" in result["said"][3]
    assert "dynamic_followup" not in result["calls"]
    assert result["saved"] == 4 and result["calls"].count("bank_probes") == 4  # on save, not again per candidate
    assert not result["leak"] and result["denied"] == 401


def test_a_recruiters_follow_up_is_asked_word_for_word(tmp_path):
    own = "What did you drop last time, and why?"
    result = _interview(tmp_path, TEST_OWN_PROBE=own)
    assert own in result["said"][2] and "dynamic_followup" not in result["calls"]
    assert result["saved"] == 2  # only the other question was prepared


# ── the role form's review panel (question_review.py) ────────────────────────


def test_recruiter_points_are_read_cleaned_and_used(improved):
    cfg = {"question_bank": ["Plain?", {"question": f"  {Q} ", "points": [
        {"point": " Compare  like with like ", "probe": "What would you compare?"}, {"point": ""}, "junk"]}]}
    assert bp.edited_points(cfg, Q) == [{"point": "Compare like with like", "probe": "What would you compare?"}]
    assert bp.edited_points(cfg, "Plain?") == [] and bp.edited_points({"question_bank": "auto"}, Q) == []
    bp._memory[bp._key(Q, "")] = POINTS
    asked = bp.pick_probe(Brain({"1": "no"}), question=Q, answer="58.", edited=bp.edited_points(cfg, Q))
    assert asked == "What would you compare?"


def _until_done(review, *args):
    import time

    for _ in range(200):
        out = review(*args, start=False)
        if out["status"] != "writing":
            return out
        time.sleep(0.02)
    raise AssertionError("still writing")


def test_review_writes_the_questions_and_points_then_reads_them(improved, monkeypatch):
    from alan.services.alan.brain import plan_cache, plan_generator, question_review

    monkeypatch.setattr(plan_cache, "model_identity", lambda: ["test-model"])
    question_review._jobs.clear()
    calls = []

    class Model:
        def call(self, args):
            calls.append(args.callType)
            if args.callType == "m1_domain_compact":
                body = {"questions": [{"competency": f"Skill {i}", "question": f"A metric moved {i} points overnight. What would you do first?"}
                                      for i in range(6)]}
            elif "Follow-up:" in args.user:
                body = {"items": [OK]}
            else:
                body = {"points": [{"point": "Rule out a broken feed.", "probe": "What might explain it other than behaviour?"}]}
            return NS(text=json.dumps(body), latencyMs=1)

    real = plan_generator.PlanGenerator
    monkeypatch.setattr(plan_generator, "PlanGenerator", lambda: real(brain=Model(), prompt_store=NS()))
    cfg = {"question_bank": "auto", "question_bank_count": 6, "domain_interview": {"domain": "Analytics", "application": "SQL"}}
    args = (cfg, "Retention analyst.")
    assert question_review.review(*args, start=False) == {"status": "idle", "questions": []} and not calls
    assert question_review.review(*args, start=True)["status"] == "writing"
    out = _until_done(question_review.review, *args)
    assert out["status"] == "ready" and len(out["questions"]) == 6 and out["questions"][0]["points"][0]["probe"]
    n = len(calls)
    question_review._jobs.clear()  # another server, or a restart: read back, nothing rewritten
    assert question_review.review(*args, start=True)["status"] == "ready" and len(calls) == n
    # a role's own list: its edited points win, and only the missing ones are written
    own = {**cfg, "question_bank": [{"question": "A new case?", "points": [{"point": "Mine", "probe": ""}]}]}
    assert question_review.review(own, None, start=True) == {"status": "ready", "questions": [
        {"question": "A new case?", "competency": "", "points": [{"point": "Mine", "probe": ""}]}]}
    assert len(calls) == n


def test_review_says_when_it_cannot_help_or_failed(improved, monkeypatch):
    from alan.services.alan.brain import plan_cache, plan_generator, question_review

    monkeypatch.setattr(plan_cache, "model_identity", lambda: ["test-model"])
    question_review._jobs.clear()
    real = plan_generator.PlanGenerator
    monkeypatch.setattr(plan_generator, "PlanGenerator", lambda: real(
        brain=NS(call=lambda args: (_ for _ in ()).throw(RuntimeError("down"))), prompt_store=NS()))
    domain = {"domain_interview": {"domain": "Analytics", "application": "SQL"}}
    assert question_review.review({"question_bank": "auto"}, "JD", start=True)["reason"] == "domain"
    assert question_review.review({"question_bank": "auto", **domain}, " ", start=True)["reason"] == "jobDescription"
    assert question_review.review(domain, "JD", start=True)["reason"] == "questions"
    args = ({"question_bank": "auto", **domain}, "JD")
    question_review.review(*args, start=True)
    assert _until_done(question_review.review, *args) == {"status": "failed", "questions": []}
