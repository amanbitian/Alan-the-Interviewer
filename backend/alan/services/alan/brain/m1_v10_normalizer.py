"""Port of server/services/alan/brain/M1V10Normalizer.ts.

M1 v10 plan-shape normalizer.

TS port of `prompts/m1_v10_normalize.py` on the brain repo's
`2905-turing-pv2.5-hardening` branch (PR #9, commit 69aa6b5).

The updated M1 prompt ("M1 v10", Aug 2026) emits a JSON shape the existing
plan schema / orchestrator does not natively consume:

  | M1 v10 emits                              | We expect                     |
  | ----------------------------------------- | ----------------------------- |
  | `branches: [{key, question}, …]`          | `branches: {key: question, …}` |
  | `candidateAddendum` as a TOP-LEVEL object | a stage inside `stages`        |
  | `closing.primaryQuestion: null`           | a string on every stage        |
  | no `openingMessage` (greeting is baked    | `openingMessage` optional, and |
  | into `opening.primaryQuestion`)           | prepended at `start()`         |

Rather than fork every consumer, this module converts a v10 plan into the
shape `PlanSchema` + `BrainOrchestrator` already understand, and stamps
`promptShape: 'v10'` on the result so the few places where behaviour must
genuinely differ (the opening greeting, the employmentSkim coverage gate,
the turn budget) can branch on the plan itself rather than on a global flag.

Why detection instead of a feature flag: `alan_brain_prompts` rows are
scoped per challenge, so one challenge can run the v10 prompt while another
still runs pv2.5 — at the same time, in the same process. A process-wide
flag cannot express that; the plan's own shape can.

Everything here is a pure function — no DI, no DB, no LLM — so it is unit
testable without a DB harness. Must NOT import `types.plan` (that module
imports this one for its branches preprocessor).
"""
from __future__ import annotations

from typing import Any

# Fallback used only when a v10 plan omits `candidateAddendum.primaryQuestion`.
CANDIDATE_ADDENDUM_DEFAULT = (
    "Before we finish, is there anything about your background or experience "
    "that you would like to add or clarify?"
)

# Fallback used only when a v10 plan's `opening.primaryQuestion` is empty.
OPENING_STAGE_DEFAULT_PRIMARY = "Could you confirm the city you're currently based in?"

# Safety default written only when a v10 plan omits `closingMessage`.
CLOSING_MESSAGE_DEFAULT = (
    "Thanks for your time today. Our team will review everything and follow up "
    "in the coming days."
)

# Marker written onto normalized plans; read by PlanGenerator + BrainOrchestrator.
PROMPT_SHAPE_V10 = "v10"

Json = dict


# JS `String.prototype.trim` whitespace set (Python's `strip()` also eats \x1c-\x1f
# and \x85 but keeps \ufeff).
_JS_WS = "\t\n\x0b\x0c\r \xa0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B)) + "\u2028\u2029\u202f\u205f\u3000\ufeff"


def _js_trim(s: str) -> str:
    return s.strip(_JS_WS)


def _is_object(value: Any) -> bool:
    return isinstance(value, dict)


def _as_stages(plan: Json) -> list[Json]:
    stages = plan.get("stages")
    return [s for s in stages if _is_object(s)] if isinstance(stages, list) else []


def _is_blank(value: Any) -> bool:
    return not isinstance(value, str) or len(_js_trim(value)) == 0


def is_v10_plan_shape(value: Any) -> bool:
    """True when a parsed M1 response carries the v10 shape. Any ONE of these is
    conclusive — pv2.5 and every earlier prompt emit a branches DICT, put no
    `candidateAddendum` at the top level, and always author a closing question:

      1. a top-level `candidateAddendum` object, or
      2. any stage whose `branches` is an ARRAY, or
      3. no `openingMessage` AND a `closing` stage with no primaryQuestion.

    Run this AFTER the shared key normalisers (snake_to_camel_deep et al) so the
    keys inspected here are already camelCase.
    """
    if not _is_object(value):
        return False

    if _is_object(value.get("candidateAddendum")):
        return True

    stages = _as_stages(value)
    if any(isinstance(stage.get("branches"), list) for stage in stages):
        return True

    closing = next((stage for stage in stages if stage.get("stageId") == "closing"), None)
    if (
        closing is not None
        and _is_blank(closing.get("primaryQuestion"))
        and _is_blank(value.get("openingMessage"))
    ):
        return True

    return False


def normalize_v10_plan(value: Any) -> Any:
    """Convert a v10 plan into the shape `PlanSchema` validates and the
    orchestrator consumes. Returns a NEW top-level object (stage objects are
    mutated in place, matching the Python original).

    Steps:
      1. every stage's `branches` array becomes a dict (see `branches_to_record`);
      2. an empty `opening.primaryQuestion` gets the canonical city question;
      3. `closing.primaryQuestion` is deliberately LEFT empty — v10 says closing
         is a non-evidence sign-off, and when `candidateAddendum` is present it
         is the real last candidate-facing question. Filling closing here would
         produce a duplicate wrap-up. `BrainOrchestrator.next_stage_idx` skips
         stages with no primaryQuestion and the run ends on `closingMessage`;
      4. the top-level `candidateAddendum` object is folded in as a substantive
         stage immediately before `closing`;
      5. `openingMessage` is intentionally NOT synthesised — v10 bakes the
         greeting into `opening.primaryQuestion`, and `promptShape: 'v10'` tells
         `BrainOrchestrator.start()` not to prepend its own;
      6. `closingMessage` is safety-filled only when absent.
    """
    if not _is_object(value):
        return value
    plan: Json = dict(value)
    stages = _as_stages(plan)

    for stage in stages:
        stage["branches"] = branches_to_record(stage.get("branches"))
        if stage.get("stageId") == "opening" and _is_blank(stage.get("primaryQuestion")):
            stage["primaryQuestion"] = OPENING_STAGE_DEFAULT_PRIMARY

    addendum = plan.get("candidateAddendum")
    if _is_object(addendum):
        primary_question = (
            CANDIDATE_ADDENDUM_DEFAULT
            if _is_blank(addendum.get("primaryQuestion"))
            else addendum["primaryQuestion"]
        )
        addendum_stage: Json = {
            "stageId": "candidateAddendum" if _is_blank(addendum.get("stageId")) else addendum["stageId"],
            "stageLabel": "Candidate Addendum",
            "stageType": "substantive",
            "targetClaim": None,
            "depthBudget": 0,
            # The brain's Python normalizer marks this stage skippable. We do NOT:
            # in a v10 plan `closing` carries no question, so the addendum is the
            # LAST thing the candidate is asked. Our runtime drop-out
            # (`should_skip_stage`) would routinely drop it on a 10-12 question plan
            # and end the interview without the designed final invitation. It is a
            # single depth-0 turn, so keeping it required costs one question.
            "skippable": False,
            "primaryQuestion": primary_question,
            "branches": {},
        }
        closing_idx = next(
            (i for i, stage in enumerate(stages) if stage.get("stageId") == "closing"), -1
        )
        if closing_idx < 0:
            stages.append(addendum_stage)
        else:
            stages.insert(closing_idx, addendum_stage)
        plan.pop("candidateAddendum", None)

    plan["stages"] = stages
    if _is_blank(plan.get("closingMessage")):
        plan["closingMessage"] = CLOSING_MESSAGE_DEFAULT
    plan["promptShape"] = PROMPT_SHAPE_V10
    return plan


def branches_to_record(value: Any) -> dict[str, Any]:
    """Coerce a `branches` value to the record shape, accepting BOTH the v10 array
    (`[{key, question}]`) and every earlier dict shape. Unknown keys and empty
    questions are dropped rather than kept:

      - an unknown key (M1 inventing `ifDepartureUnclear`) would fail the
        branch-key record validation and take the WHOLE plan down — one drifted
        key out of ~120 on a v10 plan is not worth a degraded interview;
      - an empty question would be handed to the candidate as a blank
        interviewer turn (`get_level1_branch` returns `{question: ''}`, which is
        truthy) and stall the session.

    Exported so `PlanSchema` can reuse it as a preprocessor — that way plans
    loaded back from `alan_interview_plans.plan_json` are coerced too, not just
    freshly generated ones.
    """
    pairs: list[tuple[Any, Any]] = []
    if isinstance(value, list):
        for item in value:
            if not _is_object(item):
                continue
            # `{key, question}` is the v10 shape; a nested `branches` alongside it
            # is not something v10 authors, but pass it through if it shows up.
            pairs.append(
                (
                    item.get("key"),
                    {"question": item.get("question"), "branches": item.get("branches")}
                    if "branches" in item
                    else item.get("question"),
                )
            )
    elif _is_object(value):
        pairs.extend(value.items())
    else:
        return {}

    out: dict[str, Any] = {}
    for raw_key, raw_value in pairs:
        if not isinstance(raw_key, str) or raw_key not in KNOWN_BRANCH_KEYS:
            continue
        if isinstance(raw_value, str):
            if len(_js_trim(raw_value)) > 0:
                out[raw_key] = raw_value
            continue
        if not _is_object(raw_value):
            continue
        question = raw_value.get("question")
        if not isinstance(question, str) or len(_js_trim(question)) == 0:
            continue
        out[raw_key] = {
            "question": question,
            "branches": _nested_branches_to_record(raw_value.get("branches")),
        }
    return out


def _nested_branches_to_record(value: Any) -> dict[str, str]:
    """Level-2 branches are plain strings only; same key filtering as level 1."""
    flat = branches_to_record(value)
    out: dict[str, str] = {}
    for key, entry in flat.items():
        if isinstance(entry, str):
            out[key] = entry
        elif _is_object(entry) and isinstance(entry.get("question"), str):
            # Depth 3+ is never authored in the plan (it falls through to the
            # dynamic Haiku path), so flatten rather than reject.
            out[key] = entry["question"]
    return out


# The branch keys the orchestrator can route to. Kept in sync with
# `BranchKeySchema` in types/plan — declared here (not imported) because
# types/plan imports this module for its preprocessor, and the cycle would
# leave the set undefined at module-init time.
KNOWN_BRANCH_KEYS: frozenset[str] = frozenset(
    [
        "ifTooGeneric",
        "ifScopeMismatch",
        "ifDateConflict",
        "ifGapOrOverlap",
        "ifInconsistent",
        "ifEvasive",
        "ifOwnershipUnclear",
        "ifMetricUnverified",
        "ifKnowledgeThin",
        "ifNoCompanyNamed",
        "ifDepartureVague",
        # Domain-expertise track (M1 domain plan). `ifEvasive` is shared with the
        # general set; these three are domain-only.
        "ifInsufficient",
        "ifWorkflowFragmented",
        "ifVerificationSubjective",
    ]
)
