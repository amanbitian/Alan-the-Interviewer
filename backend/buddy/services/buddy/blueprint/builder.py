"""Builds the blueprint: what to ask, how long, how hard and how it is scored.

Everything is decided here by code and by `seed`, so the same input always gives
the same interview. Coding, design, case and behaviour questions come from the
question banks. For projects and skills only the source is fixed (a resume line,
a job description line or a topic). The model writes the words, and
`fill_from_bank` gives a usable question when it cannot.
"""
from __future__ import annotations

import copy
import logging
import random
import re
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any, Optional

from buddy.services.buddy.blueprint import checks, inputs, packs, rules

logger = logging.getLogger(__name__)

Stage = dict[str, Any]
Setup = dict[str, Any]
Item = dict[str, Any]  # one thing to ask about: {"kind", "skill", "mustHave", "source"}, later also "angle"

# One question never gets more time than this. What is left over is not used, and the notes say so.
MAX_MINUTES = {"coding": 45, "design": 60, "case_study": 40, "projects": 10, "skills": 10, "behaviour": 10}
_DESIGN_MINUTES = 35  # two design questions need at least this long each
_MAX_LINE_WORDS = 26  # of a resume line read out loud

# How extra time is shared when every section has its minimum.
_EXTRA_WEIGHT = {"coding": 40, "design": 30, "case_study": 25, "behaviour": 12}
_TALK_WEIGHT = 40  # projects and skills together, split by the shares of the four cases

# ── questions written in code ────────────────────────────────────────────────
# angle → (easy, medium, hard question, point of proof, follow-up that gives nothing away).
_Angle = tuple[str, str, str, str, str]
SKILL_ANGLES: dict[str, _Angle] = {
    "use": (
        "How have you used it in your own work or study?",
        "Walk me through a real problem you solved with it.",
        "Walk me through the hardest problem you solved with it and the limits you had to work within.",
        "Describes one real use in clear steps", "What did you do first?"),
    "problem": (
        "Tell me about a small problem you had with it and how you fixed it.",
        "Tell me about a time it went wrong and how you found the cause.",
        "Describe a failure with more than one cause and how you worked through it.",
        "Finds the cause of a problem, not only the fix", "How did you know that was the cause?"),
    "choice": (
        "When is it a good choice?",
        "When would you choose something else instead?",
        "How would you argue against it when the rest of the team wants it?",
        "Says when it fits and when it does not", "What would make you change your mind?"),
    "check": (
        "How do you check that your work with it is correct?",
        "How do you prove the result is right before other people depend on it?",
        "How would you find out that the result was wrong when nobody has complained yet?",
        "Checks the result in a way that would catch a mistake", "What would that check miss?"),
    "start": (
        "What are the first steps when you start something new with it?",
        "How do you decide on your approach before you start?",
        "How would you begin when the goal is unclear and nobody can explain it?",
        "Starts from the goal and the facts, not from a habit", "What would you want to know first?"),
    "result": (
        "What is one result here that you are proud of?",
        "How do you measure whether the work went well?",
        "How do you show the value of this work when it is hard to measure?",
        "Links the work to a result someone cared about", "Who noticed the difference?"),
    "explain": (
        "How would you explain it to a new teammate?",
        "What do people most often get wrong about it?",
        "Which part of it is hardest to get right when the work is urgent?",
        "Explains the main idea correctly in plain words", "Can you give me a small example?"),
    "improve": (
        "What would you like to do better with it?",
        "How would you make this kind of work faster or simpler?",
        "What would you change first if the amount of work grew ten times?",
        "Names a clear improvement and what it changes", "What would that cost you?"),
    "people": (
        "How have you worked on this together with other people?",
        "How do you settle a disagreement about the right way to do it?",
        "How would you bring a whole team up to a good standard in it quickly?",
        "Works with others and keeps the work moving", "What did the other person think?"),
    "time": (
        "How do you plan this kind of work?",
        "How do you plan it when time is short?",
        "What would you leave out first if you had only half the time?",
        "Puts the most important part first, with a reason", "Why that part first?"),
}
PROJECT_ANGLES: dict[str, _Angle] = {
    "own_part": (
        "What did you do yourself there?",
        "Which part was yours, from the first idea to the end result?",
        "Which decisions in that work were yours alone?",
        "Names their own part clearly", "Which part did you do yourself?"),
    "why": (
        "Why was this work needed?",
        "Why did you do it this way and not another way?",
        "What was the strongest argument against the way you chose?",
        "Gives a reason and another option", "What else did you consider?"),
    "hard": (
        "What was the hardest part for you?",
        "Tell me about something that went wrong along the way and how you handled it.",
        "What broke in real use, or came closest to breaking?",
        "Describes a real difficulty and what they did about it", "What did you try first?"),
    "result": (
        "How did you know that it worked?",
        "How did you measure the result?",
        "How would you prove that the result came from your work and not from something else?",
        "Gives a result and how it was checked", "What did it look like before?"),
    "steps": (
        "Walk me through the main steps in order.",
        "Walk me through how the main parts worked together.",
        "Walk me through the part with the most risk, step by step.",
        "Explains how it worked in enough detail to follow", "Can you go one level deeper on one of those parts?"),
    "change": (
        "What would you add to it next?",
        "What would you change if you did it again?",
        "What would have to change if ten times more people used it?",
        "Says what they would change and why", "What would you do differently today?"),
    "people": (
        "Who used the result of this work?",
        "Did anybody see this work differently than you?",
        "Whose support did you need most for this work?",
        "Shows how they worked with others", "How did the others react?"),
    "learn": (
        "What did you learn from it?",
        "What did this work teach you that you still use now?",
        "Which mistake in this work would you warn another team about?",
        "Takes a lesson from it and uses it later", "Where have you used that since?"),
}
CLAIM_ANGLE: _Angle = (
    "How was that number measured?",
    "What did you measure before and after to get that number?",
    "What else could explain that number besides your work?",
    "Explains how the number was measured", "Where did that number come from?")
# The other points of proof: a basic one, then a "why", then a limit or failure for hard questions.
_COMMON_POINTS = {
    "skills": (
        ("use", "Gives an example from their own work or study", "Where have you done this yourself?"),
        ("choice", "Gives a reason for their choice", "Why did you do it that way?"),
        ("improve", "Names a limit, a failure or what changes at a larger size", "Where would this stop working well?"),
        ("check", "Says how they know it worked", "How did you know it worked?")),
    "projects": (
        ("own_part", "Names their own part clearly", "Which part did you do yourself?"),
        ("why", "Gives a reason and another option", "What else did you consider?"),
        ("change", "Says what broke or what they would change", "What would you do differently today?"),
        ("result", "Gives a result and how it was checked", "How did you check the result?")),
}


def _angles(section: str, kind: str, skill: str = "") -> dict[str, _Angle]:
    if section == "skills":
        # "When would you choose something else?" makes sense for a tool, not for onboarding or conflicts.
        return {k: v for k, v in SKILL_ANGLES.items() if k != "choice" or not skill or inputs.is_tool(skill)}
    return {"claim": CLAIM_ANGLE, **PROJECT_ANGLES} if kind == "claim" else PROJECT_ANGLES


def _points(section: str, kind: str, angle: str, difficulty: str) -> list[dict[str, str]]:
    *_, point, probe = _angles(section, kind)[angle]
    same = {"claim": "result", "hard": "change", "problem": "improve"}.get(angle, angle)
    others = [{"point": p, "probe": q} for key, p, q in _COMMON_POINTS[section] if key != same]
    return [{"point": point, "probe": probe}, *others][: rules.POINTS[difficulty]]


def _spoken(line: str) -> str:
    """A resume or job line that can be read out: no symbols, no question mark, not too long."""
    short = re.sub(r"\s*\([^)]*(?:\)|$)", " ", line)    # what stands in brackets is for the eye
    text = re.sub(r"\s*%", " percent", (short if len(short.split()) >= 3 else line).replace("&", " and ").replace("?", ""))
    text = re.sub(r"[*_|<>\[\]{}\"“”]", " ", text)
    found = text.split()
    if len(found) > _MAX_LINE_WORDS:
        text = " ".join(found[:_MAX_LINE_WORDS])
        # End at a comma when there is one near the end, so the line does not stop in the middle of a thought.
        if text.rfind(",") > len(text) * 0.6:
            text = text[: text.rfind(",")]
    return re.sub(r"\s+", " ", text).strip(" .,;:!-")


# ── what to ask about ────────────────────────────────────────────────────────


def _role_skills(s: Setup) -> list[str]:
    """Usual skills of the job. Those with a written question at this difficulty come first."""
    try:
        from buddy.services.buddy.blueprint import talk_bank

        difficulty = next((x["difficulty"] for x in s["sections"] if x["section"] == "skills"), s["difficulty"])
        banked = talk_bank.topics(s["role"], s["level"], difficulty)
    except ImportError:
        banked = []
    return list(dict.fromkeys([*banked, *rules.ROLE_SKILLS[s["role"]]]))


def _material(s: Setup, match: Optional[dict[str, Any]]) -> dict[str, list[Item]]:
    """kind → things to ask about, best first. The kinds are the shares of the four cases (rules.SHARES)."""
    resume, jd, match = s["resumeText"], s["jdText"], match or {}
    found: dict[str, list[Item]] = {k: [] for kinds in rules.SECTION_KINDS.values() for k in kinds}

    def add(kind: str, skill: str, source: str, ref: str, must: bool = False) -> None:
        skill, ref = skill.strip(), ref.strip()
        if not skill or not ref or inputs.is_instruction(ref) or inputs.is_instruction(skill):
            return
        if not any(x["skill"].lower() == skill.lower() and x["source"]["ref"] == ref for x in found[kind]):
            found[kind].append({"kind": kind, "skill": skill, "mustHave": must, "source": {"type": source, "ref": ref}})

    def line_skill(line: str) -> str:
        words = _spoken(line).rstrip(".").split()
        # "Page load went" is no name. The start of the sentence shows at least which one is meant.
        return (inputs.skills_in(line) or [" ".join(words[:7]) + ("…" if len(words) > 7 else "")])[0]

    if resume:
        wanted = {name for line in inputs.requirement_lines(jd) for name in inputs.skills_in(line)}
        told, named = match.get("claims") or [], [p.get("line") or "" for p in match.get("projects") or []]
        # "How was that number measured?" needs a number. A result without one is still good work to ask about.
        results = [x for x in told if inputs.has_result(x) and inputs.is_work(x)]
        work = [x for x in [*named, *(x for x in told if x not in results)] if inputs.is_work(x)]
        work += [x for x in inputs.usable_lines(resume) if x not in work]
        for kind, lines in (("claim", [*results, *inputs.claims(resume)]), ("project", work or named)):
            # Lines about a skill the job needs come first. The order of the resume (latest job first) decides the rest.
            for line in sorted(dict.fromkeys(lines), key=lambda x: not wanted & set(inputs.skills_in(x))):
                add(kind, line_skill(line), "resume", line)
        listed_skills = [*(match.get("skills") or []), *inputs.resume_skills(resume)]
        for x in [y for y in listed_skills if not inputs.is_soft(y["skill"])] or listed_skills:
            if not any(y["skill"].lower() == x["skill"].lower() for y in found["skill"]):
                add("skill", x["skill"], "resume", x.get("line") or x["skill"])
    if jd:
        listed, jd_lines = inputs.requirements(jd), inputs.requirement_lines(jd)
        on_resume = {x["skill"].lower(): x["line"] for x in inputs.resume_skills(resume)} if resume else {}
        needs = match.get("requirements") or [
            {"requirement": r["requirement"], "mustHave": r["kind"] == "must", "line": r["line"], "duty": r["kind"] == "duty",
             "quote": on_resume.get(r["requirement"].lower(), "")} for r in listed]
        for r in needs:
            name, must = r["requirement"], bool(r.get("mustHave"))
            line = r.get("line") or next((x for x in jd_lines if name.lower() in x.lower()), name)
            if resume:
                quote = "" if r.get("relation") == "none" else r.get("quote") or ""
                add("both" if quote else "missing", name, "resume" if quote else "jd", quote or line, must)
            elif not r.get("duty"):
                add("must", name, "jd", line, must)
        if not resume:
            for r in listed:
                if r["kind"] == "duty":
                    add("duty", r["requirement"], "jd", r["line"])
        if len(jd_lines) < 3:
            # A one-line job description: what it says first, then the usual topics for the job.
            have = {x["skill"].lower() for x in found["must"] + found["both"] + found["missing"]}
            for name in _role_skills(s):
                if name.lower() not in have:
                    add("missing" if resume else "must", name, "topic", name)
    if not any(found[k] for k in rules.SHARES[s["inputCase"]] if k in rules.SECTION_KINDS["skills"]):
        for name in inputs.topics_of(s["topic"]) or _role_skills(s):
            add("topic", name, "topic", name)
    return found


def _shuffled(items: list[Item], rng: random.Random, exclude: Iterable[str]) -> list[Item]:
    """Things not asked before first, and close to their own order, so a second interview is not the same one."""
    seen = set(exclude)
    keyed = [((x["source"]["ref"] in seen or x["skill"] in seen, i + rng.random() * 4), x) for i, x in enumerate(items)]
    return [x for _, x in sorted(keyed, key=lambda pair: pair[0])]


def _by_share(pools: list[tuple[float, list[Item]]], count: int) -> list[Item]:
    """Take `count` things from the pools by share. When one runs out, the others give more."""
    pools = [(share, items) for share, items in pools if items]
    taken = [0] * len(pools)
    while (left := count - sum(taken)) > 0:
        still = [i for i, (_, items) in enumerate(pools) if taken[i] < len(items)]
        if not still:
            break
        for i, more in zip(still, rules.split(left, [pools[i][0] for i in still])):
            taken[i] = min(len(pools[i][1]), taken[i] + more)
    return [x for n, (_, items) in zip(taken, pools) for x in items[:n]]


def _choose(section: str, s: Setup, material: dict[str, list[Item]], count: int, extra: int, most_skills: int,
            rng: random.Random, exclude: Iterable[str]) -> tuple[list[Item], list[Item]]:
    """The things to ask about in one section: (main questions, reserve questions)."""
    shares = {k: v for k, v in rules.SHARES[s["inputCase"]].items() if k in rules.SECTION_KINDS[section]}
    pools = {k: _shuffled(items, rng, exclude) for k, items in material.items()}
    if section == "projects":
        # Projects and claims share this section. In resume + JD only claims have a share of their own, and the
        # project lines fill up what the claims leave.
        share = shares["claim"] / sum(shares.values()) if "project" in shares else 0.6
        claims = pools["claim"][: round(count * share)]
        lines = [x for x in pools["project"] if x["source"]["ref"] not in {c["source"]["ref"] for c in claims}]
        # Project talk first: a claim is easier to ask about once the work is known.
        main = lines[: count - len(claims)] + claims
        rest = [x for x in lines if x not in main]
        main = (main + (rest + lines + claims) * count)[:count]
        return _with_angles(section, main, extra, [*rest, *lines, *claims], rng)
    if not any(pools[k] for k in shares):
        shares = {"topic": 100}
    duties = _by_share([(1, pools["duty"])], round(count * shares["duty"] / 100) if pools["must"] else count) if "duty" in shares else []
    left = count - len(duties)
    limit = min(left, most_skills)
    named = [(shares[k], pools[k]) for k in shares if k != "duty"]
    # Must-have skills first. Other skills only fill what is left.
    skills = _by_share([(w, [x for x in items if x["mustHave"]]) for w, items in named], limit)
    skills += _by_share([(w, [x for x in items if not x["mustHave"]]) for w, items in named], limit - len(skills))
    skills.sort(key=lambda x: not x["mustHave"])
    main = (skills * count)[:left]  # a second question goes to a must-have skill first
    main.sort(key=lambda x: not x["mustHave"])
    if focus := _focus(s, count):
        # A Pre Buddy task asks its own questions only: a task of 10 minutes stays one of 10 minutes.
        main, duties = focus if s.get("prepTask") else _with_focus(focus, main + duties, count), []
    chosen = skills + duties
    others = sorted((x for _, items in named for x in items if x not in chosen), key=lambda x: not x["mustHave"])
    others += [x for x in pools["duty"] if x not in chosen] if duties else []
    return _with_angles(section, main + duties, extra, others + chosen, rng)


def _focus(s: Setup, count: int) -> list[Item]:
    """What the skill map or the Pre Buddy plan wants asked. A job description keeps half of the questions."""
    from buddy.services.buddy.coach import concepts

    needs = concepts.job_needs(s["role"], s["level"])
    wanted = [x for x in s["focus"] if x.get("concept") in concepts.all_concepts()]
    return [{"kind": "focus", "skill": concepts.label(x["concept"]), "mustHave": False, "source": {"type": "topic", "ref": concepts.label(x["concept"])},
             "concept": x["concept"], "family": x.get("family") or next(iter(needs.get(x["concept"], ())), ""), "reason": x.get("reason") or ""}
            for x in wanted[: max(1, count // 2) if s["jdText"] else count]]


def _with_focus(focus: list[Item], others: list[Item], count: int) -> list[Item]:
    from buddy.services.buddy.coach import concepts

    there = {x["concept"] for x in focus}
    return (focus + [x for x in others if concepts.find(x["skill"]) not in there])[:count]


def _with_angles(section: str, main: list[Item], extra: int, spare: list[Item], rng: random.Random) -> tuple[list[Item], list[Item]]:
    """Give each question its own angle, so two questions on one skill or line ask different things."""
    names = list(_angles(section, ""))
    first, rest = names[:4], names[4:]  # the first four say most about the person
    rng.shuffle(first)
    rng.shuffle(rest)
    order, used = first + rest, set()
    times: Counter[str] = Counter()

    def give(x: Item) -> Optional[Item]:
        key = x["skill"].lower() if section == "skills" else x["source"]["ref"]
        fitting = _angles(section, x["kind"], x["skill"])
        options = [a for a in ["claim", *order] if a in fitting and (key, a) not in used]
        if not options:
            return None
        # The number itself first, then the angle this interview has used least, so the wording keeps changing.
        angle = "claim" if "claim" in options else min(options, key=lambda a: (times[a], order.index(a)))
        used.add((key, angle))
        times[angle] += 1
        return {**x, "angle": angle}

    asked = [y for x in main if (y := give(x))]
    reserve: list[Item] = []
    for x in spare * max(1, extra):
        if len(reserve) >= extra:
            break
        if y := give(x):
            reserve.append(y)
    return asked, reserve


# ── stages ───────────────────────────────────────────────────────────────────


def _complete(stage: Stage, section: str, difficulty: str) -> Stage:
    """A stage with every key of the contract."""
    base = {
        "id": "", "group": "", "part": "", "section": section, "difficulty": difficulty, "minutes": 0, "skill": "", "mustHave": False,
        "question": None, "points": [], "examples": rules.examples(section), "facts": [], "notes": "",
        "maxFollowups": rules.MAX_FOLLOWUPS[difficulty], "source": {"type": "bank", "ref": ""}, "payload": {},
    }
    base.update(copy.deepcopy(stage))
    return base


def _worded_by_model(item: Item, section: str, difficulty: str) -> Stage:
    angle, kind = item["angle"], item["kind"]
    aim = _angles(section, kind)[angle][rules.DIFFICULTIES.index(difficulty)]
    return _complete({
        "skill": item["skill"], "mustHave": item["mustHave"], "points": _points(section, kind, angle, difficulty),
        "notes": f"What to find out: {aim}", "source": dict(item["source"]),
        "payload": {"angle": angle, "kind": kind, **{key: item[key] for key in ("concept", "family", "reason") if item.get(key)}},
    }, section, difficulty)


def _fresh(pick: Callable[[frozenset[str]], Any], used: set[str], exclude: frozenset[str], notes: list[str], label: str) -> Any:
    """A question this person has not had. When there is none left, an old one, and the notes say so."""
    result = pick(exclude | used)
    if not result and exclude:
        result = pick(frozenset(used))
        if result:
            notes.append(f"{label}: you have had every question that fits, so one is repeated.")
    return result


def _closest(draw: Callable[[], Optional[list[Stage]]], s: Setup) -> list[Stage]:
    """The question nearest to the resume or job description, out of three."""
    about = checks.rare_words(f"{s['jdText'][:4000]} {s['resumeText'][:4000]}")
    options = [x for x in (draw() for _ in range(3 if about else 1)) if x]
    return max(options, key=lambda stages: len(about & checks.rare_words(" ".join(str(x.get("question") or "") for x in stages))),
               default=[])


def _coding(s: Setup, section: dict[str, Any], minutes: int, rng: random.Random, exclude: frozenset[str], notes: list[str]) -> list[list[Stage]]:
    from buddy.services.buddy.blueprint import coding_bank

    want, difficulty = inputs.coding_request(s), section["difficulty"]
    groups: list[list[Stage]] = []
    used: set[str] = set()
    for each in rules.split(minutes, [1] * inputs.coding_problems(minutes, difficulty)):
        def pick(skip: frozenset[str], source: str = want["source"], company: Optional[str] = want["company"]) -> Optional[Stage]:
            return coding_bank.pick(rng, difficulty, topics=want["topics"], source=source, company=company, role=s["role"],
                                    exclude=skip, minutes=each)

        stage = _fresh(pick, used, exclude, notes, "Coding")
        # Only the company list may be replaced, and the notes say so. Topics and Blind lists were chosen by the person.
        if not stage and want["source"] == "company" and not s["codingTopics"]:
            stage = _fresh(lambda skip: pick(skip, "random", None), used, exclude, notes, "Coding")
            if stage:
                notes.append(f"{rules.COMPANIES[want['company']]}'s list has no {difficulty} question that fits, so Buddy picked another one.")
        if not stage:
            break
        used.add(stage["source"]["ref"])
        groups.append([stage])
    return groups


def _design(s: Setup, section: dict[str, Any], minutes: int, rng: random.Random, exclude: frozenset[str], notes: list[str]) -> list[list[Stage]]:
    from buddy.services.buddy.blueprint import design_bank

    topics = {t["id"] for t in design_bank.topics()}
    kinds = sorted(inputs.section_kinds(s, "design"))
    usual = next((rules.KIND_DESIGN_TOPIC[k] for k in kinds if k in rules.KIND_DESIGN_TOPIC), rules.ROLE_DESIGN_TOPIC.get(s["role"]))
    topic = section["choice"] or (usual if usual in topics else None)
    groups: list[list[Stage]] = []
    used: set[str] = set()
    for _ in range(2 if minutes >= 2 * _DESIGN_MINUTES else 1):
        def pick(skip: frozenset[str], wanted: Optional[str] = topic) -> list[Stage]:
            return _closest(lambda: design_bank.pick_design(rng, section["difficulty"], topic=wanted, company=s["company"],
                                                                exclude=skip, role=s["role"]), s)

        stages = pick(exclude | used)
        if not stages and not section["choice"]:
            stages = pick(exclude | used, None)
        stages = stages or _fresh(pick, used, exclude, notes, "System design")
        if not stages:
            break
        used |= {x["source"]["ref"] for x in stages}
        groups.append(stages)
    return groups


def _case(s: Setup, section: dict[str, Any], minutes: int, rng: random.Random, exclude: frozenset[str], notes: list[str]) -> list[list[Stage]]:
    from buddy.services.buddy.blueprint import talk_bank

    if section["choice"]:
        types = [section["choice"]]
    else:
        kinds = sorted(inputs.section_kinds(s, "case_study"))
        types = [rules.KIND_CASE_TYPES[k] for k in kinds if k in rules.KIND_CASE_TYPES] or list(rules.ROLE_CASE_TYPES[s["role"]])
        rng.shuffle(types)
    groups: list[list[Stage]] = []
    used: set[str] = set()
    for i in range(max(1, min(3, minutes // rules.MIN_MINUTES["case_study"]))):
        order = types[i % len(types):] + types[: i % len(types)]

        def pick(skip: frozenset[str]) -> list[Stage]:
            for case_type in order:
                if stages := _closest(lambda: talk_bank.pick_case(rng, case_type, section["difficulty"], exclude=skip), s):
                    return stages
            return []

        stages = _fresh(pick, used, exclude, notes, "Case study")
        if not stages:
            break
        used |= {x["source"]["ref"] for x in stages}
        groups.append(stages)
    return groups


def _behaviour(s: Setup, section: dict[str, Any], count: int, rng: random.Random, exclude: frozenset[str], notes: list[str]) -> list[Stage]:
    from buddy.services.buddy.blueprint import talk_bank

    pack = packs.pack_for(s["company"], s["role"]) if s["company"] else None
    values = list(pack["values"]) if pack else []
    rng.shuffle(values)
    stages: list[Stage] = []
    used: set[str] = set()
    for i in range(count):
        def pick(skip: frozenset[str]) -> Optional[Stage]:
            # Each question belongs to one value of the company. A value with no question left passes to the next one.
            for value in values[i % len(values):] + values[: i % len(values)] if values else []:
                if stage := talk_bank.pick_behaviour(rng, section["difficulty"], value=value, exclude=skip):
                    return {**stage, "skill": value}
            return talk_bank.pick_behaviour(rng, section["difficulty"], exclude=skip)

        stage = _fresh(pick, used, exclude, notes, "Behaviour")
        if not stage:
            break
        used.add(stage["source"]["ref"])
        stages.append(stage)
    return stages


# ── blueprint ────────────────────────────────────────────────────────────────


def suggest_sections(setup: Setup) -> list[dict[str, Any]]:
    """The sections that fit when the person changes nothing: from the company pack, the group or the job."""
    return inputs.plan_sections({**inputs.normalise(setup), "sections": []})[0]


def text_free(setup: Setup) -> Setup:
    """The setup without the resume and job description, which are kept in one place only."""
    return {k: copy.deepcopy(v) for k, v in setup.items() if k not in ("resumeText", "jdText")}


def title_of(setup: Setup) -> str:
    """The title of the interview, also before the plan exists: "Software developer at Amazon"."""
    s = inputs.normalise(setup)
    if s["designId"] and s["topic"]:
        return s["topic"]
    named = inputs.jd_titles(s["jdText"])
    name = (s["roleTitle"] or (rules.ROLES[s["role"]] if s["role"] != "other" else "") or s["topic"]
            or (named[0] if named else "Practice interview"))
    name = name[:1].upper() + name[1:]
    company = rules.COMPANIES[s["company"]] if s["company"] else str(s["companyName"]).strip()[:80]
    if company:
        return f"{name} at {company}"
    group = s["companyGroup"]
    return f"{name}, {rules.GROUPS[group]} style" if group not in ("", "general") else name


def _minutes(s: Setup, sections: list[dict[str, Any]]) -> list[int]:
    """Every section gets its minimum, then the free time is shared out."""
    shares = rules.SHARES[s["inputCase"]]
    weights = {name: sum(v for k, v in shares.items() if k in kinds) for name, kinds in rules.SECTION_KINDS.items()}
    names = [x["section"] for x in sections]
    least = [rules.MIN_MINUTES[n] for n in names]
    free = s["durationMinutes"] - rules.reserved_minutes(s["durationMinutes"]) - sum(least)
    extra = rules.split(max(0, free), [_EXTRA_WEIGHT.get(n) or _TALK_WEIGHT * weights[n] / 100 for n in names])
    return [a + b for a, b in zip(least, extra)]


def build(setup: Setup, *, match: Optional[dict[str, Any]] = None, seed: int = 0, exclude: Iterable[str] = frozenset()) -> dict[str, Any]:
    """The frozen plan of one interview. `exclude` = bank ids, lines and topics this person had recently."""
    s, skip = inputs.normalise(setup), frozenset(exclude)
    unavailable: dict[str, str] = {}
    while True:
        sections, dropped = inputs.plan_sections(s, unavailable)
        if not sections:
            # Nothing the person chose can run (`check` stops this earlier). Skills need no bank and no resume.
            sections = [{"section": "skills", "difficulty": s["difficulty"], "choice": None}]
            dropped = [d for d in dropped if d["section"] != "skills"]
        blueprint, empty = _assemble(setup, s, sections, dropped, match, random.Random(f"blueprint:{seed}"), skip)
        if not empty or set(empty) <= set(unavailable):     # the same section again: planning once more would never end
            return blueprint
        # A section without a question gives its time to the others, so plan again without it.
        unavailable.update(empty)


def _assemble(setup: Setup, s: Setup, sections: list[dict[str, Any]], dropped: list[dict[str, str]], match: Optional[dict[str, Any]],
              rng: random.Random, exclude: frozenset[str]) -> tuple[dict[str, Any], dict[str, str]]:
    """(blueprint, sections that have no question and why)."""
    from buddy.services.buddy.blueprint import design_bank

    notes: list[str] = []
    planned = list(zip(sections, _minutes(s, sections)))
    talk = {x["section"]: m for x, m in planned if x["section"] in rules.TALK_SECTIONS}
    counts = rules.ask_counts(sum(talk.values()), s["difficulty"])
    main = dict(zip(talk, [max(1, n) for n in rules.split(counts["main"], list(talk.values()))]))
    spare = dict(zip(talk, rules.split(counts["reserve"], list(talk.values()))))
    material = _material(s, match)
    empty: dict[str, str] = {}
    stages: list[Stage] = []
    reserve: list[Stage] = []
    frozen_sections = []
    for section, minutes in planned:
        name, difficulty, label = section["section"], section["difficulty"], rules.SECTIONS[section["section"]]
        extra: list[Stage] = []
        if s["designId"] and (chosen := design_bank.by_id(s["designId"])) and chosen[0]["section"] == name:
            groups = [chosen]       # picked on its own page, so it may come again
        elif name in rules.BANK_SECTIONS:
            groups = {"coding": _coding, "design": _design, "case_study": _case}[name](s, section, minutes, rng, exclude, notes)
        else:
            if name == "behaviour":
                found = _behaviour(s, section, main[name] + spare[name], rng, exclude, notes)
                asked, extra = found[: main[name]], found[main[name]:]
            else:
                items, more = _choose(name, s, material, main[name], spare[name], counts["skills"], rng, exclude)
                asked, extra = ([_worded_by_model(x, name, difficulty) for x in part] for part in (items, more))
            groups = [[x] for x in asked]
        if not groups:
            empty[name] = f"{label} has no {difficulty} question that fits your choices."
            continue
        most = max(rules.MIN_MINUTES[name], MAX_MINUTES[name] * len(groups))
        if s["designId"]:
            pass        # one question was picked, so it gets all the time
        elif minutes > most:
            minutes = most
            count = f"{len(groups)} different questions fit" if len(groups) > 1 else "one question fits"
            notes.append(f"{label} may finish early, because only {count}.")
        elif name in rules.TALK_SECTIONS and len(groups) < main[name]:
            notes.append(f"{label} has only {len(groups)} different questions that fit, so each one gets more time.")
        for i, (group, time) in enumerate(zip(groups, rules.split(minutes, [1] * len(groups))), 1):
            parts = [_complete(x, name, difficulty) for x in group]
            # One minute for every part, then by the length the bank gives them.
            for part, more_time in zip(parts, rules.split(time - len(parts), [max(1, x["minutes"]) for x in parts])):
                part.update(group=f"{name}-{i}", minutes=1 + more_time)
            stages += parts
        for i, x in enumerate(extra, 1):
            reserve.append({**_complete(x, name, difficulty), "group": f"{name}-extra-{i}", "minutes": max(3, minutes // len(groups))})
        frozen_sections.append({"section": name, "difficulty": difficulty, "minutes": minutes})
    if s["interviewMode"] == "coach":
        reserve += _other_levels(s, frozen_sections, stages, reserve, rng, exclude)
    for prefix, group in (("s", stages), ("r", reserve)):
        for i, x in enumerate(group, 1):
            x["id"] = f"{prefix}{i}"

    musts = list(dict.fromkeys(x["skill"] for kind in ("both", "missing", "must") for x in material[kind] if x["mustHave"]))
    asked_musts = {x["skill"] for x in stages if x["mustHave"]}
    covered, left_out = [m for m in musts if m in asked_musts], [m for m in musts if m not in asked_musts]
    if left_out:
        more = f" and {len(left_out) - 5} more" if len(left_out) > 5 else ""
        advice = "Choose a longer interview" if any(x["section"] == "skills" for x in stages) else "Switch on Skills"
        notes.append(f"Not covered this time: {', '.join(left_out[:5])}{more}. {advice} to include them.")
    pack = packs.pack_for(s["company"], s["role"]) if s["company"] else None
    if pack and pack["aiRule"]:
        notes.append(f"{pack['name']}'s rule for AI tools: {pack['aiRule'].rstrip('.')}.")
    if pack and pack["basis"]["key"] == "estimate":
        notes.append(f"The rounds for this job at {pack['name']} are Buddy's estimate.")
    kept = ("inputCase", "mode", "role", "level", "company", "companyGroup", "durationMinutes", "questionSource", "codingTopics",
            "difficulty", "sections", "interviewMode", "interviewerStyle", "noMemory")
    return {
        "blueprint": rules.BLUEPRINT_VERSION,
        "title": title_of(setup),
        "setup": {**text_free(setup), **{k: copy.deepcopy(s[k]) for k in kept}},
        "frozen": {
            "rubricVersion": rules.RUBRIC_VERSION,
            "packVersion": packs.load()["version"],
            "sections": frozen_sections,
            "rubric": {x["section"]: [dict(item) for item in rules.RUBRIC[x["section"]]] for x in frozen_sections},
            "partWeights": dict(rules.COMPANY_PART_WEIGHTS.get(s["company"] or "", rules.PART_WEIGHTS)),
            "passMark": rules.PASS_MARK,
            "borderlineMark": rules.BORDERLINE_MARK,
            "hintCost": rules.HINT_COST,
            "explanationCost": rules.EXPLANATION_COST,
            "maxHelpCost": rules.MAX_HELP_COST,
            "mustHaves": covered,
            "mustHavesLeftOut": left_out,
            "levelNeeded": rules.LEVEL_NEEDED[s["level"]],
            "durationMinutes": s["durationMinutes"],
            "reservedMinutes": rules.reserved_minutes(s["durationMinutes"]),
        },
        "stages": stages,
        "reserve": reserve,
        "notes": list(dict.fromkeys(notes)),
        "dropped": dropped,
        "style": {"company": pack["name"] if pack else str(s["companyName"]).strip()[:80],
                  "text": pack["style"] if pack else rules.GROUP_STYLE[s["companyGroup"] or "general"],
                  "values": pack["values"] if pack else []},
        "basis": pack["basis"] if pack else {"key": "estimate", "label": "Estimate", "sources": []},
    }, empty


def _other_levels(s: Setup, sections: list[dict[str, Any]], stages: list[Stage], reserve: list[Stage], rng: random.Random,
                  exclude: frozenset[str]) -> list[Stage]:
    """Coach mode: one easier and one harder reserve question for skills and behaviour. `live.py` uses one only after two
    clearly missed or two clearly good answers in a row, and never as an ordinary reserve question."""
    out: list[Stage] = []
    for part in sections:
        name, planned = part["section"], rules.DIFFICULTIES.index(part["difficulty"])
        mine = [x for x in stages if x["section"] == name]
        if name not in ("skills", "behaviour") or len(mine) < 3:
            continue        # two answers come first, and a third question must be there to give way
        for difficulty in rules.DIFFICULTIES[max(0, planned - 1): planned + 2]:
            if difficulty == part["difficulty"]:
                continue
            if name == "behaviour":
                used = {x["source"]["ref"] for x in [*stages, *reserve, *out]}
                found = _behaviour(s, {**part, "difficulty": difficulty}, 1, rng, exclude | used, [])
            else:
                like = next((x for x in mine[2:] if not x["mustHave"]), mine[-1])       # the first one that can give way
                found = [_worded_by_model({**like["payload"], "skill": like["skill"], "mustHave": False, "source": like["source"]}, name, difficulty)]
            for x in found:
                x = {**_complete(x, name, difficulty), "group": f"{name}-{difficulty}", "minutes": mine[-1]["minutes"]}
                x["payload"] = {**x["payload"], "otherLevel": True}
                out.append(x)
    return out


# ── fallback question ────────────────────────────────────────────────────────


_DUTY = re.compile(r"(?:review|map|write|build|design|run|plan|own|define|manage|lead|coach|create|find|fix|clean|prepare|present|analyse|analyze|"
                   r"handle|maintain|monitor|improve|train|talk to|work with|take part in)\s+(?:\w+\s*){1,5}$")


def _lead_in(stage: Stage) -> str:
    source, skill = stage["source"], _spoken(stage["skill"])
    if skill[1:] == skill[1:].lower() and not inputs.is_tool(skill):
        skill = skill[:1].lower() + skill[1:]  # "data cleaning" and "onboarding" are normal words in a sentence
    if stage["section"] == "projects":
        return f"Your resume says: {_spoken(source['ref'])}."
    if source["type"] == "resume":
        # The job asks for "handle conflicts" and the resume shows it in other words: then it is the line that counts.
        named = checks.rare_words(skill) or set(skill.lower().split())
        shown = checks.rare_words(source["ref"]) | set(source["ref"].lower().split())
        return f"Your resume mentions {skill}." if named <= shown or len(source["ref"].split()) <= 3 else f"Your resume says: {_spoken(source['ref'])}."
    if source["type"] == "jd":
        # A duty or a long name is a sentence of the job description, not a skill.
        if _DUTY.match(skill):
            return f"In this job you would {skill}."  # "review code", "map processes"
        short = len(skill.split()) <= 3 and stage["payload"].get("kind") != "duty"
        return f"This job asks for {skill}." if short else f"The job description says: {_spoken(source['ref'])}."
    return f"Let's talk about {skill}."


def ask_neutrally(stage: Stage, blueprint: dict[str, Any], rng: random.Random) -> None:
    """A resume line that did not fit with an earlier answer: say so without blame, and ask how it was."""
    filled = fill_from_bank({**stage, "payload": {**stage["payload"], "angle": "own_part"}}, blueprint, rng)
    stage.update(filled, question=f"{_lead_in(stage)} {NOT_CLEAR}")


NOT_CLEAR = "One of your answers sounded a little different, and that's fine. How was it exactly?"


def _used_refs(stage: Stage, blueprint: dict[str, Any]) -> set[str]:
    others = [x for x in blueprint["stages"] + blueprint["reserve"] if x["id"] != stage["id"]]
    return {x["source"]["ref"] for x in others} | {x["payload"].get("bankId", "") for x in others}


def from_bank(stage: Stage, blueprint: dict[str, Any], rng: random.Random, exclude: Iterable[str] = frozenset(),
              asked: Iterable[str] = ()) -> Optional[Stage]:
    """The stage with a written question about the same concept, or None. A resume or job line keeps its place: it is
    named first, and then the situation follows. When the person chose no topic of their own, a topic without a
    question gives way to another one the job needs. What the skill map or the plan asked for never does."""
    from buddy.services.buddy.blueprint import talk_bank
    from buddy.services.buddy.coach import concepts

    if stage["section"] != "skills":
        return None
    setup, source, difficulty = blueprint["setup"], stage["source"], stage["difficulty"]
    needs = concepts.job_needs(setup.get("role") or "other", setup.get("level") or "mid")
    used, topic = _used_refs(stage, blueprint) | set(exclude), source["type"] == "topic"
    # Only a duty is found by its whole line. "Python and PyTorch" is about two things, so a question about Python is no question about PyTorch.
    duty = stage["payload"].get("kind") == "duty"
    wanted = stage["payload"].get("concept") or concepts.find(stage["skill"]) or (concepts.find(source["ref"]) if duty else None)
    options = [wanted] if wanted else []
    if wanted == "sql-basics" and stage["payload"].get("kind") != "focus":
        options += [c for c, known in concepts.all_concepts().items() if known["area"] == "sql" and c != wanted]   # "SQL" means all of it
    first = stage["payload"].get("family")   # the skill map asked for this family
    chosen = stage["payload"].get("kind") == "focus" or str(setup.get("topic") or "").strip()
    if topic and not chosen and blueprint["setup"].get("extraRoundOf") is None:
        here = {x["payload"].get("concept") for x in blueprint["stages"] + blueprint["reserve"]}
        options += [c for c in needs if c != wanted and c not in here]
    heard = [x["question"] for x in blueprint["stages"] + blueprint["reserve"] if x["question"] and x["id"] != stage["id"]] + list(asked)
    # Learn has no score, so a checked question of another level is better than an unchecked one of this level.
    levels = [difficulty, *(d for d in ("easy", "medium", "hard") if d != difficulty)] if setup.get("interviewMode") == "learn" else [difficulty]
    for concept, level in ((c, d) for c in options for d in levels):
        tried = set(used)
        while found := talk_bank.pick_concept(rng, setup.get("role") or "other", concept, [*([first] if first and concept == wanted else []), *needs.get(concept, ())],
                                                level, exclude=tried):
            tried.add(found["source"]["ref"])
            filled = {**copy.deepcopy(stage), **{k: copy.deepcopy(found[k]) for k in ("question", "points", "examples", "notes")}}
            filled["payload"] = {**stage["payload"], **copy.deepcopy(found["payload"]), "bankId": found["source"]["ref"]}
            if level != difficulty:
                filled["difficulty"], filled["payload"]["otherLevel"] = level, True
            if topic:
                filled.update(source=dict(found["source"]), skill=stage["skill"] if concept == wanted else found["skill"])
            else:
                filled["question"] = f"{_lead_in(stage)} {'Here is a situation. ' if _is_situation(found['question']) else ''}{found['question']}"
            if not checks.check_question(filled, blueprint, heard):
                return filled
    return None


def _is_situation(question: str) -> bool:
    return len(re.split(r"(?<=[.!?])\s+", question.strip())) > 1


def fill_from_bank(stage: Stage, blueprint: dict[str, Any], rng: random.Random, exclude: Iterable[str] = frozenset()) -> Stage:
    """A copy of the stage with a question that passes the checks, without a model: a reviewed bank question on the
    same skill when there is one, else a prepared question about the same line. `exclude` = bank ids, and the text of
    questions this person had in earlier interviews."""
    exclude = frozenset(exclude)
    filled = copy.deepcopy(stage)
    if filled.get("question"):
        return filled
    section, difficulty = stage["section"], stage["difficulty"]
    filled["examples"] = filled.get("examples") or rules.examples(section)  # an extra round brings none
    kind, angle = stage["payload"].get("kind", ""), stage["payload"].get("angle", "")
    others = [x for x in blueprint["stages"] + blueprint["reserve"] if x["id"] != stage["id"]]
    asked = [x["question"] for x in others if x["question"]]
    if written := from_bank(stage, blueprint, rng, exclude):
        return written
    if section == "skills":
        if found := _bank_skill(stage, blueprint, rng, exclude | _used_refs(stage, blueprint)):
            reviewed = {**filled, **{k: copy.deepcopy(found[k]) for k in ("question", "points", "examples", "facts", "notes") if found.get(k)}}
            reviewed["payload"] = {**filled["payload"], **found["payload"], "bankId": found["source"]["ref"]}
            if stage["source"]["type"] == "topic":
                reviewed["source"] = dict(found["source"])
            if not checks.check_question(reviewed, blueprint, asked):
                return reviewed
    angles = _angles(section, kind, stage["skill"])
    lead, level = _lead_in(stage), rules.DIFFICULTIES.index(difficulty)
    if project := blueprint["setup"].get("projectName"):    # the lines come from its README and notes (coach/project.py)
        lead = lead.replace("Your resume says", f"Your notes on {project} say", 1)
    # Its own angle first, unless this person has heard exactly that question before.
    for name in sorted(angles, key=lambda n: (f"{lead} {angles[n][level]}" in exclude, n != angle)):
        filled.update(question=f"{lead} {angles[name][level]}", points=_points(section, kind, name, difficulty))
        filled["payload"] = {**filled["payload"], "angle": name}
        if not checks.check_question(filled, blueprint, asked):
            return filled
    # Every line about this skill was used. Another skill of the job is better than the same question twice.
    if section == "skills" and not stage["mustHave"] and (found := _bank_skill(stage, blueprint, rng, exclude | _used_refs(stage, blueprint), any_skill=True)):
        other = {**filled, **{k: copy.deepcopy(found[k]) for k in ("question", "points", "examples", "facts", "notes", "source", "skill") if found.get(k)}}
        other["payload"] = {**found["payload"], "bankId": found["source"]["ref"]}
        if not checks.check_question(other, blueprint, asked):
            return other
    logger.warning("Blueprint: no prepared question passes every check for %s", stage["id"])
    return filled


def _bank_skill(stage: Stage, blueprint: dict[str, Any], rng: random.Random, used: frozenset[str], any_skill: bool = False) -> Optional[Stage]:
    try:
        from buddy.services.buddy.blueprint import talk_bank
    except ImportError:
        return None
    return talk_bank.pick_skill(rng, blueprint["setup"]["role"], stage["difficulty"], skill=None if any_skill else stage["skill"], exclude=used)
