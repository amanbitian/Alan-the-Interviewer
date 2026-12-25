"""Case stories: one story, three true causes. Each cause becomes a full case of the case bank.

The situation and the first question about the approach are the same for all three causes, because nobody can know the
cause yet. The facts, the details, the surprise and the decision depend on it.

    python -m buddy.services.buddy.questions.stories <story file> [...]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from buddy.services.buddy.blueprint import rules
from buddy.services.buddy.questions import quality

Story = dict[str, Any]
CAUSES = ("a", "b", "c")
_SUM = re.compile(r"(?:round|[\d\s.,+*/()-])+")


def numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", text)}


def expand(story: Story) -> list[dict[str, Any]]:
    """The three cases of one story, in the format of banks/cases.json."""
    cases = []
    for letter, cause in zip(CAUSES, story["causes"]):
        cases.append({
            "id": f"{story['id']}-{letter}", "story": story["id"], "cause": cause["cause"], "type": story["type"],
            "difficulty": story["difficulty"], "title": story["title"], "facts": [*story["facts"], *cause["facts"]],
            "checks": cause["checks"], "assumed": cause.get("assumed", []), "tests": cause["tests"],
            **({"conflict": cause["conflict"]} if "conflict" in cause else {}),
            "parts": {
                "situation": {"question": story["question"], **story["situation"]}, "approach": story["approach"],
                **{part: cause[part] for part in ("details", "twist", "decision")},
            },
        })
    return cases


def case_problems(case: dict[str, Any]) -> list[str]:
    out, known = [], set()
    facts = case["facts"]
    if not 6 <= len(facts) <= 12:
        out.append(f"needs 6 to 12 facts and has {len(facts)}")
    for fact in facts:
        if fact["ask"].count("?") != 1 or "?" in fact["answer"] or len(fact["answer"].split()) > 45:
            out.append(f"fact must be one question with an answer of at most 45 words: {fact['ask']}")
        if found := re.search(r"[*#_<>()|/=+$%\"]", fact["answer"]):
            out.append(f"symbol {found[0]!r} in a fact: {fact['answer'][:60]}")
    if len(case["checks"]) < 2:
        out.append("needs at least two sums in checks")
    for check in case["checks"]:
        left, _, right = check.rpartition(" = ")
        if not _SUM.fullmatch(left):
            out.append(f"check may only hold digits and signs: {check}")
            continue
        if abs(eval(left) - float(right)) > 0.051:  # noqa: S307 - only digits and signs, checked above
            out.append(f"wrong sum: {check}")
        known |= numbers(left) | {abs(float(right))}
    known |= {n for text in [*(f"{f['ask']} {f['answer']}" for f in facts), *(p["question"] for p in case["parts"].values()), *case["assumed"]]
              for n in numbers(text)}
    situation = case["parts"]["situation"]["question"]
    for name, part in case["parts"].items():
        out += [f"{name}: {problem}" for problem in quality.spoken(part, case["difficulty"], 75, situation)]
        for text in quality._texts(part):
            if extra := numbers(text) - known:
                out.append(f"{name}: number {sorted(extra)} is not in the facts or checks: {text[:70]}")
    if ("conflict" in case) != (case["difficulty"] == "hard"):
        out.append("a hard case names two facts that don't agree (conflict: [n, m]), the others don't")
    elif "conflict" in case and not all(1 <= n <= len(facts) for n in case["conflict"]):
        out.append("conflict points to a fact that isn't there")
    if set(case["tests"]) != {"right", "wrong", "jump"} or not all(len(t.split()) >= 20 for t in case["tests"].values()):
        out.append("needs three test answers of at least 20 words: right, wrong, jump")
    return out


def problems(story: Story) -> list[str]:
    out = []
    if story["type"] not in rules.CASE_TYPES or story["difficulty"] not in rules.DIFFICULTIES:
        return ["unknown type or difficulty"]
    if len(story["causes"]) != 3 or len({c["cause"] for c in story["causes"]}) != 3:
        return ["needs three different causes"]
    for case in expand(story):
        out += [f"{case['id']} {problem}" for problem in case_problems(case)]
    return list(dict.fromkeys(out))


def main(paths: list[str]) -> int:
    bad = 0
    for path in paths:
        stories = json.loads(Path(path).read_text(encoding="utf-8"))
        for story in stories:
            try:
                found = problems(story)
            except (KeyError, TypeError, ValueError, SyntaxError) as err:
                found = [f"{type(err).__name__}: {err}"]
            for problem in found:
                bad += 1
                print(f"{story.get('id')}: {problem}")
        print(f"{path}: {len(stories)} stories, {bad} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
