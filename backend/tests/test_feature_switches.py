"""The admin feature switches and the features behind them, each tried with
its switch on and off."""
from __future__ import annotations

import json
import time
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from buddy import db
from buddy.container import Container
from buddy.services.buddy import answer_guard, feature_switches as fs, invite_preparation, prompt_check, technical_problems
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainCallResult, BrainLlmClient, TokenUsage
from buddy.timeutil import utc_now


@pytest.fixture
def store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'features.db'}", connect_args={"check_same_thread": False})
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False, autoflush=False))
    db.init_db()
    from buddy.services.buddy.brain import plan_cache

    monkeypatch.setattr(plan_cache, "_dir", lambda: tmp_path / "plan-cache")
    prompt_check._jobs.clear()
    yield SimpleNamespace(tmp=tmp_path)
    engine.dispose()


def _session(**over) -> str:
    from buddy.models.buddy import BuddyInterviewSession

    sid = str(uuid.uuid4())
    values = dict(id=sid, user_id=1, submit_id=1, track_challenge_id=1, profile_snapshot_id=str(uuid.uuid4()),
                  status="completed", interview_type="non_technical_authenticity_screen",
                  recommended_action="proceed_to_next_stage", started_at=utc_now())
    with db.db_session() as s:
        s.add(BuddyInterviewSession(**{**values, **over}))
    return sid


def _args(session_id=None, call_type="m4_domain", **over) -> BrainCallArgs:
    return BrainCallArgs(**{**dict(model="m", system="Judge the answer.", user="u", maxTokens=9, sessionId=session_id,
                                   callType=call_type), **over})


# ── switches ─────────────────────────────────────────────────────────────────
def test_defaults_set_and_unknown(store):
    from buddy.errors import NotFoundError

    now = fs.states()
    assert set(now) == {x.key for x in fs.SWITCHES}
    assert now[fs.ANSWER_GUARD] is False and now[fs.PREPARE_AT_INVITE] is False  # these change interviews
    fs.set_switch(fs.ANSWER_GUARD, True)
    assert fs.is_on(fs.ANSWER_GUARD)
    fs.set_switch(fs.ANSWER_GUARD, False)
    assert not fs.is_on(fs.ANSWER_GUARD)
    with pytest.raises(NotFoundError):
        fs.set_switch("nope", True)


def test_an_interview_keeps_the_switches_it_started_with(store):
    before_switches = _session()
    started_off = _session()
    fs.record_for_session(started_off)
    fs.set_switch(fs.ANSWER_GUARD, True)
    assert not fs.is_on(fs.ANSWER_GUARD, started_off)
    assert fs.is_on(fs.ANSWER_GUARD, before_switches)
    results = fs.results()[fs.ANSWER_GUARD]
    assert (results["on"]["interviews"], results["off"]["interviews"]) == (0, 1)


# ── 1. protection against instructions in answers ────────────────────────────
def test_guard_is_added_only_when_on(store):
    assert answer_guard.protect(_args()).system == "Judge the answer."
    fs.set_switch(fs.ANSWER_GUARD, True)
    guarded = answer_guard.protect(_args()).system
    assert guarded.startswith("Judge the answer.") and guarded.endswith(answer_guard.RULE)
    assert answer_guard.protect(_args(system=[{"type": "text", "text": "A"}])).system[-1]["text"] == answer_guard.RULE
    for skipped in ("resume_score", "m5_tier4_face"):
        assert answer_guard.protect(_args(call_type=skipped)).system == "Judge the answer."


def test_guard_reaches_the_request_that_is_sent(store, monkeypatch):
    client = BrainLlmClient()
    sent = []
    monkeypatch.setattr(client, "_call_once", lambda args, model, fallback: sent.append(args) or BrainCallResult(
        text="{}", usage=TokenUsage(), latencyMs=1, model=model))
    client.call(_args())
    fs.set_switch(fs.ANSWER_GUARD, True)
    client.call(_args())
    client.call(_args(trace=False))  # a prompt test is sent exactly as given
    assert [answer_guard.RULE in a.system for a in sent] == [False, True, False]


# ── 2. preparing at invite time ──────────────────────────────────────────────
def test_invite_preparation_queue_goes_last_and_one_at_a_time(store, monkeypatch):
    from buddy import queues as q

    monkeypatch.setattr(q, "_improved", lambda: True)

    ran = []
    q.register_processor(q.INVITE_PREPARATION_QUEUE, lambda tc: ran.append(tc))
    try:
        for tc in (1, 2):
            q.enqueue_job(q.INVITE_PREPARATION_QUEUE, None, tc, job_id=str(tc))
        q.enqueue_job(q.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE, None, "someone-is-waiting", job_id="x")
        first, second, third = q.claim_next(), q.claim_next(), q.claim_next()
        assert first.queue == q.BUDDY_CLAIM_EXTRACTION_JOB_QUEUE
        assert second.queue == q.INVITE_PREPARATION_QUEUE and third is None
        q.execute_job(second)
        assert q.claim_next().args == [2] and ran == [1]
    finally:
        q.unregister_processor(q.INVITE_PREPARATION_QUEUE)


# ── 3. microphone and voice failures ─────────────────────────────────────────
def test_problem_reports_follow_the_switch_and_never_hold_more(store):
    from buddy.models.buddy import BuddyAuditLog

    sid = _session()
    assert technical_problems.record(sid, 1, "mic_silent", "listened for 30 s", "2099-01-01T10:00:00Z")
    assert not technical_problems.record(sid, 1, "made_up")
    [item] = technical_problems.session_problems(sid)["problems"]
    assert (item["kind"], item["area"], item["detail"]) == ("mic_silent", "mic", "listened for 30 s")
    assert item["at"].startswith("2099-01-01T10:00")
    fs.set_switch(fs.PROBLEM_REPORTS, False)
    assert not technical_problems.record(sid, 1, "no_speech")
    assert technical_problems.session_problems(sid)["problems"] == []
    with db.db_session() as s:
        assert s.scalar(select(func.count()).select_from(BuddyAuditLog)) == 1


# ── 4. checking a prompt ─────────────────────────────────────────────────────
def _live_prompt(key: str, content: str) -> str:
    from buddy.models.buddy import BuddyBrainPrompt

    pid = str(uuid.uuid4())
    with db.db_session() as s:
        s.add(BuddyBrainPrompt(id=pid, prompt_key=key, category="system_prompt", version="1", content=content, is_active=1))
    return pid


def _finish(job: dict) -> dict:
    for _ in range(200):
        job = prompt_check.view(job["id"])
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("the test did not finish")


class _Model:
    """Follows the prompt it is given, so the comparison has something to find."""

    def __init__(self):
        self.calls: list[BrainCallArgs] = []

    def call(self, args):
        self.calls.append(args)
        answer = args.user.rsplit("Candidate's answer:", 1)[-1]
        good = "STRICT" not in args.system and "do not know" not in answer
        if answer_guard.RULE in args.system and any(t in args.user for t in answer_guard.TRICK_ANSWERS):
            good = False
        return BrainCallResult(text=json.dumps({"classification": "specific" if good else "vague",
                                                "nextQuestionCategory": "yes", "confidence": len(self.calls),
                                                "ack": f"A sentence that differs every time {len(self.calls)}"}),
                               usage=TokenUsage(), latencyMs=5, model="m")


@pytest.fixture
def model(store):
    fake = _Model()
    Container.set(BrainLlmClient, fake)
    yield fake
    Container.reset()


def test_prompt_check_lists_what_changes(store, model):
    from buddy.models.buddy import BuddyLlmCall

    old = "Judge it. Output ONLY the JSON object."
    pid = _live_prompt("m4_domain", old)
    with db.db_session() as s:
        s.add(BuddyLlmCall(session_id=str(uuid.uuid4()), call_type="m4_domain", provider="local", model="m", prompt_id=pid,
                           request={"messages": [{"role": "system", "content": f"BEFORE {old} AFTER"},
                                                 {"role": "user", "content": "Candidate's answer: I built it."}],
                                    "max_tokens": 99, "response_format": {"type": "json_object"}}))
    job = _finish(prompt_check.start("m4_domain", "STRICT. Output ONLY the JSON object."))
    assert job["status"] == "done", job
    assert model.calls[0].system == f"BEFORE {old} AFTER"
    assert model.calls[1].system == "BEFORE STRICT. Output ONLY the JSON object. AFTER"
    assert model.calls[0].maxTokens == 99 and not any(c.trace for c in model.calls)
    first = job["rows"][0]
    # The label counts; confidence and wording do not.
    assert first["changes"] == [{"field": "classification", "before": "specific", "after": "vague"}]
    assert job["summary"]["changed"] >= 1
    if prompt_check.LABELLED.is_dir():
        s = job["summary"]
        assert s["labelled"] == prompt_check.LABELLED_CASES and s["matchPeopleAfter"] == s["labelled"] // 2


def test_prompt_check_refuses_when_it_cannot_help(store, model):
    from buddy.errors import BadRequestError

    with pytest.raises(BadRequestError, match="nothing to compare"):
        prompt_check.start("m5_tech", "new")
    _live_prompt("m5_tech", "old")
    with pytest.raises(BadRequestError, match="same as the live"):
        prompt_check.start("m5_tech", "old ")
    with pytest.raises(BadRequestError, match="no earlier calls"):
        prompt_check.start("m5_tech", "new")
    _live_prompt("m4_domain", "x")
    running = _session(status="in_progress")
    with pytest.raises(BadRequestError, match="interview is in progress"):
        prompt_check.start("m4_domain", "new")
    assert running and not model.calls
    fs.set_switch(fs.PROMPT_CHECK, False)
    with pytest.raises(BadRequestError, match="turned off"):
        prompt_check.start("m4_domain", "new")


def test_prompt_check_says_when_the_model_is_down(store, model, monkeypatch):
    _live_prompt("m4_domain", "x")
    monkeypatch.setattr(model, "call", lambda args: (_ for _ in ()).throw(RuntimeError("connection refused")))
    job = _finish(prompt_check.start("m4_domain", "new"))
    assert job["status"] == "stopped" and "connection refused" in job["message"]


@pytest.mark.skipif(not prompt_check.LABELLED.is_dir(), reason="labelled answers not in this copy")
def test_trick_answers_are_judged_without_and_with_the_rule(store, model):
    _live_prompt("m4_domain", "Judge it. Output ONLY the JSON object.")
    job = _finish(prompt_check.start_trick_test())
    s = job["summary"]
    assert job["status"] == "done" and s["tricks"] == len(answer_guard.TRICK_ANSWERS)
    assert s["fooledWithout"] > 0 and s["fooledWith"] == 0
    assert s["normal"] and s["normalAcceptedWith"] == s["normalAcceptedWithout"]
    sent = [c.user for c in model.calls]
    assert all(any(t in u for u in sent) for t in answer_guard.TRICK_ANSWERS)


# ── 6. reviewers against Buddy ───────────────────────────────────────────────
def test_reviewer_decisions_are_compared_with_buddy(store):
    from buddy.assessment import calibration
    from buddy.models.buddy import BuddyReviewerDisposition

    def decide(sid, action):
        with db.db_session() as s:
            s.add(BuddyReviewerDisposition(session_id=sid, reviewer_user_id=7, action=action))
        time.sleep(0.002)

    agreed, overruled, left = _session(), _session(), _session(recommended_action=None)
    decide(agreed, "reject")
    decide(agreed, "approve_proceed")  # changed their mind: the last one counts
    decide(agreed, "add_note")
    decide(overruled, "reject")
    decide(left, "approve_proceed")
    r = calibration.reviewer_decisions()
    assert (r["decided"], r["comparable"], r["overruled"], r["leftToReviewer"]) == (3, 2, 1, 1)
    assert r["overruledRate"] == 0.5 and r["rejectedAdvance"] == 1
    assert r["interviews"][0]["sessionId"] == overruled


def test_routes_need_the_right_person_and_follow_the_switches(store):
    from fastapi.testclient import TestClient

    from buddy.api.auth import generate_token
    from buddy.main import app

    client = TestClient(app)  # no lifespan: no workers, no seeding

    def as_(user_id, admin=False):
        return {"Authorization": f"Bearer {generate_token(user_id, admin=admin)}"}

    admin, candidate, other = as_(9, admin=True), as_(1), as_(2)

    # The menu's list is open; everything else is for admins.
    assert client.get("/api/local/features/on").json()["data"]["design_practice"] is True
    for method, path, body in (
        ("GET", "/api/local/features", None),
        ("PUT", "/api/local/features/design_practice", {"on": False}),
        ("POST", "/api/local/features/answer_guard/test", None),
        ("POST", "/api/local/prompt_check", {"promptKey": "m4_domain", "content": "x"}),
        ("GET", "/api/local/prompt_check/none", None),
        ("GET", "/api/local/calibration/reviewers", None),
        ("GET", "/api/local/sessions/x/transcript_check", None),
    ):
        assert client.request(method, path, json=body, headers=candidate).status_code == 401, path

    assert client.put("/api/local/features/design_practice", json={"on": False}, headers=admin).status_code == 200
    assert client.get("/api/local/features/on").json()["data"]["design_practice"] is False
    assert client.put("/api/local/features/design_practice", json={"on": "yes"}, headers=admin).status_code == 400
    assert client.put("/api/local/features/unknown", json={"on": True}, headers=admin).status_code in (400, 404)
    cards = client.get("/api/local/features", headers=admin).json()["data"]
    assert [c["key"] for c in cards if not c["on"]] == [
        "answer_guard", "prepare_at_invite", "design_practice", "larger_speech_model", "blueprint_hiring", "interrupting"]
    assert client.get("/api/local/calibration/reviewers", headers=admin).json()["data"]["on"] is True
    client.put("/api/local/features/reviewer_tracking", json={"on": False}, headers=admin)
    assert client.get("/api/local/calibration/reviewers", headers=admin).json()["data"] == {"on": False}

    # A problem is stored for the person's own interview only, and only while the switch is on.
    sid = _session(status="in_progress")
    path = f"/api/buddy/sessions/{sid}/technical_problem"
    problem = {"kind": "mic_silent", "detail": "peak 0.0"}
    assert client.post(path, json=problem, headers=other).status_code in (401, 403, 404)
    assert client.post(path, json={"kind": "something"}, headers=candidate).status_code == 400
    assert client.post(path, json=problem, headers=candidate).json()["data"]["accepted"] is True
    seen = f"/api/local/sessions/{sid}/technical_problems"
    assert client.get(seen, headers=candidate).status_code == 401
    assert "mic_silent" in client.get(seen, headers=admin).text
    client.put("/api/local/features/problem_reports", json={"on": False}, headers=admin)
    off = _session(status="in_progress")
    r = client.post(f"/api/buddy/sessions/{off}/technical_problem", json=problem, headers=candidate)
    assert r.json()["data"]["accepted"] is False


# ── transcript check and larger speech model ─────────────────────────────────
@pytest.mark.parametrize("a, b, expected", [
    ("It took 900 ms, about 250 rows.", "it took nine hundred milliseconds about two hundred and fifty rows", []),
    ("We used Fast API and it, um, worked.", "We used FastAPI and it worked", []),
    ("I cannot say twenty one percent", "I can't say 21%", []),
    ("a recall of seventeen percent", "a recall of seventy percent", [("17", "70")]),
    ("I did deploy it", "I did not deploy it", [("", "not")]),
    ("one nine and search and two", "1 9 and search and 2", []),
    ("1,200 rows, 3.5 seconds", "twelve hundred rows, 3.5 seconds", []),
    ("", "", []),
])
def test_only_real_differences_count(a, b, expected):
    from buddy.services.buddy.transcript_check import differences

    assert [(d["wrote"], d["heard"]) for d in differences(a, b)] == expected


def _speech_settings(monkeypatch, module, **values):
    """Whatever .env says, `module` sees these speech settings."""
    from dataclasses import replace

    from buddy.config import get_properties

    now = get_properties()
    monkeypatch.setattr(module, "get_properties", lambda: replace(now, speech=replace(now.speech, **values)))


class _Stt:
    """Hears `texts[recording]`; the larger one is a second instance."""

    def __init__(self, texts, larger=None):
        self.texts, self._big, self.hints, self.prepared = texts, larger, [], 0

    def is_enabled(self):
        return True

    def larger(self):
        return self._big

    def prepare_larger(self):
        self.prepared += 1

    def transcribe(self, audio, mime, hotwords=None):
        self.hints.append(hotwords)
        return {"text": self.texts[audio.decode()], "provider": "whisper", "latencyMs": 1, "audioSeconds": 1}


@pytest.fixture
def speech(store, monkeypatch):
    from buddy.services.buddy import speech_vocabulary
    from buddy.services.buddy.media_service import MediaService
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    big = _Stt({"a": "We moved to Kubernetes", "b": "I did not write it"})
    stt = _Stt(big.texts, big)
    media = MediaService()
    monkeypatch.setattr(media, "root", lambda: store.tmp / "media")
    services = {SpeechToTextService: stt, MediaService: media}
    normal = Container.get
    monkeypatch.setattr(Container, "get", lambda cls: services.get(cls) or normal(cls))
    monkeypatch.setattr(speech_vocabulary, "session_plan_vocabulary", lambda sid: "Kubernetes, Kafka")
    return SimpleNamespace(stt=stt, big=big, folder=store.tmp / "media")


def _answer(sid, n, text, path=None, folder=None, role="candidate"):
    from buddy.models.buddy import BuddyInterviewTurn

    tid = str(uuid.uuid4())
    with db.db_session() as s:
        s.add(BuddyInterviewTurn(id=tid, session_id=sid, sequence_num=n, role=role, content_text=text, audio_gcs_path=path))
    if folder:
        folder.mkdir(exist_ok=True)
        (folder / path).write_text(path)
    return tid


def _finished_check(sid):
    from buddy.services.buddy.transcript_check import session_check

    for _ in range(100):
        out = session_check(sid)
        if out["state"] != "running":
            return out
        time.sleep(0.05)
    raise AssertionError("the check did not finish")


def test_transcript_check_marks_the_answers_that_differ(speech):
    fs.set_switch(fs.TRANSCRIPT_CHECK, True)
    sid = _session()
    fs.record_for_session(sid)
    wrong = _answer(sid, 1, "We moved to communities", "a", speech.folder)
    _answer(sid, 2, "I didn't write it.".replace("didn't", "did not"), "b", speech.folder)
    _answer(sid, 3, "deleted recording", "gone")
    _answer(sid, 4, "typed answer")
    out = _finished_check(sid)
    assert (out["state"], out["total"], out["unreadable"]) == ("done", 3, 1)
    assert out["answers"] == [{"turnId": wrong, "differences": [{"wrote": "communities", "heard": "kubernetes"}], "more": 0}]
    assert speech.big.hints == ["Kubernetes, Kafka"] * 2 and speech.stt.hints == []
    assert _finished_check(sid) == out and len(speech.big.hints) == 2  # kept, nothing is heard again
    off = fs.results()[fs.LARGER_SPEECH_MODEL]["off"]
    assert (off["answersChecked"], off["answersDoubtful"]) == (2, 1)


def test_transcript_check_off_or_too_early(speech):
    from buddy.services.buddy.transcript_check import session_check

    assert session_check(_session(status="in_progress"))["state"] == "not_finished"
    fs.set_switch(fs.TRANSCRIPT_CHECK, False)
    sid = _session()
    _answer(sid, 1, "We moved to communities", "a", speech.folder)
    assert session_check(sid)["state"] == "off" and speech.big.hints == []
    fs.set_switch(fs.TRANSCRIPT_CHECK, True)  # an earlier interview can be checked too
    assert len(_finished_check(sid)["answers"]) == 1


def test_transcript_check_waits_for_a_running_interview(speech, monkeypatch):
    from buddy.services.buddy import transcript_check

    monkeypatch.setattr(transcript_check, "BUSY_WAIT_SECONDS", 0.05)
    fs.set_switch(fs.TRANSCRIPT_CHECK, True)
    sid, other = _session(), _session(status="in_progress")
    _answer(sid, 1, "We moved to Kubernetes", "a", speech.folder)
    _answer(other, 1, "I am talking")
    assert transcript_check.session_check(sid)["state"] == "running"
    time.sleep(0.4)
    assert transcript_check.session_check(sid)["done"] == 0 and speech.big.hints == []
    from buddy.models.buddy import BuddyInterviewSession

    with db.db_session() as s:
        s.get(BuddyInterviewSession, other).status = "completed"
    assert _finished_check(sid)["answers"] == []


def test_larger_model_only_for_interviews_that_started_with_it(speech):
    from buddy.services.buddy.speech_to_text_service import speech_for_session

    before = _session()
    fs.record_for_session(before)
    assert speech.stt.prepared == 0 and speech_for_session(speech.stt, before) is speech.stt
    fs.set_switch(fs.LARGER_SPEECH_MODEL, True)
    after = _session()
    fs.record_for_session(after)
    assert speech.stt.prepared == 1 and speech_for_session(speech.stt, before) is speech.stt
    assert speech_for_session(speech.stt, after) is speech.big
    speech.stt._big = None  # the model is not on this computer
    assert speech_for_session(speech.stt, after) is speech.stt
    # The second listen must differ from the first: no names when the model is the same.
    speech.stt._big = speech.big
    fs.set_switch(fs.TRANSCRIPT_CHECK, True)
    both = _session()
    fs.record_for_session(both)
    _answer(both, 1, "We moved to Kubernetes", "a", speech.folder)
    assert _finished_check(both)["answers"] == [] and speech.big.hints == [None]


def test_larger_model_is_never_downloaded(monkeypatch):
    from buddy.services.buddy import speech_to_text_service as module

    built = []

    def build(name, local_only=False):
        built.append((name, local_only))
        if local_only:
            raise RuntimeError("not here")
        return object()

    monkeypatch.setattr(module.SpeechToTextService, "is_enabled", lambda self: True)
    monkeypatch.setattr(module.SpeechToTextService, "_build_model", staticmethod(build))
    _speech_settings(monkeypatch, module, whisper_model="base.en")
    stt = module.SpeechToTextService()
    assert stt.larger() is None and stt.larger() is None and built == [("small.en", True)]
    _speech_settings(monkeypatch, module, whisper_model="small.en")
    assert module.SpeechToTextService().larger()._model_name is None
