"""Port of server/services/alan/brain/M5LightweightScorer.ts.

M5 v3 Tier 2 — the lightweight classifier (prompt `m5_scorer_lightweight`).

A narrow, cheap LLM call (gpt-5.4-mini per the brain team's Oct 20
decision) that looks ONLY at the five location signals, the candidate's
first ~6 turns, Buddy's last ~6 turns and the candidate-turn count, and
answers three questions: do the location signals disagree, did the
candidate explicitly quit, and did the interview reach a natural close.
It never sees a claim thread and never judges content — that is Tier 3's
job.

Its verdict (FAKE / UNCERTAIN / CLEAN / INCOMPLETE) is one vote in the
max-severity combination (`m5_tiered_rules.combine_tiers`): CLEAN never wins,
UNCERTAIN or FAKE can veto a Tier 3 REAL, and INCOMPLETE — a session Buddy
never wrapped up — outranks everything. A failed call is reported by the
pipeline as an ERROR tier, which never wins either — the brain team's Oct
16 fix, after a Tier 2 outage was observed overriding successful Tier 3
REAL verdicts.

The completion check moved here from the Tier 3 prompt's "pre-gate" on
Oct 20 (brain commit 6ec3a6e): Tier 3 keeps its own `interviewCompletion`
block, but only the explicit-quit regex over it drives a rule (ABD).

The ACTIVE `m5_scorer_lightweight` row is also the gate for the whole
tiered path (see `BrainScoringPipeline.run`): activating it in the Buddy AI
Prompts admin, together with the v4.5 `m5_scorer` and the v6.1
`m5_scorer_summary` rows, IS the rollout switch for a challenge.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Literal, Optional, TypedDict, get_args

from pydantic import BaseModel, ConfigDict, field_validator

from buddy.container import Container
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore, SystemPromptConfig
from buddy.services.buddy.brain.scoring.m5_aggregator import (
    JS_UNDEFINED,
    JS_WS,
    js_json_dumps,
    js_number_str,
    js_slice,
    js_string,
    js_trim,
)
from buddy.services.buddy.brain.types._zod import safe_parse

logger = logging.getLogger("buddy.m5_lightweight_scorer")

M5_LIGHTWEIGHT_PROMPT_KEY = "m5_scorer_lightweight"

Tier2Verdict = Literal["FAKE", "UNCERTAIN", "CLEAN", "INCOMPLETE"]
Tier2VerdictSchema = Tier2Verdict
_TIER2_VERDICTS = get_args(Tier2Verdict)

#: The prompt's `interview_completion` vocabulary.
Tier2Completion = Literal["completed", "cut_off", "candidate_abandoned", "technical_failure"]
Tier2CompletionSchema = Tier2Completion
_TIER2_COMPLETIONS = get_args(Tier2Completion)

_ISO2_RE = re.compile(r"^[A-Z]{2}$")
_WS_DASH_RE = re.compile(r"(?:" + JS_WS + r"|-)+")  # JS /[\s-]+/g with JS's \s set


def _coerced_boolean(v: Any) -> bool:
    """`CoercedBooleanSchema`."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        t = js_trim(v).lower()
        if t in ("true", "yes", "1"):
            return True
        if t in ("false", "no", "0", ""):
            return False
    if isinstance(v, (int, float)):
        return v != 0
    return False


def _coerced_iso2(v: Any) -> Optional[str]:
    """`CoercedIso2Schema`."""
    if not isinstance(v, str):
        return None
    t = js_trim(v).upper()
    return t if _ISO2_RE.match(t) else None


class M5LightweightOutput(BaseModel):
    """The prompt's output, camelCased (`snake_to_camel_deep` runs first). The
    verdict is the only field the pipeline decides on; the rest is persisted
    for the reviewer and the audit trail.

    A present-but-unrecognised verdict reads as UNCERTAIN — a port of
    `pipeline.tier2_lightweight` (`verdict not in (FAKE, UNCERTAIN, CLEAN,
    INCOMPLETE) → UNCERTAIN`). A missing or unrecognised
    `interview_completion` reads as None (unknown), never as a guess. An
    UNPARSEABLE response is NOT read as UNCERTAIN here: the scorer throws, the
    pipeline records an ERROR tier, and the verdict is unaffected. (The
    reference treats a non-JSON body as `{}` → UNCERTAIN, which lets a garbled
    response from a 500-token model hold a clean session for review; that sits
    on the wrong side of the brain team's own "infra errors never win" rule, so
    it is not copied. Recorded as a divergence.)
    """

    # zod's default object mode strips unknown keys.
    model_config = ConfigDict(extra="ignore")

    verdict: str = "UNCERTAIN"
    locationMismatch: bool = False
    candidateStatedLocation: Optional[str] = None
    explicitAbandonment: bool = False
    interviewCompletion: Optional[str] = None
    reasoning: str = ""

    @field_validator("verdict", mode="before")
    @classmethod
    def _verdict(cls, v: Any) -> str:
        v = js_trim(v).upper() if isinstance(v, str) else v
        return v if isinstance(v, str) and v in _TIER2_VERDICTS else "UNCERTAIN"  # .catch('UNCERTAIN')

    @field_validator("locationMismatch", "explicitAbandonment", mode="before")
    @classmethod
    def _bool(cls, v: Any) -> bool:
        return _coerced_boolean(v)

    @field_validator("candidateStatedLocation", mode="before")
    @classmethod
    def _iso2(cls, v: Any) -> Optional[str]:
        return _coerced_iso2(v)

    @field_validator("interviewCompletion", mode="before")
    @classmethod
    def _completion(cls, v: Any) -> Optional[str]:
        v = _WS_DASH_RE.sub("_", js_trim(v).lower()) if isinstance(v, str) else None
        return v if v in _TIER2_COMPLETIONS else None  # .nullable().catch(null)

    @field_validator("reasoning", mode="before")
    @classmethod
    def _reasoning(cls, v: Any) -> str:
        return js_trim(v) if isinstance(v, str) else ""


M5LightweightOutputSchema = M5LightweightOutput


class M5LightweightScorerArgs(TypedDict):
    sessionId: str
    locationSignals: dict[str, Any]
    #: First ~6 candidate turns joined by ` <|turn|> `; may be ''.
    openingTurns: str
    #: Last ~6 interviewer turns joined by ` <|turn|> `; '' reads as cut_off.
    closingTurns: str
    #: Every candidate turn in the transcript (context only for the prompt).
    candidateTurnCount: int
    trackChallengeId: Optional[int]


class M5LightweightScorerOutcome(TypedDict):
    output: dict[str, Any]
    inputTokens: int
    outputTokens: int
    latencyMs: int
    repaired: bool
    promptVersion: str
    modelName: Optional[str]


def _issues(err: Any) -> list[Any]:
    errors = getattr(err, "errors", None)
    if callable(errors):
        try:
            return list(errors())
        except Exception:  # noqa: BLE001
            pass
    return [str(err)]


class M5LightweightScorer:
    def __init__(self, brain: Optional[BrainLlmClient] = None, prompt_store: Optional[PromptStore] = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def resolve_prompt(self, track_challenge_id: Optional[int]) -> Optional[SystemPromptConfig]:
        """The active `m5_scorer_lightweight` row for this challenge, or None when
        none is configured. Doubles as the M5 v3 path gate.
        """
        return self.prompt_store.try_get_system_prompt_with_model(M5_LIGHTWEIGHT_PROMPT_KEY, track_challenge_id)

    def score(self, args: dict[str, Any]) -> M5LightweightScorerOutcome:
        from buddy.services.buddy.brain.build_info import BUDDY_BUILD_TAG, short_sha
        from buddy.services.buddy.brain.json_repair import parse_or_repair_plan_json, snake_to_camel_deep

        build_tag = BUDDY_BUILD_TAG if isinstance(BUDDY_BUILD_TAG, dict) else dict(vars(BUDDY_BUILD_TAG))
        resolved = self.resolve_prompt(args.get("trackChallengeId"))
        if not resolved:
            tcid = args.get("trackChallengeId")
            raise RuntimeError(
                f"[brain/M5LightweightScorer] no active {M5_LIGHTWEIGHT_PROMPT_KEY} prompt for "
                f"trackChallengeId={js_number_str(tcid) if tcid is not None else 'null'}"
            )
        system_prompt = resolved.content
        model_name = resolved.modelName
        prompt_id = resolved.promptId
        prompt_version = resolved.version
        prompt_sha = short_sha(system_prompt)
        logger.info(
            "[brain/M5LightweightScorer] M5 tier 2 prompt resolved %s",
            {
                "sessionId": args.get("sessionId"),
                "promptKey": M5_LIGHTWEIGHT_PROMPT_KEY,
                "promptId": prompt_id,
                "promptVersion": prompt_version,
                "promptSha": prompt_sha,
                "promptChars": len(system_prompt),
                "model": model_name,
                "trackChallengeId": args.get("trackChallengeId"),
                "openingTurnsChars": len(args.get("openingTurns") or ""),
                "closingTurnsChars": len(args.get("closingTurns") or ""),
                "candidateTurnCount": args.get("candidateTurnCount"),
                "locationSignals": args.get("locationSignals"),
                **build_tag,
            },
        )

        result = self.brain.call(
            BrainCallArgs(
                model=model_name,
                system=system_prompt,
                user=build_lightweight_user_message(args),
                # Reference: max_tokens=500, temperature=0 (dropped automatically for a
                # reasoning model, which rejects it).
                maxTokens=500,
                temperature=0,
                sessionId=args.get("sessionId"),
                callType="m5_scorer_lightweight",
                promptId=prompt_id,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            logger.error(
                "[brain/M5LightweightScorer] JSON parse failed; raw payload follows %s",
                {
                    "err": "M5 tier 2 returned unparseable JSON",
                    "sessionId": args.get("sessionId"),
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "promptSha": prompt_sha,
                    "model": model_name,
                    "rawChars": len(result.text),
                    "raw": js_slice(result.text, 0, 1024),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/M5LightweightScorer] M5 tier 2 returned unparseable JSON for session {args.get('sessionId')}"
            )

        validated = safe_parse(M5LightweightOutputSchema, snake_to_camel_deep(parsed["value"]))
        if not validated["success"]:
            # Every field defaults, so only a non-object body reaches here.
            logger.error(
                "[brain/M5LightweightScorer] payload does not match M5LightweightOutput %s",
                {
                    "err": "M5 tier 2 schema validation failed",
                    "sessionId": args.get("sessionId"),
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "issues": _issues(validated["error"])[:10],
                    "rawText": js_slice(result.text, 0, 1024),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/M5LightweightScorer] M5 tier 2 schema validation failed for session {args.get('sessionId')}"
            )

        return {
            "output": validated["data"],
            "inputTokens": result.usage.inputTokens,
            "outputTokens": result.usage.outputTokens,
            "latencyMs": result.latencyMs,
            "repaired": bool(parsed["repaired"]),
            "promptVersion": prompt_version,
            "modelName": model_name,
        }


def build_lightweight_user_message(args: dict[str, Any]) -> str:
    """The Tier 2 user message, verbatim from `pipeline.tier2_lightweight`
    (brain commit 6ec3a6e):

      locationSignals: {"resume_country": …}

      candidateTurnCount: 18

      openingTurns:
      <turn> <|turn|> <turn> …

      closingTurns:
      <turn> <|turn|> <turn> …

    Exported for the unit test — the prompt names all four labels, so the
    format is part of the contract.
    """
    opening = args.get("openingTurns")
    closing = args.get("closingTurns")
    location_signals = args.get("locationSignals", JS_UNDEFINED)
    # `${JSON.stringify(undefined)}` is the text "undefined".
    ls_json = "undefined" if location_signals is JS_UNDEFINED else js_json_dumps(location_signals)
    return (
        f"locationSignals: {ls_json}\n\n"
        f"candidateTurnCount: {js_string(args.get('candidateTurnCount', JS_UNDEFINED))}\n\n"
        f"openingTurns:\n{js_string(opening) if opening is not None else ''}\n\n"
        f"closingTurns:\n{js_string(closing) if closing is not None else ''}"
    )


__all__ = [
    "M5_LIGHTWEIGHT_PROMPT_KEY",
    "Tier2Verdict",
    "Tier2VerdictSchema",
    "Tier2Completion",
    "Tier2CompletionSchema",
    "M5LightweightOutput",
    "M5LightweightOutputSchema",
    "M5LightweightScorerArgs",
    "M5LightweightScorerOutcome",
    "M5LightweightScorer",
    "build_lightweight_user_message",
]
