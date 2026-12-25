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
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Iterable, Optional

from pydantic import BaseModel, Field, StringConstraints

from buddy.config import PROJECT_ROOT
from buddy.services.buddy.blueprint import rules, scoring, talk_bank
from buddy.services.buddy.questions import judge, quality

FOLDER = PROJECT_ROOT / "data" / "question-checks"
SCORES, CRITIC = FOLDER / "scores.jsonl", FOLDER / "critic.jsonl"
ANSWERS, CLEARED = talk_bank.BANKS / "more_answers.json", talk_bank.BANKS / "critic_cleared.json"
# test answer → the least and the most it may score. The order of the answers must hold as well (`problems`).
LIMITS = {"wrong": (1.0, 2.5), "buzzwords": (1.0, 2.5), "half": (1.8, 3.5), "excellent": (4.0, 5.0), "short": (3.4, 5.0), "good": (3.0, 5.0),
          "other": (3.4, 5.0), "right": (3.4, 5.0), "jump": (1.0, 2.6)}
NOISE = 0.3
Record = dict[str, Any]


def tests_of(kind: str, record: Record) -> dict[str, str]:
    """name → answer. Up to seven for a skill; the first questions of the bank have only their examples."""
    if kind == "cases":
        return {**(record.get("tests") or {}), **more_answers().get(record["id"], {})}
    return {**(record.get("tests") or {}), "good": record["examples"]["good"], "excellent": record["examples"]["excellent"],
            **more_answers().get(record["id"], {})}


@lru_cache(maxsize=1)
def more_answers() -> dict[str, dict[str, str]]:
    """question id → {"buzzwords", "other"}: two test answers written by the model (`write_answers`)."""
    return json.loads(ANSWERS.read_text(encoding="utf-8")) if ANSWERS.exists() else {}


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
    """Every saved score, with today's rules for the least score. So a new rule needs no new reading by the model."""
    main = {r["id"]: [p.get("core", True) for p in r["points"]] for kind in ("skills", "behaviour") for r in talk_bank.every_record(kind)}
    return {row["key"]: _settled(row, main.get(row["id"], [])) for row in _lines(SCORES)}


def _settled(row: dict, main: list[bool]) -> dict:
    if row["kind"] == "cases" or len(main) != len(row["proved"]):
        return row
    least = scoring.least_score(row["kind"], [{"proved": p, "core": c} for p, c in zip(row["proved"], main)], row["wrong"])
    items = {key: scoring._raised(key, value, least) for key, value in row["items"].items()}
    share = {item["key"]: item["share"] for item in rules.RUBRIC[row["kind"]]}
    weight = sum(share[key] for key, value in items.items() if value is not None)
    total = sum(share[key] * value for key, value in items.items() if value is not None)
    return {**row, "items": items, "score": scoring.round2(total / weight) if weight else None}


def score(kind: str, record: Record, name: str, answer: str, ask) -> dict:
    stage, before = stage_of(kind, record)
    started = time.time()
    found = judge.judge(stage, answer, ask, before)
    return {"key": _key(kind, record, name, answer), "kind": kind, "id": record["id"], "test": name, "question": stage["question"],
            "answer": answer, "score": found["score"],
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
    # The scale calls both the good and the half answer "the main idea is right", so these two may be as close as two readings are.
    close = scores.get("good") is not None and scores.get("half") is not None
    if any(a <= b - (NOISE if close and (a, b) == (scores["good"], scores["half"]) else 0) for a, b in zip(order, order[1:])):
        found.append("the answers are not in the right order")
    if scores.get("right") is not None and any(scores["right"] - (scores.get(n) or 0) < 0.8 for n in ("wrong", "jump") if n in scores):
        found.append("the right cause is not clearly better")
    return found


def scores_of(kind: str, record: Record, done: dict[str, dict]) -> dict[str, Optional[float]]:
    return {name: done[key]["score"] for name, answer in tests_of(kind, record).items() if (key := _key(kind, record, name, answer)) in done}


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


def _critic_text(r: Record) -> str:
    return (
        f"Topic: {r.get('skill') or ', '.join(r.get('values') or [])}. Kind: {r.get('family') or 'story'}. Level: {r['difficulty']}.\nQuestion: {r['question']}\n"
        "Points:\n" + "\n".join(f"- {p['point']}" for p in r["points"]) + "\nWrong claims:\n"
        + "\n".join(f"- {m['says']} (Buddy asks: {m['ask']})" for m in r.get("mistakes") or [])
        + f"\nExcellent answer: {r['examples']['excellent']}")


def _critic_key(r: Record) -> str:
    return f"{r['id']}|{hashlib.sha1((_critic_text(r) + _CRITIC).encode()).hexdigest()[:12]}"


def cleared() -> dict[str, str]:
    """critic key → why a statement the critic called false is right. The critic is often wrong itself, so each case is read."""
    return json.loads(CLEARED.read_text(encoding="utf-8")) if CLEARED.exists() else {}


def critic_problems(read: Optional[dict]) -> list[str]:
    """The part of the question rubric that the critic decides: 2 points each for one topic, the level, a real situation and
    exact points. The six rows that code checks must be right anyway, so 16 of 20 means at least 4 of these 8."""
    if read is None:
        return ["not read by the critic yet"]
    marks = [read[name] for name in ("oneTopic", "level", "real", "exactPoints")]
    found = [f"the critic gave {12 + sum(marks)} of 20"] if sum(marks) < 4 else []
    if read["exactPoints"] < 2:
        found.append("the points are too general")
    if read["falseStatements"] and read["key"] not in cleared():
        found.append("the critic doubts a statement")
    return found


def criticise(records: list[Record]) -> int:
    """A second reader. It is another model than the one that wrote the question."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    ask = judge.asker()
    done = {row["key"] for row in _lines(CRITIC)}
    waiting = [r for r in records if _critic_key(r) not in done]
    print(f"critic: {len(waiting)} of {len(records)} to read", flush=True)

    def one(r):
        try:
            return {"key": _critic_key(r), "id": r["id"], **ask(Critique, "critic", _CRITIC, _critic_text(r), 700).model_dump()}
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


# ── two more test answers ────────────────────────────────────────────────────
Spoken = Annotated[str, StringConstraints(strip_whitespace=True, min_length=80, max_length=1200)]


class Buzzwords(BaseModel):
    answer: Spoken


class OtherWay(BaseModel):
    answer: Spoken


class WrittenAnswer(BaseModel):
    answer: Spoken


_BUZZWORDS = (
    "You play somebody in a job interview who has only heard the words of this subject. Write what they say: 50 to 80 words, first person, "
    "sure of themselves. They list at least six real terms, tools or methods of the subject, say how much they like or have used them, "
    "and call their work modern, robust or scalable. They never get to the question: nothing about the situation in it, no cause, no "
    "step, no reason, no number, and never what a term does or what it is good for. Somebody who knows the subject must learn nothing."
)
_OTHER_WAY = (
    "You write a test answer for a spoken interview question: an expert who does one thing in another way than most people. You get "
    "the question, the points of the usual answer and the other way. 90 to 140 words, first person, plain spoken sentences. It must be "
    "technically right and answer everything the question asks. The other way is often only one step of the answer, so build a whole "
    "answer around it: meet every point marked (main) in your own words, or say how the other way makes it unnecessary. Say what they do, "
    "why it works here, how they check it, and where it stops working. Do not say that it is another way."
)


# The first 190 questions were written before there were test answers.
_FROM_POINTS = {
    "wrong": "a confident candidate who is simply wrong. 40 to 60 words, first person, sure of themselves. They choose a plan that a "
             "specialist would call a clear mistake here, and give a wrong reason for it. No point of the list is met, not even partly",
    "half": "an average candidate. 40 to 60 words, first person. They meet the first point of the list well and in a concrete way. They say "
            "nothing at all about the other points, and nothing wrong",
    "short": "an expert who is short. 28 to 42 words, first person. Every point of the list is met, each with something concrete from this "
             "situation, such as a step, a number or a check. No introduction and no summary",
}
_FROM_CASE = {
    "right": "a strong candidate who has read all facts. 70 to 110 words, first person. They decide clearly, meet every point of the list, use "
             "the numbers of the facts correctly, and name a risk and what would make them turn back",
    "wrong": "a confident candidate who misreads the facts. 45 to 70 words, first person. They decide for something that the facts speak "
             "against, use a number wrongly, and see no risk. No point of the list is met",
    "jump": "a candidate who jumps to a solution. 25 to 45 words, first person. They name one ready solution without looking at a single "
            "fact, without a reason, a number or a risk",
}


def _missing(kind: str, record: Record, have: dict[str, str]) -> list[tuple[str, type, str, str]]:
    """(name, answer model, instruction, text) of the answers this older question still needs."""
    if record.get("tests"):
        return []
    stage, before = stage_of(kind, record)
    text = (f"{before}\n" if before else "") + f"Question: {stage['question']}\nPoints:\n" + "\n".join(f"- {p['point']}" for p in stage["points"])
    text += f"\nNotes for the interviewer: {stage['notes']}" if stage["notes"] else ""
    story = " It is a story from their own work that they made up, with a place, a problem and what happened." if kind == "behaviour" else ""
    return [(name, WrittenAnswer, f"You write a test answer for a spoken interview question: {who}.{story} Plain spoken sentences, no list.", text)
            for name, who in (_FROM_CASE if kind == "cases" else _FROM_POINTS).items() if name not in have]


def drop_missed(name: str) -> int:
    """Forgets the written answers of one sort that did not land, so that `write_answers` writes them again."""
    done, answers = results(), {k: dict(v) for k, v in more_answers().items()}
    (low, high), dropped = LIMITS[name], 0
    for record in talk_bank.every_record("skills"):
        got = scores_of("skills", record, done)
        if name in got and not (got[name] is not None and low <= got[name] <= high) and answers.get(record["id"], {}).pop(name, None):
            dropped += 1
    ANSWERS.write_text(json.dumps(answers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    more_answers.cache_clear()
    return dropped


def write_answers(jobs: list[tuple[str, Record]]) -> int:
    """A sure voice full of buzzwords, and another right way. The model writes them, so that not all answers come from one writer. It
    never sees the other answers. The first 190 questions get their other test answers here too. What exists already is kept."""
    ask, answers = judge.asker(temperature=0.6, seed=7), {k: dict(v) for k, v in more_answers().items()}
    todo = []
    for kind, record in jobs:
        have = answers.get(record["id"], {})
        if kind != "cases" and "buzzwords" not in have:
            todo.append((record, "buzzwords", Buzzwords, _BUZZWORDS, None))
        if kind == "skills" and "other" not in have and record.get("otherWays"):
            todo.append((record, "other", OtherWay, _OTHER_WAY, f"\nThe other way: {record['otherWays'][0]}"))
        todo += [(record, *job) for job in _missing(kind, record, have)]
    print(f"answers: {len(todo)} to write", flush=True)

    def one(job) -> bool:
        record, name, model, system, more = job
        text = more if model is WrittenAnswer else f"Question: {record['question']}"
        if name == "other":     # only here: the first try showed them for the buzzwords too, and the empty answer was then full of the right ideas
            text += "\nPoints:\n" + "\n".join(f"- {p['point']}{' (main)' if p.get('core', True) else ''}" for p in record["points"]) + more
        try:
            answers.setdefault(record["id"], {})[name] = " ".join(ask(model, "answers", system, text, 400).answer.split())
            return True
        except Exception as err:  # noqa: BLE001 - counted, and tried again in the next run
            print("failed:", record["id"], name, type(err).__name__, flush=True)
            return False

    with ThreadPoolExecutor(judge.AT_ONCE) as pool:
        failed = sum(not fine for fine in pool.map(one, todo))
    kept = {key: dict(sorted(value.items())) for key, value in sorted(answers.items()) if value}
    ANSWERS.write_text(json.dumps(kept, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    more_answers.cache_clear()
    return failed


# ── labels ───────────────────────────────────────────────────────────────────
def new_records(kind: str) -> list[Record]:
    first = {r["id"] for r in talk_bank._read(talk_bank.BANKS / f"{kind}.json")}
    return [r for r in talk_bank.every_record(kind) if r["id"] not in first]


def write_labels() -> dict[str, int]:
    """checked = every test answer landed, the code checks pass and the critic is content. Everything else stays a draft and is not used.
    A label a person gave ("retired", or "live" = reviewed) is kept."""
    done, critic = results(), {row["key"]: row for row in _lines(CRITIC)}
    labels = {k: v for k, v in talk_bank.labels().items() if v["label"] in ("retired", "live")}
    counts: Counter = Counter()
    for kind in ("skills", "cases", "behaviour"):
        for record in talk_bank.every_record(kind):
            if record["id"] in labels:
                continue
            got = scores_of(kind, record, done)
            if not record.get("tests") and not {"wrong", "excellent" if kind != "cases" else "right"} <= set(got):
                continue        # one of the first questions, without its test answers so far
            why = ["not tested yet"] if len(got) < len(tests_of(kind, record)) else problems(got)
            new = bool(record.get("tests"))     # the first questions have no list of wrong claims, so the critic can't read them
            read = critic.get(_critic_key(record)) if kind == "skills" and new else None
            if kind == "skills" and new:
                why += quality.skill_problems(record) + critic_problems(read)
            label = "draft" if why else "checked"
            counts[f"{kind} {label}"] += 1
            labels[record["id"]] = {"label": label, "version": record.get("version", 1), "results": {k: v for k, v in got.items()},
                                    **({"why": why} if why else {}),
                                    **({"critic": {k: v for k, v in read.items() if k not in ("key", "id")}} if read else {})}
    (talk_bank.BANKS / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    talk_bank.reload()
    return dict(counts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--new", action="store_true", help="all new questions")
    parser.add_argument("--first", action="store_true", help="the first 190 questions")
    parser.add_argument("--sample", type=int, default=0, help="only this many questions, picked by chance")
    parser.add_argument("--kind", choices=("skills", "cases", "behaviour"))
    parser.add_argument("--ids", default="", help="only ids that start with one of these, separated by commas")
    parser.add_argument("--answers", action="store_true", help="let the model write the two test answers that are missing")
    parser.add_argument("--again", choices=("other", "buzzwords"), help="first forget these written answers when they did not land")
    parser.add_argument("--critic", action="store_true", help="let the critic read them too")
    parser.add_argument("--label", action="store_true", help="write the labels from the results")
    args = parser.parse_args()
    kinds = [args.kind] if args.kind else ["skills", "cases", "behaviour"]
    jobs = [(kind, record) for kind in kinds for record in new_records(kind)]
    if args.first or not jobs:
        old = [(kind, r) for kind in kinds for r in talk_bank._read(talk_bank.BANKS / f"{kind}.json")]
        jobs = jobs + old if args.new else old
    if args.ids:
        jobs = [job for job in jobs if job[1]["id"].startswith(tuple(args.ids.split(",")))]
    if args.sample:
        jobs = random.Random(5).sample(jobs, min(args.sample, len(jobs)))
    failed = 0
    if args.again:
        print(f"{drop_missed(args.again)} answers to write again", flush=True)
    if args.answers:
        failed += write_answers(jobs)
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
