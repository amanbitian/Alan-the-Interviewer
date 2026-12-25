"""How good is the scorer? Test answers and saved graded answers go through it, and the numbers come out.

    python -m buddy.services.buddy.questions.scorer_test development
    python -m buddy.services.buddy.questions.scorer_test choice --thinking
    python -m buddy.services.buddy.questions.scorer_test locked         only for a finished change

Everything about one topic (or one case story) stays in one set, so a question used to improve the scorer never tests it.
The locked set is opened once for a finished change. Results: data/question-checks/scorer-<set>-<name>.jsonl.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from buddy.config import PROJECT_ROOT
from buddy.services.buddy.blueprint import talk_bank
from buddy.services.buddy.questions import factory, judge

SETS = ("development", "choice", "locked")
SAVED = PROJECT_ROOT / "evaluation" / "dataset" / "data"
QUESTIONS = {"development": 14, "choice": 10, "locked": 10}
GRADED = {"development": 20, "choice": 40, "locked": 50}


def _number(text: str) -> int:
    return int(hashlib.sha1(text.encode()).hexdigest()[:8], 16)


def set_of(kind: str, record: dict) -> str:
    """60 / 20 / 20, by topic or story."""
    about = record["id"].rsplit("-", 1)[0] if kind == "cases" else record.get("concept") or record["id"]
    place = _number(about) % 10
    return SETS[0] if place < 6 else SETS[1] if place < 8 else SETS[2]


def test_questions(name: str) -> list[tuple[str, dict]]:
    mine = [("skills", r) for r in factory.new_records("skills") if set_of("skills", r) == name]
    return sorted(mine, key=lambda job: _number(job[1]["id"]))[: QUESTIONS[name]]


def saved_answers(name: str, more: int = 0) -> list[dict]:
    """Graded answers of the workbook. `more` = that many others of the same set, which the usual run never uses. The locked ones come only from group 4, without questions that other groups share."""
    read = lambda file: [json.loads(line) for line in (SAVED / file).read_text(encoding="utf-8").splitlines()]  # noqa: E731
    folds = json.loads((SAVED / "role_folds.json").read_text(encoding="utf-8"))
    group = {role: fold for fold, roles in folds.items() for role in roles}
    person = {c["id"]: c for c in read("candidates.jsonl")}
    grades = {g["qid"]: g for g in read("hidden_labels.jsonl") if "qid" in g}
    rows = [{**a, **grades[a["qid"]], "group": group[person[a["cid"]]["role"]], "role": person[a["cid"]]["role"], "level": person[a["cid"]]["level"]}
            for a in read("answers.jsonl") if a["qid"] in grades and "sum" not in a["type"].lower() and len(a["answer"].split()) > 5]
    where = defaultdict(set)
    for row in rows:
        where[row["question"]].add(row["group"])
    if name == "locked":
        rows = [r for r in rows if where[r["question"]] == {"fold4"}]
    else:
        rows = [r for r in rows if "fold4" not in where[r["question"]] and (_number(r["question"]) % 4 != 0) == (name == "development")]
    # The same number of answers for every grade, as far as there are enough.
    by_grade: dict[Any, list] = defaultdict(list)
    for row in sorted(rows, key=lambda r: _number(r["qid"])):
        by_grade[row["score"]].append(row)
    picked: list[dict] = []
    while len(picked) < min(GRADED[name] + more, len(rows)):
        for grade in sorted(by_grade):
            if by_grade[grade]:
                picked.append(by_grade[grade].pop(0))
    return picked[GRADED[name]: GRADED[name] + more] if more else picked[: GRADED[name]]


def saved_stage(row: dict) -> dict:
    section = "projects" if "sum" in row["type"].lower() or "own" in row["type"].lower() else "skills"
    points = [s.strip() for s in re.split(r"(?<=[.?!])\s+(?=[A-Z])", row["reference"]) if len(s.split()) > 3][:5]
    return {"id": "s1", "group": "s1", "section": section, "difficulty": "medium", "skill": row["competency"], "question": row["question"], "part": None,
            "points": [{"point": p, "probe": "", "hint": ""} for p in points], "facts": [], "notes": "", "minutes": 5, "payload": {},
            "source": {"type": "bank", "ref": row["qid"], "note": ""}}


def run(name: str, ask, messages=None, more: int = 0) -> list[dict]:
    extra = {"messages": messages} if messages else {}
    jobs = []
    for kind, record in [] if more else test_questions(name):
        stage, before = factory.stage_of(kind, record)
        jobs += [({"set": "tests", "id": record["id"], "test": test}, stage, answer, before) for test, answer in factory.tests_of(kind, record).items()]
    jobs += [({"set": "graded", "id": r["qid"], "grade": r["score"], "role": r["role"], "level": r["level"], "words": len(r["answer"].split())},
              saved_stage(r), r["answer"], "") for r in saved_answers(name, more)]

    def one(job):
        about, stage, answer, before = job
        started = time.time()
        try:
            found = judge.judge(stage, answer, ask, before, **extra)
        except Exception as err:  # noqa: BLE001 - shown as a failure
            return {**about, "score": None, "error": type(err).__name__, "seconds": round(time.time() - started, 1)}
        return {**about, "score": found["score"], "items": {i["key"]: i["score"] for i in found["items"]}, "proved": [p["proved"] for p in found["points"]],
                "wrong": found["wrong"], "seconds": round(time.time() - started, 1)}

    with ThreadPoolExecutor(judge.AT_ONCE) as pool:
        return list(pool.map(one, jobs))


def kappa(pairs: list[tuple[float, float]]) -> float:
    """Agreement beyond luck on whole scores, a larger distance counts more."""
    pairs = [(round(a), round(b)) for a, b in pairs]
    seen = sum((a - b) ** 2 for a, b in pairs) / len(pairs)
    luck = sum((a - b) ** 2 for a, _ in pairs for _, b in pairs) / len(pairs) ** 2
    return 1 - seen / luck if luck else 1.0


def same_ranking(pairs: list[tuple[float, float]]) -> float:
    """1 = both put the answers in the same order, 0 = no relation. It doesn't matter that one scale is stricter (Spearman)."""
    def places(values: list[float]) -> list[float]:
        ordered = sorted(values)
        return [ordered.index(v) + (ordered.count(v) - 1) / 2 for v in values]

    a, b = places([p[0] for p in pairs]), places([p[1] for p in pairs])
    middle = (len(pairs) - 1) / 2
    spread = (sum((x - middle) ** 2 for x in a) * sum((y - middle) ** 2 for y in b)) ** 0.5
    return sum((x - middle) * (y - middle) for x, y in zip(a, b)) / spread if spread else 1.0


def numbers(rows: list[dict]) -> dict[str, Any]:
    out: dict[str, Any] = {"answers": len(rows), "failed": sum(r["score"] is None for r in rows),
                           "secondsPerAnswer": round(sum(r["seconds"] for r in rows) / len(rows), 1)}
    graded = [(r["score"], r["grade"]) for r in rows if r["set"] == "graded" and r["score"] is not None]
    if graded:
        out |= {"distance": round(sum(abs(a - b) for a, b in graded) / len(graded), 2), "tooKind": round(sum(a - b for a, b in graded) / len(graded), 2),
                "kappa": round(kappa(graded), 2), "sameRanking": round(same_ranking(graded), 2),
                "tooKindByGrade": {g: round(sum(a - b for a, b in graded if b == g) / n, 1) for g in sorted({b for _, b in graded}) if (n := sum(b == g for _, b in graded))},
                "same": f"{sum(round(a) == b for a, b in graded)}/{len(graded)}"}
    tests: dict[str, dict] = defaultdict(dict)
    for r in rows:
        if r["set"] == "tests":
            tests[r["id"]][r["test"]] = r["score"]
    if tests:
        full = [t for t in tests.values() if all(v is not None for v in t.values())]
        out |= {"rightOrder": f"{sum(t['excellent'] > t['half'] > t['wrong'] for t in full)}/{len(full)}",
                "wrongNoticed": f"{sum(t['wrong'] <= 2.5 for t in full)}/{len(full)}",
                "shortFair": f"{sum(t['short'] >= 3.7 for t in full)}/{len(full)}",
                "average": {n: round(sum(t[n] for t in full) / len(full), 2) for n in ("wrong", "half", "short", "excellent")},
                "allFine": f"{sum(not factory.problems(t) for t in full)}/{len(full)}"}
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("set", choices=SETS)
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--more", type=int, default=0, help="this many other graded answers instead, never used before")
    parser.add_argument("--name", default="now")
    args = parser.parse_args()
    rows = run(args.set, judge.asker(thinking=args.thinking), more=args.more)
    factory.FOLDER.mkdir(parents=True, exist_ok=True)
    with open(factory.FOLDER / f"scorer-{args.set}-{args.name}.jsonl", "w", encoding="utf-8") as out:
        out.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    print(json.dumps(numbers(rows), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
