"""The checks every written question must pass. Code only; the model's part is in `factory.py`.

    python -m buddy.services.buddy.questions.quality <bank file> [...]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from buddy.services.buddy.blueprint import checks, rules
from buddy.services.buddy.coach import concepts

Record = dict[str, Any]
MAX_SPOKEN = 45                      # words of a skill question
SYMBOLS = re.compile(r"[*#_<>{}\[\]()|/\\=+$%&\"“”–—;`~]|\s-|\d-\d|\.\.")
# Words that say nothing about the answer, so a follow-up may share them with its point.
_EMPTY = set("""what which would your does this that more from them they with when have been tell could about first make need know
want people there their these those then than will were also into only some such each other very much many like same thing things
where while after before between whom whose says said used uses give gives take takes gets sees look looks find finds asks still
even just both most over here might should something anything everything someone somebody anybody everybody without under well good
better best work works working real really happen happens happened made means done doing goes going come comes back long right part
parts ways names tells keep keeps kept show shows instead place second three number numbers week month next main clear clearly
change changes changed today day time""".split())
# A question may not tell people what they did in the past, unless a fact says so.
PAST = re.compile(
    r"\b(?:you|you've|you have) (?:recently |once |previously |already |just )?(?:built|developed|created|designed|led|managed|implemented|launched|shipped|"
    r"deployed|trained|wrote|migrated|worked (?:on|at|with|in)|used|ran|owned|introduced|optimi[sz]ed|improved|reduced|handled|joined|were responsible)\b"
    r"|\bwhen you (?:worked|were|built|used|led|joined)\b|\byour (?:previous|last|former|past|old) (?:job|role|company|employer|team|project|work)\b"
    r"|\byour (?:own )?(?:experience|time) (?:with|in|at|as)\b|\byour work at\b", re.I)
_SUPPOSED = re.compile(r"\b(?:suppose|imagine|let's say|say that|assume|picture this|think of)\b", re.I)


def telling(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{4,}", text.lower().replace("'", "")) if w not in _EMPTY}


def gives_away(question: str, point: str, probe: str) -> set[str]:
    """Words of the point that the follow-up says and the question did not."""
    return (telling(point) - telling(question)) & telling(probe)


def _texts(record: Record) -> list[str]:
    return [record.get("question") or "", *([record["notes"]] if record.get("notes") else []), *(record.get("examples") or {}).values(),
            *(p[k] for p in record.get("points") or [] for k in ("point", "probe")),
            *(m[k] for m in record.get("mistakes") or [] for k in ("says", "ask")), *(record.get("otherWays") or [])]


def spoken(record: Record, difficulty: str, limit: int = rules.MAX_QUESTION_WORDS, context: str = "") -> list[str]:
    """Problems of one spoken question with its points and examples."""
    out, question, points = list(checks._text_problems(record["question"])), record["question"], record["points"]
    if len(question.split()) > limit:
        out.append(f"question has more than {limit} words")
    if len(points) != rules.POINTS[difficulty]:
        out.append(f"needs {rules.POINTS[difficulty]} points and has {len(points)}")
    sizes = [len(record["examples"].get(k, "").split()) for k in ("weak", "good", "excellent")]
    if not (2 <= sizes[0] < sizes[2] and 2 <= sizes[1] < sizes[2]):
        out.append("examples must be there, and excellent must be the longest")
    for p in points:
        if p["probe"].count("?") != 1 or not p["probe"].endswith("?") or len(p["probe"].split()) > 30:
            out.append(f"follow-up must be one question of at most 30 words: {p['probe']}")
        if given := gives_away(f"{context} {question}", p["point"], p["probe"]):
            out.append(f"follow-up gives the point away ({', '.join(sorted(given))}): {p['probe']}")
    if len({p["probe"] for p in points}) != len(points):
        out.append("the same follow-up twice")
    for text in _texts(record):
        if not text or text != text.strip():
            out.append(f"empty text or spaces at the end: {text!r}")
        elif found := SYMBOLS.search(text):
            out.append(f"symbol {found[0]!r} can't be spoken: {text[:70]}")
        elif checks._UNSAFE.search(text):
            out.append(f"personal topic: {text[:70]}")
    return out


def invented_past(question: str) -> str:
    """The words that claim a past, or ''. "Suppose you built..." is a situation, not a claim."""
    for sentence in re.split(r"(?<=[.!?])\s+", question or ""):
        found = PAST.search(sentence)
        if found and not _SUPPOSED.search(question):
            # "How have you used it?" and "Tell me about a time..." ask; they don't claim.
            before = sentence[: found.start()].lower()
            if re.search(r"\b(?:have|did|if|whether|a time|something|anything|a problem|one)\b[^.]*$", before):
                continue
            return found[0]
    return ""


def skill_problems(record: Record) -> list[str]:
    """A skill question of the concept map."""
    out = []
    if record["concept"] not in concepts.all_concepts():
        out.append(f"unknown concept {record['concept']}")
    if record["family"] not in concepts.FAMILIES or record["difficulty"] not in rules.DIFFICULTIES:
        return [*out, "unknown family or difficulty"]
    out += spoken(record, record["difficulty"], MAX_SPOKEN)
    if past := invented_past(record["question"]):
        out.append(f"claims a past: {past}")
    core = sum(bool(p.get("core")) for p in record["points"])
    if not 1 <= core <= 3:
        out.append("one to three points must be core")
    if not 1 <= len(record.get("mistakes") or []) <= 2 or any(m["ask"].count("?") != 1 for m in record.get("mistakes") or []):
        out.append("one or two common mistakes, each with one question")
    tests = record.get("tests") or {}
    for name in ("wrong", "half", "short"):
        if not tests.get(name):
            out.append(f"test answer {name} is missing")
    if tests.get("short") and not 18 <= len(tests["short"].split()) <= 45:
        out.append(f"the short expert answer needs 18 to 45 words, it has {len(tests['short'].split())}")
    if tests.get("wrong") and len(tests["wrong"].split()) < 25:
        out.append("the confident wrong answer needs at least 25 words")
    if not 45 <= len(record["examples"].get("excellent", "").split()) <= 130:
        out.append("the excellent answer needs 45 to 130 words")
    return out


def repeats(records: list[Record]) -> list[str]:
    out = []
    for i, a in enumerate(records):
        out += [f"{a['id']} is close to {b['id']}" for b in records[:i] if checks.is_repeat(a["question"], b["question"]) or a["id"] == b["id"]]
    return out


def main(paths: list[str]) -> int:
    bad = 0
    for path in paths:
        records = json.loads(Path(path).read_text(encoding="utf-8"))
        for record in records:
            for problem in skill_problems(record):
                bad += 1
                print(f"{record.get('id')}: {problem}")
        for problem in repeats(records):
            bad += 1
            print(problem)
        print(f"{path}: {len(records)} questions, {bad} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
