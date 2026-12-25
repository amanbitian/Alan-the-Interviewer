"""Which concepts the next interview asks about, when no Pre Buddy plan runs. Pure code: no database, no model.

Half of the questions repair and repeat, a third is new, the rest makes something solid one level harder. A part that has
nothing to ask gives its questions to the others.
"""
from __future__ import annotations

import random
from datetime import date, datetime
from typing import Any, Callable, Iterable, Optional

from buddy.services.buddy.coach import concepts

State = dict[str, Any]
Item = tuple[str, list[str], str]        # concept, families in the order to try, reason

SHARES = {"repair": 50, "new": 35, "harder": 15}
MAX_SAME = 2                             # questions on one concept in one interview


def pick(states: dict[str, State], role: str, level: str, count: int, *, unseen: Callable[[str, str], Any], now: datetime,
         seed: int = 0) -> list[dict[str, str]]:
    """Up to `count` questions as {"concept", "family", "reason"}, the most important ones first. `states` must be made for the
    same job. `unseen` says whether a question is left that the person never had; a family without one is used only when
    nothing else is left."""
    needs, today, rng = concepts.job_needs(role, level), now.date(), random.Random(seed)
    known = {c: s for c, s in states.items() if c in concepts.all_concepts()}
    parts = {"repair": _repair(known, needs, today), "new": _new(known, needs, today), "harder": _harder(known, needs, rng)}
    chosen: list[tuple[str, dict[str, str]]] = []

    def take(part: str, *, repeat: bool, same: int) -> bool:
        """One more question from this part. `repeat` = a question the person had may come again."""
        for concept, families, reason in parts[part]:
            used = [x["family"] for _, x in chosen if x["concept"] == concept]
            if len(used) >= same:
                continue
            family = next((f for f in families if f not in used and (repeat or unseen(concept, f))), None)
            if family:
                chosen.append((part, {"concept": concept, "family": family, "reason": reason}))
                return True
        return False

    for part, number in _split(max(0, count)).items():
        for _ in range(number):
            take(part, repeat=False, same=1)
    # What is still free: other concepts first, then a second question on one, then questions that were heard before.
    for repeat, same in ((False, 1), (False, MAX_SAME), (True, 1), (True, MAX_SAME)):
        while len(chosen) < count and any(take(part, repeat=repeat, same=same) for part in parts):
            pass
    order = list(parts)
    return [x for _, x in sorted(chosen, key=lambda pair: order.index(pair[0]))]


def _split(count: int) -> dict[str, int]:
    """The questions of each part. With three or more, one is always new."""
    found = {part: count * share // 100 for part, share in SHARES.items()}
    rest = sorted(SHARES, key=lambda part: -(count * SHARES[part] % 100))
    for part in rest[: count - sum(found.values())]:
        found[part] += 1
    return found


# ── the three parts ──────────────────────────────────────────────────────────
def _repair(states: dict[str, State], needs: dict[str, list[str]], today: date) -> list[Item]:
    """Check again and open mistakes, then what is due, then weak must-haves. After two misses, one question goes to the
    concept below. What was missed three times waits for a lesson."""
    rank = {c: i for i, c in enumerate(needs)}
    place = lambda c: rank.get(c, len(rank))  # noqa: E731
    asked = [c for c, s in states.items() if not s["stop"]]

    broken = [c for c in asked if "check_again" in states[c]["marks"] or states[c]["mistakes"] or states[c]["missesInRow"]]
    broken.sort(key=lambda c: ("check_again" not in states[c]["marks"], c not in rank, states[c]["due"], place(c)))
    due = [c for c in asked if "due" in states[c]["marks"] and c not in broken]
    due.sort(key=lambda c: (c not in rank, states[c]["due"], place(c)))
    weak = [c for c in needs if c in asked and c not in broken + due and states[c]["state"] in ("learning", "solid")]
    weak.sort(key=lambda c: (states[c]["state"] == "solid", place(c)))
    # What was answered a short time ago waits until its review date, when there is something else.
    everything = sorted(broken + due + weak, key=lambda c: states[c]["due"] > today)

    # The step down is for every concept with two misses, also for one that waits for a lesson, but only once.
    lost = sorted((c for c, s in states.items() if s["missesInRow"] >= 2), key=lambda c: (c not in rank, place(c)))
    step = next((x for c in lost if (x := _below(c, states))), None)
    return ([step] if step else []) + [(c, _families(states[c], needs.get(c, []), c), _why(states[c])) for c in everything]


def _below(concept: str, states: dict[str, State]) -> Optional[Item]:
    """One short Explain question on the weakest concept this one builds on. None when those are fine, or were missed too:
    then a lesson helps more than a quiz about the basics."""
    order = {"new": 0, "learning": 1}
    open_ = [c for c in concepts.below(concept) if c in states and states[c]["state"] in order and not states[c]["missesInRow"]]
    if not open_:
        return None
    lower = min(open_, key=lambda c: order[states[c]["state"]])
    return lower, ["explain"], f"You missed {concepts.label(concept)} twice. It builds on this."


def _new(states: dict[str, State], needs: dict[str, list[str]], today: date) -> list[Item]:
    """Must-haves never asked, then families never asked, then other topics near the job."""
    fresh = [c for c, s in states.items() if s["state"] == "new" and not (s["due"] and s["due"] > today)]   # not right after a lesson
    known, unknown = "You know this from your resume or a lesson. Now show it.", "Your job needs this, and we have not talked about it yet."
    out = [(c, _families(states[c], needs[c], c), known if "not_shown" in states[c]["marks"] else unknown) for c in needs if c in fresh]
    for c in needs:
        if c in states and states[c]["state"] != "new" and not states[c]["stop"]:
            if never := [f for f in states[c]["openFamilies"] if f not in states[c]["families"]]:
                out.append((c, never, f"New for you here: a {concepts.FAMILIES.get(never[0], 'Story')} question."))
    near = {concepts.all_concepts()[c]["area"] for c in needs}
    others = [c for c in fresh if c not in needs and concepts.all_concepts()[c]["area"] in near]
    return out + [(c, _families(states[c], [], c), "Something new, close to what your job needs.") for c in others]


def _harder(states: dict[str, State], needs: dict[str, list[str]], rng: random.Random) -> list[Item]:
    """Something solid, one level harder. The seed decides between equals, so it is not always the same one."""
    good = [c for c, s in states.items() if s["state"] in ("solid", "job_ready") and "check_again" not in s["marks"]]
    rng.shuffle(good)
    good.sort(key=lambda c: (c not in needs, states[c]["hardest"] == "hard"))
    keep, up = "You know this well. Let's keep it that way.", "You know this well. Now one level harder."
    return [(c, _families(states[c], needs.get(c, []), c), keep if states[c]["hardest"] == "hard" else up) for c in good]


# ── one question ─────────────────────────────────────────────────────────────
def _families(state: State, needs: Iterable[str], concept: str) -> list[str]:
    """Families in the order to try: with an open mistake or a miss, partly shown, still needed by the job, the other
    needed ones, the rest."""
    if concepts.is_people(concept):
        return [concepts.STORY]
    shown = state["families"]
    wrong = [m["family"] for m in state["mistakes"]]
    order = [*(f for f, r in shown.items() if r == "miss"), *wrong, *(f for f, r in shown.items() if r == "partly"),
             *state["openFamilies"], *needs, *concepts.FAMILIES]
    return [f for f in dict.fromkeys(order) if f in concepts.FAMILIES]


def _why(state: State) -> str:
    missed, last = state["missed"], state["last"]
    if missed and ("check_again" in state["marks"] or state["missesInRow"]):
        return f"You missed this on {_day(missed)}."
    if state["mistakes"]:
        return f"One point is still open from {_day(state['mistakes'][0]['at'])}."
    if last is None:
        return "You looked at this before, but have not shown it yet."
    if "due" in state["marks"]:
        return f"You last answered this on {_day(last)}. Time to check it again."
    names = [concepts.FAMILIES[f] for f in state["openFamilies"] if f in concepts.FAMILIES]
    if names and state["state"] == "solid":
        return f"Your job also needs {' and '.join(names[:2])} questions on this."
    return "This is not solid yet."


def _day(when: date) -> str:
    return f"{when.day} {when:%B}"
