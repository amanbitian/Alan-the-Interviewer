"""The written questions for case study, behaviour and skills. Pure code, no model.

The texts are in `banks/*.json`, written and checked by hand. A case is spoken in
five parts that belong together, so `pick_case` returns five stages with one group.
"""
from __future__ import annotations

import json
import random
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Collection, Optional

from buddy.services.buddy.blueprint import checks, rules

Stage = dict[str, Any]
BANKS = Path(__file__).with_name("banks")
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


@lru_cache(maxsize=None)
def _bank(name: str) -> list[dict[str, Any]]:
    return json.loads((BANKS / f"{name}.json").read_text(encoding="utf-8"))


def _stage(kind: str, record: dict[str, Any], *, section: str, skill: str, minutes: int, text: Optional[dict[str, Any]] = None,
           part: str = "") -> Stage:
    """`text` = where the words are. A case keeps them in its parts, the others in the record itself."""
    text, ref, difficulty = text or record, f"{kind}:{record['id']}", record["difficulty"]
    return {
        "id": f"{ref}:{part}" if part else ref, "group": ref, "part": part, "section": section, "difficulty": difficulty,
        "minutes": minutes, "skill": skill, "mustHave": False, "question": text["question"],
        "points": [dict(point) for point in text["points"]], "examples": dict(text["examples"]),
        "facts": [dict(fact) for fact in record.get("facts", [])], "notes": text["notes"] or f"A very good answer: {text['examples']['excellent']}",
        "maxFollowups": rules.MAX_FOLLOWUPS[difficulty], "source": {"type": "bank", "ref": ref}, "payload": {},
    }


def _draw(rng: random.Random, kind: str, records: list[dict[str, Any]], exclude: Collection[str]) -> Optional[dict[str, Any]]:
    left = [record for record in records if f"{kind}:{record['id']}" not in exclude]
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
        stage["payload"] = {"title": case["title"]}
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
    records = [r for r in _bank("skills") if (r["role"], r["difficulty"]) == (role, difficulty)]
    if skill is not None:
        wanted = checks.rare_words(skill)
        records = [r for r in records if r["skill"] == skill] or [r for r in records if wanted and wanted <= checks.rare_words(r["skill"])]
    record = _draw(rng, "skill", records, exclude)
    return _stage("skill", record, section="skills", skill=record["skill"], minutes=TALK_MINUTES[difficulty]) if record else None


def skill_counts(role: str) -> dict[str, dict[str, int]]:
    return _counts([r for r in _bank("skills") if r["role"] == role], "skill")
