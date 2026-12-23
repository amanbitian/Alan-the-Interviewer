"""Build a supervised fine-tuning set for the live judge from the eval workbook. Nothing is trained here.

  python evaluation/finetune/build_sft.py [--holdout fold4]

For every workbook answer it records the exact request Buddy's judge sends
(system prompt + user message, through ResponseEvaluator, so the training
format is the production format) and a target reply in the judge's JSON
format, whose eight answer parts encode the expected 1-5 score on the rubric
(answer_assessment.answer_score maps them back exactly; see grade_answers.py
--mode oracle).

Splits are by ROLE, never by row: questions repeat within a role, so a row
split would leak. One role fold (role_folds.json) is held out for evaluation;
the rest is training. A model fine-tuned on this set must only be judged on
the held-out roles, the held-out-role score must beat the length-only baseline
within each length bin, and the 15 original interviews stay a separate
regression check.

Length bias: in this workbook answer length predicts the score closely. To
stop a fine-tuned judge from learning "longer is better", the training rows
are rebalanced so every length bin has the same score mix (rows are dropped,
never invented), and each bin's counts are written to the manifest.

Writes evaluation/finetune/data/{train,eval}.jsonl ({"messages": [...]}) and
manifest.json.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "evaluation" / "dataset"))
from grade_answers import ORACLE_DIMS, FilePromptStore, evaluator_args, load  # noqa: E402


class Recorder:
    """Captures the judge request instead of calling a model."""

    def __init__(self):
        self.last = None

    def call(self, args):
        from buddy.services.buddy.brain import brain_llm_client as blc

        self.last = args
        return blc.BrainCallResult(text="{}", usage=blc.TokenUsage(inputTokens=0, outputTokens=0), latencyMs=0,
                                   model="recorder", isFallback=False, fallbackOf=None)


def target(call_type: str, score: int, rationale: str) -> str:
    parts = ORACLE_DIMS[score]
    good = score >= 4
    dims = {"relevance": "yes", "specificity": "concrete" if score >= 3 else "general",
            "completeness": parts["completeness"], "evidence": "own_work", "intent": "answer", "contradiction": "none",
            "correctness": parts["correctness"], "verification": parts["verification"]}
    weak = "insufficient" if call_type == "m4_domain" else ("knowledgeThin" if score <= 2 else "tooGeneric")
    out = {"nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
           "classification": "specific" if good else weak, "confidence": 0.85, "needsFollowup": not good,
           "followupHint": None if good else "Ask how they would check that this works.", "ack": "",
           "reasoning": (rationale or "")[:200], "answeredQuestion": "yes", "dims": dims}
    if call_type == "m4_domain":
        out["toolStatuses"] = []
    else:
        out = {"askedFor": "the question's main requirement", "answerGives": "see reasoning", "chosenShape": "skip",
               "ackReasoning": "No ack.", **out}
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdout", default="fold4")
    args = ap.parse_args()
    os.environ.setdefault("BUDDY_FIDELITY_MODE", "improved")
    from buddy.services.buddy.brain.response_evaluator import ResponseEvaluator

    folds = json.loads((ROOT / "evaluation" / "dataset" / "data" / "role_folds.json").read_text(encoding="utf-8"))
    held_roles = set(folds[args.holdout])
    cands = {c["id"]: c for c in load("candidates.jsonl")}
    hidden = {h["qid"]: h for h in load("hidden_labels.jsonl") if "qid" in h}
    rec = Recorder()
    judge = ResponseEvaluator(rec, FilePromptStore())
    rows = {"train": [], "eval": []}
    for ans in load("answers.jsonl"):
        cand = cands[ans["cid"]]
        ev_args, _ = evaluator_args(cand, ans)
        judge.evaluate_fast(ev_args)
        call = rec.last
        h = hidden[ans["qid"]]
        split = "eval" if cand["role"] in held_roles else "train"
        rows[split].append({"messages": [{"role": "system", "content": call.system},
                                         {"role": "user", "content": call.user if isinstance(call.user, str) else json.dumps(call.user)},
                                         {"role": "assistant", "content": target(call.callType, h["score"], h["rationale"])}],
                            "meta": {"qid": ans["qid"], "role": cand["role"], "score": h["score"],
                                     "words": len(ans["answer"].split()), "callType": call.callType}})
    # Rebalance training rows so length does not predict the score.
    rng = random.Random(7)
    bins = defaultdict(lambda: defaultdict(list))
    for r in rows["train"]:
        bins[min(4, r["meta"]["words"] // 12)][r["meta"]["score"]].append(r)
    balanced = []
    for b, by_score in sorted(bins.items()):
        present = [s for s in by_score if len(by_score[s]) >= 3]
        cap = min(len(by_score[s]) for s in present) if present else 0
        for s in present:
            rng.shuffle(by_score[s])
            balanced += by_score[s][:max(cap, 3)]
    rng.shuffle(balanced)
    out_dir = HERE / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in (("train", balanced), ("eval", rows["eval"])):
        (out_dir / f"{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in data) + "\n", encoding="utf-8")
    manifest = {"holdoutFold": args.holdout, "holdoutRoles": sorted(held_roles),
                "trainRowsBeforeBalance": len(rows["train"]), "trainRows": len(balanced), "evalRows": len(rows["eval"]),
                "trainScoreMix": dict(sorted(Counter(r["meta"]["score"] for r in balanced).items())),
                "trainLengthBins": {f"bin{b}": dict(sorted(Counter(r["meta"]["score"] for r in balanced
                                                                   if min(4, r["meta"]["words"] // 12) == b).items()))
                                    for b in range(5)},
                "callTypes": dict(Counter(r["meta"]["callType"] for r in balanced))}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
