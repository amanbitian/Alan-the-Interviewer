"""One time budget per live LLM call (BUDDY_LLM_LIVE_DEADLINE): the wait for a
free slot, every attempt and the back-off between attempts share the call
type's timeout, so a busy or failing model can no longer hold a candidate's
turn for several timeouts in a row.

HTTP is faked (`client._http`); nothing talks to a real server."""
from __future__ import annotations

import threading
import time

import pytest

from buddy.services.buddy.brain import brain_llm_client as blc
from buddy.services.buddy.brain.brain_errors import BrainUnavailableError
from tests.test_llm_brain_client import FakeHttp, _Resp, call, chat_posts, make_client

LIVE = "m4_evaluator_fast"
BUDGET_MS = 600


@pytest.fixture(autouse=True)
def short_budget(monkeypatch):
    monkeypatch.setitem(blc.CALL_TIMEOUTS_MS, LIVE, BUDGET_MS)


def _client(monkeypatch, http, **llm):
    llm.setdefault("timeout_multiplier", 1.0)
    llm.setdefault("fallback_enabled", False)
    return make_client(monkeypatch, http=http, **llm)


def _start(fn):
    out: dict = {}

    def target():
        try:
            out["result"] = fn()
        except Exception as err:  # noqa: BLE001
            out["error"] = err

    t = threading.Thread(target=target, daemon=True)
    t.start()
    return t, out


class TestWaitForASlot:
    def test_a_live_call_gives_up_after_its_budget(self, monkeypatch):
        release = threading.Event()

        def on_post(url, body):
            release.wait(5)
            return None

        client = _client(monkeypatch, FakeHttp(on_post=on_post), max_concurrent=1)
        first, _ = _start(lambda: call(client, LIVE))
        time.sleep(0.1)
        started = time.monotonic()
        with pytest.raises(BrainUnavailableError):
            call(client, LIVE)
        waited = time.monotonic() - started
        release.set()
        first.join(3)
        # About the budget, not the several seconds the first call stays busy.
        assert BUDGET_MS / 1000 * 0.5 <= waited < BUDGET_MS / 1000 + 0.6
        assert len(chat_posts(client._http)) == 1  # the waiter never reached the model

    def test_a_slot_that_frees_up_in_time_is_used(self, monkeypatch):
        release = threading.Event()

        def on_post(url, body):
            release.wait(5)
            return None

        client = _client(monkeypatch, FakeHttp(on_post=on_post), max_concurrent=1)
        first, _ = _start(lambda: call(client, LIVE))
        time.sleep(0.1)
        second, out = _start(lambda: call(client, LIVE))
        time.sleep(0.1)
        release.set()
        first.join(3)
        second.join(3)
        assert "error" not in out
        assert len(chat_posts(client._http)) == 2

    def test_switched_off_the_wait_has_no_limit(self, monkeypatch):
        release = threading.Event()

        def on_post(url, body):
            release.wait(5)
            return None

        client = _client(monkeypatch, FakeHttp(on_post=on_post), max_concurrent=1, live_deadline=False)
        first, _ = _start(lambda: call(client, LIVE))
        time.sleep(0.1)
        second, out = _start(lambda: call(client, LIVE))
        time.sleep(BUDGET_MS / 1000 + 0.3)  # well past the budget
        assert second.is_alive()  # still waiting
        release.set()
        first.join(3)
        second.join(3)
        assert "error" not in out

    def test_background_calls_are_not_given_a_budget(self, monkeypatch):
        # The scoring and planning calls wait as long as they always did.
        client = _client(monkeypatch, FakeHttp(), max_concurrent=1)
        assert call(client, "m5_scorer").text


class TestRetriesShareTheBudget:
    @staticmethod
    def _slow_failure(http_calls):
        def on_post(url, body):
            if url.endswith("/api/chat"):
                http_calls.append(time.monotonic())
                time.sleep(0.5)
                return _Resp(500, {}, "model crashed")
            return None

        return on_post

    def test_no_retry_when_the_budget_is_spent(self, monkeypatch):
        sent: list[float] = []
        client = _client(monkeypatch, FakeHttp(on_post=self._slow_failure(sent)))
        started = time.monotonic()
        with pytest.raises(BrainUnavailableError):
            call(client, LIVE)
        assert len(sent) == 1
        assert time.monotonic() - started < 2.0

    def test_switched_off_the_failed_call_is_tried_again(self, monkeypatch):
        sent: list[float] = []
        client = _client(monkeypatch, FakeHttp(on_post=self._slow_failure(sent)), live_deadline=False)
        with pytest.raises(BrainUnavailableError):
            call(client, LIVE)
        assert len(sent) == 2  # the old behaviour: a second full attempt

    def test_a_quick_failure_is_still_retried_inside_the_budget(self, monkeypatch):
        monkeypatch.setitem(blc.CALL_TIMEOUTS_MS, LIVE, 30_000)
        attempts: list[int] = []

        def on_post(url, body):
            if url.endswith("/api/chat"):
                attempts.append(1)
                if len(attempts) == 1:
                    return _Resp(503, {}, "loading")
            return None

        client = _client(monkeypatch, FakeHttp(on_post=on_post))
        assert call(client, LIVE).text
        assert len(attempts) == 2

    def test_a_late_attempt_gets_only_what_is_left(self, monkeypatch):
        # The budget is spent mostly waiting for a slot: the attempt is not given
        # a fresh full timeout, but never less than the minimum either.
        monkeypatch.setitem(blc.CALL_TIMEOUTS_MS, LIVE, 10_000)
        seen: list[int] = []
        client = _client(monkeypatch, FakeHttp())

        def spy(request, timeout_ms, call_type="", root=None):
            seen.append(timeout_ms)
            return blc._ProviderResult(text="x", usage=blc.TokenUsage())

        monkeypatch.setattr(client, "_invoke_local", spy)
        client._call_with_retry({}, "local", 10_000, 0, LIVE, deadline=time.monotonic() - 1)  # already past
        client._call_with_retry({}, "local", 10_000, 0, LIVE, deadline=time.monotonic() + 5)
        client._call_with_retry({}, "local", 10_000, 0, LIVE, deadline=None)
        assert seen[0] == blc.MIN_ATTEMPT_MS
        assert 4_000 <= seen[1] <= 5_000
        assert seen[2] == 10_000


REVIEW = "m4_correctness_review"


class TestTheSecondOpinionInsideATurn:
    """The correctness review is a background-model call made while the candidate
    waits: it must not sit out the live-priority window, and it gives up after
    its own short budget (BUDDY_LLM_CORRECTNESS_REVIEW_BUDGET_S)."""

    def test_it_does_not_wait_out_the_live_priority_window(self, monkeypatch):
        client = _client(monkeypatch, FakeHttp(), live_priority_window_s=30, background_max_wait_s=900)
        call(client, LIVE)  # the judge's own call just ran
        started = time.monotonic()
        assert call(client, REVIEW).text
        assert time.monotonic() - started < 2.0

    def test_other_background_calls_still_yield_to_a_live_call(self, monkeypatch):
        client = _client(monkeypatch, FakeHttp(), live_priority_window_s=1, background_max_wait_s=900)
        call(client, LIVE)
        started = time.monotonic()
        call(client, "m5_answer_rescore")
        assert time.monotonic() - started >= 0.9

    def test_it_gives_up_when_the_background_slot_stays_taken(self, monkeypatch):
        release = threading.Event()

        def on_post(url, body):
            release.wait(5)
            return None

        client = _client(monkeypatch, FakeHttp(on_post=on_post), max_concurrent=1, correctness_review_budget_s=1)
        first, _ = _start(lambda: call(client, "m5_answer_rescore"))
        time.sleep(0.1)
        started = time.monotonic()
        with pytest.raises(BrainUnavailableError):
            call(client, REVIEW)
        waited = time.monotonic() - started
        release.set()
        first.join(5)
        assert 0.8 <= waited < 2.5

    def test_it_does_not_fail_over_to_another_model(self, monkeypatch):
        calls: list[str] = []

        def once(args, model_id, fallback_of):
            calls.append(model_id)
            raise RuntimeError("down")

        client = _client(monkeypatch, FakeHttp(), correctness_review_budget_s=2, fallback_enabled=True)
        monkeypatch.setattr(client, "_call_once", once)
        monkeypatch.setattr(blc, "resolve_fallback_model", lambda model: "other-model")
        with pytest.raises(BrainUnavailableError):
            call(client, REVIEW)
        assert len(calls) == 1

    def test_switched_off_it_queues_like_any_background_call(self, monkeypatch):
        client = _client(monkeypatch, FakeHttp(), live_priority_window_s=1, background_max_wait_s=900,
                         correctness_review_budget_s=0)
        call(client, LIVE)
        started = time.monotonic()
        call(client, REVIEW)
        assert time.monotonic() - started >= 0.9

    def test_the_budget_caps_the_attempt(self, monkeypatch):
        seen: list[int] = []
        client = _client(monkeypatch, FakeHttp(), correctness_review_budget_s=5)

        def spy(request, timeout_ms, call_type="", root=None):
            seen.append(timeout_ms)
            return blc._ProviderResult(text="x", usage=blc.TokenUsage())

        monkeypatch.setattr(client, "_invoke_local", spy)
        call(client, REVIEW)
        assert seen and seen[0] <= 5_000

    def test_on_the_amd_lane_it_leaves_the_queue_when_the_budget_runs_out(self, monkeypatch):
        import dataclasses

        from buddy import config

        cfg = config.LlmConfig(**{
            "runtime": "amd_dual_gpu", "amd_gateway_url": "http://gpu:8090",
            "amd_fast_lane": "small", "amd_background_lane": "large",
            "num_ctx_fast": 8192, "num_ctx": 16384, "warm_up": False,
            "correctness_review_budget_s": 1, "fallback_enabled": False,
        })
        props = dataclasses.replace(config.get_properties(), llm=cfg)
        monkeypatch.setattr(blc, "get_properties", lambda: props)
        client = blc.BrainLlmClient()
        client._http = FakeHttp()
        client._amd_background_busy = True  # a long scoring call holds the lane
        started = time.monotonic()
        with pytest.raises(BrainUnavailableError):
            call(client, REVIEW)
        assert 0.8 <= time.monotonic() - started < 2.5
        assert client._amd_background_waiters == []


class TestACallsOwnBudget:
    """BrainCallArgs.budgetS: a total time budget tighter than the call type's."""

    def test_the_budget_ends_the_wait_for_a_slot_early(self, monkeypatch):
        monkeypatch.setitem(blc.CALL_TIMEOUTS_MS, LIVE, 30_000)
        release = threading.Event()

        def on_post(url, body):
            release.wait(5)
            return None

        client = _client(monkeypatch, FakeHttp(on_post=on_post), max_concurrent=1)
        first, _ = _start(lambda: call(client, LIVE))
        time.sleep(0.1)
        started = time.monotonic()
        with pytest.raises(BrainUnavailableError):
            call(client, LIVE, budgetS=0.7)
        waited = time.monotonic() - started
        release.set()
        first.join(5)
        assert 0.5 <= waited < 2.0

    def test_it_applies_even_with_the_live_deadline_switched_off(self, monkeypatch):
        release = threading.Event()

        def on_post(url, body):
            release.wait(5)
            return None

        client = _client(monkeypatch, FakeHttp(on_post=on_post), max_concurrent=1, live_deadline=False)
        first, _ = _start(lambda: call(client, LIVE))
        time.sleep(0.1)
        started = time.monotonic()
        with pytest.raises(BrainUnavailableError):
            call(client, LIVE, budgetS=0.7)
        release.set()
        first.join(5)
        assert time.monotonic() - started < 2.0

    def test_no_budget_leaves_the_call_unchanged(self, monkeypatch):
        client = _client(monkeypatch, FakeHttp())
        assert call(client, LIVE).text
