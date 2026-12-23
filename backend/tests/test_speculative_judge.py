"""The bookkeeping of the speculative judge (brain/speculative_judge.py): when a
run is worth starting, and that only a run made from exactly the same input is
ever handed back. No model, no database."""
from __future__ import annotations

import threading
import time

import pytest

from buddy.services.buddy.brain import speculative_judge as sj

FINISHED = "I would move the conversation to revenue after refunds and ask which products come back."


@pytest.fixture
def judges():
    return sj.SpeculativeJudges()


def _run(judges, key="K", text=FINISHED, result="R", pick=None, sid="s1"):
    run = judges.begin(sid, text)
    assert run is not None
    run.set_key(key)
    run.succeed(result, pick)
    return run


class TestWhenToStart:
    @pytest.mark.parametrize("text", [FINISHED, FINISHED.replace(".", "?"), f'He said "{FINISHED}"'])
    def test_a_finished_sentence_is_worth_judging(self, text):
        assert sj.looks_finished(text)

    @pytest.mark.parametrize("text", ["", "Yes.", "I would move the conversation to revenue after", "I think, and then,"])
    def test_a_short_or_unfinished_text_is_not(self, text):
        assert not sj.looks_finished(text)

    def test_the_same_text_is_not_started_twice(self, judges):
        assert judges.begin("s1", FINISHED) is not None
        assert judges.begin("s1", FINISHED) is None

    def test_a_longer_text_starts_another_run(self, judges):
        assert judges.begin("s1", FINISHED) is not None
        assert judges.begin("s1", FINISHED + " Then I would check the stock counts.") is not None

    def test_at_most_two_run_at_once(self, judges):
        assert judges.begin("s1", FINISHED) is not None
        assert judges.begin("s1", FINISHED + " One more thing here.") is not None
        assert judges.begin("s1", FINISHED + " Another thing here, too.") is None

    def test_a_turn_starts_at_most_a_few(self, judges):
        for i in range(sj.MAX_RUNS_PER_TURN):
            run = judges.begin("s1", f"{FINISHED} Part {i} is done.")
            assert run is not None
            run.succeed("R")
        assert judges.begin("s1", FINISHED + " Yet another part is done.") is None

    def test_sessions_do_not_share_limits(self, judges):
        assert judges.begin("s1", FINISHED) is not None
        assert judges.begin("s2", FINISHED) is not None


class TestWhatIsHandedBack:
    def test_the_same_input_gets_the_result(self, judges):
        _run(judges, key="A", result={"evaluation": {"x": 1}}, pick=(["p"], "probe"))
        run = judges.take("s1", "A", 1)
        assert run is not None and judges.result_of(run) == {"evaluation": {"x": 1}}
        assert run.pick == (["p"], "probe")
        assert judges.stats["hit"] == 1

    def test_another_input_gets_nothing(self, judges):
        _run(judges, key="A")
        assert judges.take("s1", "B", 1) is None
        assert judges.stats["miss"] == 1 and judges.stats["hit"] == 0

    def test_it_is_handed_back_once(self, judges):
        _run(judges, key="A")
        assert judges.take("s1", "A", 1) is not None
        assert judges.take("s1", "A", 1) is None

    def test_another_session_gets_nothing(self, judges):
        _run(judges, key="A", sid="s1")
        assert judges.take("s2", "A", 1) is None

    def test_an_earlier_run_still_matches_when_a_later_one_exists(self, judges):
        _run(judges, key="A", text=FINISHED, result="first")
        _run(judges, key="B", text=FINISHED + " And then more words follow here.", result="second")
        assert judges.result_of(judges.take("s1", "A", 1)) == "first"

    def test_the_result_is_a_copy(self, judges):
        run = _run(judges, key="A", result={"a": [1]})
        got = judges.result_of(run)
        got["a"].append(2)
        assert run.result == {"a": [1]}

    def test_a_failed_run_is_not_used(self, judges):
        run = judges.begin("s1", FINISHED)
        run.set_key("A")
        run.fail("boom")
        assert judges.take("s1", "A", 1) is None
        assert judges.stats["failed"] == 1

    def test_a_run_that_never_finishes_is_given_up_on(self, judges):
        run = judges.begin("s1", FINISHED)
        run.set_key("A")
        started = time.monotonic()
        assert judges.take("s1", "A", 0.2) is None
        assert time.monotonic() - started < 1.5

    def test_a_running_run_is_waited_for_and_used(self, judges):
        run = judges.begin("s1", FINISHED)
        run.set_key("A")
        threading.Timer(0.2, lambda: run.succeed("late")).start()
        got = judges.take("s1", "A", 2)
        assert got is not None and judges.result_of(got) == "late"

    def test_a_run_still_building_its_input_does_not_hold_a_mismatch_for_long(self, judges):
        judges.begin("s1", FINISHED)  # never sets its key
        started = time.monotonic()
        assert judges.take("s1", "A", 5) is None
        assert time.monotonic() - started < sj.KEY_WAIT_S + 1

    def test_old_runs_are_dropped(self, judges, monkeypatch):
        _run(judges, key="A")
        monkeypatch.setattr(sj, "ENTRY_TTL_S", 0.0)
        time.sleep(0.05)
        assert judges.begin("s2", FINISHED) is not None
        assert "s1" not in judges._runs


def test_the_key_is_stable_and_order_free():
    assert sj.key_of({"a": 1, "b": [1, 2]}) == sj.key_of({"b": [1, 2], "a": 1})
    assert sj.key_of({"a": 1}) != sj.key_of({"a": 2})
