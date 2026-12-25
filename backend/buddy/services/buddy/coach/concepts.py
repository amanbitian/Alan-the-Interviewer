"""The concept map: 12 areas, 102 concepts, five families, and what each job needs.

One list connects questions, lessons, coding problems, SQL and design topics. The data is in `concepts.json`.
Pure code: no model and no database.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

FAMILIES = {"explain": "Explain", "build": "Build", "fix": "Fix", "choose": "Choose", "run": "Run"}
FAMILY_HELP = {
    "explain": "Do you understand it?", "build": "Can you make it?", "fix": "Can you find the fault?",
    "choose": "Can you compare?", "run": "Does it survive real life?",
}
STORY = "story"          # area 12: a real example from the person's life instead of a family
LEVELS = ("easy", "medium", "hard")
LEVEL_OF = {"junior": "medium", "mid": "medium", "senior": "medium"}   # the least level a proof needs
MAX_MUST = 20

Concept = dict[str, Any]


@lru_cache(maxsize=1)
def _data() -> dict[str, Any]:
    return json.loads(Path(__file__).with_name("concepts.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def all_concepts() -> dict[str, Concept]:
    """id → concept, in the order of the map."""
    return {c["id"]: c for c in _data()["concepts"]}


@lru_cache(maxsize=1)
def areas() -> dict[str, str]:
    return {a["id"]: a["label"] for a in _data()["areas"]}


def label(concept: str) -> str:
    known = all_concepts().get(concept)
    return known["label"] if known else concept


def is_people(concept: str) -> bool:
    return all_concepts()[concept]["area"] == "people"


def job_needs(role: str, level: str = "mid") -> dict[str, list[str]]:
    """concept → families this job needs at this level, most important concepts first."""
    needs = _data()["jobs"].get(role) or _data()["jobs"]["other"]
    out = {}
    for concept, families in needs.items():
        if families == [STORY]:
            out[concept] = [STORY]
        elif level == "junior":
            # A junior explains and builds. A concept that is only repaired or run in the job is explained.
            out[concept] = [f for f in ("explain", "build") if f == "explain" or f in families][:2]
        else:
            out[concept] = list(families[:2] if level == "mid" else families)
    return out


@lru_cache(maxsize=1)
def _patterns() -> list[tuple[str, re.Pattern[str]]]:
    return [(c["id"], re.compile(r"(?<![a-z0-9])(?:" + "|".join(c["words"]) + ")", re.I)) for c in all_concepts().values()]


@lru_cache(maxsize=4096)
def find(text: str) -> Optional[str]:
    """The concept a skill name or a short line is about: the longest match wins, then the first in the map."""
    text = (text or "").strip()
    if not text:
        return None
    if text in all_concepts():
        return text
    low = text.casefold()
    for c in all_concepts().values():
        if c["label"].casefold() == low:
            return c["id"]
    best, size = None, 0
    for concept, pattern in _patterns():
        for match in pattern.finditer(text):
            if len(match[0]) > size:
                best, size = concept, len(match[0])
    return best


def find_all(text: str) -> list[str]:
    """Every concept a longer text (a job description) talks about, most often named first."""
    counts = {concept: len(pattern.findall(text or "")) for concept, pattern in _patterns()}
    order = list(counts)
    return sorted((c for c, n in counts.items() if n), key=lambda c: (-counts[c], order.index(c)))


def below(concept: str) -> list[str]:
    return list(all_concepts()[concept]["needs"])


def in_order(concepts: Iterable[str]) -> list[str]:
    """The same concepts, each one after those it builds on; otherwise the given order stays."""
    wanted, out = list(dict.fromkeys(concepts)), []

    def add(concept: str) -> None:
        if concept in out:
            return
        for need in below(concept):
            if need in wanted:
                add(need)
        out.append(concept)

    for concept in wanted:
        add(concept)
    return out


# ── coding, SQL and design topics ────────────────────────────────────────────
CODING_CONCEPT = {
    "arrays": "arrays-hashing", "strings": "python-basics", "hashing": "arrays-hashing", "two_pointers": "pointers-windows",
    "sliding_window": "pointers-windows", "stack_queue": "stacks-queues", "linked_lists": "linked-lists", "trees": "trees",
    "graphs": "graphs", "heaps": "heaps-sorting", "sorting": "heaps-sorting", "binary_search": "binary-search",
    "dynamic_programming": "dynamic-programming", "backtracking": "backtracking", "greedy": "greedy-intervals",
    "intervals": "greedy-intervals", "data_structure_design": "classes-structures", "simulation": "python-basics",
    "maths_metrics": "maths-bits", "sql": "sql-basics",
}
PRACTICE_CONCEPT = {   # pages of Coding practice and SQL practice
    "arrays": "arrays-hashing", "strings": "python-basics", "loops": "python-basics", "data": "arrays-hashing",
    "two-pointers": "pointers-windows", "binary-search": "binary-search", "sorting": "heaps-sorting", "linked-list": "linked-lists",
    "stacks-queues": "stacks-queues", "trees": "trees", "graphs": "graphs", "heaps": "heaps-sorting", "greedy": "greedy-intervals",
    "dp": "dynamic-programming", "backtracking": "backtracking", "bits-math": "maths-bits", "oop": "classes-structures",
    "sql-basics": "sql-basics", "sql-case": "sql-basics", "sql-aggregation": "sql-groups", "sql-analytics": "sql-groups",
    "sql-joins": "sql-joins", "sql-sets": "sql-joins", "sql-subqueries": "sql-subqueries", "sql-cte": "sql-subqueries",
    "sql-ranking": "sql-windows", "sql-running": "sql-windows", "sql-dates": "sql-dates-text", "sql-strings": "sql-dates-text",
}
DESIGN_CONCEPT = {   # pages of System design practice
    "design-basics": "needs-estimates", "design-data": "shards-copies", "design-reliability": "failures", "design-cases": "scaling-out",
    "design-social": "scaling-out", "design-orders": "consistency", "design-apps": "scaling-out", "design-infra": "load-limits",
    "llm-basics": "tokens", "llm-rag": "grounding", "llm-agents": "loops-stopping", "llm-production": "response-time",
    "design-ml": "feature-pipelines", "voice-ai": "voice-ai",
}


def of_page(topic: str) -> Optional[str]:
    """The concept of a practice, SQL or design page."""
    return PRACTICE_CONCEPT.get(topic) or DESIGN_CONCEPT.get(topic)


def lessons(concept: str) -> list[dict[str, str]]:
    """The pages to read about a concept."""
    out = []
    for page in all_concepts()[concept]["lessons"]:
        path = f"/sql-practice/{page}" if page.startswith("sql-") else f"/practice/{page}" if page in PRACTICE_CONCEPT else f"/design-practice/{page}"
        out.append({"page": page, "path": path})
    return out
