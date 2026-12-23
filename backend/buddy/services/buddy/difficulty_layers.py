"""Local addition — difficulty in three layers, settable per candidate.

    overall    easy | intermediate | hard | auto   the default for both layers below
    interview  easy | intermediate | hard | auto   the spoken questions (interview_tuning)
    coding     L3 | L4 | L5 | L6 | auto            the coding round's target level
               (easy / intermediate / hard are accepted and mean L3 / L4 / L5)

Each layer can be set on the CHALLENGE (every candidate for the role) and on the
ASSIGNMENT (one candidate, table `alan_assignment_difficulty`). The most specific
setting wins:

    interview  = assignment.interview → assignment.overall
                 → challenge interview_tuning.difficulty → challenge overall → unset
    coding     = assignment.coding → assignment.overall
                 → challenge technical_interview.target_level → challenge overall → unset

Challenge-level `overall` lives at `alan_configuration.difficulty.overall`; the
challenge's interview and coding layers are the settings that already existed
(`interview_tuning.difficulty`, `technical_interview.target_level`), so existing
challenges keep working unchanged. `auto` reads the level off the job
description (`infer_level_from_job_description`).

`apply_layers` returns a copy of the challenge's `alan_configuration` with the
effective values written into those two existing settings, so every reader
(plan generator, question-bank cache, Buddy Tech) picks them up without knowing
about this module. `PromptStore.get_challenge_buddy_configuration` calls it, and
it is the only lookup those readers use. Nothing is added when nothing is set,
so a challenge and assignment without these settings behave exactly as before.
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Optional

from buddy.services.buddy.brain.interview_tuning import (
    _DIFFICULTY_ALIASES,
    AUTO,
    DEPTH_FOR_DIFFICULTY,
    _choice,
    infer_level_from_job_description,
)

logger = logging.getLogger("buddy.difficulty_layers")

LAYERS = ("overall", "interview", "coding")
CODING_LEVELS = ("L3", "L4", "L5", "L6")
LEVEL_FOR_DIFFICULTY = {"easy": "L3", "intermediate": "L4", "hard": "L5"}


def normalize_difficulty(value: Any) -> Optional[str]:
    """easy / intermediate / hard / auto (with the usual aliases), else None."""
    return _choice(value, _DIFFICULTY_ALIASES)


def normalize_coding(value: Any) -> Optional[str]:
    """L3-L6 or auto; easy / intermediate / hard map to L3 / L4 / L5."""
    if isinstance(value, str) and value.strip().upper() in CODING_LEVELS:
        return value.strip().upper()
    word = normalize_difficulty(value)
    if word == AUTO:
        return AUTO
    return LEVEL_FOR_DIFFICULTY.get(word or "")


def normalize_layers(raw: Any) -> dict[str, Optional[str]]:
    """Any input → {"overall", "interview", "coding"}; unknown values become None (unset)."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "overall": normalize_difficulty(raw.get("overall")),
        "interview": normalize_difficulty(raw.get("interview")),
        "coding": normalize_coding(raw.get("coding")),
    }


def _coding_from_difficulty(word: Optional[str]) -> Optional[str]:
    if word is None:
        return None
    return AUTO if word == AUTO else LEVEL_FOR_DIFFICULTY.get(word)


def resolve_layers(
    buddy_config: Any, assignment: Any, job_description: Optional[str] = None
) -> dict[str, Any]:
    """The effective interview difficulty and coding level, with where each came
    from: {"interview": {"value", "source"}, "coding": {"value", "source"}}.
    `value` None means "not set anywhere" (the challenge's own behaviour stands);
    `auto` is resolved against the job description here."""
    cfg = buddy_config if isinstance(buddy_config, dict) else {}
    a = normalize_layers(assignment)
    challenge_overall = normalize_difficulty((cfg.get("difficulty") or {}).get("overall")
                                             if isinstance(cfg.get("difficulty"), dict) else None)
    tuning = cfg.get("interview_tuning") if isinstance(cfg.get("interview_tuning"), dict) else {}
    tech = cfg.get("technical_interview") if isinstance(cfg.get("technical_interview"), dict) else None

    interview_candidates = [
        (a["interview"], "candidate interview"),
        (a["overall"], "candidate overall"),
        (normalize_difficulty(tuning.get("difficulty")), "challenge interview"),
        (challenge_overall, "challenge overall"),
    ]
    coding_candidates = [
        (a["coding"], "candidate coding"),
        (_coding_from_difficulty(a["overall"]), "candidate overall"),
        (normalize_coding(tech.get("target_level")) if tech else None, "challenge coding"),
        (_coding_from_difficulty(challenge_overall), "challenge overall"),
    ]
    inferred = infer_level_from_job_description(job_description)

    def first(options: list[tuple[Optional[str], str]]) -> tuple[Optional[str], Optional[str]]:
        for value, source in options:
            if value is not None:
                return value, source
        return None, None

    interview, interview_source = first(interview_candidates)
    coding, coding_source = first(coding_candidates)
    if interview == AUTO:
        interview, interview_source = inferred or "intermediate", f"{interview_source} (auto from the job description)"
    if coding == AUTO:
        coding = LEVEL_FOR_DIFFICULTY[inferred or "intermediate"]
        coding_source = f"{coding_source} (auto from the job description)"
    return {"interview": {"value": interview, "source": interview_source},
            "coding": {"value": coding, "source": coding_source}}


def apply_layers(buddy_config: Any, assignment: Any, job_description: Optional[str] = None) -> Any:
    """A copy of `alan_config` with the effective layers written into the
    existing settings. Unchanged (the same object) when nothing is set beyond
    what the challenge already says."""
    from buddy.tech.constants import normalize_coding_topics

    a = normalize_layers(assignment)
    topics = normalize_coding_topics((assignment or {}).get("codingTopics") if isinstance(assignment, dict) else None)
    cfg = buddy_config if isinstance(buddy_config, dict) else None
    challenge_overall = (cfg or {}).get("difficulty")
    if not any(a.values()) and not topics and not (isinstance(challenge_overall, dict) and challenge_overall.get("overall")):
        return buddy_config
    out = copy.deepcopy(cfg) if cfg is not None else {}
    resolved = resolve_layers(out, a, job_description)

    interview = resolved["interview"]["value"]
    if interview is not None:
        tuning = dict(out.get("interview_tuning") or {}) if isinstance(out.get("interview_tuning"), dict) else {}
        explicit_depth = tuning.get("depth") not in (None, "", AUTO)
        tuning["difficulty"] = interview
        if not explicit_depth:
            # A chosen difficulty brings its usual depth; `auto` depth would read
            # the job description instead of following the candidate's level.
            tuning["depth"] = DEPTH_FOR_DIFFICULTY[interview]
        out["interview_tuning"] = tuning

    coding = resolved["coding"]["value"]
    tech = out.get("technical_interview")
    if isinstance(tech, dict):
        tech = dict(tech)
        if coding is not None:
            tech["target_level"] = coding
        if interview is not None:
            # On a coding interview the spoken parts (deep dive, technical
            # discussion) follow the interview layer (tech/plan.py).
            tech["interview_level"] = LEVEL_FOR_DIFFICULTY[interview]
        if topics:
            # The candidate's coding topics replace the challenge's.
            tech["coding_topics"] = topics
        out["technical_interview"] = tech

    out["difficultyLayers"] = {
        "assignment": {**a, "codingTopics": topics},
        "resolved": resolved,
    }
    return out


# ── storage ──────────────────────────────────────────────────────────────────
def get_assignment_layers(track_challenge_id: Optional[int]) -> dict[str, Any]:
    """The candidate's layers plus `codingTopics` (a list; [] = the challenge's)."""
    from buddy.db import db_session
    from buddy.models.buddy.buddy_assignment_difficulty import BuddyAssignmentDifficulty

    empty: dict[str, Any] = {**{layer: None for layer in LAYERS}, "codingTopics": [], "codingRound": None,
                             "durationMinutes": None}
    if not track_challenge_id:
        return empty
    try:
        with db_session() as s:
            row = s.get(BuddyAssignmentDifficulty, int(track_challenge_id))
            if not row:
                return empty
            return {**{layer: getattr(row, layer) for layer in LAYERS}, "codingTopics": list(row.coding_topics or []),
                    "codingRound": row.coding_round, "durationMinutes": row.duration_minutes}
    except Exception as err:  # noqa: BLE001 - a lookup failure must not block an interview
        logger.warning("[DifficultyLayers] lookup failed %s", {"trackChallengeId": track_challenge_id, "error": str(err)})
        return empty


def set_assignment_layers(session: Any, track_challenge_id: int, raw: Any) -> dict[str, Any]:
    """Store (replace) one assignment's layers and coding topics inside the
    caller's session; nothing set removes the row."""
    from buddy.models.buddy.buddy_assignment_difficulty import BuddyAssignmentDifficulty
    from buddy.tech.constants import normalize_coding_topics

    from buddy.services.buddy.assignment_options import normalize_coding_round, normalize_minutes

    layers: dict[str, Any] = dict(normalize_layers(raw))
    topics = normalize_coding_topics((raw or {}).get("codingTopics") if isinstance(raw, dict) else None)
    layers["codingTopics"] = topics
    raw = raw if isinstance(raw, dict) else {}
    layers["codingRound"] = normalize_coding_round(raw.get("codingRound"))
    layers["durationMinutes"] = normalize_minutes(raw.get("durationMinutes"))
    _set_room_timer(session, int(track_challenge_id), layers["durationMinutes"])
    row = session.get(BuddyAssignmentDifficulty, int(track_challenge_id))
    if not any(layers[layer] for layer in LAYERS) and not topics and not layers["codingRound"] and not layers["durationMinutes"]:
        if row is not None:
            session.delete(row)
        return layers
    if row is None:
        row = BuddyAssignmentDifficulty(track_challenge_id=int(track_challenge_id))
        session.add(row)
    for layer in LAYERS:
        setattr(row, layer, layers[layer])
    row.coding_topics = topics or None
    row.coding_round = layers["codingRound"]
    row.duration_minutes = layers["durationMinutes"]
    return layers


def _set_room_timer(session: Any, track_challenge_id: int, minutes: Optional[int]) -> None:
    """The candidate's room timer reads the assignment's submit row: the chosen
    length, or back to the challenge's own duration when cleared."""
    from buddy.models.platform import Dv2Challenge, Dv2ChallengeSubmit, Dv2TrackChallenge

    tc = session.get(Dv2TrackChallenge, track_challenge_id)
    if tc is None or not tc.submit_id:
        return
    submit = session.get(Dv2ChallengeSubmit, tc.submit_id)
    if submit is None:
        return
    if minutes:
        submit.challenge_duration = minutes
    else:
        challenge = session.get(Dv2Challenge, tc.challenge_id)
        submit.challenge_duration = (challenge.challenge_duration if challenge else None) or submit.challenge_duration


def job_text_for_challenge(session: Any, challenge_id: int) -> str:
    """Job title + description for `auto` (local jobs share the challenge's id)."""
    from sqlalchemy import select

    from buddy.models.platform import Ms2Job, Ms2JobDetails

    job = session.get(Ms2Job, challenge_id)
    details = session.execute(select(Ms2JobDetails).where(Ms2JobDetails.job_id == challenge_id)).scalars().first()
    return " ".join(p for p in ((job.public_title if job else None),
                                (details.summarised_public_description if details else None)) if p)
