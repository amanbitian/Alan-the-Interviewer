"""The prepared-follow-up pick started beside the live judge
(BUDDY_LLM_SPECULATIVE_PROBE_PICK). The interview-level check that what Buddy says is
unchanged is in test_bank_probes.py; these cover when it starts and what it returns."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from buddy.services.buddy.brain import brain_orchestrator as bo

STAGE = {"stageId": "bank1", "primaryQuestion": "How would you size the refunds?"}
POINTS = [{"point": "Net of refunds", "probe": "What about returns?"}]


@pytest.fixture
def orch(monkeypatch):
    """An orchestrator with every outside call stubbed; `calls` records the pick."""
    calls: list[dict] = []

    def fake_pick(brain, **kw):
        calls.append(kw)
        return "What about returns?"

    monkeypatch.setattr(bo, "pick_probe", fake_pick)
    monkeypatch.setattr(bo, "_improved_fidelity", lambda: True)
    monkeypatch.setattr(bo, "_primary", lambda stage: stage["primaryQuestion"])
    monkeypatch.setattr(bo.Container, "get", staticmethod(lambda cls: object()))
    flags = SimpleNamespace(llm=SimpleNamespace(speculative_probe_pick=True))
    monkeypatch.setattr(bo, "get_properties", lambda: flags)
    o = bo.BrainOrchestrator(evaluator=object(), dynamic_followup=object())
    monkeypatch.setattr(o, "_recruiter_points", lambda track, question: POINTS)
    monkeypatch.setattr(o, "_session_history", lambda sid: {"questions": ["Tell me about yourself."]})
    o.calls, o.flags = calls, flags
    return o


def start(o, stage=STAGE, stage_id="bank1", answer="Revenue after refunds."):
    return o._start_probe_pick("s1", {"sessionMeta": {"domain": "retail"}}, stage, stage_id, answer, 7)


def test_the_pick_runs_in_the_background_and_returns_points_and_probe(orch):
    future = start(orch)
    assert future is not None
    assert orch._probe_pick_result(future) == (POINTS, "What about returns?")
    call = orch.calls[0]
    assert call["question"] == STAGE["primaryQuestion"] and call["answer"] == "Revenue after refunds."
    assert call["domain"] == "retail" and call["edited"] == POINTS and call["session_id"] == "s1"
    assert call["asked"] == ["Tell me about yourself."]  # the questions already asked this session


def test_starting_it_does_not_wait_for_the_model(orch, monkeypatch):
    release = threading.Event()
    started = threading.Event()

    def slow_pick(brain, **kw):
        started.set()
        release.wait(5)
        return "p"

    monkeypatch.setattr(bo, "pick_probe", slow_pick)
    t0 = time.monotonic()
    future = start(orch)
    assert time.monotonic() - t0 < 0.5  # returned at once: the judge can start
    assert started.wait(2) and not future.done()  # ...while the pick is already under way
    release.set()
    assert orch._probe_pick_result(future) == (POINTS, "p")


@pytest.mark.parametrize("stage_id", ["opening", "stage2", None, ""])
def test_only_recruiter_bank_stages_are_picked_for(orch, stage_id):
    assert start(orch, stage_id=stage_id) is None
    assert orch.calls == []


def test_switched_off_nothing_is_started(orch):
    orch.flags.llm.speculative_probe_pick = False
    assert start(orch) is None
    assert orch.calls == []


def test_it_needs_improved_mode_and_an_answer(orch, monkeypatch):
    assert start(orch, answer="") is None
    monkeypatch.setattr(bo, "_improved_fidelity", lambda: False)
    assert start(orch) is None


def test_a_failed_pick_is_not_an_error_the_caller_picks_the_usual_way(orch, monkeypatch):
    def broken(brain, **kw):
        raise RuntimeError("model down")

    monkeypatch.setattr(bo, "pick_probe", broken)
    assert orch._probe_pick_result(start(orch)) is None
    assert orch._probe_pick_result(None) is None


def test_a_pick_that_finds_nothing_is_a_result_not_a_failure(orch, monkeypatch):
    monkeypatch.setattr(bo, "pick_probe", lambda brain, **kw: None)
    assert orch._probe_pick_result(start(orch)) == (POINTS, None)
