"""Parity: the pure modules of the Nov 2026 stability fixes vs the ORIGINAL TypeScript —

* `StartInterviewMode.ts`  → `start_interview_mode.py`  (idempotent /start)
* `SttOutage.ts`           → `stt_outage.py`            (stt_outage vocabulary)
* `sttTokenRetry.ts`       → `stt_token_retry.py`       (token-mint retry policy)

Every exported function is called on the same JSON arguments on both sides
(hand-picked edge cases plus a fixed-seed fuzz), and every exported constant is
read straight off the TS module.
"""
from __future__ import annotations

import random

from buddy.services.buddy import start_interview_mode as sim
from buddy.services.buddy import stt_outage as so
from buddy.services.buddy import stt_token_retry as retry
from buddy.services.buddy.types.enums import SessionStatus
from tests.parity.ts_bridge import normalize, requires_ts, ts_call, ts_call_batch

TS = "server/services/alan/"

# Values of every JS type that survives JSON: the functions take `unknown` /
# loosely-typed input from the wire, so non-string input must behave the same.
JSON_VALUES = [
    None, "", " ", "x", 0, 1, -1, 1.5, True, False, [], {}, [0], [""], ["attempt_1"], {"id": "q1"},
    {"id": "q1", "sequenceNum": 1}, "0", "false", "null", "undefined",
]


def _constants(ts_mod: str) -> dict:
    names = ts_call(TS + ts_mod, "__shim.names", shim="exports")
    out = {}
    for name in names:
        value = ts_call(TS + ts_mod, "__shim.value", name, shim="exports")
        if value != "__function__":
            out[name] = value
    return out


# ── StartInterviewMode ───────────────────────────────────────────────────────
@requires_ts
def test_resolve_start_interview_mode_matches_typescript():
    statuses = [s.value for s in SessionStatus] + ["IN_PROGRESS", "in_progress ", "", None, 0, "ready ", "inprogress"]
    cases = [[status, turn] for status in statuses for turn in JSON_VALUES]
    ts = ts_call_batch(TS + "StartInterviewMode", "resolveStartInterviewMode", cases)
    for (status, turn), expected in zip(cases, ts):
        assert sim.resolve_start_interview_mode(status, turn) == expected, (status, turn)
    # The three modes are all reachable.
    assert set(ts) == {"fresh", "resume", "repair"}
    # The enum member (what the service's own callers may pass) behaves like its value.
    for status in SessionStatus:
        for turn in (None, {"id": "q1"}):
            assert sim.resolve_start_interview_mode(status, turn) == sim.resolve_start_interview_mode(status.value, turn)


@requires_ts
def test_started_at_for_mode_matches_typescript():
    earlier, now = "2026-11-01T10:00:00.000Z", "2026-11-04T12:00:00.000Z"
    # Dates cross the bridge as ISO strings; the function only chooses between
    # `existing` / `now` / nothing, so which value comes back is what is compared.
    cases = [
        [mode, existing, now]
        for mode in ("fresh", "resume", "repair", "other", "", None)
        for existing in (None, earlier, "", 0)
    ]
    ts = ts_call_batch(TS + "StartInterviewMode", "startedAtForMode", cases)
    for (mode, existing, now_), expected in zip(cases, ts):
        # TS `undefined` (do not touch the row) arrives as null == Python None.
        assert normalize(sim.started_at_for_mode(mode, existing, now_)) == expected, (mode, existing)


# ── SttOutage ────────────────────────────────────────────────────────────────
@requires_ts
def test_stt_outage_constants_match_typescript():
    ts = _constants("SttOutage")
    assert ts == {"STT_OUTAGE_STAGES": list(so.STT_OUTAGE_STAGES), "STT_OUTAGE_REASONS": list(so.STT_OUTAGE_REASONS)}


@requires_ts
def test_stt_outage_normalisers_and_lifecycle_match_typescript():
    rng = random.Random(20261104)
    vocab = list(so.STT_OUTAGE_STAGES) + list(so.STT_OUTAGE_REASONS)
    mutated = []
    for word in vocab:
        mutated += [word.upper(), word + " ", " " + word, word[:-1], word + "_", word.replace("_", "-"), word.title()]
    fuzz = ["".join(rng.choice("attemp_12terminalunkow ") for _ in range(rng.randint(0, 12))) for _ in range(300)]
    values = vocab + mutated + fuzz + JSON_VALUES + ["attempt_3", "TERMINAL", "retrying", "http_500",
                                                    "Cartesia STT connection failed", "unknown", "episode"]
    cases = [[v] for v in values]
    for ts_fn, py_fn in (
        ("normalizeSttOutageStage", so.normalize_stt_outage_stage),
        ("normalizeSttOutageReason", so.normalize_stt_outage_reason),
        ("sttOutageLifecycle", so.stt_outage_lifecycle),
    ):
        ts = ts_call_batch(TS + "SttOutage", ts_fn, cases)
        for (value,), expected in zip(cases, ts):
            assert normalize(py_fn(value)) == expected, (ts_fn, value)
    # Composition used by SessionService / the metric: stage → lifecycle.
    staged = ts_call_batch(TS + "SttOutage", "normalizeSttOutageStage", cases)
    life = ts_call_batch(TS + "SttOutage", "sttOutageLifecycle", [[s] for s in staged])
    for (value,), expected in zip(cases, life):
        assert so.stt_outage_lifecycle(so.normalize_stt_outage_stage(value)) == expected, value


# ── sttTokenRetry ────────────────────────────────────────────────────────────
@requires_ts
def test_stt_token_retry_constants_match_typescript():
    assert _constants("sttTokenRetry") == {
        "STT_TOKEN_MINT_ATTEMPTS": retry.STT_TOKEN_MINT_ATTEMPTS,
        "STT_TOKEN_MINT_RETRY_DELAY_MS": retry.STT_TOKEN_MINT_RETRY_DELAY_MS,
    }


@requires_ts
def test_is_transient_stt_token_mint_error_matches_typescript():
    rng = random.Random(7)
    statuses = [
        0, 1, 100, 199, 200, 204, 301, 399, 400, 401, 403, 404, 408, 409, 418, 422, 428, 429, 430, 499, 499.9,
        500, 500.0, 501, 502, 503, 504, 599, 600, 1000, -1, -500, 428.5, 429.0, 429.5, 1e9,
        "500", "429", "401", "", None, True, False, [], [500], {}, {"status": 500},
    ] + [rng.randint(0, 700) for _ in range(200)]
    errors = [{"response": {"status": s}} for s in statuses]
    errors += [{"response": {"status": s, "data": {"error": "x"}}, "message": "m", "code": "E"} for s in statuses[:40]]
    errors += [
        None, {}, [], "boom", 0, 1, 500, 401, True, False,
        {"code": "ECONNABORTED", "message": "timeout of 5000ms exceeded"},
        {"code": "ECONNRESET", "message": "read ECONNRESET"},
        {"message": "socket hang up"},
        {"response": None}, {"response": {}}, {"response": []}, {"response": "500"}, {"response": 500},
        {"response": True}, {"response": {"statusCode": 401}}, {"response": {"status_code": 401}},
        {"status": 401}, {"status": 500},
        {"response": {"status": None}}, {"response": {"status": {"code": 401}}},
    ]
    cases = [[e] for e in errors]
    ts = ts_call_batch(TS + "sttTokenRetry", "isTransientSttTokenMintError", cases)
    for (err,), expected in zip(cases, ts):
        assert retry.is_transient_stt_token_mint_error(err) is expected, err
    assert True in ts and False in ts
