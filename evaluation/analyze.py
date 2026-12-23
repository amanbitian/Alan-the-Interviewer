"""Summarise a run_live.py output folder.

  python evaluation/analyze.py data/eval-regression-1 [--db path/to/alan.db]

Writes <out>/analysis.json and <out>/all-transcripts.txt and prints one line per
interview plus a table per persona. With --db (Buddy's database for that run) it
also reports the per-answer labels and the model calls.

Score (0-100) comes from the scorer's own ratings:
  technical  weightedScore (1-5)
  domain     the four skills: Strong 5 / Acceptable 3 / Weak 1, averaged
  general    the scorecard's mean_score (1-5)
each mapped (x - 1) / 4 * 100.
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
sys.path.insert(0, str(HERE.parent / "backend"))
from buddy.services.buddy.brain.conversation_guard import (  # noqa: E402
    REPEAT_REDIRECTS, find_repeated_answer, question_issues, question_similarity,
)

RATING = {"Strong": 5, "Acceptable": 3, "Weak": 1}
CANNED = re.compile(r"^(that helps|makes sense|got it|understood|right|i see|okay|ok)\b", re.I)
LEAK = re.compile(r"the candidate|fictional|targetClaim|stageId|\[TOOL|\{|\}", re.I)
OUTCOME = {"proceedToNextStage": "proceed", "proceed_to_next_stage": "proceed", "recruiterReview": "review",
           "recruiter_review": "review", "fraudOpsReview": "fraud review", "fraud_ops_review": "fraud review"}
# What counts as the right outcome per persona (a starting point until human labels exist).
ACCEPT = {"strong": {"proceed"}, "nervous": {"proceed"}, "average": {"proceed", "review"},
          "weak": {"review"}, "vague": {"review"}, "partial": {"review"}, "repetitive": {"review", "proceed"},
          "repeater": {"review", "proceed"}, "contradictory": {"review", "fraud review"}}


def pct(values, p):
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, max(0, round(p / 100 * len(v) + 0.5) - 1))]


def stats(values):
    return {"n": len(values), "p50": pct(values, 50), "p95": pct(values, 95), "p99": pct(values, 99),
            "max": max(values) if values else None}


def score_of(report, tech=None):
    tech_rep = ((tech or {}).get("report") or {}) if isinstance(tech, dict) else {}
    if tech_rep.get("weightedScore") is not None:
        return round((float(tech_rep["weightedScore"]) - 1) / 4 * 100)
    report = report or {}
    if report.get("weightedScore") is not None:
        return round((float(report["weightedScore"]) - 1) / 4 * 100)
    if report.get("interviewTrack") == "domain":
        vals = [RATING.get((v or {}).get("rating")) for v in (report.get("trackScores") or {}).values()]
        vals = [v for v in vals if v is not None]
        return round((statistics.mean(vals) - 1) / 4 * 100) if vals else None
    x = ((report.get("scorecard") or {}).get("overview") or {}).get("mean_score")
    return round((float(x) - 1) / 4 * 100) if x is not None else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--db")
    args = ap.parse_args()
    out = Path(args.out)
    db = sqlite3.connect(f"file:{Path(args.db).as_posix()}?mode=ro", uri=True) if args.db else None
    report, text = {}, []
    for path in sorted(out.glob("*-results.json")):
        r = json.loads(path.read_text(encoding="utf-8"))
        case = r["scenario"]
        cid = case["id"]
        ms = [m for m in r.get("measurements", [])]
        buddy = [m.get("reply") or "" for m in ms]
        answers = [m.get("candidateText") or "" for m in ms]
        dupes = [q[:140] for i, q in enumerate(buddy) if q and any(question_similarity(q, p) >= 0.8 for p in buddy[:i] if p)]
        recycled = sum(1 for i, a in enumerate(answers) if find_repeated_answer(a, answers[:i]))
        rep = r.get("report") or {}
        tech = r.get("tech") or {}
        action = OUTCOME.get(rep.get("routingDecision") or rep.get("recommendedAction") or r.get("recommendedAction"),
                             r.get("recommendedAction"))
        verdict = rep.get("finalVerdict") or rep.get("hireLevel") or ((tech.get("report") or {}).get("hireLevel"))
        row = {
            "persona": case["persona"], "role": case["roleKey"], "set": case.get("set"), "errors": r.get("errors"),
            "finalStatus": r.get("finalStatus"), "action": action, "verdict": verdict, "score": score_of(rep, tech),
            "expected": case.get("expected"), "asExpected": action in ACCEPT.get(case["persona"], set()),
            "questions": len([q for q in buddy if q]), "replyMs": stats([m["ms"] for m in ms if m.get("kind") == "text"]),
            "duplicateQuestions": dupes, "leaks": [q[:140] for q in buddy if q and LEAK.search(q)],
            "redirects": sum(1 for q in buddy if q.startswith(REPEAT_REDIRECTS)), "recycledAnswers": recycled,
            "cannedOpeners": sum(1 for q in buddy if CANNED.match(q)),
            "questionIssues": [{"issues": question_issues(q), "text": q[:120]} for q in buddy if q and question_issues(q)],
            "planReadySeconds": r.get("planReadySeconds"), "scoringSeconds": r.get("scoringSeconds"),
            "reasons": rep.get("finalVerdictReasonBullets"),
        }
        if db is not None and r.get("sessionId"):
            labels = db.execute("select answer_classification, count(*) from alan_interview_turns where session_id=? "
                                "and answer_classification is not null group by 1", (r["sessionId"],)).fetchall()
            row["answerLabels"] = dict(labels)
            calls = defaultdict(list)
            for ct, lat, q in db.execute("select call_type, latency_ms, queue_ms from alan_llm_calls where session_id=?",
                                         (r["sessionId"],)):
                calls[ct].append(lat or 0)
            row["modelCalls"] = {k: stats(v) for k, v in calls.items()}
        report[cid] = row
        tpath = out / f"{cid}-transcript.txt"
        if tpath.exists():
            text.append(f"===== {cid}\n" + tpath.read_text(encoding="utf-8") +
                        f"\nResult: {action} / {verdict} / score {row['score']}\n")
    by_persona = defaultdict(list)
    for row in report.values():
        by_persona[row["persona"]].append(row)
    summary = {p: {"n": len(rows), "asExpected": sum(r["asExpected"] for r in rows),
                   "scoreMedian": statistics.median([r["score"] for r in rows if r["score"] is not None] or [0]),
                   "actions": dict(sorted(defaultdict(int, {a: sum(1 for r in rows if r["action"] == a) for a in {r["action"] for r in rows}}).items(), key=str))}
               for p, rows in sorted(by_persona.items())}
    (out / "analysis.json").write_text(json.dumps({"interviews": report, "byPersona": summary}, indent=1, ensure_ascii=False,
                                                  default=str), encoding="utf-8")
    (out / "all-transcripts.txt").write_text("\n".join(text), encoding="utf-8")
    for cid, d in report.items():
        print(f"{cid:44} {str(d['action']):13} {str(d['verdict']):10} score={d['score']} q={d['questions']} "
              f"p50={d['replyMs']['p50']} dup={len(d['duplicateQuestions'])} leak={len(d['leaks'])} "
              f"recycled={d['recycledAnswers']} {'ok' if d['asExpected'] else 'UNEXPECTED'} {d['errors'] or ''}")
    print("\n| Persona | Interviews | Outcome as expected | Median score | Outcomes |\n|---|---|---|---|---|")
    for p, s in summary.items():
        print(f"| {p} | {s['n']} | {s['asExpected']} | {s['scoreMedian']} | {s['actions']} |")


if __name__ == "__main__":
    main()
