"""Policy engine — pure code, no LLM (tech_interview.md §8, Appendix B).

Two entry points:

* `allowed_actions(...)`   — the action list handed to M4-tech for a candidate
  turn; whatever M4 returns is checked against it.
* `tick(...)`              — runs every few seconds from the room while the
  candidate codes. Decides whether Buddy should speak at all (hint, time check,
  idle check-in, pointing at a failing test, moving on). Returns None almost
  always, which costs nothing.

"Stuck" is computed here, not by the LLM, so hints are consistent across
candidates: minutes without a meaningful code change, repeated failing runs,
no approach stated, plus the observer's "no progress" flag as one input.
"""
from __future__ import annotations

from typing import Any, Optional

from buddy.tech.constants import (
    HINT_L3_TIME_LEFT_MIN,
    HINT_L4_TIME_LEFT_MIN,
    HINT_MIN_GAP_MIN,
    HINT_STUCK_MINUTES,
    IDLE_CHECK_MINUTES,
    PHASE_APPROACH,
    PHASE_BUDGET_FRACTION,
    PHASE_CLARIFY,
    PHASE_CODE,
    PHASE_COMPLEXITY,
    PHASE_DISCUSS,
    PHASE_FOLLOWUP,
    PHASE_TEST,
    PHASE_WRAP,
    SECTION_BEHAVIORAL,
    SECTION_CLOSE,
    SECTION_DEEP_DIVE,
    SECTION_DESIGN,
    SECTION_DISCUSSION,
    SECTION_INTRO,
    SECTION_QUESTIONS,
)
from buddy.tech.state import minutes_since

# Fixed wording for every policy-driven line. Warm, neutral, never evaluative.
TEMPLATES: dict[str, str] = {
    "approach_overrun": "Let's start turning that into code; we can refine as we go.",
    "clarify_overrun": "Whenever you're ready, walk me through how you'd approach it.",
    "half_time_no_code": "We're about halfway through this problem, so let's aim to get a first version working.",
    "ten_minutes": "Just so you know, we have about ten minutes left on this problem; let's make sure the core works.",
    "three_minutes": "We have a few minutes left. Could you walk me through what you have so far?",
    "idle_check": "How's it going? Feel free to think out loud, it helps me follow your reasoning.",
    "move_on": "Let's pause this one here, thanks for working through it.",
    "point_to_failure": "It looks like the case {case} gives {actual} instead of {expected}. Want to trace through that one?",
    "point_to_error": "It looks like the code stops with {error}. Want to take a look at that line?",
    "suggest_test": "Before we move on, how would you test this? Feel free to run the tests or walk through an example.",
    "ask_complexity": "What's the time and space complexity of your solution?",
    "ask_approach": "Before you go further, could you talk me through your approach?",
    "go_code": "Sounds like a plan. Go ahead and code it up, and think out loud as you go.",
    "progress": "I'll keep my thoughts for the feedback that comes through the usual process. Keep going, you're doing the right thing by talking it through.",
    "defer_unknown": "Good question. Make whichever assumption you think is reasonable, and just tell me what you're assuming.",
    "hint_disabled": "I'd like to see how you approach it on your own for now. What are you thinking?",
    "no_more_hints": "I've shared what I can on that one. Talk me through where you are and we'll go from there.",
    "candidate_questions": "We have a few minutes left for your questions. What would you like to know?",
    "faq_unknown": "That's a good question. I don't have the details on that, but I'll make sure the recruiting team follows up with you.",
    # Local addition: the candidate said something that is not a question.
    "faq_statement": "Thanks for sharing that.",
    "repeat_prefix": "Sure. ",
    "ack": "Okay.",
    "your_choice": "Whatever you think fits best works — just tell me which one you picked.",
    "discussion_no_hint": "That's fine — tell me how you'd reason about it, or how you'd find out.",
}


def section_minutes_left(section: dict[str, Any], section_started_at: int, now: int) -> float:
    return float(section.get("minutes", 0)) - minutes_since(section_started_at, now)


def interview_minutes_left(plan: dict[str, Any], state: dict[str, Any], now: int) -> float:
    return float(plan.get("durationMinutes", 45)) - minutes_since(state.get("interviewStartedAt"), now)


def stuck_minutes(sec_state: dict[str, Any], activity: dict[str, Any], now: int) -> float:
    """Minutes since the last sign of progress: a meaningful code change, a
    newly passing test, a stated approach or the last hint."""
    marks = [
        activity.get("lastMeaningfulChangeAt"),
        activity.get("lastProgressRunAt"),
        sec_state.get("approachAt"),
        (sec_state.get("hints") or [{}])[-1].get("at") if sec_state.get("hints") else None,
        activity.get("phaseStartedAt"),
    ]
    latest = max((m for m in marks if m), default=None)
    base = minutes_since(latest, now) if latest else 0.0
    # Repeated failing runs and an observer "stuck" flag make it count more.
    bonus = 0.5 * min(3, int(activity.get("failingRunStreak") or 0))
    if (activity.get("observer") or {}).get("stuck"):
        bonus += 1.0
    if not sec_state.get("approachStated"):
        bonus += 0.5
    return round(base + bonus, 2)


def next_hint_level(sec_state: dict[str, Any]) -> Optional[int]:
    used = len(sec_state.get("hints") or [])
    return used + 1 if used < 4 else None


def hint_due(
    sec_state: dict[str, Any], activity: dict[str, Any], minutes_left: float, now: int, allow_hints: bool
) -> Optional[int]:
    if not allow_hints:
        return None
    level = next_hint_level(sec_state)
    if level is None:
        return None
    hints = sec_state.get("hints") or []
    if hints and minutes_since(hints[-1].get("at"), now) < HINT_MIN_GAP_MIN:
        return None
    stuck = stuck_minutes(sec_state, activity, now)
    if level == 4:
        working = (activity.get("lastRun") or {}).get("passed", 0) > 0 or bool(sec_state.get("approachOptimal"))
        if minutes_left <= HINT_L4_TIME_LEFT_MIN and not working and stuck >= HINT_STUCK_MINUTES[4]:
            return 4
        return None
    if level == 3 and minutes_left <= HINT_L3_TIME_LEFT_MIN and stuck >= 1.5:
        return 3
    if stuck >= HINT_STUCK_MINUTES[level]:
        return level
    return None


def allowed_actions(section_type: str, phase: str, sec_state: dict[str, Any], *, addressed: bool) -> list[str]:
    asked = set(sec_state.get("asked") or [])
    if section_type == SECTION_INTRO:
        return ["acknowledge", "probe"]
    if section_type == SECTION_QUESTIONS:
        return ["answer_candidate_question", "acknowledge", "wrap_up"]
    if section_type == SECTION_CLOSE:
        return ["wrap_up"]
    if section_type == SECTION_DESIGN:
        return ["answer_clarification", "defer_unknown", "probe", "follow_up", "acknowledge", "give_hint"]
    if section_type == SECTION_DISCUSSION:
        return ["answer_clarification", "defer_unknown", "probe", "follow_up", "acknowledge"]
    if section_type in (SECTION_BEHAVIORAL, SECTION_DEEP_DIVE):
        return ["probe", "follow_up", "acknowledge"]
    # coding / warmup
    base = ["answer_clarification", "defer_unknown", "give_hint"]
    if phase == PHASE_CLARIFY:
        return base + ["acknowledge", "ask_approach"]
    if phase == PHASE_APPROACH:
        out = base + ["acknowledge", "probe"]
        if "complexity" not in asked:
            out.append("ask_complexity")
        if "better" not in asked:
            out.append("ask_better")
        return out
    if phase in (PHASE_CODE, PHASE_TEST):
        out = base + ["stay_silent", "acknowledge"]
        if addressed:
            out.append("probe")
        if "test" not in asked:
            out.append("suggest_test")
        return out
    if phase == PHASE_COMPLEXITY:
        return ["acknowledge", "probe", "ask_complexity", "ask_better"]
    if phase == PHASE_FOLLOWUP:
        return ["acknowledge", "probe", "follow_up", "give_hint"]
    if phase == PHASE_WRAP:
        return ["acknowledge", "wrap_up"]
    return ["acknowledge"]


def tick(
    *,
    plan: dict[str, Any],
    state: dict[str, Any],
    section: dict[str, Any],
    sec_state: dict[str, Any],
    activity: dict[str, Any],
    now: int,
    allow_hints: bool,
) -> Optional[dict[str, Any]]:
    """Decide whether Buddy should speak now without being addressed.

    Returns {"action", "template"?, "level"?, "phase"?} or None (stay quiet).
    The caller guarantees the candidate is not mid-sentence and Buddy isn't
    speaking."""
    stype = section.get("type")
    phase = state.get("phase")
    if state.get("done") or stype in (SECTION_CLOSE,):
        return None
    left = section_minutes_left(section, state.get("sectionStartedAt"), now)

    # Hard stop for every timed section (not the intro: it ends on the answer).
    if stype != SECTION_INTRO and left <= 0 and phase != PHASE_WRAP:
        return {"action": "move_on", "template": "move_on" if stype not in (SECTION_QUESTIONS,) else None}

    if stype not in ("coding", "warmup"):
        if stype in (SECTION_DESIGN, SECTION_BEHAVIORAL, SECTION_DISCUSSION, SECTION_DEEP_DIVE) and phase == PHASE_DISCUSS:
            asked = set(sec_state.get("timeChecks") or [])
            if left <= 3 and "three" not in asked and float(section.get("minutes", 0)) >= 10:
                return {"action": "time_check", "template": "three_minutes", "mark": "three"}
        return None

    minutes = float(section.get("minutes", 30))
    phase_minutes = minutes_since(state.get("phaseStartedAt"), now)
    checks = set(sec_state.get("timeChecks") or [])
    asked = set(sec_state.get("asked") or [])
    last_buddy_min = minutes_since(state.get("lastAlanAt"), now)

    # Code on the page while still planning: move to coding. Ask for the
    # approach first, once, if they never stated one (§6.1).
    if phase in (PHASE_CLARIFY, PHASE_APPROACH) and int(activity.get("codeChars") or 0) >= 40 and activity.get("lastMeaningfulChangeAt"):
        if sec_state.get("approachStated") or "approach" in asked:
            return {"action": "silent_phase", "phase": PHASE_CODE}
        return {"action": "ask_approach", "template": "ask_approach", "markAsked": "approach", "phase": PHASE_APPROACH}

    # Phase budget overruns (only once each).
    if phase == PHASE_CLARIFY and phase_minutes > PHASE_BUDGET_FRACTION[PHASE_CLARIFY] * minutes * 1.2 and "clarify_overrun" not in checks:
        return {"action": "ask_approach", "template": "clarify_overrun", "mark": "clarify_overrun", "phase": PHASE_APPROACH}
    if phase == PHASE_APPROACH and phase_minutes > PHASE_BUDGET_FRACTION[PHASE_APPROACH] * minutes * 1.2 and "approach_overrun" not in checks:
        return {"action": "move_on_phase", "template": "approach_overrun", "mark": "approach_overrun", "phase": PHASE_CODE}

    # A visible-test pass while coding moves to the test phase silently.
    last_run = activity.get("lastRun") or {}
    if phase == PHASE_CODE and last_run.get("total") and last_run.get("passed") == last_run.get("total"):
        return {"action": "silent_phase", "phase": PHASE_TEST}

    if phase not in (PHASE_CODE, PHASE_TEST, PHASE_APPROACH):
        return None

    # Time checks.
    elapsed = minutes - left
    if elapsed >= minutes / 2 and "half" not in checks and int(activity.get("codeChars") or 0) < 40:
        return {"action": "time_check", "template": "half_time_no_code", "mark": "half"}
    if left <= 10 and minutes >= 18 and "ten" not in checks:
        return {"action": "time_check", "template": "ten_minutes", "mark": "ten"}
    if left <= 3 and "three" not in checks:
        return {"action": "time_check", "template": "three_minutes", "mark": "three"}

    # Don't stack policy lines: give the candidate a minute after Buddy spoke.
    if last_buddy_min < 1.0:
        return None

    # Point at a failing visible test once the candidate has been stuck on it.
    if phase in (PHASE_CODE, PHASE_TEST) and last_run.get("failed") and minutes_since(last_run.get("at"), now) >= 2:
        key = str(last_run.get("failingKey") or "")
        if key and key not in (sec_state.get("pointedFailures") or []) and int(activity.get("failingRunStreak") or 0) >= 2:
            return {"action": "point_to_failure", "failingKey": key}

    level = hint_due(sec_state, activity, left, now, allow_hints)
    if level is not None and phase in (PHASE_CODE, PHASE_TEST, PHASE_APPROACH):
        return {"action": "give_hint", "level": level, "trigger": "policy"}

    idle = min(
        minutes_since(activity.get("lastTypingAt") or state.get("phaseStartedAt"), now),
        minutes_since(activity.get("lastSpeechAt") or state.get("phaseStartedAt"), now),
    )
    if phase in (PHASE_CODE, PHASE_TEST) and idle >= IDLE_CHECK_MINUTES and "idle" not in asked:
        return {"action": "idle_check", "template": "idle_check", "markAsked": "idle"}
    return None


# Signals each phase actually reads. Asking the model for fewer keys is the
# biggest single latency lever: the live turn is ~80% output-writing time.
SIGNAL_SCHEMAS: dict[str, dict[str, Any]] = {
    "statedApproach": {"type": "string"},
    "statedComplexity": {"type": "string"},
    "approachOptimal": {"type": "boolean"},
    "raisedEdgeCase": {"type": "string"},
    "addressedAlan": {"type": "boolean"},
    "doneWithSection": {"type": "boolean"},
}


def signals_wanted(section_type: str, phase: Optional[str]) -> list[str]:
    if section_type in ("coding", "warmup"):
        if phase in (PHASE_CLARIFY, PHASE_APPROACH):
            return ["statedApproach", "statedComplexity", "approachOptimal", "raisedEdgeCase"]
        if phase in (PHASE_CODE, PHASE_TEST):
            return ["addressedAlan", "doneWithSection"]
        if phase == PHASE_COMPLEXITY:
            return ["statedComplexity", "approachOptimal"]
        if phase == PHASE_FOLLOWUP:
            return ["doneWithSection"]
        return []
    if section_type in (SECTION_DESIGN, SECTION_DISCUSSION):
        return ["doneWithSection"]
    return []


PHASE_AFTER = {
    PHASE_CLARIFY: PHASE_APPROACH,
    PHASE_APPROACH: PHASE_CODE,
    PHASE_CODE: PHASE_TEST,
    PHASE_TEST: PHASE_COMPLEXITY,
    PHASE_COMPLEXITY: PHASE_FOLLOWUP,
    PHASE_FOLLOWUP: PHASE_WRAP,
}
