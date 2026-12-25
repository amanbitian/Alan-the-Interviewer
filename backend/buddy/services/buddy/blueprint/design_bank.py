"""System design questions for an interview, made from the System design practice pages.

`design_interview.build_plan` already cuts a question into parts (what to ask first,
the numbers, the design, deeper questions). Here each part becomes one stage. A design
round takes only questions with a full worked solution, because the short ones do not fill
30 minutes. A short one is asked when somebody picks it on its own page: 15 or 30 minutes.
Most of those say "explain this", so they are scored like a skills question.
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter
from functools import lru_cache
from typing import Any, Collection, Iterator, Optional

from buddy.errors import NotFoundError
from buddy.services.buddy import design_interview
from buddy.services.buddy.blueprint import rules

Stage = dict[str, Any]
LEVELS = {"E": "easy", "M": "medium", "H": "hard"}
AI_TOPIC = "design-ml"
AI_ROLES = ("ai_engineer", "ml_engineer")
_LLM_TAGS = {"LLM", "LLM serving", "Evaluation"}
_MINUTES = 30
_WEIGHTS = {"ask": 4, "numbers": 4, "design": 13, "deep": 9, "answer": 8, "extra": 5}

_EXAMPLES = {
    "ask": ("It starts to design at once and asks nothing.",
            "It asks how many users there are and what must work first.",
            "It asks a few questions that change the design, says why each one matters, and sums up what is in and what is out."),
    "numbers": ("It says that there is a lot of traffic, without a number.",
                "It works out requests per second and storage, roughly right.",
                "It works out only the numbers that matter, rounds them, and says what each one means for the design."),
    "design": ("It names some products, such as a database and a cache, without saying what they do here.",
               "It walks through the main parts in order and gives reasons for most of them.",
               "It follows one request from start to end, gives a reason and a price for each choice, and says what happens when a part fails."),
    "deep": ("It repeats the design or says that it should be no problem.",
             "It gives a way that works and one reason for it.",
             "It gives a way that works, compares it with another one, and says when it would stop working."),
    "answer": ("It says the right words but not what they mean, or it misses the main idea.",
               "It gives the main idea in simple words and most of the points, with a reason.",
               "It gives the main idea, explains it with a concrete case, and says where the limits are and what it costs."),
    "extra": ("It says that it depends and stops there.",
              "It gives one clear way and a reason for it.",
              "It gives a clear way, the reason, and the moment when it would choose another one."),
}

# A follow-up must lead to a missing point and not name it. So each one describes a situation. The first pattern that fits the
# point and whose follow-up shares no word with it is used, and then the general ones.
_PROBES: tuple[tuple[str, str], ...] = (
    (r"\b(?:fail\w*|dies|dead|goes down|is down|broken|lost|crash\w*|tr(?:y|ied) again|(?:second|two|three) (?:copy|copies|machines)|backup)\b", "Something goes wrong in the middle of this. What does the user notice?"),
    (r"\b(?:twice|at the same time|exactly once|works once|only one|(?:in )?one (?:safe )?step|locks?|transactions?|faster)\b", "Two requests arrive at nearly the same moment. What happens then?"),
    (r"\b(?:caches?|in memory|redis|cdn|popular|prepared?|in advance)\b", "Suddenly ten times as many people read this. How does it keep up?"),
    (r"\b(?:queues?|workers?|later|background|streamed)\b", "What does the user have to wait for, and what not?"),
    (r"\b(?:split|shards?|machines|servers|hash ring|regions?)\b", "One computer is not enough for this. How do you go on?"),
    (r"\b(?:saved?|stored?|keeps?|database|tables?|index|remembers?)\b", "What do you have to remember here, and where does it live?"),
    (r"\b(?:rank\w*|models?|scores?|train\w*|sorted|best)\b", "How does the system decide what comes out on top?"),
    (r"\b(?:limits?|checks?|allowed|secrets?|passwords?|sandbox|closed box)\b", "Somebody tries to misuse this. What stops them?"),
    (r"\b(?:tests?|measure|watch|compare|alarms?)\b", "How would you notice that it does not work well?"),
)
_GENERAL = (
    "What happens next in your design, after what you described?",
    "Take one single request and follow it for me. Where does it go?",
    "Which part of this would worry you the most, and why?",
    "Is there a simpler way to do this, or a cheaper one?",
    "What would you do differently if this got much bigger?",
    "What did you leave out so far?",
    "Why did you choose it this way?",
    "What else has to be true for this to work?",
    "Imagine that I build this tomorrow. What would I ask you?",
)
_DEEP_PROBES = (
    "Can you go one level deeper and tell me how exactly that works?",
    "What would you do first, and what after that?",
    "Take one concrete case. How does it play out?",
)
_ASK_PROBES = (
    "What else would you want to know before you start?",
    "What could I tell you that would change your whole design?",
    "Which guess are you making right now without saying it?",
    "Is anything about the users still open for you?",
)
_NUMBER_PROBES = (
    "Which other figure would help you here?",
    "Can you make a rough guess and tell me how you got there?",
    "What does that result mean for your design?",
)
# For a short question, which is often "explain this" and not "design this".
_ANSWER_PROBES = (
    "What else belongs to a good answer here?",
    "Can you give me a concrete case for that?",
    "Why is that so?",
    "What could go wrong with it?",
    "How would you explain that to a new colleague?",
    "What did you leave out so far?",
    "What would you do first, and what after that?",
    "What does it cost you?",
)
_DEEP_POINTS = (
    ("Gives a reason for the choice and names its price.", "What speaks against doing it like that?"),
    ("Says when this answer would no longer be enough.", "How long would that hold if we keep growing?"),
)

# The page has no answer to the last question of a short one, so Buddy judges with its own knowledge and the notes.
_EXTRA_POINTS = (
    ("Answers exactly what was asked, with something concrete.", "Can you make that concrete for me?"),
    ("Gives a correct reason for it.", "Why is that so?"),
)

# What each question is about in the skill map, in the order of the page. "-" = a full question, which is not in this list.
_CONCEPTS = {
    "design-basics": "needs-estimates needs-estimates scaling-out scaling-out response-time consistency scaling-out load-limits queues "
                     "queues scaling-out",
    "design-data": "databases-indexes databases-indexes caching caching consistency shards-copies transactions databases-indexes "
                   "databases-indexes concurrency databases-indexes",
    "design-reliability": "queues only-once - failures release-rollback watching-system concurrency failures failures release-rollback "
                          "learning-failure",
    "llm-basics": "tokens sampling tokens made-up-answers embeddings attention fine-tuning kv-cache fine-tuning quantisation model-cost",
    "llm-rag": "prompt-design grounding splitting-text mixed-search grounding measuring-retrieval structured-output fresh-documents "
               "prompt-design prompt-design changing-models",
    "llm-agents": "planning tool-calling loops-stopping untrusted-documents permissions several-agents measuring-agents permissions "
                  "tool-calling agent-memory retries-recovery",
    "llm-production": "measuring-answers model-as-judge model-cost response-time guardrails model-cost watching-quality permissions "
                      "load-limits failures watching-quality",
    "voice-ai": " ".join(["voice-ai"] * 12),
}


def _spoken(text: str) -> str:
    """Page text for the voice: no quotation marks or brackets, and no question of its own, because the part ends with one."""
    text = re.sub(r"[\"“”`*]", "", text)
    text = re.sub(r"\?(?=\s[a-z])", "", text)  # a question somebody asks inside a sentence
    text = re.sub(r"\s+\(([^)]*)\)", r", \1,", re.sub(r"(?<=\w)\(([^)]*)\)", r" with \1", text))
    text = re.sub(r"(?:(?<=[.!?])\s+|^)(?:How|What|Which|Who) [^.!?]*\?", "", text)
    return re.sub(r"\s+", " ", re.sub(r",\s*([.,])", r"\1", text.replace("?", "."))).strip()


def _words(text: str) -> set[str]:
    return {word[:5] for word in re.findall(r"[a-z]{4,}", text.lower())}


def _probe(point: str, used: set[str], prepared: tuple[str, ...]) -> str:
    """The first unused follow-up that shares no word with the point."""
    options = [probe for probe in prepared if probe not in used]
    probe = next((p for p in options if not _words(p) & _words(point)), options[0])
    used.add(probe)
    return probe


def _points(part: dict[str, Any], question: dict[str, Any]) -> list[dict[str, str]]:
    kind, points = part["kind"], part["points"]
    if kind == "ask":
        # The answers are on the fact sheet, so a point only says what to ask about.
        points = [f"Asks this or something close to it: {ask}" for ask, _ in question.get("clear") or []]
    prepared = {"ask": _ASK_PROBES, "numbers": _NUMBER_PROBES, "deep": _DEEP_PROBES, "answer": _ANSWER_PROBES}
    used: set[str] = set()
    result = []
    for point in points:
        fitting = tuple(probe for pattern, probe in _PROBES if re.search(pattern, point, re.I)) if kind in ("design", "answer") else ()
        result.append({"point": point, "probe": _probe(point, used, fitting + prepared.get(kind, _GENERAL))})
    more = {"deep": _DEEP_POINTS, "extra": _EXTRA_POINTS}.get(kind, ())
    return result + [{"point": point, "probe": probe} for point, probe in more]


def _question(part: dict[str, Any], question: dict[str, Any]) -> str:
    if part["kind"] == "ask":
        return f"{_spoken(question['ask'])} What would you ask me before you design anything?"
    if part["kind"] == "deep":
        text = re.sub(r"[\"“”]", "", part["question"])
        return text if text.endswith("?") else f"{text} What would you do?"
    if part["kind"] == "answer":
        text = re.sub(r"[\"“”]", "", part["question"])
        return text if text.endswith("?") else f"{text} How would you do it?"
    return part["question"]


def _facts(question: dict[str, Any]) -> list[dict[str, str]]:
    facts = [{"ask": ask, "answer": _spoken(answer).rstrip(".") + "."} for ask, answer in question.get("clear") or []]
    if labels := [_spoken(n["label"]) for n in question.get("nums") or [] if re.search(r"\d", n["label"])]:
        # Only the starting figures. The candidate works out the results.
        facts.append({"ask": "Which numbers can I start from?", "answer": f"Work with these. {'. '.join(labels)}."})
    return facts


def _stages(question_id: str) -> list[Stage]:
    question = design_interview.load_question(question_id)
    parts = design_interview.build_plan(question)["stages"]
    deep = sum(part["kind"] == "deep" for part in parts) or 1
    minutes = rules.split(_MINUTES if question.get("steps") else 13, [_WEIGHTS[part["kind"]] / (deep if part["kind"] == "deep" else 1) for part in parts])
    difficulty, ref, facts = LEVELS[question["level"]], f"design:{question_id}", _facts(question)
    section, payload = "design", {"title": question["title"]}
    if not question.get("steps"):
        page, _, number = question_id.rpartition("-")
        section, payload = "skills", {**payload, "concept": _CONCEPTS[page].split()[int(number) - 1], "family": "explain"}
    return [
        {
            "id": f"{ref}:{number}", "group": ref, "part": part["label"], "section": section, "difficulty": difficulty,
            "minutes": minutes[number - 1], "skill": question["title"], "mustHave": False, "question": _question(part, question),
            "points": _points(part, question), "examples": dict(zip(("weak", "good", "excellent"), _EXAMPLES[part["kind"]])),
            "facts": [dict(fact) for fact in facts], "notes": part["notes"], "maxFollowups": rules.MAX_FOLLOWUPS[difficulty],
            "source": {"type": "bank", "ref": ref}, "payload": dict(payload),
        }
        for number, part in enumerate(parts, 1)
    ]


@lru_cache(maxsize=1)
def _index() -> list[dict[str, Any]]:
    """Every usable question: {id, topic, difficulty, companies, llm}."""
    found = []
    for topic in _topics():
        questions = json.loads((design_interview.TOPICS_DIR / f"{topic['id']}.json").read_text(encoding="utf-8"))
        found += [
            {"id": f"{topic['id']}-{number}", "topic": topic["id"], "difficulty": LEVELS[q["level"]],
             "companies": {name.lower() for name in q.get("companies") or []}, "llm": bool(_LLM_TAGS & set(q["tags"]))}
            for number, q in enumerate(questions, 1) if q.get("steps")
        ]
    return found


def _topics() -> list[dict[str, Any]]:
    return json.loads((design_interview.TOPICS_DIR / "index.json").read_text(encoding="utf-8"))


def topics() -> list[dict[str, Any]]:
    """The topics with at least one full question."""
    counts = Counter((q["topic"], q["difficulty"]) for q in _index())
    listed = [{"id": t["id"], "label": t["label"], "counts": {d: counts[t["id"], d] for d in rules.DIFFICULTIES}} for t in _topics()]
    return [topic for topic in listed if any(topic["counts"].values())]


def by_id(question_id: str) -> list[Stage]:
    """The parts of one chosen question, also of a short one. [] when there is no such question."""
    try:
        return _stages(question_id)
    except NotFoundError:
        return []


def setup_for(question_id: str) -> dict[str, Any]:
    """The interview about one question of the Design pages. NotFoundError for an unknown one."""
    question = design_interview.load_question(question_id)
    difficulty, full = LEVELS[question["level"]], bool(question.get("steps"))
    return {
        "mode": "practice", "inputCase": "role", "role": "other", "topic": question["title"], "level": "mid",
        "durationMinutes": 45 if full else 15 if question["minutes"] <= 20 else 30, "difficulty": difficulty, "designId": question_id,
        "sections": [{"section": "design" if full else "skills", "difficulty": difficulty,
                      "choice": question_id.rpartition("-")[0] if full else None}],
    }


def _wishes(topic: Optional[str], company: Optional[str], role: Optional[str]) -> Iterator[Any]:
    """What to prefer, most important first. A wish that leaves nothing over is ignored."""
    if topic is None:
        yield lambda q: (q["topic"] == AI_TOPIC) == (role in AI_ROLES)
    if role == "ai_engineer":
        yield lambda q: q["llm"]
    if company:
        yield lambda q: company.lower() in q["companies"]


def pick_design(rng: random.Random, difficulty: str, topic: Optional[str] = None, company: Optional[str] = None,
                exclude: Collection[str] = frozenset(), *, role: Optional[str] = None) -> list[Stage]:
    """The parts of one design question. [] when the topic has nothing left at this difficulty: it is never changed silently."""
    left = [q for q in _index() if q["difficulty"] == difficulty and topic in (None, q["topic"]) and f"design:{q['id']}" not in exclude]
    for wish in _wishes(topic, company, role):
        left = [q for q in left if wish(q)] or left
    return _stages(rng.choice(left)["id"]) if left else []
