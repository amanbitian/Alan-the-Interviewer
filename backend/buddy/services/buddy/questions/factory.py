"""Does a question tell people apart? Its test answers are scored by the interview's own scorer.

    python -m buddy.services.buddy.questions.factory --new            every new question that has no result yet
    python -m buddy.services.buddy.questions.factory --sample 12      a few questions of every kind, as a quick check
    python -m buddy.services.buddy.questions.factory --label          write banks/labels.json from the results, no model

Results are kept in data/question-checks/scores.jsonl, one line per answer. A line belongs to the exact words of the question,
the answer and the scorer, so a stopped run goes on where it was and a changed question is scored again.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Any, Iterable, Optional

from pydantic import BaseModel, Field, StringConstraints

from buddy.config import PROJECT_ROOT
from buddy.services.buddy.blueprint import scoring, talk_bank
from buddy.services.buddy.questions import judge, quality

FOLDER = PROJECT_ROOT / "data" / "question-checks"
SCORES, CRITIC = FOLDER / "scores.jsonl", FOLDER / "critic.jsonl"
# test answer → the least and the most it may score. The order of the answers must hold as well (`problems`).
LIMITS = {"wrong": (1.0, 2.5), "half": (1.8, 3.5), "excellent": (4.0, 5.0), "short": (3.4, 5.0), "good": (3.0, 4.6),
          "right": (3.4, 5.0), "jump": (1.0, 2.6)}
SKILL_TESTS, CASE_TESTS = ("wrong", "half", "excellent", "short"), ("right", "wrong", "jump")
Record = dict[str, Any]


def tests_of(kind: str, record: Record, every: bool = False) -> dict[str, str]:
    """name → answer. The first questions of the bank have only their three examples."""
    if kind == "cases":
        return dict(record.get("tests") or {})
    found = {**(record.get("tests") or {}), "excellent": record["examples"]["excellent"]}
    if every or not record.get("tests"):
        found["good"] = record["examples"]["good"]
    return found


def stage_of(kind: str, record: Record) -> tuple[dict, str]:
    """(stage, what Buddy said before). A case is tested at its decision, after all facts were given."""
    if kind == "cases":
        stages = [talk_bank._stage("case", record, section="case_study", skill=record["type"], minutes=5, text=record["parts"][part], part=part)
                  for part in ("situation", "decision")]
        facts = " ".join(fact["answer"] for fact in record["facts"])
        causes = f" The real cause: {record['cause']}." if record.get("cause") else ""
        stages[1]["notes"] += f"{causes} The facts are: {facts}"
        return stages[1], f"{stages[0]['question']} Here is everything I know. {facts}"
    section = "skills" if kind == "skills" else "behaviour"
    return talk_bank._stage(kind, record, section=section, skill=record.get("skill") or record["values"][0], minutes=5), ""


def _key(kind: str, record: Record, name: str, answer: str) -> str:
    stage, before = stage_of(kind, record)
    text = json.dumps([stage["question"], stage["points"], stage["notes"], stage["payload"], before, answer, scoring._JUDGE], ensure_ascii=False)
    return f"{record['id']}|{name}|{hashlib.sha1(text.encode()).hexdigest()[:12]}"


def _lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass  # a line cut off by a stop
    return out


def results() -> dict[str, dict]:
    return {row["key"]: row for row in _lines(SCORES)}


def score(kind: str, record: Record, name: str, answer: str, ask) -> dict:
    stage, before = stage_of(kind, record)
    started = time.time()
    found = judge.judge(stage, answer, ask, before)
    return {"key": _key(kind, record, name, answer), "kind": kind, "id": record["id"], "test": name, "score": found["score"],
            "items": {item["key"]: item["score"] for item in found["items"]}, "proved": [p["proved"] for p in found["points"]],
            "wrong": found["wrong"], "reasons": {item["key"]: item["reason"] for item in found["items"]}, "seconds": round(time.time() - started, 1)}


def run(todo: list[tuple[str, Record, str, str]]) -> int:
    """Scores what is missing. Returns how many failed."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    done, ask, failed, started = results(), judge.asker(), 0, time.time()
    waiting = [job for job in todo if _key(*job) not in done]
    print(f"{len(todo)} answers, {len(waiting)} to score", flush=True)

    def one(job):
        try:
            return score(*job, ask)
        except Exception as err:  # noqa: BLE001 - counted, and tried again in the next run
            return f"{job[1]['id']} {job[2]}: {type(err).__name__}"

    with open(SCORES, "a", encoding="utf-8") as out, ThreadPoolExecutor(judge.AT_ONCE) as pool:
        for number, row in enumerate(pool.map(one, waiting), 1):
            if isinstance(row, str):
                failed += 1
                print("failed:", row, flush=True)
                continue
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if number % 50 == 0:
                print(f"{number}/{len(waiting)} in {(time.time() - started) / 60:.0f} min", flush=True)
    return failed


# ── what the scores say ──────────────────────────────────────────────────────
def problems(scores: dict[str, Optional[float]]) -> list[str]:
    """Empty when the test answers of one question land where they should, in the right order."""
    found = []
    for name, value in scores.items():
        low, high = LIMITS[name]
        if value is None:
            found.append(f"{name} got no score")
        elif not low <= value <= high:
            found.append(f"{name} scored {value:.1f}, expected {low} to {high}")
    order = [scores[n] for n in ("excellent", "good", "half", "wrong") if scores.get(n) is not None]
    if any(a <= b for a, b in zip(order, order[1:])):
        found.append("the answers are not in the right order")
    if scores.get("right") is not None and any(scores["right"] - (scores.get(n) or 0) < 0.8 for n in ("wrong", "jump") if n in scores):
        found.append("the right cause is not clearly better")
    return found


def scores_of(kind: str, record: Record, done: dict[str, dict], every: bool = False) -> dict[str, Optional[float]]:
    return {name: done[key]["score"] for name, answer in tests_of(kind, record, every).items() if (key := _key(kind, record, name, answer)) in done}


def summary(jobs: Iterable[tuple[str, Record]]) -> str:
    done, by_test, bad, right = results(), defaultdict(list), {}, 0
    jobs = list(jobs)
    for kind, record in jobs:
        got = scores_of(kind, record, done)
        for name, value in got.items():
            if value is not None:
                by_test[name].append(value)
        if len(got) < len(tests_of(kind, record)):
            continue
        if found := problems(got):
            bad[record["id"]] = found
        else:
            right += 1
    lines = [f"{right} questions fine, {len(bad)} not, {len(jobs) - right - len(bad)} not complete"]
    for name, values in by_test.items():
        low, high = LIMITS[name]
        inside = sum(low <= v <= high for v in values)
        lines.append(f"  {name:10} average {sum(values) / len(values):.2f}, {inside} of {len(values)} between {low} and {high}")
    lines += [f"  {n:4}  {what}" for what, n in Counter(p.split(" scored")[0] for ps in bad.values() for p in ps).most_common(8)]
    return "\n".join(lines + [f"  {name}: {'; '.join(ps)}" for name, ps in list(bad.items())[:400]])


# ── the critic ───────────────────────────────────────────────────────────────
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


class Critique(BaseModel):
    falseStatements: list[Short] = Field(max_length=4)
    oneTopic: int = Field(ge=0, le=2)
    level: int = Field(ge=0, le=2)
    real: int = Field(ge=0, le=2)
    exactPoints: int = Field(ge=0, le=2)
    missingRightWay: Short
    advice: Short


_CRITIC = (
    "You check interview questions before they are used. Be strict and concrete. You get a question, the points a good answer must "
    "prove, typical wrong claims and an excellent example answer.\n"
    "falseStatements: sentences in the points, the wrong claims' corrections or the excellent answer that are technically false. Quote them "
    "shortly and say why. A simplification or a rounded example number is not false. Usually this list is empty.\n"
    "oneTopic: 2 = one clear topic, 1 = a little mixed, 0 = really two questions.\n"
    "level: 2 = fits the given level, 1 = slightly too easy or too hard, 0 = wrong level. Easy asks for one idea. Medium asks for a choice "
    "with a reason or a real fault. Hard has several things that pull in different directions, with a limit.\n"
    "real: 2 = a work situation with a limit of time, money, size or risk, 1 = a situation without a limit, 0 = a textbook question.\n"
    "exactPoints: 2 = every point is specific to this question, 1 = one is general, 0 = most would fit any question.\n"
    "missingRightWay: another right way to answer that the points would punish, or empty.\n"
    "advice: the one change that would help most, or empty."
)


def criticise(records: list[Record]) -> int:
    """A second reader. It is another model than the one that wrote the question."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    ask = judge.asker()
    text = lambda r: (  # noqa: E731
        f"Topic: {r.get('skill') or ', '.join(r.get('values') or [])}. Kind: {r.get('family') or 'story'}. Level: {r['difficulty']}.\nQuestion: {r['question']}\n"
        "Points:\n" + "\n".join(f"- {p['point']}" for p in r["points"]) + "\nWrong claims:\n"
        + "\n".join(f"- {m['says']} (Buddy asks: {m['ask']})" for m in r.get("mistakes") or [])
        + f"\nExcellent answer: {r['examples']['excellent']}")
    key = lambda r: f"{r['id']}|{hashlib.sha1((text(r) + _CRITIC).encode()).hexdigest()[:12]}"  # noqa: E731
    done = {row["key"] for row in _lines(CRITIC)}
    waiting = [r for r in records if key(r) not in done]
    print(f"critic: {len(waiting)} of {len(records)} to read", flush=True)

    def one(r):
        try:
            return {"key": key(r), "id": r["id"], **ask(Critique, "critic", _CRITIC, text(r), 700).model_dump()}
        except Exception as err:  # noqa: BLE001
            return f"{r['id']}: {type(err).__name__}"

    failed = 0
    with open(CRITIC, "a", encoding="utf-8") as out, ThreadPoolExecutor(judge.AT_ONCE) as pool:
        for row in pool.map(one, waiting):
            if isinstance(row, str):
                failed += 1
                print("failed:", row, flush=True)
            else:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
    return failed


# ── labels ───────────────────────────────────────────────────────────────────
def new_records(kind: str) -> list[Record]:
    first = {r["id"] for r in talk_bank._read(talk_bank.BANKS / f"{kind}.json")}
    return [r for r in talk_bank.every_record(kind) if r["id"] not in first]


def write_labels() -> dict[str, int]:
    """checked = every test answer landed and the code checks pass. Everything else stays a draft and is not used.
    A label a person gave ("retired", or "live" = reviewed) is kept."""
    done, critic = results(), {row["id"]: row for row in _lines(CRITIC)}
    labels = {k: v for k, v in talk_bank.labels().items() if v["label"] in ("retired", "live")}
    counts: Counter = Counter()
    for kind in ("skills", "cases", "behaviour"):
        for record in new_records(kind):
            if record["id"] in labels:
                continue
            got = scores_of(kind, record, done)
            why = ["not tested yet"] if len(got) < len(tests_of(kind, record)) else problems(got)
            if kind == "skills":
                why += quality.skill_problems(record)
            label = "draft" if why else "checked"
            counts[f"{kind} {label}"] += 1
            read = critic.get(record["id"])
            labels[record["id"]] = {"label": label, "version": record.get("version", 1), "results": {k: v for k, v in got.items()},
                                    **({"why": why} if why else {}),
                                    **({"critic": {k: v for k, v in read.items() if k not in ("key", "id")}} if read else {})}
    (talk_bank.BANKS / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    talk_bank.reload()
    return dict(counts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--new", action="store_true", help="all new questions")
    parser.add_argument("--first", action="store_true", help="a sample of the first 190 questions as well")
    parser.add_argument("--sample", type=int, default=0, help="only this many questions, picked by chance")
    parser.add_argument("--kind", choices=("skills", "cases", "behaviour"))
    parser.add_argument("--ids", default="", help="only ids that start with one of these, separated by commas")
    parser.add_argument("--critic", action="store_true", help="let the critic read them too")
    parser.add_argument("--label", action="store_true", help="write the labels from the results")
    args = parser.parse_args()
    kinds = [args.kind] if args.kind else ["skills", "cases", "behaviour"]
    jobs = [(kind, record) for kind in kinds for record in new_records(kind)]
    if args.first or not jobs:
        old = [(kind, r) for kind in kinds if kind != "cases" for r in talk_bank._read(talk_bank.BANKS / f"{kind}.json")]
        jobs += random.Random(3).sample(old, min(len(old), 24))
    if args.ids:
        jobs = [job for job in jobs if job[1]["id"].startswith(tuple(args.ids.split(",")))]
    if args.sample:
        jobs = random.Random(5).sample(jobs, min(args.sample, len(jobs)))
    failed = 0
    if args.critic:
        failed += criticise([record for kind, record in jobs if kind != "cases"])
    if args.new or args.sample or args.ids or args.first:
        failed += run([(kind, record, name, answer) for kind, record in jobs for name, answer in tests_of(kind, record).items()])
        print(summary(jobs))
    if args.label:
        print("labels:", write_labels())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
