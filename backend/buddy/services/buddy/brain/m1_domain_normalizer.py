"""Port of server/services/alan/brain/M1DomainNormalizer.ts.

M1 domain plan-shape normalizer.

The M1 domain prompt emits a plan built for the brain team's own harness,
not for this orchestrator:

  | M1 domain emits                          | PlanSchema / orchestrator wants  |
  | ---------------------------------------- | -------------------------------- |
  | `sessionMeta: {domain, application}`     | top-level `candidateName`,`role` |
  | no `stageLabel`                          | a label on every stage           |
  | no `openingMessage` (greeting is baked   | optional, prepended at `start()` |
  | into `background_intro.primaryQuestion`) |                                  |
  | no `closingMessage`                      | optional, spoken at end-of-plan  |
  | `stageIndex` / `timeBlock` / `planVersion`| ignored                         |

Same approach as M1V10Normalizer: convert once, here, and stamp
`promptShape: 'domain'` so the handful of places whose behaviour must differ
(the opening greeting, the turn budget, the M4 prompt key) can branch on the
plan itself — including on a later turn, when the plan is re-read from
`plan_json` and no DB config lookup is in scope.

Pure functions only — no DI, no DB, no LLM.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional, TypedDict

from buddy.services.buddy.brain.domain_interview import (
    DOMAIN_HANDS_ON_STAGE_IDS,
    DOMAIN_SKIPPABLE_STAGE_IDS,
    DOMAIN_STAGE_IDS,
    DOMAIN_STAGE_LABELS,
    PROMPT_SHAPE_DOMAIN,
    is_domain_stage_id,
)
from buddy.services.buddy.brain.m1_v10_normalizer import branches_to_record

Json = dict


# JS `String.prototype.trim` whitespace set (Python's `strip()` also eats \x1c-\x1f
# and \x85 but keeps \ufeff).
_JS_WS = "\t\n\x0b\x0c\r \xa0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B)) + "\u2028\u2029\u202f\u205f\u3000\ufeff"


def _js_trim(s: str) -> str:
    return s.strip(_JS_WS)


def _is_object(value: Any) -> bool:
    return isinstance(value, dict)


def _is_blank(value: Any) -> bool:
    return not isinstance(value, str) or len(_js_trim(value)) == 0


def _as_stages(plan: Json) -> list[Json]:
    stages = plan.get("stages")
    return [s for s in stages if _is_object(s)] if isinstance(stages, list) else []


# Warm sign-off spoken after the last domain stage.
DOMAIN_CLOSING_MESSAGE_DEFAULT = (
    "Thanks for walking me through all of that — really useful. Our team will "
    "review and follow up in the coming days."
)

# camelCase spelling → canonical snake_case stage id.
#
# The M1 domain prompt is internally inconsistent: its §17-STAGES list and the
# M5 domain dimension→stage mapping both use snake_case (`practical_workflow`),
# while its Rule 10 says "use camelCase for ... stageId values". Rather than
# bet on which one a given model follows, accept both and canonicalise to the
# snake_case form M5 is written against.
CAMEL_TO_DOMAIN_STAGE_ID: dict[str, str] = {
    re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), stage_id): stage_id
    for stage_id in DOMAIN_STAGE_IDS
}


def canonical_domain_stage_id(raw: Any) -> Optional[str]:
    """Canonical snake_case id for a stage id in either spelling, else None."""
    if not isinstance(raw, str):
        return None
    trimmed = _js_trim(raw)
    if is_domain_stage_id(trimmed):
        return trimmed
    return CAMEL_TO_DOMAIN_STAGE_ID.get(trimmed)


# JS /i without `u` folds ASCII only (no "ı"/"İ" ↔ "i" matching) — hence re.ASCII.
_PLAN_VERSION_DOMAIN = re.compile(r"^m1[_-]?domain", re.IGNORECASE | re.ASCII)


def is_domain_plan_shape(value: Any) -> bool:
    """True when a parsed M1 response carries the domain shape. Any ONE is
    conclusive — no general M1 prompt emits a `sessionMeta` object, a
    `planVersion` of `M1_domain_*`, or a stage from the domain script.

    Run AFTER the shared key normalisers so the keys inspected are camelCase.
    """
    if not _is_object(value):
        return False

    plan_version = value.get("planVersion")
    if isinstance(plan_version, str) and _PLAN_VERSION_DOMAIN.search(plan_version):
        return True

    meta = value.get("sessionMeta")
    if _is_object(meta) and not _is_blank(meta.get("domain")) and not _is_blank(meta.get("application")):
        return True

    return any(canonical_domain_stage_id(stage.get("stageId")) is not None for stage in _as_stages(value))


class DomainPlanContext(TypedDict, total=False):
    # From the résumé claims — the domain plan carries no candidate name.
    candidateName: str
    # From the challenge config, so the plan's `role` is never empty.
    domain: str
    application: str
    # The configured anchor set. Only a FALLBACK: when M1 v5.1 emits its own
    # `sessionMeta.applications` that wins, because the prompt scores each app
    # against the JD and the résumé and may deliberately land somewhere else
    # (its Rule 4a adds the candidate's own tool to a job's tool, on purpose).
    applications: list[str]


def normalize_domain_plan(value: Any, context: DomainPlanContext) -> Any:
    """Convert an M1 domain plan into the shape `PlanSchema` validates and
    `BrainOrchestrator` consumes.

    Stages that carry no usable primary question are dropped rather than kept:
    `next_stage_idx` skips a question-less stage anyway, and keeping them would
    inflate the "required turns ahead" count that decides whether a skippable
    stage survives the drop-out gate.
    """
    if not _is_object(value):
        return value
    plan: Json = dict(value)
    meta: Json = plan["sessionMeta"] if _is_object(plan.get("sessionMeta")) else {}

    domain = context.get("domain") if _is_blank(meta.get("domain")) else _js_trim(meta["domain"])
    application = (
        context.get("application") if _is_blank(meta.get("application")) else _js_trim(meta["application"])
    )

    stages: list[Json] = []
    for stage in _as_stages(plan):
        # M1 v5.1 emits `primaryQuestion_specific` as the authoritative text and
        # may omit the bare `primaryQuestion` entirely. Everything downstream (the
        # turn writer, M5's evidence log, the reviewer transcript) reads
        # `primaryQuestion`, so fill it from the specific variant before the
        # blank-question drop below — otherwise every v5.1 stage is discarded.
        if _is_blank(stage.get("primaryQuestion")):
            stage["primaryQuestion"] = (
                "" if _is_blank(stage.get("primaryQuestionSpecific")) else stage["primaryQuestionSpecific"]
            )
        if _is_blank(stage.get("primaryQuestion")):
            continue
        canonical_id = canonical_domain_stage_id(stage.get("stageId"))
        # An off-script stage id is kept as-is rather than dropped: the stage still
        # carries a real question, and M5 domain simply finds no dimension mapping
        # for it (its rubric reasons over the stages it recognises).
        raw_id = stage.get("stageId")
        if canonical_id is not None:
            stage_id = canonical_id
        elif isinstance(raw_id, str) and _js_trim(raw_id):
            stage_id = _js_trim(raw_id)
        else:
            stage_id = f"domainStage{len(stages)}"

        stage["stageId"] = stage_id
        stage["stageType"] = "substantive"
        if _is_blank(stage.get("stageLabel")):
            label = DOMAIN_STAGE_LABELS.get(stage_id)
            stage["stageLabel"] = label if label is not None else _humanise(stage_id)
        if not isinstance(stage.get("targetClaim"), str):
            stage["targetClaim"] = None
        stage["depthBudget"] = _clamp_depth_budget(stage.get("depthBudget"))
        if not isinstance(stage.get("skippable"), bool):
            stage["skippable"] = stage_id in DOMAIN_SKIPPABLE_STAGE_IDS
        _normalize_tool_fields(stage, stage_id)
        stage["branches"] = branches_to_record(stage.get("branches"))
        stages.append(stage)

    plan["stages"] = stages
    plan["candidateName"] = context.get("candidateName") if _is_blank(plan.get("candidateName")) else plan["candidateName"]
    # `role` is reviewer-facing prose and feeds M4's compact context ("Role: …").
    # The domain pair is the honest answer here — this interview is not scoped to
    # a job title, it is scoped to a domain and one application inside it.
    plan["role"] = f"{domain} · {application}" if _is_blank(plan.get("role")) else plan["role"]
    # Multi-app mode: keep the whole anchor set, and make sure `application`
    # still names the top anchor so every single-app consumer is unchanged.
    # M1's own anchor set wins; the configured list is the fallback for a plan
    # that echoed only the singular field.
    configured = context.get("applications")
    applications = _normalize_applications(
        meta.get("applications")
        if len(_string_array(meta.get("applications"))) > 0
        else (configured if configured is not None else []),
        application,
    )
    plan["sessionMeta"] = {
        **meta,
        "domain": domain,
        "application": applications[0] if len(applications) > 0 else application,
        "applications": applications,
    }
    # No `openingMessage`: the domain script bakes the greeting into
    # `background_intro.primaryQuestion` ("Hey Priya — thanks for joining
    # today. To start, …"). `is_domain_plan` stops `start()` prepending a second.
    if _is_blank(plan.get("closingMessage")):
        plan["closingMessage"] = DOMAIN_CLOSING_MESSAGE_DEFAULT
    plan["promptShape"] = PROMPT_SHAPE_DOMAIN
    return plan


def _normalize_tool_fields(stage: Json, stage_id: str) -> None:
    """Collapse M1's two tool-slot spellings onto one array and fill the fallback
    pools, so the runtime never has to branch on which mode produced the plan.

    `toolSlot` (singular object) is what single-app plans emit and what the
    brain team kept for back-compat; `toolSlots` (array) is multi-app mode.
    Both mean the same thing to the orchestrator: which job tools does this
    stage name, so which ruleouts should reroute it.
    """
    slots: list[dict[str, Any]] = []

    def push(value: Any, default_role: str) -> None:
        # The brain team's reference orchestrator accepts a bare string here
        # ("toolSlot": "Apache Superset") because some M1 outputs emit that
        # instead of the object, and a dropped slot means a stage that never
        # reroutes.
        slot = {"jobTool": value} if isinstance(value, str) else value
        if not _is_object(slot):
            return
        job_tool = _js_trim(slot.get("jobTool")) if isinstance(slot.get("jobTool"), str) else ""
        if not job_tool:
            return
        if any(s["jobTool"].lower() == job_tool.lower() for s in slots):
            return
        slots.append(
            {
                "jobTool": job_tool,
                "role": slot["role"] if isinstance(slot.get("role"), str) else default_role,
            }
        )

    # Singular first: `resumeAlternatives` / `jdSiblingTools` are documented as
    # alternatives for the PRIMARY slot, so the primary has to be slots[0] when
    # a plan somehow carries both spellings.
    push(stage.get("toolSlot"), "primary")
    if isinstance(stage.get("toolSlots"), list):
        for entry in stage["toolSlots"]:
            push(entry, "secondary")
    stage.pop("toolSlot", None)
    stage["toolSlots"] = slots

    stage["resumeAlternatives"] = _string_array(stage.get("resumeAlternatives"))
    stage["jdSiblingTools"] = _string_array(stage.get("jdSiblingTools"))

    # The prompt writes snake_case `hands_on`; the plan schema is camelCase
    # throughout. Fall back to the script's own surface/hands_on split when the
    # model omits the field — without a tier, a hands_on stage would never be
    # rerouted after a ruleout.
    raw_tier = stage["depthTier"].lower() if isinstance(stage.get("depthTier"), str) else ""
    if raw_tier.startswith("hands"):
        stage["depthTier"] = "handsOn"
    elif raw_tier == "surface":
        stage["depthTier"] = "surface"
    else:
        stage["depthTier"] = "handsOn" if stage_id in DOMAIN_HANDS_ON_STAGE_IDS else "surface"

    if _is_blank(stage.get("primaryQuestionSpecific")):
        stage["primaryQuestionSpecific"] = stage.get("primaryQuestion")
    if not isinstance(stage.get("primaryQuestionGeneric"), str):
        stage.pop("primaryQuestionGeneric", None)


def _string_array(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for entry in value:
        if not isinstance(entry, str):
            continue
        clean = _js_trim(entry)
        if clean and clean not in out:
            out.append(clean)
    return out


def _normalize_applications(value: Any, fallback: Optional[str]) -> list[str]:
    """Anchor set, de-duped, with the single-app value as the guaranteed first entry."""
    lst = _string_array(value)
    primary = _js_trim(fallback if fallback is not None else "")
    if primary and not any(a.lower() == primary.lower() for a in lst):
        lst.insert(0, primary)
    return lst


_JS_PARSE_INT = re.compile(rf"^[{_JS_WS}]*([+-]?[0-9]+)")


def _js_parse_int(value: str) -> float:
    """`Number.parseInt(value, 10)` semantics: leading integer, else NaN."""
    m = _JS_PARSE_INT.match(value)
    return float(int(m.group(1))) if m else math.nan


def _clamp_depth_budget(value: Any) -> int:
    """The domain prompt allocates depth 0-3. Anything else (a model emitting 5, or
    a string "2") is clamped rather than passed through, because an out-of-range
    value fails `DepthBudgetSchema` and takes the WHOLE plan down."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        n = float(value)
    elif isinstance(value, str):
        n = _js_parse_int(value)
    else:
        n = math.nan
    if not math.isfinite(n):
        return 1
    if n <= 0:
        return 0
    if n >= 3:
        return 3
    # Math.round: halves round up (not banker's rounding).
    return int(math.floor(n + 0.5))


def _humanise(stage_id: str) -> str:
    s = re.sub(r"[_-]+", " ", stage_id)
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return re.sub(r"\b\w", lambda m: m.group(0).upper(), s, flags=re.ASCII)
