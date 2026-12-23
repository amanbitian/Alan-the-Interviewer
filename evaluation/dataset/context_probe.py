"""Does the conversation history change the live judge's score for the same answer?

Replays stored live judge requests for answers to bank questions, as sent and with the
"Recent turns" block emptied, and compares both with the workbook labels.
  python evaluation/dataset/context_probe.py --work data/eval-bank-run2 [--n 80]
"""
import argparse
import json
import random
import re
import sqlite3
import statistics as st
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(HERE))
from grade_answers import spearman  # noqa: E402

from buddy.services.buddy.brain.answer_assessment import answer_score, parse_dims  # noqa: E402

URL = "http://127.0.0.1:18090/v1/9070xt/interviewer/chat/completions"
_RECENT = re.compile(r"(Recent turns:\n)(.*?)(\n\nQuestion asked:)", re.S)


def score(body):
    r = httpx.post(URL, json=body, timeout=120, trust_env=False).json()
    text = r["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", text, re.S)
    raw = json.loads(m.group(0)) if m else {}
    return answer_score(parse_dims(raw.get("dims")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--n", type=int, default=80)
    args = ap.parse_args()
    data = HERE / "data"
    answers = {}
    for line in (data / "answers.jsonl").read_text(encoding="utf-8").splitlines():
        a = json.loads(line)
        answers[a["answer"].strip()] = a["qid"]
    expected = {json.loads(l)["qid"]: json.loads(l)["score"] for l in (data / "hidden_labels.jsonl").read_text(encoding="utf-8").splitlines() if '"qid"' in l}
    db = sqlite3.connect(f"file:{(Path(args.work) / 'alan.db').as_posix()}?mode=ro", uri=True)
    items = []
    for (req,) in db.execute("select request from alan_llm_calls where call_type='m4_domain' and is_error=0"):
        body = json.loads(req)
        user = body["messages"][1]["content"]
        m = re.search(r"Candidate's answer: (.*?)\n\nEvaluate", user, re.S)
        if not m or "activeStageId: bank" not in user:
            continue
        qid = answers.get(m.group(1).strip())
        if qid and _RECENT.search(user):
            items.append((qid, body))
    rng = random.Random(5)
    by = {}
    for it in items:
        by.setdefault(expected[it[0]], []).append(it)
    sample = []
    for s in sorted(by):
        sample += rng.sample(by[s], min(len(by[s]), args.n // len(by)))

    def run(it):
        qid, body = it
        body = {k: v for k, v in body.items() if k != "model"}
        body.update(temperature=0, chat_template_kwargs={"enable_thinking": False})
        stripped = json.loads(json.dumps(body))
        stripped["messages"][1]["content"] = _RECENT.sub(r"\1(none)\3", stripped["messages"][1]["content"])
        return expected[qid], score(body), score(stripped)

    with ThreadPoolExecutor(max_workers=3) as ex:
        rows = [r for r in ex.map(run, sample) if r[1] is not None and r[2] is not None]
    for name, i in (("as sent (with recent turns)", 1), ("recent turns removed", 2)):
        p = [(r[i], r[0]) for r in rows]
        print(name, "n", len(p), "mean", round(st.mean(x for x, _ in p), 2), "expected", round(st.mean(y for _, y in p), 2),
              "exact", round(sum(x == y for x, y in p) / len(p), 3), "mae", round(st.mean(abs(x - y) for x, y in p), 2),
              "rho", spearman([x for x, _ in p], [y for _, y in p]))
    print("changed", sum(r[1] != r[2] for r in rows), "of", len(rows), "| mean shift", round(st.mean(r[1] - r[2] for r in rows), 2))


if __name__ == "__main__":
    main()
