"""What a person can do, worked out from what happened. Pure code: no database, no model.

An event is one answer, solved problem or lesson. Nothing here is stored: the state is calculated again every time,
so the rules can change later without losing anything.

How the rules of the plan are read where it leaves room:
- **A day counts as one try.** Events of one interview share their time, so their order says nothing. Two misses on the
  same day are one bad day; a day with a good answer and a miss is reviewed tomorrow, and tomorrow decides.
- **An answer below the needed level** is never better than partly.
- **People concepts** have one family, "story". There, two *different questions* take the place of two families: two real
  examples, at least 3 days apart, one of them to a question that is new for the person. One story told twice to the same
  question proves nothing new. **Coding and SQL** work in the same way, because a solved problem always proves "build":
  otherwise no number of solved problems could make "Trees" solid.
- **Moving back to Learning** starts the count again: good answers from before the second miss don't make a concept solid
  or job-ready any more. The last result of each family stays visible.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any, Collection, Iterable, Optional

from buddy.services.buddy.coach import concepts

Event = dict[str, Any]
State = dict[str, Any]

GOOD, PARTLY = 3.5, 3.0
REVIEW_DAYS = (3, 7, 14, 30, 60)          # after the first, second, ... good day in a row
PARTLY_DAYS, SOON = 3, 1
APART = 3                                 # days between the two answers that make a concept solid
NO_PROOF = ("learn", "lesson", "retry")
BY_QUESTION = ("people", "coding", "sql")  # areas where two different questions count like two families
STOP_AFTER = 3                            # missed on so many days in a row: a lesson first, then a new question


# ── one event ────────────────────────────────────────────────────────────────
def score_of(event: Event) -> Optional[float]:
    """The score, or for a solved problem without one: 4.0 alone, 3.5 with one hint, less with more."""
    score = event.get("score")
    if score is None and event.get("kind") == "practice":
        return {0: 4.0, 1: 3.5}.get(event.get("hints") or 0, 3.25)
    return None if score is None else round(float(score), 2)


def result_of(event: Event, level: str = "medium") -> Optional[str]:
    """good, partly or miss; None = no proof. `level` is the least difficulty that counts, or a job level."""
    kind, score = event.get("kind"), score_of(event)
    if kind in NO_PROOF or event.get("mode") == "learn" or score is None or (kind == "practice" and event.get("explained")):
        return None
    if score < PARTLY:
        return "miss"
    alone = not event.get("explained") and (event.get("hints") or 0) <= 1
    return "good" if score >= GOOD and alone and _hard(event.get("level")) >= _hard(level) else "partly"


def _hard(level: Optional[str]) -> int:
    level = concepts.LEVEL_OF.get(level or "", level)
    return concepts.LEVELS.index(level) if level in concepts.LEVELS else 1


def _question(event: Event) -> str:
    return event.get("question") or f"event:{event.get('id')}"


def _retired() -> set[str]:
    from buddy.services.buddy.blueprint import talk_bank

    return {ref for ref, note in talk_bank.labels().items() if note.get("label") == "retired"}


def usable(events: Iterable[Event], now: Optional[datetime] = None, retired: Optional[Collection[str]] = None) -> list[Event]:
    """The events that count, oldest first: not replaced by a newer score, not about a retired question, not after `now`."""
    events = [e for e in events if now is None or e["at"] <= now]
    replaced = {e["replaces"] for e in events if e.get("replaces") and e["replaces"] != e.get("id")}
    retired = _retired() if retired is None else set(retired)

    def gone(ref: str) -> bool:   # "skill:<id>" and "case:<id>:<part>" are labelled by their id
        return ref in retired or (":" in ref and ref.split(":")[1] in retired)

    kept = [e for e in events if e.get("id") not in replaced and not gone(e.get("question") or "")]
    return sorted(kept, key=lambda e: (e["at"], str(e.get("id"))))


# ── the state of every concept ───────────────────────────────────────────────
def states(events: Iterable[Event], now: datetime, *, said: Iterable[str] = (), role: str = "other",
           level: str = "mid") -> dict[str, State]:
    """Every concept of the map → its state (the keys are in the contract). Also there: `missed` = day of the last miss,
    `stop` = missed three times in a row, so a lesson comes before the next question. An event about something that is
    not in the map is left out."""
    needs, said = concepts.job_needs(role, level), set(said)
    found: dict[str, list[Event]] = {c: [] for c in concepts.all_concepts()}
    for event in usable(events, now):
        if event.get("concept") in found:
            found[event["concept"]].append(event)
    floor = concepts.LEVEL_OF.get(level, "medium")
    return {c: _state(c, mine, now.date(), needs.get(c, []), floor, c in said) for c, mine in found.items()}


def _state(concept: str, events: list[Event], today: date, needs: list[str], floor: str, said: bool) -> State:
    area = concepts.all_concepts()[concept]["area"]
    days: dict[date, list[Event]] = {}
    for event in events:
        days.setdefault(event["at"].date(), []).append(event)

    # family (or question) → first good day, first good day with an unseen question
    proof: dict[str, tuple[date, Optional[date]]] = {}
    shown: set[str] = set()                              # families with a good answer
    families: dict[str, str] = {}
    mistakes: list[dict[str, Any]] = []
    scores: list[float] = []                             # the average of each day
    questions: set[str] = set()
    missed_questions: set[str] = set()                   # of the misses in a row
    solid = check = False
    good_days = miss_days = 0
    due = last = missed = learned = hardest = None

    for day, todays in days.items():
        answers = [(e, r, _family(e, area), _question(e)) for e in todays if (r := result_of(e, floor))]
        waits = []
        if len(answers) < len(todays):                   # a lesson, a retry, an opened solution
            learned = day
            waits.append(SOON)
        if answers:
            results = {r for _, r, _, _ in answers}
            last = max(e["at"] for e, *_ in answers)
            scores.append(math.fsum(score_of(e) for e, *_ in answers) / len(answers))   # the same in any order
            questions |= {q for *_, q in answers}
            for family in {f for _, _, f, _ in answers if f}:
                same = {r for _, r, f, _ in answers if f == family}
                families[family] = same.pop() if len(same) == 1 else "partly"
            hardest = max([hardest, *(_hard(e.get("level")) for e, *_ in answers if result_of(e, e.get("level")) == "good")],
                          key=lambda x: -1 if x is None else x)
            mistakes = _mistakes(mistakes, answers)

            for e, r, family, question in answers:
                key, unseen = question if area in BY_QUESTION else family, bool(e.get("transfer"))
                if r != "good" or not key:
                    continue
                shown.add(family)
                solid = solid or any(other != key and _apart(first if unseen else first_unseen, day)
                                     for other, (first, first_unseen) in proof.items())
                first, first_unseen = proof.get(key, (day, None))
                proof[key] = (first, first_unseen or (day if unseen else None))

            if "miss" in results:
                missed, good_days, check = day, 0, solid
                waits.append(SOON)
            elif results == {"good"}:
                good_days += 1
                check = False
                waits.append(REVIEW_DAYS[min(good_days, len(REVIEW_DAYS)) - 1])
            else:
                check = check and "good" not in results
                waits.append(PARTLY_DAYS)
            if results == {"miss"}:
                miss_days += 1
                missed_questions |= {q for *_, q in answers}
                if solid and min(miss_days, len(missed_questions)) >= 2:
                    solid = check = False
                    proof, shown = {}, set()
            else:
                miss_days, missed_questions = 0, set()
        due = day + timedelta(days=min(waits))

    still_open = [f for f in needs if f not in shown]
    state = "job_ready" if solid and needs and not still_open else "solid" if solid else "learning" if scores else "new"
    marks = {"due": due is not None and due <= today, "check_again": check, "not_shown": state == "new" and (said or bool(events))}
    rested = learned is not None and missed is not None and missed <= learned < today
    return {
        "state": state, "marks": [mark for mark, there in marks.items() if there], "due": due,
        "families": {f: families[f] for f in (*concepts.FAMILIES, concepts.STORY) if f in families}, "openFamilies": still_open,
        "mistakes": sorted(mistakes, key=lambda m: (m["at"], m["text"]), reverse=True), "last": last, "questions": len(questions),
        "hardest": None if hardest is None else concepts.LEVELS[hardest], "missesInRow": min(miss_days, len(missed_questions)),
        "first": round(scores[0], 2) if scores else None, "latest": round(scores[-1], 2) if scores else None,
        "missed": missed, "stop": miss_days >= STOP_AFTER and not rested,
    }


def _mistakes(before: list[dict[str, Any]], answers: list[tuple[Event, str, str, str]]) -> list[dict[str, Any]]:
    """The open mistakes after one more day. A good answer closes what was missed in the same family in another question,
    on an earlier day. An answer that was not good opens one for each point it missed."""
    good = [(family, question) for _, r, family, question in answers if r == "good"]
    left = [m for m in before if not any(question != m["question"] and m["family"] in (family, "") for family, question in good)]
    new = {}
    for e, r, family, question in answers:
        if r != "good" or e.get("wrong_core"):
            for text in e.get("missed") or (["The main idea was not right."] if e.get("wrong_core") else []):
                new[text, question, family] = {"text": text, "question": question, "at": e["at"], "family": family,
                                               "core": bool(e.get("wrong_core"))}
    return [m for m in left if (m["text"], m["question"], m["family"]) not in new] + list(new.values())


def _family(event: Event, area: str) -> str:
    """The family an answer proves, or "" when the event names none."""
    if area == "people":
        return concepts.STORY
    return event["family"] if event.get("family") in concepts.FAMILIES else ""


def _apart(first: Optional[date], day: date) -> bool:
    return first is not None and (day - first).days >= APART


# ── the job ──────────────────────────────────────────────────────────────────
def job_progress(states: dict[str, State], role: str, level: str) -> dict[str, int]:
    """How far the must-haves of a job are. `states` must be made for the same job. Job-ready ones count as solid too."""
    needs = concepts.job_needs(role, level)
    mine = {c: states.get(c) or {"state": "new", "openFamilies": families} for c, families in needs.items()}
    return {
        "must": len(needs), "jobReady": sum(s["state"] == "job_ready" for s in mine.values()),
        "solid": sum(s["state"] in ("solid", "job_ready") for s in mine.values()),
        "familiesNeeded": sum(map(len, needs.values())),
        "familiesShown": sum(f not in mine[c]["openFamilies"] for c, families in needs.items() for f in families),
        "new": sum(s["state"] == "new" for s in mine.values()),
    }
