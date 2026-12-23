"""Local addition (no TypeScript counterpart) — per-challenge interview tuning.

A challenge can say how HARD the questions should be and how DEEP Buddy probes:

    dv2_challenge.alan_configuration.interview_tuning = {
        "difficulty": "easy" | "intermediate" | "hard" | "auto",
        "depth":      "light" | "standard" | "deep" | "auto",
    }

`auto` reads the level off the challenge's job description (seniority words
and years of experience; see `infer_level_from_job_description`). A challenge
WITHOUT the key behaves exactly as before: nothing is added to the planner's
message and the plan is not touched, so the ported behaviour is unchanged.

Difficulty is an instruction to the plan writer (M1): it shapes the questions
and the evidence bar (`minimumSufficientEvidence`) each stage is graded
against, which is what the live evaluator (M4) and the scorer (M5) then use.

Depth is applied in code after the plan is validated, so it does not depend
on the model following an instruction:

  light     at most one follow-up per stage, six in total; optional
            (`skippable`) stages are dropped.
  standard  the plan's own follow-up budgets (unchanged).
  deep      one more level of follow-up on every stage that already has one,
            optional stages are always asked, and the session-wide follow-up
            cap is raised to match (never past 18).

Depth NEVER rewrites a stage's `depthBudget`. On the background-screen track
that number is also the stage's SCORING WEIGHT (0 = not scored, 1 = low,
2 = medium, 4 = high — `m1_plan.md`, `m5_aggregator.DEPTH_TO_IMPORTANCE`), so
changing it would change the verdict, not just the conversation. The
follow-up counts live in their own map instead:

    plan["interviewTuning"] = {
        "difficulty", "depth", "source",
        "followupBudgets": {stageId: n},   # light / deep only
        "globalFollowupCap": n, "maxTotalTurns": n,
    }

`BrainOrchestrator` reads them back: the plan schema ignores the key, so
`attach_interview_tuning` re-attaches the stamp after parsing and copies each
stage's follow-up count onto the in-memory stage as `followupBudget`.
"""
from __future__ import annotations

import re
from typing import Any, Optional

DIFFICULTIES = ("easy", "intermediate", "hard")
DEPTHS = ("light", "standard", "deep")
AUTO = "auto"

# What `auto` falls back to when there is no job description to read.
DEFAULT_DIFFICULTY = "intermediate"
DEFAULT_DEPTH = "standard"
# `auto` depth follows the level the job description implies.
DEPTH_FOR_DIFFICULTY = {"easy": "light", "intermediate": "standard", "hard": "deep"}

# Accepted spellings (the recruiter types these; "intermidiate" is a common one).
_DIFFICULTY_ALIASES = {
    "easy": "easy", "beginner": "easy", "junior": "easy", "basic": "easy",
    "intermediate": "intermediate", "intermidiate": "intermediate", "medium": "intermediate", "mid": "intermediate",
    "hard": "hard", "advanced": "hard", "senior": "hard", "expert": "hard", "difficult": "hard",
    "auto": AUTO, "jd": AUTO, "from_jd": AUTO,
}
_DEPTH_ALIASES = {
    "light": "light", "shallow": "light", "quick": "light", "short": "light",
    "standard": "standard", "normal": "standard", "default": "standard", "medium": "standard",
    "deep": "deep", "thorough": "deep", "detailed": "deep", "long": "deep",
    "auto": AUTO, "jd": AUTO, "from_jd": AUTO,
}

LIGHT_MAX_FOLLOWUPS_PER_STAGE = 1
LIGHT_MAX_FOLLOWUPS_TOTAL = 6
# Deep: 17 domain stages + 18 follow-ups is a ~35-turn interview; more than
# that stops being an interview a candidate will finish.
DEEP_MAX_FOLLOWUPS_TOTAL = 18
# The two plan shapes allow different per-stage budgets: the domain prompt
# 0-3, the general prompt {0, 1, 2, 4}. One level deeper within each.
_DEEPER_DOMAIN = {1: 2, 2: 3, 3: 3}
_DEEPER_GENERAL = {1: 2, 2: 4, 3: 4, 4: 4}


# ── configuration ───────────────────────────────────────────────────────────


def _choice(value: Any, aliases: dict[str, str]) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return aliases.get(value.strip().lower().replace("-", "_").replace(" ", "_"))


def normalize_interview_tuning(raw: Any) -> Optional[dict[str, str]]:
    """The `interview_tuning` config value as `{"difficulty", "depth"}` with
    canonical spellings, or None when the challenge does not set it (not an
    object, or neither key recognisable). A key that is missing or misspelt
    reads as `auto`."""
    if not isinstance(raw, dict):
        return None
    difficulty = _choice(raw.get("difficulty"), _DIFFICULTY_ALIASES)
    depth = _choice(raw.get("depth"), _DEPTH_ALIASES)
    if difficulty is None and depth is None:
        return None
    return {"difficulty": difficulty or AUTO, "depth": depth or AUTO}


# Seniority as it appears in a job TITLE. Bare words that are also everyday
# vocabulary are deliberately left out or tied to a role noun: "lead a team",
# "support staff", "principal responsibilities", "reports to the Head of X"
# and "report to the director" say nothing about the level of THIS role.
_ROLE = r"(?:engineer|developer|scientist|analyst|designer|architect|consultant|manager|programmer|administrator|specialist)"
_SENIOR_RE = re.compile(
    r"(?<![A-Za-z])(?:"
    r"senior|sr\.?(?=\s)"
    rf"|(?:staff|principal)\s+(?:[A-Za-z/&-]+\s+){{0,2}}{_ROLE}"
    r"|architect|tech(?:nical)?\s+lead|team\s+lead"
    rf"|lead\s+(?:[A-Za-z/&-]+\s+){{0,1}}{_ROLE}"
    r"|subject\s+matter\s+expert"
    r")(?![A-Za-z])",
    re.I,
)
_JUNIOR_RE = re.compile(
    r"(?<![A-Za-z])(?:"
    r"junior|jr\.?(?=\s)|intern|internship|trainee|entry[- ]level|fresher|apprentice"
    rf"|graduate\s+(?:role|program|programme|trainee|{_ROLE})"
    r"|no\s+(?:prior\s+)?experience\s+(?:required|needed)"
    r")(?![A-Za-z])",
    re.I,
)
# "5+ years", "3-5 years", "at least 2 yrs", "8 years of experience".
_YEARS_RE = re.compile(
    r"(?<![\d.])(?P<n>\d{1,2})\s*(?P<plus>\+|plus\b)?\s*(?P<range>(?:-|–|to)\s*\d{1,2}\s*)?(?P<plus2>\+)?\s*"
    r"(?:years?|yrs?)\b(?!\s+(?:ago|old)\b)",
    re.I,
)
# A bare "N years" counts only as an experience requirement when the words
# around it say so; "contract extendable to 2 years", "vests over 4 years",
# "must be 18 years of age" and "in business for 30 years" do not.
_EXPERIENCE_CONTEXT_RE = re.compile(r"experience|\bexp\b|expertise|hands[- ]on|track record|background in", re.I)
_MINIMUM_BEFORE_RE = re.compile(r"\b(?:at least|minimum(?: of)?|min\.?)\s*$", re.I)
# "up to 10 years", "less than 3 years": an upper bound, not a requirement.
_UPPER_BOUND_BEFORE_RE = re.compile(r"\b(?:up to|less than|under|fewer than|max(?:imum)?(?: of)?|within)\s*$", re.I)
_CONTEXT_WINDOW_CHARS = 50


def required_years(job_description: str) -> list[int]:
    """Minimum years of experience the text asks for, one per requirement."""
    out: list[int] = []
    for match in _YEARS_RE.finditer(job_description):
        years = int(match.group("n"))
        if years > 40:
            continue
        before = job_description[max(0, match.start() - 20) : match.start()]
        if _UPPER_BOUND_BEFORE_RE.search(before):
            continue
        explicit = bool(match.group("plus") or match.group("plus2") or match.group("range")) or bool(
            _MINIMUM_BEFORE_RE.search(before)
        )
        window = job_description[
            max(0, match.start() - _CONTEXT_WINDOW_CHARS) : match.end() + _CONTEXT_WINDOW_CHARS
        ]
        if explicit or _EXPERIENCE_CONTEXT_RE.search(window):
            out.append(years)
    return out


def infer_level_from_job_description(job_description: Optional[str]) -> Optional[str]:
    """`easy` / `intermediate` / `hard` from a job description, or None when
    there is no text to read. Stated years of experience decide first (the
    largest minimum the text asks for: 6+ → hard, 2 or fewer → easy); with no
    years, seniority words in the text decide; anything else is intermediate.
    """
    text = (job_description or "").strip()
    if not text:
        return None
    years = required_years(text)
    if years:
        required = max(years)
        if required >= 6:
            return "hard"
        if required <= 2:
            return "easy"
        return "intermediate"
    senior, junior = bool(_SENIOR_RE.search(text)), bool(_JUNIOR_RE.search(text))
    if senior and not junior:
        return "hard"
    if junior and not senior:
        return "easy"
    return "intermediate"


def resolve_interview_tuning(buddy_config: Any, job_description: Optional[str]) -> Optional[dict[str, Any]]:
    """Concrete difficulty and depth for one session, or None when the
    challenge sets no tuning. `source` records where each value came from:
    `set` (chosen on the challenge), `job_description` (auto, read off the
    JD) or `default` (auto with no JD)."""
    configured = normalize_interview_tuning(buddy_config.get("interview_tuning") if isinstance(buddy_config, dict) else None)
    if configured is None:
        return None
    inferred = infer_level_from_job_description(job_description)
    auto_source = "job_description" if inferred else "default"

    if configured["difficulty"] == AUTO:
        difficulty, difficulty_source = inferred or DEFAULT_DIFFICULTY, auto_source
    else:
        difficulty, difficulty_source = configured["difficulty"], "set"
    if configured["depth"] == AUTO:
        depth = DEPTH_FOR_DIFFICULTY[inferred] if inferred else DEFAULT_DEPTH
        depth_source = auto_source
    else:
        depth, depth_source = configured["depth"], "set"
    return {
        "difficulty": difficulty,
        "depth": depth,
        "source": {"difficulty": difficulty_source, "depth": depth_source},
    }


# ── the instruction M1 reads ────────────────────────────────────────────────

_DIFFICULTY_TEXT = {
    "easy": (
        "EASY (early-career). Ask about everyday tasks and core features, one idea per question, in familiar "
        "scenarios. Set each evidence bar so that naming the right step or feature with one concrete detail clears "
        "it. Do not ask about scale, edge cases, trade-offs or system design."
    ),
    "intermediate": (
        "INTERMEDIATE (mid-level). Ask about realistic end-to-end work and the reasons behind choices. Set each "
        "evidence bar to require concrete, named specifics in a connected sequence."
    ),
    "hard": (
        "HARD (senior). Ask about complex or ambiguous situations: scale, failure modes, trade-offs, debugging and "
        "design decisions. Set each evidence bar to require named specifics PLUS the reasoning or verification "
        "behind them. Write follow-ups that press on why and on what happens when it goes wrong."
    ),
}
_DEPTH_TEXT = {
    "light": (
        "LIGHT. The interviewer will ask at most one follow-up per stage and will skip optional stages. Write one "
        "plain follow-up question per branch; do not write nested second-level branches."
    ),
    "standard": "STANDARD. Use the follow-up budgets your instructions describe.",
    "deep": (
        "DEEP. The interviewer will go one follow-up level deeper on every stage that has a follow-up budget and "
        "will ask every optional stage. On each such stage write nested branches: a first follow-up question and a "
        "second-level follow-up under it."
    ),
}
_SOURCE_TEXT = {
    "set": "chosen by the hiring team",
    "job_description": "inferred from the job description",
    "default": "default, no job description available",
}

# The domain user message ends with this line; the tuning block goes before it
# so the output instruction stays last.
_FINAL_LINE = "\n\nGenerate the full plan now. Output ONLY JSON."


def tuning_instruction(tuning: Optional[dict[str, Any]]) -> Optional[str]:
    """The block appended to the plan writer's user message. No braces: the
    domain message is a JSON object followed by text, and readers of that
    message locate the object by its last closing brace."""
    if not tuning:
        return None
    source = tuning.get("source") or {}
    return "\n".join(
        [
            "INTERVIEW TUNING (applies to this plan; it changes how hard the questions are and how the follow-ups "
            "are written, NOT the plan format. Keep every structural rule of your instructions: same stages, same "
            "order, same JSON shape.)",
            f"- Difficulty ({_SOURCE_TEXT.get(source.get('difficulty'), _SOURCE_TEXT['set'])}): "
            f"{_DIFFICULTY_TEXT[tuning['difficulty']]}",
            f"- Depth ({_SOURCE_TEXT.get(source.get('depth'), _SOURCE_TEXT['set'])}): {_DEPTH_TEXT[tuning['depth']]}",
            "- Base the scenario and the questions on the job description when one is given, at this difficulty.",
        ]
    )


def add_tuning_to_user_message(user_message: str, tuning: Optional[dict[str, Any]]) -> str:
    block = tuning_instruction(tuning)
    if not block:
        return user_message
    if user_message.endswith(_FINAL_LINE):
        return f"{user_message[: -len(_FINAL_LINE)]}\n\n{block}{_FINAL_LINE}"
    return f"{user_message}\n\n{block}"


# ── depth, applied to the validated plan ────────────────────────────────────


def _budget(stage: dict) -> int:
    """Follow-ups this stage gets at runtime — the same reading as
    `BrainOrchestrator._stage_depth_budget` in deep mode: the plan's number
    when there is one, else 1 for a substantive stage and 0 for the
    opening / closing."""
    value = stage.get("depthBudget")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, int(value))
    return 0 if stage.get("stageType") == "openingClosing" else 1


def _has_question(stage: dict) -> bool:
    question = stage.get("primaryQuestion")
    return isinstance(question, str) and bool(question.strip())


def _stage_key(stage: dict) -> Optional[str]:
    stage_id = stage.get("stageId")
    return stage_id if isinstance(stage_id, str) and stage_id else None


def apply_interview_tuning(
    plan: dict[str, Any], tuning: Optional[dict[str, Any]], *, domain: bool, standard_followup_cap: Optional[int] = None
) -> dict[str, Any]:
    """Stamp `plan["interviewTuning"]` for `tuning` and return the plan. The
    stages themselves are NOT modified (see the module docstring: `depthBudget`
    is a scoring weight). A None tuning is a no-op (nothing stamped).

    `standard_followup_cap` is the session-wide cap the track uses without
    tuning; `deep` never goes below it.
    """
    if not tuning or not isinstance(plan, dict):
        return plan
    stages = [s for s in (plan.get("stages") or []) if isinstance(s, dict)]
    stamp: dict[str, Any] = {
        "difficulty": tuning["difficulty"],
        "depth": tuning["depth"],
        "source": dict(tuning.get("source") or {}),
    }
    depth = tuning["depth"]

    if depth == "light":
        # Keep the follow-ups on the stages the plan itself valued most (largest
        # original budget first, then plan order), one each, six in total.
        ranked = sorted(
            (i for i, s in enumerate(stages) if _budget(s) > 0 and not s.get("skippable") and _stage_key(s)),
            key=lambda i: (-_budget(stages[i]), i),
        )
        keep = set(ranked[:LIGHT_MAX_FOLLOWUPS_TOTAL])
        stamp["followupBudgets"] = {
            _stage_key(stage): (LIGHT_MAX_FOLLOWUPS_PER_STAGE if i in keep else 0)
            for i, stage in enumerate(stages)
            if _stage_key(stage)
        }
        required = sum(1 for s in stages if not s.get("skippable") and _has_question(s))
        stamp["globalFollowupCap"] = len(keep)
        # `BrainOrchestrator._should_skip_stage` drops an optional stage when
        # turns_used + 1 + required_still_ahead + 2 > max_turns. With max_turns
        # at required + 2 that holds at every optional stage, so they are all
        # dropped; required stages are never dropped by that rule.
        stamp["maxTotalTurns"] = required + 2
    elif depth == "deep":
        deeper = _DEEPER_DOMAIN if domain else _DEEPER_GENERAL
        # Raise stages in plan order while the session total stays within the
        # ceiling; a stage that would pass it keeps the budget the plan gave it.
        followups: dict[str, int] = {}
        total = sum(_budget(s) for s in stages)
        for stage in stages:
            current = _budget(stage)
            key = _stage_key(stage)
            if current <= 0 or key is None:
                continue
            raised = deeper.get(current, current)
            if total + (raised - current) <= DEEP_MAX_FOLLOWUPS_TOTAL:
                total += raised - current
                current = raised
            followups[key] = current
        stamp["followupBudgets"] = followups
        # Never below what the track allows without tuning, never above the
        # deep ceiling.
        floor = standard_followup_cap if isinstance(standard_followup_cap, int) and standard_followup_cap > 0 else 0
        cap = min(DEEP_MAX_FOLLOWUPS_TOTAL, max(total, floor))
        stamp["globalFollowupCap"] = cap
        # Above the longest this plan can run (every stage + every follow-up +
        # the drop-out rule's own margin), so no optional stage is dropped.
        stamp["maxTotalTurns"] = len(stages) + cap + 6

    plan["interviewTuning"] = stamp
    return plan


def attach_interview_tuning(parsed_plan: Any, stored_plan: Any) -> Any:
    """Carry the `interviewTuning` stamp from the stored plan JSON onto the
    schema-parsed plan (the ported schema drops unknown keys), and copy each
    stage's follow-up count onto the parsed stage as `followupBudget` so
    `BrainOrchestrator._stage_depth_budget` can read it. `depthBudget` is left
    as the plan wrote it. Returns `parsed_plan`."""
    stamp = stored_plan.get("interviewTuning") if isinstance(stored_plan, dict) else None
    if not isinstance(stamp, dict) or not isinstance(parsed_plan, dict):
        return parsed_plan
    parsed_plan["interviewTuning"] = stamp
    followups = stamp.get("followupBudgets")
    if isinstance(followups, dict):
        for stage in parsed_plan.get("stages") or []:
            if not isinstance(stage, dict):
                continue
            value = followups.get(stage.get("stageId"))
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                stage["followupBudget"] = value
    return parsed_plan


def stage_followup_budget(stage: Any) -> Optional[int]:
    """The tuned follow-up count on an in-memory stage, or None when the
    challenge sets no depth (the caller then reads `depthBudget` as before)."""
    value = stage.get("followupBudget") if isinstance(stage, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def tuning_limit(plan: Any, key: str) -> Optional[int]:
    """`plan.interviewTuning[key]` when it is a non-negative integer, else None
    (the caller then uses its normal limit)."""
    tuning = plan.get("interviewTuning") if isinstance(plan, dict) else None
    value = tuning.get(key) if isinstance(tuning, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value
