"""Local addition — a time budget for spoken interviews (general and domain
tracks), set per candidate (assignment_options.py → `interview_minutes`).

Two parts, both inactive when no length is set:

* Planning (`apply_time_budget`): the minutes become a turn budget (about
  MINUTES_PER_TURN per question and answer). The plan's `interviewTuning`
  stamp gets `maxTotalTurns` and `globalFollowupCap` no higher than the budget
  allows, and when there are more required stages than fit, the lowest-weight
  ones (smallest `depthBudget`, later first) become `skippable`, so the
  interviewer's existing drop-out rule skips them when time is short. Those
  stages are then optional, so the assessment does not count them as required.
* Running (`over_time`): once the interview has run its length (less a minute
  for the close), the interviewer moves to the closing stage after the current
  answer — the same path as the follow-up safety valve.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Optional

# Part of the plan cache key for timed plans: change it when the sizing rules change.
TIME_BUDGET_VERSION = 2
MINUTES_PER_TURN = 1.4
CLOSE_RESERVE_MIN = 1.0
MIN_REQUIRED_STAGES = 2
# Never made optional: the frame of the interview and the candidate's own questions.
_FIXED = ("opening", "closing", "candidateAddendum", "candidate_questions")


def _minutes(value: Any) -> Optional[int]:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 10 <= n <= 120 else None


def _required(stages: list[dict]) -> list[int]:
    return [i for i, s in enumerate(stages)
            if s.get("stageType", "substantive") == "substantive" and s.get("stageId") not in _FIXED
            and not s.get("skippable") and str(s.get("primaryQuestion") or "").strip()]


def apply_time_budget(plan: Any, minutes: Any) -> Any:
    """Fit a validated plan to `minutes`. Returns the plan (changed in place)."""
    minutes = _minutes(minutes)
    if minutes is None or not isinstance(plan, dict):
        return plan
    stages = [s for s in (plan.get("stages") or []) if isinstance(s, dict)]
    turns = max(4, math.floor(minutes / MINUTES_PER_TURN))
    required = _required(stages)
    made_optional = []
    first = required[0] if required else None      # the opening question always stays
    # Keep two turns for the opening and the close.
    while len(required) > MIN_REQUIRED_STAGES and len(required) + 2 > turns:
        weakest = min((i for i in required if i != first), key=lambda i: (int(stages[i].get("depthBudget") or 0), -i))
        stages[weakest]["skippable"] = True
        made_optional.append(stages[weakest].get("stageId"))
        required.remove(weakest)
    stamp = dict(plan.get("interviewTuning") or {}) if isinstance(plan.get("interviewTuning"), dict) else {}
    followups = max(0, turns - len(required) - 2)
    stamp["maxTotalTurns"] = min(int(stamp.get("maxTotalTurns") or turns), turns)
    stamp["globalFollowupCap"] = min(int(stamp.get("globalFollowupCap") or followups), followups)
    stamp["minutes"] = minutes
    if made_optional:
        stamp["optionalForTime"] = made_optional
    plan["interviewTuning"] = stamp
    return plan


def time_instruction(minutes: Any) -> Optional[str]:
    """A line for the plan writer: how long the interview is."""
    minutes = _minutes(minutes)
    if minutes is None:
        return None
    stages = max(MIN_REQUIRED_STAGES, math.floor(minutes / (MINUTES_PER_TURN * 2.5)))
    return (f"INTERVIEW LENGTH: {minutes} minutes in total. Plan about {stages} substantive stages, most important "
            "first, so the interview fits; mark lower-priority stages as skippable.")


def add_time_to_user_message(user_message: str, minutes: Any) -> str:
    line = time_instruction(minutes)
    if not line:
        return user_message
    final = "\n\nGenerate the full plan now. Output ONLY JSON."
    if user_message.endswith(final):
        return user_message[: -len(final)] + "\n\n" + line + final
    return user_message + "\n\n" + line


def over_time(plan: Any, started_at: Optional[datetime], now: Optional[datetime] = None) -> bool:
    """True once the interview has used its length (less a minute for the close)."""
    stamp = plan.get("interviewTuning") if isinstance(plan, dict) else None
    minutes = _minutes(stamp.get("minutes")) if isinstance(stamp, dict) else None
    if minutes is None or started_at is None:
        return False
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return (now - started_at).total_seconds() / 60.0 >= minutes - CLOSE_RESERVE_MIN
