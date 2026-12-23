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

from buddy.services.buddy.brain import bank_probes as bp

Q = ("Group A had 100 new accounts and 58 activated. Group B had 300 and 204 activated. What are the two rates and the "
     "difference in points? What would you check before crediting the new process?")


@pytest.fixture
def improved(monkeypatch, tmp_path):
    from buddy import config

    monkeypatch.setenv("BUDDY_FIDELITY_MODE", "improved")
    monkeypatch.setenv("BUDDY_DATA_DIR", str(tmp_path))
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
    monkeypatch.setenv("BUDDY_PREPARED_FOLLOWUPS", "false")
    assert bp.pick_probe(Brain(), question=Q, answer="58.") is None


WHAT_IF = "What if the numbers had to go to the board within an hour?"
CHECKED = {"different": True, "answerable": True, "realistic": True, "hints": False}


def test_what_if_is_written_checked_stored_and_picked(improved, monkeypatch):
    from buddy.services.buddy.brain import what_if as wi

    wi._memory.clear()
    drafts = [{"question": "What if your plan failed within the first week?"},  # assumes what they said
              {"question": "What if the report had one more column in it?", "changes": "Nothing."},
              {"question": WHAT_IF, "changes": "Say what is known and what is not."}]
    brain = Brain(RuntimeError("down"), {"items": drafts}, {"items": [{**CHECKED, "different": False}, CHECKED]})
    assert wi.prepare(brain, [Q]) == 0 and wi.for_question(Q) is None
    assert wi.prepare(brain, [Q]) == 1 and wi.prepare(brain, [Q]) == 0 and not brain.replies
    wi._memory.clear()
    assert wi.for_question(Q) == WHAT_IF and bp.points_for(Q) is None
    assert wi.write(Brain(), "On the project you listed, what did you personally do?") == ""

    assert wi.pick(Q, "58 and 68, then I would compare the mix.") == WHAT_IF
    assert wi.pick(Q, "I would compare the mix.", asked=[f"Right. {WHAT_IF}"]) is None
    assert wi.pick(Q, "If the board needs it within the hour, I would say what we know.") is None  # already said
    own = lambda text: {"question_bank": [{"question": Q, "whatIf": text}]}  # noqa: E731
    assert wi.pick(Q, "The mix.", buddy_config=own("What if it was one customer?")) == "What if it was one customer?"
    assert wi.pick(Q, "The mix.", buddy_config=own("")) is None  # the recruiter wants none here
    monkeypatch.setenv("BUDDY_STRONG_FOLLOWUPS", "false")
    assert wi.pick(Q, "The mix.") is None


def test_what_ifs_are_few_and_spread_out():
    from buddy.services.buddy.brain.what_if import due

    def asked_at(total, good):
        out = []
        for i in range(total):
            if i in good and due(i, total, len(out)):
                out.append(i)
        return out

    assert asked_at(15, range(15)) == [0, 5, 10]
    assert asked_at(15, [12, 13, 14]) == [12, 13, 14]  # a late run of good answers is still tested
    assert asked_at(8, range(8)) == [0, 4] and asked_at(3, range(3)) == [0] and asked_at(5, []) == []


def test_what_if_answers_are_reported_but_never_scored():
    from buddy.services.buddy.brain.question_bank import stage_scores
    from buddy.services.buddy.domain_scoring_pipeline import DomainScoringPipeline

    plan = {"stages": [{"stageId": "bank0", "primaryQuestion": Q}, {"stageId": "bank1", "primaryQuestion": "Next case?"}]}
    turns, evals = [], []

    def say(n, question, stage, score, fired):
        turns.append(NS(id=f"i{n}", role="interviewer", sequence_num=2 * n, content_text=question))
        turns.append(NS(id=f"c{n}", role="candidate", sequence_num=2 * n + 1, content_text="An answer.",
                        classification_payload={"assessment": {"answerScore": score}}))
        evals.append(NS(turn_id=f"c{n}", stage_id=stage, branch_fired=fired))

    say(1, Q, "bank0", 4, "what_if")
    say(2, WHAT_IF, "bank0", 1, None)
    say(3, "Next case?", "bank1", 4, "what_if")
    say(4, "What if it was one customer?", "bank1", 5, None)
    answers = DomainScoringPipeline._bank_answers(None, plan, turns, evals)
    assert [a["whatIf"] for a in answers] == [False, True, False, True]
    from buddy.services.buddy.brain.what_if import results

    brain = Brain({"handled": "no"}, {"handled": "yes"})
    assert [(w["question"], w["handled"]) for w in results(brain, answers)] == [
        (WHAT_IF, "no"), ("What if it was one customer?", "yes")]
    assert "First answer: An answer." in brain.calls[0].user
    assert [w["handled"] for w in results(Brain(RuntimeError("down"), "junk"), answers)] == [None, None]
    silent = [{**a, "nonAnswer": a["whatIf"]} for a in answers]
    assert [w["handled"] for w in results(Brain(), silent)] == ["no", "no"]  # nothing said: no model call
    scored = stage_scores(plan, [(a["stageId"], a["score"], a["direct"]) for a in answers if not a["whatIf"]])
    assert [s["score"] for s in scored] == [4, 4]


E2E = textwrap.dedent(
    r'''
    import json, os, time
    OWN = os.environ.get("TEST_OWN_PROBE")
    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_DOMAIN_CHALLENGE_NAME, DEMO_USER_ID, seed
    seed()
    from buddy.services.buddy.brain import brain_llm_client as blc

    Q1 = "A report shows sales up but refunds doubled. What would you tell the sales lead?"
    Q2 = "Two warehouses disagree on stock for one item. What would you do before the next order?"
    PROBE = "What would change your advice if this continued for a quarter?"
    WHAT_IF = "What if head office refused to let anyone count the shelves this week?"
    GOOD = os.environ.get("TEST_GOOD")
    calls = []

    def fake_call(self, args):
        calls.append(args.callType)
        if args.callType in ("m4_domain", "bank_probe_pick") and os.environ.get("TEST_MODEL_S"):
            time.sleep(float(os.environ["TEST_MODEL_S"]) * (0.35 if args.callType == "bank_probe_pick" else 1))
        if args.callType == "bank_probes":
            text = ({"items": [{"reveals": False, "unknown": False, "correct": True}]} if "Follow-up:" in args.user else
                    {"points": [{"point": "Net revenue matters, not gross.", "probe": PROBE}]})
        elif args.callType == "bank_probe_pick":
            text = {"1": "no"}
        elif args.callType == "bank_what_if":
            text = ({"items": [{"different": True, "answerable": True, "realistic": True, "hints": False}]}
                    if "Follow-up:" in args.user else {"items": [{"question": WHAT_IF, "changes": "Act with less."}]})
        elif args.callType == "m4_domain":
            weak = not GOOD and "activeStageId: bank0" in args.user and "depthRemaining: 1" in args.user
            text = {"nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
                    "classification": "insufficient" if weak else "specific", "confidence": 0.8, "needsFollowup": weak,
                    "followupHint": "more", "chosenShape": "connector", "ackReasoning": "x",
                    "ack": "Got it.", "reasoning": "t", "toolStatuses": []}
            if GOOD and "activeStageId: bank0" in args.user:
                tested = "counted the shelves" in args.user  # the answer to the what-if, a weak one
                text["dims"] = {"intent": "answer", "relevance": "yes", "specificity": "concrete", "evidence": "own_work",
                                "correctness": "sound", "completeness": "missing" if tested else "complete",
                                "contradiction": "none", "verification": "no"}
                text.update({"classification": "insufficient", "needsFollowup": True} if tested else {})
        else:
            raise RuntimeError("unexpected LLM call: " + args.callType)
        return blc.BrainCallResult(text=json.dumps(text), usage=blc.TokenUsage(inputTokens=1, outputTokens=1),
                                   latencyMs=5, model="fake", isFallback=False, fallbackOf=None)

    blc.BrainLlmClient.call = fake_call
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from buddy.main import app
    from buddy.models.buddy import BuddyInterviewPlan
    from buddy.services.buddy.brain import bank_probes as bp
    from buddy.services.buddy.brain.speculative_judge import speculative_judges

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
        sid = client.post("/api/buddy/sessions", json={"trackChallengeId": tc, "consentSigned": True}, headers=H).json()["data"]["sessionId"]
        base = f"/api/buddy/sessions/{sid}"
        client.post(f"{base}/consent", json={"recordingConsent": True}, headers=H)
        client.post(f"{base}/device-check", json={"cameraAvailable": True, "microphoneAvailable": True, "screenShareAvailable": True}, headers=H)
        plan, end = None, time.time() + 60
        while plan is None and time.time() < end:
            with db_session() as s:
                row = s.scalars(select(BuddyInterviewPlan).where(BuddyInterviewPlan.session_id == sid)).first()
                plan = row.plan_json if row else None
            time.sleep(0.1)
        r = client.post(f"{base}/start", headers=H)
        said, bodies = [r.json()["data"]["turn"]["contentText"]], [r.text]
        answers = ["I have spent five years as an analyst at a retailer, mostly on weekly sales reports.",
                  "I would say that sales are up and the campaign is clearly working for the team.",
                  "I would move the conversation to revenue after refunds and ask which products come back.",
                   ]
        if GOOD:
            answers[2] = "Then I would wait until somebody has counted the shelves for me."
        spec_on = os.environ.get("BUDDY_LLM_SPECULATIVE_JUDGE") == "true"
        turn_ms = []
        for a in answers:
            if spec_on:
                from buddy.container import Container
                from buddy.models.buddy import BuddyInterviewSession
                from buddy.services.buddy.orchestrator_service import OrchestratorService
                with db_session() as s:
                    sess = s.get(BuddyInterviewSession, sid)
                    s.expunge(sess)
                heard = a.replace(".", ", really.") if os.environ.get("TEST_SPEC_WRONG") else a
                Container.get(OrchestratorService).speculate_judge(sess, heard)
                if os.environ.get("TEST_END_WAIT"):
                    time.sleep(float(os.environ["TEST_END_WAIT"]))  # the end-of-turn wait
                else:
                    end = time.time() + 15
                    while time.time() < end and not all(x.done.is_set() for x in speculative_judges._runs.get(sid, [])):
                        time.sleep(0.05)
            elif os.environ.get("TEST_END_WAIT"):
                time.sleep(float(os.environ["TEST_END_WAIT"]))
            t_post = time.time()
            r = client.post(f"{base}/turns", json={"transcriptText": a}, headers=H)
            turn_ms.append(round((time.time() - t_post) * 1000))
            assert r.status_code == 200, r.text
            said.append((r.json()["data"]["nextTurn"] or {}).get("contentText")); bodies.append(r.text)
    print("BANK_E2E", json.dumps({"said": said, "calls": calls, "saved": prepared_on_save, "denied": denied, "spec": speculative_judges.stats, "turn_ms": turn_ms,
                                  "leak": any("Net revenue matters" in b for b in bodies) or "Net revenue matters" in json.dumps(plan)}))
    '''
)


def _interview(tmp_path, **extra):
    tmp_path.mkdir(exist_ok=True)
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}", "BUDDY_DATA_DIR": str(tmp_path),
           "BUDDY_FIDELITY_MODE": "improved", "BUDDY_LLM_RUNTIME": "default", "BUDDY_LLM_WARM_UP": "false",
           "BUDDY_VOICE_STORE_DIR": str(tmp_path / "voices"), "BUDDY_VOICE_IMPORT_LEGACY": "false", "PYTHONUTF8": "1", **extra}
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


def test_the_pick_started_beside_the_judge_asks_the_same_follow_ups(tmp_path):
    # BUDDY_LLM_SPECULATIVE_PROBE_PICK starts the pick while the judge is still
    # working. What Buddy says must not change; only when the call is made does.
    base = _interview(tmp_path / "base")
    fast = _interview(tmp_path / "fast", BUDDY_LLM_SPECULATIVE_PROBE_PICK="true")
    assert fast["said"] == base["said"]
    assert "dynamic_followup" not in fast["calls"] and not fast["leak"]
    # It may pick for an answer that needed no follow-up, never for fewer.
    assert fast["calls"].count("bank_probe_pick") >= base["calls"].count("bank_probe_pick") > 0


def test_a_speculative_judge_changes_nothing_Buddy_says_and_replaces_the_real_calls(tmp_path):
    base = _interview(tmp_path / "base")
    spec = _interview(tmp_path / "spec", BUDDY_LLM_SPECULATIVE_JUDGE="true")
    assert spec["said"] == base["said"] and not spec["leak"]
    assert spec["spec"]["hit"] == 3 and spec["spec"]["miss"] == 0
    # Each used run stood in for the turn's own judge call (and its pick): no extras.
    for kind in ("m4_domain", "bank_probe_pick", "dynamic_followup"):
        assert spec["calls"].count(kind) == base["calls"].count(kind)


def test_a_speculative_judge_on_other_text_is_not_used(tmp_path):
    base = _interview(tmp_path / "base")
    wrong = _interview(tmp_path / "wrong", BUDDY_LLM_SPECULATIVE_JUDGE="true", TEST_SPEC_WRONG="1")
    assert wrong["said"] == base["said"]
    assert wrong["spec"]["hit"] == 0 and wrong["spec"]["miss"] == 3
    assert wrong["calls"].count("m4_domain") == base["calls"].count("m4_domain") + 3  # wasted, never used


def test_a_recruiters_own_follow_up_is_unchanged_by_the_early_pick(tmp_path):
    own = "What did you drop last time, and why?"
    result = _interview(tmp_path, TEST_OWN_PROBE=own, BUDDY_LLM_SPECULATIVE_PROBE_PICK="true")
    assert own in result["said"][2] and "dynamic_followup" not in result["calls"]


def test_a_recruiters_follow_up_is_asked_word_for_word(tmp_path):
    own = "What did you drop last time, and why?"
    result = _interview(tmp_path, TEST_OWN_PROBE=own)
    assert own in result["said"][2] and "dynamic_followup" not in result["calls"]
    assert result["saved"] == 2  # only the other question was prepared


def test_a_good_answer_is_tested_once_with_the_what_if(tmp_path):
    result = _interview(tmp_path, TEST_GOOD="1")
    assert "head office refused" in result["said"][2]
    assert "Two warehouses" in result["said"][3]  # a weak answer to it gets no further follow-up
    assert not {"dynamic_followup", "bank_probe_pick"} & set(result["calls"]) and not result["leak"]
    off = _interview(tmp_path / "off", TEST_GOOD="1", BUDDY_STRONG_FOLLOWUPS="false")
    assert "Two warehouses" in off["said"][2] and "bank_what_if" not in off["calls"]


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
    from buddy.services.buddy.brain import plan_cache, plan_generator, question_review

    monkeypatch.setattr(plan_cache, "model_identity", lambda: ["test-model"])
    question_review._jobs.clear()
    calls = []

    class Model:
        def call(self, args):
            calls.append(args.callType)
            if args.callType == "m1_domain_compact":
                body = {"questions": [{"competency": f"Skill {i}", "question": f"A metric moved {i} points overnight. What would you do first?"}
                                      for i in range(6)]}
            elif args.callType == "bank_what_if":
                body = {"items": [CHECKED]} if "Follow-up:" in args.user else {"items": [{"question": WHAT_IF}]}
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
    assert {q["whatIf"] for q in out["questions"]} == {WHAT_IF}
    n = len(calls)
    question_review._jobs.clear()  # another server, or a restart: read back, nothing rewritten
    assert question_review.review(*args, start=True)["status"] == "ready" and len(calls) == n
    # a role's own list: its edited points win, and only the missing ones are written
    own = {**cfg, "question_bank": [{"question": "A new case?", "points": [{"point": "Mine", "probe": ""}], "whatIf": ""}]}
    assert question_review.review(own, None, start=True) == {"status": "ready", "questions": [
        {"question": "A new case?", "competency": "", "points": [{"point": "Mine", "probe": ""}], "whatIf": ""}]}
    assert len(calls) == n


def test_review_says_when_it_cannot_help_or_failed(improved, monkeypatch):
    from buddy.services.buddy.brain import plan_cache, plan_generator, question_review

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
