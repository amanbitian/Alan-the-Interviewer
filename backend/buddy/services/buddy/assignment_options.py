"""Local addition — per-candidate coding round on/off and interview length.

Stored with the candidate's difficulty (`alan_assignment_difficulty.coding_round`
and `.duration_minutes`); unset = the challenge's own behaviour, unchanged.

    coding_round   "on"  — a spoken-only role gets the short coding round
                           (coding_round.py) for this candidate
                   "off" — no coding: a spoken role skips its coding round; a
                           Buddy Tech interview drops its coding sections and
                           becomes a spoken technical screen
    duration       minutes (DURATIONS) for the whole interview:
                   * Buddy Tech / coding round: the timed sections are rescaled
                     to fit (spoken sections go first when it is very short)
                   * spoken interviews: `interview_minutes` on the config; the
                     planner sizes questions and follow-ups to it and the
                     interviewer wraps up when time is up (interview_time.py)
                   * the candidate's room timer (the assignment's submit row)

`PromptStore.get_challenge_buddy_configuration` applies these; every reader of
the challenge configuration sees the result.
"""
from __future__ import annotations

import copy
import math
from typing import Any, Optional

DURATIONS = (15, 20, 30, 45, 60, 75, 90, 120)
MIN_MINUTES, MAX_MINUTES = 10, 120
FIXED_SECTIONS = ("intro", "candidate_questions", "close")
CODE_SECTIONS = ("warmup", "coding")
MIN_SECTION_MINUTES = {"coding": 10, "warmup": 5}
MINUTES_PER_BANK_QUESTION = 2.5


def normalize_coding_round(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return "on" if value else "off"
    v = str(value or "").strip().lower()
    if v in ("on", "yes", "true", "enabled", "enable"):
        return "on"
    if v in ("off", "no", "false", "disabled", "disable", "none"):
        return "off"
    return None


def normalize_minutes(value: Any) -> Optional[int]:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if MIN_MINUTES <= n <= MAX_MINUTES else None


def _sections(tech: dict[str, Any]) -> list[dict[str, Any]]:
    from buddy.tech.constants import FORMAT_PRESETS

    raw = tech.get("sections")
    if isinstance(raw, list) and raw:
        return [dict(s) for s in raw if isinstance(s, dict)]
    fmt = tech.get("format") if tech.get("format") in FORMAT_PRESETS else "coding"
    return [dict(s) for s in FORMAT_PRESETS[fmt]]


def drop_coding(tech: dict[str, Any]) -> dict[str, Any]:
    """A Buddy Tech config with its coding sections removed. A résumé deep dive
    takes their place when nothing spoken is left."""
    out = dict(tech)
    sections = _sections(tech)
    coding_minutes = sum(float(s.get("minutes") or 0) for s in sections if s.get("type") in CODE_SECTIONS)
    kept = [s for s in sections if s.get("type") not in CODE_SECTIONS]
    if not any(s.get("type") not in FIXED_SECTIONS for s in kept):
        insert_at = next((i for i, s in enumerate(kept) if s.get("type") not in ("intro",)), len(kept))
        kept.insert(insert_at, {"type": "experience_deep_dive", "minutes": max(8, min(coding_minutes or 15, 20)), "count": 1})
    out["sections"] = kept
    out["format"] = "tech_screen"
    out["coding_off"] = True
    return out


def fit_minutes(tech: dict[str, Any], minutes: int) -> dict[str, Any]:
    """Rescale a Buddy Tech config's sections to `minutes` in total."""
    out = dict(tech)
    sections = _sections(tech)
    short = minutes <= 20
    fixed_defaults = {"intro": 2 if short else 3, "candidate_questions": 2 if short else 4, "close": 1}
    # Write the frame sections out (the resolver would otherwise add them at full length).
    types = [s.get("type") for s in sections]
    if "intro" not in types:
        sections.insert(0, {"type": "intro", "count": 1})
    if "candidate_questions" not in types:
        sections.insert(len(sections) - (1 if types and types[-1] == "close" else 0), {"type": "candidate_questions", "count": 1})
    if "close" not in types:
        sections.append({"type": "close", "count": 1})
    for s in sections:
        if s.get("type") in fixed_defaults:
            s["minutes"] = fixed_defaults[s["type"]]
    fixed = sum(fixed_defaults.values())
    budget = max(5, minutes - fixed)
    scalable = [s for s in sections if s.get("type") not in FIXED_SECTIONS]

    def floor(s: dict) -> float:
        return MIN_SECTION_MINUTES.get(s.get("type"), 3)

    # Very short: drop spoken sections (last first) until the coding floors fit.
    while len(scalable) > 1 and sum(floor(s) for s in scalable) > budget:
        spoken = [s for s in scalable if s.get("type") not in CODE_SECTIONS]
        victim = spoken[-1] if spoken else scalable[-1]
        scalable.remove(victim)
        sections.remove(victim)
    total = sum(float(s.get("minutes") or 1) for s in scalable) or 1.0
    factor = budget / total
    for s in scalable:
        s["minutes"] = max(floor(s), round(float(s.get("minutes") or 1) * factor))
        if s.get("type") == "tech_discussion" and isinstance(s.get("questions"), list) and s["questions"]:
            n = max(1, min(len(s["questions"]), math.floor(s["minutes"] / MINUTES_PER_BANK_QUESTION)))
            step = len(s["questions"]) / n
            s["questions"] = [s["questions"][int(i * step)] for i in range(n)]
    out["sections"] = sections
    out["duration_minutes"] = minutes
    return out


def apply_assignment_options(config: Any, options: dict[str, Any], job_text: str = "",
                             challenge_minutes: Optional[int] = None) -> Any:
    """A copy of `config` with the candidate's coding-round and length choices
    applied (before the coding round is built and before the difficulty
    layers). Unchanged when neither is set."""
    from buddy.services.buddy import coding_round

    coding = normalize_coding_round(options.get("codingRound"))
    minutes = normalize_minutes(options.get("durationMinutes"))
    if not isinstance(config, dict) or (coding is None and minutes is None):
        return config
    out = copy.deepcopy(config)
    native_tech = isinstance(out.get("technical_interview"), dict)

    if coding == "off":
        out.pop("coding_round", None)
        if native_tech:
            out["technical_interview"] = drop_coding(out["technical_interview"])
    elif coding == "on" and not native_tech and not coding_round.settings(out):
        existing = out.get("coding_round") if isinstance(out.get("coding_round"), dict) else {}
        out["coding_round"] = {**existing, "enabled": True}

    # The coding round for a spoken role (built here so its length can be fitted).
    s = coding_round.settings(out)
    if s is not None and not isinstance(out.get("technical_interview"), dict):
        spoken = (minutes - s["minutes"]) if minutes else challenge_minutes
        out = coding_round.apply_coding_round(out, job_text, max(8, spoken) if spoken else None)
        out.pop("coding_round", None)   # already applied

    if minutes is not None:
        if isinstance(out.get("technical_interview"), dict):
            out["technical_interview"] = fit_minutes(out["technical_interview"], minutes)
        else:
            out["interview_minutes"] = minutes
    out["assignmentOptions"] = {"codingRound": coding, "durationMinutes": minutes}
    return out


def effective_summary(config: Any) -> dict[str, Any]:
    """What the candidate's interview will be: a coding round or not, and its length if known."""
    tech = config.get("technical_interview") if isinstance(config, dict) else None
    has_coding = isinstance(tech, dict) and any(s.get("type") in CODE_SECTIONS for s in _sections(tech))
    minutes = None
    if isinstance(tech, dict):
        minutes = tech.get("duration_minutes") or round(sum(float(s.get("minutes") or 0) for s in _sections(tech)))
    elif isinstance(config, dict):
        minutes = config.get("interview_minutes")
    return {"hasCodingRound": has_coding, "minutes": int(minutes) if minutes else None}
