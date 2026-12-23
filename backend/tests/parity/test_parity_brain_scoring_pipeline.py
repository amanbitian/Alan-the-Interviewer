"""Gold-standard parity: BrainScoringPipeline.run() — TS vs Python.

Each seeded spec is run twice:
  * TS: the ORIGINAL `BrainScoringPipeline.run` on `Object.create(prototype)`
    with in-memory fake repositories (tools/ts_parity/shims/brainScoringShim.ts);
  * Python: the port on a throwaway SQLite DB seeded with the same rows
    (tests/parity/brain_scoring_driver.py).
Both get the same canned collaborator outcomes (Scorer / M5ClaimScorer /
M5LightweightScorer / CxScorer — first pushed through the TS zod schemas so
the objects are the exact post-parse shapes — and the M5 v4 FraudStackPipeline:
gates, Tier 4 outcome, Location v2 outcome, scorecard); the identity / liveness
scorers, M5Aggregator, M5TieredRules, LocationSignals, CounterRules,
FraudStackRules, ScorecardPostProcess, Tier4Compact and TranscriptPairs are
the real implementations on each side.

Compared per spec: every collaborator call in order with its full argument
object (claim threads, transcripts, qaBreakdown, location signals, overview
context … — the LLM inputs), the Mixpanel `buddy_brain_scored` payload, the
thrown error, and the final state of alan_track_scores (ids excluded),
alan_final_reports (report blob + schemaVersion), alan_risk_flags (ids of new
rows excluded) and the session's recommended_action / recommendation_reason.
"""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from tests.parity.brain_scoring_gen import collect_canon, gen_spec, substitute
from tests.parity.shim_bridge import shim_call_batch
from tests.parity.ts_bridge import requires_ts

BACKEND = Path(__file__).resolve().parents[2]
N = 400


def _specs() -> list[dict]:
    rng = random.Random(2026)
    raw = [gen_spec(rng, i) for i in range(N)]
    holders: list = []
    for r in raw:
        collect_canon(r, holders)
    parsed_list = shim_call_batch("brainScoringShim", "canon", [[k, v] for k, v in holders])
    parsed = {id(h): p for h, p in zip(holders, parsed_list)}
    assert not any(isinstance(p, dict) and p.get("__invalid__") for p in parsed_list), "generator produced invalid payloads"
    return [json.loads(json.dumps(substitute(r, parsed))) for r in raw]


def _run_python(specs: list[dict]) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "BUDDY_DATABASE_URL": f"sqlite:///{tmp}/bsp.db"}
        proc = subprocess.run(
            [sys.executable, "-m", "tests.parity.brain_scoring_driver"],
            input=json.dumps(specs), capture_output=True, text=True, cwd=BACKEND, env=env,
        )
    assert proc.returncode == 0, proc.stderr[-4000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _diff(a, b, path="$"):
    """First differing path between two JSON values (for readable failures)."""
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        return None if a == b else f"{path}: {a!r} != {b!r}"
    if type(a) is not type(b):
        return f"{path}: {a!r} != {b!r}"
    if isinstance(a, dict):
        if list(a) != list(b):
            return f"{path} keys: {list(a)} != {list(b)}"
        for k in a:
            d = _diff(a[k], b[k], f"{path}.{k}")
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path} len {len(a)} != {len(b)}: {a!r} vs {b!r}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = _diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    return None if a == b else f"{path}: {a!r} != {b!r}"


def _fffd(v):
    """Persisted copy: a lone surrogate reaches the DB as U+FFFD (Node's UTF-8
    encoder in mysql2; `_db_safe` in the port). The fake TS repos keep raw JS
    strings, so apply the same mapping to their rows."""
    if isinstance(v, str):
        return re.sub("[\ud800-\udfff]", "\ufffd", v)
    if isinstance(v, dict):
        return {k: _fffd(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_fffd(x) for x in v]
    return v


def _norm_clock(reports: list) -> list:
    """The deterministic INCOMPLETE scorecard stamps `new Date()`; mask it."""
    out = json.loads(json.dumps(reports))
    for r in out:
        card = (r.get("report") or {}).get("scorecard")
        if isinstance(card, dict) and (card.get("_provenance") or {}).get("model") == "n/a — INCOMPLETE short-circuit":
            card["overview"]["report_updated"] = "<date>"
            card["_provenance"]["generatedAt"] = "<date>"
    return out


def _norm_tables(t: dict, spec: dict) -> dict:
    t = _fffd(t)
    seeded_flag_ids = {f["id"] for f in spec["tables"]["riskFlags"]}
    seeded_ts_ids = {r["id"] for r in spec["tables"]["trackScores"]}
    return {
        "sessions": t["sessions"],
        "trackScores": [{**r, "id": r["id"] if r["id"] in seeded_ts_ids else "<new>"} for r in t["trackScores"]],
        "finalReports": _norm_clock(t["finalReports"]),
        "riskFlags": [{**r, "id": r["id"] if r["id"] in seeded_flag_ids else "<new>"} for r in t["riskFlags"]],
    }


@requires_ts
def test_brain_scoring_pipeline_run_matches_typescript() -> None:
    specs = _specs()
    ts_out = shim_call_batch("brainScoringShim", "runPipeline", [[s] for s in specs])
    py_out = _run_python(specs)
    paths: Counter = Counter()
    for spec, t, p in zip(specs, ts_out, py_out):
        ctx = spec["sessionId"]
        assert p.get("error") == t.get("error"), (ctx, t.get("error"), p.get("error"))
        assert len(p["calls"]) == len(t["calls"]), (ctx, [c[0] for c in t["calls"]], [c[0] for c in p["calls"]])
        for i, (tc, pc) in enumerate(zip(t["calls"], p["calls"])):
            assert pc == tc, (ctx, i, tc[0], _diff(pc, tc))
        assert p["mp"] == t["mp"], (ctx, _diff(p["mp"], t["mp"]))
        pt, tt = _norm_tables(p["tables"], spec), _norm_tables(t["tables"], spec)
        assert pt == tt, (ctx, _diff(pt, tt))
        if t.get("error"):
            paths["error"] += 1
        elif t["mp"]:
            props = t["mp"][0][2]
            paths[props.get("m5_path")] += 1
            if props.get("m5_short_circuit"):
                paths["shortCircuit"] += 1
            if props.get("fraud_stack_enabled"):
                paths["fraudStack"] += 1
                if props.get("fraud_stack_verdict_before") != props.get("fraud_stack_verdict_after"):
                    paths["fraudStackVerdictChanged"] += 1
                if props.get("scorecard_failed"):
                    paths["scorecardFailed"] += 1
                if props.get("scorecard_skipped"):
                    paths["incompleteScorecard"] += 1
                if props.get("scorecard_latency_ms") is not None:
                    paths["scorecard"] += 1
                if props.get("tier4_overall"):
                    paths["tier4"] += 1
                if props.get("location_v2_problem"):
                    paths["locationV2"] += 1
    # Every M5 path and every fraud-stack branch must actually be exercised.
    for k in (
        "single", "tiered", "error", "shortCircuit", "fraudStack", "fraudStackVerdictChanged",
        "scorecard", "scorecardFailed", "incompleteScorecard", "tier4", "locationV2",
    ):
        assert paths[k] > 0, paths
