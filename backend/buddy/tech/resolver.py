"""TechTrackResolver — decides whether a challenge runs Buddy Tech.

Same two gates as DomainTrackResolver, for the same reason (a half-configured
technical interview is a broken one; a general screen is only a degraded one):

  1. `dv2_challenge.alan_configuration.technical_interview` is an object;
  2. `m1_tech`, `m4_tech` and `m5_tech` are ACTIVE for the challenge (or
     globally) in `alan_brain_prompts`.

`normalize_tech_config` turns whatever the recruiter typed into a complete,
validated config, so every later step reads one shape.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from buddy.container import Container
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.tech.constants import (
    DEFAULT_HINT_PENALTY,
    FORMAT_PRESETS,
    LANGUAGES,
    LEVELS,
    REQUIRED_TECH_PROMPT_KEYS,
    ROLE_FAMILIES,
    normalize_coding_topics,
    SECTION_CLOSE,
    SECTION_INTRO,
    SECTION_KINDS,
    SECTION_QUESTIONS,
)

logger = logging.getLogger("buddy.tech.resolver")


def _num(value: Any, default: float, lo: float, hi: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def normalize_tech_config(raw: dict[str, Any]) -> dict[str, Any]:
    """Fill defaults and clamp every value. Never raises."""
    raw = raw if isinstance(raw, dict) else {}
    fmt = raw.get("format") if raw.get("format") in FORMAT_PRESETS else "coding"
    level = str(raw.get("target_level") or "L4").upper()
    level = level if level in LEVELS else "L4"

    # The interview's general coding languages. SQL is never one of them: a SQL
    # problem brings it itself (problem_bank.problem_languages).
    code_languages = [lang for lang in LANGUAGES if lang != "sql"]
    languages = [lang for lang in (raw.get("languages") or code_languages) if lang in code_languages] or code_languages

    sections_in = raw.get("sections") if isinstance(raw.get("sections"), list) and raw.get("sections") else None
    sections: list[dict[str, Any]] = []
    for sec in sections_in or FORMAT_PRESETS[fmt]:
        if not isinstance(sec, dict) or sec.get("type") not in SECTION_KINDS:
            continue
        entry = {
            "type": sec["type"],
            "minutes": _num(sec.get("minutes"), 5, 1, 90),
            "count": int(_num(sec.get("count"), 1, 1, 4)),
        }
        for key in ("problem_ids", "topics"):
            if isinstance(sec.get(key), list):
                entry[key] = [str(v) for v in sec[key] if v]
        if sec["type"] == "tech_discussion" and sec.get("questions") == "trending":
            # Local addition: questions found by live research and stored in the
            # database (buddy.research), most-mentioned first. Read offline.
            from buddy.research.service import bank_from_spec

            sec = {**sec, "questions": bank_from_spec(sec.get("trending") or raw.get("trending"))}
        if sec["type"] == "tech_discussion" and isinstance(sec.get("questions"), list):
            # Local addition: a recruiter question bank for the verbal technical
            # screen; each question becomes its own discussion section (plan.py).
            questions = []
            for i, q in enumerate(sec["questions"]):
                q = {"question": q} if isinstance(q, str) else q
                text = " ".join(str((q or {}).get("question") or "").split()) if isinstance(q, dict) else ""
                if text:
                    questions.append({"id": str(q.get("id") or f"Q{i + 1:02d}"), "question": text,
                                      "competency": " ".join(str(q.get("competency") or "").split())})
            if questions:
                entry["questions"] = questions[:30]
        if isinstance(sec.get("difficulty"), (int, float)):
            entry["difficulty"] = int(_num(sec["difficulty"], 3, 1, 5))
        sections.append(entry)
    # Every interview opens and closes the same way, whatever was configured.
    if not sections or sections[0]["type"] != SECTION_INTRO:
        sections.insert(0, {"type": SECTION_INTRO, "minutes": 3, "count": 1})
    if not any(s["type"] == SECTION_QUESTIONS for s in sections):
        sections.append({"type": SECTION_QUESTIONS, "minutes": 4, "count": 1})
    if sections[-1]["type"] != SECTION_CLOSE:
        sections.append({"type": SECTION_CLOSE, "minutes": 1, "count": 1})

    policy_in = raw.get("tech_policy") if isinstance(raw.get("tech_policy"), dict) else {}
    penalty_in = policy_in.get("hint_penalty") if isinstance(policy_in.get("hint_penalty"), dict) else {}
    names = {"nudge": 1, "direction": 2, "concrete": 3, "solution_reveal": 4, "reveal": 4}
    hint_penalty = dict(DEFAULT_HINT_PENALTY)
    for key, value in penalty_in.items():
        level_no = names.get(str(key)) or (int(key) if str(key).isdigit() else None)
        if level_no in hint_penalty:
            hint_penalty[level_no] = _num(value, hint_penalty[level_no], 0, 3)

    duration = sum(s["minutes"] for s in sections)
    # Local addition: the role family the coding problems should fit; empty =
    # infer it from the job title and description when the plan is made.
    family_in = raw.get("role_family")
    family_in = [family_in] if isinstance(family_in, str) else family_in if isinstance(family_in, list) else []
    family_words = [str(v).strip().lower().replace("-", "").replace(" ", "") for v in family_in]
    role_families = [f for f in family_words if f in ROLE_FAMILIES]
    if "fullstack" in family_words:
        role_families += [f for f in ("backend", "frontend") if f not in role_families]
    # Local addition: the level of the spoken parts (difficulty_layers.py writes
    # it from the interview layer); unset = the same as the coding level.
    spoken = str(raw.get("interview_level") or "").upper()
    return {
        "format": fmt,
        "targetLevel": level,
        "interviewLevel": spoken if spoken in LEVELS else level,
        "roleFamilies": role_families,
        # Local addition: topics the coding problems should come from (none = standard).
        "codingTopics": normalize_coding_topics(raw.get("coding_topics")),
        "durationMinutes": round(_num(raw.get("duration_minutes"), duration, 10, 120)),
        "languages": languages,
        "sections": sections,
        "policy": {
            "hintPenalty": hint_penalty,
            "redFlagsFail": [str(f) for f in policy_in.get("red_flags_fail", ["copied_solution"])],
            "allowHints": policy_in.get("allow_hints", True) is not False,
        },
        # Candidate-facing written feedback (strengths + growth areas) — off by default (Q3).
        "candidateFeedback": bool(raw.get("candidate_feedback", False)),
        "companyFaq": [str(q) for q in raw.get("company_faq", []) if q] if isinstance(raw.get("company_faq"), list) else [],
    }


class TechTrackResolver:
    def __init__(self) -> None:
        self.prompt_store: PromptStore = Container.get(PromptStore)

    def resolve(self, track_challenge_id: Optional[int]) -> Optional[dict[str, Any]]:
        if track_challenge_id is None:
            return None
        try:
            config = self.prompt_store.get_challenge_buddy_configuration(track_challenge_id)
        except Exception as err:  # noqa: BLE001
            logger.warning("[TechTrack] alan_configuration lookup failed %s", {"trackChallengeId": track_challenge_id, "error": str(err)})
            return None
        raw = config.get("technical_interview") if isinstance(config, dict) else None
        if not isinstance(raw, dict) or raw.get("enabled") is False:
            return None
        try:
            ready = self.prompt_store.has_active_system_prompts(list(REQUIRED_TECH_PROMPT_KEYS), track_challenge_id)
        except Exception as err:  # noqa: BLE001
            logger.warning("[TechTrack] prompt probe failed %s", {"trackChallengeId": track_challenge_id, "error": str(err)})
            return None
        if not ready:
            logger.warning(
                "[TechTrack] challenge is configured for a technical interview but its tech prompts are not all "
                "active; staying on the general track %s",
                {"trackChallengeId": track_challenge_id, "requiredPromptKeys": list(REQUIRED_TECH_PROMPT_KEYS)},
            )
            return None
        return normalize_tech_config(raw)

    def config_for_session(self, track_challenge_id: Optional[int]) -> dict[str, Any]:
        """Config for a session already stamped technical_interview. The stamp
        is authoritative; if the challenge config was cleared since, the
        defaults run rather than dropping the session mid-flight."""
        try:
            config = self.prompt_store.get_challenge_buddy_configuration(track_challenge_id) if track_challenge_id else {}
        except Exception:  # noqa: BLE001
            config = {}
        raw = config.get("technical_interview") if isinstance(config, dict) else None
        return normalize_tech_config(raw or {})
