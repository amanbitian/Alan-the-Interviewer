"""Local addition — an optional short coding round for spoken-only roles
(data science, quant research, ...).

A challenge without a coding interview can set

    alan_configuration.coding_round = {"enabled": true, "minutes": 15, "topics": ["dynamic_programming"]}

(or simply `true` / "short"). The interview then runs on the Buddy Tech engine:
the role's own question bank is asked as a spoken technical screen (as many
questions as fit the challenge's duration, spread across the bank), followed by
one coding problem fitted to the role and level (problem_bank.choose_from_pool:
chosen topics, then difficulty, then role family). The coding round adds
`minutes` to the interview. Off by default: a challenge without the key is
unchanged.

Applied in `PromptStore.get_challenge_buddy_configuration` before the
per-candidate layers (difficulty_layers.py), which can then set the coding level
and topics for one candidate.
"""
from __future__ import annotations

from typing import Any, Optional

DEFAULT_MINUTES = 15
MINUTES_PER_SPOKEN_QUESTION = 2.5


def settings(config: Any) -> Optional[dict[str, Any]]:
    """{"minutes", "topics"} when the challenge asks for a coding round, else None."""
    raw = config.get("coding_round") if isinstance(config, dict) else None
    if raw is True or (isinstance(raw, str) and raw.strip().lower() in ("short", "on", "true", "yes")):
        raw = {"enabled": True}
    if not isinstance(raw, dict) or raw.get("enabled") is False or not raw:
        return None
    if "enabled" in raw and not raw.get("enabled"):
        return None
    from buddy.tech.constants import normalize_coding_topics

    try:
        minutes = int(raw.get("minutes") or DEFAULT_MINUTES)
    except (TypeError, ValueError):
        minutes = DEFAULT_MINUTES
    return {"minutes": max(10, min(minutes, 30)), "topics": normalize_coding_topics(raw.get("topics"))}


def _bank_questions(config: dict[str, Any]) -> list[dict[str, str]]:
    bank = config.get("question_bank")
    out = []
    for i, q in enumerate(bank if isinstance(bank, list) else []):
        q = {"question": q} if isinstance(q, str) else q
        if isinstance(q, dict) and str(q.get("question") or "").strip():
            out.append({"id": str(q.get("id") or f"Q{i + 1:02d}"), "question": str(q["question"]).strip(),
                        "competency": str(q.get("competency") or "")})
    return out


def _spread(items: list, n: int) -> list:
    """n items evenly spread across the list (keeps the bank's order)."""
    if n >= len(items):
        return list(items)
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def apply_coding_round(config: Any, job_text: str = "", duration_minutes: Optional[int] = None) -> Any:
    """A copy of `config` with a `technical_interview` built from the role's
    question bank plus one coding section; unchanged when no round is asked for
    or the challenge already has a coding interview."""
    s = settings(config)
    if s is None or isinstance(config.get("technical_interview"), dict):
        return config
    from buddy.services.buddy.brain.interview_tuning import AUTO, infer_level_from_job_description
    from buddy.services.buddy.difficulty_layers import LEVEL_FOR_DIFFICULTY, normalize_difficulty

    duration = int(duration_minutes or 35)
    spoken_minutes = max(8, duration - 6)
    questions = _bank_questions(config)
    sections: list[dict[str, Any]] = [{"type": "intro", "minutes": 2, "count": 1}]
    if questions:
        n = max(3, min(len(questions), round(spoken_minutes / MINUTES_PER_SPOKEN_QUESTION)))
        sections.append({"type": "tech_discussion", "minutes": spoken_minutes, "count": 1,
                         "questions": _spread(questions, n)})
    else:
        # No written bank (e.g. "auto"): a résumé deep dive is the spoken part.
        sections.append({"type": "experience_deep_dive", "minutes": min(spoken_minutes, 12), "count": 1})
    sections += [
        {"type": "coding", "minutes": s["minutes"], "count": 1},
        {"type": "candidate_questions", "minutes": 3, "count": 1},
        {"type": "close", "minutes": 1, "count": 1},
    ]
    tuning = config.get("interview_tuning") if isinstance(config.get("interview_tuning"), dict) else {}
    word = normalize_difficulty(tuning.get("difficulty"))
    if word in (None, AUTO):
        word = infer_level_from_job_description(job_text) or "intermediate"
    out = dict(config)
    out["technical_interview"] = {
        "format": "coding",
        "target_level": LEVEL_FOR_DIFFICULTY.get(word, "L4"),
        "sections": sections,
        "duration_minutes": duration + s["minutes"],
        "coding_topics": s["topics"],
        "source": "coding_round",
    }
    return out
