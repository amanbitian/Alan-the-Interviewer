"""Reply latency at 1, 3, 5 and 10 interviews at once.

  python evaluation/load_test.py --db <Buddy's database> --out data/eval-load-1 [--levels 1,3,5,10]
         [--scenarios evaluation/scenarios/heldout.jsonl] [--spoken-first]

Buddy and the model gateway must already be running (this starts nothing). For
each level N it runs N interviews at the same time (strong and average domain
and general candidates from the scenario file, so every turn calls the live
model), then reports per-part latency (latency_report.py) and the reply time
the client saw, at p50 / p95 / p99. With --spoken-first each interview's first
answer goes through Whisper, so transcription is measured under load too.

Writes <out>/level-<N>/ (the run_live.py output) and <out>/load-report.json,
and prints one table per level.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import httpx  # noqa: E402

from latency_report import print_table, report, summary  # noqa: E402
from run_live import identity, prepare, run_one  # noqa: E402
from scenarios import load  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="Buddy's database file (read-only here)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:18100")
    ap.add_argument("--levels", default="1,3,5,10")
    ap.add_argument("--scenarios", default=str(HERE / "scenarios" / "heldout.jsonl"))
    ap.add_argument("--spoken-first", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    pool = [c for c in load(args.scenarios)
            if c["track"] != "technical_interview" and c["persona"] in ("strong", "average", "nervous")]
    results = {}
    used = 0
    for level in [int(x) for x in args.levels.split(",") if x.strip()]:
        cases = [dict(c, id=f"{c['id']}-load{level}") for c in pool[used: used + level]]
        used += level
        if len(cases) < level:
            raise SystemExit(f"Not enough scenarios for level {level}")
        level_dir = out / f"level-{level}"
        level_dir.mkdir(parents=True, exist_ok=True)
        with httpx.Client(base_url=args.url, trust_env=False, timeout=60) as c:
            admin = identity(c, userId=1, admin=True)
            prepared = {case["id"]: prepare(c, admin, case, f"load{level}") for case in cases}
        with ThreadPoolExecutor(max_workers=level) as ex:
            runs = list(ex.map(lambda case: run_one(args.url, level_dir, case, prepared[case["id"]], args.spoken_first), cases))
        sessions = [r.get("sessionId") for r in runs if r.get("sessionId")]
        (level_dir / "sessions.json").write_text(json.dumps({c["id"]: r.get("sessionId") for c, r in zip(cases, runs)}, indent=1),
                                                 encoding="utf-8")
        r = report(args.db, sessions)
        r["clientReplyMs"] = summary([m["ms"] for run in runs for m in run.get("measurements", []) if m.get("kind") == "text"])
        r["errors"] = [e for run in runs for e in run.get("errors", [])]
        results[level] = r
        print_table(r, f"{level} interview(s) at once")
        s = r["clientReplyMs"]
        print(f"| client reply | {s['n']} | {s['p50']} | {s['p95']} | {s['p99']} | {s['max']} |  errors: {len(r['errors'])}")
    (out / "load-report.json").write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
