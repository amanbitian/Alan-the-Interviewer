"""Python side of the post-session evidence/report parity runs.

Run as a subprocess (`python -m tests.parity.post_session_report_driver`) with
`BUDDY_DATABASE_URL` pointing at a throwaway SQLite file. Reads a JSON list of
specs on stdin — the SAME specs `tools/ts_parity/shims/postSessionReportShim.ts`
receives (camelCase TS-entity rows per table, canned LLM texts) — seeds the
rows, runs the ported service with a fake BrainLlmClient / PromptStore and
prints, per spec, `{result, error, brainCalls, promptCalls, tables}` in the
shim's shape (camelCase keys, ISO dates, decimals as strings like MySQL).
"""
from __future__ import annotations

import json
import re
import sys
import uuid
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from buddy.container import Container
from buddy.db import db_session, init_db
from buddy.models.buddy import (
    BuddyClaim,
    BuddyContradiction,
    BuddyEvidence,
    BuddyFinalReport,
    BuddyInterviewSession,
    BuddyInterviewSummary,
    BuddyInterviewTurn,
    BuddyProfileSnapshot,
    BuddyRiskFlag,
    BuddyTimelineIssue,
    BuddyTimelineNode,
    BuddyTrackScore,
)
from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore

TABLE_MODELS = {
    "sessions": BuddyInterviewSession,
    "turns": BuddyInterviewTurn,
    "claims": BuddyClaim,
    "evidence": BuddyEvidence,
    "contradictions": BuddyContradiction,
    "riskFlags": BuddyRiskFlag,
    "timelineNodes": BuddyTimelineNode,
    "timelineIssues": BuddyTimelineIssue,
    "trackScores": BuddyTrackScore,
    "finalReports": BuddyFinalReport,
    "summaries": BuddyInterviewSummary,
}
DATE_KEYS = {"startedAt", "completedAt", "endedAt", "createdAt"}
DECIMAL_KEYS = {"confidence"}  # MySQL decimal columns TypeORM hands back as strings

_CALL_KEYS = ("model", "system", "user", "maxTokens", "temperature", "sessionId", "callType", "promptId")


def snake(k: str) -> str:
    return re.sub(r"([A-Z])", lambda m: "_" + m.group(1).lower(), k)


def camel(k: str) -> str:
    return re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), k)


def iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ")


class FakeBrain:
    def __init__(self, texts: list[Any], calls: list) -> None:
        self.texts = list(texts)
        self.calls = calls

    def call(self, args: Any) -> Any:
        self.calls.append({k: getattr(args, k) for k in _CALL_KEYS})
        t = self.texts.pop(0) if self.texts else None
        if isinstance(t, dict) and t.get("__throw__"):
            raise Exception(t["__throw__"])
        return SimpleNamespace(
            text=t, usage=SimpleNamespace(inputTokens=3, outputTokens=4), latencyMs=7, model=args.model
        )


class FakePromptStore:
    def __init__(self, calls: list) -> None:
        self.calls = calls

    def get_system_prompt_with_model(self, key: str, track_challenge_id: Any) -> Any:
        self.calls.append([key, track_challenge_id])
        return SimpleNamespace(content="SYS:" + key, modelName="model-x", promptId="pid-" + key, version="1")


def seed(spec: dict) -> None:
    with db_session() as db:
        for row in spec["tables"].get("sessions", []):
            snap = BuddyProfileSnapshot(user_id=row.get("userId", 1), source_types=[], raw_profile={}, checksum=str(uuid.uuid4()))
            db.add(snap)
            db.flush()
            vals = {snake(k): (parse_iso(v) if k in DATE_KEYS and isinstance(v, str) else v) for k, v in row.items()}
            vals.setdefault("user_id", 1)
            vals.setdefault("submit_id", 1)
            vals.setdefault("track_challenge_id", 1)
            db.add(BuddyInterviewSession(profile_snapshot_id=snap.id, **vals))
        db.flush()
        for table, model in TABLE_MODELS.items():
            if table == "sessions":
                continue
            for row in spec["tables"].get(table, []):
                vals: dict[str, Any] = {}
                for k, v in row.items():
                    if k in DATE_KEYS and isinstance(v, str):
                        v = parse_iso(v)
                    elif k in DECIMAL_KEYS and isinstance(v, str):
                        v = Decimal(v)
                    vals[snake(k)] = v
                vals.setdefault("id", str(uuid.uuid4()))
                db.add(model(**vals))
                db.flush()


def to_json(v: Any) -> Any:
    if isinstance(v, datetime):
        return iso(v)
    if isinstance(v, Decimal):
        return str(v)
    return v


def dump(session_ids: set[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    with db_session() as db:
        for table, model in TABLE_MODELS.items():
            col = model.id if table == "sessions" else model.session_id
            rows = db.query(model).filter(col.in_(session_ids)).order_by(text("rowid")).all()
            out[table] = [
                {camel(c.key): to_json(getattr(r, c.key)) for c in model.__table__.columns} for r in rows
            ]
    return out


def run(spec: dict) -> dict:
    from buddy.services.buddy.contradiction_service import ContradictionService
    from buddy.services.buddy.evidence_extraction_service import EvidenceExtractionService
    from buddy.services.buddy.interview_summary_service import InterviewSummaryService
    from buddy.services.buddy.report_assembler_service import ReportAssemblerService
    from buddy.services.buddy.routing_engine_service import RoutingEngineService

    brain_calls: list = []
    prompt_calls: list = []
    Container.set(BrainLlmClient, FakeBrain(spec.get("llm", []), brain_calls))
    Container.set(PromptStore, FakePromptStore(prompt_calls))
    svc, method = {
        "evidence": (EvidenceExtractionService, "extract_evidence"),
        "contradiction": (ContradictionService, "detect_contradictions"),
        "report": (ReportAssemblerService, "assemble"),
        "summary": (InterviewSummaryService, "generate"),
        "routing": (RoutingEngineService, "decide"),
    }[spec["service"]]
    seed(spec)
    out: dict[str, Any] = {"brainCalls": brain_calls, "promptCalls": prompt_calls}
    try:
        out["result"] = getattr(svc(), method)(spec["sessionId"])
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
    ids = {r["id"] for r in spec["tables"].get("sessions", [])} | {spec["sessionId"]}
    out["tables"] = dump(ids)
    return json.loads(json.dumps(out, default=to_json))


def main() -> None:
    init_db()
    specs = json.loads(sys.stdin.read())
    print(json.dumps([run(s) for s in specs]))


if __name__ == "__main__":
    main()
