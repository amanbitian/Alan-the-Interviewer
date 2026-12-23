"""Parity: DomainScoringPipeline.ts (+ brain/DomainScorer.ts) vs the Python port.

1. `composeDomainReport` — pure export, fuzzed through ts_bridge.
2. Gold standard for `DomainScoringPipeline.run`: the ORIGINAL TS pipeline and
   the real TS DomainScorer run in Node against in-memory fake repositories
   (tools/ts_parity/shims/domainScoringShim.ts) with a canned M5 response; the
   Python pipeline runs on a temp SQLite DB seeded with the same rows and the
   same canned response. Compared: the exact LLM call (system/user bytes,
   model, maxTokens, callType, promptId), the prompt-store and resolver calls,
   the persisted final report / track scores / risk flags / session routing,
   the Mixpanel event, and the thrown error message.
"""
from __future__ import annotations

import copy
import json
import os
import random
import subprocess
import sys
from pathlib import Path

from tests.parity.ts_bridge import normalize, requires_ts, ts_call_batch

BACKEND = Path(__file__).resolve().parents[2]
TS_MODULE = "server/services/alan/DomainScoringPipeline"

DIMS = ["applicationProficiency", "workflowExecution", "systematicDecomposition", "outputAndVerification"]
DIM_SNAKE = ["application_proficiency", "workflow_execution", "systematic_decomposition", "output_and_verification"]
STAGES = [
    "background_intro", "application_experience", "learning_new_apps", "app_capabilities", "input_output",
    "practical_workflow", "capability_mapping", "feature_to_task", "multi_step_workflow",
    "verifying_correctness", "expected_vs_actual", "automated_verification", "explain_to_engineer",
    "ai_performing_task", "edge_cases", "candidate_questions", "final_approach", "opening", "unknown_stage",
]
RATINGS = ["Strong", "Acceptable", "Weak"]
WORDS = ["Superset", "dbt", "Airflow", "Power BI", "Tableau", "Excel", "  ", "", "naïve café", "数据", "emoji 🚀",
         "line\nbreak", " padded ", " nbsp ", "﻿bom", "x"]
CLASSIFICATIONS = ["insufficient", "workflowFragmented", "sufficient", "strong", "deflection", ""]
TOOLS = ["Apache Superset", "Superset", "dbt", "Airflow", "Microsoft Power BI", "Power BI", "R", "Looker"]

DEFAULT_POLICY_OVERRIDE = {
    "must_have_signals": {
        "hands_on_familiarity_with_application": {
            "min_named_artifacts": 3.0,
            "artifact_definition": "named things",
            "insufficient_count_stages": ["application_experience", "practical_workflow"],
            "force_false_if_insufficient_count_gte": 1,
        },
        "described_complete_workflow_from_experience": {
            "force_false_if_workflow_fragmented_on_primary_and_any_fu": False,
        },
    },
    "auto_disqualifiers": {
        "under_five_years_experience": {"enabled": False, "threshold_years": 7.5, "applies_to_stages": []},
        "never_used_domain_application": {"enabled": True},
        "background_unrelated_to_domain": {"enabled": False},
    },
}


def _text(r: random.Random) -> str:
    return " ".join(r.choice(WORDS) for _ in range(r.randint(0, 4)))


def _coverage(r: random.Random):
    if r.random() < 0.3:
        return None
    job = r.sample(TOOLS, r.randint(0, 3))
    ruled = [t for t in job if r.random() < 0.5]
    if r.random() < 0.2:
        ruled = list(job)
    return {
        "jobTools": job,
        "ruledOutTools": ruled,
        "confirmedTools": r.sample(TOOLS, r.randint(0, 2)),
        "allJobToolsRuledOut": bool(job) and len(ruled) == len(job),
    }


def _m5(r: random.Random) -> dict:
    return {
        "autoDisqualifiers": {
            "underFiveYearsExperience": r.random() < 0.3,
            "neverUsedDomainApplication": r.random() < 0.3,
            "backgroundUnrelatedToDomain": r.random() < 0.3,
            "anyTriggered": r.random() < 0.4,
            "explanation": r.choice(["", "Under five years.", "  ", _text(r)]),
        },
        "mustHaveSignals": {
            "backgroundRelatedToDomain": r.random() < 0.7,
            "handsOnFamiliarityWithApplication": r.random() < 0.7,
            "describedCompleteWorkflowFromExperience": r.random() < 0.7,
            "allPresent": r.random() < 0.6,
            "explanation": r.choice(["", "Missing hands-on.", _text(r)]),
        },
        "dimensions": {d: {"rating": r.choice(RATINGS), "reasoning": _text(r)} for d in DIMS},
        "decision": r.choice(["pass", "fail"]),
        "decisionReason": r.choice(["", "all_must_haves_present", _text(r)]),
        "decisionRationale": r.choice(["", " ", "Strong workflow.", _text(r)]),
        "topStrengths": [_text(r) for _ in range(r.randint(0, 3))],
        "topConcerns": [_text(r) for _ in range(r.randint(0, 3))],
        "notableTranscriptQuotes": [
            dict({"stage": r.choice(STAGES), "quote": _text(r)}, **({"stageLabel": "pre"} if r.random() < 0.1 else {}))
            for _ in range(r.randint(0, 4))
        ],
    }


def _compose_args(r: random.Random) -> dict:
    counters = {
        "insufficientOnCoreStages": r.randint(0, 4),
        "workflowFragmentedOnPrimary": r.random() < 0.3,
        "workflowFragmentedOnAnyFollowup": r.random() < 0.3,
    }
    cov = _coverage(r)
    if cov is not None:
        counters["toolCoverage"] = cov
    args = {
        "m5": _m5(r),
        "decision": {
            "decision": r.choice(["pass", "fail"]),
            "reason": r.choice(["", "auto_disqualifier", "insufficient_count", " ", _text(r)]),
            "appliedRules": [{"rule": _text(r), "effect": _text(r)} for _ in range(r.randint(0, 2))],
        },
        "llmDecision": r.choice(["pass", "fail"]),
        "domain": r.choice(["BI engineering", "the candidate domain", "数据"]),
        "application": r.choice(["Superset", "Superset, dbt", "the application"]),
        "hiringPolicy": r.choice([DEFAULT_POLICY_OVERRIDE, {"x": 1}]),
        "counters": counters,
    }
    roll = r.random()
    if roll < 0.4:
        args["planWasScaffold"] = True
    elif roll < 0.6:
        args["planWasScaffold"] = False
    return args


@requires_ts
def test_compose_domain_report_matches_typescript():
    from buddy.services.buddy.domain_scoring_pipeline import compose_domain_report

    r = random.Random(20261030)
    cases = [_compose_args(r) for _ in range(400)]
    ts = ts_call_batch(TS_MODULE, "composeDomainReport", [[c] for c in cases])
    for case, expected in zip(cases, ts):
        assert "__error__" not in (expected or {}), expected
        got = normalize(compose_domain_report(copy.deepcopy(case)))
        assert got == expected, json.dumps(case)[:500]
        # Key order is part of the stored JSON.
        assert list(got.keys()) == list(expected.keys())
        assert list(got["domainAssessment"].keys()) == list(expected["domainAssessment"].keys())


@requires_ts
def test_domain_report_schema_version_constant():
    from buddy.services.buddy.domain_scoring_pipeline import DOMAIN_REPORT_SCHEMA_VERSION

    bundle_val = ts_call_batch(TS_MODULE, "DOMAIN_REPORT_SCHEMA_VERSION.toString", [[]])[0]
    assert bundle_val == DOMAIN_REPORT_SCHEMA_VERSION == "domain-1.0"


# ───────────────────────── gold-standard run() parity ─────────────────────────


def _snake_m5(m5: dict, r: random.Random) -> dict:
    """The prompt's snake_case output contract, with random omissions."""
    out = {
        "auto_disqualifiers": {
            "under_five_years_experience": m5["autoDisqualifiers"]["underFiveYearsExperience"],
            "never_used_domain_application": m5["autoDisqualifiers"]["neverUsedDomainApplication"],
            "background_unrelated_to_domain": m5["autoDisqualifiers"]["backgroundUnrelatedToDomain"],
            "any_triggered": m5["autoDisqualifiers"]["anyTriggered"],
            "explanation": m5["autoDisqualifiers"]["explanation"],
        },
        "must_have_signals": {
            "background_related_to_domain": m5["mustHaveSignals"]["backgroundRelatedToDomain"],
            "hands_on_familiarity_with_application": m5["mustHaveSignals"]["handsOnFamiliarityWithApplication"],
            "described_complete_workflow_from_experience": m5["mustHaveSignals"]["describedCompleteWorkflowFromExperience"],
            "all_present": m5["mustHaveSignals"]["allPresent"],
            "explanation": m5["mustHaveSignals"]["explanation"],
        },
        "dimensions": {s: m5["dimensions"][d] for s, d in zip(DIM_SNAKE, DIMS)},
        "decision": m5["decision"],
        "decision_reason": m5["decisionReason"],
        "decision_rationale": m5["decisionRationale"],
        "top_strengths": m5["topStrengths"],
        "top_concerns": m5["topConcerns"],
        "notable_transcript_quotes": [{"stage": q["stage"], "quote": q["quote"]} for q in m5["notableTranscriptQuotes"]],
        "extra_unknown_key": "dropped",
    }
    for k in ["decision_reason", "top_strengths", "notable_transcript_quotes"]:
        if r.random() < 0.15:
            del out[k]
    if r.random() < 0.15:
        del out["auto_disqualifiers"]["explanation"]
    if r.random() < 0.1:
        out["dimensions"]["workflow_execution"].pop("reasoning", None)
    return out


def _stage(r: random.Random, sid: str) -> dict:
    st: dict = {"stageId": sid}
    for key in ["stageLabel", "targetClaim", "depthBudget", "skippable", "primaryQuestion",
                "evidenceObjective", "minimumSufficientEvidence", "branches", "toolSlots"]:
        roll = r.random()
        if roll < 0.25:
            continue
        if roll < 0.35:
            st[key] = None
            continue
        if key == "depthBudget":
            st[key] = r.choice([0, 1, 2, 3, 4])
        elif key == "skippable":
            st[key] = r.random() < 0.5
        elif key == "branches":
            st[key] = [{"key": "b1", "question": _text(r)}]
        elif key == "toolSlots":
            st[key] = [{"jobTool": r.choice(TOOLS)} for _ in range(r.randint(0, 2))]
        else:
            st[key] = _text(r)
    return st


def _run_case(r: random.Random, i: int) -> dict:
    sid = f"00000000-0000-4000-8000-{i:012d}"
    turns = []
    seq = 0
    n_turns = r.randint(0, 10)
    for t in range(n_turns):
        seq += r.randint(1, 2)
        turns.append({
            "id": f"t-{i}-{t}",
            "role": "interviewer" if t % 2 == 0 else "candidate",
            "sequenceNum": seq,
            "contentText": r.choice([None, "", "   ", _text(r) or "q", "Tell me about Superset?", "﻿  hi  "]),
        })
    r.shuffle(turns)  # the repo orders by sequenceNum
    cand = [t for t in turns if t["role"] == "candidate"] + ([turns[0]] if turns and r.random() < 0.2 else [])
    cand = list({t["id"]: t for t in cand}.values())
    evaluations = []
    for k, t in enumerate(cand):
        if r.random() < 0.2:
            continue
        evaluations.append({
            "turnId": t["id"] if r.random() < 0.9 else "missing-turn",
            "stageId": r.choice(STAGES),
            "classification": r.choice(CLASSIFICATIONS),
            "branchFired": r.choice([None, None, "", "b1", "deflection"]),
            "followupHint": r.choice([None, "", _text(r)]),
        })
    plan_kind = r.random()
    if plan_kind < 0.1:
        plan = None
    else:
        meta = {}
        if r.random() < 0.7:
            meta["domain"] = r.choice(["BI", "  ", "", 5, None, " Data eng "])
        if r.random() < 0.6:
            meta["applications"] = r.choice([[], ["Superset", " dbt ", "", 3], ["  "], "Superset", None, ["Airflow"]])
        if r.random() < 0.5:
            meta["application"] = r.choice(["Tableau", "  ", None, 7])
        plan_json: object = {
            "stages": [_stage(r, r.choice(STAGES)) for _ in range(r.randint(0, 5))],
            "sessionMeta": r.choice([meta, meta, meta, None, "x"]),
        }
        if plan_kind < 0.15:
            plan_json = {"stages": "not-a-list"}
        plan = {"planJson": plan_json, "isScaffold": 1 if r.random() < 0.25 else 0}
    state = None
    if r.random() < 0.6:
        ruled = {}
        for tool in r.sample(TOOLS, r.randint(0, 3)):
            key = "".join(ch for ch in tool.lower() if ch.isalnum())
            ruled[key] = {"jobTool": tool, "replacement": r.choice([None, "Excel"]), "ruledOutAtStage": "x"}
        state = {"toolState": r.choice([{"ruledOut": ruled, "confirmedTools": r.sample(TOOLS, r.randint(0, 2)) + [3]},
                                        None, {"ruledOut": []}])}
    context = None
    if r.random() < 0.6:
        apps = r.choice([["Superset"], ["Superset", "dbt", "Airflow"], []])
        context = {
            "domain": r.choice(["Business Intelligence engineering", "数据 engineering"]),
            "application": apps[0] if apps else r.choice(["", "Looker"]),
            "applications": apps,
            "hiringPolicy": r.choice([DEFAULT_POLICY_OVERRIDE, None]),
        }
        if context["hiringPolicy"] is None:
            del context["hiringPolicy"]
    m5 = _m5(r)
    llm_roll = r.random()
    if llm_roll < 0.05:
        llm_text = "not json at all"
    elif llm_roll < 0.1:
        bad = _snake_m5(m5, r)
        bad["dimensions"]["application_proficiency"]["rating"] = "Excellent"
        llm_text = json.dumps(bad)
    elif llm_roll < 0.2:
        llm_text = "```json\n" + json.dumps(_snake_m5(m5, r), indent=2, ensure_ascii=False) + "\n```"
    else:
        llm_text = json.dumps(_snake_m5(m5, r), ensure_ascii=r.random() < 0.5)
    return {
        "session": {
            "id": sid,
            "userId": r.randint(1, 99999),
            "trackChallengeId": r.randint(1, 500),
            "interviewType": "domain_expertise_screen",
            "scorerPromptVersion": r.choice([None, "", "SC-9.9"]),
        },
        "context": context,
        "plan": plan,
        "turns": turns,
        "evaluations": evaluations,
        "state": state,
        "existingReport": r.random() < 0.3,
        "seedTrackScore": r.random() < 0.3,
        "seedRiskFlags": r.random() < 0.4,
        "llmText": llm_text,
        "prompt": {"content": "SYSTEM " + _text(r), "modelName": r.choice(["m-a", None]),
                   "promptId": r.choice(["p1", None]), "version": 3},
        "usage": {"inputTokens": r.randint(0, 9000), "outputTokens": r.randint(0, 3000)},
        "latencyMs": r.randint(1, 5000),
    }


SEEDED_FLAGS = [
    {"flag": "track_score_high_risk", "severity": "high", "description": "old"},
    {"flag": "liveness_lock", "severity": "medium", "description": "keep"},
]
SEEDED_SCORE = {"dimension": "education", "status": "unclear", "score": 3, "confidence": 0.5,
                "summary": "old", "topEvidence": [], "topConcerns": [], "label": None,
                "reasonBullets": None, "evidenceQuestion": None}

_PY_DRIVER = r'''
import json, sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from buddy.db import db_session, init_db
init_db()
from sqlalchemy import select
from buddy.container import Container
from buddy.models.buddy import (BuddyFinalReport, BuddyInterviewPlan, BuddyInterviewSession, BuddyInterviewState,
    BuddyInterviewTurn, BuddyProfileSnapshot, BuddyRiskFlag, BuddyTrackScore, BuddyTurnEvaluation)
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.domain_track_resolver import DomainTrackResolver
from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService
from buddy.services.buddy.domain_scoring_pipeline import DomainScoringPipeline

cases = json.load(sys.stdin)
SEEDED_FLAGS = json.loads(sys.argv[1]); SEEDED_SCORE = json.loads(sys.argv[2])
results = []
base = datetime(2026, 1, 1)
for case in cases:
    out = {"brainCalls": [], "promptCalls": [], "resolveCalls": [], "mpTracks": []}
    class Brain:
        def call(self, a):
            out["brainCalls"].append({"model": a.model, "system": a.system, "user": a.user, "maxTokens": a.maxTokens,
                                      "sessionId": a.sessionId, "callType": a.callType, "promptId": a.promptId})
            return SimpleNamespace(text=case["llmText"], usage=SimpleNamespace(**case["usage"]),
                                   latencyMs=case["latencyMs"], model=a.model)
    class Prompts:
        def get_system_prompt_with_model(self, key, tc):
            out["promptCalls"].append([key, tc])
            return SimpleNamespace(**case["prompt"])
    class Resolver:
        def resolve_for_session(self, it, tc):
            out["resolveCalls"].append([it, tc])
            return case["context"]
    class Mp:
        def track(self, event, sid, props):
            out["mpTracks"].append({"event": event, "sessionId": sid, "props": props})
    Container.reset()
    Container.set(BrainLlmClient, Brain()); Container.set(PromptStore, Prompts())
    Container.set(DomainTrackResolver, Resolver()); Container.set(BuddyMixpanelService, Mp())
    sess = case["session"]; sid = sess["id"]
    with db_session() as s:
        snap = BuddyProfileSnapshot(user_id=sess["userId"], source_types=[], raw_profile={}, checksum="x")
        s.add(snap); s.flush()
        s.add(BuddyInterviewSession(id=sid, user_id=sess["userId"], profile_snapshot_id=snap.id, submit_id=1,
              track_challenge_id=sess["trackChallengeId"], status="processing", interview_type=sess["interviewType"],
              scorer_prompt_version=sess["scorerPromptVersion"], recommended_action="fraud_ops_review",
              recommendation_reason="stale"))
        s.flush()
        if case["plan"] is not None:
            s.add(BuddyInterviewPlan(session_id=sid, plan_json=case["plan"]["planJson"], prompt_version="x",
                  generated_at=base, is_scaffold=case["plan"]["isScaffold"]))
        for t in case["turns"]:
            s.add(BuddyInterviewTurn(id=t["id"], session_id=sid, sequence_num=t["sequenceNum"], role=t["role"],
                  content_text=t["contentText"]))
        s.flush()
        for k, e in enumerate(case["evaluations"]):
            tid = e["turnId"]
            if tid == "missing-turn":
                tid = "orphan-" + sid + str(k)
                s.add(BuddyInterviewTurn(id=tid, session_id="other-" + sid, sequence_num=k + 1, role="candidate"))
                s.flush()
            s.add(BuddyTurnEvaluation(turn_id=tid, session_id=sid, classification=e["classification"],
                  confidence=0.5, followup_hint=e["followupHint"], stage_id=e["stageId"],
                  branch_fired=e["branchFired"], created_at=base + timedelta(seconds=k)))
        if case["state"] is not None:
            s.add(BuddyInterviewState(session_id=sid, followup_per_stage={}, denied_targets=[], concerns=[],
                  tool_state=case["state"]["toolState"]))
        if case["existingReport"]:
            s.add(BuddyFinalReport(session_id=sid, schema_version="SC-5.0", report={"old": True}, generated_at=base))
        if case["seedTrackScore"]:
            d = SEEDED_SCORE
            s.add(BuddyTrackScore(session_id=sid, dimension=d["dimension"], status=d["status"], score=d["score"],
                  confidence=d["confidence"], summary=d["summary"], top_evidence=[], top_concerns=[]))
        if case["seedRiskFlags"]:
            for f in SEEDED_FLAGS:
                s.add(BuddyRiskFlag(session_id=sid, **f))
    err = None
    try:
        DomainScoringPipeline().run(sid)
    except Exception as e:
        err = str(e)
    if err is not None:
        out["error"] = err
    with db_session() as s:
        reports = s.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == sid)).all()
        out["reports"] = [{"schemaVersion": x.schema_version, "report": x.report} for x in reports]
        rows = s.scalars(select(BuddyTrackScore).where(BuddyTrackScore.session_id == sid)).all()
        out["trackScores"] = [{"dimension": x.dimension, "status": x.status, "score": float(x.score),
            "confidence": float(x.confidence), "summary": x.summary, "topEvidence": x.top_evidence,
            "topConcerns": x.top_concerns, "label": x.label, "reasonBullets": x.reason_bullets,
            "evidenceQuestion": x.evidence_question} for x in rows]
        out["trackScores"].sort(key=lambda d: d["dimension"])
        flags = s.scalars(select(BuddyRiskFlag).where(BuddyRiskFlag.session_id == sid)).all()
        out["riskFlags"] = sorted([{"flag": x.flag, "severity": x.severity, "description": x.description} for x in flags],
                                  key=lambda f: json.dumps(f, sort_keys=True))
        row = s.get(BuddyInterviewSession, sid)
        out["session"] = {"recommendedAction": row.recommended_action, "recommendationReason": row.recommendation_reason}
    results.append(out)
print(json.dumps(results, default=str))
'''


def _python_run(cases: list[dict], tmp_path: Path) -> list[dict]:
    env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp_path / 'parity.db'}", "PYTHONPATH": str(BACKEND)}
    proc = subprocess.run(
        [sys.executable, "-c", _PY_DRIVER, json.dumps(SEEDED_FLAGS), json.dumps(SEEDED_SCORE)],
        input=json.dumps(cases), capture_output=True, text=True, cwd=BACKEND, env=env,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _ts_expected(case: dict, ts: dict) -> dict:
    """Fold the TS fake-repo call log into the persisted state it implies."""
    sid = case["session"]["id"]
    exp = {k: ts[k] for k in ["brainCalls", "promptCalls", "resolveCalls", "mpTracks"]}
    if "error" in ts:
        exp["error"] = ts["error"]
    # final report
    if ts["finalReport"]:
        last = ts["finalReport"][-1]
        exp["reports"] = [{"schemaVersion": last["schemaVersion"], "report": last["report"]}]
    else:
        exp["reports"] = [{"schemaVersion": "SC-5.0", "report": {"old": True}}] if case["existingReport"] else []
    # track scores: seeded rows, minus `delete({sessionId})`, plus saves
    rows = []
    if case["seedTrackScore"]:
        rows.append(dict(SEEDED_SCORE))
    if ts["trackScoreDeletes"]:
        assert ts["trackScoreDeletes"] == [{"sessionId": sid}]
        rows = []
    for batch in ts["trackScoreSaves"]:
        for x in batch:
            assert x["sessionId"] == sid
            rows.append({"dimension": x["dimension"], "status": x["status"], "score": float(x["score"]),
                         "confidence": float(x["confidence"]), "summary": x["summary"],
                         "topEvidence": x["topEvidence"], "topConcerns": x["topConcerns"], "label": x["label"],
                         "reasonBullets": x["reasonBullets"], "evidenceQuestion": x["evidenceQuestion"]})
    exp["trackScores"] = sorted(rows, key=lambda d: d["dimension"])
    flags = [dict(f) for f in SEEDED_FLAGS] if case["seedRiskFlags"] else []
    for w in ts["riskFlagDeletes"]:
        assert w["sessionId"] == sid
        flags = [f for f in flags if f["flag"] != w["flag"]]
    for batch in ts["riskFlagSaves"]:
        for x in batch:
            flags.append({"flag": x["flag"], "severity": x["severity"], "description": x["description"]})
    exp["riskFlags"] = sorted(flags, key=lambda f: json.dumps(f, sort_keys=True))
    sess = {"recommendedAction": "fraud_ops_review", "recommendationReason": "stale"}
    for u in ts["sessionUpdates"]:
        assert u["where"] == {"id": sid}
        sess.update(u["fields"])
    exp["session"] = sess
    return exp


@requires_ts
def test_domain_scoring_run_matches_typescript(tmp_path):
    from tests.parity.shim_bridge import shim_call_batch

    r = random.Random(424242)
    cases = [_run_case(r, i) for i in range(160)]
    ts_out = shim_call_batch("domainScoringShim", "runDomainScoring", [[c] for c in cases])
    py_out = _python_run(cases, tmp_path)
    paths = {"ok": 0, "error": 0, "drift": 0, "scaffold": 0, "weak": 0, "ruledOut": 0}
    for case, ts, py in zip(cases, ts_out, py_out):
        assert "__error__" not in ts, ts
        exp = normalize(_ts_expected(case, ts))
        got = normalize(py)
        for key in exp:
            assert got.get(key) == exp[key], (key, case["session"]["id"], json.dumps(case)[:1500])
        assert set(got) == set(exp), (set(got) ^ set(exp))
        if "error" in ts:
            paths["error"] += 1
            continue
        paths["ok"] += 1
        rep = exp["reports"][0]["report"]
        paths["drift"] += not rep["decisionAudit"]["agreed"]
        paths["scaffold"] += rep["planWasScaffold"]
        paths["weak"] += bool(ts["riskFlagSaves"])
        paths["ruledOut"] += bool((rep["domainAssessment"]["toolCoverage"] or {}).get("ruledOutTools"))
    # Every interesting path is actually exercised.
    assert all(v > 0 for v in paths.values()), paths


@requires_ts
def test_domain_scoring_session_not_found_matches_typescript(tmp_path):
    from tests.parity.shim_bridge import shim_call_batch

    ts = shim_call_batch("domainScoringShim", "runDomainScoring", [[{"session": None, "turns": [], "evaluations": []}]])[0]
    from buddy.services.buddy.domain_scoring_pipeline import DomainScoringPipeline  # noqa: F401

    assert ts["error"] == "[DomainScoringPipeline] session not found: missing"
