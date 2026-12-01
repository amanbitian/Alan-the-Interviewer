"""One score per candidate across a live run and its rescores: is the outcome repeatable?

  python evaluation/scorecard.py <run folder> [<rescore json> ...]

<run folder> is a run_live.py output (its *-results.json give the live
verdicts). Each rescore json is a rescore.py output for the same run. Prints a
table (verdict / outcome / score per run, whether every run agreed, score
spread) and writes <run folder>/scorecard.json. Scores use analyze.score_of.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import OUTCOME, score_of  # noqa: E402


def main():
    run = Path(sys.argv[1])
    rows: dict[str, list[dict]] = {}
    by_session: dict[str, str] = {}
    for path in sorted(run.glob("*-results.json")):
        r = json.loads(path.read_text(encoding="utf-8"))
        cid = r["scenario"]["id"]
        by_session[r.get("sessionId") or ""] = cid
        rep = r.get("report") or {}
        rows[cid] = [{"run": "live", "score": score_of(rep, r.get("tech")),
                      "verdict": rep.get("finalVerdict") or ((r.get("tech") or {}).get("report") or {}).get("hireLevel"),
                      "action": OUTCOME.get(rep.get("routingDecision") or r.get("recommendedAction"), r.get("recommendedAction"))}]
    for extra in sys.argv[2:]:
        d = json.loads(Path(extra).read_text(encoding="utf-8"))
        for sid, v in d["sessions"].items():
            cid = by_session.get(sid, sid)
            rep = v.get("report") or {}
            rows.setdefault(cid, []).append({"run": Path(extra).stem, "score": score_of(rep, v.get("tech")),
                                             "verdict": v.get("verdict"),
                                             "action": OUTCOME.get(v.get("recommendedAction"), v.get("recommendedAction"))})
    out = {}
    names = [r["run"] for r in next(iter(rows.values()))] if rows else []
    print("| Candidate | " + " | ".join(names) + " | Same every run? | Score spread |")
    print("|---|" + "---|" * (len(names) + 2))
    for cid, rs in sorted(rows.items()):
        scores = [r["score"] for r in rs if r["score"] is not None]
        same = len({(r["verdict"], r["action"]) for r in rs}) == 1
        spread = (max(scores) - min(scores)) if scores else None
        out[cid] = {"runs": rs, "sameEveryRun": same, "scoreSpread": spread,
                    "scoreMedian": statistics.median(scores) if scores else None}
        print(f"| {cid} | " + " | ".join(f"{r['verdict']} / {r['action']} / {r['score']}" for r in rs)
              + f" | {'yes' if same else 'NO'} | {spread} |")
    (run / "scorecard.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{sum(v['sameEveryRun'] for v in out.values())} of {len(out)} candidates got the same outcome every run")


if __name__ == "__main__":
    main()
