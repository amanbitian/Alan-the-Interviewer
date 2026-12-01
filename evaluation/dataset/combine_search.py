"""Choose how to combine the live (8B, in conversation) and background (27B) answer
scores, on stored run data. Tuned on role folds 1-3, checked on fold 4.

  python evaluation/dataset/combine_search.py --work data/eval-bank-run2-anchored
"""
import argparse
import glob
import json
import math
import statistics as st
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"


def spearman(a, b):
    def rank(v):
        o = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0] * len(v); i = 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
                j += 1
            for k in range(i, j + 1):
                r[o[k]] = (i + j) / 2
            i = j + 1
        return r
    ra, rb = rank(a), rank(b); ma, mb = st.mean(ra), st.mean(rb)
    d = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** .5
    return round(sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / d, 3) if d else None


def load(work):
    h = {json.loads(l)["qid"]: json.loads(l)["score"] for l in (DATA / "hidden_labels.jsonl").read_text(encoding="utf-8").splitlines() if '"qid"' in l}
    ce = {json.loads(l)["cid"]: json.loads(l)["candidateScore"] for l in (DATA / "hidden_labels.jsonl").read_text(encoding="utf-8").splitlines() if "candidateScore" in l}
    sc = {json.loads(l)["id"]: json.loads(l) for l in (DATA / "scenarios.jsonl").read_text(encoding="utf-8").splitlines()}
    cand = {json.loads(l)["id"]: json.loads(l) for l in (DATA / "candidates.jsonl").read_text(encoding="utf-8").splitlines()}
    folds = json.loads((DATA / "role_folds.json").read_text(encoding="utf-8"))
    fold_of = {r: f for f, rs in folds.items() for r in rs}
    per = defaultdict(list)
    for f in glob.glob(str(Path(work) / "AT-*-results.json")):
        cid = Path(f).name[:6]
        qb = (json.loads(Path(f).read_text(encoding="utf-8")).get("report") or {}).get("questionBank")
        if not qb:
            continue
        qmap = {" ".join(a["question"].split()): a["qid"] for a in sc[cid]["datasetAnswers"]}
        for q in qb["questions"]:
            qid = qmap.get(" ".join((q["question"] or "").split()))
            per[cid].append({"exp": h.get(qid), "answers": q.get("answers") or []})
    return per, ce, {c: fold_of[cand[c]["role"]] for c in per}


def question(answers, w, rnd):
    """Score one question: first direct answer sets it, a probe lifts by <= 1."""
    def comb(a):
        live, bg = a["live"], a["background"]
        if live is None and bg is None:
            return None
        if bg is None or live is None:
            v = live if bg is None else bg
        else:
            v = w * live + (1 - w) * bg
        return {"none": v, "half_up": math.floor(v + 0.5), "nearest": round(v)}[rnd]
    base = probe = None
    for n, a in enumerate(answers):
        v = comb(a)
        if v is None:
            continue
        if a["direct"] or base is None:
            base = v if base is None else max(base, v)
        else:
            probe = v if probe is None else max(probe, v)
    if base is None:
        return None
    return min(probe, base + 1) if probe is not None and probe > base else base


def evaluate(per, ce, fold, w, rnd, keep, bar=3.5, band=0.3):
    pairs = []
    for cid, qs in per.items():
        if fold.get(cid) not in keep:
            continue
        vals = [question(q["answers"], w, rnd) for q in qs]
        vals = [1.0 if v is None else v for v in vals]
        pairs.append((st.mean(vals), ce[cid]))
    weak = [a - e for a, e in pairs if e < 3]
    mid = [a - e for a, e in pairs if 3 <= e < 3.5]
    strong = [a - e for a, e in pairs if e >= 3.5]
    auto_wrong = sum(a >= bar + band and e < 3.5 for a, e in pairs)
    fail_wrong = sum(a < bar and e >= 3.5 for a, e in pairs)
    agree = sum((a >= bar) == (e >= 3.5) for a, e in pairs) / len(pairs)
    return {"n": len(pairs), "mae": round(st.mean(abs(a - e) for a, e in pairs), 2), "rho": spearman([p[0] for p in pairs], [p[1] for p in pairs]),
            "bias_weak": round(st.mean(weak), 2) if weak else None, "bias_mid": round(st.mean(mid), 2) if mid else None,
            "bias_strong": round(st.mean(strong), 2) if strong else None, "agree@3.5": round(agree, 3),
            "auto_pass_wrong": auto_wrong, "fail_wrong": fail_wrong}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args()
    per, ce, fold = load(args.work)
    tune, hold = {"fold1", "fold2", "fold3"}, {"fold4"}
    print("current rule (w=0.5, half up):")
    print("  tune", evaluate(per, ce, fold, 0.5, "half_up", tune))
    print("  hold", evaluate(per, ce, fold, 0.5, "half_up", hold))
    results = []
    for w in (0.0, 0.2, 0.3, 0.4, 0.5):
        for rnd in ("none", "nearest", "half_up"):
            r = evaluate(per, ce, fold, w, rnd, tune)
            results.append((r["mae"], -(r["rho"] or 0), w, rnd, r))
    results.sort(key=lambda x: (x[0], x[1]))
    print("tuning folds, best by MAE:")
    for mae, _, w, rnd, r in results[:6]:
        print(f"  w={w} {rnd:8s}", r)
    best = results[0]
    print(f"chosen w={best[2]} {best[3]} -> held-out fold 4:", evaluate(per, ce, fold, best[2], best[3], hold))
    print("same rule on all folds:", evaluate(per, ce, fold, best[2], best[3], tune | hold))


if __name__ == "__main__":
    main()
