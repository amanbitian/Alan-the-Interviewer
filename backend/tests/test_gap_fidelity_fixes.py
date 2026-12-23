"""Fidelity-gated fixes (roadmap §2 B8, B9, B14–B18).

Each fix applies only in `improved` mode; each test also pins the
`production` behaviour so the reproduced bug stays reproduced there.
DB-backed scenarios run in a subprocess on a temp SQLite file.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def _run(tmp_path: Path, body: str) -> dict:
    env = {
        **os.environ,
        "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'alan.db'}",
        "BUDDY_DATA_DIR": str(tmp_path / "data"),
        "BUDDY_SKIP_SEED": "1",
        "BUDDY_FIDELITY_MODE": "production",
        "PYTHONPATH": str(BACKEND),
    }
    proc = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(body)], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-6000:]
    line = [ln for ln in proc.stdout.splitlines() if ln.startswith("@@")][-1]
    return json.loads(line[2:])


MODE_HELPER = r'''
import os
from buddy import config
def mode(m):
    os.environ["BUDDY_FIDELITY_MODE"] = m
    config.get_properties.cache_clear()
'''


# ── B8: "present" end dates reach the chronology rules ───────────────────────
B8_SCRIPT = MODE_HELPER + r'''
import json, uuid
from datetime import datetime
from sqlalchemy import delete, select
from buddy.db import db_session, init_db
init_db()
from buddy.models.buddy import BuddyInterviewSession, BuddyProfileSnapshot, BuddyTimelineIssue, BuddyTimelineNode
from buddy.services.buddy.chronology_engine_service import ChronologyEngineService

with db_session() as s:
    snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
    s.add(snap); s.flush()
    sid = str(uuid.uuid4())
    s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=1, track_challenge_id=1,
                               created_at=datetime(2023, 5, 17)))
    for nid, t, start, end in [("e1", "employment", "2015-01", "2018-01"),
                               ("e2", "employment", "2020-06", "present"),
                               ("e3", "employment", "2021-01", "present")]:
        s.add(BuddyTimelineNode(session_id=sid, node_id=nid, type=t, label=nid.upper(), start_date=start, end_date=end))

svc = ChronologyEngineService()
out = {}
for m in ("production", "improved"):
    mode(m)
    with db_session() as s:
        s.execute(delete(BuddyTimelineIssue).where(BuddyTimelineIssue.session_id == sid))
    issues = svc.analyze(sid)
    out[m] = sorted((i.type, i.severity, i.description) for i in issues)
    out[m + "_ctx_after"] = svc._present_month
mode("improved")
with db_session() as s:
    node = s.scalars(select(BuddyTimelineNode).where(BuddyTimelineNode.node_id == "e2")).first()
svc._present_month = "2023-05"
r = svc._parse_range(node)
out["range"] = [r.start_month, r.end_month]
svc._present_month = None
out["range_production"] = svc._parse_range(node)
print("@@" + json.dumps(out))
'''


def test_b8_present_end_date_maps_to_session_month(tmp_path):
    out = _run(tmp_path, B8_SCRIPT)
    # Production: both "present" roles are dropped before any rule runs, so
    # the 29-month gap and the two concurrent current roles go unseen.
    assert out["production"] == [], out["production"]
    assert out["range_production"] is None
    # Improved: "present" = the session's creation month (2023-05).
    assert out["range"] == [2020 * 12 + 5, 2023 * 12 + 4]
    types = {t for t, _, _ in out["improved"]}
    assert "timeline_gap" in types, out["improved"]
    gap = [i for i in out["improved"] if i[0] == "timeline_gap"][0]
    assert gap[1] == "high" and gap[2].startswith("29 month gap between E1 and E2")
    # CHR-012 now sees both current roles (overlap 2021-01 → 2023-05 = 28 months).
    concurrent = [i for i in out["improved"] if i[0] == "concurrent_present_employment"]
    assert concurrent and "~28 months" in concurrent[0][2]
    # CHR-011 (recent trailing gap) is suppressed by a current role.
    assert "recent_trailing_gap" not in types
    # The per-call context is cleared after analyze().
    assert out["production_ctx_after"] is None and out["improved_ctx_after"] is None


# ── B9: domain recommendation reason ─────────────────────────────────────────
def _domain_report(rationale="Strong on dbt modelling; thin on Superset.", reason="pass: all must-haves met"):
    return {
        "finalVerdictReasonBullets": [reason, rationale],
        "domainAssessment": {"decision": "pass", "decisionReason": reason, "decisionRationale": rationale},
    }


def _persist_reason(monkeypatch, report) -> str:
    from buddy.services.buddy import domain_scoring_pipeline as dsp

    @contextmanager
    def no_db():
        yield SimpleNamespace(get=lambda *a, **k: None)

    monkeypatch.setattr(dsp, "db_session", no_db)
    session = SimpleNamespace(id="s1", recommended_action=None, recommendation_reason=None)
    dsp.DomainScoringPipeline.__new__(dsp.DomainScoringPipeline)._persist_routing(session, "pass", report)
    return session.recommendation_reason


def test_b9_production_reason_stays_blank(monkeypatch):
    assert _persist_reason(monkeypatch, _domain_report()) == ""


def test_b9_improved_reads_the_m5_rationale(monkeypatch, improved_mode):
    assert _persist_reason(monkeypatch, _domain_report()) == "Strong on dbt modelling; thin on Superset."
    # The raw M5 block, when present, wins.
    assert _persist_reason(monkeypatch, {"m5": {"decisionRationale": "from m5"}, **_domain_report()}) == "from m5"
    # Falls back to the deterministic decision reason.
    assert _persist_reason(monkeypatch, _domain_report(rationale=None)) == "pass: all must-haves met"
    assert _persist_reason(monkeypatch, {}) == ""


# ── B14: tone-gate regex state ───────────────────────────────────────────────
def _tone_sequence():
    from buddy.services.buddy.brain.tone_gate import apply_tone_gate, reset_tone_gate_state

    reset_tone_gate_state()
    try:
        first = apply_tone_gate("Could you prove that you led the migration?")
        second = apply_tone_gate("prove it")
    finally:
        reset_tone_gate_state()
    return first, second


def test_b14_production_keeps_regex_state_between_calls():
    first, second = _tone_sequence()
    assert first["replaced"] is True and first["rulesFired"] == ["accusatory.prove"]
    # The severe rule broke out without resetting lastIndex (15), so the next
    # call scans "prove it" from offset 15 and the harsh phrase slips through.
    assert second == {"question": "prove it", "rulesFired": [], "replaced": False}


def test_b14_improved_resets_regex_state_each_call(improved_mode):
    first, second = _tone_sequence()
    assert first["replaced"] is True
    assert second["replaced"] is True and second["rulesFired"] == ["accusatory.prove"]


# ── B15: ackState in the answer-continuation snapshot ────────────────────────
def _state(**extra):
    from buddy.services.buddy.answer_continuation import STATE_SNAPSHOT_FIELDS, state_attr_name

    attrs = {state_attr_name(f): None for f in STATE_SNAPSHOT_FIELDS}
    attrs.update(stage_idx=2, ack_state={"lastAck": "Got it.", "recent": ["Thanks."]}, **extra)
    return SimpleNamespace(**attrs)


def test_b15_production_snapshot_omits_ack_state():
    from buddy.services.buddy.answer_continuation import (
        STATE_SNAPSHOT_FIELDS,
        restorable_state_columns,
        snapshot_interview_state,
    )

    assert STATE_SNAPSHOT_FIELDS[-1] == "techState" and "ackState" not in STATE_SNAPSHOT_FIELDS
    snap = snapshot_interview_state(_state())
    assert "ackState" not in snap
    assert restorable_state_columns({"stageIdx": 1, "ackState": {"x": 1}}) == {"stageIdx": 1}


def test_b15_improved_snapshot_restores_ack_state(improved_mode):
    from buddy.services.buddy.answer_continuation import (
        STATE_SNAPSHOT_FIELDS,
        restorable_state_columns,
        snapshot_interview_state,
        state_attr_name,
    )

    assert STATE_SNAPSHOT_FIELDS[-1] == "techState"  # the production constant is untouched
    live = _state()
    snap = snapshot_interview_state(live)
    assert snap["ackState"] == {"lastAck": "Got it.", "recent": ["Thanks."]}
    live.ack_state["recent"].append("Mutated after advance")  # deep copy
    restore = restorable_state_columns(json.loads(json.dumps(snap)))
    assert restore["ackState"] == {"lastAck": "Got it.", "recent": ["Thanks."]}
    # The orchestrator writes each key back via state_attr_name → the real column.
    assert state_attr_name("ackState") == "ack_state"
    from buddy.models.buddy import BuddyInterviewState

    assert hasattr(BuddyInterviewState, "ack_state")


# ── B16: monitoring cost by job sums every session ───────────────────────────
B16_SCRIPT = MODE_HELPER + r'''
import json, uuid
from datetime import datetime as D
from buddy.db import db_session, init_db
init_db()
from buddy.models.buddy import BuddyInterviewSession, BuddyLlmCall, BuddyProfileSnapshot
from buddy.models.platform import Dv2ChallengeSubmit
from buddy.services.admin.buddy_monitoring_service import BuddyMonitoringService

with db_session() as s:
    snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
    s.add(snap); s.flush()
    s.add_all([Dv2ChallengeSubmit(submit_id=101, user_id=1, challenge_id=1, job_id=7),
               Dv2ChallengeSubmit(submit_id=102, user_id=1, challenge_id=1, job_id=7)])
    sids = []
    for n, submit in enumerate((101, 102)):
        sid = str(uuid.uuid4()); sids.append(sid)
        s.add(BuddyInterviewSession(id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=submit,
                                   track_challenge_id=1, status="completed", created_at=D(2026, 10, 1, 10 + n),
                                   started_at=D(2026, 10, 1, 10 + n, 1)))
    s.flush()
    for sid, tokens in ((sids[0], 10000), (sids[1], 30000)):
        s.add(BuddyLlmCall(session_id=sid, call_type="m1_plan", provider="openai", model="gpt-4o", request={},
                          input_tokens=tokens, cache_read_input_tokens=0, output_tokens=1000, latency_ms=100,
                          is_error=0, created_at=D(2026, 10, 1, 12)))

rng = {"from": "2026-10-01T00:00:00.000Z", "to": "2026-10-02T00:00:00.000Z"}
out = {}
for m in ("production", "improved"):
    mode(m)
    svc = BuddyMonitoringService()
    out[m] = svc.get_overview(rng)["costByJob"]
    frm, to = svc._bounds(rng)
    with db_session() as s:
        calls = svc._llm_calls(s, frm, to)
    out["per_session"] = {c.session_id: svc._call_cost(c) for c in calls}
out["sids"] = sids
print("@@" + json.dumps(out))
'''


def test_b16_cost_by_job_sums_sessions(tmp_path):
    out = _run(tmp_path, B16_SCRIPT)
    first, second = (out["per_session"][sid] for sid in out["sids"])
    assert first > 0 and second > first
    prod, imp = out["production"][0], out["improved"][0]
    assert prod["jobId"] == imp["jobId"] == 7 and prod["sessionsStarted"] == imp["sessionsStarted"] == 2
    # Production takes the first session's brain cost only; improved sums both.
    assert imp["totalCostUsd"] == pytest.approx(prod["totalCostUsd"] + second, abs=2e-4)
    assert imp["avgCostPerSession"] == pytest.approx(imp["totalCostUsd"] / 2, abs=2e-4)


# ── B17: GET /api/buddy/review/_ping ──────────────────────────────────────────
def _ping(headers=None):
    from fastapi.testclient import TestClient

    from buddy.main import app

    return TestClient(app, raise_server_exceptions=False).get("/api/buddy/review/_ping", headers=headers or {})


def test_b17_production_ping_always_401():
    from buddy.api.auth import generate_token

    assert _ping().status_code == 401
    assert _ping({"Authorization": f"Bearer {generate_token(1, admin=True)}"}).status_code == 401


def test_b17_improved_ping_uses_auth_and_admin_chain(improved_mode):
    from buddy.api.auth import generate_token

    r = _ping({"Authorization": f"Bearer {generate_token(1, admin=True)}"})
    assert r.status_code == 200 and r.json()["data"] == {"ok": True}, r.text
    assert _ping({"Authorization": f"Bearer {generate_token(2, admin=False)}"}).status_code == 401
    assert _ping({"Authorization": "Bearer garbage"}).status_code == 401


def test_b17_improved_ping_without_token_follows_auth_setting(improved_mode, monkeypatch):
    from buddy import config

    monkeypatch.setenv("BUDDY_AUTH_DISABLED", "true")
    config.get_properties.cache_clear()
    assert _ping().status_code == 200  # local default user is an admin
    monkeypatch.setenv("BUDDY_AUTH_DISABLED", "false")
    config.get_properties.cache_clear()
    try:
        assert _ping().status_code == 401
    finally:
        monkeypatch.delenv("BUDDY_AUTH_DISABLED")
        config.get_properties.cache_clear()


# ── B18: identity label when a gate forces 3 / unclear ───────────────────────
def _identity(signals):
    from buddy.services.buddy.brain.scoring.identity_consistency_scorer import IdentityConsistencyScorer
    from buddy.services.buddy.brain_scoring_pipeline import resolve_integrity_dimension

    return resolve_integrity_dimension(IdentityConsistencyScorer().score(signals), None, "identity")


def test_b18_production_gate_shows_pass():
    assert _identity({"biometricConsent": False})["label"] == "PASS"
    assert _identity({"biometricConsent": True, "numChecks": 1})["label"] == "PASS"


def test_b18_improved_gate_shows_uncertain(improved_mode):
    from buddy.services.buddy.brain_scoring_pipeline import LABEL_TO_DB_STATUS, resolve_integrity_dimension
    from buddy.services.buddy.types.enums import ClaimStatus

    for signals in ({"biometricConsent": False}, {"biometricConsent": True, "numChecks": 2}):
        dim = _identity(signals)
        assert (dim["label"], dim["score"], dim["status"]) == ("UNCERTAIN", 3, "unclear"), dim
        assert LABEL_TO_DB_STATUS[dim["label"]] == ClaimStatus.UNCLEAR
        assert dim["reasonBullets"] == dim["topConcerns"]  # reads off the concerns, like a borderline liveness
    # A real (non-gated) 3 still passes, and liveness is unaffected.
    plain = {"score": 3, "status": "unclear", "appliedRules": [{"rule": "base.faceVisibleRatio"}], "summary": "s"}
    assert resolve_integrity_dimension(plain, None, "identity")["label"] == "PASS"
    gated = {"score": 3, "appliedRules": [{"rule": "gate.biometricConsent"}], "summary": "s"}
    assert resolve_integrity_dimension(gated, None, "liveness")["label"] == "PASS"
