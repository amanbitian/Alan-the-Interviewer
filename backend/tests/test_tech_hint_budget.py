"""A hint the policy tick gives on its own runs while the tick holds the session
lock a candidate's answer needs, so rewording it gets a short time budget; a hint
the candidate asked for does not."""
from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from buddy.tech import brain as tb

LADDER = ["Think about what you need to remember.", "A hash map can hold what you have seen."]


class _Db:
    def __init__(self):
        self.added = []

    def add(self, row):
        self.added.append(row)


@pytest.fixture
def brain(monkeypatch):
    seen: list[dict] = []

    def fake_call_json(**kw):
        seen.append(kw)
        return None  # the model said nothing in time: the ladder text is used

    @contextmanager
    def fake_session():
        yield _Db()

    monkeypatch.setattr(tb, "call_json", fake_call_json)
    monkeypatch.setattr(tb, "tech_config", lambda: SimpleNamespace(hint_llm=True))
    monkeypatch.setattr(tb, "db_session", fake_session)
    monkeypatch.setattr(tb, "_latest_code", lambda *a, **k: "")
    b = tb.TechBrain()
    b.seen = seen
    return b


def _give(b, trigger):
    ss = {"hints": []}
    plan = {"policy": {"allowHints": True}}
    text = b._give_hint("s1", plan, {"sectionId": "sec"}, ss, {"hintLadder": LADDER, "title": "T"}, trigger, {}, level=1)
    return text, ss


def test_a_policy_hint_gets_a_short_budget(brain):
    text, ss = _give(brain, "policy")
    assert brain.seen[0]["budget_s"] == tb.POLICY_HINT_BUDGET_S
    assert LADDER[0] in text  # the written hint is said when the model is too slow
    assert ss["hints"][0]["level"] == 1


def test_a_hint_the_candidate_asked_for_has_no_budget(brain):
    text, _ = _give(brain, "asked")
    assert brain.seen[0]["budget_s"] is None
    assert text.startswith("Sure. ") and LADDER[0] in text
