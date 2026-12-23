"""Compare judge set-ups on a stratified sample of workbook answers (tuning folds only).

  python evaluation/dataset/judge_compare.py --tag 8b-plain --backend backend_opt [--n 150] [--folds 1,2,3]

The model lane and the correctness review are set by environment variables:
  BUDDY_AMD_FAST_LANE=r9700      judge on the 27B instead of the 8B
  BUDDY_CORRECTNESS_REVIEW=false no 27B second opinion
Writes results/judge-<tag>.jsonl and prints agreement metrics.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--backend", default="backend")
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--folds", default="1,2,3")
    ap.add_argument("--gateway", default="http://127.0.0.1:18090")
    ap.add_argument("--rescore", action="store_true", help="the post-session background-model scorer")
    args = ap.parse_args()
    sys.path.insert(0, str(HERE))
    import grade_answers as ga  # inserts ROOT/backend; ours goes in front of it

    assert "buddy" not in sys.modules
    sys.path.insert(0, str(ROOT / args.backend))
    os.environ.update(BUDDY_FIDELITY_MODE="improved", BUDDY_LLM_RUNTIME="amd_dual_gpu", BUDDY_AMD_GATEWAY_URL=args.gateway,
                      BUDDY_LLM_THINK_CALL_TYPES="qa_no_reasoning", BUDDY_AMD_SUPPRESS_THINKING="true",
                      BUDDY_DATABASE_URL="sqlite:///" + (Path(os.environ.get("TEMP", "/tmp")) / f"judge-{args.tag}.db").as_posix())
    from buddy.db import init_db

    init_db()
    from buddy.container import Container
    from buddy.services.buddy.brain.answer_assessment import assess
    from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient
    from buddy.services.buddy.brain.response_evaluator import ResponseEvaluator

    folds = json.loads((HERE / "data" / "role_folds.json").read_text(encoding="utf-8"))
    roles = {r for f in args.folds.split(",") for r in folds[f"fold{f}"]}
    cands = {c["id"]: c for c in ga.load("candidates.jsonl")}
    exp = {h["qid"]: h["score"] for h in ga.load("hidden_labels.jsonl") if "qid" in h}
    pool = [a for a in ga.load("answers.jsonl") if cands[a["cid"]]["role"] in roles and cands[a["cid"]]["track"] != "technical"]
    rng = random.Random(7)
    by_score = {}
    for a in pool:
        by_score.setdefault(exp[a["qid"]], []).append(a)
    per = max(1, args.n // len(by_score))
    sample = []
    for s in sorted(by_score):
        sample += rng.sample(by_score[s], min(per, len(by_score[s])))
    judge = ResponseEvaluator(Container.get(BrainLlmClient), ga.FilePromptStore())
    out_path = HERE / "results" / f"judge-{args.tag}.jsonl"
    out_path.parent.mkdir(exist_ok=True)
    rows, lat = [], []
    with out_path.open("w", encoding="utf-8") as fh:
        for a in sample:
            ev_args, stage = ga.evaluator_args(cands[a["cid"]], a)
            t = time.time()
            try:
                if args.rescore:
                    from buddy.services.buddy.brain.answer_rescorer import rescore

                    c = cands[a["cid"]]
                    res = rescore(judge.brain, question=a["question"], answer=a["answer"],
                                  role=f"{c['title']} ({c['level']})", session_id=f"judge-{a['cid']}")
                    score, dims = (res or {}).get("score"), (res or {}).get("parts")
                else:
                    out = judge.evaluate_fast(ev_args)
                    ev, _ = assess(out["evaluation"], (out["evaluation"] or {}).get("dims"), domain=True,
                                   stage_id=stage, question=a["question"])
                    score = ev.get("answerScore")
                    dims = (out["evaluation"] or {}).get("dims")
            except Exception as err:  # noqa: BLE001
                score, dims = None, {"error": repr(err)[:200]}
            lat.append(time.time() - t)
            row = {"qid": a["qid"], "expected": exp[a["qid"]], "score": score, "dims": dims, "words": len(a["answer"].split())}
            rows.append(row)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
    pairs = [(r["score"], r["expected"]) for r in rows if r["score"] is not None]
    a_, e_ = [p[0] for p in pairs], [p[1] for p in pairs]
    gw = [(x, y) for x, y in pairs if y >= 4 or y <= 2]
    print(json.dumps({
        "tag": args.tag, "n": len(pairs), "failed": len(rows) - len(pairs),
        "exact": round(sum(x == y for x, y in pairs) / len(pairs), 3),
        "within1": round(sum(abs(x - y) <= 1 for x, y in pairs) / len(pairs), 3),
        "mae": round(statistics.mean(abs(x - y) for x, y in pairs), 2),
        "spearman": ga.spearman(a_, e_),
        "goodVsWeak": round(sum((x >= 3.5) == (y >= 4) for x, y in gw) / len(gw), 3) if gw else None,
        "lengthSpearman": ga.spearman([r["words"] for r in rows if r["score"] is not None], e_),
        "secPerAnswer": round(statistics.mean(lat), 2),
    }, indent=1))


if __name__ == "__main__":
    main()
