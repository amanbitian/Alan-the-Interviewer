"""Port of server/services/alan/brain/DomainInterview.ts.

Domain-expertise interview track — shared constants and contracts.

Buddy runs two tracks. The default track screens a résumé for authenticity
(M1 plan → M4 evaluator → M5 fraud scorer). The DOMAIN track screens a
candidate's hands-on proficiency with one named application inside one named
domain, using a separate prompt trio authored by the brain team:

  | step | general prompt key   | domain prompt key  |
  | ---- | -------------------- | ------------------ |
  | M1   | `m1_plan`            | `m1_domain`        |
  | M4   | `m4_evaluator_fast`  | `m4_domain`        |
  | M5   | `m5_scorer`          | `m5_scorer_domain` |

A session is on the domain track only when BOTH gates pass (see
DomainTrackResolver):

  1. the challenge carries `alan_configuration.domain_interview` with a
     non-empty domain AND application, and
  2. all three domain prompts above are ACTIVE for that challenge in
     `alan_brain_prompts`.

The gate is evaluated ONCE, at session creation, and the answer is stamped
on `alan_interview_sessions.interview_type`. Re-resolving per step would let
an admin edit mid-interview split a single session across both tracks — a
domain plan whose branch keys the general M4 cannot emit, or a general plan
scored by the domain rubric.

Everything in this file is a pure constant or pure function: no DI, no DB,
no LLM. Policies and contexts are plain dicts with the TS keys.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, Tuple, TypedDict

from buddy.services.buddy.brain.types._zod import js_trim

# `alan_interview_sessions.interview_type` for a domain-track session.
BUDDY_DOMAIN_INTERVIEW_TYPE = "domain_expertise_screen"

# `alan_brain_prompts.prompt_key` values the domain track reads.
DOMAIN_PROMPT_KEYS: Dict[str, str] = {
    "m1": "m1_domain",
    "m4": "m4_domain",
    "m5": "m5_scorer_domain",
}

# All three keys must be active on the challenge for the track to switch on.
# A challenge with only `m1_domain` seeded would generate a domain plan whose
# `ifWorkflowFragmented` branches the general M4 can never fire, and would
# then be scored against the fraud rubric — worse than staying general.
REQUIRED_DOMAIN_PROMPT_KEYS: Tuple[str, ...] = (
    DOMAIN_PROMPT_KEYS["m1"],
    DOMAIN_PROMPT_KEYS["m4"],
    DOMAIN_PROMPT_KEYS["m5"],
)

# Marker stamped on normalized domain plans; read via `is_domain_plan`.
PROMPT_SHAPE_DOMAIN = "domain"

# The 17 fixed stage ids from the product team's domain script, in script
# order. Snake_case on the wire and kept that way end to end:
# `snake_to_camel_deep` rewrites object KEYS only, and the M5 domain prompt's
# dimension→stage mapping is written against these exact strings.
DOMAIN_STAGE_IDS: Tuple[str, ...] = (
    "background_intro",
    "application_experience",
    "learning_new_apps",
    "app_capabilities",
    "input_output",
    "practical_workflow",
    "capability_mapping",
    "feature_to_task",
    "multi_step_workflow",
    "verifying_correctness",
    "expected_vs_actual",
    "automated_verification",
    "explain_to_engineer",
    "ai_performing_task",
    "edge_cases",
    "candidate_questions",
    "final_approach",
)

DomainStageId = str

_DOMAIN_STAGE_ID_SET = frozenset(DOMAIN_STAGE_IDS)


def is_domain_stage_id(stage_id: str) -> bool:
    return stage_id in _DOMAIN_STAGE_ID_SET


# Human labels for the reviewer UI — the plan shape carries no stageLabel.
DOMAIN_STAGE_LABELS: Dict[str, str] = {
    "background_intro": "Background",
    "application_experience": "Application Experience",
    "learning_new_apps": "Learning New Apps",
    "app_capabilities": "Application Capabilities",
    "input_output": "Inputs & Outputs",
    "practical_workflow": "Practical Workflow",
    "capability_mapping": "Capability Mapping",
    "feature_to_task": "Feature to Task",
    "multi_step_workflow": "Multi-step Workflow",
    "verifying_correctness": "Verifying Correctness",
    "expected_vs_actual": "Expected vs Actual",
    "automated_verification": "Automated Verification",
    "explain_to_engineer": "Explain to Engineer",
    "ai_performing_task": "AI Performing the Task",
    "edge_cases": "Edge Cases",
    "candidate_questions": "Candidate Questions",
    "final_approach": "Fresh-application Approach",
}

# The five "nice-to-have" stages the M1 domain prompt marks skippable. The
# orchestrator's drop-out gate reads `stage.skippable` off the plan; this list
# is the safety net for a plan that omits the flag, so a long interview drops
# these before it drops a must-cover stage.
DOMAIN_SKIPPABLE_STAGE_IDS: Tuple[str, ...] = (
    "learning_new_apps",
    "capability_mapping",
    "expected_vs_actual",
    "ai_performing_task",
    "edge_cases",
)

# Stages that need real hands-on experience with the job's tool to answer
# meaningfully — the ones rerouted to the `_generic` variant once the
# candidate rules that tool out. Everything else in the script is a
# `surface` stage (background, learning ability, hypotheticals, closing),
# which stays answerable either way.
#
# Used only as the fallback when an M1 plan omits `depthTier` per stage.
DOMAIN_HANDS_ON_STAGE_IDS: Tuple[str, ...] = (
    "app_capabilities",
    "input_output",
    "practical_workflow",
    "capability_mapping",
    "feature_to_task",
    "multi_step_workflow",
    "verifying_correctness",
    "expected_vs_actual",
    "automated_verification",
    "explain_to_engineer",
    "ai_performing_task",
    "edge_cases",
)

DomainDimension = Literal[
    "applicationProficiency",
    "workflowExecution",
    "systematicDecomposition",
    "outputAndVerification",
]

# The four Carlos rubric dimensions M5 domain rates, and the stages whose
# turns are the primary evidence for each. Used to build the per-dimension
# classification counts handed to M5 and to project the ratings onto
# `alan_track_scores`.
DOMAIN_DIMENSION_STAGES: Dict[str, Tuple[str, ...]] = {
    "applicationProficiency": (
        "application_experience",
        "app_capabilities",
        "learning_new_apps",
    ),
    "workflowExecution": ("practical_workflow", "multi_step_workflow"),
    "systematicDecomposition": ("capability_mapping", "feature_to_task"),
    "outputAndVerification": (
        "verifying_correctness",
        "expected_vs_actual",
        "automated_verification",
        "explain_to_engineer",
    ),
}

DOMAIN_DIMENSIONS: Tuple[str, ...] = (
    "applicationProficiency",
    "workflowExecution",
    "systematicDecomposition",
    "outputAndVerification",
)

# ───────────────────────────────────────────────────────────────────────────
# Hiring policy
# ───────────────────────────────────────────────────────────────────────────


class DomainHiringPolicy(TypedDict, total=False):
    """The thresholds the M5 domain prompt reads from `input.hiringPolicy`
    instead of hard-coding. Held here (not in the prompt) so recruiting can
    retune the bar per challenge without a prompt rewrite — the brain team's
    stated reason for externalising it.

    A challenge overrides any subset via
    `alan_configuration.domain_interview.hiring_policy`; unset keys fall back to
    DEFAULT_DOMAIN_HIRING_POLICY below.

    Shape (snake_case keys, verbatim from TS):
      must_have_signals:
        hands_on_familiarity_with_application:
          min_named_artifacts: int        — distinct named artifacts required
          artifact_definition: str        — what counts (verbatim into prompt)
          insufficient_count_stages: [str]— stages whose `insufficient`s count
          force_false_if_insufficient_count_gte: int
        described_complete_workflow_from_experience:
          force_false_if_workflow_fragmented_on_primary_and_any_fu: bool
            — when true, a `workflowFragmented` on the practical_workflow
              PRIMARY plus at least one follow-up on the same stage forces the
              signal false.
      auto_disqualifiers:
        under_five_years_experience: {enabled, threshold_years, applies_to_stages}
        never_used_domain_application: {enabled}
        background_unrelated_to_domain: {enabled}
    """

    must_have_signals: Dict[str, Any]
    auto_disqualifiers: Dict[str, Any]


# Calibration from the brain team's v3 handoff: ≥2 named artifacts, forced
# false at ≥3 `insufficient` classifications on the core stages, 5-year
# experience bar, all three auto-disqualifiers on.
DEFAULT_DOMAIN_HIRING_POLICY: Dict[str, Any] = {
    "must_have_signals": {
        "hands_on_familiarity_with_application": {
            "min_named_artifacts": 2,
            "artifact_definition": (
                "named modules / libraries / functions / features / UI paths / solvers / "
                "file types / settings specific to the application; generic domain "
                "vocabulary does not count"
            ),
            "insufficient_count_stages": [
                "application_experience",
                "app_capabilities",
                "input_output",
                "practical_workflow",
                "feature_to_task",
                "multi_step_workflow",
            ],
            "force_false_if_insufficient_count_gte": 3,
        },
        "described_complete_workflow_from_experience": {
            "force_false_if_workflow_fragmented_on_primary_and_any_fu": True,
        },
    },
    "auto_disqualifiers": {
        "under_five_years_experience": {
            "enabled": True,
            "threshold_years": 5,
            "applies_to_stages": ["background_intro", "application_experience"],
        },
        "never_used_domain_application": {"enabled": True},
        "background_unrelated_to_domain": {"enabled": True},
    },
}


def _or_empty(value: Any) -> Dict[str, Any]:
    """`{...(x ?? {})}` — what a JS object spread contributes: an object's own
    keys, an array's / string's indices, nothing for any other primitive."""
    if isinstance(value, dict):
        return value
    if isinstance(value, (list, str)):
        return {str(i): v for i, v in enumerate(value)}
    return {}


def _prop(obj: Any, key: str) -> Any:
    """`obj.key` on an arbitrary JSON value (undefined → None)."""
    return obj.get(key) if isinstance(obj, dict) else None


def _js_falsy(value: Any) -> bool:
    """`!value` — `{}` and `[]` are truthy in JS."""
    if value is None or value is False:
        return True
    if isinstance(value, (dict, list)):
        return False
    if isinstance(value, float) and value != value:
        return True
    return not value


def years_required_by_job(job_description: Optional[str]) -> Optional[int]:
    """Local addition: the minimum years of experience a job description
    states ("5+ years of experience"), or None when it states none. Uses the
    same parser the interview-difficulty setting reads."""
    if not job_description:
        return None
    from buddy.services.buddy.brain.interview_tuning import required_years

    years = required_years(job_description)
    return min(years) if years else None


def improved_default_policy(job_description: Optional[str] = None) -> Dict[str, Any]:
    """Local addition (improved fidelity mode): the default policy without a
    years-of-experience bar nobody asked for. The ported default fails anyone
    under five years even when the job never mentions experience; here the
    bar is on only when the job description states a minimum, and then it is
    that minimum."""
    years = years_required_by_job(job_description)
    base = {
        "must_have_signals": DEFAULT_DOMAIN_HIRING_POLICY["must_have_signals"],
        "auto_disqualifiers": {
            **DEFAULT_DOMAIN_HIRING_POLICY["auto_disqualifiers"],
            "under_five_years_experience": {
                **DEFAULT_DOMAIN_HIRING_POLICY["auto_disqualifiers"]["under_five_years_experience"],
                "enabled": years is not None,
                "threshold_years": years if years is not None else 5,
            },
        },
    }
    return base


def resolve_hiring_policy(override: Optional[Dict[str, Any]], job_description: Optional[str] = None) -> Dict[str, Any]:
    """Merge a per-challenge override over the default policy. Shallow per leaf
    group (a partial override of one group keeps the default's other keys), so
    a challenge can move only `threshold_years` without restating the rest.
    """
    from buddy.config import get_properties

    improved = get_properties().improved
    base = improved_default_policy(job_description) if improved else DEFAULT_DOMAIN_HIRING_POLICY
    if _js_falsy(override):
        return base
    if improved:
        resolved = _merge_policy(base, override)
        # Remember that the challenge chose the experience bar itself, so the
        # scorer does not replace it with the job description's minimum.
        dq_override = _prop(override, "auto_disqualifiers")
        if isinstance(dq_override, dict) and isinstance(dq_override.get("under_five_years_experience"), dict):
            resolved["auto_disqualifiers"]["under_five_years_experience"]["explicit"] = True
        return resolved
    return _merge_policy(base, override)


def _merge_policy(base: Dict[str, Any], override: Any) -> Dict[str, Any]:
    mh = _prop(override, "must_have_signals")
    mh = {} if mh is None else mh
    dq = _prop(override, "auto_disqualifiers")
    dq = {} if dq is None else dq
    return {
        "must_have_signals": {
            "hands_on_familiarity_with_application": {
                **base["must_have_signals"]["hands_on_familiarity_with_application"],
                **_or_empty(_prop(mh, "hands_on_familiarity_with_application")),
            },
            "described_complete_workflow_from_experience": {
                **base["must_have_signals"]["described_complete_workflow_from_experience"],
                **_or_empty(_prop(mh, "described_complete_workflow_from_experience")),
            },
        },
        "auto_disqualifiers": {
            "under_five_years_experience": {
                **base["auto_disqualifiers"]["under_five_years_experience"],
                **_or_empty(_prop(dq, "under_five_years_experience")),
            },
            "never_used_domain_application": {
                **base["auto_disqualifiers"]["never_used_domain_application"],
                **_or_empty(_prop(dq, "never_used_domain_application")),
            },
            "background_unrelated_to_domain": {
                **base["auto_disqualifiers"]["background_unrelated_to_domain"],
                **_or_empty(_prop(dq, "background_unrelated_to_domain")),
            },
        },
    }


class DomainInterviewContext(TypedDict, total=False):
    """The resolved domain context for one session, threaded from the session
    row into M1 / M4 / M5. Its mere presence is what switches each step's prompt
    key — no separate boolean flag to fall out of step with it.
    """

    # e.g. "Business Intelligence engineering".
    domain: str
    # The PRIMARY application — `applications[0]`. Every single-app consumer
    # (and every challenge configured before multi-app) reads this.
    application: str
    # The full anchor set, e.g. ["Apache Superset", "dbt", "Airflow"]. Admins
    # enter this as a comma-separated list in the challenge editor's one
    # Application field; `parse_applications` turns it into a list. M1 domain
    # v5.1 takes it as its `applications` input. Always at least one entry,
    # and `applications[0] == application`.
    applications: List[str]
    hiringPolicy: DomainHiringPolicy


_APP_SEPARATORS_RE = re.compile(r"[,;\n]")


def parse_applications(value: Any) -> List[str]:
    """Split an admin-entered application field into the anchor set.

    One text field rather than a repeater in the challenge editor, because the
    comma-separated form is what admins were already typing into it — this makes
    that do the right thing instead of sending "Apache Superset, dbt, Airflow"
    to the LLM as a single tool NAME (which would have produced a `toolSlots`
    entry no ruleout could ever match).

    Also accepts an array, for a config written directly as JSON.

    Separators are comma / semicolon / newline. Deduped case-insensitively,
    order preserved — the first entry becomes the primary application. NOT
    capped: M1 v5.1 does its own scoring and caps the anchor set at 4, and
    silently dropping an app an admin typed would be worse than letting the
    prompt rank it out.
    """
    if isinstance(value, list):
        raw = [entry if isinstance(entry, str) else "" for entry in value]
    elif isinstance(value, str):
        raw = _APP_SEPARATORS_RE.split(value)
    else:
        raw = []
    out: List[str] = []
    for entry in raw:
        clean = js_trim(entry)
        if not clean:
            continue
        if any(existing.lower() == clean.lower() for existing in out):
            continue
        out.append(clean)
    return out


def application_label(context: Dict[str, Any]) -> str:
    """How the anchor set is named to M4 and M5, whose prompts each take one
    `[application]` string. Joining is the honest rendering: M5's must-have is
    "hands-on familiarity with the application", and on a three-app job that
    question is about all three, not just the first.
    """
    apps = context.get("applications") or None
    if not apps:
        apps = [context.get("application")]
    return ", ".join(a for a in apps if js_trim(a or ""))
