"""Port of server/services/alan/brain/Scorer.ts.

Brain Content Scorer (M5).

SCORER_PROMPT_VERSION SC-3.0. Produces the reviewer-facing screening report
in one pass: a three-way LABEL per dimension with reason bullets and the
verbatim probe question, the fraud signals it found with quoted evidence,
and a three-way fraud verdict.

Pipeline:
  1. Load the M5 system prompt (+ its model) from alan_brain_prompts.
  2. Build the user message: one JSON input object with resumeClaims,
     jobDescription, transcript, contradictions, and the FULL deterministic
     identity / liveness integrity results (score, status, confidence,
     summary, evidence, concerns and the appliedRules audit trace) — the
     brain team scores those two dimensions from this raw data.
  3. Call the configured model.
  4. JSON repair + schema validation against M5OutputSchema.
  5. Re-derive routingDecision from finalVerdict so the two cannot disagree.

The pipeline then overwrites identity / liveness with the deterministic
source of truth, merges CX, derives flaggedConcerns, and applies the
deterministic verdict backstops (CounterRules).

Arguments and results are dicts with the TS keys (`ScorerArgs`,
`ScorerOutput`).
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
from buddy.services.buddy.brain.types.score import VERDICT_TO_ROUTING, M5OutputSchema

logger = logging.getLogger("buddy.scorer")


def _get(obj: Any, key: str) -> Any:
    """Read a field off a dict or an attribute-style object (the JsonRepair /
    BuildInfo ports may return either)."""
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _issues(err: Any) -> list[Any]:
    """zod `error.issues` equivalent for a failed safe_parse."""
    errors = getattr(err, "errors", None)
    if callable(errors):
        try:
            return list(errors())
        except Exception:  # noqa: BLE001
            pass
    return [str(err)]


def _build_info() -> tuple[Any, dict[str, Any], Any]:
    from buddy.services.buddy.brain.build_info import BUDDY_BUILD_INFO, BUDDY_BUILD_TAG, short_sha

    tag = BUDDY_BUILD_TAG if isinstance(BUDDY_BUILD_TAG, dict) else dict(vars(BUDDY_BUILD_TAG))
    return BUDDY_BUILD_INFO, tag, short_sha


class ContradictionInput(TypedDict):
    """One contradiction passed to the scorer (matches the prompt input contract)."""

    severity: str  # 'high' | 'medium' | 'low'
    summary: str
    evidence: list[str]


class PerTurnEvidenceEntry(TypedDict):
    """One substantive turn in the M5 v1 `perTurnEvidenceLog` (prompt input #5).

    Joins the interviewer question, the candidate answer, the M1 stage metadata
    the question was generated from, and the M6/M4 verdicts for that turn — so
    M5 can grade each answer against the bar M1 actually set for it instead of
    inferring the bar from the transcript.

    `evidenceObjective` / `minimumSufficientEvidence` are `''` (never None) when
    the plan omitted them: pre-Aug-2026 M1 shapes carry no such metadata, and
    the prompt's documented fallback is to reason from question + answer under
    the recall calibration. `m6State` is `''` when the gate did not run.
    """

    turn: int
    stageId: str
    stageLabel: str
    turnType: str  # 'primary' | 'branch'
    branchKey: Optional[str]
    targetClaim: str
    question: str
    evidenceObjective: str
    minimumSufficientEvidence: str
    answer: str
    m6State: str
    m4Classification: str


class LocationSignalsInput(TypedDict, total=False):
    """M5 v1 `locationSignals` (prompt input #7) — every location source we hold,
    for cross-checking the résumé's claimed location. Any field may be absent;
    the prompt reasons from what is present and treats absence as a
    data-availability issue rather than a fraud signal.

    PRIVACY: `phoneCountryCode` is a 2-4 character dialing prefix and nothing
    else. Full phone numbers must never reach the LLM. The field is declared
    here because the prompt documents it, but nothing populates it yet — the
    brain team deferred it past v1.
    """

    #: Free text as parsed from the résumé, e.g. "Bangalore, India".
    resumeLocation: Optional[str]
    #: Raw first candidate turn. The prompt extracts the city/country itself.
    openingAnswer: Optional[str]
    #: ISO-3166 alpha-2 country code resolved server-side from the consent IP
    #: (e.g. "IN"). Country only — city/region resolution is not reliable
    #: enough to cross-check against, so it is stripped before the payload is
    #: built. See `BrainScoringPipeline.build_location_signals`.
    browserGeolocation: Optional[str]
    browserTimezone: Optional[str]
    browserLanguage: Optional[str]
    phoneCountryCode: Optional[str]


class ScorerArgs(TypedDict, total=False):
    sessionId: str
    claims: dict[str, Any]
    #: Plain transcript: alternating "Buddy: ...\nCandidate: ..." lines.
    transcript: str
    #: Detected contradictions (severity + summary + evidence).
    contradictions: list[ContradictionInput]
    #: Deterministic identity integrity result, passed to the prompt in full.
    #: The prompt derives the identity dimension from it; the pipeline
    #: re-derives the label deterministically afterwards.
    identityIntegrityScore: dict[str, Any]
    #: Deterministic liveness integrity result — same contract as identity.
    livenessIntegrityScore: dict[str, Any]
    #: Raw aggregated signals behind the two integrity scores (prompt inputs #3
    #: and #4: "the score is a summary, the signals are the evidence"). The
    #: prose in `topEvidence` / `topConcerns` is capped at three entries by the
    #: scorers, so the numbers are passed alongside it rather than in place of it.
    identitySignals: dict[str, Any]
    livenessSignals: dict[str, Any]
    #: Prompt input #5. Empty list when no turn evaluations exist.
    perTurnEvidenceLog: list[PerTurnEvidenceEntry]
    #: Prompt input #6 — M1's one-sentence prose on which claims it prioritised
    #: and why. `''` when the plan omitted it; the prompt then falls back to
    #: stage ordering (employment0 = most central) and résumé recency.
    rationale: str
    #: Prompt input #7.
    locationSignals: LocationSignalsInput
    #: Job description (ms2_job_details.summarised_public_description) for the
    #: applied role. Used by M5 to score the informational jobDescriptionScore
    #: track. None → no JD (unlinked session); the prompt scores
    #: jobDescriptionScore 3/unclear.
    jobDescription: Optional[str]
    #: Session's track challenge — PromptStore resolves it to the challenge and
    #: loads the active + latest m5_scorer prompt (+ its model) for it, with a
    #: global fallback. None → global prompts.
    trackChallengeId: Optional[int]


class ScorerOutput(TypedDict):
    #: Validated M5 output: dims + fraud signals + finalVerdict + routing.
    m5: dict[str, Any]
    inputTokens: int
    outputTokens: int
    latencyMs: int
    repaired: bool


class Scorer:
    def __init__(self, brain: Optional[BrainLlmClient] = None, prompt_store: Optional[PromptStore] = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def score(self, args: dict[str, Any]) -> ScorerOutput:
        from buddy.services.buddy.brain.json_repair import (
            coerce_confidence_deep,
            normalise_enum_values_deep,
            parse_or_repair_plan_json,
            snake_to_camel_deep,
        )

        build_info, build_tag, short_sha = _build_info()
        resolved = self.prompt_store.get_system_prompt_with_model("m5_scorer", args.get("trackChallengeId"))
        system_prompt = resolved.content
        model_name = resolved.modelName
        prompt_id = resolved.promptId
        prompt_version = resolved.version

        # Pair the PROMPT identity with the BUILD's expected contract on one line.
        # A prompt/code mismatch — the failure mode that produced a FAILED session
        # with a perfectly valid model response — is visible here before the call
        # is even made: compare `promptVersion` against `buildExpectsKeys`.
        prompt_sha = short_sha(system_prompt)
        logger.info(
            "[brain/Scorer] M5 prompt resolved %s",
            {
                "sessionId": args.get("sessionId"),
                "promptKey": "m5_scorer",
                "promptId": prompt_id,
                "promptVersion": prompt_version,
                "promptSha": prompt_sha,
                "promptChars": len(system_prompt),
                "model": model_name,
                "trackChallengeId": args.get("trackChallengeId"),
                "buildExpectsKeys": _get(build_info, "m5OutputKeys"),
                "buildExpectsDims": _get(build_info, "m5TrackScoreKeys"),
                **build_tag,
            },
        )

        user_message = self._build_user_message(args)

        result = self.brain.call(
            BrainCallArgs(
                model=model_name,
                system=system_prompt,
                user=user_message,
                maxTokens=8192,
                sessionId=args.get("sessionId"),
                callType="m5_scorer",
                promptId=prompt_id,
            )
        )

        parsed = parse_or_repair_plan_json(result.text)
        if parsed is None:
            logger.error(
                "[brain/Scorer] M5 JSON parse failed; raw payload (first 2KB) follows %s",
                {
                    "err": "M5 returned unparseable JSON",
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
            raise RuntimeError(f"[brain/Scorer] M5 returned unparseable JSON for session {args.get('sessionId')}")

        # The prompt is camelCase, but a model can regress to snake_case (the
        # brain Python prototype is snake_case end-to-end) and can return
        # confidence as a percentage (72) instead of a fraction (0.72). Normalise
        # keys + known enum values + confidence scale before schema validation.
        # This is also what maps a snake_case `routing_decision` value like
        # "fraud_ops_review" onto the camelCase enum.
        normalised = coerce_confidence_deep(normalise_enum_values_deep(snake_to_camel_deep(_get(parsed, "value"))))

        validated = safe_parse(M5OutputSchema, normalised)
        if not validated["success"]:
            err = validated["error"]
            # Everything needed to tell PROMPT-fault from BUILD-fault without a
            # round trip: what the build wanted, what the model sent, which prompt
            # row produced it, and the exact failing paths.
            # `(normalised ?? {})`: for a primitive payload the TS log call's
            # `k in norm` throws a TypeError, which is what escapes score().
            norm = normalised if normalised is not None else {}
            nd = norm if isinstance(norm, dict) else {}
            received_track_scores = nd.get("trackScores")
            if received_track_scores is None:
                received_track_scores = nd.get("dims")
            if received_track_scores is None:
                received_track_scores = {}
            expected_keys = list(_get(build_info, "m5OutputKeys") or [])
            received_keys = js_sorted_strings(js_object_keys(norm))
            received_dims = js_sorted_strings(js_object_keys(received_track_scores))
            missing_top_level = [k for k in expected_keys if not js_in(k, norm)]
            issues = _issues(err)
            logger.error(
                "[brain/Scorer] M5 JSON does not match M5Output schema; logging issues + raw payload %s",
                {
                    "err": "M5 schema validation failed",
                    "sessionId": args.get("sessionId"),
                    # Contract comparison — the fastest read on a stale-pod mismatch.
                    "expectedKeys": expected_keys,
                    "receivedKeys": received_keys,
                    "expectedDims": _get(build_info, "m5TrackScoreKeys"),
                    "receivedDims": received_dims,
                    "missingTopLevelKeys": missing_top_level,
                    # Which prompt row produced this output.
                    "promptId": prompt_id,
                    "promptVersion": prompt_version,
                    "promptSha": prompt_sha,
                    "model": model_name,
                    # The exact failing paths, plus the raw text to eyeball.
                    "issueCount": len(issues),
                    "issues": issues[:25],
                    "rawText": js_slice(result.text, 0, 2048),
                    **build_tag,
                },
            )
            raise RuntimeError(
                f"[brain/Scorer] M5 schema validation failed for session {args.get('sessionId')} "
                f"(build expects [{', '.join(expected_keys)}], model sent [{', '.join(received_keys)}])"
            )
        m5 = validated["data"]

        # Prompt-health telemetry only — the pipeline's CounterRules recomputes
        # both the verdict and the routing from the composed labels and is the
        # authority (see brain/counter_rules.py). What we check here is whether
        # the model actually applied its own decision order + mechanical mapping;
        # sustained drift means the prompt needs work, not that scoring is broken.
        self._log_verdict_drift(args.get("sessionId"), m5)

        return {
            "m5": m5,
            "inputTokens": result.usage.inputTokens,
            "outputTokens": result.usage.outputTokens,
            "latencyMs": result.latencyMs,
            "repaired": bool(_get(parsed, "repaired")),
        }

    # ---------------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------------

    def _log_verdict_drift(self, session_id: Optional[str], m5: dict[str, Any]) -> None:
        """Log when the model's own verdict / routing disagrees with the mechanical
        mapping the prompt tells it to apply. Uses the LLM's OWN labels (including
        its identity / liveness copies) — that is the point: it measures whether
        the prompt is self-consistent, independent of our deterministic overwrite.
        """
        expected_routing = VERDICT_TO_ROUTING.get(m5.get("finalVerdict"))
        if m5.get("routingDecision") != expected_routing:
            logger.warning(
                "[brain/Scorer] M5 routingDecision does not match its finalVerdict (prompt check 9) %s",
                {
                    "sessionId": session_id,
                    "finalVerdict": m5.get("finalVerdict"),
                    "emittedRouting": m5.get("routingDecision"),
                    "expectedRouting": expected_routing,
                },
            )
        # Check 10: a FAKE verdict must carry a CONCERNING verdict-driving dim.
        if m5.get("finalVerdict") == "FAKE":
            t = m5.get("trackScores") or {}
            # Mirrors the PROMPT's own check-10 dimension set, which includes
            # location — this measures prompt self-consistency, not our verdict
            # (CounterRules recomputes that from a set that excludes location).
            labels = [
                (t.get("education") or {}).get("label"),
                (t.get("employment") or {}).get("label"),
                (t.get("roleCredibility") or {}).get("label"),
                (t.get("identity") or {}).get("label"),
                (t.get("liveness") or {}).get("label"),
                (t.get("location") or {}).get("label"),
            ]
            if "CONCERNING" not in labels:
                logger.warning(
                    "[brain/Scorer] M5 returned FAKE with no CONCERNING verdict-driving dimension (prompt check 10) %s",
                    {"sessionId": session_id},
                )

    def _build_user_message(self, args: dict[str, Any]) -> str:
        claims: dict[str, Any] = args.get("claims") or {}
        resume_claims = {
            "candidateName": claims.get("candidateName", JS_UNDEFINED),
            "appliedRole": claims.get("appliedRole", JS_UNDEFINED),
            # M5 v1 cross-checks `identity.currentLocation` against the runtime
            # location sources, so the identity block can no longer be omitted.
            "identity": claims.get("identity", JS_UNDEFINED),
            "education": claims.get("education", JS_UNDEFINED),
            "employment": [
                {
                    "company": e.get("company", JS_UNDEFINED),
                    "title": e.get("title", JS_UNDEFINED),
                    "startDate": e.get("startDate", JS_UNDEFINED),
                    "endDate": e.get("endDate", JS_UNDEFINED),
                    "importance": e.get("importance", JS_UNDEFINED),
                }
                for e in (claims.get("employment") or [])
            ],
            "credentials": claims.get("credentials", JS_UNDEFINED),
            "timelineFlags": claims.get("timelineFlags", JS_UNDEFINED),
        }

        # Matches the M5 v1 prompt input contract. Inputs 1-4 carry over from
        # SC-3.x (jobDescription and contradictions included — the v1 doc's
        # "unchanged inputs" list omits both, but the brain team confirmed they
        # stay: jobDescriptionScore needs the JD, and contradictions feed the
        # internalContradiction signal). 5-7 are new.
        job_description = args.get("jobDescription")
        payload = {
            "resumeClaims": resume_claims,
            "jobDescription": job_description if job_description is not None else None,
            "transcript": args.get("transcript", JS_UNDEFINED),
            "contradictions": args.get("contradictions", JS_UNDEFINED),
            "identityIntegrityScore": _integrity_input(args["identityIntegrityScore"]),
            "identitySignals": args.get("identitySignals", JS_UNDEFINED),
            "livenessIntegrityScore": _integrity_input(args["livenessIntegrityScore"]),
            "livenessSignals": args.get("livenessSignals", JS_UNDEFINED),
            "perTurnEvidenceLog": args.get("perTurnEvidenceLog", JS_UNDEFINED),
            "rationale": args.get("rationale", JS_UNDEFINED),
            "locationSignals": args.get("locationSignals", JS_UNDEFINED),
        }

        return js_json_dumps(payload, indent=2)


def _integrity_input(r: dict[str, Any]) -> dict[str, Any]:
    """Pass the deterministic integrity result to the prompt in full — score,
    status, confidence, summary, evidence, concerns and the appliedRules audit
    trace. The brain team scores the identity / liveness dimensions from this
    raw data rather than from a pre-digested label.
    """
    return {
        "score": r.get("score", JS_UNDEFINED),
        "status": r.get("status", JS_UNDEFINED),
        "confidence": r.get("confidence", JS_UNDEFINED),
        "summary": r.get("summary", JS_UNDEFINED),
        "topEvidence": r.get("topEvidence", JS_UNDEFINED),
        "topConcerns": r.get("topConcerns", JS_UNDEFINED),
        "appliedRules": r.get("appliedRules", JS_UNDEFINED),
    }


__all__ = [
    "ContradictionInput",
    "PerTurnEvidenceEntry",
    "LocationSignalsInput",
    "ScorerArgs",
    "ScorerOutput",
    "Scorer",
]
