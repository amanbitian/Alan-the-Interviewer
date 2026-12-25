"""Pre Buddy planner: the 12 fixed rules, 5,000 made-up plans, three learners on their way, and what happens when life happens."""
from __future__ import annotations

import copy
import json
import random
import time
from datetime import date, datetime, timedelta

import pytest

from buddy.services.buddy.blueprint import builder, inputs, packs, rules
from buddy.services.buddy.coach import concepts, plan as planner, skills

NOW = datetime(2026, 12, 24, 9)
JOBS = list(rules.ROLES)
QUESTIONS = ("review", "practice", "gaps", "checkpoint", "story", "coding", "sql")   # tasks that ask something
SPECIAL = ("gaps", "checkpoint", "rehearsal")


def plenty(concept, family, level):
    return 3


def aim(days=30, minutes=60, **more):
    when = None if days is None else (NOW.date() + timedelta(days=days)).isoformat()
    return {"role": "ai_engineer", "level": "senior", "company": "anthropic", "interviewOn": when, "minutesPerDay": minutes, **more}


def make(a, states=None, unseen=plenty, now=NOW):
    return planner.make(a, states or {}, now, unseen=unseen)


def tasks(plan, *kinds):
    return [(day, task) for day in plan["days"] for task in day["tasks"] if not kinds or task["kind"] in kinds]


def asked(task):
    """The concepts of one task."""
    return [x["concept"] for x in task.get("concepts") or []] or ([task["concept"]] if task["concept"] else [])


def number(plan, day):
    return (date.fromisoformat(day["date"]) - date.fromisoformat(plan["days"][0]["date"])).days + 1


def working(plan):
    return [day for day in plan["days"] if day["kind"] != "off"]


def first_seen(plan, *without):
    found = {}
    for place, (day, task) in enumerate(tasks(plan)):
        if task["kind"] not in without:
            for concept in asked(task):
                found.setdefault(concept, (number(plan, day), place))
    return found


# ── the 12 rules, as checks for any new plan. Each returns what is wrong. ────
def rule_1(plan, a, states, unseen):
    """A day never goes over the time, 10% stays free, a longer task is split over two days."""
    wrong, parts = [], {}
    for at, day in enumerate(working(plan)):
        total = sum(t["minutes"] for t in day["tasks"]) + day["close"]
        if total != day["minutes"] or total > int(a["minutesPerDay"] * 0.9):
            wrong.append(f"{day['date']}: {total} minutes")
        for task in day["tasks"]:
            if task.get("part"):
                parts.setdefault(task["whole"], []).append((at, task["part"]))
    for whole, found in parts.items():
        if [p for _, p in found] != [1, 2] or found[1][0] - found[0][0] != 1:
            wrong.append(f"{whole} is split like this: {found}")
    return wrong + [f"{d['date']} is off but not empty" for d in plan["days"] if d["kind"] == "off" and (d["tasks"] or d["minutes"])]


def rule_2(plan, a, states, unseen):
    """Importance x gap decides what gets in, and what others build on comes first."""
    # One question about what a missed concept builds on is a step down, not a place in the plan.
    steady = {**plan, "days": [{**d, "tasks": [t for t in d["tasks"] if "is what it builds on" not in t["reason"]]} for d in plan["days"]]}
    seen = first_seen(steady, *SPECIAL)
    tested = {c for _, t in tasks(plan) if t["kind"] in SPECIAL or "is what it builds on" in t["reason"] for c in asked(t)}
    fresh = {c for c in seen if states.get(c, {}).get("state", "new") == "new" and c not in tested}
    wrong = [f"{c} comes before {need}" for c in fresh for need in concepts.below(c) if need in fresh and seen[need][1] > seen[c][1]]
    must = {m["concept"]: m for m in plan["mustHaves"]}
    out = {x["concept"] for x in plan["notEnoughTimeFor"] if x["concept"] in must and not x.get("wish")}
    for group in {m["group"] for m in must.values()}:
        mine = [m for m in must.values() if m["group"] == group]
        kept = [m["priority"] for m in mine if m["concept"] in seen]
        left = [m["priority"] for m in mine if m["concept"] in out]
        if kept and left and max(left) > min(kept) + 1e-9:
            wrong.append(f"{group}: something less important got in")
    return wrong


def rule_3(plan, a, states, unseen):
    """Reviews come first and take at most a third of a day."""
    wrong = []
    for day in working(plan):
        whole = a["minutesPerDay"] * (0.5 if day["kind"] == "light" else 1)
        kinds = [t["kind"] == "review" for t in day["tasks"]]
        if sum(t["minutes"] for t in day["tasks"] if t["kind"] == "review") > whole / 3 + 1e-9:
            wrong.append(f"{day['date']}: too many reviews")
        if kinds != sorted(kinds, reverse=True):
            wrong.append(f"{day['date']}: a review is not first")
    return wrong


def rule_4(plan, a, states, unseen):
    """No new concept in the last 5 days, or the last 2 when there are 7 or fewer. One or two days: nothing new at all."""
    if not a["interviewOn"]:
        return []
    days = number(plan, plan["days"][-1])
    until = 0 if days <= 2 else days - (2 if days <= 7 else 5)
    return [f"{c} is new on day {day} of {days}" for c, (day, _) in first_seen(plan).items()
            if day > until and states.get(c, {}).get("state", "new") == "new"]


def rule_5(plan, a, states, unseen):
    """A checkpoint every 7 days, but none within 3 days of the last rehearsal."""
    checks = sorted({number(plan, d) for d, t in tasks(plan, "checkpoint") if t.get("part", 1) == 1})
    ends = [number(plan, d) for d, t in tasks(plan, "checkpoint")]
    last = max((number(plan, d) for d, t in tasks(plan, "rehearsal")), default=None)
    wrong = [f"checkpoint on day {c}, rehearsal on day {last}" for c in ends if last and last - c <= 3]
    if not planner.fits_interview(a["minutesPerDay"]):
        return wrong + (["an interview that does not fit"] if checks else [])
    free = [number(plan, d) for d in working(plan)]
    limit = (last - 4) if last else 0 if a["interviewOn"] else free[-1]
    spare = 7 if a.get("daysOff") or a["minutesPerDay"] < 48 else 1
    for week in range(7, limit - spare + 1, 7):
        if not any(abs(c - week) <= max(1, spare - 1) for c in checks):
            wrong.append(f"no checkpoint near day {week}")
    return wrong + [f"checkpoints on days {x} and {y}" for x, y in zip(checks, checks[1:]) if y - x < 4]


def rule_6(plan, a, states, unseen):
    """The last day is half as long, with nothing new."""
    if not a["interviewOn"]:
        return []
    last = working(plan)[-1]
    wrong = [] if last["kind"] == "light" else ["the last day is not light"]
    if last["minutes"] > a["minutesPerDay"] / 2:
        wrong.append(f"the last day has {last['minutes']} minutes")
    known = {c for d, t in tasks(plan) if d is not last for c in asked(t)} | {c for c, s in states.items() if s["state"] != "new"}
    return wrong + [f"{c} is new on the last day" for t in last["tasks"] for c in asked(t) if c not in known]


def rule_7(plan, a, states, unseen):
    """A check is only planned if an unseen question exists."""
    used = {}
    for _, task in tasks(plan, *QUESTIONS):
        for x in task["concepts"] if task.get("part", 1) == 1 or task["kind"] == "checkpoint" else []:
            key = ("", "story") if x["family"] == "story" else (x["concept"], x["family"])
            used[key] = used.get(key, 0) + 1
    people = next(c for c in concepts.all_concepts() if concepts.is_people(c))
    there = lambda c, f: sum(unseen(c or people, f, level) for level in ("medium", "hard"))  # noqa: E731
    return [f"{c or 'stories'} {f}: {n} checks, {there(c, f)} questions" for (c, f), n in used.items() if n > there(c, f)]


def rule_8(plan, a, states, unseen):
    """Every round of the company appears at least twice, if there is time. If not, the plan says so."""
    wrong = []
    for r in plan["rounds"]:
        days = sorted(d["date"] for d, t in tasks(plan) if r["name"] in t["rounds"])
        if sorted(set(days)) != r["days"]:
            wrong.append(f"{r['name']}: the list of days is wrong")
        if len(r["days"]) < 2 and not any(r["name"] in m for m in plan["messages"]):
            wrong.append(f"{r['name']} comes {len(r['days'])} times and nobody says so")
    return wrong


def rule_9(plan, a, states, unseen):
    """Every must-have is in the plan or on the list "Not enough time for", never on both."""
    must = {m["concept"] for m in plan["mustHaves"]}
    seen, out = set(first_seen(plan)), {x["concept"] for x in plan["notEnoughTimeFor"]}
    return [f"{c} is nowhere" for c in must - seen - out] + [f"{c} is in both" for c in seen & out]


def rule_10(plan, a, states, unseen):
    """Each task shows its reason."""
    return [f"{t['title']} has no reason" for _, t in tasks(plan) if not t["reason"].strip() or not t["title"].strip()] + [
        f"{x['label']} is left out without a reason" for x in plan["notEnoughTimeFor"] if not x["why"].strip()]


def rule_12(plan, a, states, unseen):
    """Company facts keep their label."""
    pack = packs.pack_for(a.get("company"), a["role"]) if a.get("company") else None
    sure = {"official": "official", "guide": "reports", "reports": "reports"}.get(pack["basis"]["key"], "estimate") if pack and pack["rounds"] else "estimate"
    return [f"{r['name']} says {r['label']}, not {sure}" for r in plan["rounds"] if r["label"] != sure]


RULES = (rule_1, rule_2, rule_3, rule_4, rule_5, rule_6, rule_7, rule_8, rule_9, rule_10, rule_12)


def broken(plan, a, states, unseen):
    return [f"{rule.__name__}: {x}" for rule in RULES for x in rule(plan, a, states, unseen)]


# ── one test for each rule ───────────────────────────────────────────────────
@pytest.mark.parametrize("minutes, most", [(15, 13), (30, 27), (45, 40), (60, 54), (120, 108), (240, 216)])
def test_rule_1_a_day_never_goes_over_the_time(minutes, most):
    a = aim(minutes=minutes)
    plan = make(a)
    assert not rule_1(plan, a, {}, plenty)
    assert max(day["minutes"] for day in plan["days"]) <= most


def test_rule_1_a_long_task_is_split_over_two_days():
    plan = make(aim(minutes=30))
    halves = [t for _, t in tasks(plan) if t.get("part")]
    assert {"rehearsal", "coding", "design"} <= {t["kind"] for t in halves}
    assert all(t["minutes"] <= 25 for t in halves)


def test_rule_2_basics_come_first_and_the_important_things_get_in():
    a = aim(days=7, areas={area: "new" for area in concepts.areas()})
    plan = make(a)
    assert not rule_2(plan, a, {}, plenty)
    kept = [m for m in plan["mustHaves"] if m["concept"] in first_seen(plan)]
    assert 5 <= len(kept) <= 8 and "grounding" in {m["concept"] for m in kept}
    seen = first_seen(make(aim(days=40, areas=a["areas"])))
    assert seen["vector-search"] < seen["grounding"] and seen["tool-calling"] < seen["loops-stopping"]


def test_rule_3_reviews_come_first_and_stay_small():
    a = aim(days=60)
    plan = make(a)
    assert not rule_3(plan, a, {}, plenty)
    often = {m["concept"]: sum(any(m["concept"] in asked(t) for t in d["tasks"]) for d in plan["days"]) for m in plan["mustHaves"] if m["group"] == "talk"}
    assert min(often.values()) >= 4, "every must-have comes back again and again"


@pytest.mark.parametrize("days", [1, 2, 3, 7, 8, 14, 30, 60])
def test_rule_4_nothing_new_at_the_end(days):
    for level in ("new", "some", "strong"):
        a = aim(days=days, areas={area: level for area in concepts.areas()})
        assert not rule_4(make(a), a, {}, plenty)


@pytest.mark.parametrize("days, checkpoints", [(7, []), (9, [3]), (14, [7]), (20, [7, 14]), (30, [7, 14, 21]), (60, [7, 14, 21, 28, 35, 42, 49]), (None, [7, 14])])
def test_rule_5_a_checkpoint_every_week(days, checkpoints):
    a = aim(days=days)
    plan = make(a)
    assert not rule_5(plan, a, {}, plenty)
    assert [number(plan, d) for d, _ in tasks(plan, "checkpoint")] == checkpoints


@pytest.mark.parametrize("days", [1, 2, 5, 14, 30])
def test_rule_6_the_last_day_is_light(days):
    a = aim(days=days)
    plan = make(a)
    assert not rule_6(plan, a, {}, plenty)
    assert plan["days"][-1]["kind"] == "light" and plan["days"][-1]["minutes"] <= 30


def test_rule_7_no_check_without_an_unseen_question():
    a = aim(areas={"rag": "strong"})
    few = lambda c, f, level: int(c != "grounding" and level == "medium")  # noqa: E731
    plan = make(a, unseen=few)
    assert not rule_7(plan, a, {}, few)
    assert {t["kind"] for _, t in tasks(plan) if "grounding" in asked(t)} == {"lesson"}
    assert any("Grounding" in x["label"] for x in plan["thin"]) and any("questions" in m for m in plan["messages"])
    nothing = make(a, unseen=lambda c, f, level: 0)
    assert not [t for _, t in tasks(nothing, *QUESTIONS) if t["concepts"]]


def test_rule_8_every_round_comes_twice():
    a = aim()
    plan = make(a)
    assert not rule_8(plan, a, {}, plenty)
    assert [r["name"] for r in plan["rounds"]] == ["Practical coding", "LLM system design", "Customer conversation", "Values"]
    assert all(len(r["days"]) >= 2 for r in plan["rounds"])
    short = make(aim(days=3))
    assert any(len(r["days"]) < 2 for r in short["rounds"]) and not rule_8(short, aim(days=3), {}, plenty)


def test_rule_9_every_must_have_is_in_the_plan_or_on_the_list():
    for days in (1, 3, 7, 10, 30):
        a = aim(days=days, areas={area: "new" for area in concepts.areas()})
        plan = make(a)
        assert not rule_9(plan, a, {}, plenty)
        assert days == 30 or plan["notEnoughTimeFor"]


def test_rule_10_each_task_shows_its_reason():
    a = aim(days=14, areas={"rag": "new", "agents": "strong"})
    plan = make(a)
    assert not rule_10(plan, a, {}, plenty)
    assert len({t["reason"] for _, t in tasks(plan)}) > 6


def test_rule_11_the_next_two_days_stay():
    a = aim()
    plan = make(a)
    for day in plan["days"][:4]:
        for task in day["tasks"]:
            task["status"] = "done"
    missed = {"grounding": state("grounding", "learning", missesInRow=2, latest=2.2, families={"fix": "miss"})}
    now = NOW + timedelta(days=4)
    after, why = planner.update(plan, missed, now, unseen=plenty)
    assert after["days"][4:7] == plan["days"][4:7]          # today and the next two days
    assert after["days"][7:] != plan["days"][7:] and why    # what comes later may change
    assert after["days"][:4] == plan["days"][:4]


def test_rule_12_company_facts_keep_their_label():
    for company, label in (("anthropic", "reports"), ("google", "estimate")):
        a = aim(company=company)
        plan = make(a)
        assert {r["label"] for r in plan["rounds"]} == {label}
    assert any("candidate reports, not from the company" in m for m in make(aim())["messages"])
    assert {r["label"] for r in make(aim(role="product_manager", company="amazon"))["rounds"]} == {"official"}
    mine = make(aim(rounds=[{"name": "Live debugging", "section": "coding"}]))
    assert [(r["name"], r["label"]) for r in mine["rounds"]] == [("Live debugging", "yours")]


# ── 5,000 made-up plans ──────────────────────────────────────────────────────
def state(concept, name="learning", **more):
    needs = concepts.job_needs("ai_engineer", "senior").get(concept, [])
    return {"state": name, "marks": [], "due": None, "families": {}, "openFamilies": needs, "mistakes": [], "last": None, "questions": 1,
            "hardest": None, "missesInRow": 0, "first": None, "latest": None, "missed": None, "stop": False, **more}


def random_case(rng):
    role, level = rng.choice(JOBS), rng.choice(("junior", "mid", "senior"))
    a = {"role": role, "level": level, "company": rng.choice([None, None, *rules.COMPANIES]),
         "minutesPerDay": rng.choice([15, 20, 25, 30, 30, 40, 45, 60, 60, 60, 75, 90, 120, 180, 240, rng.randint(15, 240)]),
         "interviewOn": None if rng.random() < 0.08 else (NOW.date() + timedelta(days=rng.choice([rng.randint(0, 9), rng.randint(8, 21), rng.randint(20, 45), rng.randint(20, 45), rng.randint(46, 75)]))).isoformat(),
         "daysOff": rng.sample(range(7), rng.choice([0, 0, 1, 1, 2, 3])),
         "areas": {area: rng.choice(("new", "some", "strong")) for area in concepts.areas() if rng.random() < 0.8},
         "special": rng.choice(["", "", "", "more coding", "no SQL"])}
    needs, states = concepts.job_needs(role, level), {}
    for concept, families in needs.items():
        if rng.random() < 0.35:
            good = rng.sample(families, rng.randint(0, len(families)))
            due = NOW.date() + timedelta(days=rng.randint(-20, 20))
            name = "learning" if len(good) < 2 else "job_ready" if len(good) == len(families) else "solid"
            states[concept] = state(concept, name, families={f: "good" for f in good}, openFamilies=[f for f in families if f not in good], due=due,
                                    marks=["due"] if due <= NOW.date() else [], missesInRow=0 if name != "learning" else rng.choice([0, 0, 1, 2, 3]),
                                    last=NOW - timedelta(days=rng.randint(1, 30)), latest=rng.choice([2.5, 3.2, 4.0]))
    seed, most = rng.random(), rng.choice([0, 1, 1, 2, 3])
    known = {}

    def unseen(concept, family, level):
        key = ("story", level) if family == "story" else (concept, family, level)
        if key not in known:
            known[key] = random.Random(f"{seed}{key}").randint(0, most)
        return known[key]

    return a, states, unseen


def test_5000_random_plans_break_no_rule():
    rng, start = random.Random(12), time.process_time()      # its own work, so a busy computer doesn't count
    for case in range(5000):
        a, states, unseen = random_case(rng)
        plan = planner.make(a, states, NOW, unseen=unseen)
        assert not (wrong := broken(plan, a, states, unseen)), (case, a, wrong[:5])
        if not case % 100:
            json.dumps(plan)
            assert plan == planner.make(a, states, NOW, unseen=unseen), "the same input gives the same plan"
    assert time.process_time() - start < 55


# ── three learners through 7, 14, 30 and 60 days ─────────────────────────────
LEARNERS = {"starter": ("new", 0.60), "working": ("some", 0.72), "strong": ("strong", 0.86)}


def live_through(days, minutes, area_level, chance, seed=1, misses=()):
    """Plays the plan day by day. Answers become events, and the real skill map rules make the states."""
    a = aim(days=days, minutes=minutes, areas={area: area_level for area in concepts.areas()})
    rng, events, whys = random.Random(seed), [], []
    states = lambda now: skills.states(events, now, role="ai_engineer", level="senior")  # noqa: E731
    plan = make(a)
    for n in range(days):
        now = NOW + timedelta(days=n)
        before = copy.deepcopy(plan)
        plan, why = planner.update(plan, states(now), now, unseen=plenty)
        whys += [why] if why else []
        if not misses:
            assert plan["days"][n:n + 3] == before["days"][n:n + 3], "rule 11"
        assert [d["date"] for d in plan["days"]] == [d["date"] for d in before["days"]]
        today = next(d for d in plan["days"] if d["date"] == now.date().isoformat())
        assert today["minutes"] <= int(minutes * 0.9)
        if n in misses:
            continue
        for task in today["tasks"]:
            task["status"] = "done"
            if task["kind"] == "lesson":
                events.append({"id": f"{task['id']}", "at": now, "kind": "lesson", "concept": task["concept"]})
            for i, x in enumerate(task["concepts"] if task["kind"] in QUESTIONS and task.get("part", 1) != 2 else []):
                known = sum(e["concept"] == x["concept"] for e in events)
                good = rng.random() < chance + 0.04 * min(known, 5)
                events.append({"id": f"{task['id']}{i}", "at": now, "kind": "answer", "concept": x["concept"], "family": x["family"], "level": x["level"],
                               "score": 4.0 if good else 2.4, "hints": 0, "transfer": True, "question": f"q{len(events)}", "mode": "coach", "missed": []})
    return plan, skills.job_progress(states(NOW + timedelta(days=days)), "ai_engineer", "senior"), whys


@pytest.mark.parametrize("who", LEARNERS)
@pytest.mark.parametrize("days", [7, 14, 30, 60])
def test_three_learners(who, days):
    level, chance = LEARNERS[who]
    plan, end, whys = live_through(days, 60, level, chance)
    kinds = [t["kind"] for _, t in tasks(plan)]
    assert all(t["status"] == "done" for _, t in tasks(plan)) and len(plan["days"]) == days
    assert plan["days"][-1]["kind"] == "light" and "rehearsal" in kinds
    assert ("gaps" in kinds) == (who != "starter")
    if who == "strong":
        assert kinds.count("lesson") <= max(2, days / 6) and any(t["level"] == "hard" for _, t in tasks(plan))
    if who == "starter":
        assert kinds.count("lesson") >= 3
    assert all(why.endswith(".") and "\n" not in why for why in whys)
    least = {7: 0, 14: 1, 30: 8, 60: 14}[days]
    assert end["jobReady"] >= least, end


def test_more_time_and_more_days_help():
    ready = lambda days, minutes: sum(live_through(days, minutes, "some", 0.75, seed)[1]["solid"] for seed in range(3))  # noqa: E731
    assert ready(7, 60) < ready(30, 60) <= ready(60, 60) and ready(30, 30) < ready(30, 60)


# ── bands, jobs and special cases ────────────────────────────────────────────
@pytest.mark.parametrize("role", JOBS)
@pytest.mark.parametrize("level", ["junior", "senior"])
def test_all_jobs_make_plans_the_app_can_open(role, level):
    from buddy.services.buddy.coach import prep

    a = {"role": role, "level": level, "company": None, "interviewOn": aim()["interviewOn"], "minutesPerDay": 60}
    unseen = prep.supply(set())
    plan = make(a, unseen=unseen)
    assert not broken(plan, a, {}, unseen)
    short = {x["concept"] for x in plan["thin"]}
    for m in plan["mustHaves"]:      # honest: a must-have with fewer questions than it needs is named
        if m["concept"] not in {x["concept"] for x in plan["notEnoughTimeFor"]} and m["group"] == "talk":
            empty = [f for f in m["families"] if not (unseen(m["concept"], f, "medium") + unseen(m["concept"], f, "hard"))]
            assert not empty or m["concept"] in short, (m, empty)
    seen = set()
    for _, task in tasks(plan):
        start = task["start"]
        if "path" in start:
            assert start["path"].startswith(("/practice/", "/sql-practice/", "/design-practice", "/practice"))
            continue
        setup = start["setup"]
        assert setup["prepTask"] == task["id"] and setup["durationMinutes"] in rules.DURATIONS
        assert setup["durationMinutes"] <= task["minutes"] + 1 or task["note"], "a longer room is said openly"
        key = json.dumps({k: v for k, v in setup.items() if k not in ("prepTask", "focus")}, sort_keys=True)
        if key not in seen:
            seen.add(key)
            assert not inputs.check(setup)["errors"], (task["title"], inputs.check(setup)["errors"])
            built = builder.build(setup)
            assert {s["section"] for s in setup["sections"]} == {x["section"] for x in built["frozen"]["sections"]}, (task["title"], built["dropped"])


def test_the_api_accepts_every_setup():
    from buddy.api.blueprint import Setup

    for role in JOBS:
        for _, task in tasks(make({"role": role, "level": "mid", "interviewOn": aim()["interviewOn"], "minutesPerDay": 45})):
            if "setup" in task["start"]:
                assert set(task["start"]["setup"]) <= set(Setup.model_fields)
                Setup(**task["start"]["setup"])


def test_what_can_be_reached_depends_on_the_questions_too():
    full, none = make(aim(days=60)), make(aim(days=60), unseen=lambda c, f, level: 0)
    assert full["expected"]["jobReady"] > 15 and full["expected"]["limit"] == "time"
    assert (none["expected"]["jobReady"], none["expected"]["solid"], none["expected"]["limit"]) == (0, 0, "questions")
    assert any("no must-have can be shown" in m for m in none["messages"]) and not none["choices"], "more time would not help"
    assert all(x["why"] == "I have no new question for it yet." for x in none["notEnoughTimeFor"])
    one = make(aim(days=60), unseen=lambda c, f, level: plenty(c, f, level) if c in ("grounding", "tool-calling") else 0)
    assert one["expected"]["jobReady"] == 2


def test_gap_sessions():
    count = lambda days, **more: len(tasks(make(aim(days=days, **more)), "gaps"))  # noqa: E731
    assert [count(d) for d in (2, 3, 7, 8, 30, None)] == [0, 1, 1, 2, 2, 2]
    first = tasks(make(aim(areas={"rag": "new"})), "gaps")
    assert first[0][1]["minutes"] == 30 and len(asked(first[0][1])) == 6
    assert not any(concepts.all_concepts()[c]["area"] == "rag" for _, t in first for c in asked(t)), "a new area starts with a lesson"
    assert count(30, areas={area: "new" for area in concepts.areas()}) == 0


def test_one_or_two_days_left():
    states = {"grounding": state("grounding", missesInRow=1, latest=2.4, families={"fix": "miss"}, mistakes=[{"text": "No source", "question": "q", "at": NOW}])}
    for days in (0, 1, 2):
        plan = make(aim(days=days), states)
        assert len(plan["days"]) == max(1, days)
        assert {t["kind"] for _, t in tasks(plan)} <= {"review", "practice", "story"}
    assert any("grounding" in asked(t) for _, t in tasks(make(aim(days=2), states)))


def test_the_date_must_be_ahead():
    with pytest.raises(ValueError, match="date"):
        make(aim(days=-1))
    with pytest.raises(ValueError):
        make(aim(days=400))


def test_days_off_and_small_days():
    plan = make(aim(daysOff=[6]))
    assert all((d["kind"] == "off") == (date.fromisoformat(d["date"]).weekday() == 6) for d in plan["days"])
    tiny = make(aim(minutes=15))
    assert not tasks(tiny, "checkpoint", "rehearsal") and any("15 minutes" in m for m in tiny["messages"])


def test_no_date_rolls_on():
    plan = make(aim(days=None))
    assert len(plan["days"]) == 14 and not tasks(plan, "rehearsal")
    for day in plan["days"][:7]:
        for task in day["tasks"]:
            task["status"] = "done"
    later, _ = planner.update(plan, {}, NOW + timedelta(days=7), unseen=plenty)
    assert len(later["days"]) == 21 and [d["date"] for d in later["days"]] == sorted({d["date"] for d in later["days"]}) and later["days"][:10] == plan["days"][:10]


def test_a_long_plan_starts_with_basics():
    plan = make(aim(days=70, areas={area: "strong" for area in concepts.areas()}))
    early = [x["level"] for d, t in tasks(plan, "practice", "review") if number(plan, d) <= 21 for x in t["concepts"]]
    late = [x["level"] for d, t in tasks(plan, "practice", "review") if number(plan, d) > 42 for x in t["concepts"]]
    assert set(early) == {"medium"} and "hard" in late
    assert "Round 1" in plan["days"][5]["theme"] and "Round 2" in plan["days"][25]["theme"]


def test_level_of_an_area():
    count = lambda level: sum(t["kind"] == "lesson" for _, t in tasks(make(aim(areas={"rag": level, "agents": "some"}))) if t["concept"] in ("grounding", "splitting-text", "vector-search", "measuring-retrieval"))  # noqa: E731
    assert count("new") == 4 and count("strong") == 0
    weak = {c: state(c, missesInRow=1, latest=2.0, families={"fix": "miss"}) for c in ("grounding", "splitting-text", "vector-search")}
    plan = make(aim(areas={"rag": "strong"}), weak)
    assert any("RAG" in m for m in plan["messages"]), "the proof counts, and Buddy says it kindly"


def test_wishes_job_description_and_two_companies():
    plan = make(aim(role="data_scientist", company=None, special="No SQL, more coding"))
    left = {x["concept"]: x["why"] for x in plan["notEnoughTimeFor"]}
    assert "sql-joins" in left and "asked" in left["sql-joins"]
    text = "We need reranking, reranking and prompt caching. Voice agents with speech recognition."
    musts = {m["concept"] for m in make(aim(jdText=text))["mustHaves"]}
    assert {"reranking", "voice-ai", "grounding"} <= musts and len(musts) <= 20
    both = make(aim(also=[{"role": "ml_engineer", "company": "google", "interviewOn": (NOW.date() + timedelta(days=20)).isoformat()}]))
    assert len(both["days"]) == 20 and len(both["mustHaves"]) == 20 and len(both["rounds"]) > 4
    shared = {m["concept"] for m in both["mustHaves"]}
    assert set(concepts.job_needs("ai_engineer", "senior")) & set(concepts.job_needs("ml_engineer", "senior")) <= shared
    chosen = make(aim(mustHaves=["reranking", "ownership"]))
    assert [m["concept"] for m in chosen["mustHaves"]] == ["reranking", "ownership"]


def test_buddy_says_what_does_not_fit():
    plan = make(aim(days=7))
    assert plan["expected"]["jobReady"] == 0 and any("7 days" in m for m in plan["messages"])
    assert {c["key"] for c in plan["choices"]} == {"more", "later", "less"}
    assert not make(aim(days=60, minutes=120))["choices"]


# ── when life happens ────────────────────────────────────────────────────────
def done_until(plan, n):
    for day in plan["days"][:n]:
        for task in day["tasks"]:
            task["status"] = "done"
    return plan


def test_a_missed_day_moves_one_task_and_doubles_nothing():
    plan = done_until(make(aim()), 3)
    before = copy.deepcopy(plan)
    after, why = planner.update(plan, {}, NOW + timedelta(days=4), unseen=plenty)
    assert plan == before, "the old plan is not touched"
    status = [t["status"] for t in after["days"][3]["tasks"]]
    assert status.count("moved") == 1 and set(status) <= {"moved", "missed"}
    moved = next(t for t in after["days"][3]["tasks"] if t["status"] == "moved")
    assert any(set(asked(t)) & set(asked(moved)) or t["kind"] == moved["kind"] for t in after["days"][4]["tasks"])
    assert after["days"][4]["minutes"] <= 54 and why.count(".") == 1 and "guilt" not in why
    again, nothing = planner.update(after, {}, NOW + timedelta(days=4), unseen=plenty)
    assert nothing == "" and again["days"] == after["days"], "told once"


def test_three_missed_days_ask_a_question():
    plan = done_until(make(aim()), 3)
    after, _ = planner.update(plan, {}, NOW + timedelta(days=6), unseen=plenty)
    assert {c["key"] for c in after["question"]["choices"]} == {"later", "less", "more"}
    more, why = planner.answer(after, "more", {}, NOW + timedelta(days=6), unseen=plenty)
    assert more["aim"]["minutesPerDay"] == 90 and more["question"] is None and why
    less, _ = planner.answer(after, "less", {}, NOW + timedelta(days=6), unseen=plenty)
    assert len(less["notEnoughTimeFor"]) > len(after["notEnoughTimeFor"])
    later, _ = planner.answer(after, "later", {}, NOW + timedelta(days=6), unseen=plenty)
    assert len(later["days"]) == len(after["days"]) + 7


def test_a_missed_checkpoint_does_not_break_rule_5():
    plan = done_until(make(aim()), 6)
    after, _ = planner.update(plan, {}, NOW + timedelta(days=7), unseen=plenty)
    assert after["days"][7]["kind"] == "checkpoint"
    assert not rule_5({**after, "days": [{**d, "tasks": [t for t in d["tasks"] if t["status"] not in ("missed", "moved")]} for d in after["days"]]}, aim(), {}, plenty)


@pytest.mark.parametrize("misses, first", [(2, "practice"), (3, "lesson")])
def test_repeated_misses_go_one_concept_down_then_a_lesson(misses, first):
    plan = done_until(make(aim(days=40)), 10)
    now = NOW + timedelta(days=10)
    states = {"measuring-retrieval": state("measuring-retrieval", missesInRow=misses, latest=2.0, families={"fix": "miss"}, due=now.date(), stop=misses > 2)}
    after, why = planner.update(plan, states, now, unseen=plenty)
    later = [t for d in after["days"][13:] for t in d["tasks"]]
    about = [t for t in later if set(asked(t)) & {"measuring-retrieval", "vector-search"} and t["kind"] in ("practice", "lesson")]
    assert about[0]["kind"] == first
    if misses == 2:
        assert about[0]["concepts"][0] == {**about[0]["concepts"][0], "concept": "vector-search", "family": "explain"}
        assert about[1]["kind"] == "lesson" and about[1]["concept"] == "measuring-retrieval"
    assert "Measuring retrieval" in why


def test_a_faster_learner_gets_fewer_tasks_on_what_is_shown():
    plan = done_until(make(aim()), 5)
    now = NOW + timedelta(days=5)
    ready = {c: state(c, "job_ready", families={f: "good" for f in fs}, openFamilies=[], due=now.date() + timedelta(days=20), latest=4.2, last=now)
             for c, fs in list(concepts.job_needs("ai_engineer", "senior").items())[:10]}
    count = lambda p: sum(c in ready for d in p["days"][8:] for t in d["tasks"] for c in asked(t) if t["kind"] in ("practice", "lesson"))  # noqa: E731
    after, why = planner.update(plan, ready, now, unseen=plenty)
    assert count(after) < count(plan) and why


def test_moved_date_and_changed_aim():
    plan = done_until(make(aim()), 5)
    now = NOW + timedelta(days=5)
    longer, why = planner.update(plan, {}, now, unseen=plenty, aim=aim(days=40))
    assert len(longer["days"]) == 40 and longer["days"][:5] == plan["days"][:5] and "2 February" in why
    other, why = planner.update(plan, {"model-measures": state("model-measures", "solid")}, now, unseen=plenty, aim=aim(role="ml_engineer", company=None))
    assert "model-measures" in {m["concept"] for m in other["mustHaves"]} and "ML engineer" in why
    assert other["days"][:5] == plan["days"][:5], "what was done stays"


def test_swap_offers_two_others():
    plan = make(aim())
    day = next(d for d in plan["days"][3:] if any(t["kind"] in ("practice", "lesson", "coding") for t in d["tasks"]))
    now = datetime.fromisoformat(day["date"] + "T08:00:00")
    task = next(t for t in day["tasks"] if t["kind"] in ("practice", "lesson", "coding"))
    options = planner.swap_options(plan, task["id"], now)
    assert len(options) == 2 and task["id"] not in {o["id"] for o in options}
    after, why = planner.swap(plan, task["id"], options[0]["id"], now)
    today = next(d for d in after["days"] if d["date"] == day["date"])
    assert options[0]["id"] in {t["id"] for t in today["tasks"]} and task["id"] not in {t["id"] for t in today["tasks"]}
    assert not [x for rule in (rule_1, rule_3, rule_4, rule_9, rule_10) for x in rule(after, aim(), {}, plenty)] and why


def test_quick_is_two_reviews():
    plan = done_until(make(aim()), 9)
    now = NOW + timedelta(days=9)
    states = {c: state(c, due=now.date() - timedelta(days=1), marks=["due"], families={"build": "good"}, latest=4.0) for c in ("grounding", "tool-calling", "guardrails")}
    after, why = planner.quick(plan, states, now, unseen=plenty)
    today = after["days"][9]
    assert [(t["kind"], t["minutes"], len(t["concepts"])) for t in today["tasks"]] == [("review", 10, 2)] and today["quick"] and why
    assert after["days"][10] != plan["days"][10]


def test_your_real_times_count_after_a_week():
    slow = planner.make(aim(), {}, NOW, unseen=plenty, pace={"lesson": 1.6, "coding": 1.3})
    assert {t["minutes"] for _, t in tasks(slow, "coding") if not t.get("part")} == {40}
    assert not rule_1(slow, aim(), {}, plenty)
