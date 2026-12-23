"""Scenario + parity: ScoringService.ts (legacy seven-dimension scorer) vs scoring_service.py.

The Python service runs for real on a throwaway SQLite DB (seeded in a
subprocess so `BUDDY_DATABASE_URL` is set before `buddy` is imported) with a
fake LlmService. The ORIGINAL TS `scoreSession` runs under Node on the same
rows through injected fake repositories / LlmService. Compared:

  * the exact batchCompletion call (system prompt, user prompt bytes,
    response schema, temperature, maxTokens, meta);
  * every alan_track_scores row (dimension, status, scaled score, confidence
    string, summary, evidence / concerns) and every track_score_high_risk flag
    (description text) — TS `create()` args vs rows read back from SQLite;
  * the delete calls (old rows are replaced; risk flags only when needed);
  * the return value.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest

from tests.parity.m5_bridge import ts_run
from tests.parity.ts_bridge import requires_ts

BACKEND = Path(__file__).resolve().parents[2]
TS_MODULE = "server/services/alan/ScoringService"

LONG = "x" * 795 + "😀😀abc"  # astral pair straddles the 800-unit slice

DATA = {
    "claims": [
        {"claimId": "c1", "category": "employment", "importance": "high", "claimText": "Led Kafka migration at Acme"},
        {"claimId": "c2", "category": "education", "importance": "medium", "claimText": "BSc — Universidad Ñ"},
    ],
    "evidence": [
        {"evidenceId": "e1", "direction": "supports", "strength": 4, "claimId": "c1", "snippet": "We cut lag 40%"},
    ],
    "contradictions": [
        {"contradictionId": "k1", "severity": "high", "type": "date_mismatch", "description": "2019 vs 2021"},
    ],
    "turns": [
        {"role": "interviewer", "sequenceNum": 1, "contentText": "Tell me about Acme."},
        {"role": "candidate", "sequenceNum": 2, "contentText": LONG},
        {"role": "candidate", "sequenceNum": 3, "contentText": None},
        {"role": "system", "sequenceNum": 4, "contentText": "  trailing\n"},
    ],
    "nodes": [
        {"nodeId": "n1", "type": "employment", "label": "Acme", "startDate": "2019-01", "endDate": None},
        {"nodeId": "n2", "type": "education", "label": "Uni", "startDate": "2014-09", "endDate": "2018-06"},
    ],
    "issues": [
        {"issueId": "i1", "severity": "medium", "type": "gap", "description": "8-month gap"},
    ],
}

SCORES = [
    {"dimension": "identity_consistency", "status": "verified", "score": 92, "confidence": 0.9, "summary": "ok",
     "top_evidence": ["a"], "top_concerns": []},
    {"dimension": "liveness", "status": "high_risk", "score": 33, "confidence": 0.12345, "summary": "s" * 250,
     "top_evidence": [], "top_concerns": ["c"]},
    {"dimension": "education", "status": "unclear", "score": 19, "confidence": 0.0005, "summary": "low",
     "top_evidence": [], "top_concerns": []},
    {"dimension": "employment", "status": "likely_true", "score": 105, "confidence": 1, "summary": "over",
     "top_evidence": [], "top_concerns": []},
    {"dimension": "timeline_consistency", "status": "inconsistent", "score": 21, "confidence": 0.3335,
     "summary": "edge", "top_evidence": [], "top_concerns": []},
    {"dimension": "role_credibility", "status": "likely_true", "score": 1, "confidence": 0.5, "summary": "😀" * 120,
     "top_evidence": [], "top_concerns": []},
    {"dimension": "communication_clarity", "status": "verified", "score": 0, "confidence": 0.9995,
     "summary": "zero", "top_evidence": [], "top_concerns": []},
]

SCRIPT = textwrap.dedent(
    r'''
    import json, sys, uuid
    from types import SimpleNamespace
    from buddy.db import db_session, init_db
    init_db()
    from sqlalchemy import select
    from buddy.models.buddy import (BuddyClaim, BuddyContradiction, BuddyEvidence, BuddyInterviewSession,
                                  BuddyInterviewTurn, BuddyProfileSnapshot, BuddyRiskFlag, BuddyTimelineIssue,
                                  BuddyTimelineNode, BuddyTrackScore)
    from buddy.services.buddy.llm_service import LlmCompletion
    from buddy.services.buddy.scoring_service import ScoringService

    cfg = json.loads(sys.stdin.read())
    data, scores = cfg["data"], cfg["scores"]
    sid = str(uuid.uuid4())
    other = str(uuid.uuid4())
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum="x")
        s.add(snap); s.flush()
        for x in (sid, other):
            s.add(BuddyInterviewSession(id=x, user_id=1, profile_snapshot_id=snap.id, submit_id=1,
                                       track_challenge_id=1, status="processing"))
        s.flush()
        for c in data["claims"]:
            s.add(BuddyClaim(session_id=sid, claim_id=c["claimId"], category=c["category"], subtype="x",
                            claim_text=c["claimText"], normalized={}, source_origin="resume",
                            importance=c["importance"]))
        for e in data["evidence"]:
            s.add(BuddyEvidence(session_id=sid, evidence_id=e["evidenceId"], claim_id=e["claimId"],
                               source_type="transcript", snippet=e["snippet"], direction=e["direction"],
                               strength=e["strength"]))
        for k in data["contradictions"]:
            s.add(BuddyContradiction(session_id=sid, contradiction_id=k["contradictionId"], related_claim_ids=[],
                                    type=k["type"], severity=k["severity"], description=k["description"],
                                    sources=[]))
        for t in data["turns"]:
            s.add(BuddyInterviewTurn(session_id=sid, sequence_num=t["sequenceNum"], role=t["role"],
                                    content_text=t["contentText"]))
        for n in data["nodes"]:
            s.add(BuddyTimelineNode(session_id=sid, node_id=n["nodeId"], type=n["type"], label=n["label"],
                                   start_date=n["startDate"], end_date=n["endDate"]))
        for i in data["issues"]:
            s.add(BuddyTimelineIssue(session_id=sid, issue_id=i["issueId"], type=i["type"], severity=i["severity"],
                                    description=i["description"], related_node_ids=[]))
        # pre-existing rows: this session's must be replaced, the other session's kept
        for x in (sid, other):
            s.add(BuddyTrackScore(session_id=x, dimension="education", status="unclear", score=3, confidence=0.5,
                                 summary="old", top_evidence=[], top_concerns=[]))
            s.add(BuddyRiskFlag(session_id=x, flag="track_score_high_risk", severity="high", description="old"))
            s.add(BuddyRiskFlag(session_id=x, flag="other_flag", severity="low", description="keep"))

    calls = []
    def batch_completion(system, user, schema, temperature=None, max_tokens=None, meta=None):
        calls.append({"system": system, "user": user, "schema": schema, "temperature": temperature,
                      "maxTokens": max_tokens, "meta": {"sessionId": meta.sessionId, "callType": meta.callType}})
        return LlmCompletion(data={"scores": scores}, latencyMs=5, tokens=9)

    svc = ScoringService(llm=SimpleNamespace(batch_completion=batch_completion))
    ret = svc.score_session(sid)

    def dump(x):
        with db_session() as s:
            ts = [dict(dimension=r.dimension, status=r.status, score=float(r.score), confidence=str(r.confidence),
                       summary=r.summary, topEvidence=r.top_evidence, topConcerns=r.top_concerns)
                  for r in s.scalars(select(BuddyTrackScore).where(BuddyTrackScore.session_id == x)
                                     .order_by(BuddyTrackScore.created_at, BuddyTrackScore.id)).all()]
            rf = [dict(flag=r.flag, severity=r.severity, description=r.description)
                  for r in s.scalars(select(BuddyRiskFlag).where(BuddyRiskFlag.session_id == x)).all()]
        return {"trackScores": ts, "riskFlags": rf}

    print(json.dumps({"ret": ret, "calls": calls, "mine": dump(sid), "other": dump(other)}))
    '''
)


def _run_python(tmp_path: Path, scores: list) -> dict:
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'scoring.db'}", "PYTHONPATH": str(BACKEND),
           "BUDDY_SKIP_SEED": "1"}
    proc = subprocess.run([sys.executable, "-c", SCRIPT], input=json.dumps({"data": DATA, "scores": scores}),
                          capture_output=True, text=True, cwd=BACKEND, env=env)
    assert proc.returncode == 0, proc.stderr[-4000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _run_ts(scores: list) -> dict:
    fakes = {
        "claimRepo": {"findBySession": DATA["claims"]},
        "evidenceRepo": {"findBySession": DATA["evidence"]},
        "contradictionRepo": {"findBySession": DATA["contradictions"]},
        "turnRepo": {"findBySession": DATA["turns"]},
        "timelineNodeRepo": {"findBySession": DATA["nodes"]},
        "timelineIssueRepo": {"findBySession": DATA["issues"]},
        "trackScoreRepo": {"delete": None, "create": "__echo__", "save": None},
        "riskFlagRepo": {"delete": None, "create": "__echo__", "save": None},
        "llm": {"batchCompletion": {"data": {"scores": scores}, "latencyMs": 5, "tokens": 9}},
    }
    out = ts_run(TS_MODULE, "proto:ScoringService.scoreSession", [{"args": ["SID"], "setup": {"fakes": fakes}}])[0]
    assert "__error__" not in out, out
    return out


@requires_ts
@pytest.mark.parametrize("scores", [SCORES, [], SCORES[:1], [dict(SCORES[2], status="verified")]])
def test_scoring_service_matches_typescript(tmp_path, scores):
    py = _run_python(tmp_path, scores)
    ts = _run_ts(scores)
    calls = ts["brainCalls"]

    # return value
    assert py["ret"] == ts["value"]

    # the LLM call: prompts byte-identical, schema / options identical
    (llm_call,) = [c for c in calls if c["fake"] == "llm"]
    system, user, schema, opts = llm_call["args"]
    (pc,) = py["calls"]
    assert pc["system"] == system
    assert pc["user"] == user
    assert pc["schema"] == schema
    assert pc["temperature"] == opts["temperature"] and pc["maxTokens"] == opts["maxTokens"]
    assert pc["meta"] == {"sessionId": pc["meta"]["sessionId"], "callType": opts["meta"]["callType"]}

    # track scores: TS create() args == rows persisted by Python (same order)
    ts_rows = [c["args"][0] for c in calls if c["fake"] == "trackScoreRepo" and c["method"] == "create"]
    expected = [
        dict(dimension=r["dimension"], status=r["status"], score=float(r["score"]), confidence=r["confidence"],
             summary=r["summary"], topEvidence=r["topEvidence"], topConcerns=r["topConcerns"])
        for r in ts_rows
    ]
    got = py["mine"]["trackScores"]
    assert len(got) == len(expected)
    key = lambda r: r["dimension"]  # noqa: E731 — created_at ties: compare as sets keyed by dimension
    for g_, e_ in zip(sorted(got, key=key), sorted(expected, key=key)):
        assert g_ == e_
        assert Decimal(g_["confidence"]) == Decimal(e_["confidence"])

    # risk flags
    ts_flags = [c["args"][0] for c in calls if c["fake"] == "riskFlagRepo" and c["method"] == "create"]
    ts_flag_deleted = any(c["fake"] == "riskFlagRepo" and c["method"] == "delete" for c in calls)
    py_flags = py["mine"]["riskFlags"]
    expected_flags = [dict(flag=f["flag"], severity=f["severity"], description=f["description"]) for f in ts_flags]
    keep = [{"flag": "other_flag", "severity": "low", "description": "keep"}]
    if ts_flag_deleted:
        assert sorted(py_flags, key=json.dumps) == sorted(keep + expected_flags, key=json.dumps)
    else:
        assert sorted(py_flags, key=json.dumps) == sorted(
            keep + [{"flag": "track_score_high_risk", "severity": "high", "description": "old"}], key=json.dumps)

    # the other session is untouched
    assert py["other"]["trackScores"][0]["summary"] == "old"
    assert len(py["other"]["riskFlags"]) == 2
    # track-score delete always happens (even for an empty score list)
    assert any(c["fake"] == "trackScoreRepo" and c["method"] == "delete" for c in calls)
    if not scores:
        assert py["mine"]["trackScores"] == []
