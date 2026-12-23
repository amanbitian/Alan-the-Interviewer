"""Analyse a dataset run: live answer scores vs the workbook, candidate scores,
verdicts, the length-only baseline, latency and the biggest disagreements.

  python evaluation/dataset/analyze_run.py --work data/eval-bank-full [--out report.json] [--disagreements 40]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_excel import jsonl, spearman  # noqa: E402

DATA = HERE / "data"


def metrics(pairs):
    if not pairs:
        return {"n": 0}
    a, e = [p[0] for p in pairs], [p[1] for p in pairs]
    return {"n": len(pairs), "exact": round(sum(round(x) == round(y) for x, y in pairs) / len(pairs), 3),
            "within1": round(sum(abs(x - y) <= 1 for x, y in pairs) / len(pairs), 3),
            "mae": round(statistics.mean(abs(x - y) for x, y in pairs), 2), "spearman": spearman(a, e),
            "meanBuddy": round(statistics.mean(a), 2), "meanExpected": round(statistics.mean(e), 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--out")
    ap.add_argument("--db", help="interview database (default: <work>/alan.db)")
    ap.add_argument("--disagreements", type=int, default=40)
    args = ap.parse_args()
    work = Path(args.work)
    db = sqlite3.connect(f"file:{Path(args.db or work / 'alan.db').as_posix()}?mode=ro", uri=True)
    cands = {c["id"]: c for c in jsonl(DATA / "candidates.jsonl")}
    hidden = jsonl(DATA / "hidden_labels.jsonl")
    q_exp = {h["qid"]: h["score"] for h in hidden if "qid" in h}
    c_exp = {h["cid"]: h["candidateScore"] for h in hidden if "candidateScore" in h}
    answers = {a["qid"]: a for a in jsonl(DATA / "answers.jsonl")}
    by_text = {(a["cid"], a["answer"].strip()): a["qid"] for a in answers.values()}

    ans_pairs, len_pairs, by_track, by_cohort, by_type = [], [], defaultdict(list), defaultdict(list), defaultdict(list)
    cand_pairs, verdicts, latency, disagreements, followups = [], [], [], [], []
    per_cand = {}
    len_cids = []
    for f in sorted(work.glob("AT-*-results.json")):
        cid = f.name[:6]
        c = cands[cid]
        r = json.loads(f.read_text(encoding="utf-8"))
        rep = r.get("report") or {}
        sid = r.get("sessionId")
        if not sid:
            continue
        rows = db.execute("select role, content_text, classification_payload, brain_processing_duration_ms "
                          "from alan_interview_turns where session_id=? order by sequence_num", (sid,)).fetchall()
        q = None
        scores = []
        n_follow = 0
        for role, text, payload, ms in rows:
            if role == "interviewer":
                q = text
                if ms:
                    latency.append(ms)
                continue
            p = json.loads(payload) if isinstance(payload, str) and payload else (payload or {})
            a = (p or {}).get("assessment") or {}
            qid = by_text.get((cid, (text or "").strip()))
            if qid is None:
                n_follow += 1
                continue
            s = a.get("answerScore")
            if s is None:
                continue
            exp = q_exp[qid]
            words = len((text or "").split())
            pair = (float(s), float(exp))
            ans_pairs.append(pair)
            len_pairs.append((words, exp))
            len_cids.append(cid)
            by_track[c["track"]].append(pair)
            by_cohort[c["cohort"]].append(pair)
            by_type[answers[qid]["type"]].append(pair)
            scores.append(s)
            if abs(s - exp) >= 2:
                disagreements.append({"qid": qid, "cid": cid, "role": c["role"], "buddy": s, "expected": exp,
                                      "question": answers[qid]["question"], "answer": text,
                                      "dims": a.get("dims"), "label": a.get("label")})
        followups.append(n_follow)
        bank = rep.get("questionBank") or {}
        buddy_c = bank.get("score")
        if buddy_c is None:
            tech = ((r.get("tech") or {}).get("report") or {}).get("weightedScore")
            buddy_c = float(tech) if tech is not None else (statistics.mean(scores) if scores else None)
        if buddy_c is not None:
            cand_pairs.append((float(buddy_c), c_exp[cid]))
            verdict = rep.get("finalVerdict") or ((r.get("tech") or {}).get("report") or {}).get("hireLevel")
            verdicts.append((cid, verdict, c_exp[cid], buddy_c))
        per_cand[cid] = {"buddy": buddy_c, "expected": round(c_exp[cid], 2), "verdict": rep.get("finalVerdict"),
                         "answersScored": len(scores), "followupTurns": n_follow, "status": r.get("finalStatus"),
                         "seconds": (r.get("timing") or {}).get("totalSeconds")}

    # length-only baseline: rank answers by word count and map onto the 1-5 scale by quantiles of the expected scores
    exp_sorted = sorted(e for _, e in len_pairs)
    order = sorted(range(len(len_pairs)), key=lambda i: len_pairs[i][0])
    len_pred = [0.0] * len(len_pairs)
    for rank, i in enumerate(order):
        len_pred[i] = exp_sorted[rank]
    length_baseline = metrics([(len_pred[i], len_pairs[i][1]) for i in range(len(len_pairs))])
    # the same baseline at candidate level: each candidate's mean length-predicted score
    by_c = defaultdict(list)
    for i, cid in enumerate(len_cids):
        by_c[cid].append(len_pred[i])
    length_cand = metrics([(statistics.mean(v), c_exp[cid]) for cid, v in by_c.items()])
    good_weak = None
    gw = [(x, y) for x, y in ans_pairs if y >= 4 or y <= 2]
    if gw:
        good_weak = round(sum((x >= 3.5) == (y >= 4) for x, y in gw) / len(gw), 3)
    pass_bar = 3.5
    verdict_acc = None
    if verdicts:
        ok = [(v in ("PASS", "strong_hire", "hire")) == (e >= pass_bar) for _, v, e, _ in verdicts]
        verdict_acc = round(sum(ok) / len(ok), 3)
    out = {
        "answers": metrics(ans_pairs), "lengthOnlyBaseline": length_baseline, "goodVsWeak": good_weak,
        "byTrack": {k: metrics(v) for k, v in by_track.items()},
        "byCohort": {k: metrics(v) for k, v in by_cohort.items()},
        "byQuestionType": {k: metrics(v) for k, v in by_type.items()},
        "candidates": metrics(cand_pairs), "candidatesLengthOnly": length_cand, "verdictAccuracyAt3.5": verdict_acc,
        "latencyMs": {"n": len(latency), "p50": statistics.median(latency) if latency else None,
                      "p90": sorted(latency)[int(0.9 * len(latency))] if latency else None,
                      "max": max(latency) if latency else None},
        "followupTurnsPerInterview": round(statistics.mean(followups), 1) if followups else None,
        "perCandidate": per_cand,
        "disagreements": sorted(disagreements, key=lambda d: -abs(d["buddy"] - d["expected"]))[: args.disagreements],
    }
    text = json.dumps(out, indent=1, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    summary = {k: v for k, v in out.items() if k not in ("perCandidate", "disagreements")}
    print(json.dumps(summary, indent=1))
    print(f"{len(out['disagreements'])} disagreements of 2+ points listed" + (f" in {args.out}" if args.out else ""))


if __name__ == "__main__":
    main()
