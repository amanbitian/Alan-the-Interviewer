"""40 answers that two people score, to see how good Buddy's scores are. Nobody sees Buddy's score, the other person's score
or what kind of answer it is before both are done."""
from __future__ import annotations

import hashlib
from collections import defaultdict
from functools import lru_cache
from typing import Any

from sqlalchemy import select

from buddy.db import db_session
from buddy.models.buddy.buddy_learner import BuddyQuestionCheck
from buddy.services.buddy.blueprint import rules, talk_bank
from buddy.services.buddy.questions import factory, scorer_test

# (which bank, which test answer, how many): 6 strong (two of them short), 6 average, 6 weak, 4 confident but wrong, 4 with another
# right way, 4 close to a border, 5 own stories, 5 cases.
_WANTED = (("skills", "border", 4), ("skills", "other", 4), ("skills", "wrong", 4), ("skills", "excellent", 4), ("skills", "short", 2),
           ("skills", "good", 6), ("skills", "half", 6),
           ("behaviour", "good", 2), ("behaviour", "excellent", 2), ("behaviour", "half", 1),
           ("cases", "right", 3), ("cases", "wrong", 1), ("cases", "jump", 1))
_NEAR = 0.1          # this close to 3.10 or 3.50 is close to a border


def _find(kind: str, record: dict[str, Any], test: str) -> tuple[str, str]:
    """(name of the test answer, its text), or two empty texts."""
    answers = factory.tests_of(kind, record)
    if test != "border":
        return test, answers.get(test, "")
    scores = (talk_bank.labels().get(record["id"]) or {}).get("results") or {}
    marks = (rules.PASS_MARK, rules.BORDERLINE_MARK)
    return next(((name, answers[name]) for name in ("half", "good", "short") if name in answers and scores.get(name) is not None
                 and any(abs(scores[name] - mark) <= _NEAR for mark in marks)), ("", ""))


def _order(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


@lru_cache(maxsize=1)
def items() -> list[dict[str, Any]]:
    """Always the same 40, from questions that were not used to improve the scorer. One answer for each question."""
    used, out = set(), []
    for kind, test, count in _WANTED:
        records = [r for r in talk_bank.every_record(kind) if kind == "behaviour" or scorer_test.set_of(kind, r) != "development"]
        for record in sorted(records, key=lambda r: _order(r["id"])):
            name, answer = _find(kind, record, test) if count and record["id"] not in used else ("", "")
            if answer:
                stage, before = factory.stage_of(kind, record)
                used.add(record["id"])
                count -= 1
                out.append({"id": _order(f"{record['id']}|{name}")[:12], "question": f"{before} {stage['question']}".strip(), "answer": answer,
                            "points": [p["point"] for p in stage["points"]], "kind": kind, "record": record["id"], "test": name, "why": test})
    return sorted(out, key=lambda item: item["id"])


def _given() -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(dict)
    with db_session() as s:
        for row in s.scalars(select(BuddyQuestionCheck).where(BuddyQuestionCheck.kind == "rating").order_by(BuddyQuestionCheck.created_at)):
            out[(row.data or {}).get("rater", "")][row.question] = (row.data or {}).get("score")
    return out


def anyone() -> bool:
    return bool(_given())


def save(item_id: str, rater: str, score: float, note: str) -> None:
    with db_session() as s:
        s.add(BuddyQuestionCheck(question=item_id, kind="rating", verdict="", note=note, data={"rater": rater, "score": score}))


def _distance(one: dict[str, float], two: dict[str, float]) -> dict[str, Any]:
    both = [(one[key], two[key]) for key in one if two.get(key) is not None]
    if not both:
        return {"answers": 0}
    return {"answers": len(both), "distance": round(sum(abs(a - b) for a, b in both) / len(both), 2), "kappa": round(scorer_test.kappa(both), 2)}


def sheet(rater: str) -> dict[str, Any]:
    """What one person sees: the answers and their own scores. The comparison comes when two people have scored everything."""
    given, everything = _given(), items()
    out: dict[str, Any] = {
        "items": [{key: item[key] for key in ("id", "question", "answer", "points")} | {"score": given.get(rater, {}).get(item["id"])} for item in everything],
        "raters": [{"name": name, "done": len(scores)} for name, scores in given.items()], "result": None}
    ready = [name for name, scores in given.items() if len(scores) >= len(everything)]
    if len(ready) >= 2:
        done, buddy = factory.results(), {}
        for item in everything:
            record = next(r for r in talk_bank.every_record(item["kind"]) if r["id"] == item["record"])
            row = done.get(factory._key(item["kind"], record, item["test"], item["answer"]))
            buddy[item["id"]] = row and row["score"]
        one, two = given[ready[0]], given[ready[1]]
        out["result"] = {"people": _distance(one, two), "buddy": {name: _distance(given[name], buddy) for name in ready[:2]},
                         "discuss": [key for key in one if two.get(key) is not None and abs(one[key] - two[key]) > 1]}
    return out
