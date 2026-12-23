"""Port of the STT / media cases of `test/server/unit/metrics/AlanMetrics.test.ts`
added by the Nov 2026 stability fixes: `recordSttOutage`, `recordSttTokenMint`
and the `token` media-failure stage.

The local `buddy.metrics` keeps in-memory counters (`snapshot()`) instead of
prom-client collectors; a counter key is `name{label=value,…}` with the labels
sorted, and a duration is observed in seconds under `<name>_seconds`.
"""
from __future__ import annotations

from buddy import metrics
from buddy.metrics import (
    BUDDY_METRICS_PREFIX,
    record_media_failure,
    record_session_event,
    record_stt_outage,
    record_stt_token_mint,
)

STAGES = {"attempt_1", "attempt_2", "terminal", "unknown"}


def _counter(name: str, **labels: str) -> int:
    key = BUDDY_METRICS_PREFIX + name + "{" + ",".join(f"{k}={v}" for k, v in sorted(labels.items())) + "}"
    return metrics.snapshot()["counters"].get(key, 0)


def _stt_outage_keys() -> list[str]:
    return [k for k in metrics.snapshot()["counters"] if k.startswith(BUDDY_METRICS_PREFIX + "stt_outage_count")]


def test_record_media_failure_counts_a_dyte_token_reissue_failure_at_start_under_stage_token():
    before = _counter("media_failure_count", component="recording", stage="token", provider="dyte")
    record_media_failure(component="recording", stage="token", provider="dyte")
    assert _counter("media_failure_count", component="recording", stage="token", provider="dyte") == before + 1


def test_record_media_failure_still_counts_the_stt_token_mint_stage():
    before = _counter("media_failure_count", component="stt_token", stage="mint", provider="cartesia")
    record_media_failure(component="stt_token", stage="mint", provider="cartesia")
    assert _counter("media_failure_count", component="stt_token", stage="mint", provider="cartesia") == before + 1


# ── recordSttOutage ──────────────────────────────────────────────────────────
def test_record_stt_outage_counts_browser_reported_outages_by_stage_and_reason():
    a = _counter("stt_outage_count", stage="attempt_1", reason="token_mint")
    t = _counter("stt_outage_count", stage="terminal", reason="socket_error")
    record_stt_outage("attempt_1", "token_mint")
    record_stt_outage("attempt_1", "token_mint")
    record_stt_outage("terminal", "socket_error")
    assert _counter("stt_outage_count", stage="attempt_1", reason="token_mint") == a + 2
    assert _counter("stt_outage_count", stage="terminal", reason="socket_error") == t + 1


def test_record_stt_outage_normalises_anything_outside_the_closed_sets_to_unknown():
    before = _counter("stt_outage_count", stage="unknown", reason="unknown")
    record_stt_outage("attempt_9", "Cartesia STT connection failed")
    record_stt_outage(None, None)
    record_stt_outage()
    assert _counter("stt_outage_count", stage="unknown", reason="unknown") == before + 3
    # No free-form label value can ever be created.
    for key in _stt_outage_keys():
        labels = dict(part.split("=", 1) for part in key[key.index("{") + 1 : -1].split(","))
        assert labels["stage"] in STAGES, key
        assert labels["reason"] in {
            "token_mint", "token_invalid", "socket_error", "socket_closed", "cartesia_error",
            "no_mic", "audio_unsupported", "audio_capture", "unknown",
        }, key


def test_record_stt_outage_never_throws():
    before = _counter("stt_outage_count", stage="unknown", reason="unknown")
    record_stt_outage({"bad": True}, 42)
    record_stt_outage(["attempt_1"], object())
    assert _counter("stt_outage_count", stage="unknown", reason="unknown") == before + 2


# ── recordSttTokenMint ───────────────────────────────────────────────────────
def test_record_stt_token_mint_observes_the_mint_by_outcome_in_seconds():
    name = BUDDY_METRICS_PREFIX + "stt_token_mint_seconds"
    ok = _counter("stt_token_mint_count", outcome="success")
    err = _counter("stt_token_mint_count", outcome="error")
    observed = metrics.snapshot()["durations"].get(name, {"count": 0})["count"]

    record_stt_token_mint(latencyMs=250, outcome="success")
    # The TS args object as a dict works too.
    record_stt_token_mint({"latencyMs": 5300, "outcome": "error"})

    assert _counter("stt_token_mint_count", outcome="success") == ok + 1
    assert _counter("stt_token_mint_count", outcome="error") == err + 1
    durations = metrics.snapshot()["durations"][name]
    assert durations["count"] == observed + 2
    # The latency is a measurement, never a label.
    assert not any("latencyMs" in k for k in metrics.snapshot()["counters"])


def test_record_stt_token_mint_never_throws_and_guards_the_latency():
    import math

    name = BUDDY_METRICS_PREFIX + "stt_token_mint_seconds"
    observed = metrics.snapshot()["durations"].get(name, {"count": 0})["count"]
    # `toSeconds`: a non-finite / non-positive latency is observed as 0.
    record_stt_token_mint(latencyMs=float("nan"), outcome="success")
    record_stt_token_mint(latencyMs=-5, outcome="success")
    record_stt_token_mint(latencyMs=None, outcome=None)
    record_stt_token_mint(latencyMs="soon", outcome="error")
    record_stt_token_mint()
    record_stt_token_mint(object())
    durations = metrics.snapshot()["durations"][name]
    assert durations["count"] == observed + 6
    assert math.isfinite(durations["avg"])


def test_record_session_event_counts_the_stt_outage_lifecycle_events():
    episode = _counter("session_event_count", arg0="alan_stt_outage")
    terminal = _counter("session_event_count", arg0="alan_stt_outage_terminal")
    record_session_event("alan_stt_outage")
    record_session_event("alan_stt_outage")
    record_session_event("alan_stt_outage_terminal")
    assert _counter("session_event_count", arg0="alan_stt_outage") == episode + 2
    assert _counter("session_event_count", arg0="alan_stt_outage_terminal") == terminal + 1


def test_existing_tier4_helper_is_still_there():
    before = _counter("tier4_pipeline_count", pipeline="identity", outcome="ok")
    metrics.record_tier4_pipeline(pipeline="identity", outcome="ok")
    assert _counter("tier4_pipeline_count", pipeline="identity", outcome="ok") == before + 1
