"""STT outage visibility.

* Port of `test/server/unit/services/alan/SttOutage.test.ts` (the vocabulary).
* `SessionService.record_proctoring_event('stt_outage', detail, reason)` — the
  branch added to `SessionService.ts`: audit payload, `ve_alan_stt_outage_count`
  and the `alan_stt_outage` / `alan_stt_outage_terminal` lifecycle events.
* The `proctoring_event` DTO: `stt_outage` accepted, `reason` a closed set.
"""
from __future__ import annotations

import pytest

from buddy import metrics
from buddy.services.buddy.buddy_mixpanel_service import BUDDY_EVENTS
from buddy.services.buddy.session_service import SessionService
from buddy.services.buddy.stt_outage import (
    STT_OUTAGE_REASONS,
    STT_OUTAGE_STAGES,
    normalize_stt_outage_reason,
    normalize_stt_outage_stage,
    stt_outage_lifecycle,
)


# ── SttOutage vocabulary (SttOutage.test.ts) ─────────────────────────────────
def test_keeps_every_known_stage_and_reason_as_is():
    for stage in STT_OUTAGE_STAGES:
        assert normalize_stt_outage_stage(stage) == stage
    for reason in STT_OUTAGE_REASONS:
        assert normalize_stt_outage_reason(reason) == reason


@pytest.mark.parametrize("value", [None, "", "attempt_3", "TERMINAL", "retrying"])
def test_maps_an_unknown_stage_to_unknown_so_it_can_never_become_a_free_form_label(value):
    assert normalize_stt_outage_stage(value) == "unknown"


@pytest.mark.parametrize("value", [None, "", "Cartesia STT connection failed", "http_500"])
def test_maps_an_unknown_reason_to_unknown(value):
    assert normalize_stt_outage_reason(value) == "unknown"


def test_lifecycle_opens_an_episode_on_the_first_retry_only():
    assert stt_outage_lifecycle("attempt_1") == "episode"
    assert stt_outage_lifecycle("attempt_2") is None


def test_lifecycle_closes_the_episode_on_terminal():
    assert stt_outage_lifecycle("terminal") == "terminal"


def test_lifecycle_counts_a_stage_this_build_does_not_know_as_an_episode_rather_than_dropping_it():
    assert stt_outage_lifecycle("unknown") == "episode"


def test_the_closed_sets_are_what_upstream_declares():
    assert STT_OUTAGE_STAGES == ("attempt_1", "attempt_2", "terminal")
    assert STT_OUTAGE_REASONS == (
        "token_mint", "token_invalid", "socket_error", "socket_closed", "cartesia_error",
        "no_mic", "audio_unsupported", "audio_capture", "unknown",
    )


# ── SessionService.record_proctoring_event('stt_outage', …) ──────────────────
class _Audit:
    def __init__(self) -> None:
        self.rows: list[tuple] = []

    def append(self, session_id, actor_type, actor_id, action, payload=None):
        self.rows.append((session_id, actor_type, actor_id, action, payload))


class _Mixpanel:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    def track(self, event, session_id, props=None):
        self.events.append((event, session_id, props))


@pytest.fixture()
def svc(monkeypatch):
    service = SessionService.__new__(SessionService)
    service.audit_log = _Audit()
    service.mp = _Mixpanel()
    owned: list[tuple] = []
    monkeypatch.setattr(service, "load_for_candidate", lambda sid, uid: owned.append((sid, uid)), raising=False)
    counters: dict[str, int] = {}

    def bump(session_id, field):
        counters[field] = counters.get(field, 0) + 1
        return counters[field]

    monkeypatch.setattr(service, "_increment_proctoring_counter", bump, raising=False)
    service.owned = owned  # type: ignore[attr-defined]
    return service


def _outage_count(stage: str, reason: str) -> int:
    return metrics.snapshot()["counters"].get(f"ve_alan_stt_outage_count{{reason={reason},stage={stage}}}", 0)


def test_first_attempt_is_audited_counted_and_opens_an_episode(svc):
    before = _outage_count("attempt_1", "socket_closed")
    svc.record_proctoring_event("sid-1", 7, "stt_outage", "attempt_1", "socket_closed")

    assert svc.owned == [("sid-1", 7)]  # ownership is checked first
    assert svc.audit_log.rows == [
        ("sid-1", "candidate", 7, "session.stt_outage", {"detail": "attempt_1", "reason": "socket_closed"})
    ]
    assert _outage_count("attempt_1", "socket_closed") == before + 1
    assert svc.mp.events == [
        (BUDDY_EVENTS.STT_OUTAGE, "sid-1", {"stage": "attempt_1", "reason": "socket_closed"})
    ]
    assert BUDDY_EVENTS.STT_OUTAGE == "alan_stt_outage"


def test_second_attempt_is_audit_and_metric_only(svc):
    before = _outage_count("attempt_2", "token_mint")
    svc.record_proctoring_event("sid-1", 7, "stt_outage", "attempt_2", "token_mint")
    assert svc.audit_log.rows[-1][3:] == ("session.stt_outage", {"detail": "attempt_2", "reason": "token_mint"})
    assert _outage_count("attempt_2", "token_mint") == before + 1
    # The lifecycle count is "affected candidates", not "retries".
    assert svc.mp.events == []


def test_terminal_closes_the_episode(svc):
    before = _outage_count("terminal", "cartesia_error")
    svc.record_proctoring_event("sid-1", 7, "stt_outage", "terminal", "cartesia_error")
    assert _outage_count("terminal", "cartesia_error") == before + 1
    assert svc.mp.events == [
        (BUDDY_EVENTS.STT_OUTAGE_TERMINAL, "sid-1", {"stage": "terminal", "reason": "cartesia_error"})
    ]
    assert BUDDY_EVENTS.STT_OUTAGE_TERMINAL == "alan_stt_outage_terminal"


def test_unknown_stage_and_missing_reason_are_normalised_for_labels_but_audited_raw(svc):
    before = _outage_count("unknown", "unknown")
    # A browser build that reports a stage this build does not know, no reason.
    svc.record_proctoring_event("sid-1", 7, "stt_outage", "attempt_9")
    # No detail at all.
    svc.record_proctoring_event("sid-1", 7, "stt_outage")
    # Free-form reason (the DTO would reject it; the service still never labels with it).
    svc.record_proctoring_event("sid-1", 7, "stt_outage", "", "Cartesia STT connection failed")

    assert [r[4] for r in svc.audit_log.rows] == [
        {"detail": "attempt_9"},
        {},
        {"reason": "Cartesia STT connection failed"},
    ]
    assert _outage_count("unknown", "unknown") == before + 3
    # An unknown stage is counted as an episode rather than dropped.
    assert svc.mp.events == [(BUDDY_EVENTS.STT_OUTAGE, "sid-1", {"stage": "unknown", "reason": "unknown"})] * 3
    for key in metrics.snapshot()["counters"]:
        if key.startswith("ve_alan_stt_outage_count"):
            assert "Cartesia" not in key and "attempt_9" not in key


def test_other_proctoring_events_are_unchanged_and_never_touch_the_stt_metric(svc):
    snapshot_before = {
        k: v for k, v in metrics.snapshot()["counters"].items() if k.startswith("ve_alan_stt_outage_count")
    }
    svc.record_proctoring_event("sid-1", 7, "tab_switch")
    svc.record_proctoring_event("sid-1", 7, "tab_switch", "alt-tab")
    svc.record_proctoring_event("sid-1", 7, "connection_lost", "offline 3s")
    # `reason` is written to the audit payload whenever it is present
    # (`if (reason) auditPayload.reason = reason`), whatever the event type.
    svc.record_proctoring_event("sid-1", 7, "mic_disabled", None, "no_mic")
    assert [(r[3], r[4]) for r in svc.audit_log.rows] == [
        ("session.tab_switch", {"count": 1}),
        ("session.tab_switch", {"count": 2, "detail": "alt-tab"}),
        ("session.connection_lost", {"detail": "offline 3s"}),
        ("session.mic_disabled", {"reason": "no_mic"}),
    ]
    assert svc.mp.events == []
    assert {
        k: v for k, v in metrics.snapshot()["counters"].items() if k.startswith("ve_alan_stt_outage_count")
    } == snapshot_before


# ── proctoring_event DTO ─────────────────────────────────────────────────────
def test_dto_accepts_stt_outage_with_a_closed_set_reason():
    from pydantic import ValidationError

    from buddy.api.schemas.buddy_sessions import SubmitProctoringEventBody

    body = SubmitProctoringEventBody.model_validate(
        {"eventType": "stt_outage", "detail": "attempt_1", "reason": "socket_error", "extra": 1}
    )
    assert (body.eventType, body.detail, body.reason) == ("stt_outage", "attempt_1", "socket_error")
    for reason in STT_OUTAGE_REASONS:
        assert SubmitProctoringEventBody.model_validate({"eventType": "stt_outage", "reason": reason}).reason == reason
    # `.allow(null).optional()`
    assert SubmitProctoringEventBody.model_validate({"eventType": "stt_outage", "reason": None}).reason is None
    assert SubmitProctoringEventBody.model_validate({"eventType": "stt_outage"}).reason is None
    # Anything else is a 400, including '' (not in the valid list).
    for bad in ("http_500", "", "SOCKET_ERROR", 5, True, ["token_mint"]):
        with pytest.raises(ValidationError):
            SubmitProctoringEventBody.model_validate({"eventType": "stt_outage", "reason": bad})
    with pytest.raises(ValidationError):
        SubmitProctoringEventBody.model_validate({"eventType": "stt_outage_terminal"})


def test_route_passes_the_reason_through_to_the_service(monkeypatch):
    """`recordProctoringEvent(sessionId, userId, eventType, detail, reason ?? undefined)`."""
    import inspect

    from buddy.api import buddy_sessions

    calls: list[tuple] = []

    class _Svc:
        def record_proctoring_event(self, *args):
            calls.append(args)

    monkeypatch.setattr(buddy_sessions, "service", lambda name: _Svc())
    monkeypatch.setattr(buddy_sessions, "respond", lambda model, data, **kw: data)
    from buddy.api.schemas.buddy_sessions import SubmitProctoringEventBody

    sid = "3f1f2b4e-8c1d-4a51-9b6e-2f0e4c3b9a10"
    for payload, expected in (
        ({"eventType": "stt_outage", "detail": "terminal", "reason": "token_mint"}, ("stt_outage", "terminal", "token_mint")),
        ({"eventType": "stt_outage", "detail": "attempt_1", "reason": None}, ("stt_outage", "attempt_1", None)),
        ({"eventType": "tab_switch"}, ("tab_switch", None, None)),
    ):
        out = buddy_sessions.submit_proctoring_event(
            request=None, sessionId=sid, body=SubmitProctoringEventBody.model_validate(payload), user={"userId": 9}
        )
        assert out == {"accepted": True}
        assert calls[-1] == (sid, 9, *expected)
    assert "SubmitProctoringEventResponse" in inspect.getsource(buddy_sessions.submit_proctoring_event)
