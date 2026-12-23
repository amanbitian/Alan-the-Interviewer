"""Port of server/services/alan/brain/M5ClaimScorer.ts.

M5 Call 1 — claim-aggregate authenticity scorer (prompt `m5_scorer`,
revision M5_CA1_v3).

Judges one M1 target-claim THREAD at a time — the primary question, every
follow-up that fired on that stage, and every answer the candidate gave —
and returns SUPPORTED / PARTIALLY_SUPPORTED / CONCERNING per claim, plus
two informational ratings (communication clarity, job fit).

It deliberately returns NO verdict, NO routing and NO dimension labels: the
prompt forbids all three and the backend computes them in `m5_aggregator`.
Everything the model says here is per-claim evidence; the decisions made
from that evidence are code.

Contrast with the SC-3.0 `Scorer`, which did the whole job in one call and
emitted dimension labels + a verdict directly. Both live side by side:
`BrainScoringPipeline` picks the path from which prompt rows the session's
challenge has active, so a challenge still on the SC-3.0 prompt keeps
working unchanged.

Arguments and results are dicts with the TS keys.
"""
from __future__ import annotations

import logging
from typing import Any, Optional, TypedDict

from buddy.container import Container
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.scoring.m5_aggregator import (
    JS_UNDEFINED,
    js_in,
    js_json_dumps,
    js_object_keys,
    js_slice,
    js_sorted_strings,
)
from buddy.services.buddy.brain.types._zod import safe_parse
from buddy.services.buddy.brain.types.claim_score import M5ClaimScorerOutputSchema

logger = logging.getLogger("buddy.m5_claim_scorer")


class M5ClaimScorerArgs(TypedDict, total=False):
    sessionId: str
    #: `alan_interview_sessions.user_id`, as a string for the prompt.
    userId: str
    roleApplied: str
    #: M1's prose on which claims it prioritised. '' on scaffold plans.
    rationale: str
    #: `ms2_job_details.summarised_public_description` for the applied role, or
    #: None on an unlinked session. The prompt rates `jobFit` only when a real
    #: job description is present — a résumé or role label is explicitly not one.
    jobDescription: Optional[str]
    #: The parsed résumé, for the prompt's required résumé cross-check (date /
    #: employer / scale / title / education / skill conflicts and material silent
    #: omissions). This is the canonical M0 claims dict off
    #: `alan_profile_snapshots.claims_json`; None when the session has no
    #: snapshot, in which case the prompt skips the cross-check silently and must
    #: NOT penalise the candidate for the missing input.
    resumeData: Optional[dict[str, Any]]
    #: One thread per evaluated, non-excluded M1 stage. May be empty.
    claimThreads: list[dict[str, Any]]
    #: Session's track challenge — PromptStore resolves it to the challenge and
    #: loads the active `m5_scorer` prompt (+ its model) for it.
    trackChallengeId: Optional[int]
    #: M5 v4.5 (tiered path) inputs. BOTH are omitted from the user message
    #: when absent from the args, so the SC-4.0 path's payload is byte-identical
    #: to before.
    #:
    #: `locationSignals` is the five-field block in the prompt's own snake_case
    #: wire shape; `openingTurns` is the first ~6 candidate turns joined by
    #: ` <|turn|> `, sent only when non-empty (as `pipeline.tier3_heavy` does).
    locationSignals: Optional[dict[str, Any]]
    openingTurns: Optional[str]
    #: Visible-output budget. Defaults to the SC-4.0 value. The tiered path
    #: raises it: v4.5 adds a `clarity_reason` quote and a `fraud_pattern` per
    #: claim plus three new blocks, and the brain team runs the call at
    #: `max_output_tokens=20000`.
    maxTokens: Optional[int]


#: The SC-4.0 visible-output budget; the tiered path passes its own.
M5_CLAIM_SCORER_DEFAULT_MAX_TOKENS = 8192


class M5ClaimScorerOutcome(TypedDict):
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


def _build_tag() -> tuple[dict[str, Any], Any]:
    from buddy.services.buddy.brain.build_info import BUDDY_BUILD_TAG, short_sha

    tag = BUDDY_BUILD_TAG if isinstance(BUDDY_BUILD_TAG, dict) else dict(vars(BUDDY_BUILD_TAG))
    return tag, short_sha


def _max_tokens(args: dict[str, Any]) -> int:
    mt = args.get("maxTokens")
    return mt if mt is not None else M5_CLAIM_SCORER_DEFAULT_MAX_TOKENS


class M5ClaimScorer:
    def __init__(self, brain: Optional[BrainLlmClient] = None, prompt_store: Optional[PromptStore] = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def score(self, args: dict[str, Any]) -> M5ClaimScorerOutcome:
        from buddy.services.buddy.brain.json_repair import (
            normalise_enum_values_deep,
            parse_or_repair_plan_json,
            snake_to_camel_deep,
        )

        build_tag, short_sha = _build_tag()
        resolved = self.prompt_store.get_system_prompt_with_model("m5_scorer", args.get("trackChallengeId"))
        system_prompt = resolved.content
        model_name = resolved.modelName
        prompt_id = resolved.promptId
        prompt_version = resolved.version

        claim_threads: list[dict[str, Any]] = args.get("claimThreads") or []
        prompt_sha = short_sha(system_prompt)
        logger.info(
            "[brain/M5ClaimScorer] M5 call 1 prompt resolved %s",
            {
                "sessionId": args.get("sessionId"),
                "promptKey": "m5_scorer",
                "promptId": prompt_id,
                "promptVersion": prompt_version,
                "promptSha": prompt_sha,
                "promptChars": len(system_prompt),
                "model": model_name,
                "trackChallengeId": args.get("trackChallengeId"),
                "claimThreadCount": len(claim_threads),
                "claimThreadStages": [t.get("stageId") for t in claim_threads],
                "hasResumeData": args.get("resumeData") is not None,
                "hasJobDescription": bool(args.get("jobDescription")),
                "hasLocationSignals": args.get("locationSignals") is not None,
                "hasOpeningTurns": bool(args.get("openingTurns")),
                "maxTokens": _max_tokens(args),
                **build_tag,
            },
        )

        result = self.brain.call(
            BrainCallArgs(
                model=model_name,
                system=system_prompt,
                user=self._build_user_message(args),
                maxTokens=_max_tokens(args),
                sessionId=args.get("sessionId"),
                callType="m5_scorer",
                promptId=prompt_id,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            logger.error(
                "[brain/M5ClaimScorer] JSON parse failed; raw payload (first 2KB) follows %s",
                {
                    "err": "M5 call 1 returned unparseable JSON",
                    "sessionId": args.get("sessionId"),
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "promptSha": prompt_sha,
                    "model": model_name,
                    "rawChars": len(result.text),
                    "outputTokens": result.usage.outputTokens,
                    "raw": js_slice(result.text, 0, 2048),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/M5ClaimScorer] M5 call 1 returned unparseable JSON for session {args.get('sessionId')}"
            )

        # The prompt is camelCase but a model can regress to snake_case (the brain
        # Python prototype is snake_case end-to-end), so normalise keys before the
        # schema sees them. `coerce_confidence_deep` is NOT run here: call 1 emits
        # no confidence field at all.
        normalised = normalise_enum_values_deep(snake_to_camel_deep(parsed["value"]))

        validated = safe_parse(M5ClaimScorerOutputSchema, normalised)
        if not validated["success"]:
            # `(normalised ?? {})` — a primitive payload (the model answered `42`
            # or a bare string) makes the TS log call's `'trackScores' in norm`
            # throw a TypeError, which is what escapes score(); js_in reproduces
            # that failure mode, and js_object_keys mirrors Object.keys().
            norm = normalised if normalised is not None else {}
            received_keys = js_sorted_strings(js_object_keys(norm))
            looks_like_sc30 = js_in("trackScores", norm) and not js_in("claimAssessments", norm)
            issues = _issues(validated["error"])
            logger.error(
                "[brain/M5ClaimScorer] payload does not match M5ClaimScorerOutput; logging issues + raw %s",
                {
                    "err": "M5 call 1 schema validation failed",
                    "sessionId": args.get("sessionId"),
                    # The fastest read on a prompt/build mismatch: an SC-3.0 prompt row
                    # left active on this challenge answers with `trackScores` +
                    # `finalVerdict` and no `claimAssessments` at all.
                    "expectedKeys": ["claimAssessments", "communicationClarity", "jobFit"],
                    "receivedKeys": received_keys,
                    "looksLikeSc30Payload": looks_like_sc30,
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "promptSha": prompt_sha,
                    "model": model_name,
                    "issueCount": len(issues),
                    "issues": issues[:25],
                    "rawText": js_slice(result.text, 0, 2048),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/M5ClaimScorer] M5 call 1 schema validation failed for session {args.get('sessionId')} "
                f"(build expects claimAssessments, model sent [{', '.join(received_keys)}])"
            )

        output = validated["data"]
        self._log_thread_coverage(args, output)

        return {
            "output": output,
            "inputTokens": result.usage.inputTokens,
            "outputTokens": result.usage.outputTokens,
            "latencyMs": result.latencyMs,
            "repaired": bool(parsed["repaired"]),
            "promptVersion": prompt_version,
            "modelName": model_name,
        }

    # ---------------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------------

    def _log_thread_coverage(self, args: dict[str, Any], output: dict[str, Any]) -> None:
        """Prompt-health telemetry. The prompt's first rule is "emit exactly one
        `claimAssessments` entry per input `claimThread`, preserving order", and
        the aggregator's verdict is only as complete as that mapping: a thread the
        model silently skipped is a claim that can never come back CONCERNING.
        Log the drift; do not fail the session over it (a dropped thread reads as
        "no finding", which is the benefit of the doubt).
        """
        sent = dict.fromkeys(t.get("stageId") for t in (args.get("claimThreads") or []))
        returned = dict.fromkeys(c.get("stageId") for c in (output.get("claimAssessments") or []))
        missing = [sid for sid in sent if sid not in returned]
        unexpected = [sid for sid in returned if sid not in sent]
        if len(missing) == 0 and len(unexpected) == 0:
            return
        logger.warning(
            "[brain/M5ClaimScorer] claim assessments do not cover the threads sent %s",
            {
                "sessionId": args.get("sessionId"),
                "sentThreads": len(sent),
                "returnedAssessments": len(returned),
                "missingStageIds": missing,
                "unexpectedStageIds": unexpected,
            },
        )

    def _build_user_message(self, args: dict[str, Any]) -> str:
        """The M5_CA1_v3 input contract, verbatim. Everything the SC-3.0 prompt took
        and this one does not is deliberately absent — `transcript`,
        `contradictions`, `identityIntegrityScore` / `identitySignals`,
        `livenessIntegrityScore` / `livenessSignals`, `perTurnEvidenceLog` and
        `locationSignals` are not in the new contract. Each has a home:

          - the transcript and the per-turn log are what `claimThreads` is built
            from, thread by thread, which is the whole point of the rewrite;
          - identity / liveness are deterministic and reach the reviewer through
            Call 2's pass-through and `apply_counter_rules`;
          - contradictions are gone entirely: the standalone
            `contradiction_detector` pass and the `apply_counter_rules` backstop
            that read its rows were removed on 2026-09-21, because this prompt's
            own résumé cross-check (RESUME_CONFLICT / RESUME_CONFLICT_RESOLVED)
            replaces both;
          - location has no dimension in this prompt revision.

        The M5 v4.5 (tiered) revision ADDS two keys and only those two:
        `locationSignals` (between `resumeData` and `claimThreads`, where the
        prompt's input schema lists it) and the top-level `openingTurns`. Both are
        present only when the caller supplies them, so an SC-4.0 caller still
        sends exactly the seven keys above.
        """
        job_description = args.get("jobDescription")
        resume_data = args.get("resumeData")
        payload: dict[str, Any] = {
            "sessionId": args.get("sessionId", JS_UNDEFINED),
            "userId": args.get("userId", JS_UNDEFINED),
            "roleApplied": args.get("roleApplied", JS_UNDEFINED),
            "rationale": args.get("rationale", JS_UNDEFINED),
            "jobDescription": job_description if job_description is not None else None,
            "resumeData": resume_data if resume_data is not None else None,
        }
        # TS: `args.locationSignals !== undefined` — a key that is present (even
        # with None) is sent; an absent key is not.
        if "locationSignals" in args:
            location_signals = args.get("locationSignals")
            payload["locationSignals"] = location_signals if location_signals is not None else None
        payload["claimThreads"] = args.get("claimThreads", JS_UNDEFINED)
        opening_turns = args.get("openingTurns")
        if isinstance(opening_turns, str) and len(opening_turns) > 0:
            payload["openingTurns"] = opening_turns
        return js_json_dumps(payload, indent=2)


__all__ = [
    "M5ClaimScorerArgs",
    "M5_CLAIM_SCORER_DEFAULT_MAX_TOKENS",
    "M5ClaimScorerOutcome",
    "M5ClaimScorer",
]
