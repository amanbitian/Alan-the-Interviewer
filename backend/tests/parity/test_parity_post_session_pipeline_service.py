"""Parity: PostSessionPipelineService.ts vs post_session_pipeline_service.py.

The ORIGINAL TS class runs in Node (tools/ts_parity/shims/postSessionShim.ts)
over a small in-memory state with scripted collaborators; the Python service
runs on a temp SQLite DB seeded with the same state and the same scripted
collaborators (`Container.set`). Compared per case: the ordered call log
(Mixpanel, rescore reset, each pipeline step, Dyte, status updates, audit
entries, enqueues), the metric records (outcome + failing step), the thrown
error message, and the final persisted state (status, routing, evidence /
track-score / report / summary / risk-flag rows). Covers every step-skip
condition, the domain/general split, the rescore reset (including a failure
inside the @Transactional reset rolling everything back), failures at every
step, and `enqueueRescoreForTargets`.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from pathlib import Path

from tests.parity.ts_bridge import normalize, requires_ts

BACKEND = Path(__file__).resolve().parents[2]
DOMAIN = "domain_expertise_screen"
FAIL_POINTS = [None, None, None, "evidence", "scoring", "routing", "report", "summary", "dyte",
               "reset:track_scores", "reset:final_report", "reset:summary", "reset:risk_flags",
               "reset:risk_flags_semantic", "reset:session_reset"]
FLAGS = ["track_score_high_risk", "liveness_lock", "location_mismatch", "refusal_or_evasion", "other_flag"]


def _run_case(r: random.Random, i: int) -> dict:
    sid = f"11111111-0000-4000-8000-{i:012d}"
    missing = r.random() < 0.04
    state = {
        "session": None if missing else {
            "id": sid,
            "status": r.choice(["processing", "completed", "failed"]),
            "interviewType": r.choice([DOMAIN, None, "fraud_screen"]),
            "dyteMeetingId": r.choice([None, "", "local-meeting-1"]),
            "recommendedAction": r.choice([None, None, "followup_interview"]),
            "recommendationReason": r.choice([None, "why"]),
        },
        "evidence": r.choice([0, 0, 3]),
        "trackScores": r.choice([0, 0, 5]),
        "report": r.random() < 0.3,
        "summary": r.random() < 0.3,
        "riskFlags": sorted(r.sample(FLAGS, r.randint(0, 4))),
    }
    run_args = r.choice([[], [{}], [{"rescore": False}], [{"rescore": True}], [{"rescore": True}]])
    return {
        "method": "run",
        "sessionId": sid,
        "state": state,
        "runArgs": run_args,
        "scoring": {
            "writesScores": r.random() < 0.8,
            "writesReport": r.random() < 0.6,
            "setsAction": r.choice([None, "proceed_to_next_stage", "recruiter_review"]),
            "writesFlags": r.choice([[], ["track_score_high_risk"], ["location_mismatch"]]),
        },
        "routingSetsAction": r.random() < 0.7,
        "failAt": r.choice(FAIL_POINTS),
        "errorMessage": r.choice(["boom", "", "M5 schema validation failed"]),
    }


def _reset_case(r: random.Random, i: int) -> dict:
    case = _run_case(r, 10_000 + i)
    case["method"] = "reset"
    case["failAt"] = r.choice([None, None, "reset:track_scores", "reset:summary", "reset:risk_flags_semantic",
                               "reset:session_reset"])
    if case["state"]["session"] is None:
        case["state"]["session"] = {"id": case["sessionId"], "status": "completed", "interviewType": None,
                                    "dyteMeetingId": None, "recommendedAction": "x", "recommendationReason": "y"}
    return case


def _targets_case(r: random.Random, i: int) -> dict:
    base_submit = 1000 + i * 100
    sessions = []
    for k in range(r.randint(0, 5)):
        sessions.append({
            "id": f"22222222-0000-4000-8000-{i:06d}{k:06d}",
            "submitId": base_submit + r.randint(0, 6),
            "status": r.choice(["completed", "failed", "processing", "in_progress", "abandoned"]),
            "recommendedAction": None,
        })
    cid = 50_000 + i
    challenge_submits = {str(cid): sorted(set(base_submit + r.randint(0, 6) for _ in range(r.randint(0, 4))))}
    params: dict = {}
    if r.random() < 0.7:
        params["challengeId"] = r.choice([cid, cid, 99_999_999])
    if r.random() < 0.7:
        params["submitIds"] = [base_submit + r.randint(0, 6) for _ in range(r.randint(0, 4))]
    return {
        "method": "rescoreTargets",
        "sessionId": None,
        "params": params,
        "state": {"session": None, "sessions": sessions, "challengeSubmits": challenge_submits,
                  "evidence": 0, "trackScores": 0, "report": False, "summary": False, "riskFlags": []},
    }


_PY_DRIVER = r'''
import json, sys
from datetime import datetime
from buddy.db import db_session, init_db
init_db()
from sqlalchemy import func, select
from buddy.container import Container
from buddy.models.buddy import (BuddyEvidence, BuddyFinalReport, BuddyInterviewSession, BuddyInterviewSummary,
    BuddyProfileSnapshot, BuddyRiskFlag, BuddyTrackScore)
from buddy.models.platform import Dv2ChallengeSubmit
import buddy.services.buddy.post_session_pipeline_service as pss
from buddy.services.buddy.evidence_extraction_service import EvidenceExtractionService
from buddy.services.buddy.brain_scoring_pipeline import BrainScoringPipeline
from buddy.services.buddy.domain_scoring_pipeline import DomainScoringPipeline
from buddy.services.buddy.routing_engine_service import RoutingEngineService
from buddy.services.buddy.report_assembler_service import ReportAssemblerService
from buddy.services.buddy.interview_summary_service import InterviewSummaryService
from buddy.services.buddy.dyte_service import DyteService
from buddy.services.buddy.audit_log_service import AuditLogService
from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService

cases = json.load(sys.stdin)
results = []

def add_session(s, d, submit_id=1):
    snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum=d["id"])
    s.add(snap); s.flush()
    s.add(BuddyInterviewSession(id=d["id"], user_id=1, profile_snapshot_id=snap.id, submit_id=submit_id,
          track_challenge_id=1, status=d["status"], interview_type=d.get("interviewType"),
          dyte_meeting_id=d.get("dyteMeetingId"), recommended_action=d.get("recommendedAction"),
          recommendation_reason=d.get("recommendationReason")))
    s.flush()

def add_rows(s, sid, n_evidence=0, n_scores=0, report=False, summary=False, flags=()):
    for k in range(n_evidence):
        s.add(BuddyEvidence(session_id=sid, evidence_id=f"e{k}", claim_id="c", source_type="t", snippet="x",
                           direction="supports", strength=1))
    for k in range(n_scores):
        s.add(BuddyTrackScore(session_id=sid, dimension=f"d{k}", status="unclear", score=3, confidence=0.5,
                             summary="x", top_evidence=[], top_concerns=[]))
    if report:
        s.add(BuddyFinalReport(session_id=sid, schema_version="x", report={}, generated_at=datetime(2026, 1, 1)))
    if summary:
        s.add(BuddyInterviewSummary(session_id=sid, summary_data={}, generated_at=datetime(2026, 1, 1)))
    for f in flags:
        s.add(BuddyRiskFlag(session_id=sid, flag=f, severity="high", description="d"))

def read_state(sid):
    with db_session() as s:
        row = s.get(BuddyInterviewSession, sid)
        cnt = lambda m: int(s.scalar(select(func.count()).select_from(m).where(m.session_id == sid)) or 0)
        return {
            "session": None if row is None else {"status": row.status, "recommendedAction": row.recommended_action,
                                                 "recommendationReason": row.recommendation_reason},
            "evidence": cnt(BuddyEvidence), "trackScores": cnt(BuddyTrackScore), "report": cnt(BuddyFinalReport) > 0,
            "summary": cnt(BuddyInterviewSummary) > 0,
            "riskFlags": sorted(s.scalars(select(BuddyRiskFlag.flag).where(BuddyRiskFlag.session_id == sid)).all()),
        }

for case in cases:
    log = []; metrics = []
    sid = case["sessionId"]
    def fail(where, case=case):
        if case.get("failAt") == where:
            raise Exception(case["errorMessage"])
    def scoring(kind, case=case):
        def run(session_id):
            log.append([kind, session_id]); fail("scoring")
            b = case.get("scoring") or {}
            with db_session() as s:
                if b.get("writesScores"):
                    s.execute(BuddyTrackScore.__table__.delete().where(BuddyTrackScore.session_id == session_id))
                    add_rows(s, session_id, n_scores=4)
                if b.get("writesReport") and s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == session_id)).first() is None:
                    add_rows(s, session_id, report=True)
                if b.get("setsAction"):
                    row = s.get(BuddyInterviewSession, session_id)
                    row.recommended_action = b["setsAction"]; row.recommendation_reason = "scored"
                add_rows(s, session_id, flags=b.get("writesFlags") or [])
        return type(kind, (), {"run": staticmethod(run)})()
    class Evidence:
        def extract_evidence(self, session_id):
            log.append(["evidence", session_id]); fail("evidence")
            with db_session() as s:
                add_rows(s, session_id, n_evidence=2)
    class Routing:
        def decide(self, session_id):
            log.append(["routing", session_id]); fail("routing")
            if case.get("routingSetsAction"):
                with db_session() as s:
                    s.get(BuddyInterviewSession, session_id).recommended_action = "recruiter_review"
    class Report:
        def assemble(self, session_id):
            log.append(["report", session_id]); fail("report")
            with db_session() as s:
                add_rows(s, session_id, report=True)
    class Summary:
        def generate(self, session_id):
            log.append(["summary", session_id]); fail("summary")
            with db_session() as s:
                add_rows(s, session_id, summary=True)
    class Dyte:
        def end_meeting(self, mid):
            log.append(["dyte", mid]); fail("dyte")
    class Audit:
        def append(self, *a):
            log.append(["audit", *a])
    class Mp:
        def track(self, event, session_id, props):
            log.append(["mp", event, session_id, list(props.keys())])
    Container.reset()
    for cls, inst in [(EvidenceExtractionService, Evidence()), (BrainScoringPipeline, scoring("brain")),
                      (DomainScoringPipeline, scoring("domain")), (RoutingEngineService, Routing()),
                      (ReportAssemblerService, Report()), (InterviewSummaryService, Summary()),
                      (DyteService, Dyte()), (AuditLogService, Audit()), (BuddyMixpanelService, Mp())]:
        Container.set(cls, inst)
    pss.record_post_session_pipeline = lambda **kw: metrics.append(["recordPostSessionPipeline",
                                                               {k: v for k, v in kw.items() if k != "durationMs"}])
    def fake_enqueue(queue, fn, *args, **kw):
        log.append(["enqueue", queue, {"sessionId": args[0], "rescore": args[1]},
                    {"attempts": kw.get("attempts"), "backoffMs": kw.get("backoff_ms")}])
        return True
    pss.enqueue_job = fake_enqueue

    st = case["state"]
    with db_session() as s:
        if st.get("session"):
            add_session(s, st["session"])
            add_rows(s, sid, st["evidence"], st["trackScores"], st["report"], st["summary"], st["riskFlags"])
        for k, sess in enumerate(st.get("sessions") or []):
            add_session(s, sess, submit_id=sess["submitId"])
        for cid, ids in (st.get("challengeSubmits") or {}).items():
            for sub in ids:
                if s.get(Dv2ChallengeSubmit, sub) is None:
                    s.add(Dv2ChallengeSubmit(submit_id=sub, user_id=1, challenge_id=int(cid)))

    svc = pss.PostSessionPipelineService()
    orig_step = svc._run_reset_step
    def step_wrapper(session_id, step, op, case=case):
        if case.get("failAt") == "reset:" + step:
            def boom():
                raise Exception(case["errorMessage"])
            op = boom
        orig_step(session_id, step, op)
        if step == "session_reset":
            log.append(["update", session_id, {"recommendedAction": None, "recommendationReason": None,
                                               "status": "processing"}])
    svc._run_reset_step = step_wrapper
    orig_reset = svc.reset_derived_artifacts
    def reset_wrapper(session_id):
        n = len(log)
        try:
            orig_reset(session_id)
        except Exception:
            del log[n:]; log.append(["rollback"]); raise
    svc.reset_derived_artifacts = reset_wrapper
    orig_update = svc._update_session
    def update_wrapper(session_id, **fields):
        log.append(["update", session_id, {"status": fields["status"]}] if set(fields) == {"status"} else ["update", session_id, fields])
        orig_update(session_id, **fields)
    svc._update_session = update_wrapper

    error = None
    try:
        if case["method"] == "reset":
            svc.reset_derived_artifacts(sid)
        elif case["method"] == "rescoreTargets":
            log.append(["result", svc.enqueue_rescore_for_targets(case["params"])])
        else:
            svc.run(sid, *case["runArgs"])
    except Exception as e:
        error = str(e)
    out = {"log": log, "metrics": metrics, "error": error}
    if case["method"] == "rescoreTargets":
        with db_session() as s:
            out["sessions"] = sorted([[x["id"], s.get(BuddyInterviewSession, x["id"]).status] for x in st["sessions"]])
    else:
        out["state"] = read_state(sid)
    results.append(out)
print(json.dumps(results, default=str))
'''


def _order_free_targets(log: list) -> list:
    """`enqueueRescoreForTargets` walks sessions in DB order, which the TS does
    not specify (`find({where: {submitId: In(...)}})`); keep each session's
    update→enqueue pair intact but compare the pairs as a set."""
    body = [e for e in log if e[0] != "result"]
    pairs = [body[i:i + 2] for i in range(0, len(body), 2)]
    for pr in pairs:
        assert pr[0][0] == "update" and pr[1][0] == "enqueue" and pr[0][1] == pr[1][2]["sessionId"], pr
    flat = [e for pr in sorted(pairs, key=lambda pr: pr[0][1]) for e in pr]
    for e in log:
        if e[0] == "result":
            e[1]["sessionIds"] = sorted(e[1]["sessionIds"])
            flat.append(e)
    return flat


def _python_run(cases: list[dict], tmp_path: Path) -> list[dict]:
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'pss.db'}", "PYTHONPATH": str(BACKEND)}
    proc = subprocess.run([sys.executable, "-c", _PY_DRIVER], input=json.dumps(cases), capture_output=True,
                          text=True, cwd=BACKEND, env=env)
    assert proc.returncode == 0, proc.stderr[-4000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _ts_comparable(case: dict, ts: dict) -> dict:
    log = []
    for entry in ts["log"]:
        if entry[0] == "enqueue":
            _, name, data, opts = entry
            assert name == "post-session"
            assert opts == {"removeOnComplete": True, "removeOnFail": {"count": 100}, "attempts": 2,
                            "backoff": {"type": "exponential", "delay": 10000}}
            # BullMQ queue name → the local queue constant; the retry policy maps to attempts/backoff_ms.
            entry = ["enqueue", "alan-post-session-job-queue", data, {"attempts": 2, "backoffMs": 10000}]
        log.append(entry)
    out = {"log": log, "metrics": ts["metrics"], "error": ts["error"]}
    st = ts["state"]
    if case["method"] == "rescoreTargets":
        out["sessions"] = sorted([[x["id"], x["status"]] for x in st["sessions"]])
    else:
        sess = st["session"]
        out["state"] = {
            "session": None if sess is None else {k: sess[k] for k in ["status", "recommendedAction", "recommendationReason"]},
            "evidence": st["evidence"] if sess else 0,
            "trackScores": st["trackScores"] if sess else 0,
            "report": st["report"] if sess else False,
            "summary": st["summary"] if sess else False,
            "riskFlags": sorted(st["riskFlags"]) if sess else [],
        }
    return out


@requires_ts
def test_post_session_pipeline_matches_typescript(tmp_path):
    from buddy.queues import BUDDY_POST_SESSION_JOB_QUEUE
    from tests.parity.shim_bridge import shim_call_batch

    r = random.Random(77)
    cases = [_run_case(r, i) for i in range(320)] + [_reset_case(r, i) for i in range(60)] + \
        [_targets_case(r, i) for i in range(80)]
    ts_out = shim_call_batch("postSessionShim", "runPostSession", [[c] for c in cases])
    py_out = _python_run(cases, tmp_path)
    seen = {"fail": set(), "domain": 0, "brain": 0, "rollback": 0, "enqueued": 0, "skipped_scoring": 0}
    for case, ts, py in zip(cases, ts_out, py_out):
        assert "__error__" not in ts, ts
        exp = normalize(_ts_comparable(case, ts))
        for e in exp["log"]:
            if e[0] == "enqueue":
                e[1] = BUDDY_POST_SESSION_JOB_QUEUE
        got = normalize(py)
        if case["method"] == "rescoreTargets":
            got["log"] = _order_free_targets(got["log"])
            exp["log"] = _order_free_targets(exp["log"])
        assert got == exp, json.dumps({"case": case, "ts": exp, "py": got})[:3000]
        kinds = [e[0] for e in exp["log"]]
        if exp["error"] is not None:
            seen["fail"].add(case.get("failAt"))
        seen["domain"] += "domain" in kinds
        seen["brain"] += "brain" in kinds
        seen["rollback"] += "rollback" in kinds
        seen["enqueued"] += "enqueue" in kinds
        seen["skipped_scoring"] += case["method"] == "run" and "brain" not in kinds and "domain" not in kinds
    assert seen["fail"] >= {f for f in FAIL_POINTS if f}, seen
    assert all(seen[k] > 0 for k in ["domain", "brain", "rollback", "enqueued", "skipped_scoring"]), seen
