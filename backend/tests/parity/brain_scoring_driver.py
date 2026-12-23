"""Python side of the BrainScoringPipeline.run() parity runs.

Run as a subprocess (`python -m tests.parity.brain_scoring_driver`) with
`BUDDY_DATABASE_URL` pointing at a throwaway SQLite file. Reads the SAME specs
`tools/ts_parity/shims/brainScoringShim.ts` receives (camelCase TS rows +
canonical collaborator outcomes), seeds the rows, runs the port with canned
collaborators (`Container.set`) and prints, per spec, `{calls, mp, error,
tables}` in the shim's shape.
"""
from __future__ import annotations

import copy
import json
import re
import sys
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text

from buddy.container import Container
from buddy.db import db_session, init_db
from buddy.models.buddy import (
    BuddyAuditLog,
    BuddyClaim,
    BuddyFinalReport,
    BuddyInterviewPlan,
    BuddyInterviewSession,
    BuddyInterviewTurn,
    BuddyLivenessResult,
    BuddyProfileSnapshot,
    BuddyRiskFlag,
    BuddyTrackScore,
    BuddyTurnEvaluation,
)
from buddy.models.platform import Dv2ChallengeSubmit, Ms2JobDetails


def snake(k: str) -> str:
    return re.sub(r"([A-Z])", lambda m: "_" + m.group(1).lower(), k)


def camel(k: str) -> str:
    return re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), k)


def parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ")


def clone(x: Any) -> Any:
    return json.loads(json.dumps(x, default=str))


class Throw(Exception):
    pass


def seed(spec: dict) -> None:
    t = spec["tables"]
    with db_session() as db:
        for s in t["sessions"]:
            vals = {snake(k): v for k, v in s.items()}
            if vals.get("started_at"):
                vals["started_at"] = parse_iso(vals["started_at"])
            db.add(BuddyInterviewSession(**vals))
        for x in t["submits"]:
            db.add(Dv2ChallengeSubmit(submit_id=x["submitId"], job_id=x["jobId"], user_id=1, challenge_id=1))
        for x in t["jobDetails"]:
            db.add(Ms2JobDetails(id=x["jobId"], job_id=x["jobId"], summarised_public_description=x["summarisedPublicDescription"]))
        for x in t["turns"]:
            db.add(BuddyInterviewTurn(**{snake(k): v for k, v in x.items()}))
        for x in t["evaluations"]:
            vals = {snake(k): v for k, v in x.items()}
            vals["created_at"] = parse_iso(vals["created_at"])
            db.add(BuddyTurnEvaluation(confidence=Decimal("0.50"), **vals))
        for x in t["plans"]:
            db.add(BuddyInterviewPlan(session_id=x["sessionId"], plan_json=x["planJson"], prompt_version="p", generated_at=datetime(2026, 1, 1)))
        for x in t["snapshots"]:
            db.add(BuddyProfileSnapshot(id=x["id"], user_id=1, source_types=[], raw_profile=x["rawProfile"], claims_json=x["claimsJson"], checksum=x["id"]))
        for x in t["claims"]:
            db.add(
                BuddyClaim(
                    id=x["id"], session_id=x["sessionId"], claim_id=x["id"], category=x["category"], subtype=x["subtype"],
                    claim_text="t", normalized=x["normalized"], source_origin="resume", importance=x["importance"],
                )
            )
        for x in t["liveness"]:
            db.add(
                BuddyLivenessResult(
                    id=x["id"], session_id=x["sessionId"], challenge_type="periodic", outcome=x["outcome"],
                    raw_signal=x["rawSignal"], confidence=None if x["confidence"] is None else Decimal(x["confidence"]),
                    multiple_faces_seen=x["multipleFacesSeen"], virtual_background_active=x["virtualBackgroundActive"],
                )
            )
        for x in t["audit"]:
            db.add(BuddyAuditLog(session_id=x["sessionId"], actor_type="system", action=x["action"]))
        for x in t["trackScores"]:
            db.add(
                BuddyTrackScore(
                    id=x["id"], session_id=x["sessionId"], dimension=x["dimension"], status="unclear", confidence=Decimal("0.5"),
                    summary="", top_evidence=[], top_concerns=[], label=x["label"], score=x["score"],
                )
            )
        for x in t["finalReports"]:
            db.add(BuddyFinalReport(id=x["id"], session_id=x["sessionId"], schema_version=x["schemaVersion"], report=x["report"]))
        for x in t["riskFlags"]:
            db.add(BuddyRiskFlag(**{snake(k): v for k, v in x.items()}))


def install(spec: dict, out: dict) -> None:
    from buddy.services.buddy.buddy_mixpanel_service import BuddyMixpanelService
    from buddy.services.buddy.brain.cx_scorer import CxScorer
    from buddy.services.buddy.brain.m5_claim_scorer import M5ClaimScorer
    from buddy.services.buddy.brain.m5_lightweight_scorer import M5LightweightScorer
    from buddy.services.buddy.brain.scorer import Scorer
    from buddy.services.buddy.fraud_stack_pipeline import FraudStackPipeline

    llm = spec["llm"]

    def canned(name: str, key: str):
        def fn(args: Any) -> Any:
            out["calls"].append([name, clone(args)])
            r = llm[key]
            if isinstance(r, dict) and "__throw__" in r:
                raise Throw(r["__throw__"])
            return copy.deepcopy(r)

        return fn

    def resolver(name: str, key: str):
        def fn(tc: Any) -> Any:
            out["calls"].append([name, tc])
            return copy.deepcopy(llm[key])

        return fn

    class NS:
        pass

    def ns(**kw: Any) -> Any:
        o = NS()
        for k, v in kw.items():
            setattr(o, k, v)
        return o

    Container.set(Scorer, ns(score=canned("scorer.score", "scorer")))
    Container.set(M5ClaimScorer, ns(score=canned("claimScorer.score", "claimScorer")))
    Container.set(CxScorer, ns(score=canned("cxScorer.score", "cx")))
    Container.set(
        M5LightweightScorer,
        ns(resolve_prompt=resolver("lightweightScorer.resolvePrompt", "lightweightPrompt"), score=canned("lightweightScorer.score", "lightweight")),
    )

    class Settled:
        """A settled promise / future."""

        def __init__(self, value: Any) -> None:
            self._value = value

        def result(self) -> Any:
            return self._value

    def start(args: Any) -> Any:
        out["calls"].append(
            [
                "fraudStack.start",
                {
                    "sessionId": args["session"].id,
                    "gates": clone(args["gates"]),
                    "transcriptPairs": clone(args["transcriptPairs"]),
                },
            ]
        )
        return {
            "gates": args["gates"],
            "tier4": Settled(copy.deepcopy(llm["tier4"])),
            "locationV2": Settled(copy.deepcopy(llm["locationV2"])),
        }

    def write_scorecard(args: Any, resolved: Any) -> Any:
        out["calls"].append(["fraudStack.writeScorecard", clone(args), clone(resolved)])
        r = llm["scorecard"]
        if isinstance(r, dict) and "__throw__" in r:
            raise Throw(r["__throw__"])
        return copy.deepcopy(r)

    Container.set(
        FraudStackPipeline,
        ns(
            resolve_gates=resolver("fraudStack.resolveGates", "fraudGates"),
            start=start,
            write_scorecard=write_scorecard,
        ),
    )
    Container.set(BuddyMixpanelService, ns(track=lambda ev, sid, props: out["mp"].append([ev, sid, clone(props)])))


def dump(spec: dict) -> dict:
    sid = spec["tables"]["sessions"][0]["id"]
    with db_session() as db:
        sess = db.get(BuddyInterviewSession, sid)
        ts = db.scalars(select(BuddyTrackScore).where(BuddyTrackScore.session_id == sid).order_by(text("rowid"))).all()
        fr = db.scalars(select(BuddyFinalReport).where(BuddyFinalReport.session_id == sid)).all()
        rf = db.scalars(select(BuddyRiskFlag).where(BuddyRiskFlag.session_id == sid).order_by(text("rowid"))).all()
        return {
            "sessions": [{"id": sess.id, "recommendedAction": sess.recommended_action, "recommendationReason": sess.recommendation_reason}],
            "trackScores": [
                {
                    "id": r.id,
                    "sessionId": r.session_id,
                    "dimension": r.dimension,
                    "status": r.status,
                    "score": r.score,
                    "confidence": None if r.confidence is None else f"{Decimal(r.confidence):.3f}",
                    "summary": r.summary,
                    "topEvidence": r.top_evidence,
                    "topConcerns": r.top_concerns,
                    "label": r.label,
                    "reasonBullets": r.reason_bullets,
                    "evidenceQuestion": r.evidence_question,
                }
                for r in ts
            ],
            "finalReports": [{"sessionId": r.session_id, "schemaVersion": r.schema_version, "report": r.report} for r in fr],
            "riskFlags": [
                {"id": r.id, "sessionId": r.session_id, "flag": r.flag, "severity": r.severity, "description": r.description} for r in rf
            ],
        }


def run(spec: dict) -> dict:
    from buddy.services.buddy.brain_scoring_pipeline import BrainScoringPipeline

    out: dict[str, Any] = {"calls": [], "mp": []}
    seed(spec)
    install(spec, out)
    pipeline = BrainScoringPipeline()
    if spec.get("jobLookupThrows"):
        def boom(job_id: int) -> None:
            raise Exception("job lookup down")

        pipeline._find_summarised_description_by_job_id = boom  # type: ignore[method-assign]
    import buddy.services.buddy.brain_scoring_pipeline as bsp

    real_entity = bsp._track_score_entity
    if spec.get("trackInsertFails"):
        def fail(row: Any) -> Any:
            raise Exception("track insert failed")

        bsp._track_score_entity = fail
    try:
        pipeline.run(spec["sessionId"])
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)
    finally:
        bsp._track_score_entity = real_entity
    out["tables"] = dump(spec)
    return json.loads(json.dumps(out, default=str))


def main() -> None:
    init_db()
    specs = json.loads(sys.stdin.read())
    print(json.dumps([run(s) for s in specs]))


if __name__ == "__main__":
    main()
