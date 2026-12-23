"""Python twin of driver.ts `runScenario`: drives the Python BrainOrchestrator
(real ResponseEvaluator / DynamicFollowup, fake LLM + PromptStore) on a real
SQLite database, persisting each turn the way OrchestratorService does.

Run in a subprocess whose `BUDDY_DATABASE_URL` points at a throwaway file
(`buddy.db` binds its engine at import): reads a JSON list of scenarios on
stdin, writes the list of per-step transcripts on stdout.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime
from typing import Any

STATE_KEYS = [
    "sessionId", "stageIdx", "stageState", "pendingBranch", "followupPerStage", "globalFollowupCount",
    "deniedTargets", "concerns", "processLog", "classificationChain", "persistentDeflectionLogged",
    "openingMismatchHandled", "mode", "activeQuestionText", "pendingNextQuestionText",
    "previousQuestionAnswered", "consecutiveMetaCount", "consecutivePauseCount",
    "consecutiveOffTopicCount", "consecutiveProtectedTopicCount", "closingMetaTurns",
    "forceCloseAfterNextAnswer", "recallAwareAckUsed", "priorCandidateMentions", "coveredTopics",
    "toolState", "ackState",
]


def _snake(k: str) -> str:
    return "".join("_" + c.lower() if c.isupper() else c for c in k)


def _scrub(v: Any) -> Any:
    if isinstance(v, list):
        return [_scrub(x) for x in v]
    if isinstance(v, dict):
        return {k: ("<ts>" if k in ("ts", "createdAt") else _scrub(x)) for k, x in v.items()}
    return v


def _clone(v: Any) -> Any:
    return json.loads(json.dumps(v, default=str))


def snapshot_state(state: Any) -> dict:
    out = {}
    for k in STATE_KEYS:
        v = getattr(state, _snake(k))
        if hasattr(v, "value"):
            v = v.value
        out[k] = _scrub(_clone(v))
    return out


def run_scenario(sc: dict) -> list:
    from sqlalchemy import select

    from buddy.db import db_session
    from buddy.models.buddy import BuddyInterviewPlan, BuddyInterviewSession, BuddyInterviewState, BuddyInterviewTurn, BuddyProfileSnapshot
    from buddy.services.buddy.brain.brain_orchestrator import BrainOrchestrator
    from buddy.services.buddy.brain.dynamic_followup import DynamicFollowup
    from buddy.services.buddy.brain.eval_config import EVAL_CONFIG
    from buddy.services.buddy.brain.response_evaluator import ResponseEvaluator
    from tests.parity.ts_orchestrator.py_fakes import FakeBrain, FakePromptStore

    flags = EVAL_CONFIG["feature_flags"]
    prev_deep = flags["deep_followup_enabled"]
    flags["deep_followup_enabled"] = sc["deepMode"]
    sid = sc["sessionId"]
    try:
        with db_session() as s:
            snap = BuddyProfileSnapshot(user_id=1, source_types=[], raw_profile={}, checksum=sid)
            s.add(snap)
            s.flush()
            s.add(
                BuddyInterviewSession(
                    id=sid, user_id=1, profile_snapshot_id=snap.id, submit_id=1,
                    track_challenge_id=sc["trackChallengeId"], status="in_progress",
                    device_metadata=sc.get("deviceMetadata"),
                )
            )
            s.flush()
            if not sc.get("noPlan"):
                s.add(BuddyInterviewPlan(session_id=sid, plan_json=sc["plan"], prompt_version="test", generated_at=datetime.utcnow()))
            if sc.get("initialState"):
                init = {_snake(k): v for k, v in sc["initialState"].items()}
                init.setdefault("id", str(uuid.uuid4()))
                init["session_id"] = sid
                s.add(BuddyInterviewState(**init))
        with db_session() as s:
            session = s.get(BuddyInterviewSession, sid)
            s.expunge(session)

        brain = FakeBrain()
        store = FakePromptStore(sc.get("models") or {})
        orch = BrainOrchestrator(ResponseEvaluator(brain, store), DynamicFollowup(brain, store))

        def all_turns_desc(limit: int) -> list:
            with db_session() as s:
                rows = list(
                    s.execute(
                        select(BuddyInterviewTurn)
                        .where(BuddyInterviewTurn.session_id == sid)
                        .order_by(BuddyInterviewTurn.sequence_num.desc())
                        .limit(limit)
                    ).scalars().all()
                )
                for r in rows:
                    s.expunge(r)
            return rows

        def load_state() -> Any:
            with db_session() as s:
                st = s.execute(select(BuddyInterviewState).where(BuddyInterviewState.session_id == sid)).scalar_one_or_none()
                if st is not None:
                    s.expunge(st)
            return st

        seq = 0
        turn_no = 0
        out = []
        for step in sc["steps"]:
            brain.calls = []
            store.loads = []
            for k, v in (step.get("llm") or {}).items():
                brain.queue[k] = list(v) if isinstance(v, list) else [v]
            rec: dict = {"op": step["op"]}
            try:
                if step["op"] == "start":
                    r = orch.start(sid)
                    rec["result"] = r
                    st = load_state()
                    if st is None:
                        raise RuntimeError("state not created")
                    seq += 1
                    turn_no += 1
                    with db_session() as s:
                        s.add(BuddyInterviewTurn(id=f"{sid}-t{turn_no}", session_id=sid, sequence_num=seq,
                                                role="interviewer", content_text=r["firstQuestion"],
                                                prompt_id=f"brain_{r['stageId']}_primary"))
                    rec["state"] = snapshot_state(st)
                else:
                    all_desc = all_turns_desc(6)
                    recent = None
                    pre = None
                    if sc["preload"]:
                        recent = all_desc
                        pre = orch.preload(sid)
                    last_interviewer = next((t for t in all_desc if t.role == "interviewer"), None)
                    candidate_seq = (all_desc[0].sequence_num if all_desc else 0) + 1  # see driver.ts
                    turn_no += 1
                    candidate_turn = BuddyInterviewTurn(
                        id=f"{sid}-t{turn_no}", session_id=sid, sequence_num=candidate_seq, role="candidate",
                        content_text=step["answer"], prompt_id=None, answer_classification=None, classification_payload=None,
                    )
                    args: dict = {
                        "sessionId": sid,
                        "session": session,
                        "candidateTurn": candidate_turn,
                        "lastInterviewerTurn": last_interviewer,
                    }
                    if pre is not None:
                        args["preloadedPlan"] = pre["plan"]
                        args["preloadedState"] = pre["state"]
                        args["preloadedRecentTurns"] = recent
                    r = orch.advance(args)
                    persist = r["persist"]
                    rec["result"] = _clone({k: v for k, v in r.items() if k != "persist"})
                    rec["state"] = snapshot_state(persist["state"])
                    ct = persist["candidateTurn"]
                    rec["candidateTurn"] = {
                        "answerClassification": ct.answer_classification,
                        "classificationPayload": _clone(ct.classification_payload),
                    }
                    ev = persist["evalRow"]
                    rec["evalRow"] = (
                        None
                        if ev is None
                        else {
                            "turnId": ev.turn_id, "sessionId": ev.session_id, "classification": ev.classification,
                            "confidence": str(ev.confidence), "needsFollowup": ev.needs_followup,
                            "followupHint": ev.followup_hint, "stageId": ev.stage_id, "branchFired": ev.branch_fired,
                            "inputTokens": ev.input_tokens, "outputTokens": ev.output_tokens, "latencyMs": ev.latency_ms,
                            "repaired": ev.repaired,
                        }
                    )
                    next_turn = None
                    seq = candidate_seq
                    if r["nextQuestion"] and r["nextStageId"]:
                        bf = r["branchFired"]
                        prompt_id = (
                            f"brain_{r['nextStageId']}_dynamic" if bf == "dynamic"
                            else f"brain_{r['nextStageId']}_{bf}" if bf
                            else f"brain_{r['nextStageId']}_primary"
                        )
                        seq = candidate_seq + 1
                        turn_no += 1
                        next_turn = BuddyInterviewTurn(id=f"{sid}-t{turn_no}", session_id=sid, sequence_num=seq,
                                                      role="interviewer", content_text=r["nextQuestion"], prompt_id=prompt_id)
                    with db_session() as s:
                        s.add(candidate_turn)
                        s.flush()
                        if ev is not None:
                            s.add(ev)
                            s.flush()
                        s.merge(persist["state"])
                        if next_turn is not None:
                            s.add(next_turn)
            except Exception as e:  # mirrors the driver's capture
                rec["error"] = f"{type(e).__name__}: {e}"
            rec["llmCalls"] = _clone(brain.calls)
            rec["promptLoads"] = _clone(store.loads)
            out.append(rec)
        return out
    finally:
        flags["deep_followup_enabled"] = prev_deep


def main() -> None:
    from buddy.db import init_db

    init_db()
    scenarios = json.loads(sys.stdin.read())
    results = [run_scenario(sc) for sc in scenarios]
    with open(sys.argv[1], "w") as fh:
        fh.write(json.dumps(results, default=str))


if __name__ == "__main__":
    main()
