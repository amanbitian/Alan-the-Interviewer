"""ResponseEvaluator: roadmap B10 (repeat-misclassification guard + newest-reply
framing, improved mode only) and the M4 warm-up hook (C4) used by
BrainOrchestrator.start()."""
from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from buddy import config
from buddy.services.buddy.brain import brain_orchestrator as bo
from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator
from buddy.services.buddy.brain.response_evaluator import M4_NEWEST_REPLY_FRAMING, ResponseEvaluator
from tests.parity.ts_orchestrator.py_fakes import FakeBrain, FakePromptStore

QUESTION = "Walk me through how you cut the payment API latency."
LONG_ANSWER = (
    "I added a Redis cache in front of the pricing lookups and moved the fraud check "
    "off the hot path, which took p95 from 800 to 470 milliseconds"
)
REPEAT_JSON = json.dumps({
    "chosenShape": "skip", "ackReasoning": "Repeat request, no ack.", "ack": "",
    "nextQuestionCategory": "no", "responseIfNo": f"Sure - {QUESTION}", "isWait": False,
    "classification": "specific", "confidence": 0.5, "needsFollowup": False, "followupHint": None,
    "reasoning": "The candidate asked for the question to be repeated.",
})
ANSWER_JSON = json.dumps({
    "chosenShape": "connector", "ackReasoning": "Reflect the cache.", "ack": "Got it — Redis caching.",
    "nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
    "classification": "specific", "confidence": 0.9, "needsFollowup": False, "followupHint": None,
    "reasoning": "Baseline, final value and the candidate's own change are given.",
})


def _args(answer: str, **extra) -> dict:
    args = {
        "sessionId": "s1", "question": QUESTION, "answer": answer, "trackChallengeId": 7,
        "stageId": "employment0", "depthRemaining": 2, "consecutiveMetaCount": 0,
        "consecutiveProtectedTopicCount": 0, "nextPrimaryQuestion": "", "conversationTail": [],
    }
    args.update(extra)
    return args


def _evaluator(*canned: str) -> tuple[ResponseEvaluator, FakeBrain]:
    brain = FakeBrain()
    brain.queue["m4_evaluator_fast"] = list(canned)
    brain.queue["m4_domain"] = list(canned)
    return ResponseEvaluator(brain, FakePromptStore()), brain


@pytest.fixture
def warm_up_on(monkeypatch):
    monkeypatch.setenv("BUDDY_LLM_WARM_UP", "true")
    config.get_properties.cache_clear()
    yield
    monkeypatch.setenv("BUDDY_LLM_WARM_UP", "false")
    config.get_properties.cache_clear()


class TestB10Guard:
    def test_improved_reruns_at_temperature_zero_and_accepts(self, improved_mode):
        ev, brain = _evaluator(REPEAT_JSON, ANSWER_JSON)
        out = ev.evaluate_fast(_args(LONG_ANSWER))
        assert len(brain.calls) == 2
        assert brain.calls[0]["temperature"] is None
        assert brain.calls[1]["temperature"] == 0.0
        # With repeatable (greedy) decoding the same input gives the same output,
        # so the retry adds a note that the reply is an answer; the original
        # message is kept in full in front of it.
        assert brain.calls[1]["user"].startswith(brain.calls[0]["user"])
        if config.get_properties().llm.repeatable:
            assert "attempt to answer" in brain.calls[1]["user"]
        else:
            assert brain.calls[0]["user"] == brain.calls[1]["user"]
        assert out["evaluation"]["nextQuestionCategory"] == "yes"
        assert out["ack"]["rawAck"] == "Got it — Redis caching."
        # Both calls are charged to the turn.
        assert out["latencyMs"] == 84 and out["inputTokens"] == 22

    def test_improved_accepts_rerun_even_if_still_repeat(self, improved_mode):
        ev, brain = _evaluator(REPEAT_JSON, REPEAT_JSON)
        out = ev.evaluate_fast(_args(LONG_ANSWER))
        assert len(brain.calls) == 2
        assert out["evaluation"]["nextQuestionCategory"] == "no"

    @pytest.mark.parametrize(
        "answer",
        [
            "sorry I was thinking about the cache work, could you repeat the question one more time please",
            "Pardon me, there was a lot of noise on my side and I lost the end of what you were saying",
            "I didn’t catch the last part of that because my connection dropped for a moment just now",
            "can you repeat",  # short
            "Sorry, what was the question again? I was answering the earlier one in my head still",
        ],
    )
    def test_genuine_repeat_requests_are_not_rerun(self, improved_mode, answer):
        ev, brain = _evaluator(REPEAT_JSON)
        out = ev.evaluate_fast(_args(answer))
        assert len(brain.calls) == 1
        assert out["evaluation"]["nextQuestionCategory"] == "no"

    def test_pause_and_real_answers_are_not_rerun(self, improved_mode):
        pause = json.loads(REPEAT_JSON)
        pause.update(isWait=True, responseIfNo="Of course, take your time - just let me know when you're ready.",
                     reasoning="The candidate asked for a pause.")
        ev, brain = _evaluator(json.dumps(pause))
        ev.evaluate_fast(_args(LONG_ANSWER))
        ev2, brain2 = _evaluator(ANSWER_JSON)
        ev2.evaluate_fast(_args(LONG_ANSWER))
        assert len(brain.calls) == 1 and len(brain2.calls) == 1

    def test_production_mode_unchanged(self):
        assert config.get_properties().fidelity_mode == "production"
        ev, brain = _evaluator(REPEAT_JSON)
        out = ev.evaluate_fast(_args(LONG_ANSWER))
        assert len(brain.calls) == 1
        assert out["evaluation"]["nextQuestionCategory"] == "no"
        # The user message is the bare v13 JSON payload.
        assert json.loads(brain.calls[0]["user"])["currentAnswer"] == LONG_ANSWER
        assert M4_NEWEST_REPLY_FRAMING not in brain.calls[0]["user"]

    def test_domain_track_guard_applies_in_improved(self, improved_mode):
        ev, brain = _evaluator(REPEAT_JSON, ANSWER_JSON)
        ev.evaluate_fast(_args(LONG_ANSWER, domain={"domain": "Finance", "application": "AP"}))
        assert [c["callType"] for c in brain.calls] == ["m4_domain", "m4_domain"]
        # Labelled-lines domain input already ends with the answer: no framing line.
        assert M4_NEWEST_REPLY_FRAMING not in brain.calls[0]["user"]


class TestNewestReplyFraming:
    def test_improved_appends_framing_after_unchanged_payload(self, improved_mode):
        ev, brain = _evaluator(ANSWER_JSON)
        ev.evaluate_fast(_args(LONG_ANSWER))
        user = brain.calls[0]["user"]
        payload_text, tail = user.split("\n\n" + M4_NEWEST_REPLY_FRAMING + "\n")
        assert json.loads(payload_text) == json.loads(json.dumps(ev._general_payload(_args(LONG_ANSWER))))
        assert json.loads(tail) == LONG_ANSWER

    def test_empty_answer_gets_no_framing(self, improved_mode):
        ev, brain = _evaluator(ANSWER_JSON)
        ev.evaluate_fast(_args(""))
        assert M4_NEWEST_REPLY_FRAMING not in brain.calls[0]["user"]


class _WarmBrain(FakeBrain):
    def __init__(self) -> None:
        super().__init__()
        self.warm_ups: list[tuple] = []

    def warm_up(self, call_type, system, model=None):
        self.warm_ups.append((call_type, system, model))


class TestEvaluatorWarmUp:
    def test_disabled_does_nothing(self):
        brain, store = _WarmBrain(), FakePromptStore()
        ResponseEvaluator(brain, store).warm_up(7)
        assert brain.warm_ups == [] and store.loads == []

    def test_general_track_uses_m4_prompt_and_model(self, warm_up_on):
        brain, store = _WarmBrain(), FakePromptStore({"m4_evaluator_fast": "m4-model"})
        ResponseEvaluator(brain, store).warm_up(7)
        assert brain.warm_ups == [("m4_evaluator_fast", "SYSTEM PROMPT FOR m4_evaluator_fast", "m4-model")]
        assert store.loads == [{"key": "m4_evaluator_fast", "trackChallengeId": 7}]

    def test_domain_track(self, warm_up_on):
        brain = _WarmBrain()
        ResponseEvaluator(brain, FakePromptStore()).warm_up(7, domain=True)
        assert brain.warm_ups == [("m4_domain", "SYSTEM PROMPT FOR m4_domain", None)]

    def test_never_raises(self, warm_up_on):
        class BrokenStore:
            def get_system_prompt_with_model(self, key, tc):
                raise RuntimeError("no prompt")

        brain = _WarmBrain()
        ResponseEvaluator(brain, BrokenStore()).warm_up(7)
        assert brain.warm_ups == []

    def test_brain_without_warm_up_is_fine(self, warm_up_on):
        ResponseEvaluator(FakeBrain(), FakePromptStore()).warm_up(7)


class TestOrchestratorWarmUp:
    def _orch(self) -> tuple[BrainOrchestrator, list]:
        calls: list = []
        orch = BrainOrchestrator.__new__(BrainOrchestrator)
        orch.evaluator = SimpleNamespace(warm_up=lambda tc, domain: calls.append((tc, domain)))
        return orch, calls

    def test_disabled_skips_db_and_warm_up(self, monkeypatch):
        orch, calls = self._orch()
        monkeypatch.setattr(bo, "db_session", lambda: (_ for _ in ()).throw(AssertionError("no DB read")))
        orch._warm_up_m4("s1", False)
        assert calls == []

    def test_enabled_passes_track_challenge(self, monkeypatch, warm_up_on):
        orch, calls = self._orch()

        @contextmanager
        def fake_session():
            yield SimpleNamespace(execute=lambda stmt: SimpleNamespace(scalar_one_or_none=lambda: 42))

        monkeypatch.setattr(bo, "db_session", fake_session)
        orch._warm_up_m4("s1", True)
        assert calls == [(42, True)]

    def test_enabled_never_raises(self, monkeypatch, warm_up_on):
        orch, calls = self._orch()

        def broken():
            raise RuntimeError("db down")

        monkeypatch.setattr(bo, "db_session", broken)
        orch._warm_up_m4("s1", False)
        assert calls == []
