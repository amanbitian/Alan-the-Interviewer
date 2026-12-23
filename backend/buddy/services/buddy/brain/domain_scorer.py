"""Port of server/services/alan/brain/DomainScorer.ts.

M5 domain scorer — the post-interview rubric for the domain-expertise track.

One call against the `m5_scorer_domain` prompt. It rates the four Carlos
dimensions, answers the three must-have signals and the three
auto-disqualifiers, and proposes a pass/fail. The VERDICT it proposes is not
what ships: `recompute_domain_decision` re-derives it from the same fields, so
the decision is reproducible and the model's answer is kept only as a drift
signal. Same division of labour as the general path (M5 proposes, CounterRules
decides).
"""
from __future__ import annotations

import logging
from typing import Any, Optional, TypedDict

from pydantic import ValidationError

from buddy.container import Container
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore

logger = logging.getLogger("buddy.domain_scorer")


class DomainClaimAssessment(TypedDict, total=False):
    """One M4 verdict, as the prompt's `claim_assessments` input expects it."""

    stageId: str
    classification: str
    reasoning: str
    # Primary vs follow-up. Not in the prompt's written input list, but its own
    # `described_complete_workflow_from_experience` rule is stated over "the
    # practical_workflow primary ... AND at least one follow-up on that stage",
    # which is not answerable from a flat classification list.
    isPrimary: bool
    branchKey: Optional[str]


class DomainScorerArgs(TypedDict, total=False):
    sessionId: str
    # External candidate identifier for the report header.
    talentId: Optional[str]
    domain: str
    application: str
    # Trimmed plan: the stage metadata M5 grades answers against.
    planStages: list[dict[str, Any]]
    transcript: list[dict[str, str]]
    claimAssessments: list[DomainClaimAssessment]
    hiringPolicy: dict[str, Any]
    # Challenge-scoped, active m5_scorer_domain prompt + model at runtime.
    trackChallengeId: Optional[int]


class DomainScorerOutput(TypedDict):
    m5: dict[str, Any]
    inputTokens: int
    outputTokens: int
    latencyMs: int
    repaired: bool


def _field(obj: Any, key: str) -> Any:
    """Read `key` off a dict or an attribute-style result object."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


class DomainScorer:
    def __init__(self) -> None:
        self._brain: BrainLlmClient | None = None
        self._prompt_store: PromptStore | None = None

    @property
    def brain(self) -> BrainLlmClient:
        if self._brain is None:
            self._brain = Container.get(BrainLlmClient)
        return self._brain

    @property
    def prompt_store(self) -> PromptStore:
        if self._prompt_store is None:
            self._prompt_store = Container.get(PromptStore)
        return self._prompt_store

    def score(self, args: DomainScorerArgs) -> DomainScorerOutput:
        from buddy.services.buddy.brain.build_info import short_sha
        from buddy.services.buddy.brain.domain_interview import DOMAIN_PROMPT_KEYS
        from buddy.services.buddy.brain.json_repair import (
            normalise_enum_values_deep,
            parse_or_repair_plan_json,
            snake_to_camel_deep,
        )
        from buddy.services.buddy.brain.types.domain_score import M5DomainOutputSchema

        prompt_key = DOMAIN_PROMPT_KEYS["m5"]
        cfg = self.prompt_store.get_system_prompt_with_model(prompt_key, args.get("trackChallengeId"))
        system_prompt = cfg.content
        model_name = cfg.modelName
        prompt_id = cfg.promptId
        prompt_version = cfg.version

        logger.info(
            "[brain/DomainScorer] M5 domain prompt resolved %s",
            {
                "sessionId": args["sessionId"],
                "promptKey": prompt_key,
                "promptId": prompt_id,
                "promptVersion": prompt_version,
                "promptSha": short_sha(system_prompt),
                "model": model_name,
                "domain": args.get("domain"),
                "application": args.get("application"),
                "stageCount": len(args.get("planStages") or []),
                "turnCount": len(args.get("transcript") or []),
                "assessmentCount": len(args.get("claimAssessments") or []),
            },
        )

        result = self.brain.call(
            BrainCallArgs(
                model=model_name,
                system=system_prompt,
                user=self._build_user_message(args),
                maxTokens=8192,
                sessionId=args["sessionId"],
                callType="m5_scorer_domain",
                promptId=prompt_id,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            logger.error(
                "[brain/DomainScorer] JSON parse failed; raw payload (first 2KB) follows %s",
                {
                    "sessionId": args["sessionId"],
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "model": model_name,
                    "rawChars": len(result.text),
                    "raw": result.text[:2048],
                },
                exc_info=Exception("M5 domain returned unparseable JSON"),
            )
            raise Exception(
                f"[brain/DomainScorer] M5 domain returned unparseable JSON for session {args['sessionId']}"
            )

        # The prompt's output contract is snake_case end to end
        # (`auto_disqualifiers`, `decision_reason`, `notable_transcript_quotes`),
        # so the key normaliser is doing real work here rather than guarding
        # against drift as it does on the general path.
        normalised = normalise_enum_values_deep(snake_to_camel_deep(_field(parsed, "value")))
        try:
            validated = M5DomainOutputSchema.model_validate(normalised).model_dump(
                mode="json", exclude_none=False
            )
        except ValidationError as err:
            norm = normalised if isinstance(normalised, dict) else {}
            issues = err.errors()
            logger.error(
                "[brain/DomainScorer] output does not match M5DomainOutput schema %s",
                {
                    "sessionId": args["sessionId"],
                    "receivedKeys": sorted(norm.keys()),
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "model": model_name,
                    "issueCount": len(issues),
                    "issues": issues[:25],
                    "rawText": result.text[:2048],
                },
                exc_info=Exception("M5 domain schema validation failed"),
            )
            raise Exception(
                f"[brain/DomainScorer] M5 domain schema validation failed for session {args['sessionId']}"
            ) from err

        return {
            "m5": validated,
            "inputTokens": result.usage.inputTokens,
            "outputTokens": result.usage.outputTokens,
            "latencyMs": result.latencyMs,
            "repaired": bool(_field(parsed, "repaired")),
        }

    def _build_user_message(self, args: DomainScorerArgs) -> str:
        """The prompt's INPUT contract, key-for-key. `hiringPolicy` is sent
        because every threshold in the prompt is written as a lookup into it
        ("read values from the policy — do NOT hardcode"); omitting it would
        leave the model inventing the experience bar and artifact minimums per
        session."""
        from buddy.services.buddy.brain.scoring.m5_aggregator import JS_UNDEFINED, js_json_dumps

        # Byte-identical to the TS `JSON.stringify(input, null, 2)`: JS number
        # formatting (2.0 → 2), absent keys dropped, non-ASCII verbatim.
        u = JS_UNDEFINED
        payload = {
            "sessionId": args.get("sessionId", u),
            "talent_id": args.get("talentId", u),
            "domain": args.get("domain", u),
            "application": args.get("application", u),
            "hiringPolicy": args.get("hiringPolicy", u),
            "plan": {"stages": args.get("planStages", u)},
            "transcript": args.get("transcript", u),
            "claim_assessments": [
                {
                    "stageId": c.get("stageId", u),
                    "classification": c.get("classification", u),
                    "reasoning": c.get("reasoning", u),
                    "isPrimary": c.get("isPrimary", u),
                    "branchKey": c.get("branchKey", u),
                }
                for c in args["claimAssessments"]
            ],
        }
        return js_json_dumps(payload, 2)
