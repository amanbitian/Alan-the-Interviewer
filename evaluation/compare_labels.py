"""Compare Buddy's assessments with independent human labels.

  python evaluation/compare_labels.py --run data/eval-x --db data/eval-x/alan.db --labels labels.jsonl [--map map.json]

labels.jsonl: one JSON object per line, written by human reviewers who did NOT
see Buddy's output. `interview` is the scenario id (run_live.py) or the Buddy
session id.

  {"interview": "...", "level": "answer", "turn": 12, "label": "good"}
       one candidate answer (turn = its sequence number in the transcript);
       labels: good | weak | off_target | non_answer
  {"interview": "...", "level": "competency", "name": "applicationProficiency", "label": "strong"}
       domain skills (applicationProficiency, workflowExecution, systematicDecomposition,
       outputAndVerification), technical rubric dimensions, or "claim:<stageId>" for a
       résumé claim on the general track; labels: strong | acceptable | weak  (claims:
       supported | partial | concerning)
  {"interview": "...", "level": "integrity", "label": "clean"}
       clean | concern | fraud
  {"interview": "...", "level": "outcome", "label": "proceed"}
       proceed | review | fraud review

--map: optional JSON {"<their label>": "<label above>"} when a dataset uses
other words. Prints agreement, Cohen's kappa and a confusion table per level,
and writes <run>/label-comparison.json.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ANSWER = {"specific": "good", "livenessComplied": "good", "evasive": "off_target", "scopeMismatch": "off_target",
          "unclear": "non_answer"}
RATING = {"Strong": "strong", "Acceptable": "acceptable", "Weak": "weak"}
CLAIM = {"SUPPORTED": "supported", "PARTIALLY_SUPPORTED": "partial", "CONCERNING": "concerning"}
OUTCOME = {"proceedToNextStage": "proceed", "proceed_to_next_stage": "proceed", "recruiterReview": "review",
           "recruiter_review": "review", "fraudOpsReview": "fraud review", "fraud_ops_review": "fraud review"}


def kappa(pairs):
    if not pairs:
        return None
    n = len(pairs)
    agree = sum(1 for a, b in pairs if a == b) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(ca[k] * cb.get(k, 0) for k in ca) / (n * n)
    return round((agree - expected) / (1 - expected), 3) if expected < 1 else 1.0


def buddy_labels(run: Path, db: sqlite3.Connection | None) -> dict:
    """{(interview, level, key): label} for everything Buddy decided."""
    out = {}
    for path in run.glob("*-results.json"):
        r = json.loads(path.read_text(encoding="utf-8"))
        cid, sid = r["scenario"]["id"], r.get("sessionId")
        rep = r.get("report") or {}
        tech = ((r.get("tech") or {}).get("report") or {})
        for interview in {cid, sid} - {None}:
            outcome = OUTCOME.get(rep.get("routingDecision") or rep.get("recommendedAction") or r.get("recommendedAction"))
            if outcome:
                out[(interview, "outcome", "")] = outcome
            verdict = rep.get("finalVerdict") or tech.get("hireLevel")
            fraud = (rep.get("routingDecision") in ("fraudOpsReview",) or verdict == "FAKE")
            concern = verdict in ("UNCERTAIN",) or bool(rep.get("flaggedConcerns"))
            out[(interview, "integrity", "")] = "fraud" if fraud else ("concern" if concern else "clean")
            for name, v in (rep.get("trackScores") or {}).items():
                if isinstance(v, dict) and v.get("rating") in RATING:
                    out[(interview, "competency", name)] = RATING[v["rating"]]
            for c in rep.get("claimAssessments") or []:
                if c.get("status") in CLAIM:
                    out[(interview, "competency", f"claim:{c.get('stageId')}")] = CLAIM[c["status"]]
            for name, v in (tech.get("dimensionScores") or {}).items():
                score = (v or {}).get("score") if isinstance(v, dict) else None
                if score is not None:
                    out[(interview, "competency", name)] = "strong" if score >= 4 else ("acceptable" if score >= 3 else "weak")
            if db is not None and sid:
                for seq, cls, payload in db.execute(
                        "select sequence_num, answer_classification, classification_payload from alan_interview_turns "
                        "where session_id=? and role='candidate' and answer_classification is not null", (sid,)):
                    brain = None
                    try:
                        brain = (json.loads(payload) if isinstance(payload, str) else payload or {}).get("brainClassification")
                    except (TypeError, ValueError):
                        pass
                    label = ANSWER.get(brain or cls, "weak")
                    out[(interview, "answer", str(seq))] = label
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--db")
    ap.add_argument("--labels", required=True)
    ap.add_argument("--map")
    args = ap.parse_args()
    run = Path(args.run)
    db = sqlite3.connect(f"file:{Path(args.db).as_posix()}?mode=ro", uri=True) if args.db else None
    mapping = json.loads(Path(args.map).read_text(encoding="utf-8")) if args.map else {}
    buddy = buddy_labels(run, db)
    pairs = defaultdict(list)
    missing = Counter()
    for line in Path(args.labels).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        h = json.loads(line)
        level = h["level"]
        key = str(h.get("turn") if level == "answer" else h.get("name", ""))
        human = mapping.get(h["label"], h["label"]).lower()
        mine = buddy.get((h["interview"], level, key))
        if mine is None:
            missing[level] += 1
            continue
        pairs[level].append((human, mine))
    result = {}
    for level, ps in sorted(pairs.items()):
        confusion = Counter(f"human={a} | buddy={b}" for a, b in ps)
        result[level] = {"n": len(ps), "agreement": round(sum(a == b for a, b in ps) / len(ps), 3), "kappa": kappa(ps),
                         "notFoundInBuddy": missing[level], "confusion": dict(confusion.most_common())}
        print(f"\n{level}: n={len(ps)} agreement={result[level]['agreement']:.1%} kappa={result[level]['kappa']} "
              f"(not found in Buddy's output: {missing[level]})")
        for k, v in confusion.most_common():
            print(f"   {v:4}  {k}")
    (run / "label-comparison.json").write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
