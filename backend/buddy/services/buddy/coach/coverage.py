"""The coverage map: which questions exist for each concept, family and level, what is missing for a job, and what one
person has not heard yet. It reads the question banks; no model, and the database only when a user id is given."""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache
from typing import Any, Collection, Iterator, Optional, Union

from buddy.services.buddy.coach import concepts

FINE = 2                                 # questions that are enough for one place: 0 = gap, 1 = thin
NEEDED_LEVELS = {"junior": ("easy", "medium"), "mid": ("medium",), "senior": ("medium", "hard")}
# The first 40 behaviour questions, sorted by hand. Questions without a people concept (small details, private data)
# are not here. Newer records name their concept themselves.
BEHAVIOUR_CONCEPT = {f"beh:{ref}": concept for concept, refs in {
    "ownership": "easy-2 medium-9 medium-12 hard-2 hard-5",
    "conflict": "easy-13 medium-7 hard-7",
    "convincing": "easy-14 medium-6 medium-8 hard-8 hard-10 hard-13",
    "learning-failure": "easy-6 easy-9 medium-2 medium-11 medium-13 hard-12",
    "pressure": "easy-5 medium-4 medium-5 medium-10 hard-4",
    "unclear-problems": "easy-4 medium-3 hard-3 hard-9 hard-11",
    "customers": "easy-1 medium-1 hard-1",
    "explaining-simply": "easy-8 hard-6",
}.items() for ref in refs.split()}

# Most problems are "arrays" or "strings" too, so the special topic says what a problem is really about.
_WIDE = ("arrays", "strings", "hashing", "sorting", "simulation", "maths_metrics")
# What a SQL solution uses, the most special part first.
_SQL = (("sql-windows", r"\bOVER\s*\("), ("sql-subqueries", r"\bWITH\s+\w+\s*(?:\(|AS\b)|\(\s*SELECT\b"),
        ("sql-joins", r"\bJOIN\b"), ("sql-groups", r"\bGROUP BY\b"))

Place = tuple[str, str, str]             # concept, family, level
_cache: list[Any] = [None, {}]           # the bank the index was made from, and the index


def behaviour_concept(record: dict[str, Any]) -> Optional[str]:
    return record.get("concept") or BEHAVIOUR_CONCEPT.get(f"beh:{record['id']}")


@lru_cache(maxsize=None)
def problem_concept(problem_id: str) -> Optional[str]:
    """The concept a coding or SQL problem proves (always the family "build"), or None for an unknown id."""
    from buddy.services.buddy.blueprint import coding_bank

    problem = coding_bank.get(problem_id)
    if not problem:
        return None
    topics = coding_bank._topics(problem)
    if topics == ("sql",):
        query = problem["reference_solution"]["python"]
        return next((concept for concept, pattern in _SQL if re.search(pattern, query)), "sql-basics")   # the keywords are in capitals
    known = [t for t in topics if t in concepts.CODING_CONCEPT]
    main = next((t for t in known if t not in _WIDE), known[0] if known else "")
    return concepts.CODING_CONCEPT.get(main)


def _records() -> Iterator[tuple[str, Place, str]]:
    """(ref, place, label) of every question that belongs to a concept. Problems and design questions prove "build"."""
    from buddy.services.buddy.blueprint import coding_bank, design_bank, talk_bank

    notes = talk_bank.labels()
    for name, kind in (("skills", "skill"), ("behaviour", "beh")):
        usable = {r["id"] for r in talk_bank._bank(name)}   # knows which file a record is from
        for r in talk_bank.every_record(name):
            concept = r.get("concept") if name == "skills" else behaviour_concept(r)
            label = notes.get(r["id"], {}).get("label") or ("first" if r["id"] in usable else "draft")
            if concept in concepts.all_concepts():
                family = concepts.STORY if concepts.is_people(concept) else r["family"]
                yield f"{kind}:{r['id']}", (concept, family, r["difficulty"]), label
    for problem, level, _ in coding_bank._pool():
        if concept := problem_concept(problem["id"]):
            yield problem["id"], (concept, "build", level), "first"
    for question in design_bank._index():
        if concept := concepts.DESIGN_CONCEPT.get(question["topic"]):
            yield f"design:{question['id']}", (concept, "build", question["difficulty"]), "first"


def _usable(label: str) -> bool:
    from buddy.services.buddy.blueprint import talk_bank

    return label == "first" or label in talk_bank.USABLE


def _index() -> dict[str, list[tuple[str, str, str]]]:
    """concept → (ref, family, level) of the questions an interview may use. Made again after `talk_bank.reload()`."""
    from buddy.services.buddy.blueprint import talk_bank

    bank = talk_bank._bank("skills")
    if _cache[0] is not bank:
        found: dict[str, list[tuple[str, str, str]]] = {}
        for ref, (concept, family, level), label in _records():
            if _usable(label):
                found.setdefault(concept, []).append((ref, family, level))
        _cache[:] = [bank, found]
    return _cache[1]


# ── the map ──────────────────────────────────────────────────────────────────
def table() -> dict[str, Any]:
    """{"concepts": [{id, label, area, families: {family: {level: {"usable": n, "labels": {label: n}}}}}], "gaps": {role: [...]},
    "total": {label: n}}. Labels: first (from before the factory), checked, live, draft, retired. Only places with a
    question are listed."""
    places: dict[Place, Counter[str]] = {}
    for _, place, label in _records():
        places.setdefault(place, Counter())[label] += 1
    rows = []
    for concept, record in concepts.all_concepts().items():
        families: dict[str, dict[str, Any]] = {}
        for family in (*concepts.FAMILIES, concepts.STORY):
            for level in concepts.LEVELS:
                if labels := places.get((concept, family, level)):
                    families.setdefault(family, {})[level] = {"usable": _count(labels), "labels": dict(labels)}
        rows.append({"id": concept, "label": record["label"], "area": record["area"], "families": families})
    from buddy.services.buddy.blueprint import rules

    return {"concepts": rows, "gaps": {role: gaps(role) for role in rules.ROLES}, "total": dict(sum(places.values(), Counter()))}


def _count(labels: dict[str, int]) -> int:
    return sum(n for label, n in labels.items() if _usable(label))


def gaps(role: str, level: str = "senior") -> list[dict[str, Any]]:
    """The places this job needs with fewer than two questions: empty ones first, then by importance for the job."""
    have = Counter((concept, family, hard) for concept, found in _index().items() for _, family, hard in found)
    needed = [(concept, family, hard) for concept, families in concepts.job_needs(role, level).items() for family in families
              for hard in NEEDED_LEVELS.get(level, ("medium",))]
    out = [{"concept": place[0], "label": concepts.label(place[0]), "family": place[1], "level": place[2], "count": have[place],
            "kind": "thin" if have[place] else "gap"} for place in needed if have[place] < FINE]
    return sorted(out, key=lambda place: place["count"])


# ── one person ───────────────────────────────────────────────────────────────
def unseen(user_id_or_refs: Union[int, Collection[str]], concept: str, family: Optional[str] = None,
           level: Optional[str] = None) -> int:
    """How many usable questions this person has not had. Give the set of refs when asking about many concepts: a user id
    reads the database each time."""
    if isinstance(user_id_or_refs, int):
        from buddy.services.buddy.coach import store

        user_id_or_refs = store.seen_refs(user_id_or_refs)
    from buddy.services.buddy.blueprint import coding_bank

    seen = set(user_id_or_refs)
    seen |= {f"blind:{coding_bank.TWINS[ref]}" for ref in seen if ref in coding_bank.TWINS}   # the same task under two names
    return sum(ref not in seen for ref, f, hard in _index().get(concept, ()) if family in (None, "", f) and level in (None, "", hard))
