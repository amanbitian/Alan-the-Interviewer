"""Tech interview state — a plain JSON dict on `alan_interview_states.tech_state`.

Only TechBrain.advance and TechBrain.tick mutate it (both under the session
lock). Code activity (snapshots, runs) lives in its own tables and is read
when needed, so editor traffic never races the brain's state write.

    {
      "v": 1,
      "sectionIdx": 0, "phase": "discuss",
      "interviewStartedAt": ms, "sectionStartedAt": ms, "phaseStartedAt": ms,
      "lastAlanAt": ms, "lastAlanText": str, "lastCandidateAt": ms,
      "done": false,
      "sections": {"<sectionId>": SectionState}
    }
"""
from __future__ import annotations

import copy
import time
from typing import Any, Optional


def now_ms() -> int:
    return int(time.time() * 1000)


def new_section_state(problem_id: Optional[str] = None) -> dict[str, Any]:
    return {
        "problemId": problem_id,
        "clarificationsAsked": [],
        "edgeCasesRaised": [],
        "approachStated": None,
        "complexityStated": None,
        "approachOptimal": None,
        "asked": [],  # one-shot prompts already used: approach, complexity, better, test, idle, ...
        "probesUsed": 0,
        "hints": [],  # [{level, at, trigger}]
        "timeChecks": [],
        "followUpsDone": [],
        "followUpIdx": 0,
        "turns": 0,
        "phaseTimes": {},
        "pointedFailures": [],
        "deferred": 0,
    }


def new_state(start_ms: Optional[int] = None) -> dict[str, Any]:
    t = start_ms or now_ms()
    return {
        "v": 1,
        "sectionIdx": 0,
        "phase": "discuss",
        "interviewStartedAt": t,
        "sectionStartedAt": t,
        "phaseStartedAt": t,
        "lastAlanAt": t,
        "lastAlanText": "",
        "lastCandidateAt": None,
        "done": False,
        "sections": {},
    }


def clone(state: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(state)


def section_state(state: dict[str, Any], section_id: str, problem_id: Optional[str] = None) -> dict[str, Any]:
    sections = state.setdefault("sections", {})
    if section_id not in sections:
        sections[section_id] = new_section_state(problem_id)
    return sections[section_id]


def set_phase(state: dict[str, Any], section_id: str, phase: str, at: Optional[int] = None) -> None:
    t = at or now_ms()
    sec = section_state(state, section_id)
    prev = state.get("phase")
    if prev:
        spent = max(0.0, (t - int(state.get("phaseStartedAt") or t)) / 1000)
        sec["phaseTimes"][prev] = round(sec["phaseTimes"].get(prev, 0.0) + spent, 1)
    state["phase"] = phase
    state["phaseStartedAt"] = t


def skip_time(state: dict[str, Any], away_ms: int) -> dict[str, Any]:
    """The state with its clocks stopped for `away_ms` (the candidate was
    disconnected). Nothing moves past now: a turn still running when the page
    closed may have stamped a later time than the disconnect."""
    out, now = clone(state), now_ms()

    def shift(holder: dict[str, Any], key: str) -> None:
        if holder.get(key):
            holder[key] = min(now, int(holder[key]) + away_ms)

    for key in ("interviewStartedAt", "sectionStartedAt", "phaseStartedAt", "lastAlanAt", "lastCandidateAt"):
        shift(out, key)
    for section in (out.get("sections") or {}).values():
        shift(section, "approachAt")
        for hint in section.get("hints") or []:
            shift(hint, "at")
    out["resumedAt"] = now
    return out


def minutes_since(ms: Optional[int], at: Optional[int] = None) -> float:
    if not ms:
        return 0.0
    return max(0.0, ((at or now_ms()) - int(ms)) / 60000)
