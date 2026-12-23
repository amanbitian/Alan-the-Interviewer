"""Port of server/metrics/alan.ts.

The hosted build exports Prometheus collectors (prefix `ve_alan_`). Locally
the `record*` helpers keep in-memory counters (served as JSON at
/api/buddy/_metrics and in Prometheus text format at /metrics — roadmap P5.4)
and never throw, so call sites are identical to the TypeScript ones.

Label vocabularies kept from the TS types (documentation only — nothing here
validates them, exactly like prom-client):
  media component  tts | stt_token | recording
  media stage      primary | fallback | mint | start | activate | token
                   (`token` — the candidate's recording participant token
                   could not be re-issued at /start; the interview continues
                   without it, the browser joined at device-check and never
                   reads this second token)
  stt outage       stage attempt_1 | attempt_2 | terminal | unknown, reason =
                   `STT_OUTAGE_REASONS` (see services/buddy/stt_outage.py)
  stt token mint   outcome success | error
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter, defaultdict
from typing import Any

from buddy.services.buddy.stt_outage import normalize_stt_outage_reason, normalize_stt_outage_stage

BUDDY_METRICS_PREFIX = "ve_alan_"

_lock = threading.Lock()
_counters: Counter = Counter()
_durations: dict[str, list[float]] = defaultdict(list)
# Prometheus view (P5.4): counters keyed by (name, sorted label pairs) and
# cumulative-bucket histograms for every *_seconds series.
_series: Counter = Counter()
HISTOGRAM_BUCKETS: tuple[float, ...] = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600)
_histograms: dict[str, dict[str, Any]] = {}


def _inc(name: str, **labels: object) -> None:
    key = name + ("{" + ",".join(f"{k}={v}" for k, v in sorted(labels.items())) + "}" if labels else "")
    series = (name, tuple((str(k), str(v)) for k, v in sorted(labels.items())))
    with _lock:
        _counters[key] += 1
        _series[series] += 1


def _observe(name: str, seconds: float) -> None:
    with _lock:
        bucket = _durations[name]
        bucket.append(seconds)
        del bucket[:-1000]
        h = _histograms.get(name)
        if h is None:
            h = _histograms[name] = {"buckets": [0] * len(HISTOGRAM_BUCKETS), "sum": 0.0, "count": 0}
        for i, upper in enumerate(HISTOGRAM_BUCKETS):
            if seconds <= upper:
                h["buckets"][i] += 1
        h["sum"] += seconds
        h["count"] += 1


def classify_brain_call_error(err: BaseException | None) -> str:
    if err is None:
        return "none"
    status = int(getattr(err, "status", 0) or 0)
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "server_error"
    if status >= 400:
        return "client_error"
    if "timeout" in type(err).__name__.lower() or "timeout" in str(err).lower():
        return "timeout"
    return "other"


def _record(name: str, args: tuple, kwargs: dict) -> None:
    """Never throws. Labels come from kwargs (camelCase like the TS args object)."""
    try:
        labels = {k: v for k, v in kwargs.items() if k not in ("latencyMs", "durationMs", "err")}
        for i, a in enumerate(args):
            if isinstance(a, dict):
                labels.update({k: v for k, v in a.items() if k not in ("latencyMs", "durationMs", "err")})
                kwargs = {**a, **kwargs}
            else:
                labels[f"arg{i}"] = a
        if "err" in kwargs:
            labels["error"] = classify_brain_call_error(kwargs.get("err"))
        _inc(BUDDY_METRICS_PREFIX + name, **labels)
        ms = kwargs.get("latencyMs", kwargs.get("durationMs"))
        if isinstance(ms, (int, float)):
            _observe(BUDDY_METRICS_PREFIX + name.replace("_count", "_seconds"), ms / 1000)
    except Exception as err:  # noqa: BLE001 - metrics never break the caller
        import logging

        logging.getLogger("buddy.metrics").debug("metric %s not recorded: %r", name, err)


def record_brain_call(*args, **kwargs) -> None:
    _record("brain_call_count", args, kwargs)


def record_brain_fallback(*args, **kwargs) -> None:
    _record("brain_fallback_count", args, kwargs)


def record_plan_generation_duration(*args, **kwargs) -> None:
    _record("plan_generation_count", args, kwargs)


def record_plan_generation_failure(*args, **kwargs) -> None:
    _record("plan_generation_failure_count", args, kwargs)


def record_post_session_pipeline(*args, **kwargs) -> None:
    _record("post_session_pipeline_count", args, kwargs)


def record_tier4_pipeline(*args, **kwargs) -> None:
    """One Tier 4 pipeline finished (or was skipped) for a session.
    `record_tier4_pipeline(pipeline="identity", outcome="ok")` —
    pipeline identity|curtain|video|audio, outcome ok|fraud|insufficient_data|error|skipped."""
    _record("tier4_pipeline_count", args, kwargs)


def record_interviewer_unavailable(*args, **kwargs) -> None:
    _record("interviewer_unavailable_count", args, kwargs)


def record_turn(*args, **kwargs) -> None:
    _record("turn_count", args, kwargs)


def record_media_failure(*args, **kwargs) -> None:
    _record("media_failure_count", args, kwargs)


def record_stt_token_mint(*args, **kwargs) -> None:
    """One STT access-token mint, retries included, by outcome.
    `record_stt_token_mint(latencyMs=120, outcome="success")` (or the TS args
    object as a dict) — outcome success|error. Hosted this is the histogram
    `ve_alan_stt_token_mint_duration_seconds{outcome}`; here it follows the
    module convention: a `_count` counter plus the `_seconds` duration list.
    The latency goes through the TS `toSeconds` guard (a non-finite or
    non-positive value is observed as 0), so a bad number can never poison the
    series. Never throws."""
    try:
        merged: dict = {}
        for a in args:
            if isinstance(a, dict):
                merged.update(a)
        merged.update(kwargs)
        ms = merged.get("latencyMs")
        finite = isinstance(ms, (int, float)) and not isinstance(ms, bool) and math.isfinite(ms) and ms > 0
        merged["latencyMs"] = ms if finite else 0
    except Exception:  # noqa: BLE001
        return
    _record("stt_token_mint_count", (), merged)


def record_session_event(*args, **kwargs) -> None:
    _record("session_event_count", args, kwargs)


def record_technical_problem(kind: str) -> None:
    """The candidate's browser reported a microphone or voice failure
    (`ve_alan_technical_problem_count{kind}`; the kinds are a closed set, see
    services/buddy/technical_problems.py)."""
    _record("technical_problem_count", (), {"kind": kind})


def record_stt_outage(stage: object = None, reason: object = None) -> None:
    """The candidate's browser reported a live-transcription outage stage
    (`ve_alan_stt_outage_count{stage,reason}`). Both labels are normalised to
    their closed sets here as well, so a browser build that sends something
    new can never create an unbounded label value. Never throws."""
    try:
        labels = {
            "stage": normalize_stt_outage_stage(stage),  # type: ignore[arg-type]
            "reason": normalize_stt_outage_reason(reason),  # type: ignore[arg-type]
        }
    except Exception:  # noqa: BLE001
        return
    _record("stt_outage_count", (), labels)


def snapshot() -> dict:
    with _lock:
        return {
            "counters": dict(_counters),
            "durations": {k: {"count": len(v), "avg": (sum(v) / len(v)) if v else 0} for k, v in _durations.items()},
        }


# ── Prometheus text exposition (format 0.0.4) ────────────────────────────────
_LABEL_NAME_RE = re.compile(r"[^a-zA-Z0-9_]")


def _label_name(name: str) -> str:
    cleaned = _LABEL_NAME_RE.sub("_", name) or "_"
    return "_" + cleaned if cleaned[0].isdigit() else cleaned


def _label_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _fmt_labels(pairs: tuple[tuple[str, str], ...]) -> str:
    if not pairs:
        return ""
    return "{" + ",".join(f'{_label_name(k)}="{_label_value(v)}"' for k, v in pairs) + "}"


def _fmt_float(v: float) -> str:
    return repr(float(v))


def prometheus_text() -> str:
    """Every counter and histogram in Prometheus text exposition format."""
    with _lock:
        series = dict(_series)
        histograms = {k: {"buckets": list(v["buckets"]), "sum": v["sum"], "count": v["count"]} for k, v in _histograms.items()}
    lines: list[str] = []
    by_name: dict[str, list[tuple[tuple[tuple[str, str], ...], int]]] = defaultdict(list)
    for (name, labels), value in series.items():
        by_name[name].append((labels, value))
    for name in sorted(by_name):
        lines.append(f"# HELP {name} Buddy {name[len(BUDDY_METRICS_PREFIX):] if name.startswith(BUDDY_METRICS_PREFIX) else name}")
        lines.append(f"# TYPE {name} counter")
        for labels, value in sorted(by_name[name]):
            lines.append(f"{name}{_fmt_labels(labels)} {value}")
    for name in sorted(histograms):
        h = histograms[name]
        lines.append(f"# HELP {name} Buddy duration histogram (seconds)")
        lines.append(f"# TYPE {name} histogram")
        for upper, count in zip(HISTOGRAM_BUCKETS, h["buckets"]):
            lines.append(f'{name}_bucket{{le="{_fmt_float(upper)}"}} {count}')
        lines.append(f'{name}_bucket{{le="+Inf"}} {h["count"]}')
        lines.append(f"{name}_sum {_fmt_float(h['sum'])}")
        lines.append(f"{name}_count {h['count']}")
    return "\n".join(lines) + "\n"


def reset() -> None:
    """Test hook: clear every counter and histogram."""
    with _lock:
        _counters.clear()
        _durations.clear()
        _series.clear()
        _histograms.clear()
