"""The questions of Design practice, and small helpers for a spoken interview.

`load_question` and `build_plan` read the page of a question (the content the page shows) and cut it into parts, so Buddy
knows what a good answer contains without a model. blueprint/design_bank.py makes the questions of an interview from them.
`spoken_request` hears what somebody asks for in plain words ("give me a hint"), and `_call` is one call to the model.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel

from buddy.errors import NotFoundError
from buddy.services.buddy.brain.conversation_guard import words

MAX_DEEP_DIVES = 3
TOPICS_DIR = Path(__file__).resolve().parents[4] / "frontend" / "src" / "pages" / "design" / "topics"
_QUESTION_ID = re.compile(r"([a-z]+(?:-[a-z]+)*)-([1-9]\d{0,2})")


# ── the question ─────────────────────────────────────────────────────────────
@lru_cache(maxsize=64)
def _read_topic(path: str, _changed: int) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_question(question_id: str) -> dict:
    """`<topicId>-<n>`, as the pages number them (design/content.ts)."""
    match = _QUESTION_ID.fullmatch(question_id)
    if match and match[1] != "index":
        path = TOPICS_DIR / f"{match[1]}.json"
        try:
            questions = _read_topic(str(path), path.stat().st_mtime_ns)
            return questions[int(match[2]) - 1]
        except (OSError, IndexError):
            pass
    raise NotFoundError("This design question was not found.")


def patient_endpointing(waits: dict) -> dict:
    """Longer pauses than in other interviews: a design answer is long, and the
    candidate thinks between two sentences of it."""
    least = {"completeQuietMs": 2500, "trailingQuietMs": 4500, "micOnlyQuietMs": 3500, "transcribedQuietMs": 2800}
    return {**waits, **{name: max(waits.get(name) or 0, ms) for name, ms in least.items()}}


def _plain(text: str) -> str:
    """Spoken text and prompts have no use for the pages' `code` and *bold* marks."""
    return re.sub(r"[`*]", "", text).strip()


def _block_text(block: dict) -> str:
    if block["t"] == "table":
        return " ".join("; ".join(row) + "." for row in block["rows"])
    content = block.get("x", "")
    return " ".join(content) if isinstance(content, list) else str(content)


def _part(kind: str, label: str, question: str, points: list[str], notes: str = "") -> dict:
    return {
        "kind": kind, "label": label, "question": _plain(question),
        "points": [_plain(point) for point in points], "notes": _plain(notes)[:3500],
    }


def build_plan(question: dict) -> dict:
    steps = " ".join(
        f"{step['title']}: " + " ".join(_block_text(block) for block in step["blocks"]) for step in question.get("steps") or []
    )
    notes = f"{steps} In short: {question['say']} Common mistake: {question['watch']}"
    if not question.get("steps"):
        parts = [_part("answer", "Your answer", question["ask"], question["points"], notes)]
        if question.get("next"):
            parts.append(_part("extra", "Follow-up question", question["next"], [], notes))
    else:
        parts = [_part(
            "ask", "Questions to ask first",
            f"{question['ask']} Before you design anything, what would you ask me?",
            [f"Asks: {ask} (your answer: {answer})" for ask, answer in question.get("clear") or []],
            f"Numbers to give if asked: "
            + "; ".join(f"{n['label']} = {n['calc']} = {n['value']}" for n in question.get("nums") or []),
        )]
        if question.get("nums"):
            parts.append(_part(
                "numbers", "The numbers",
                "Now the size of it. Which numbers would you work out first, and roughly what do you get?",
                [f"{n['label']}: {n['calc']} = {n['value']}" for n in question["nums"]],
            ))
        parts.append(_part(
            "design", "The design",
            "Now walk me through your design. What are the main parts, and what happens step by step?",
            question["points"], notes,
        ))
        for number, (ask, answer) in enumerate((question.get("qa") or [])[:MAX_DEEP_DIVES], 1):
            parts.append(_part("deep", f"Deeper question {number}", ask, [answer], f"In short: {question['say']}"))
    return {"design": True, "title": question["title"], "hint": _plain(question["hint"]), "stages": parts}


# What the candidate asks for in plain words. Short utterances only: "let me
# explain why" or "we wait for the queue" inside an answer is not a request.
_WANTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("wait", re.compile(
        r"\b(?:give me|i need) (?:a|one|some|another|a few|two) (?:more )?(?:moments?|seconds?|secs?|minutes?|time)\b"
        r"|\blet me think\b|\b(?:one|just a) (?:moment|second|sec|minute)\b|\bhold on\b", re.I)),
    ("finish", re.compile(
        r"\b(?:finish|end|stop) (?:the|this|our) (?:interview|practice|session)\b|\blet'?s (?:stop|finish|end) (?:here|now|it)\b", re.I)),
    ("next", re.compile(
        r"\b(?:skip (?:this|that|it|the question)|move on|next (?:question|part|one),? please|go to the next)\b", re.I)),
    ("repeat", re.compile(
        r"\b(?:repeat (?:that|the question|it|please)|say (?:that|it) again|what was the question)\b", re.I)),
    ("teach", re.compile(
        r"\b(?:teach me|^explain (?:it|this|that|the)|(?:can|could|would) you (?:please )?(?:explain|teach)|explain (?:it |this |that )?to me"
        r"|please explain|tell me the answer|what(?:'s| is) the (?:right |correct |best )?answer)\b", re.I)),
    ("hint", re.compile(r"\b(?:hint|clue)\b|\b(?:i'?m|i am) (?:\w+ )?stuck\b|(?:^|\b(?:please|can you|could you) )help me\b|\bi need (?:some |your )?help\b", re.I)),
)
_REQUEST_MAX_WORDS = 25


def spoken_request(text: str) -> Optional[str]:
    if len(words(text)) > _REQUEST_MAX_WORDS:
        return None
    return next((name for name, pattern in _WANTS if pattern.search(text)), None)


def _with_fields(system: str, model: type[BaseModel]) -> str:
    return f"{system}\nReturn only a JSON object with these fields: {', '.join(model.model_json_schema()['properties'])}."


def _call(session_id: str, call_type: str, model: type[BaseModel], system: str, user: str, max_tokens: int) -> Any:
    from buddy.container import Container
    from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
    from buddy.services.buddy.brain.json_repair import extract_json

    result = Container.get(BrainLlmClient).call(BrainCallArgs(
        model=None, sessionId=session_id, callType=call_type, maxTokens=max_tokens, temperature=0.2, expectJson=True,
        jsonSchema=model.model_json_schema(), system=_with_fields(system, model),
        user=user,
    ))
    return model.model_validate_json(extract_json(result.text))


def _stage_number(prompt_id: Optional[str]) -> Optional[int]:
    match = re.match(r"brain_practice_(\d+)_", prompt_id or "")
    return int(match[1]) if match else None
