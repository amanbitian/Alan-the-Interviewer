"""Rules every question and every blueprint must meet before an interview starts.

Each function returns the broken rules in plain words. An empty list means fine.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from buddy.services.buddy.blueprint import rules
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


def invented(stage: dict[str, Any], known: str) -> str:
    """Something the question says about the candidate that nobody told Buddy. `known` = the resume and the job description.
    Only questions about their own resume may speak about their past, and only with names and numbers from it."""
    from buddy.services.buddy.blueprint.report import _unknown_name
    from buddy.services.buddy.questions.quality import invented_past

    if stage["section"] not in ("projects", "skills") or stage["payload"].get("bankId"):
        return ""  # a written question is a situation with its own numbers
    question = str(stage["question"])
    if stage["source"]["type"] != "resume":
        return "says the candidate did something nobody mentioned" if invented_past(question) else ""
    texts = f"{known} {stage['source']['ref']} {stage.get('skill') or ''}"
    if set(re.findall(r"\d+", question)) - set(re.findall(r"\d+", texts)):
        return "has a number that is not in the resume"
    name = _unknown_name(question, texts)
    return f"names {name}, which is not in the resume" if name else ""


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
        problems += [f"{where} {p}" for p in _text_problems(question) if not x["part"] or not p.startswith("is longer")]
        problems += [f"{where} {p}" for p in _point_problems(x)]
        count, needed = len(x["points"]), rules.POINTS.get(difficulty, 0)
        if count and count != needed and section not in ("design", "case_study"):
            problems.append(f"{where} has {count} points of proof and needs {needed}")
        if question and not x["part"]:
            if any(is_repeat(question, text, x["skill"]) and is_repeat(text, question, skill) for text, skill in earlier):
                problems.append(f"{where} is close to another question")
            earlier.append((question, x["skill"]))
    problems += [f"the bank question {ref} is used twice" for ref, used in groups.items() if len(used) > 1]
    return problems
