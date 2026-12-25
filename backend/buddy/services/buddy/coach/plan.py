"""Pre Buddy: a day-by-day plan up to the interview. Pure code: no database, no model, no chance.

`make` writes a plan, `update` changes it when something happened. Both play the days one after another and assume that
every planned answer will be good. What really happens is in `states` (coach/skills.py), so the next update corrects the guess.
The 12 fixed rules and the numbers come from section 8 of the coach plan; tests/test_prep_plan.py checks each of them.

`unseen(concept, family, level)` says how many questions are left that the person never had. Three keys are not concepts:
any people concept with the family "story" (all stories share one bank), ("case", <case type>) and ("design", "").
"""
from __future__ import annotations

import copy
import re
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable, Optional

from buddy.services.buddy.blueprint import packs, rules
from buddy.services.buddy.coach import concepts

Aim = dict[str, Any]
Plan = dict[str, Any]
Day = dict[str, Any]
Task = dict[str, Any]
Unseen = Callable[[str, str, str], int]

MINUTES = {"review": 5, "practice": 10, "lesson": 15, "sql": 15, "story": 15, "case": 25, "coding": 30, "project": 30, "design": 40,
           "checkpoint": 40, "rehearsal": 50, "gaps": 30}
STEPS = (15, 30, 45, 60, 90, 120, 180, 240)      # "more time each day" goes to the next one
REVIEW_DAYS = (3, 7, 14, 30, 60)
FREE = 0.9                    # 10% of every day stays free
ROLLING = 14                  # days of a plan without a date
MOST_DAYS = 180
HALF = 20                     # half an interview needs this long in one go
ROUND_WEEKS = 21              # a long plan goes in rounds of three weeks
KEPT_DAYS = 3                 # today and the next two days stay as they are
BIG = ("case_study", "coding", "design")
FAMILY_TASK = {"explain": "explain it", "build": "build it", "fix": "find the fault", "choose": "compare it", "run": "keep it running", "story": "a real example"}
GAP = {"new": 1.0, "some": 0.75, "strong": 0.5}
AREA_LEVELS = tuple(GAP)
# Company pack label → what Pre Buddy says. A page about another job, or with estimated details, is not called official.
SURE = {"official": "official", "guide": "reports", "reports": "reports"}
# What learners in a simulation reached with this planner and the real rules of the skill map, rounded down: 20 must-haves with
# enough questions, days → 30, 60 and 120 minutes a day → (job-ready, solid) on the last day. Short plans reach less than the
# dry run of the coach plan hoped for, because "solid" needs two days that are apart.
REACHED = {
    "new": {7: ((0, 0), (0, 1), (0, 3)), 14: ((0, 1), (1, 2), (2, 11)), 30: ((0, 3), (13, 17), (16, 19)), 60: ((10, 15), (19, 19), (19, 19))},
    "some": {7: ((0, 1), (0, 2), (0, 2)), 14: ((1, 6), (6, 14), (11, 17)), 30: ((10, 14), (17, 18), (18, 19)), 60: ((17, 18), (19, 20), (19, 20))},
    "strong": {7: ((0, 1), (0, 2), (0, 2)), 14: ((3, 11), (9, 15), (13, 19)), 30: ((14, 16), (19, 19), (19, 20)), 60: ((19, 20), (20, 20), (20, 20))},
}
CHOICES = {"more": "More time each day", "later": "A later date", "less": "A smaller aim"}


# ── words ────────────────────────────────────────────────────────────────────
def _day_name(day: date) -> str:
    return f"{day.day} {day:%B}"


def _names(ids: Iterable[str], most: int = 4) -> str:
    """Concepts inside a sentence."""
    names = [_low(concepts.label(c)) for c in ids]
    return rules.join_words(names if len(names) <= most else [*names[:most], f"{len(names) - most} more"])


def _low(text: str) -> str:
    """A label inside a sentence: "Vector search" → "vector search", but "KV cache", "SQL joins" and "Python basics" stay."""
    first = text.split()[0] if text.split() else ""
    return text if first.isupper() or first in ("Python",) or any(ch.isupper() for ch in first[1:]) else text[:1].lower() + text[1:]


# ── the aim ──────────────────────────────────────────────────────────────────
def check_aim(aim: Aim, today: date, *, starts: Optional[date] = None) -> Aim:
    """The aim with every key there. ValueError with a sentence for the person when it can't work."""
    a = {"role": "other", "level": "mid", "company": None, "companyName": "", "companyGroup": "", "roleTitle": "", "jdText": "", "resumeText": "",
         "interviewOn": None, "minutesPerDay": 60, "daysOff": [], "areas": {}, "special": "", "rounds": None, "mustHaves": None, "also": [], "size": None}
    a.update({k: v for k, v in aim.items() if v is not None})
    a["role"] = a["role"] if a["role"] in rules.ROLES else "other"
    a["level"] = a["level"] if a["level"] in rules.LEVELS else "mid"
    a["company"] = packs.company_key(a["company"]) or packs.company_key(a["companyName"])
    a["minutesPerDay"] = max(15, min(240, int(a["minutesPerDay"])))
    a["daysOff"] = sorted({int(d) for d in a["daysOff"] if 0 <= int(d) <= 6})
    if len(a["daysOff"]) == 7:
        raise ValueError("Keep at least one day in the week for practice.")
    a["areas"] = {area: level for area, level in a["areas"].items() if area in concepts.areas() and level in AREA_LEVELS}
    dates = [str(x["interviewOn"])[:10] for x in (a, *a["also"]) if x.get("interviewOn")]
    a["interviewOn"] = min(dates) if dates else None
    if dates:
        when = date.fromisoformat(a["interviewOn"])
        if when < today:
            raise ValueError("This date has passed. Pick a new date.")
        if (when - (starts or today)).days > MOST_DAYS:
            raise ValueError("Pick a date in the next six months, or choose no date yet.")
    return a


def needs_of(aim: Aim) -> dict[str, list[str]]:
    """Must-have → families the job needs, most important first, 20 at most. The list of the job, then both jobs when there
    are two interviews (shared ones first), then what the job description names. The person's own list wins over all."""
    jobs = [concepts.job_needs(x.get("role") or aim["role"], x.get("level") or aim["level"]) for x in (aim, *aim["also"])]
    everything = {c: f for needs in reversed(jobs) for c, f in needs.items()}
    if aim["mustHaves"]:
        named = [c for c in dict.fromkeys(aim["mustHaves"]) if c in concepts.all_concepts()]
        return {c: everything.get(c) or _usual_families(c, aim["level"]) for c in named[:concepts.MAX_MUST]}
    order = []
    for place in range(concepts.MAX_MUST):
        order += [list(needs)[place] for needs in jobs if place < len(needs)]
    order = sorted(dict.fromkeys(order), key=lambda c: -sum(c in needs for needs in jobs))
    from_text = concepts.find_all(aim["jdText"]) if aim["jdText"] else []
    extra = [c for c in from_text if c not in everything][:6 if aim["role"] != "other" else 12]
    kept = order[:concepts.MAX_MUST - len(extra)]
    # Something the job description names stays, whatever its place in the usual list.
    rescued = [c for c in order[len(kept):] if c in from_text]
    for concept in rescued:
        if loser := next((c for c in reversed(kept) if c not in from_text), None):
            kept[kept.index(loser)] = concept
    return {c: everything.get(c) or _usual_families(c, aim["level"]) for c in [*kept, *extra]}


def _usual_families(concept: str, level: str) -> list[str]:
    area = concepts.all_concepts()[concept]["area"]
    if area == "people":
        return [concepts.STORY]
    if area in ("coding", "sql"):
        return ["build"]
    return {"junior": ["explain", "build"], "mid": ["build", "fix"]}.get(level, ["build", "fix", "choose"])


def rounds_of(aim: Aim) -> list[dict[str, Any]]:
    """The rounds to get ready for, each with how sure Buddy is: official, reports, estimate, or yours when you typed them."""
    if aim["rounds"]:
        return [{"name": str(r.get("name") or rules.SECTIONS[r["section"]])[:60], "section": r["section"], "kind": r.get("kind") or "", "label": "yours",
                 "basis": "Your own list"} for r in aim["rounds"] if r.get("section") in rules.SECTIONS]
    out: list[dict[str, Any]] = []
    for job in (aim, *aim["also"]):
        role = job.get("role") or aim["role"]
        pack = packs.pack_for(job.get("company"), role) if job.get("company") else None
        found, sure, basis = (pack["rounds"], SURE.get(pack["basis"]["key"], "estimate"), pack["basis"]["label"]) if pack and pack["rounds"] else (
            packs.usual_rounds(role) or [{"name": rules.SECTIONS[s], "section": s, "kind": ""} for s in rules.USUAL_SECTIONS[role]], "estimate", "Estimate")
        for r in found:
            if (r["section"], r["kind"]) not in {(x["section"], x["kind"]) for x in out} and r["name"] not in {x["name"] for x in out}:
                out.append({"name": r["name"], "section": r["section"], "kind": r["kind"], "label": sure, "basis": basis})
    return out


def _wishes(text: str) -> tuple[set[str], set[str], set[str]]:
    """"More coding, no SQL" → (concepts to leave out, concepts wanted more, sections wanted more)."""
    out, more, sections = set(), set(), set()
    for match in re.finditer(r"\b(no|without|skip|less|more|extra)\s+([^,.;\n]+?)(?=\s+(?:and|but)\s+(?:no|more|less|skip)\b|[,.;\n]|$)", text or "", re.I):
        word, what = match[1].lower(), match[2].strip().casefold()
        area = next((k for k, name in concepts.areas().items() if what in (k, name.casefold())), None)
        found = {c["id"] for c in concepts.all_concepts().values() if c["area"] == area} if area else {concepts.find(what)} - {None}
        if word in ("more", "extra"):
            more |= found
            sections |= {k for k, name in rules.SECTIONS.items() if what in (k, name.casefold(), name.casefold() + "s")}
        elif word != "less":
            out |= found
    return out, more, sections


# ── the time of one day ──────────────────────────────────────────────────────
def _close(minutes: int) -> int:
    """The last minutes of a day: what you showed, and what comes tomorrow."""
    return next(c for most, c in ((19, 1), (49, 2), (89, 3), (119, 4), (240, 5)) if minutes <= most)


def _room(minutes: int) -> int:
    return int(minutes * FREE) - _close(minutes)


def fits_interview(minutes: int) -> bool:
    """Is there room for half a practice interview in one day?"""
    return _room(minutes) >= HALF


def _calendar(aim: Aim, first: date, last: date, gaps: int) -> dict[int, tuple[str, int, int, int]]:
    """Day number (from 1) → (kind, minutes of the interview, part, number) for every day that is not an ordinary one."""
    days, room = (last - first).days + 1, _room(aim["minutesPerDay"])
    free = [n for n in range(1, days + 1) if (first + timedelta(days=n - 1)).weekday() not in aim["daysOff"]] or list(range(1, days + 1))
    found: dict[int, tuple[str, int, int, int]] = {n: ("off", 0, 0, 0) for n in range(1, days + 1) if n not in free}
    dated, until = aim["interviewOn"] is not None, _new_until(aim, days)
    gap_days = [n for n in free[:gaps] if n <= until]
    found |= {n: ("gaps", 0, 0, i) for i, n in enumerate(gap_days, 1)}
    if dated:
        found[free[-1]] = ("light", 0, 0, 0)
    rest = [n for n in free if n not in found]
    last_rehearsal = None
    if dated and days >= 3 and room >= HALF:
        calm = 1 if 8 <= days <= 20 else 0
        ordinary = [n for n in free[:-1] if n not in gap_days]
        parts = 1 if room >= MINUTES["rehearsal"] or days <= 4 else 2
        length = min(MINUTES["rehearsal"], room) if parts == 1 else min(25, room)
        places = []
        for again in range(2 if days >= 21 else 1):
            end = len(ordinary) - calm - again * (parts + 1)
            if end - parts >= (0 if not again else 4):
                places.append(ordinary[end - parts:end])
        for i, slots in enumerate(reversed(places), 1):
            found |= {n: ("rehearsal", length, p if parts == 2 else 0, i) for p, n in enumerate(slots, 1)}
            last_rehearsal = slots[-1]
        if days >= 8:
            found |= {n: ("calm", 0, 0, 0) for n in ordinary if n > places[-1][-1] and n not in found} if places else {}
    if days >= 8 and room >= HALF:
        parts = 1 if room >= MINUTES["checkpoint"] else 2
        length = MINUTES["checkpoint"] // parts
        limit = last_rehearsal - 4 if last_rehearsal else (free[-1] - 4 if dated else days)
        wanted = list(range(7, limit + 1, 7)) if limit >= 7 else [limit]
        i, before = 1, -9
        for n in wanted:
            for day in sorted(rest, key=lambda x: (abs(x - n), x)):
                later = [x for x in rest if x > day][:parts - 1]
                slots = [day, *later]
                if len(slots) == parts and day - before >= 4 and slots[-1] <= limit and abs(day - n) < 7 and not any(x in found for x in slots) and day > 2:
                    found |= {x: ("checkpoint", length, p if parts == 2 else 0, i) for p, x in enumerate(slots, 1)}
                    i, before = i + 1, day
                    break
    return found


def _new_until(aim: Aim, days: int) -> int:
    """The last day on which something new may start."""
    return 10_000 if aim["interviewOn"] is None else 0 if days <= 2 else days - (2 if days <= 7 else 5)


# ── what the plan knows about one must-have ──────────────────────────────────
class _Topic:
    __slots__ = ("id", "label", "area", "group", "families", "priority", "level", "fresh", "touched", "learned", "shown", "step", "due", "ready",
                 "misses", "missed_on", "wrong", "repair", "last", "state", "proof", "opened")

    def __init__(self, concept: str, families: list[str], place: int, count: int, state: dict[str, Any], level: str, boost: float, today: int):
        known = concepts.all_concepts()[concept]
        self.id, self.label, self.area, self.families = concept, known["label"], known["area"], families
        self.group = "story" if known["area"] == "people" else "hands" if known["area"] in ("coding", "sql") else "talk"
        self.state, self.level = state.get("state", "new"), level
        self.fresh = self.state == "new"
        self.misses, self.touched, self.learned = state.get("missesInRow") or 0, not self.fresh, not (self.fresh and level == "new")
        self.learned = self.learned or self.group == "hands"      # a practice page starts with its lesson
        last = state.get("families") or {}
        still_open = state.get("openFamilies") or ()
        # A first short question only shows where someone stands. The real work on a concept starts with its own turn.
        self.opened = self.touched and (bool(self.misses) or (state.get("questions") or 0) >= 2 or self.state in ("solid", "job_ready"))
        self.wrong = [f for f, r in last.items() if r != "good"]
        self.shown = {} if self.fresh else {f: today - 10 for f in families if f not in still_open and last.get(f) == "good"}
        self.proof = [today - 10] if self.shown else []
        self.step = {"job_ready": 3, "solid": 2}.get(self.state, 1 if self.shown else 0)
        # The skill map only knows the usual list of the job. For a concept from a job description, solid and complete is enough.
        self.ready = self.state == "job_ready" or (self.state == "solid" and all(f in self.shown for f in families))
        due = state.get("due")
        due = date.fromisoformat(due) if isinstance(due, str) else due
        self.due = due.toordinal() if due else today if self.touched else None
        self.last = state["last"].toordinal() if isinstance(state.get("last"), datetime) else 0
        self.missed_on = state.get("missed").toordinal() if isinstance(state.get("missed"), date) else 0
        self.repair = [] if self.misses < 2 else ["below", "lesson"] if self.misses == 2 and not state.get("stop") else ["lesson"]
        share = {"job_ready": 0.1, "solid": 0.3, "learning": 0.6}.get(self.state, GAP[level])
        if "check_again" in (state.get("marks") or []) or self.misses:
            share += 0.2
        # The list of the job is in the order of importance: the first counts twice as much as the last.
        self.priority = round((2 - place / max(1, count - 1)) * share * boost, 6)

    def good(self, family: str, day: int) -> None:
        """What the plan expects: a good answer."""
        self.shown.setdefault(family, day)
        self.proof.append(day)
        self.touched, self.learned, self.last, self.misses = True, True, day, 0
        self.wrong = [f for f in self.wrong if f != family]
        self.step += 1
        self.due = day + REVIEW_DAYS[min(self.step, len(REVIEW_DAYS)) - 1]
        self.ready = self.ready or (all(f in self.shown for f in self.families) and self.proof[-1] - self.proof[0] >= 3)

    def read(self, day: int) -> None:
        self.touched = self.learned = self.opened = True
        self.due, self.last = day + 1, day


def _area_levels(aim: Aim, needs: dict[str, list[str]], states: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    """New, some or strong for each area: what the person said, until enough answers say something else."""
    levels, news = {a: aim["areas"].get(a, "some") for a in concepts.areas()}, []
    for area in levels:
        asked = [states[c] for c in needs if c in states and concepts.all_concepts()[c]["area"] == area and states[c].get("latest") is not None]
        weak = sum((s.get("latest") or 0) < 3 for s in asked)
        if len(asked) >= 3:
            shown = "some" if weak * 2 >= len(asked) else "strong" if all((s.get("latest") or 0) >= 3.5 for s in asked) else levels[area]
            if shown == "some" and levels[area] == "strong":
                news.append(f"You know a lot about {_low(concepts.areas()[area])}. The first answers still had gaps, so I planned some practice there.")
            levels[area] = shown
    return levels, news


def _sequence(topics: dict[str, _Topic]) -> list[str]:
    """The order to start things in: areas others build on first, then the most important, and never a concept before its basics."""
    areas: dict[str, float] = {}
    for t in topics.values():
        areas[t.area] = max(areas.get(t.area, 0), t.priority)
    before = {a: {topics[n].area for t in topics.values() if t.area == a for n in concepts.below(t.id) if n in topics} - {a} for a in areas}
    order: list[str] = []
    while len(order) < len(areas):
        left = [a for a in areas if a not in order]
        order.append(min(left, key=lambda a: (len(before[a] - set(order)) > 0, -areas[a], a)))
    return concepts.in_order(sorted(topics, key=lambda c: (order.index(topics[c].area), -topics[c].priority)))


# ── playing the days ─────────────────────────────────────────────────────────
class _Run:
    """One try to fill the days with a given list of must-haves."""

    def __init__(self, setting: "_Setting", chosen: list[str]):
        self.s, self.aim = setting, setting.aim
        self.topics = {c: _Topic(*setting.topic_args[c]) for c in chosen}
        self.order = [c for c in setting.order if c in self.topics]
        self.groups = {g: [self.topics[c] for c in self.order if self.topics[c].group == g] for g in ("talk", "hands", "story")}
        self.basis = {c: [self.topics[n] for n in concepts.below(c) if n in self.topics and self.topics[n].fresh] for c in self.topics}
        self.rest: dict[tuple[str, str, str], int] = {}      # unseen questions that are not planned yet
        self.rounds = [{**r, "visits": 0} for r in setting.rounds]
        self.empty: set[tuple[str, bool]] = set()
        self.owed, self.carry, self.numbers = 0.0, None, Counter()
        talk = [t for t in self.topics.values() if t.group == "talk" and not t.ready]
        hands, stories = (sum(t.group == g for t in self.topics.values()) for g in ("hands", "story"))
        self.pool = [r for r in self.rounds if r["section"] != "skills"]
        sections = {r["section"] for r in self.pool}
        if setting.new_until == 0:                 # one or two days: no big new exercises, only stories
            self.pool = [r for r in self.pool if r["section"] == "behaviour"]
            hands = 0
        if hands and "coding" not in sections:
            self.pool.append({"name": "", "section": "coding", "kind": "", "visits": 0})
        if stories and "behaviour" not in sections:
            self.pool.append({"name": "", "section": "behaviour", "kind": "", "visits": 0})
        need = 0.0
        for r in self.pool:
            same = sum(x["section"] == r["section"] for x in self.pool)
            r["target"] = max(2.0, {"coding": 1.5 * hands, "behaviour": 1.5 * stories, "design": 3, "case_study": 2.5}.get(r["section"], 2) / same)
            r["target"] *= 1.6 if r["section"] in setting.more_sections else 1
            need += r["target"] * {"coding": 30, "behaviour": 15, "design": 40, "case_study": 25}.get(r["section"], 30)
        asks = sum((0 if t.learned else 15) + 14 * max(1, len(t.families) - len(t.shown)) for t in talk)   # 14: some answers need a second try
        # A short plan is about the topics: the rehearsal already covers the rounds.
        least, most = (0.2, 0.4) if setting.days <= 7 else (0.28, 0.8)
        self.share = max(least, min(most, need / (need + asks))) if talk else 1.0
        self.new_total = sum(not t.opened and t.group == "talk" for t in self.topics.values())
        self.new_done = 0
        # When time is short, topics start as early as possible. With time to spare they are spread out, one theme after another.
        load = asks / max(1.0, setting.days * setting.room * (1 - self.share) * 0.8)
        self.open_until = min(setting.new_until, setting.days if setting.aim["interviewOn"] else ROLLING) * (0.8 if load < 0.5 else max(0.35, 1.2 - 0.8 * load))

    def number(self, day: int) -> int:
        """The day of the plan, from 1."""
        return day - self.s.first.toordinal() + 1

    # ── questions that are left ──
    def left(self, concept: str, family: str, level: str) -> int:
        key = ("", family, level) if family == concepts.STORY else (concept, family, level)
        there = self.rest.get(key)
        if there is None:
            there = self.rest[key] = self.s.count(concept, family, level)
        return there

    def take(self, concept: str, family: str, level: str) -> None:
        there = self.left(concept, family, level)
        self.rest[("", family, level) if family == concepts.STORY else (concept, family, level)] = there - 1

    def next_question(self, t: _Topic, day: int, *, build: bool = False) -> Optional[tuple[str, str]]:
        """(family, level) of the next question on a concept, or None when no unseen one is left."""
        if (t.id, build) in self.empty:
            return None
        if t.group == "hands" and build:
            order = ["build"]
        elif t.group == "story":
            order = [concepts.STORY]
        else:
            shown = t.shown
            still = [f for f in t.families if f not in shown]
            if t.wrong and len(still) > 1:
                still.sort(key=lambda f: f not in t.wrong)
            order = [*still, *sorted(shown, key=shown.get), *(f for f in concepts.FAMILIES if f not in shown and f not in still)]
            if t.group == "hands":
                order = [f for f in order if f != "build"]
        hard = self.aim["level"] != "junior" and (t.level == "strong" or (self.aim["level"] == "senior" and len(t.proof) >= 2))
        levels = ("medium",) if self.basics(day) else ("hard", "medium") if hard else ("medium", "hard")
        for family in order:
            for level in levels:
                if self.left(t.id, family, level) > 0:
                    return family, level
        if len(levels) == 2:
            self.empty.add((t.id, build))        # questions never come back during a plan
        return None

    def basics(self, day: int) -> bool:
        """The first three weeks of a long plan: basics first, hard questions later."""
        return self.s.days > 45 and self.aim["interviewOn"] is not None and self.number(day) <= ROUND_WEEKS

    def blocked(self, t: _Topic) -> bool:
        """Something it builds on has to come first."""
        return any(not n.touched for n in self.basis[t.id])

    # ── one task ──
    def task(self, kind: str, minutes: int, title: str, reason: str, *, asks: Iterable[dict[str, str]] = (), concept: str = "", rounds_: Iterable[str] = (),
             sections: Iterable[dict[str, Any]] = (), level: str = "medium", mode: str = "coach", path: str = "", topics: Iterable[str] = ()) -> Task:
        asks = list(asks)
        return {"kind": kind, "title": title, "minutes": minutes, "concept": asks[0]["concept"] if asks else concept,
                "family": asks[0]["family"] if asks else "", "level": asks[0]["level"] if asks else level, "reason": reason, "status": "open",
                "concepts": asks, "rounds": [r for r in rounds_ if r], "note": "",
                "_": {"sections": list(sections), "mode": mode, "path": path, "topics": list(topics)}}

    def ask(self, t: _Topic, question: tuple[str, str], day: int, reason: str = "") -> dict[str, str]:
        family, level = question
        out = {"concept": t.id, "family": family, "level": level, "reason": reason or self.why(t, family)}
        self.take(t.id, family, level)
        t.good(family, day)
        return out

    @property
    def spread(self) -> bool:
        """Long plans open their topics one after another, so that every week has a theme."""
        return self.s.days > 20

    def why(self, t: _Topic, family: str) -> str:
        if t.misses:
            return f"You missed this{' on ' + _day_name(date.fromordinal(t.missed_on)) if t.missed_on else ''}. One more try."
        if t.ready:
            return "You know this. A short check keeps it fresh."
        if not t.touched:
            return ("You said you are strong here. One answer proves it." if t.level == "strong" else f"A must-have for this job, and {_names(self.builds_on(t), 2)} build on it."
                    if len(self.builds_on(t)) > 1 else "A must-have for this job that you have not shown yet.")
        if family in t.families and family not in t.shown and family in concepts.FAMILIES:
            return f"Your job needs this too: {concepts.FAMILIES[family]}. It is still open here."
        return "It is time to repeat this, so that it stays."

    def builds_on(self, t: _Topic) -> list[str]:
        return [c for c in self.order if t.id in concepts.below(c)]

    def lesson(self, t: _Topic, day: int, reason: str = "") -> Task:
        pages = concepts.lessons(t.id)
        others = self.builds_on(t)
        reason = reason or (f"New for you, and {_names(others, 2)} build{'s' if len(others) == 1 else ''} on it." if others else "New for you, and a must-have for this job.") * (
            not t.learned) or "I have no new question for this, so we read it and you explain it back."
        t.read(day)
        minutes = self.s.minutes("lesson")
        if pages:
            return self.task("lesson", minutes, f"Read and explain back: {t.label}", reason, concept=t.id, path=pages[0]["path"])
        return self.task("lesson", minutes, f"Learn with Buddy: {t.label}", reason, concept=t.id, mode="learn", sections=[{"section": "skills", "difficulty": "medium"}])

    def practice(self, t: _Topic, question: tuple[str, str], day: int, reason: str = "") -> Task:
        ask = self.ask(t, question, day, reason)
        skills_rounds = [r for r in self.rounds if r["section"] == "skills"]
        for r in skills_rounds:
            r["visits"] += 1
        return self.task("practice", self.s.minutes("practice"), f"{t.label}: {FAMILY_TASK[question[0]]}", ask["reason"], asks=[ask],
                         rounds_=[r["name"] for r in skills_rounds], sections=[{"section": "skills", "difficulty": question[1]}])

    def open(self, t: _Topic) -> None:
        self.new_done += not t.opened
        t.opened = True

    # ── coding, design, cases, stories and projects ──
    def _round_reason(self, r: dict[str, Any]) -> str:
        source = {"official": "from the company", "reports": "from candidate reports", "yours": "from your list"}.get(r.get("label", ""), "my estimate")
        return f"Gets you ready for the round \"{r['name']}\" ({source})." if r["name"] else ""

    def _pick(self, group: str, day: int) -> Optional[tuple[_Topic, tuple[str, str]]]:
        """The next coding, SQL or people concept: something open first, then what is due, then what was longest ago."""
        late, found = self.number(day) > self.s.new_until, []
        for place, t in enumerate(self.groups[group]):
            if t.last != day and (t.touched or not (late or self.blocked(t))):
                found.append((t.touched, t.ready or (t.due is not None and t.due > day), t.last if t.touched else place, place, t))
        for *_, t in sorted(found, key=lambda x: x[:4]):
            if question := self.next_question(t, day, build=True):
                return t, question
        return None

    def round_task(self, r: dict[str, Any], day: int) -> Optional[Callable[[], Task]]:
        """How to make a task for this round, or None. Nothing is used up before it is called."""
        section, senior = r["section"], self.aim["level"] == "senior"
        reason = self._round_reason(r)
        level = "hard" if senior and r["visits"] >= 1 and not self.basics(day) else "medium"
        levels = (level, "medium" if level == "hard" else "hard")
        if section == "coding":
            if picked := self._pick("hands", day):
                t, question = picked
                kind = "sql" if t.area == "sql" else "coding"

                def make() -> Task:
                    fresh = not t.touched
                    ask = self.ask(t, question, day)
                    pages = concepts.lessons(t.id)
                    words = f"{ask['reason']} {reason}".strip() if fresh or not reason else reason
                    if kind == "sql":
                        return self.task("sql", self.s.minutes("sql"), f"SQL problem: {_low(t.label.replace('SQL ', ''))}", words, asks=[ask], rounds_=[r["name"]], path=pages[0]["path"])
                    if fresh and t.level == "new" and pages:
                        return self.task("coding", self.s.minutes("coding"), f"Read and solve: {_low(t.label)}", words, asks=[ask], rounds_=[r["name"]], path=pages[0]["path"])
                    topics = [] if t.id == "python-basics" else [k for k, c in concepts.CODING_CONCEPT.items() if c == t.id]
                    title = "Practical coding problem" if t.id == "python-basics" else f"Coding problem: {_low(t.label)}"
                    return self.task("coding", self.s.minutes("coding"), title, words, asks=[ask], rounds_=[r["name"]],
                                     sections=[{"section": "coding", "difficulty": question[1]}], topics=topics, path=pages[0]["path"] if pages else "")
                make.minutes, make.split = self.s.minutes(kind), kind == "coding"
                return make
            if any(t.group == "hands" for t in self.topics.values()) or not r["name"]:
                return None
            make = lambda: self.task("coding", self.s.minutes("coding"), "Coding problem", reason, rounds_=[r["name"]], sections=[{"section": "coding", "difficulty": "medium"}], path="/practice")  # noqa: E731
            make.minutes, make.split = self.s.minutes("coding"), True
            return make
        if section == "behaviour":
            picked = self._pick("story", day)
            if picked:
                t, question = picked

                def make() -> Task:
                    fresh = not t.touched
                    ask = self.ask(t, question, day)
                    return self.task("story", self.s.minutes("story"), f"Your story: {_low(t.label)}", f"{ask['reason']} {reason}".strip() if fresh or not reason else reason,
                                     asks=[ask], rounds_=[r["name"]], sections=[{"section": "behaviour", "difficulty": question[1]}])
            else:
                free = next((x for x in levels if self.left("ownership", concepts.STORY, x) > 0), None)
                if not free or not r["name"]:
                    return None

                def make() -> Task:
                    self.take("ownership", concepts.STORY, free)
                    return self.task("story", self.s.minutes("story"), "A story from your work", reason, rounds_=[r["name"]], sections=[{"section": "behaviour", "difficulty": free}])
            make.minutes, make.split = self.s.minutes("story"), False
            return make
        if section == "projects":
            whole = min(self.s.minutes("project"), self.s.room)
            if whole < 10:
                return None
            resume = bool(self.aim["resumeText"])
            make = lambda: self.task("project", whole, "Project deep dive" if resume else "Tell the story of one project", reason + ("" if resume else " Add your resume, then I ask about your own projects."),  # noqa: E731
                                     rounds_=[r["name"]], sections=[{"section": "projects" if resume else "behaviour", "difficulty": "medium"}])
            make.minutes, make.split = whole, False
            return make
        if section == "design":
            free = next((x for x in levels if self.left("design", "", x) > 0), None)
            if not free:
                return None

            def make() -> Task:
                self.take("design", "", free)
                return self.task("design", self.s.minutes("design"), f"{r['name']} problem" if "design" in r["name"].lower() else f"System design: {_low(r['name'])}", reason, rounds_=[r["name"]],
                                 sections=[{"section": "design", "difficulty": free}], level=free, path="/design-practice")
            make.minutes, make.split = self.s.minutes("design"), True
            return make
        if section == "case_study":
            own = rules.KIND_CASE_TYPES.get(r["kind"])
            found = next(((k, x) for k in dict.fromkeys([own, *rules.ROLE_CASE_TYPES[self.aim["role"]]]) if k for x in levels if self.left("case", k, x) > 0), None)
            if not found:
                return None

            def make() -> Task:
                self.take("case", *found)
                return self.task("case", self.s.minutes("case"), f"Case study: {_low(rules.CASE_TYPES[found[0]])}", reason, rounds_=[r["name"]],
                                 sections=[{"section": "case_study", "difficulty": found[1], "choice": found[0]}], level=found[1])
            make.minutes, make.split = self.s.minutes("case"), False
            return make
        return None

    def from_pool(self, day: int, room: int, next_room: int, *, only: str = "") -> Optional[tuple[dict[str, Any], Callable[[], Task], int]]:
        """(round, how to make the task, minutes today) for the round that is furthest behind."""
        waiting = {t.group for t in self.topics.values() if not t.touched} if self.number(day) <= self.s.new_until else set()

        def behind(r: dict[str, Any]) -> float:
            """Rounds nobody has practised yet come first, and before them those with a must-have that has to start early enough."""
            return (r["visits"] + 0.5) / r["target"] if r["visits"] else -1 if {"coding": "hands", "behaviour": "story"}.get(r["section"]) in waiting else 0

        for r in sorted(self.pool, key=behind):
            if (only and r["section"] != only) or room < 10:
                continue
            make = self.round_task(r, day)
            if make is None:
                continue
            if make.minutes <= room:
                return r, make, make.minutes
            half = (make.minutes + 1) // 2
            if make.split and half <= room and make.minutes - half <= next_room:
                return r, make, half
        return None

    def add_round(self, tasks: list[Task], found: tuple[dict[str, Any], Callable[[], Task], int]) -> int:
        r, make, today = found
        task = make()
        if today < task["minutes"]:
            whole = task["title"]
            second = copy.deepcopy(task)
            second.update(minutes=task["minutes"] - today, title=f"{whole}, part 2", part=2, reason="The second half of yesterday's task.")
            task.update(minutes=today, title=f"{whole}, part 1", part=1)
            self.carry = second
            task["_"]["whole"] = second["_"]["whole"] = f"{self.s.version}-{self.numbers['split']}"
            self.numbers["split"] += 1
        r["visits"] += 1
        tasks.append(task)
        return today

    # ── a day that is not ordinary ──
    def gaps(self, day: int, number: int) -> Optional[Task]:
        count = min(6, self.s.room // MINUTES["review"])
        fit = [t for c in self.s.by_priority if (t := self.topics.get(c)) and t.group == "talk" and t.fresh and not t.touched and t.level != "new"]
        asks = [self.ask(t, q, day, "Shows where you stand.") for t in fit if (q := self.next_question(t, day))][:count] if len(fit) <= count else []
        if not asks:
            for t in fit:
                if len(asks) < count and (q := self.next_question(t, day)):
                    asks.append(self.ask(t, q, day, "Shows where you stand."))
        if not asks:
            return None
        whole = min(MINUTES["gaps"], max(10, 5 * len(asks)))
        return self.task("gaps", min(whole, self.s.room), f"Find the gaps, part {number}" if self.s.gap_sessions > 1 else "Find the gaps",
                         f"{'One short question' if len(asks) == 1 else f'{len(asks)} short questions'} on what matters most, so the plan fits you.", asks=asks,
                         sections=[{"section": "skills", "difficulty": "medium"}])

    def interview(self, kind: str, minutes: int, part: int, number: int, day: int) -> Task:
        """A checkpoint or a rehearsal, whole or one half."""
        room = 41 if kind == "rehearsal" else 26
        possible = [r for r in sorted(self.rounds, key=lambda r: (r.get("rehearsed", 0) if kind == "rehearsal" else 0, r["section"] not in BIG, r["visits"])) if r["section"] != "projects" or self.aim["resumeText"]]
        if part or minutes < MINUTES[kind]:       # one half, or a short day
            room = max(8, minutes - 5) if minutes < 25 else 26 if minutes < 45 else 41
        picked: list[dict[str, Any]] = []
        if kind == "checkpoint" and (number % 2 or part):
            talk = [r for r in possible if r["section"] in rules.TALK_SECTIONS and r["section"] != "skills"]
            if part != 2:
                picked.append(next((r for r in self.rounds if r["section"] == "skills"), {"name": "", "section": "skills", "kind": "", "visits": 0}))
            if part != 1:
                picked += talk[:1] or [{"name": "", "section": "behaviour", "kind": "", "visits": 0}]
        else:
            possible.sort(key=lambda r: r.get("rehearsed", 0) if kind == "rehearsal" else 0)
            for r in possible:
                need = rules.MIN_MINUTES[r["section"]]
                if need <= room and r["section"] not in {x["section"] for x in picked} and len(picked) < (1 if part else 3):
                    picked.append(r)
                    room -= need
            if not picked or (len(picked) == 1 and not part and room >= 8 and picked[0]["section"] in rules.TALK_SECTIONS):
                have = {x["section"] for x in picked}
                picked.append(next({"name": "", "section": x, "kind": "", "visits": 0} for x in ("behaviour", "skills") if x not in have))
        asks = []
        if any(r["section"] == "skills" for r in picked):
            for t in sorted((t for t in self.topics.values() if t.group == "talk" and t.touched and t.last != day), key=lambda t: (t.ready, t.last, -t.priority)):
                if len(asks) < (2 if part or minutes < 40 else 3) and (q := self.next_question(t, day)):
                    asks.append(self.ask(t, q, day, "A must-have you worked on. This shows if it holds under pressure."))
        sections = []
        for r in picked:
            r["visits"] += 1
            r["rehearsed"] = r.get("rehearsed", 0) + (kind == "rehearsal")
            section = {"section": r["section"], "difficulty": "medium"}
            if r["section"] == "case_study":
                own = [k for k in dict.fromkeys([rules.KIND_CASE_TYPES.get(r["kind"]), *rules.ROLE_CASE_TYPES[self.aim["role"]]]) if k]
                section["choice"] = next((k for k in own if self.left("case", k, "medium") > 0), own[0])
                self.take("case", section["choice"], "medium")
            sections.append(section)
        name = rules.join_words(r["name"] or rules.SECTIONS[r["section"]] for r in picked)
        title = f"Checkpoint {number}" if kind == "checkpoint" else f"Rehearsal {number}"
        reason = ("A Real interview each week shows surprises early." if kind == "checkpoint" else "Like the real day: no help, and the report afterwards.")
        out = self.task(kind, minutes, f"{title}{f', part {part}' if part else ''}: {name}", reason, asks=asks, rounds_=[r["name"] for r in picked], sections=sections, mode="real")
        if part:
            out["part"] = part
            out["_"]["whole"] = f"{kind}-{number}-{self.s.version}"
        return out

    # ── reviews ──
    def reviews(self, day: int, room: int, whole: float, *, usual: bool = True) -> Optional[Task]:
        """What is due, in one task. A third of the day at most; more than the usual warm-up only when much is waiting."""
        each = self.s.minutes("review")
        waiting = sorted((t for t in self.topics.values() if t.group != "story" and t.touched and t.proof and t.due is not None and t.due <= day and not t.repair and t.last != day),
                         key=lambda t: (t.due, -t.priority))
        most = int(min(whole / 3, room) // each)
        warm_up = max(1, round(whole / 6 / each))
        most = min(most, warm_up if usual and len(waiting) <= warm_up * 3 else most)
        asks: list[dict[str, str]] = []
        for t in waiting:
            if len(asks) >= most:
                break
            if question := self.next_question(t, day):
                asks.append(self.ask(t, question, day))
        if not asks:
            return None
        names = [concepts.label(a["concept"]) for a in asks]
        reason = asks[0]["reason"] if len(asks) == 1 else "These are due. A short check now keeps them in your memory."
        return self.task("review", each * len(asks), "Review: " + rules.join_words([names[0], *map(_low, names[1:])] if len(names) < 4 else [names[0], *map(_low, names[1:3]), f"{len(names) - 3} more"]),
                         reason, asks=asks, sections=[{"section": "skills", "difficulty": asks[0]["level"]}])

    # ── an ordinary day ──
    def ordinary(self, day: int, room: int, next_room: int, *, calm: bool = False, first: Optional[Task] = None) -> list[Task]:
        minutes, tasks = self.aim["minutesPerDay"], []
        most_tasks = 4 + max(0, minutes - 60) // 30
        number = self.number(day)
        if self.carry:
            room -= self.carry["minutes"]
        self.owed += room * 0.9 * self.share          # about a tenth goes to reviews
        wanted = None
        if not calm or self.owed >= 15:
            wanted = self.from_pool(day, room, next_room)
            if wanted and self.owed < wanted[1].minutes * 0.5:
                wanted = None
        keep = wanted[2] if wanted else 0
        if first:
            keep = max(keep, min(room, first["minutes"]))
        if review := self.reviews(day, room - keep, minutes):
            tasks.append(review)
            room -= review["minutes"]
        if self.carry:
            tasks.append(self.carry)
            self.carry = None
        if first:
            room, wanted = self.moved(tasks, first, day, room, next_room, wanted)
        # After misses: one step down, then the lesson. The new question comes the next day.
        for t in sorted((t for t in self.topics.values() if t.repair and (t.due or 0) <= day), key=lambda t: -t.priority)[:2]:
            if len(tasks) < most_tasks and (task := self.fix(t, day, room)):
                tasks.append(task)
                room -= task["minutes"]
        if wanted and (self.carry or wanted[2] > room or len(tasks) >= most_tasks):
            wanted = None
        if wanted:
            wanted = self.from_pool(day, room, next_room) or None
        if wanted:
            spent = self.add_round(tasks, wanted)
            room -= spent
            self.owed -= spent + (self.carry["minutes"] if self.carry else 0)
        pooled = 1 if wanted else 0
        practice, lesson = self.s.minutes("practice"), self.s.minutes("lesson")
        # New things are spread over the days, so that every week has its theme and its mix of old and new.
        quota = self.new_total if number >= self.open_until else -(-self.new_total * number // max(1, int(self.open_until)))
        skipped, stretched = set(), 0
        while room >= practice and len(tasks) < most_tasks:
            due = sorted((t for t in self.topics.values() if t.group != "story" and t.touched and not t.ready and not t.repair and t.last != day and t.id not in skipped
                          and t.due is not None and t.due <= day and (t.opened or not self.spread)), key=lambda t: (-t.misses, len(t.shown), t.due, -t.priority))
            if due:
                self.open(due[0])
                if question := self.next_question(due[0], day):
                    tasks.append(self.practice(due[0], question, day))
                    room -= practice
                else:
                    skipped.add(due[0].id)
                continue
            fresh = self.next_new(day, room, lesson)
            over = self.new_done >= quota
            if fresh and over and pooled < 1 + minutes // 90 and (again := self.from_pool(day, room, next_room)) and self.owed > 0:
                pooled += 1
                spent = self.add_round(tasks, again)
                room -= spent
                self.owed -= spent + (self.carry["minutes"] if self.carry else 0)
                continue
            if fresh and (not over or not self.spread or room >= self.s.room / 2):
                self.open(fresh)
                question = self.next_question(fresh, day) if fresh.learned else None
                task = self.practice(fresh, question, day) if question else self.lesson(fresh, day)
                tasks.append(task)
                room -= task["minutes"]
                continue
            if pooled < 1 + minutes // 90 and not self.carry and (again := self.from_pool(day, room, 0)):
                pooled += 1
                spent = self.add_round(tasks, again)
                room -= spent
                self.owed -= spent
                continue
            if harder := self.harder(day) if stretched < 2 else None:
                stretched += 1
                tasks.append(self.practice(harder, self.next_question(harder, day), day, "You know this well, so here is a harder one."))
                room -= practice
                continue
            break
        return self.together(tasks)

    def harder(self, day: int) -> Optional[_Topic]:
        """Something that is ready already, for a day with time left: one level harder."""
        found = sorted((t for t in self.groups["talk"] if t.ready and day - t.last >= 5), key=lambda t: (t.last, -t.priority))
        return next((t for t in found if (q := self.next_question(t, day)) and q[1] == "hard"), None)

    def next_new(self, day: int, room: int, lesson: int) -> Optional[_Topic]:
        """The next concept whose turn it is. Nobody starts something unknown in the last days."""
        late = self.number(day) > self.s.new_until
        for c in self.order:
            t = self.topics[c]
            if t.opened or t.last == day or (late and not t.touched) or t.group == "story" or (t.group == "hands" and t.learned and self.next_question(t, day, build=True)) or self.blocked(t):
                continue
            if (not t.learned or t.group == "hands" or not self.next_question(t, day)) and room < lesson:
                continue
            return t
        return None

    def fix(self, t: _Topic, day: int, room: int) -> Optional[Task]:
        """The next step after two or more misses in a row on one concept."""
        if t.repair[0] == "below":
            below = next((b for b in concepts.below(t.id)), None)
            level = next((x for x in ("medium", "hard") if below and self.left(below, "explain", x) > 0), None)
            known = below in self.s.known or (below in self.topics and self.topics[below].touched)
            if not level or not (known or self.number(day) <= self.s.new_until):
                t.repair.pop(0)
            elif room >= self.s.minutes("practice"):
                t.repair.pop(0)
                t.due = day + 1
                self.take(below, "explain", level)
                reason = f"You missed {_low(t.label)} twice. {concepts.label(below)} is what it builds on."
                if below in self.topics:
                    self.topics[below].good("explain", day)
                return self.task("practice", self.s.minutes("practice"), f"{concepts.label(below)}: explain it", reason, sections=[{"section": "skills", "difficulty": level}],
                                 asks=[{"concept": below, "family": "explain", "level": level, "reason": reason}])
        if t.repair and t.repair[0] == "lesson" and room >= self.s.minutes("lesson"):
            t.repair.pop(0)
            return self.lesson(t, day, f"You missed this {t.misses} times. We read it first, and a new question comes later.")
        return None

    def moved(self, tasks: list[Task], old: Task, day: int, room: int, next_room: int, wanted: Any) -> tuple[int, Any]:
        """The most important task of a missed day comes first today."""
        t = self.topics.get(old["concept"])
        task = None
        if old["kind"] in ("practice", "lesson", "review", "gaps") and t and not t.repair and t.last != day and (t.touched or not self.blocked(t)):
            question = self.next_question(t, day) if old["kind"] != "lesson" and t.learned else None
            if question and room >= self.s.minutes("practice"):
                self.open(t)
                task = self.practice(t, question, day)
            elif not question and room >= self.s.minutes("lesson"):
                self.open(t)
                task = self.lesson(t, day)
            if task:
                tasks.append(task)
                return room - task["minutes"], wanted
        section = {"coding": "coding", "sql": "coding", "design": "design", "case": "case_study", "story": "behaviour", "project": "projects"}.get(old["kind"])
        if section and not self.carry and (found := self.from_pool(day, room, next_room, only=section)):
            spent = self.add_round(tasks, found)
            self.owed -= spent + (self.carry["minutes"] if self.carry else 0)
            return room - spent, None
        return room, wanted

    def together(self, tasks: list[Task]) -> list[Task]:
        """On long days up to three questions share one session."""
        if self.aim["minutesPerDay"] < 90:
            return tasks
        out: list[Task] = []
        for task in tasks:
            last = out[-1] if out and out[-1]["kind"] == task["kind"] == "practice" else None
            if last and len(last["concepts"]) < 3 and last["level"] == task["level"]:
                last["concepts"] += task["concepts"]
                last["minutes"] += task["minutes"]
                names = [concepts.label(x["concept"]) for x in last["concepts"]]
                last["title"] = "Practice: " + rules.join_words([names[0], *map(_low, names[1:])])
            else:
                out.append(task)
        return out

    def light(self, day: int) -> tuple[list[Task], int]:
        """The last day: half as long, one review, the two best stories, and an early night."""
        half = self.aim["minutesPerDay"] / 2
        close = min(2, _close(self.aim["minutesPerDay"]))
        room = int(half * FREE) - close
        tasks = [review] if (review := self.reviews(day, room, half)) else []
        room -= sum(t["minutes"] for t in tasks)
        if room >= 5:
            told = sorted((t for t in self.topics.values() if t.group == "story" and t.touched), key=lambda t: -t.priority)
            rounds_ = [r for r in self.rounds if r["section"] == "behaviour"]
            for r in rounds_[:1]:
                r["visits"] += 1
            tasks.append(self.task("story", min(MINUTES["story"], room), "Tell your two best stories once more", "Stories you know well keep you calm tomorrow.", concept=told[0].id if told else "",
                                   rounds_=[r["name"] for r in rounds_[:1]], sections=[{"section": "behaviour", "difficulty": "medium"}]))
        return tasks, close

    # ── days that are already fixed ──
    def replay(self, day: Day, at: int) -> None:
        """A day that stays: what was done counts, and what is still open is expected to be done."""
        for task in day["tasks"]:
            if task["status"] not in ("done", "open"):
                continue
            for r in {id(r): r for r in (*self.rounds, *self.pool) if r["name"] and r["name"] in task["rounds"]}.values():
                r["visits"] += 1
            for name in ("checkpoint", "rehearsal"):
                self.numbers[name] += task["kind"] == name and task.get("part", 1) == 1
            done = task["status"] == "done"
            if task["kind"] == "lesson" and (t := self.topics.get(task["concept"])):
                if not done or t.fresh or t.repair:
                    self.open(t)
                    t.read(at)
                    t.repair = []
            for x in task["concepts"] if task.get("part", 1) == 1 or task["kind"] == "checkpoint" else []:
                t = self.topics.get(x["concept"])
                if not done:
                    self.take(x["concept"], x["family"], x["level"])
                    if t:
                        t.good(x["family"], at)
                elif t and t.fresh:       # done by hand, without a score
                    t.touched = t.learned = True
                    t.due, t.last = at + 3, at
                if t and task["kind"] in ("practice", "coding", "sql"):
                    self.open(t)
            for t in self.topics.values():
                if t.repair[:1] == ["below"] and t.missed_on and at >= t.missed_on and any(x["concept"] in concepts.below(t.id) and x["family"] == "explain" for x in task["concepts"]):
                    t.repair.pop(0)
            if task.get("part") == 1 and task["kind"] in ("coding", "design"):
                self.carry = None
        if day["tasks"] and (last := day["tasks"][-1]).get("part") == 1 and last["kind"] in ("coding", "design") and last["status"] in ("open", "done"):
            self.half_open = last

    half_open: Optional[Task] = None

    def play(self) -> list[Day]:
        s, out = self.s, []
        for number in range(1, s.days + 1):
            on = s.first + timedelta(days=number - 1)
            at, kept = on.toordinal(), s.keep.get(on.isoformat())
            if kept is not None:
                out.append(kept)
                self.half_open = None
                self.replay(kept, at)
                continue
            if self.half_open and out and out[-1]["date"] >= (s.today - timedelta(days=1)).isoformat():
                self.second_half(self.half_open)
            self.half_open = None
            kind, length, part, which = s.special.get(number, ("normal", 0, 0, 0))
            if on < s.today:                       # a day before the plan was made
                continue
            tasks: list[Task] = []
            close, room, name = _close(self.aim["minutesPerDay"]), s.room, "normal"
            next_room = s.free_room(number)
            first = s.first_task if on == s.today or (s.first_task and s.first_on == on) else None
            if kind == "off":
                out.append({"date": on.isoformat(), "kind": "off", "theme": "Day off", "minutes": 0, "close": 0, "tasks": []})
                continue
            if self.carry and kind in ("light", "rehearsal", "checkpoint", "gaps") and self.carry["minutes"] > (s.room - length if kind != "light" else 0):
                self.carry = None                  # can't happen for new tasks: a task is only split when the next day has room
            if kind == "light":
                name = "light"
                tasks, close = self.light(at)
            elif kind == "gaps":
                task = self.gaps(at, which)
                if task:
                    name, tasks = "gaps", [task]
                    room -= task["minutes"]
                    if self.carry:
                        tasks.append(self.carry)
                        room -= self.carry["minutes"]
                        self.carry = None
                    elif room >= 10 and (found := self.from_pool(at, room, next_room)):
                        self.add_round(tasks, found)
                else:
                    tasks = self.ordinary(at, room, next_room, first=first)
            elif kind in ("checkpoint", "rehearsal"):
                name = kind
                if part != 2:
                    self.numbers[kind] += 1
                room -= length
                if review := self.reviews(at, room - (self.carry["minutes"] if self.carry else 0), self.aim["minutesPerDay"]):
                    tasks.append(review)
                if self.carry:
                    tasks.append(self.carry)
                    self.carry = None
                tasks.append(self.interview(kind, length, part, max(1, self.numbers[kind]), at))
            else:
                calm = kind == "calm"
                tasks = self.ordinary(at, room * 2 // 3 if calm else room, next_room, calm=calm, first=first)
            out.append({"date": on.isoformat(), "kind": name, "theme": "", "minutes": sum(t["minutes"] for t in tasks) + close, "close": close, "tasks": tasks,
                        **({"calm": True} if kind == "calm" else {})})
        return out

    def second_half(self, task: Task) -> None:
        """The first half is on a day that stays, so its second half has to come next."""
        second = copy.deepcopy(task)
        second.update(title=task["title"].replace(", part 1", ", part 2"), part=2, reason="The second half of yesterday's task.", status="open")
        second.pop("took", None)
        second["_"] = {"sections": [], "mode": "coach", "path": task["start"].get("path", "/practice"), "topics": [], "whole": task["whole"]}
        second["minutes"] = min(task["minutes"], self.s.room)
        self.carry = second


class _Setting:
    """Everything that is the same in every try: the aim, the dates, the special days and the questions that are left."""

    def __init__(self, aim: Aim, states: dict[str, Any], today: date, *, unseen: Unseen, first: date, keep: dict[str, Day], version: int,
                 pace: Optional[dict[str, float]], first_task: Optional[Task], horizon: Optional[date] = None):
        self.aim, self.states, self.today, self.unseen, self.first, self.keep, self.version = aim, states, today, unseen, first, keep, version
        self.pace, self.first_task, self.first_on = pace or {}, first_task, today
        end = date.fromisoformat(aim["interviewOn"]) - timedelta(days=1) if aim["interviewOn"] else (horizon or today) + timedelta(days=ROLLING - 1)
        self.last = max(end, first)
        self.days = (self.last - first).days + 1
        self.new_until, self.room = _new_until(aim, self.days), _room(aim["minutesPerDay"])
        self.needs = needs_of(aim)
        out, more, self.more_sections = _wishes(aim["special"])
        self.left_out = [c for c in self.needs if c in out]
        self.levels, self.news = _area_levels(aim, self.needs, states)
        self.rounds = rounds_of(aim)
        self.known = {c for c, s in states.items() if s.get("state", "new") != "new"}
        self.counts: dict[tuple[str, str, str], int] = {}
        sections = {r["section"] for r in self.rounds}
        fits = {"coding": "coding", "sql": "coding", "design": "design", "people": "behaviour"}
        named = set(concepts.find_all(aim["jdText"])) if aim["jdText"] else set()
        self.topic_args = {}
        for place, (c, families) in enumerate(self.needs.items()):
            area = concepts.all_concepts()[c]["area"]
            boost = (0.8 if area in fits and fits[area] not in sections else 1) * (1.3 if c in more else 1) * (1.2 if c in named else 1)
            self.topic_args[c] = (c, families, place, len(self.needs), states.get(c) or {}, self.levels[area], boost, today.toordinal())
        self.all = {c: _Topic(*args) for c, args in self.topic_args.items() if c not in self.left_out}
        self.by_priority = sorted(self.all, key=lambda c: (-self.all[c].priority, list(self.needs).index(c)))
        self.order = _sequence(self.all)
        tested = [t for t in self.all.values() if t.group == "talk" and t.fresh and t.level != "new" and any(
            self.count(t.id, f, x) for f in t.families for x in ("medium", "hard"))]
        per = max(1, min(6, self.room // MINUTES["review"]))
        self.gap_sessions = 0 if self.days < 3 or len(tested) < 3 else min(1 if self.days <= 7 else 2, -(-len(tested) // per))
        self.special = _calendar(aim, first, self.last, self.gap_sessions)
        self._moved_interview()

    def _moved_interview(self) -> None:
        """A checkpoint from a missed day moves to today, when rule 5 allows it. Kept days keep their interviews."""
        now = (self.today - self.first).days + 1
        fixed = [(date.fromisoformat(d) - self.first).days + 1 for d, day in self.keep.items() if any(
            t["kind"] == "checkpoint" and t["status"] in ("open", "done") for t in day["tasks"])]
        task = self.first_task
        if task and task["kind"] in ("checkpoint", "rehearsal"):
            rehearsals = [n for n, x in self.special.items() if x[0] == "rehearsal" and n >= now]
            slots = [n for n in range(now, self.days + 1) if self.special.get(n, ("normal",))[0] != "off"][:2 if task.get("part") else 1]
            gap = 3 if task["kind"] == "checkpoint" else 1
            if slots and slots[0] == now and all(self.special.get(n, ("normal",))[0] in ("normal", "checkpoint") for n in slots) and all(n - slots[-1] > gap for n in rehearsals):
                self.special = {n: x for n, x in self.special.items() if not (x[0] == "checkpoint" and now <= n < slots[-1] + 4)}
                length = min(task["minutes"], self.room)
                self.special |= {n: (task["kind"], length, p if task.get("part") else 0, 0) for p, n in enumerate(slots, 1)}
                fixed.append(now)
        starts = [n for n, x in sorted(self.special.items()) if x[0] == "checkpoint" and x[2] != 2]
        for n in starts:
            kept = (self.first + timedelta(days=n - 1)).isoformat() in self.keep
            if not kept and any(0 < abs(n - f) < 4 for f in fixed):
                which = self.special[n][3]
                self.special = {m: x for m, x in self.special.items() if not (x[0] == "checkpoint" and x[3] == which and m >= n and m - n < 7)}
        # The second half of an interview can't stand alone when its first half is on another day now.
        for n, x in list(self.special.items()):
            if x[0] in ("checkpoint", "rehearsal") and x[2] == 2 and n >= now and (self.first + timedelta(days=n - 1)).isoformat() not in self.keep:
                before = [m for m, y in self.special.items() if y[0] == x[0] and y[2] == 1 and y[3] == x[3] and m < n]
                on = (self.first + timedelta(days=before[-1] - 1)) if before else None
                if on is None or (on < self.today and on.isoformat() not in self.keep) or (on.isoformat() in self.keep and self.keep[on.isoformat()]["kind"] != x[0]):
                    del self.special[n]

    def count(self, concept: str, family: str, level: str) -> int:
        key = ("", family, level) if family == concepts.STORY else (concept, family, level)
        if key not in self.counts:
            self.counts[key] = int(self.unseen(concept, family, level))
        return self.counts[key]

    def minutes(self, kind: str) -> int:
        """The usual time, or the person's own after a week. A small day makes a small task."""
        usual = MINUTES[kind]
        if kind in self.pace:
            usual = max(5, 5 * round(usual * max(0.6, min(2.0, self.pace[kind])) / 5))
            usual = min(usual, self.room) if kind not in ("coding", "design") else min(usual, 2 * self.room)
        return min(usual, max(10, self.room)) if kind in ("lesson", "sql", "story") else usual

    def free_room(self, number: int) -> int:
        """Room on the next working day for the second half of a task."""
        for n in range(number + 1, self.days + 1):
            kind, length, _, _ = self.special.get(n, ("normal", 0, 0, 0))
            if kind == "off":
                continue
            if (self.first + timedelta(days=n - 1)).isoformat() in self.keep:
                return 0
            return 0 if kind == "light" else self.room - (MINUTES["gaps"] if kind == "gaps" else length) if kind in ("gaps", "checkpoint", "rehearsal") else (
                self.room * 2 // 3 if kind == "calm" else self.room)
        return 0


# ── making a plan ────────────────────────────────────────────────────────────
def make(aim: Aim, states: dict[str, Any], now: datetime, *, unseen: Unseen, pace: Optional[dict[str, float]] = None) -> Plan:
    """A new plan from today to the day before the interview. ValueError when the date can't work."""
    today = now.date()
    return _write(check_aim(aim, today), states, today, unseen=unseen, first=today, keep={}, version=1, pace=pace)


def _write(aim: Aim, states: dict[str, Any], today: date, *, unseen: Unseen, first: date, keep: dict[str, Day], version: int,
           pace: Optional[dict[str, float]] = None, first_task: Optional[Task] = None, horizon: Optional[date] = None) -> Plan:
    """`today` = the first day that may change. `horizon` = the real today: a plan without a date goes two weeks from there."""
    s = _Setting(aim, states, today, unseen=unseen, first=first, keep=keep, version=version, pace=pace, first_task=first_task, horizon=horizon)
    chosen = list(s.by_priority)
    if aim["size"]:
        chosen = chosen[:max(3, aim["size"])]
    if 3 <= s.days <= 7:
        chosen = chosen[:max(5, min(8, s.days + 1))]
    while True:
        run = _Run(s, chosen)
        days = run.play()
        seen = {c for day in days for t in day["tasks"] if t["status"] in ("open", "done") for c in _asked(t)}
        missing = [run.topics[c] for c in chosen if c not in seen]
        if not missing:
            break
        # Something did not fit. The least important of the same kind goes, and the days are played again.
        for group in {t.group for t in missing}:
            lost = sum(t.group == group for t in missing)
            mine = [c for c in chosen if run.topics[c].group == group]
            chosen = [c for c in chosen if c not in mine[-max(1, (lost + 1) // 2):]]
    taken = Counter()
    for day in days:
        if day["date"] in keep:
            continue
        for task in day["tasks"]:
            taken[day["date"]] += 1
            _finish(task, f"{day['date'][5:].replace('-', '')}-{version}-{taken[day['date']]}", s)
    _themes(days, s)
    plan = {
        "aim": aim, "days": days, "start": first.isoformat(), "version": version, "newUntil": s.new_until,
        "mustHaves": [{"concept": t.id, "label": t.label, "area": t.area, "group": t.group, "families": t.families, "priority": t.priority, "level": t.level, "new": t.fresh} for t in (
            _Topic(*s.topic_args[c]) for c in s.needs)],
        "rounds": [{k: r[k] for k in ("name", "section", "kind", "label", "basis")} for r in s.rounds],
        "notEnoughTimeFor": _left_out(s, chosen, seen), "thin": _thin(s, chosen), "expected": _expected(s), "changes": [], "question": None, "choices": [],
        "seen": _signature(states, s.needs), "messages": [],
    }
    _round_days(plan)
    plan["messages"], plan["choices"] = _messages(plan, s)
    return plan


def _asked(task: Task) -> list[str]:
    return [x["concept"] for x in task["concepts"]] or ([task["concept"]] if task["concept"] else [])


def _round_days(plan: Plan) -> None:
    for r in plan["rounds"]:
        r["days"] = sorted({d["date"] for d in plan["days"] for t in d["tasks"] if r["name"] in t["rounds"] and t["status"] in ("open", "done")})


def _finish(task: Task, task_id: str, s: _Setting) -> None:
    """Gives a task its id and the thing the app opens."""
    how, aim, minutes = task.pop("_"), s.aim, task["minutes"]
    task["id"] = task_id
    if how.get("whole"):
        task["whole"] = how["whole"]
    # Reading and exercises that go over two days are pages: an interview can't wait until tomorrow.
    if how["path"] and (not how["sections"] or task.get("part")):
        task["start"] = {"path": how["path"]}
        return
    sections = how["sections"]
    need = sum(rules.MIN_MINUTES[x["section"]] for x in sections)
    report = {"checkpoint": 10, "rehearsal": 5}.get(task["kind"], 0) if not task.get("part") else 5
    enough = [d for d in rules.DURATIONS if d - rules.reserved_minutes(d) >= need]
    length = max([d for d in enough if d <= minutes - report], default=enough[0])
    if length > minutes:
        count = len(task["concepts"])
        task["note"] = f"The room stays open for {length} minutes. You need about {minutes}, so stop after " + (
            "your question." if count == 1 else f"your {count} questions." if count else "that.")
    level = max((x["difficulty"] for x in sections), key=rules.DIFFICULTIES.index)
    task["start"] = {"setup": {
        "inputCase": "role", "role": aim["role"], "roleTitle": (aim["roleTitle"] or "My next job") if aim["role"] == "other" else aim["roleTitle"], "level": aim["level"],
        "company": aim["company"], "companyName": "" if aim["company"] else aim["companyName"], "companyGroup": aim["companyGroup"], "durationMinutes": length,
        "questionSource": "topics" if how["topics"] else "random", "codingTopics": how["topics"], "difficulty": level, "sections": [dict(x) for x in sections],
        "interviewMode": how["mode"], "prepTask": task_id,
        "focus": [{"concept": x["concept"], "family": x["family"], "reason": x["reason"][:200]} for x in task["concepts"]] if any(x["section"] in ("skills", "behaviour") for x in sections)
        else [],
    }}
    if how["mode"] == "learn":
        task["start"]["setup"]["focus"] = [{"concept": task["concept"], "family": "explain", "reason": task["reason"][:200]}]


def _themes(days: list[Day], s: _Setting) -> None:
    """One theme from one interview to the next, taken from what starts there."""
    stretch: list[Day] = []
    seen: set[str] = set()

    def close() -> None:
        new: Counter = Counter()
        for day in stretch:
            for task in day["tasks"]:
                for c in _asked(task) if task["kind"] != "review" else []:
                    if c not in seen and c in s.all and s.all[c].group != "story":
                        new[s.all[c].area] += 1
                    seen.add(c)
        top = [a for a, n in new.most_common(2) if n >= max(1, max(new.values()) / 2)]
        text = rules.join_words(concepts.areas()[a] for a in top) if top else "Repeat and close gaps"
        for day in stretch:
            if day["date"] not in s.keep:
                number = (date.fromisoformat(day["date"]) - s.first).days
                lead = f"Round {number // ROUND_WEEKS + 1}: " if s.days > 45 and s.aim["interviewOn"] else ""
                day["theme"] = f"{lead}{text}"

    for day in days:
        on = day["kind"]
        if on == "normal" and not day.get("calm"):
            stretch.append(day)
            continue
        if on == "off":
            continue
        close()
        stretch = []
        if day["date"] not in s.keep:
            big = next((t["title"] for t in day["tasks"] if t["kind"] == on), "")
            day["theme"] = {"gaps": "Find the gaps", "light": "Light review, readiness report and an early night"}.get(on) or (big if on in ("checkpoint", "rehearsal") else "Repair, short")
    close()


def _left_out(s: _Setting, chosen: list[str], seen: set[str]) -> list[dict[str, Any]]:
    out = []
    for c in s.needs:
        if c in s.left_out:
            out.append({"concept": c, "label": concepts.label(c), "why": "You asked to leave it out.", "wish": True})
        elif c not in chosen and c not in seen:
            if not concepts.lessons(c) and not any(s.count(c, f, level) for f in s.needs[c] for level in concepts.LEVELS):
                out.append({"concept": c, "label": concepts.label(c), "why": "I have no new question for it yet.", "questions": True})
                continue
            why = ("Nothing new in the last two days." if s.new_until == 0 else "You chose a smaller aim, and other topics matter more." if s.aim["size"] else
                   f"{s.days} days are not enough for everything, and other topics matter more for this job.")
            out.append({"concept": c, "label": concepts.label(c), "why": why})
    return out


def _thin(s: _Setting, chosen: list[str]) -> list[dict[str, str]]:
    """Must-haves with fewer new questions than the job needs. Said openly, because then checks are missing."""
    out = []
    for c in s.needs:
        t = s.all.get(c)
        if c not in chosen or t is None or t.group == "story":
            continue
        empty = [f for f in t.families if not s.count(c, f, "medium") + s.count(c, f, "hard")]
        if empty:
            names = rules.join_words(concepts.FAMILIES[f] for f in empty)
            why = "I have no new question for this yet." if len(empty) == len(t.families) else f"I have no new question for {names} yet."
            out.append({"concept": c, "label": t.label, "why": why})
    if any(s.all[c].group == "story" for c in chosen if c in s.all) and not s.count("ownership", concepts.STORY, "medium") + s.count("ownership", concepts.STORY, "hard"):
        out.append({"concept": "ownership", "label": "Your stories", "why": "You have heard all my questions about real examples."})
    return out


def _expected(s: _Setting) -> dict[str, int]:
    """What the simulation says for days, minutes and level like these. A calculation, not a promise."""
    levels = Counter(t.level for t in s.all.values())
    table = REACHED[max(AREA_LEVELS, key=lambda x: levels[x])] if levels else REACHED["some"]
    days = sum((s.first + timedelta(days=n)).weekday() not in s.aim["daysOff"] for n in range(s.days))

    def between(x: float, points: list[tuple[float, float]]) -> float:
        if x <= points[0][0]:
            return points[0][1] * x / points[0][0]
        for (a, low), (b, high) in zip(points, points[1:]):
            if x <= b:
                return low + (high - low) * (x - a) / (b - a)
        return points[-1][1]

    must = len(s.all)
    ready, solid = (between(days, [(d, between(s.aim["minutesPerDay"], [(m, row[i][which]) for i, m in enumerate((30, 60, 120))])) for d, row in table.items()]) for which in (0, 1))
    by_time = round(ready * must / 20), round(solid * must / 20)
    # Nobody can show a topic without questions, however much time there is.
    can = [_provable(s, t) for t in s.all.values()]
    by_questions = sum(all_ for all_, _ in can), sum(two for _, two in can)
    return {"must": must, "jobReady": min(by_time[0], by_questions[0]), "solid": min(by_time[1], by_questions[1]), "limit": "questions" if by_questions[0] < by_time[0] else "time"}


def _provable(s: _Setting, t: _Topic) -> tuple[bool, bool]:
    """(can be ready for the job, can be solid), counting what was shown before and the questions that are left."""
    left = {f: s.count(t.id, f, "medium") + s.count(t.id, f, "hard") for f in dict.fromkeys([*t.families, *(concepts.FAMILIES if t.group == "talk" else ())])}
    ways = len({*t.shown, *(f for f, n in left.items() if n)}) if t.group == "talk" else len(t.shown) + sum(left.values())
    solid = t.state in ("solid", "job_ready") or ways >= 2
    return t.ready or (solid and all(f in t.shown or left.get(f) for f in t.families)), solid


def _messages(plan: Plan, s: _Setting) -> tuple[list[str], list[dict[str, str]]]:
    out, choices, aim, minutes = [], [], s.aim, s.aim["minutesPerDay"]
    left = [x for x in plan["notEnoughTimeFor"] if not x.get("wish") and not x.get("questions")]
    kept = len(s.all) - len(left)
    ready, must = plan["expected"]["jobReady"], plan["expected"]["must"]
    if s.days <= 2 and aim["interviewOn"]:
        out.append("The interview is close, so there is nothing new now. We look at open mistakes, your best stories and a light review. Then an early night.")
    elif aim["interviewOn"] and (left or (ready < 0.7 * must and plan["expected"]["limit"] == "time")):
        text = f"In {s.days} days with {minutes} minutes a day we can't make everything solid. "
        text += (f"I'd take these {kept} topics first. We leave out {_names([x['concept'] for x in left])}." if left else
                 f"About {ready} of {must} must-haves can be ready for the job by then." if ready else "All must-haves come up, but nobody gets fully ready in so few days.")
        out.append(text)
        choices = [{"key": k, "label": v} for k, v in CHOICES.items()]
    company = packs.load()["companies"][aim["company"]]["name"] if aim["company"] else ""
    labels = {r["label"] for r in plan["rounds"]}
    if labels == {"reports"}:
        out.append(f"The rounds for {company} come from candidate reports, not from the company.")
    elif labels == {"official"}:
        out.append(f"The rounds come from {company}'s own page.")
    elif "yours" not in labels:
        out.append(f"The rounds{f' for {company}' if company else ''} are my estimate. If the recruiter tells you more, change them.")
    if not fits_interview(minutes):
        out.append(f"{minutes} minutes a day is too short for a full practice interview. Take 30 minutes on one day a week if you can.")
    elif minutes < 30 and any(r["section"] == "case_study" for r in plan["rounds"]):
        out.append("A case study needs 30 minutes in one go, so it only fits on a longer day.")
    if rare := [r["name"] for r in plan["rounds"] if len(r["days"]) < 2]:
        out.append(f"There is no room to practise {'this round' if len(rare) == 1 else 'these rounds'} twice: {rules.join_words(rare)}.")
    if plan["thin"]:
        names = [x["label"] for x in plan["thin"]]
        shown = rules.join_words([names[0], *map(_low, names[1:4])] + ([f"{len(names) - 4} more"] if len(names) > 4 else []))
        out.append(f"I still have few new questions for some topics: {_low(shown)}. There I plan lessons and fewer checks."
                   + (f" So {f'only {ready} of {must} must-haves' if ready else 'no must-have'} can be shown as ready for the job for now." if plan["expected"]["limit"] == "questions" and aim["interviewOn"] else ""))
    levels = Counter(t.level for t in s.all.values())
    if aim["interviewOn"] and s.days > 2 and levels["strong"] > 0.8 * max(1, len(s.all)):
        out.append("You know most of this already, so you get hard questions and rehearsals. A harder aim is possible too.")
    return [*s.news, *out], choices


# ── changing a plan ──────────────────────────────────────────────────────────
def _signature(states: dict[str, Any], needs: Iterable[str]) -> list[list[Any]]:
    """What a new plan would look at. An ordinary good answer is what the plan expected, so it changes nothing."""
    return [[c, s.get("missesInRow") or 0, "check_again" in (s.get("marks") or []), s["state"] == "job_ready", any(r != "good" for r in (s.get("families") or {}).values())]
            for c in needs if (s := states.get(c)) and s.get("state", "new") != "new"]


def update(plan: Plan, states: dict[str, Any], now: datetime, *, unseen: Unseen, aim: Optional[Aim] = None, pace: Optional[dict[str, float]] = None,
           again: bool = False) -> tuple[Plan, str]:
    """(plan, why). Call it when the plan is opened and after something happened. Without a missed day or a new aim, today and
    the next two days stay as they are. `why` is one sentence, or "" when nothing changed that the person has to know.
    `again` = look at the later days even when no answer was a surprise (after a checkpoint)."""
    today, first = now.date(), date.fromisoformat(plan["start"])
    plan = copy.deepcopy(plan)
    days = {d["date"]: d for d in plan["days"]}
    old_aim = plan["aim"]
    goal = check_aim({**old_aim, **aim}, today, starts=first) if aim else old_aim
    if goal["interviewOn"] and date.fromisoformat(goal["interviewOn"]) <= today and today != first:
        return plan, ""                              # the plan is over; prep.py asks how it went
    missed = [(d, t) for d in plan["days"] if date.fromisoformat(d["date"]) < today for t in d["tasks"] if t["status"] == "open"]
    first_task = None
    if missed:
        for _, task in missed:
            task["status"] = "missed"
        weight = {m["concept"]: m["priority"] for m in plan["mustHaves"]}
        late = [t for _, t in missed if t.get("part") != 2]
        if late:
            first_task = max(late, key=lambda t: ({"checkpoint": 9, "rehearsal": 9, "review": 0}.get(t["kind"], 1), weight.get(t["concept"], 0.7)))
            first_task["status"] = "moved"
    short = goal["interviewOn"] is None and (date.fromisoformat(plan["days"][-1]["date"]) - today).days < 10
    if not missed and not aim and not again and not short and _signature(states, [m["concept"] for m in plan["mustHaves"]]) == plan["seen"]:
        return plan, ""

    gone = [d for d in plan["days"] if d["date"] < today.isoformat()]
    if missed or aim:
        busy = days.get(today.isoformat())
        keep = [*gone, *([busy] if busy and any(t["status"] == "done" for t in busy["tasks"]) else [])]
    else:
        until = (today + timedelta(days=KEPT_DAYS)).isoformat()
        keep = [d for d in plan["days"] if d["date"] < until]
        if len(keep) == len(plan["days"]) and not short:
            plan["seen"] = _signature(states, [m["concept"] for m in plan["mustHaves"]])
            return plan, ""
    start = date.fromisoformat(keep[-1]["date"]) + timedelta(days=1) if keep and keep[-1]["date"] >= today.isoformat() else today
    new = _write(goal, states, start, unseen=unseen, first=first, keep={d["date"]: d for d in keep}, version=plan["version"] + 1, pace=pace, first_task=first_task, horizon=today)
    run = _missed_run(plan, today)
    why = _why(plan, new, states, today, missed=[d for d, _ in missed], moved=first_task, aim=bool(aim))
    new["changes"], new["question"] = plan["changes"], plan["question"] if not aim else None
    if not missed and not aim and _shape(new) == _shape(plan):
        plan["seen"] = new["seen"]
        return plan, ""
    if run >= 3 and missed and not aim:
        new["question"] = {"id": "missed", "text": f"You missed {run} days. That happens. What fits better now?", "choices": [{"key": k, "label": CHOICES[k]} for k in ("later", "less", "more")
                                                                                                                             if k != "later" or goal["interviewOn"]]}
    if why:
        new["changes"] = [*new["changes"], {"at": now.isoformat(timespec="seconds"), "why": why}]
    return new, why


def _shape(plan: Plan) -> list[Any]:
    return [(d["date"], d["kind"], [(t["kind"], t["minutes"], _asked(t), t["status"]) for t in d["tasks"]]) for d in plan["days"]]


def _missed_run(plan: Plan, today: date) -> int:
    """Working days in a row before today on which nothing was done."""
    run = 0
    for day in reversed([d for d in plan["days"] if d["date"] < today.isoformat() and d["tasks"]]):
        if any(t["status"] == "done" for t in day["tasks"]):
            break
        run += 1
    return run


def _name(task: Task) -> str:
    """A task inside a sentence."""
    if task["kind"] in ("practice", "lesson", "review", "coding", "sql", "story", "gaps") and task["concept"]:
        return _low(concepts.label(task["concept"]))
    title = task["title"].split(", part")[0]
    return _low(title.split(":")[0]) if task["kind"] in ("checkpoint", "rehearsal") else _low(title)


def _why(old: Plan, new: Plan, states: dict[str, Any], today: date, *, missed: list[Day], moved: Optional[Task], aim: bool) -> str:
    """One plain sentence about the change that matters most."""
    if aim:
        a, b = old["aim"], new["aim"]
        if a["role"] != b["role"] or a["level"] != b["level"] or a["company"] != b["company"]:
            company = f" at {packs.load()['companies'][b['company']]['name']}" if b["company"] else ""
            name = rules.ROLES[b["role"]] if b["role"] != "other" else b["roleTitle"] or "your next job"
            return f"Your aim is now {rules.LEVELS[b['level']].lower()} {name}{company}, so the must-haves changed and everything you showed still counts."
        if a["interviewOn"] != b["interviewOn"]:
            return (f"Your interview is now on {_day_name(date.fromisoformat(b['interviewOn']))}, so I planned the days again and everything you showed still counts." if b["interviewOn"]
                    else "There is no date now, so I plan two weeks at a time.")
        if a["minutesPerDay"] != b["minutesPerDay"]:
            return f"You have {b['minutesPerDay']} minutes a day now, so I planned the days again."
        if b["size"] and a["size"] != b["size"]:
            return "I made the aim smaller, so the most important topics get the time."
        return "You changed your aim, so I planned the days again."
    if missed:
        names = sorted({d["date"] for d in missed})
        empty = [d for d in names if not any(t["status"] == "done" for x in old["days"] if x["date"] == d for t in x["tasks"])]
        there = moved and any(d["date"] >= today.isoformat() and (set(_asked(t)) & set(_asked(moved)) or t["kind"] == moved["kind"]) for d in new["days"][:len(old["days"])] for t in d["tasks"]
                              if d["date"] == today.isoformat())
        end = f", so I moved {_name(moved)} to today and no day gets longer." if there else ", so the plan goes on from today and no day gets longer."
        if not empty:
            return "You did not finish everything" + end
        return (f"You missed {date.fromisoformat(empty[0]):%A}" if len(empty) == 1 else f"You missed {len(empty)} days") + end

    def later(plan: Plan) -> tuple[Counter, dict[str, str]]:
        count, first = Counter(), {}
        for day in plan["days"]:
            if day["date"] >= (today + timedelta(days=KEPT_DAYS)).isoformat():
                for task in day["tasks"]:
                    if task["kind"] in ("practice", "lesson", "review", "coding", "sql", "story"):
                        for c in _asked(task):
                            count[c] += 1
                            first.setdefault(c, day["date"])
        return count, first

    (before, was), (after, now_) = later(old), later(new)
    weight = {m["concept"]: m["priority"] for m in new["mustHaves"]}
    trouble = sorted((c for c in weight if (s := states.get(c)) and s.get("state") != "new" and ((s.get("missesInRow") or 0) or "check_again" in (s.get("marks") or [])
                                                                                                 or (s.get("latest") is not None and s["latest"] < 3.5))),
                     key=lambda c: (-(states[c].get("missesInRow") or 0), -weight[c]))
    if trouble and (misses := states[trouble[0]].get("missesInRow") or 0) >= 2:
        c = trouble[0]
        below = next(iter(concepts.below(c)), None)
        step = f"we first look at {_low(concepts.label(below))} and then read the lesson" if misses == 2 and below else "we read the lesson before the next question"
        return f"{concepts.label(c)} was missed {'twice' if misses == 2 else f'{misses} times'}, so {step}."
    pushed = sorted((c for c in was if c in now_ and now_[c] > was[c] and c not in trouble), key=lambda c: -weight.get(c, 0))
    helped = [c for c in trouble if after[c] >= before[c] and after[c]]
    if helped and pushed:
        return f"I moved {_low(concepts.label(pushed[0]))} to {date.fromisoformat(now_[pushed[0]]):%A}, because {_low(concepts.label(helped[0]))} needs one more try."
    if helped:
        return f"{concepts.label(helped[0])} gets one more try, because the last answer was not good yet."
    quick = [c for c in weight if (states.get(c) or {}).get("state") == "job_ready" and after[c] < before[c]]
    if quick:
        return f"You already showed {_names(quick, 2)}, so there is more time for the rest."
    if _shape(old)[:len(new["days"])] == _shape(new)[:len(old["days"])]:
        return ""                                    # only more days at the end of a plan without a date
    if new["aim"]["interviewOn"] is None and len(new["days"]) > len(old["days"]):
        return "I planned the next two weeks from what you showed so far."
    return "I put the later days in a better order after your last answers."


def answer(plan: Plan, choice: str, states: dict[str, Any], now: datetime, *, unseen: Unseen) -> tuple[Plan, str]:
    """What the person chose when the plan did not fit, or after three missed days."""
    aim = plan["aim"]
    if choice == "more":
        change = {"minutesPerDay": next((m for m in STEPS if m > aim["minutesPerDay"]), 240)}
    elif choice == "later" and aim["interviewOn"]:
        change = {"interviewOn": (date.fromisoformat(aim["interviewOn"]) + timedelta(days=7)).isoformat()}
    elif choice == "less":
        kept = len(plan["mustHaves"]) - len(plan["notEnoughTimeFor"])
        change = {"size": max(3, kept * 7 // 10)}
    else:
        raise ValueError("Choose one of the answers.")
    return update(plan, states, now, unseen=unseen, aim=change)


def _find(plan: Plan, task_id: str) -> tuple[Day, Task]:
    for day in plan["days"]:
        for task in day["tasks"]:
            if task["id"] == task_id:
                return day, task
    raise ValueError("This task is not in the plan any more.")


def _sound(plan: Plan) -> bool:
    """After two tasks changed places: is the plan still inside its rules?"""
    most, order, new = int(plan["aim"]["minutesPerDay"] * FREE), {}, {m["concept"] for m in plan["mustHaves"] if m["new"]}
    first = date.fromisoformat(plan["start"])
    place = 0
    new -= {c for d in plan["days"] for t in d["tasks"] if t["kind"] in ("gaps", "checkpoint") for c in _asked(t)}      # tested already
    for day in plan["days"]:
        if sum(t["minutes"] for t in day["tasks"] if t["status"] in ("open", "done")) + day["close"] > most:
            return False
        for task in day["tasks"]:
            place += 1
            for c in _asked(task) if task["status"] in ("open", "done") else []:
                order.setdefault(c, (place, (date.fromisoformat(day["date"]) - first).days + 1))
    return all(order[c][1] <= plan["newUntil"] and all(order[n][0] < order[c][0] for n in concepts.below(c) if n in new and n in order) for c in new if c in order)


def _exchange(plan: Plan, task_id: str, other_id: str) -> Plan:
    plan = copy.deepcopy(plan)
    (here, mine), (there, other) = _find(plan, task_id), _find(plan, other_id)
    i, j = here["tasks"].index(mine), there["tasks"].index(other)
    here["tasks"][i], there["tasks"][j] = other, mine
    for day in (here, there):
        day["minutes"] = sum(t["minutes"] for t in day["tasks"] if t["status"] in ("open", "done")) + day["close"]
    _round_days(plan)
    return plan


def swap_options(plan: Plan, task_id: str, now: datetime) -> list[Task]:
    """Two other tasks from the next days that fit in the place of this one. Fewer when nothing else fits."""
    day, task = _find(plan, task_id)
    if task["status"] != "open" or task.get("part") or task["kind"] in ("checkpoint", "rehearsal", "gaps", "review"):
        return []
    tried: set[tuple[str, str]] = set()
    out: list[Task] = []
    for other_day in plan["days"]:
        if other_day["date"] <= max(day["date"], now.date().isoformat()) or other_day["kind"] == "light":
            continue
        for other in other_day["tasks"]:
            key = (other["kind"], other["concept"])
            if (other["status"] != "open" or other.get("part") or other["kind"] in ("checkpoint", "rehearsal", "gaps", "review") or key in tried
                    or (other["concept"] and other["concept"] == task["concept"])):
                continue
            changed = _exchange(plan, task_id, other["id"])
            if _sound(changed):
                tried.add(key)
                out.append(other)
    # The nearest one, and one of another kind when there is one.
    second = next((o for o in out if o["kind"] != out[0]["kind"]), None)
    return [out[0], second] if second else out[:2]


def swap(plan: Plan, task_id: str, option_id: str, now: datetime) -> tuple[Plan, str]:
    options = {o["id"]: o for o in swap_options(plan, task_id, now)}
    if option_id not in options:
        raise ValueError("This task does not fit here. Pick one of the two.")
    _, task = _find(plan, task_id)
    new = _exchange(plan, task_id, option_id)
    there, _ = _find(new, task_id)
    why = f"You swapped {_name(task)} for {_name(options[option_id])}, so it comes back on {_day_name(date.fromisoformat(there['date']))}."
    new["changes"] = [*new["changes"], {"at": now.isoformat(timespec="seconds"), "why": why}]
    return new, why


def quick(plan: Plan, states: dict[str, Any], now: datetime, *, unseen: Unseen) -> tuple[Plan, str]:
    """"I only have 10 minutes": two reviews today, and the rest of the day moves on."""
    plan, today = copy.deepcopy(plan), now.date()
    day = next((d for d in plan["days"] if d["date"] == today.isoformat()), None)
    if day is None:
        raise ValueError("There is no plan for today.")
    first = date.fromisoformat(plan["start"])
    s = _Setting(plan["aim"], states, today, unseen=unseen, first=first, keep={}, version=plan["version"] + 1, pace=None, first_task=None)
    run, at = _Run(s, list(s.by_priority)), today.toordinal()
    asked = {c for t in day["tasks"] if t["status"] == "done" for c in _asked(t)}
    waiting = sorted((t for t in run.topics.values() if t.group == "talk" and t.touched and t.id not in asked), key=lambda t: (t.due or at, -t.priority))
    waiting += [t for c in s.order if (t := run.topics[c]).group == "talk" and not t.touched and s.new_until >= (today - first).days + 1 and not run.blocked(t) and t.learned]
    asks = []
    for t in waiting:
        if len(asks) < 2 and (question := run.next_question(t, at)):
            asks.append(run.ask(t, question, at))
    if not asks:
        raise ValueError("I have no short review for today. Read one page of a lesson instead.")
    open_ = [t for t in day["tasks"] if t["status"] == "open"]
    task = run.task("review", 5 * len(asks), "Quick review: " + rules.join_words([concepts.label(asks[0]["concept"]), *(_low(concepts.label(a["concept"])) for a in asks[1:])]),
                    "You have little time today. A short review keeps things fresh.", asks=asks, sections=[{"section": "skills", "difficulty": asks[0]["level"]}])
    _finish(task, f"{day['date'][5:].replace('-', '')}-{s.version}-1", s)
    close = 1
    day.update(tasks=[task, *(t for t in day["tasks"] if t["status"] == "done")], quick=True, kind=day["kind"] if day["kind"] in ("light", "off") else "normal", close=close, theme="Quick day")
    day["minutes"] = sum(t["minutes"] for t in day["tasks"]) + close
    weight = {m["concept"]: m["priority"] for m in plan["mustHaves"]}
    late = [t for t in open_ if t["kind"] != "review" and t.get("part") != 2]
    moved = max(late, key=lambda t: (t["kind"] in ("checkpoint", "rehearsal"), weight.get(t["concept"], 0.7)), default=None)
    keep = {d["date"]: d for d in plan["days"] if d["date"] <= day["date"]}
    tomorrow = today + timedelta(days=1)
    if s.last < tomorrow:
        new = plan
    else:
        new = _write(plan["aim"], states, tomorrow, unseen=unseen, first=first, keep=keep, version=plan["version"] + 1, first_task=moved, horizon=today)
        new["changes"], new["question"] = plan["changes"], plan["question"]
    why = f"You had little time today, so {_name(moved)} moves on." if moved else "You had little time today, so today is a short review."
    new["changes"] = [*new["changes"], {"at": now.isoformat(timespec="seconds"), "why": why}]
    return new, why
