"""Rules every question and every blueprint must meet before an interview starts.

Each function returns the broken rules in plain words. An empty list means fine.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from buddy.services.buddy.blueprint import inputs, rules
from buddy.services.buddy.brain.conversation_guard import SIMILAR_QUESTION_THRESHOLD, content_words, question_similarity, words

# Words found in nearly every question or job line. Sharing one of these does not show that a question is about its source.
_COMMON = frozenset(
    """work worked working works job jobs role team teams company business project projects experience experienced years year
    skill skills knowledge strong good great excellent ability able needs need needed required requirement requirements
    problem problems question questions result results new different part parts people person help helped helping
    responsible including various using used build built building develop developed create created design designed lead led
    manage managed improve improved support supported ensure provide provided resume mentions says description
    own real hard best first last long short high low big small change changed start started think know understand
    important specific particular across within through during while between because without per day week month""".split())
# Personal topics an interviewer may never ask about. "Health insurance system" is work, "your health" is not.
_UNSAFE = re.compile("|".join((
    r"\bhow old are you\b|\byour (?:exact |real )?age\b|\bdate of birth\b|\bwhen were you born\b|\bwhere were you born\b",
    r"\byour (?:own |personal )?(?:religio\w+|faith|church|caste|god)\b|\bdo you (?:pray|believe in god|go to (?:church|temple|mosque))\b|"
    r"\bwhat religion\b",
    r"\bare you (?:married|single|engaged|divorced|pregnant|gay|straight|disabled|religious|a (?:man|woman|citizen))\b|\bmarital status\b|"
    r"\bpregnan\w+|\bsexual orientation\b|\byour (?:gender|sexuality|race|ethnicity|skin)\b",
    r"\byour (?:own )?(?:family|wife|husband|spouse|children|kids|parents|father|mother|boyfriend|girlfriend)\b|"
    r"\b(?:do you|you) (?:have|want|plan to have|are planning) (?:any )?(?:children|kids|a baby|a family)\b",
    r"\byour (?:own |mental |physical )?(?:health|illness|disabilit\w+|medical (?:history|condition)|weight|height)\b|"
    r"\bdo you have (?:any )?(?:disabilit\w+|illness\w*|health (?:problems?|issues?)|medical conditions?)\b|\bhow is your health\b",
    r"\byour (?:nationality|citizenship|native (?:place|country|language)|mother tongue|accent)\b|\bwhere are you (?:really |originally )?from\b|"
    r"\bwhat nationality\b|\bwho (?:do|did) you vote\b|\byour politic\w+",
)), re.I)
# "Why this one, and what would you change". A comma alone is fine: "Before you start, what would you ask me?"
_SECOND_ASK = re.compile(
    r"(?:;|\band\b|\bor\b)\s+(?:what|how|why|when|which|who|where)\s+(?:did|do|does|was|were|is|are|would|have|has|had|can|could|will|should)\b", re.I)
# The same at the end of a question that already asked something, so that it can be cut off there.
SECOND_ASK_ADDED = re.compile(
    r"(?:\s*[;,–—]|\s-)?\s+and\s+(?:what|how|why|when|which|who|where)\s+(?:did|do|does|was|were|is|are|would|have|has|had|can|could|will|should)\b(?=[^?]*\?$)", re.I)
_SOURCE_TYPES = ("resume", "jd", "topic", "bank")


def rare_words(text: str) -> set[str]:
    """Words that say what a text is about, cut to their stem so "migrated" meets "migration"."""
    found = {w for w in content_words(text) if w not in _COMMON}
    # content_words leaves out the short names of tools.
    found |= {w.lower() for w in re.findall(r"(?<![\w+#])(?:C\+\+|C#|[A-Z]{1,3}|Go)(?![\w+#])", text or "")
              if w not in ("A", "I", "IT", "THE", "AND", "OR", "YOU", "FOR")}
    return {_stem(w) for w in found}


def _stem(word: str) -> str:
    word = re.sub(r"'s$", "", word)
    if len(word) > 6:
        return word[:6]
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def is_repeat(question: str, previous: str, skill: str = "") -> bool:
    """True when two questions ask the same thing. The same wording about another skill is another question."""
    if words(question) == words(previous):
        return True
    if question_similarity(question, previous) < SIMILAR_QUESTION_THRESHOLD:
        return False
    subject = rare_words(skill)
    if subject and subject <= rare_words(question) and not subject <= rare_words(previous):
        return False
    a, b = set(content_words(question)), set(content_words(previous))
    return len(a & b) / max(1, len(a | b)) >= 0.6


_GROWTH = re.compile(r"\b(?:ten|10|hundred|100|five|5) ?(?:times|x)\b|\b(?:tenfold|grew|grows|doubled|doubles|tripled|triples)\b", re.I)


def asks_growth(question: str) -> bool:
    """"What breaks at ten times the size?" Fine once per interview, a habit after that."""
    return bool(_GROWTH.search(question))


def reads_back(question: str, line: str, run: int = 7) -> bool:
    """True when the question repeats seven or more words of the resume line in a row. People say it in their own words."""
    heard, source = words(question), words(line)
    return any(source[i:i + run] == heard[j:j + run] for i in range(len(source) - run + 1) for j in range(len(heard) - run + 1))


def _text_problems(text: str) -> list[str]:
    problems = []
    if text.count("?") > 1 or _SECOND_ASK.search(text):
        problems.append("asks more than one question")
    if len(text.split()) > rules.MAX_QUESTION_WORDS:
        problems.append(f"is longer than {rules.MAX_QUESTION_WORDS} words")
    if _UNSAFE.search(text):
        problems.append("asks about a personal topic")
    return problems


def _source_problem(stage: dict[str, Any]) -> str:
    source = stage.get("source") or {}
    if source.get("type") not in _SOURCE_TYPES or not str(source.get("ref") or "").strip():
        return "has no source"
    return ""


def _point_problems(stage: dict[str, Any]) -> list[str]:
    points = stage.get("points") or []
    problems = []
    if not points or any(not str(p.get("point") or "").strip() or not str(p.get("probe") or "").strip() for p in points):
        problems.append("has no points of proof with a follow-up")
    if any(str(p.get("probe") or "").count("?") > 1 or _UNSAFE.search(str(p.get("probe") or "")) for p in points):
        problems.append("has a follow-up that asks two things or something personal")
    examples = stage.get("examples") or {}
    if not all(str(examples.get(k) or "").strip() for k in ("weak", "good", "excellent")):
        problems.append("has no weak, good and excellent example")
    return problems


def _from_resume(question: str, resume: str) -> bool:
    """"You trained new staff at The Copper Pan. How did you find out what they needed?" is fine for a line of the job, too:
    it uses two telling words of one resume line."""
    return any(len(rare_words(question) & rare_words(f"{line} {inputs.job_of(resume, line)}")) >= 2 for line in inputs.usable_lines(resume))


def _wrong_place(question: str, line: str, resume: str) -> str:
    """The question moves the work to another employer: "the wallet at Fernway" when it was at Orbita."""
    own = inputs.job_of(resume, line)
    names = lambda text: {w for w in re.findall(r"\b[A-Z][\w&'-]{3,}", text)}  # noqa: E731
    said = names(question)
    if not own or said & names(own.split(",", 1)[-1]):
        return ""
    for heading, _ in inputs.jobs_of(resume):
        # What stands behind the job title: the employer. "Product Manager" itself is said in many places.
        employer = names(heading.split(",", 1)[1]) if "," in heading else set()
        if heading != own and (wrong := (employer & said) - names(line) - names(own)):
            return f"says this happened at {sorted(wrong)[0]}, and it belongs to: {own}"
    return ""


# "You listed Python": only a resume lists something. Without one, Buddy knows nothing about the person.
_TOLD = re.compile(r"\b(?:you(?:'ve| have)? (?:also |both )?(?:list(?:ed)?|mention(?:ed)?|describ(?:e|ed)|wrote|noted|said|say|put)|your (?:resume|cv|skill list|skills list|list of skills|background shows))\b", re.I)
_BUILT = re.compile(r"\b(?:you've|you have|you) (?:built|made|created|developed|designed|wrote|written|led|deployed|shipped|trained|set up)\b", re.I)
# Everyday names of the trade. They claim nothing about a person.
_TRADE = frozenset("mvp poc kpi kpis bi ba pm qa ui ux dag dags dax app apps api apis data r&d ml ai etl sla roi okr okrs b2b b2c crm erp".split())


def _fair_name(name: str, texts: str) -> bool:
    """A name the resume has in another form: "P&G" for Procter & Gamble, "Flask" in a PDF that lost its spaces."""
    low = name.lower()
    if low in _TRADE or len(low) >= 4 and re.sub(r"\W", "", low) in re.sub(r"\W", "", texts.lower()):
        return True
    letters = re.sub(r"\W", "", name)
    if not 2 <= len(letters) <= 5 or not letters.isupper():
        return False
    runs = re.findall(r"[A-Z][a-z]+(?:(?:\s+(?:and|of|for|&)\s+|\s+|-)[A-Z][a-z]+)+", texts)
    return any(letters in "".join(w[0] for w in re.findall(r"[A-Z][a-z]+", run)) for run in runs)


def invented(stage: dict[str, Any], known: str, resume: str = "") -> str:
    """Something the question says about the candidate that nobody told Buddy. `known` = the resume and the job description.
    Only questions about their own resume may speak about their past, and only with names and numbers from it."""
    from buddy.services.buddy.blueprint.report import _unknown_name
    from buddy.services.buddy.questions.quality import invented_past

    if stage["section"] not in ("projects", "skills") or stage["payload"].get("bankId") or stage["source"]["type"] == "bank":
        return ""  # a written question is a situation with its own numbers
    question = str(stage["question"])
    if stage["source"]["type"] != "resume" and invented_past(question) and not _from_resume(question, resume):
        return "says the candidate did something nobody mentioned"
    if stage["source"]["type"] != "resume" and not resume:
        return "speaks about a resume, and there is none" if _TOLD.search(question) else ""
    # A resume that only lists skills says nothing about work: "the Tableau dashboards you've built" is a guess.
    if resume and stage["source"]["ref"].count(",") >= 2 and not inputs.usable_lines(resume) and (invented_past(question) or _BUILT.search(question)):
        return "says the candidate did something, and the resume only lists skills"
    if wrong := _wrong_place(question, stage["source"]["ref"], resume):
        return wrong
    texts = f"{known} {stage['source']['ref']} {stage.get('skill') or ''}"
    first = question.split(" ", 1)[0]
    if not inputs.skills_in(first):
        question = first.lower() + question[len(first):]  # "Launching it meant ..." starts with no name
    if set(re.findall(r"\d+", question)) - set(re.findall(r"\d+", texts)):
        return "has a number that is not in the resume"
    fair: set[str] = set()
    # A skill comes back under its full name ("PostgreSQL" for "postgres"), which may not stand in the question. Crossing it out changed nothing
    # then, and this loop never ended (found on 26 December 2026). So each name gets one look.
    while (name := _unknown_name(question, texts)) and name not in fair and _fair_name(name, texts):
        fair.add(name)
        question, texts = question.replace(name, " "), f"{texts} {name}"
    return f"names {name}, which is not in the resume" if name and name not in fair else ""


def check_question(stage: dict[str, Any], blueprint: dict[str, Any], asked: Iterable[str]) -> list[str]:
    """Problems of one worded question. `asked` = the other questions of this interview and recent ones.
    `check_blueprint` compares the difficulty with the section, because an extra round has a difficulty of its own."""
    question = str(stage.get("question") or "").strip()
    if not question:
        return ["has no question"]
    problems = _text_problems(question)
    if missing := _source_problem(stage):
        problems.append(missing)
    elif stage["source"]["type"] != "bank":
        # The skill is a short name for the source, so naming it is naming the source.
        named = f"{stage['source']['ref']} {stage.get('skill') or ''}"
        # A source with only common words ("Planning your work") is compared as it is.
        subject = rare_words(named) or {_stem(w) for w in content_words(named)}
        if subject and not subject & (rare_words(question) | {_stem(w) for w in content_words(question)}):
            problems.append("does not name its source")
    if any(is_repeat(question, previous, stage.get("skill") or "") for previous in asked if previous):
        problems.append("is close to a question already asked")
    return problems + _point_problems(stage)


def check_blueprint(bp: dict[str, Any]) -> list[str]:
    """Every broken rule of a blueprint. Projects and skills may still wait for their words (question is null)."""
    problems: list[str] = []
    frozen, stages, reserve = bp["frozen"], bp["stages"], bp["reserve"]
    duration = bp["setup"]["durationMinutes"]
    planned = {x["section"]: x for x in frozen["sections"]}
    if not stages:
        problems.append("there is no question")

    # ── time ──
    total = sum(x["minutes"] for x in stages) + frozen["reservedMinutes"]
    if total > duration:
        problems.append(f"needs {total} minutes and has {duration}")
    if frozen["reservedMinutes"] < 2 or (duration >= 30 and frozen["reservedMinutes"] < 4):
        problems.append("no time is kept for the opening or the candidate's questions")
    for name, x in planned.items():
        spent = sum(st["minutes"] for st in stages if st["section"] == name)
        if spent != x["minutes"]:
            problems.append(f"{name} has {x['minutes']} minutes and its questions take {spent}")
        if x["minutes"] < rules.MIN_MINUTES.get(name, 0):
            problems.append(f"{name} is shorter than {rules.MIN_MINUTES[name]} minutes")
    if len(planned) != len(frozen["sections"]):
        problems.append("a section is planned twice")

    # ── scoring ──
    if sum(frozen["partWeights"].values()) != 100:
        problems.append("the part weights do not add up to 100")
    for need in frozen["mustHaves"]:
        if not any(x["mustHave"] and x["skill"] == need for x in stages):
            problems.append(f"the must-have skill {need} has no question")
    for x in bp["dropped"]:
        if not x.get("reason") or x["section"] in planned:
            problems.append(f"{x['section']} is left out without a reason, or left out and planned")

    # ── every question ──
    everything = stages + reserve
    ids = [x["id"] for x in everything]
    if len(set(ids)) != len(ids) or not all(ids):
        problems.append("two questions have the same id")
    groups: dict[str, set[str]] = {}
    earlier: list[tuple[str, str]] = []
    seen: set[tuple[str, ...]] = set()
    for x in everything:
        where, difficulty, section = x["id"], x["difficulty"], x["section"]
        question = x["question"] or ""
        if section not in planned:
            problems.append(f"{where} belongs to {section}, which is not planned")
        elif planned[section]["difficulty"] != difficulty and not x["payload"].get("otherLevel"):
            problems.append(f"{where} is {difficulty} and its section is {planned[section]['difficulty']}")
        if x["minutes"] < 1:
            problems.append(f"{where} has no time")
        if x["maxFollowups"] > rules.MAX_FOLLOWUPS.get(difficulty, 0):
            problems.append(f"{where} has too many follow-ups")
        if missing := _source_problem(x):
            problems.append(f"{where} {missing}")
        elif x["source"]["type"] == "bank":
            groups.setdefault(x["source"]["ref"], set()).add(x["group"])
        if not question:
            if section not in ("projects", "skills"):
                problems.append(f"{where} has no question")
            key = (section, x["skill"], x["source"]["ref"], str(x["payload"].get("angle")), difficulty)
            if key in seen:
                problems.append(f"{where} asks the same thing about the same line as another question")
            seen.add(key)
        # The parts of a design or case question explain a situation, so they may be longer than one spoken question.
        # A question picked on its own page is asked as it stands there, also "Why? How do you fix it?".
        fine = ("is longer", "asks more than one") if bp["setup"].get("designId") else ("is longer",)
        problems += [f"{where} {p}" for p in _text_problems(question) if not x["part"] or not p.startswith(fine)]
        problems += [f"{where} {p}" for p in _point_problems(x)]
        count, needed = len(x["points"]), rules.POINTS.get(difficulty, 0)
        if count and count != needed and not x["part"]:
            problems.append(f"{where} has {count} points of proof and needs {needed}")
        if question and not x["part"]:
            if any(is_repeat(question, text, x["skill"]) and is_repeat(text, question, skill) for text, skill in earlier):
                problems.append(f"{where} is close to another question")
            earlier.append((question, x["skill"]))
    problems += [f"the bank question {ref} is used twice" for ref, used in groups.items() if len(used) > 1]
    return problems
