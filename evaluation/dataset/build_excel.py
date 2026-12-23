"""Build the results workbook for the eval-dataset run.

  python evaluation/dataset/build_excel.py --run <run folder> --db <run folder>/alan.db [--grader <grade-*-answers.jsonl>] --out <file.xlsx>

Tabs
  Candidates    candidate_id, jd_id, cohort, role, level, track, jd, resume, expected score,
                Buddy's score (mean of its 1-5 answer scores), Buddy's report score, verdict, outcome
  Interview     candidate_id, jd_id, verdict, score, expected score, reason for verdict, then for
                every turn: question_k, answer_k, score_k (Buddy, 1-5), expected_k (the dataset
                score of the answer the candidate gave, when it was a dataset answer)
  Grader replay every workbook answer graded by Buddy's judge (if --grader is given)
  Summary       agreement with the expected scores, by track and cohort
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from analyze import OUTCOME, score_of  # noqa: E402

DATA = HERE / "data"
WRAP = Alignment(wrap_text=True, vertical="top")
HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="305496")


def jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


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


def turns_of(db, sid):
    rows = db.execute("select sequence_num, role, content_text, answer_classification, classification_payload "
                      "from alan_interview_turns where session_id=? order by sequence_num", (sid,)).fetchall()
    out, question = [], None
    for seq, role, text, cls, payload in rows:
        if role == "interviewer":
            question = text
            continue
        try:
            p = json.loads(payload) if isinstance(payload, str) else (payload or {})
        except ValueError:
            p = {}
        assessment = (p or {}).get("assessment") or {}
        out.append({"question": question, "answer": text, "label": cls, "score": assessment.get("answerScore"),
                    "dims": assessment.get("dims")})
    return out


def tech_bank(tech):
    """A technical interview's question-bank sections as {questions: [{question, score}]}:
    each question's score is the mean of the rubric scores of its own section."""
    stored = ((tech or {}).get("report") or {}).get("questionBank")
    if stored and stored.get("questions"):
        return {"questions": [{**q, "liveScore": None} for q in stored["questions"]]}
    sections = [s for s in ((tech or {}).get("plan") or {}).get("sections") or [] if s.get("bankQuestion")]
    if not sections:
        return None
    by_section = defaultdict(list)
    for sc in (tech or {}).get("scores") or []:
        v = sc.get("finalScore")
        if v is not None:
            by_section[sc.get("sectionId")].append(float(v))
    qs = [{"question": (s.get("inlineProblem") or {}).get("statement"),
           "score": round(statistics.mean(by_section[s["sectionId"]]), 2) if by_section.get(s["sectionId"]) else None,
           "liveScore": None} for s in sections]
    return {"questions": qs}


def sheet(wb, title, header, rows, widths=None):
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill = HEAD, FILL
    for r in rows:
        ws.append([v if not isinstance(v, str) else v[:32000] for v in r])
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    ws.freeze_panes = "B2"
    return ws


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--grader")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    run = Path(args.run)
    db = sqlite3.connect(f"file:{Path(args.db).as_posix()}?mode=ro", uri=True)
    cands = {c["id"]: c for c in jsonl(DATA / "candidates.jsonl")}
    scen = {s["id"]: s for s in jsonl(DATA / "scenarios.jsonl")}
    hidden = jsonl(DATA / "hidden_labels.jsonl")
    q_expected = {h["qid"]: h["score"] for h in hidden if "qid" in h}
    c_expected = {h["cid"]: h["candidateScore"] for h in hidden if "candidateScore" in h}
    answer_qid = {}
    for a in jsonl(DATA / "answers.jsonl"):
        answer_qid[(a["cid"], a["answer"].strip())] = a["qid"]
    grader = {x["qid"]: x for x in jsonl(args.grader)} if args.grader and Path(args.grader).exists() else {}
    fallback_used = 0

    cand_rows, interview_rows, summary_pairs, transcript_rows = [], [], defaultdict(list), []
    max_turns = 0
    order = sorted(scen, key=lambda k: (scen[k]["group"], k))
    for cid in order:
        c, s = cands[cid], scen[cid]
        path = run / f"{cid}-results.json"
        r = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        rep = r.get("report") or {}
        tech = r.get("tech") or {}
        verdict = rep.get("finalVerdict") or ((tech.get("report") or {}).get("hireLevel"))
        outcome = OUTCOME.get(rep.get("routingDecision") or r.get("recommendedAction"), r.get("recommendedAction"))
        reasons = rep.get("finalVerdictReasonBullets") or (tech.get("report") or {}).get("rulesApplied") or []
        reason = " | ".join(str(x) for x in reasons)[:2000] if isinstance(reasons, list) else str(reasons)
        turns = turns_of(db, r["sessionId"]) if r.get("sessionId") else []
        if r.get("sessionId"):
            for n, row in enumerate(db.execute(
                    "select role, content_text, answer_classification, classification_payload from alan_interview_turns "
                    "where session_id=? order by sequence_num", (r["sessionId"],)), 1):
                try:
                    pay = json.loads(row[3]) if isinstance(row[3], str) and row[3] else {}
                except ValueError:
                    pay = {}
                transcript_rows.append([cid, n, row[0], row[1], row[2], ((pay or {}).get("assessment") or {}).get("answerScore")])
        cells, scores = [], []
        bank = rep.get("questionBank") or tech_bank(tech) or {}
        if bank.get("questions"):
            # Question-bank interview: one block per workbook question, scored with
            # Buddy's final per-question score (best answer in that question's stage).
            by_question = {" ".join((a["question"] or "").split()): a for a in s["datasetAnswers"]}
            answers_given = {(t["answer"] or "").strip() for t in turns}
            for q in bank["questions"]:
                item = by_question.get(" ".join((q.get("question") or "").split()))
                qid = item["qid"] if item else None
                answer = item["answer"] if item and item["answer"].strip() in answers_given else None
                exp = q_expected.get(qid) if qid else None
                cells += [q.get("question"), answer, q.get("score"), exp, q.get("liveScore")]
                if q.get("score") is not None:
                    scores.append(q["score"])
                    if exp is not None and answer is not None:
                        summary_pairs["answers (bank questions, Buddy's final score)"].append((q["score"], exp))
                    if exp is not None and answer is not None and q.get("liveScore") is not None:
                        summary_pairs["answers (bank questions, live judge score)"].append((q["liveScore"], exp))
            max_turns = max(max_turns, len(bank["questions"]))
            turns = []
        for t in turns:
            qid = answer_qid.get((cid, (t["answer"] or "").strip()))
            exp = q_expected.get(qid) if qid else None
            if t["score"] is None and qid in grader and grader[qid].get("score") is not None:
                # The live judge did not score this turn (the technical track scores code, not
                # answers): use Buddy's own judge on the same answer from the grader replay.
                t = {**t, "score": grader[qid]["score"]}
                fallback_used += 1
            cells += [t["question"], t["answer"], t["score"], exp, None]
            if t["score"] is not None:
                scores.append(t["score"])
                if exp is not None:
                    summary_pairs["answers (dataset answers in live interviews)"].append((t["score"], exp))
        max_turns = max(max_turns, len(turns))
        buddy = round(statistics.mean(scores), 2) if scores else None
        bank = rep.get("questionBank") or {}
        if bank.get("score") is not None:
            buddy = round(float(bank["score"]), 2)  # mean of the best score per bank question
        tech_score = (tech.get("report") or {}).get("weightedScore")
        if c["track"] == "technical" and tech_score is not None:
            buddy = round(float(tech_score), 2)  # the coding round's own 1-5 rubric
        if buddy is not None:
            summary_pairs[f"candidates · {c['track']}"].append((buddy, c_expected[cid]))
            summary_pairs["candidates · all"].append((buddy, c_expected[cid]))
        status = r.get("finalStatus") or ("not run" if not r else "incomplete")
        cand_rows.append([cid, c["jdRef"], c["cohort"], c["role"], c["level"], c["track"], c["jobDescription"], c["resume"],
                          round(c_expected[cid], 2), buddy, score_of(rep, tech), verdict, outcome, len(scores), status,
                          "; ".join(r.get("errors") or [])])
        interview_rows.append([cid, c["jdRef"], verdict, buddy, round(c_expected[cid], 2), reason, *cells])

    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "Candidates", ["candidate_id", "jd_id", "cohort", "role", "level", "track", "jd", "resume",
                             "expected_score_1to5", "buddy_score_1to5", "buddy_report_score_0to100", "verdict", "outcome",
                             "answers_scored", "status", "errors"], cand_rows,
          [10, 10, 12, 18, 10, 10, 60, 60, 10, 10, 10, 14, 14, 8, 10, 30])
    head = ["candidate_id", "jd_id", "verdict", "buddy_score_1to5", "expected_score_1to5", "reason_for_verdict"]
    for k in range(1, max_turns + 1):
        head += [f"question_{k}", f"answer_{k}", f"score_{k}", f"expected_{k}", f"live_score_{k}"]
    ws = sheet(wb, "Interview", head, interview_rows, [10, 10, 14, 10, 10, 50] + [40, 40, 8, 8, 8] * max_turns)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    sheet(wb, "Transcript", ["candidate_id", "turn", "speaker", "text", "buddy_label", "buddy_live_score"],
          transcript_rows, [10, 6, 12, 100, 16, 10])
    if args.grader and Path(args.grader).exists():
        g = jsonl(args.grader)
        sheet(wb, "Grader replay", ["qid", "candidate_id", "role", "track", "question_type", "stage", "answer",
                                    "buddy_score_1to5", "expected_score_1to5", "buddy_label", "correctness", "completeness",
                                    "verification"],
              [[x["qid"], x["cid"], x["role"], x["track"], x["type"], x["stage"], x["answer"], x["score"], x["expected"],
                x["label"], (x.get("dims") or {}).get("correctness"), (x.get("dims") or {}).get("completeness"),
                (x.get("dims") or {}).get("verification")] for x in g],
              [12, 10, 18, 10, 16, 18, 60, 10, 10, 14, 12, 12, 12])
        for x in g:
            if x["score"] is not None:
                summary_pairs["grader replay · all answers"].append((x["score"], x["expected"]))
                summary_pairs[f"grader replay · {x['track']}"].append((x["score"], x["expected"]))
    rows = []
    for name, pairs in summary_pairs.items():
        if not pairs:
            continue
        a, e = [p[0] for p in pairs], [p[1] for p in pairs]
        rows.append([name, len(pairs), round(statistics.mean(abs(x - y) for x, y in pairs), 2), spearman(a, e),
                     round(sum(round(x) == round(y) for x, y in pairs) / len(pairs), 3),
                     round(sum(abs(x - y) <= 1 for x, y in pairs) / len(pairs), 3),
                     round(statistics.mean(a), 2), round(statistics.mean(e), 2)])
    rows.append([f"note: {fallback_used} interview answers carry Buddy's grader-replay score (no live score)",
                 None, None, None, None, None, None, None])
    sheet(wb, "Summary", ["comparison", "n", "mean_abs_error", "spearman", "exact", "within_1", "mean_buddy", "mean_expected"],
          rows, [44, 8, 14, 10, 8, 10, 10, 12])
    wb.save(args.out)
    print(f"wrote {args.out}: {len(cand_rows)} candidates, longest interview {max_turns} answers")


if __name__ == "__main__":
    main()
