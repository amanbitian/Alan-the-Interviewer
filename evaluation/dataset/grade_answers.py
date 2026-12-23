"""Grade every workbook answer with Buddy's own live judge and compare with the expected scores.

  python evaluation/dataset/grade_answers.py --tag <name> [--mode real|structure|oracle] [--limit N] [--only AT-001,...]

Each answer goes through the same code a live interview uses:
ResponseEvaluator.evaluate_fast (today's prompt files, the domain or general
judge by the candidate's track) and then answer_assessment.assess, which gives
Buddy's final label and its 1-5 answer score. Buddy sees the job context, the
question and the candidate's answer only (answers.jsonl); the reference
answer, rationale and expected score (hidden_labels.jsonl) are read only by the
scoring step at the end.

Modes
  real       the live model on the gateway's fast lane (needs the GPUs; not run yet)
  structure  dry test: a stand-in model returns valid, fixed outputs; checks that every
             answer gets through the real code path and that the reports build
  oracle     dry test of the scoring maths ONLY: the stand-in model derives its output
             from the hidden expected score, so agreement should be near-perfect. It
             reads the hidden labels and must never be reported as a result.

Writes evaluation/dataset/results/grade-<tag>.json (summary) and
grade-<tag>-answers.jsonl (every answer: Buddy's label, parts, score, expected
score), and prints the summary, including the length-only baseline Buddy has to
beat (in this dataset answer length alone predicts the score closely).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA, RESULTS = HERE / "data", HERE / "results"
BACKEND = ROOT / os.environ.get("BUDDY_EVAL_BACKEND", "backend")
PROMPTS = BACKEND / "prompts" / "defaults"
sys.path.insert(0, str(BACKEND))

DOMAIN_STAGE = {"JD scenario": "feature_to_task", "Résumé probe": "application_experience",
                "Résumé deep dive": "practical_workflow", "Quantitative case": "verifying_correctness",
                "Technical depth": "app_capabilities", "Applied problem": "multi_step_workflow",
                "Judgment": "edge_cases", "Work sample": "practical_workflow", "Scenario": "expected_vs_actual",
                "Case interview": "feature_to_task", "Operational judgment": "edge_cases",
                "Profile-specific case": "feature_to_task", "Role-wide follow-up": "app_capabilities"}
GENERAL_STAGE = {"Résumé probe": "employment0", "Résumé deep dive": "projectFocus"}
BAR = "A correct approach to what the question asks, with the key step or check it needs."
# Live non-technical interviews ask the workbook questions as a question bank
# (backend question_bank.py); the replay judges each answer the same way.
BANK = os.environ.get("BUDDY_GRADE_BANK", "true").lower() not in ("0", "false", "no")
BANK_BAR = ("Answers the question asked with a sound method, the specific steps or numbers it needs, "
            "and how they would check the result.")


def load(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line.strip()]


class FilePromptStore:
    """The shipped prompt files, as Buddy's PromptStore would serve them."""

    def get_system_prompt_with_model(self, key, track_challenge_id=None):
        body = (PROMPTS / f"{key}.md").read_text(encoding="utf-8").split("---", 2)[2].strip()
        return SimpleNamespace(content=body, modelName=None, promptId=f"file:{key}", version="file")

    def try_get_system_prompt_with_model(self, key, track_challenge_id=None):
        return self.get_system_prompt_with_model(key, track_challenge_id)


ORACLE_DIMS = {
    5: dict(correctness="sound", completeness="complete", verification="yes"),
    4: dict(correctness="sound", completeness="complete", verification="no"),
    3: dict(correctness="sound", completeness="partial", verification="no"),
    2: dict(correctness="flawed", completeness="partial", verification="no"),
    1: dict(correctness="wrong", completeness="missing", verification="no"),
}


class StandInModel:
    """Dry-test model: valid output in the judge's exact format, no GPU."""

    def __init__(self, mode, hidden_scores):
        self.mode, self.hidden, self.current = mode, hidden_scores, None
        self.calls = 0

    def call(self, args):
        from buddy.services.buddy.brain import brain_llm_client as blc

        self.calls += 1
        if self.mode == "oracle":
            score = self.hidden[self.current]
            parts = ORACLE_DIMS[score]
        else:  # structure: fixed but varied parts, from a hash of the answer
            h = int(hashlib.sha256(args.user.encode("utf-8")).hexdigest(), 16)
            parts = ORACLE_DIMS[1 + h % 5]
        good = parts["correctness"] == "sound" and parts["completeness"] == "complete"
        dims = {"relevance": "yes", "specificity": "concrete", "evidence": "own_work", "intent": "answer",
                "contradiction": "none", **parts}
        out = {"nextQuestionCategory": "yes", "responseIfNo": None, "isWait": False,
               "classification": "specific" if good else ("insufficient" if args.callType == "m4_domain" else "tooGeneric"),
               "confidence": 0.8, "needsFollowup": not good, "followupHint": None if good else "Ask for the check.",
               "ack": "", "reasoning": "stand-in", "answeredQuestion": "yes", "dims": dims, "toolStatuses": [],
               "chosenShape": "skip", "ackReasoning": "stand-in", "askedFor": "x", "answerGives": "x"}
        return blc.BrainCallResult(text=json.dumps(out), usage=blc.TokenUsage(inputTokens=0, outputTokens=0),
                                   latencyMs=0, model="stand-in", isFallback=False, fallbackOf=None)


def evaluator_args(cand, ans):
    track = cand["track"]
    common = {"sessionId": f"eval-{cand['id']}", "question": ans["question"], "answer": ans["answer"],
              "trackChallengeId": None, "depthRemaining": 1, "consecutiveMetaCount": 0,
              "consecutiveProtectedTopicCount": 0, "targetClaim": ans["competency"],
              "evidenceObjective": f"{ans['competency']}: a sound, complete answer to the question",
              "minimumSufficientEvidence": BAR}
    if track in ("domain", "technical") or BANK:
        apps = cand["applications"] or ["Python"]
        domain = {"domain": cand["domain"] or "Software engineering", "application": ", ".join(apps), "applications": apps}
        from buddy.services.buddy.brain.domain_interview import DEFAULT_DOMAIN_HIRING_POLICY

        stage = DOMAIN_STAGE.get(ans["type"], "app_capabilities")
        if BANK and track != "technical":
            # As in the live question-bank interview: the workbook question is a bank stage.
            stage = "bank0"
            common = {**common, "evidenceObjective": f"{ans['competency']}: a correct, specific answer to the question asked.",
                      "minimumSufficientEvidence": BANK_BAR}
        compact = (f"Conversation context:\nRole: {cand['title']} ({cand['level']})\nCurrent stage: {stage}\n"
                   f"Target claim: {ans['competency']}\n\nRecent turns:\n(none)")
        return {**common, "stageId": stage, "compactContext": compact,
                "domain": {**domain, "hiringPolicy": DEFAULT_DOMAIN_HIRING_POLICY},
                "ackDirectives": {"preferredAckShape": "skip", "availableConnectors": [], "preferredShortNodPhrase": None,
                                  "preferredOpeningVariant": None}, "toolSlots": [], "ruledOutTools": []}, stage
    stage = GENERAL_STAGE.get(ans["type"], "jobSpecificFit")
    return {**common, "stageId": stage, "nextPrimaryQuestion": "", "conversationTail": [],
            "ackPlan": {"preferredAckShape": "skip", "availableConnectors": [], "preferredShortNodPhrase": None,
                        "preferredOpeningVariant": None}}, stage


def spearman(a, b):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    if len(a) < 3:
        return None
    ra, rb = rank(a), rank(b)
    ma, mb = statistics.mean(ra), statistics.mean(rb)
    den = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** 0.5
    return round(sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / den, 3) if den else None


def agreement(pairs):
    if not pairs:
        return {}
    buddy, exp = [p[0] for p in pairs], [p[1] for p in pairs]
    good = [(a >= 4) == (e >= 4) for a, e in pairs if e != 3]
    return {"n": len(pairs), "exact": round(sum(a == e for a, e in pairs) / len(pairs), 3),
            "within1": round(sum(abs(a - e) <= 1 for a, e in pairs) / len(pairs), 3),
            "mae": round(statistics.mean(abs(a - e) for a, e in pairs), 2), "spearman": spearman(buddy, exp),
            "goodVsWeak": round(sum(good) / len(good), 3) if good else None,
            "meanBuddy": round(statistics.mean(buddy), 2), "meanExpected": round(statistics.mean(exp), 2)}


def length_baseline(rows):
    lens = sorted(len(r["answer"].split()) for r in rows)
    dist = sorted(r["expected"] for r in rows)
    cuts = [lens[min(len(lens) - 1, sum(1 for d in dist if d <= s) - 1)] for s in (1, 2, 3, 4)]
    return [(1 + sum(len(r["answer"].split()) > c for c in cuts), r["expected"]) for r in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--mode", choices=("real", "structure", "oracle"), default="structure")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--gateway", default="http://127.0.0.1:18090")
    args = ap.parse_args()
    os.environ.setdefault("BUDDY_FIDELITY_MODE", "improved")
    if args.mode == "real":
        os.environ.update(BUDDY_LLM_RUNTIME="amd_dual_gpu", BUDDY_AMD_GATEWAY_URL=args.gateway,
                          BUDDY_LLM_THINK_CALL_TYPES="qa_no_reasoning", BUDDY_AMD_SUPPRESS_THINKING="true")
    from buddy.services.buddy.brain.answer_assessment import assess
    from buddy.services.buddy.brain.response_evaluator import ResponseEvaluator

    cands = {c["id"]: c for c in load("candidates.jsonl")}
    answers = load("answers.jsonl")
    if args.only:
        wanted = set(args.only.split(","))
        answers = [a for a in answers if a["cid"] in wanted]
    if args.limit:
        answers = answers[: args.limit]
    hidden = load("hidden_labels.jsonl")
    expected = {h["qid"]: h["score"] for h in hidden if "qid" in h}
    cand_expected = {h["cid"]: h["candidateScore"] for h in hidden if "candidateScore" in h}

    if args.mode == "real":
        from buddy.db import init_db

        init_db()  # the model client logs every call; it needs its tables
        from buddy.container import Container
        from buddy.services.buddy.brain.brain_llm_client import BrainLlmClient

        model = Container.get(BrainLlmClient)
    else:
        model = StandInModel(args.mode, expected)
    judge = ResponseEvaluator(model, FilePromptStore())

    RESULTS.mkdir(parents=True, exist_ok=True)
    rows, failures = [], []
    started = time.time()
    # BUDDY_GRADE_RESCORE: also score each answer the way a finished question-bank
    # interview does (post-session, background model; backend answer_rescorer.py).
    rescore_on = args.mode == "real" and os.environ.get("BUDDY_GRADE_RESCORE", "").lower() in ("1", "true", "yes")

    def grade_one(ans):
        cand = cands[ans["cid"]]
        ev_args, stage = evaluator_args(cand, ans)
        if isinstance(model, StandInModel):
            model.current = ans["qid"]  # the oracle mode's only use of the hidden score
        t = time.perf_counter()
        try:
            fast = judge.evaluate_fast(ev_args)
        except Exception as err:  # noqa: BLE001
            return {"qid": ans["qid"], "error": repr(err)[:300]}
        ev = fast["evaluation"]
        final, notes = assess(ev, ev.get("dims"), domain="domain" in ev_args, stage_id=stage, depth_remaining=1,
                              question=ans["question"])
        score = live = final.get("answerScore")
        dims = final.get("dims")
        if rescore_on and cand["track"] != "technical" and not final.get("dontKnow"):
            from buddy.services.buddy.brain.answer_rescorer import combine, rescore

            res = rescore(model, question=ans["question"], answer=ans["answer"],
                          role=f"{cand['title']} ({cand['level']})", session_id=f"eval-{cand['id']}", live_dims=dims)
            if res:
                score, dims = combine(live, res["score"]), {**(res["parts"] or {}), "backgroundScore": res["score"]}
        return {"qid": ans["qid"], "cid": ans["cid"], "role": cand["role"], "track": cand["track"],
                "type": ans["type"], "stage": stage, "label": final.get("classification"), "score": score,
                "liveScore": live, "dims": dims, "changes": notes, "expected": expected[ans["qid"]],
                "answer": ans["answer"], "ms": round((time.perf_counter() - t) * 1000)}

    from concurrent.futures import ThreadPoolExecutor

    workers = int(os.environ.get("BUDDY_GRADE_WORKERS", "3")) if args.mode == "real" else 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(grade_one, answers))
    for result in results:
        if "error" in result:
            failures.append(result)
        else:
            rows.append(result)
    print(f"{len(rows)}/{len(answers)} graded", flush=True)
    rows.sort(key=lambda r: r["qid"])
    scored = [r for r in rows if r["score"] is not None]
    pairs = [(r["score"], r["expected"]) for r in scored]
    by_role, by_track = defaultdict(list), defaultdict(list)
    for r in scored:
        by_role[r["role"]].append((r["score"], r["expected"]))
        by_track[r["track"]].append((r["score"], r["expected"]))
    per_cand = defaultdict(list)
    for r in scored:
        per_cand[r["cid"]].append(r["score"])
    cand_pairs = [(statistics.mean(v), cand_expected[c]) for c, v in per_cand.items()]
    # Same answer text, same judgement? (215 answers repeat across candidates.)
    by_text = defaultdict(set)
    for r in scored:
        by_text[r["answer"].strip()].add(r["score"])
    repeated = [v for v in by_text.values() if len(v) >= 1]
    # Length control: does Buddy rank answers of similar length correctly?
    length_bins = defaultdict(list)
    for r in scored:
        length_bins[min(4, len(r["answer"].split()) // 12)].append((r["score"], r["expected"]))
    summary = {
        "tag": args.tag, "mode": args.mode, "answers": len(answers), "graded": len(rows), "scored": len(scored),
        "failures": failures[:20], "failureCount": len(failures), "seconds": round(time.time() - started, 1),
        "answerLevel": agreement(pairs), "lengthOnlyBaseline": agreement(length_baseline(scored)),
        "withinLengthBins": {f"{b * 12}-{b * 12 + 11} words" if b < 4 else "48+ words": agreement(v)
                             for b, v in sorted(length_bins.items())},
        "candidateLevel": {"n": len(cand_pairs), "spearman": spearman([a for a, _ in cand_pairs], [b for _, b in cand_pairs]),
                           "mae": round(statistics.mean(abs(a - b) for a, b in cand_pairs), 2) if cand_pairs else None},
        "byTrack": {k: agreement(v) for k, v in sorted(by_track.items())},
        "byRole": {k: agreement(v) for k, v in sorted(by_role.items())},
        "sameAnswerSameScore": f"{sum(1 for v in repeated if len(v) == 1)}/{len(repeated)} distinct answer texts",
        "labels": dict(sorted(defaultdict(int, {k: sum(1 for r in rows if r['label'] == k) for k in {r['label'] for r in rows}}).items(), key=str)),
    }
    (RESULTS / f"grade-{args.tag}.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / f"grade-{args.tag}-answers.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                                                            encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("mode", "answers", "graded", "scored", "failureCount", "seconds",
                                              "answerLevel", "lengthOnlyBaseline", "candidateLevel", "sameAnswerSameScore")},
                     indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
