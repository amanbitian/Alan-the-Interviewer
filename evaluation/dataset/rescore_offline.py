"""Recompute question-bank verdicts of a finished run with the current scoring
rule, without new model calls.

  python evaluation/dataset/rescore_offline.py --work data/eval-bank-run2 --grader <grade-*-answers.jsonl> --out data/eval-bank-run2-anchored

For each bank answer it uses the live score stored on the turn and, for an
answer to the bank question itself, the background model's score for the same
answer text from the grader replay (the re-scorer prompt sees only role,
question and answer, so it is the same judgement). Probe answers keep their live
score. Writes a copy of every <id>-results.json with `questionBank` and the
verdict recomputed by Buddy's own code (question_bank.py, answer_rescorer.combine).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace as NS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("BUDDY_FIDELITY_MODE", "improved")

from buddy.services.buddy.brain.answer_rescorer import combine  # noqa: E402
from buddy.services.buddy.brain.question_bank import BANK_PASS_SCORE, bank_decision, stage_scores  # noqa: E402
from buddy.services.buddy.domain_scoring_pipeline import DomainScoringPipeline  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--grader", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bar", type=float, default=BANK_PASS_SCORE)
    args = ap.parse_args()
    work, out = Path(args.work), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    background = {}
    for line in Path(args.grader).read_text(encoding="utf-8").splitlines():
        if line.strip():
            g = json.loads(line)
            bs = (g.get("dims") or {}).get("backgroundScore")
            if bs is not None:
                background[(g["cid"], g["answer"].strip())] = bs
    db = sqlite3.connect(f"file:{(work / 'alan.db').as_posix()}?mode=ro", uri=True)
    pipeline = DomainScoringPipeline()
    changed = 0
    for f in sorted(work.glob("AT-*-results.json")):
        cid = f.name[:6]
        r = json.loads(f.read_text(encoding="utf-8"))
        rep = r.get("report") or {}
        if not rep.get("questionBank") or not r.get("sessionId"):
            shutil.copy(f, out / f.name)
            continue
        sid = r["sessionId"]
        plan = json.loads(db.execute("select plan_json from alan_interview_plans where session_id=?", (sid,)).fetchone()[0])
        turns = [NS(id=t[0], sequence_num=t[1], role=t[2], content_text=t[3],
                    classification_payload=json.loads(t[4]) if isinstance(t[4], str) and t[4] else None)
                 for t in db.execute("select id, sequence_num, role, content_text, classification_payload "
                                     "from alan_interview_turns where session_id=? order by sequence_num", (sid,))]
        evals = [NS(turn_id=e[0], stage_id=e[1], branch_fired=e[2])
                 for e in db.execute("select turn_id, stage_id, branch_fired from alan_turn_evaluations "
                                     "where session_id=?", (sid,))]
        answers = pipeline._bank_answers(plan, turns, evals)
        for a in answers:
            if a["direct"] and not a["nonAnswer"] and a["live"] is not None:
                a["background"] = background.get((cid, a["answer"]))
                a["score"] = combine(a["live"], a["background"])
        per_stage = stage_scores(plan, [(a["stageId"], a["score"], a["direct"]) for a in answers])
        live = stage_scores(plan, [(a["stageId"], a["live"], a["direct"]) for a in answers])
        for s, lv in zip(per_stage, live):
            s["liveScore"] = lv["score"]
            s["answers"] = [{k: a[k] for k in ("turn", "direct", "live", "background", "score")}
                            for a in answers if a["stageId"] == s["stageId"]]
        decision = bank_decision(per_stage)
        if args.bar != BANK_PASS_SCORE:
            decision["decision"] = "pass" if decision["score"] is not None and decision["score"] >= args.bar else "fail"
        old = rep["questionBank"].get("score")
        rep["questionBank"] = {"score": decision["score"], "questions": per_stage,
                               "scoredBy": "live judge + background model (offline, anchored rule)"}
        rep["finalVerdict"] = "PASS" if decision["decision"] == "pass" else "FAIL"
        clear_pass = decision["decision"] == "pass" and not decision.get("borderline")
        rep["routingDecision"] = "proceedToNextStage" if clear_pass else "recruiterReview"
        rep["questionBank"]["borderline"] = bool(decision.get("borderline"))
        reasons = rep.get("finalVerdictReasonBullets") or []
        rep["finalVerdictReasonBullets"] = [decision["reason"]] + [b for b in reasons[1:] if not str(b).startswith("question bank")]
        r["report"] = rep
        r["recommendedAction"] = "proceed_to_next_stage" if clear_pass else "recruiter_review"
        changed += old != decision["score"]
        (out / f.name).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    for name in ("alan.db",):
        pass  # the workbook reads the transcript from the original database
    print(f"rescored {changed} candidate scores changed -> {out}")


if __name__ == "__main__":
    main()
