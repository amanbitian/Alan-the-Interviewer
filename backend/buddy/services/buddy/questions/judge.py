"""Scores a written answer to one question with the interview's own scorer, outside an interview.

The question checks and the scorer test use this. It talks to the model server directly and sends several answers at once,
as many as BUDDY_CHECK_AT_ONCE says (2 when it isn't set). More only helps when the server was started with that many slots
(`--parallel`). Measured on the r9700 with Qwen 4: 4.0 seconds per answer with two slots, 2.9 with four, 2.3 with eight.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Optional

import httpx
from pydantic import BaseModel

from buddy.services.buddy.blueprint import rules, scoring

URL = os.environ.get("BUDDY_CHECK_URL", "http://127.0.0.1:8081/v1/chat/completions")
AT_ONCE = int(os.environ.get("BUDDY_CHECK_AT_ONCE", "2"))
THINKING_TOKENS = 6000
_client = httpx.Client(timeout=300)
_last_look = [0.0]
_look = threading.Lock()


def _let_interviews_go_first() -> None:
    """A person who talks to Buddy right now needs the same model. Looked up at most every ten seconds."""
    from buddy.services.buddy.blueprint import sessions

    with _look:
        if time.monotonic() - _last_look[0] > 10:
            sessions.wait_for_live("")
            _last_look[0] = time.monotonic()


def asker(*, thinking: bool = False, temperature: float = 0.2, seed: Optional[int] = None) -> Callable[..., Any]:
    """The same `ask` the interview gives to its scorer."""
    from buddy.services.buddy.brain.json_repair import extract_json

    def ask(model: type[BaseModel], call_type: str, system: str, user: str, max_tokens: int) -> Any:
        _let_interviews_go_first()
        schema = model.model_json_schema()
        body = {
            "model": "r9700", "temperature": temperature, "stream": False,
            "max_tokens": max_tokens + (THINKING_TOKENS if thinking else 0), "chat_template_kwargs": {"enable_thinking": thinking},
            "response_format": {"type": "json_schema", "json_schema": {"name": "out", "schema": schema}},
            "messages": [{"role": "system", "content": f"{system}\nReturn only a JSON object with these fields: {', '.join(schema['properties'])}."},
                         {"role": "user", "content": user}],
            **({} if seed is None else {"seed": seed}),
        }
        reply = _client.post(URL, json=body)
        reply.raise_for_status()
        return model.model_validate_json(extract_json(reply.json()["choices"][0]["message"]["content"]))

    return ask


def mini_plan(stage: dict) -> dict:
    """An interview with this one question."""
    section, difficulty = stage["section"], stage["difficulty"]
    return {
        "title": "Practice", "setup": {"mode": "practice", "role": "other", "level": "mid", "durationMinutes": 30, "difficulty": difficulty},
        "stages": [stage], "reserve": [],
        "frozen": {"sections": [{"section": section, "difficulty": difficulty, "minutes": stage["minutes"]}], "mustHaves": [],
                   "partWeights": dict(rules.PART_WEIGHTS), "hintCost": rules.HINT_COST, "explanationCost": rules.EXPLANATION_COST,
                   "maxHelpCost": rules.MAX_HELP_COST, "passMark": rules.PASS_MARK, "borderlineMark": rules.BORDERLINE_MARK},
    }


def judge(stage: dict, answer: str, ask: Callable[..., Any], said_before: str = "", messages: Callable = scoring.judge_messages) -> dict:
    """`scoring.checked` for one answer. `said_before` = what Buddy had told the person, such as the facts of a case."""
    plan = mini_plan(stage)
    lines = [{"buddy": f"{said_before} {stage['question']}".strip(), "move": ""}, {"answerId": 1, "candidate": answer, "seconds": None}]
    record = [{"stageId": stage["id"], "lines": lines, "said": [], "asked": [], "hints": 0, "explanations": 0, "code": None}]
    group = scoring.questions(plan, record)[0]
    found = None
    if scoring._state(group) == "answered":
        system, user = messages(plan, record, group["group"])
        for attempt in range(2):
            try:
                found = ask(scoring.Judgement, scoring.CALL_TYPE, system, user, scoring.JUDGE_TOKENS)
                break
            except Exception:  # noqa: BLE001 - asked once more, like in an interview
                if attempt:
                    raise
    return scoring.checked(plan, group, found, group["answers"])
