"""The written questions for case study, behaviour and skills. Pure code, no model.

The texts are in `banks/*.json`, written and checked by hand. A case is spoken in
five parts that belong together, so `pick_case` returns five stages with one group.

New questions are in files of their own (`skills_*.json`, `stories_*.json`, `behaviour_*.json`). They are
used only after `questions/factory.py` has checked them with test answers and written the result to
`banks/labels.json`. A question marked "retired" there is never used again, whatever file it is in.
"""
from __future__ import annotations

import json
import random
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Collection, Iterable, Optional

from buddy.services.buddy.blueprint import checks, rules
from buddy.services.buddy.coach import concepts

Stage = dict[str, Any]
BANKS = Path(__file__).with_name("banks")
USABLE = ("checked", "live")     # labels that let a new question into an interview
# Part of a case → minutes. The first one is the situation (2) and the candidate's questions (3).
CASE_PARTS = {"situation": 5, "approach": 5, "details": 5, "twist": 3, "decision": 2}
TALK_MINUTES = {"easy": 4, "medium": 5, "hard": 6}

# How Buddy handles the fact sheet. This is what makes a case easy, medium or hard.
_FACT_RULES = {
    "easy": "Give every fact on the sheet freely, also when the candidate asks in a general way.",
    "medium": "Give a fact only when the candidate asks for it. If something important was not asked, do not say so.",
    "hard": "Give a fact only when the candidate asks for it. The goal is not clear, and two facts do not agree. "
            "Never point that out first. If the candidate sees it, confirm it.",
}
_NO_FACT = "If the sheet has no answer, say that nobody knows it and ask what the candidate would assume."


def _read(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


_write = threading.Lock()


@lru_cache(maxsize=None)
def labels() -> dict[str, dict[str, Any]]:
    """question id → {"label": "checked" | "draft" | "retired" | ..., "version", "results"}."""
    path = BANKS / "labels.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _new(name: str) -> list[dict[str, Any]]:
    """The records of the newer files, checked or not."""
    if name == "cases":
        from buddy.services.buddy.questions.stories import expand

        return [case for path in sorted(BANKS.glob("stories_*.json")) for story in _read(path) for case in expand(story)]
    records = [record for path in sorted(BANKS.glob(f"{name}_*.json")) for record in _read(path)]
    if name == "skills":
        roles = _roles()
        records = [{**r, "role": "", "roles": roles.get(r["concept"], []), "skill": concepts.label(r["concept"])} for r in records]
    return records


def _roles() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for role in rules.ROLES:
        for concept in concepts.job_needs(role):
            found.setdefault(concept, []).append(role)
    return found


@lru_cache(maxsize=None)
def every_record(name: str) -> list[dict[str, Any]]:
    """All records of a bank ("cases", "behaviour" or "skills"), also those that no interview may use yet."""
    old = _read(BANKS / f"{name}.json")
    if name == "skills":
        # A job without questions of its own gets those about the concepts it needs.
        own, needs = {r["role"] for r in old}, _roles()
        old = [{**r, "roles": [r["role"], *(role for role in needs.get(r.get("concept"), []) if role not in own)]} for r in old]
    return [*old, *_new(name)]


@lru_cache(maxsize=None)
def _bank(name: str) -> list[dict[str, Any]]:
    """The records an interview may use: everything checked, and the first 190 questions until a check says otherwise."""
    first = {record["id"] for record in _read(BANKS / f"{name}.json")}
    state = {record["id"]: labels().get(record["id"], {}).get("label", "") for record in every_record(name)}
    return [r for r in every_record(name) if state[r["id"]] in USABLE or (r["id"] in first and state[r["id"]] not in ("retired", "draft"))]


def set_label(question_id: str, label: str, note: str = "") -> None:
    """A person's decision about one question. It counts from the next interview on."""
    with _write:
        path = BANKS / "labels.json"
        marks = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        marks[question_id] = {**marks.get(question_id, {}), "label": label, **({"note": note} if note else {})}
        path.write_text(json.dumps(marks, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        reload()


def reload() -> None:
    """Read the files again, after new questions were checked."""
    for cached in (labels, every_record, _bank):
        cached.cache_clear()


def _stage(kind: str, record: dict[str, Any], *, section: str, skill: str, minutes: int, text: Optional[dict[str, Any]] = None,
           part: str = "") -> Stage:
    """`text` = where the words are. A case keeps them in its parts, the others in the record itself."""
    text, ref, difficulty = text or record, f"{kind}:{record['id']}", record["difficulty"]
    return {
        "id": f"{ref}:{part}" if part else ref, "group": ref, "part": part, "section": section, "difficulty": difficulty,
        "minutes": minutes, "skill": skill, "mustHave": False, "question": text["question"],
        "points": [dict(point) for point in text["points"]], "examples": dict(text["examples"]),
        "facts": [dict(fact) for fact in record.get("facts", [])], "notes": text["notes"] or f"A very good answer: {text['examples']['excellent']}",
        "maxFollowups": rules.MAX_FOLLOWUPS[difficulty], "source": {"type": "bank", "ref": ref},
        "payload": {key: record[key] for key in ("concept", "family", "mistakes", "otherWays") if record.get(key)},
    }


def _draw(rng: random.Random, kind: str, records: list[dict[str, Any]], exclude: Collection[str]) -> Optional[dict[str, Any]]:
    # The causes of one case story share their first question, so hearing one of them uses up the story.
    heard = {ref.rsplit("-", 1)[0] for ref in exclude if ref.startswith("case:")} if kind == "case" else set()
    left = [r for r in records if f"{kind}:{r['id']}" not in exclude and f"{kind}:{r.get('story')}" not in heard]
    return rng.choice(left) if left else None


def _counts(records: list[dict[str, Any]], key: str) -> dict[str, dict[str, int]]:
    found = Counter((record[key], record["difficulty"]) for record in records)
    return {name: {d: found[name, d] for d in rules.DIFFICULTIES} for name in dict.fromkeys(record[key] for record in records)}


# ── case study ───────────────────────────────────────────────────────────────
def pick_case(rng: random.Random, case_type: str, difficulty: str, exclude: Collection[str] = frozenset()) -> list[Stage]:
    """The five parts of one case, or [] when every case of this kind was used."""
    case = _draw(rng, "case", [c for c in _bank("cases") if (c["type"], c["difficulty"]) == (case_type, difficulty)], exclude)
    if not case:
        return []
    # Every part carries the fact sheet: a candidate may ask for a number at any time.
    stages = [
        _stage("case", case, section="case_study", skill=rules.CASE_TYPES[case_type], minutes=minutes, text=case["parts"][part], part=part)
        for part, minutes in CASE_PARTS.items()
    ]
    for stage in stages:
        stage["notes"] = f"{stage['notes']} {_FACT_RULES[difficulty]} {_NO_FACT}"
        stage["payload"] = {**stage["payload"], "title": case["title"]}
    return stages


def case_counts() -> dict[str, dict[str, int]]:
    return _counts(_bank("cases"), "type")


# ── behaviour ────────────────────────────────────────────────────────────────
def pick_behaviour(rng: random.Random, difficulty: str, value: Optional[str] = None, exclude: Collection[str] = frozenset()) -> Optional[Stage]:
    """`value` is a company value as the pack writes it. None means that no question is left for it."""
    records = [r for r in _bank("behaviour") if r["difficulty"] == difficulty and (value is None or value in r["values"])]
    record = _draw(rng, "beh", records, exclude)
    if not record:
        return None
    return _stage("beh", record, section="behaviour", skill=value or record["values"][0], minutes=TALK_MINUTES[difficulty])


def behaviour_counts() -> dict[str, dict[str, int]]:
    """value → questions. A question counts for each value that it can test."""
    records = _bank("behaviour")
    return _counts([{"value": value, "difficulty": r["difficulty"]} for r in records for value in r["values"]], "value")


# ── skills ───────────────────────────────────────────────────────────────────
def pick_skill(rng: random.Random, role: str, difficulty: str, skill: Optional[str] = None, exclude: Collection[str] = frozenset()) -> Optional[Stage]:
    """`skill` is a name from `skill_counts`, or a word from a job description that belongs to one ("Databases").
    None when the bank has nothing about it, so the caller never gets a question about something else."""
    records = [r for r in _bank("skills") if role in r["roles"] and r["difficulty"] == difficulty]
    if skill is not None:
        wanted = checks.rare_words(skill)
        records = [r for r in records if r["skill"] == skill] or [r for r in records if wanted and wanted <= checks.rare_words(r["skill"])]
    record = _draw(rng, "skill", records, exclude)
    return _stage("skill", record, section="skills", skill=record["skill"], minutes=TALK_MINUTES[difficulty]) if record else None


def pick_concept(rng: random.Random, role: str, concept: str, families: Iterable[str], difficulty: str,
                 exclude: Collection[str] = frozenset()) -> Optional[Stage]:
    """A question about one concept that was not heard before. The families the job needs come first, in their order,
    then the others. A question written for this job comes before one written for another."""
    order = [*families]
    records = [r for r in _bank("skills") if r.get("concept") == concept and r["difficulty"] == difficulty and f"skill:{r['id']}" not in exclude]
    if not records:
        return None
    rank = lambda r: (order.index(r["family"]) if r["family"] in order else len(order), role not in r["roles"])  # noqa: E731
    best = min(map(rank, records))
    record = rng.choice([r for r in records if rank(r) == best])
    return _stage("skill", record, section="skills", skill=record["skill"], minutes=TALK_MINUTES[difficulty])


def skill_counts(role: str) -> dict[str, dict[str, int]]:
    return _counts([r for r in _bank("skills") if role in r["roles"]], "skill")


def topics(role: str, level: str, difficulty: str) -> list[str]:
    """What an interview for this job can ask about at this difficulty, one name per concept. Must-haves of the job first."""
    names: dict[str, str] = {}
    for r in _bank("skills"):
        if r["difficulty"] == difficulty and r.get("concept"):
            if r["role"] == role or (r["concept"] not in names and role in r["roles"]):
                names[r["concept"]] = r["skill"]
    needs = list(concepts.job_needs(role, level))
    return [names[c] for c in sorted(names, key=lambda c: needs.index(c) if c in needs else len(needs))]
