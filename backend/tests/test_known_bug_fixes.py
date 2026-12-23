"""Regression tests for the known bugs fixed on 12 Dec 2026
(docs/APP_ANALYSIS_AND_INTERVIEW_PREP.md §7, offline_plan.md rows)."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from buddy.services.buddy.brain_scoring_pipeline import build_identity_signals
from buddy.services.buddy.brain.scoring.identity_consistency_scorer import IdentityConsistencyScorer


def _session():
    return SimpleNamespace(biometric_consent=1)


def _sample(challenge_type: str, detected: bool):
    return SimpleNamespace(
        outcome="detected" if detected else "not_detected",
        confidence=Decimal("0.900") if detected else Decimal("0.100"),
        raw_signal={"clientResult": {"detected": detected, "confidence": 0.8 if detected else 0.1,
                                     "framing": "ok" if detected else "absent"}},
        multiple_faces_seen=None,
        virtual_background_active=None,
        challenge_type=challenge_type,
    )


# ── offline_plan 1.10: a face check with no result is "no data" ─────────────
def test_tracker_unavailable_checks_are_not_counted_as_absent_face(improved_mode):
    samples = [_sample("periodic_presence_check", True) for _ in range(4)]
    samples += [_sample("tracker_unavailable", False) for _ in range(16)]
    signals = build_identity_signals(_session(), samples)
    assert signals["numChecks"] == 4
    assert signals["faceVisibleRatio"] == 1.0


def test_only_tracker_unavailable_checks_give_unclear_not_fail(improved_mode):
    samples = [_sample("tracker_unavailable", False) for _ in range(20)]
    result = IdentityConsistencyScorer().score(build_identity_signals(_session(), samples))
    assert result["score"] == 3
    assert result["status"] == "unclear"


def test_production_mode_keeps_legacy_counting():
    samples = [_sample("tracker_unavailable", False) for _ in range(4)]
    assert build_identity_signals(_session(), samples)["numChecks"] == 4


# ── offline_plan 5.1: a spoken answer to "how would you test this?" ─────────
def _test_phase_state():
    from buddy.tech.constants import PHASE_TEST
    from buddy.tech.state import new_section_state

    ss = new_section_state("p1")
    ss["asked"].append("test")
    ts = {"phase": PHASE_TEST, "phaseStartedAt": None, "sections": {"s1": ss}}
    return ts, {"sectionId": "s1", "type": "coding"}, ss


def _patch_brain(monkeypatch):
    from buddy.tech import brain

    monkeypatch.setattr(brain.problem_bank, "section_problem", lambda sec: {"clarifications": []})
    monkeypatch.setattr(brain, "_section_runs", lambda *a, **k: [])
    monkeypatch.setattr(brain, "load_activity", lambda *a, **k: {"codeChars": 200})
    monkeypatch.setattr(brain.TechBrain, "_m4", lambda *a, **k: None)
    return brain


def test_spoken_test_plan_gets_an_answer_not_silence(improved_mode, monkeypatch):
    brain = _patch_brain(monkeypatch)
    ts, sec, ss = _test_phase_state()
    text = "I would test it with an empty array, a single element and some duplicates to check the edges."
    out = brain.TechBrain()._on_coding("sess", {}, ts, sec, ss, text, None)
    assert not out.get("silent")
    assert out["action"] == "ask_complexity"
    assert "test_answered" in ss["asked"]


def test_short_let_me_run_it_stays_quiet(improved_mode, monkeypatch):
    brain = _patch_brain(monkeypatch)
    ts, sec, ss = _test_phase_state()
    out = brain.TechBrain()._on_coding("sess", {}, ts, sec, ss, "okay let me run it", None)
    assert out.get("silent") is True


# ── offline_plan 1.15: reviewer "Play audio" gets a playable address ────────
def _reviewer():
    from buddy.services.buddy.reviewer_service import ReviewerService

    svc = ReviewerService.__new__(ReviewerService)
    svc.media = SimpleNamespace(signed=lambda path: f"/api/buddy/media/{path}?exp=1&sig=x")
    return svc


def test_turn_audio_path_is_signed_for_playback(improved_mode):
    assert _reviewer()._playback_url("buddy/s1/a2.webm") == "/api/buddy/media/buddy/s1/a2.webm?exp=1&sig=x"
    assert _reviewer()._playback_url(None) is None


def test_turn_audio_path_unchanged_in_production_mode():
    assert _reviewer()._playback_url("buddy/s1/a2.webm") == "buddy/s1/a2.webm"


# ── wrong-track fallback: refuse an unready technical / domain interview ────
class _FakeStore:
    def __init__(self, config, active):
        self.config, self.active = config, set(active)

    def get_challenge_buddy_configuration(self, _tc):
        return self.config

    def has_active_system_prompts(self, keys, _tc):
        return all(k in self.active for k in keys)


def _preflight(monkeypatch, config, active):
    from buddy.container import Container
    from buddy.services.buddy.session_service import SessionService

    store = _FakeStore(config, active)
    monkeypatch.setattr(Container, "get", lambda t: store)
    SessionService._refuse_unready_track(SessionService.__new__(SessionService), 7)


def test_technical_challenge_with_missing_prompt_is_refused(monkeypatch):
    from buddy.errors import UnprocessableEntityError

    with pytest.raises(UnprocessableEntityError, match="m5_tech"):
        _preflight(monkeypatch, {"technical_interview": {"format": "coding"}}, ["m1_tech", "m4_tech"])


def test_incomplete_domain_challenge_is_refused(monkeypatch):
    from buddy.errors import UnprocessableEntityError

    with pytest.raises(UnprocessableEntityError, match="domain expertise"):
        _preflight(monkeypatch, {"domain_interview": {"domain": "Finance"}},
                   ["m1_domain", "m4_domain", "m5_scorer_domain"])


def test_general_challenge_passes_preflight(monkeypatch):
    _preflight(monkeypatch, {}, [])
    _preflight(monkeypatch, {"technical_interview": {"enabled": False}}, [])


# ── orchestrator scenarios without the TypeScript harness ───────────────────
def test_orchestrator_scenarios_run_without_errors_in_python():
    """The parity scenarios (tests/parity) only run when the TypeScript repo is
    present, so a crash on the Python side went unnoticed: a meta reply at the
    opening (no city named) raised UnboundLocalError on `opening_reasks`. This
    runs the Python side alone and requires every step to finish cleanly."""
    from tests.parity.test_parity_brain_orchestrator import SCENARIOS, _run_python

    runs = _run_python(SCENARIOS)
    errors = [(sc["name"], i, step["error"]) for sc, steps in zip(SCENARIOS, runs)
              for i, step in enumerate(steps)
              if "error" in step and step["error"].split(":", 1)[0] in ("UnboundLocalError", "NameError", "TypeError",
                                                                       "AttributeError", "KeyError")]
    assert errors == []
    oc = runs[[s["name"] for s in SCENARIOS].index("opening_city")]
    assert oc[1]["result"]["branchFired"] == "meta"


# ── QA 13 Dec 2026: wording ─────────────────────────────────────────────────
def test_candidate_statement_is_not_called_a_good_question(improved_mode, monkeypatch):
    brain = _patch_brain(monkeypatch)
    from buddy.tech.clarify import detect_intent
    from buddy.tech.policy import TEMPLATES

    def reply(text):
        ss = {"turns": 0}
        return brain.TechBrain()._on_questions("sess", {}, {}, {"sectionId": "q"}, ss, text, detect_intent(text))["speech"]

    said = reply("Monitoring was a Grafana board with error rates per merchant.")
    assert said.startswith(TEMPLATES["faq_statement"]) and "good question" not in said
    asked = reply("What does the team work on day to day?")
    assert asked.startswith(TEMPLATES["faq_unknown"])


def test_repeat_redirect_does_not_promise_a_different_question():
    from buddy.services.buddy.brain.conversation_guard import REPEAT_REDIRECTS

    for lead in REPEAT_REDIRECTS:
        assert "let me be more specific" not in lead and "This one is about something different" not in lead
