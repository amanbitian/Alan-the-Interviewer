"""Port of brain/ResponseEvaluator.ts — Brain M4 per-turn answer evaluator.

Hot-path call — runs on every substantive candidate turn plus the opening
and closing turns (liveness is handled by the orchestrator). One call per
turn, one prompt per track, each loaded from `alan_brain_prompts` as the
challenge's current ACTIVE row (PromptStore — never version-pinned):

  - general track → `m4_evaluator_fast`. Its current text is the brain
    team's M4 v13 (handoff 2026-09-24): the ack Buddy speaks AND the 11-way
    classification in one response. It is fed the v13 JSON payload — the
    orchestrator decides the ack shape, legal connectors, nod phrase and
    opening variant (M4V13AckPlanner), the prompt writes the words.
  - domain track → `m4_domain`, fed the labelled domain INPUT contract.

Failure mode: an LLM failure (BrainLlmClient has already retried the
configured model and failed over to the other provider) or a missing prompt
row is re-raised — the interview cannot continue without M4, and the
candidate gets the generic "technical issue" message. Only a response that
came back but could not be parsed/validated degrades to `unclear`.

All argument / result objects are dicts with the TS keys.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional, TypedDict

from buddy.config import get_properties
from buddy.container import Container
from buddy.services.buddy.brain._js_compat import UNDEFINED, js_str, js_trim, js_truthy
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainLlmClient
from buddy.services.buddy.brain.domain_ack_planner import DomainAckDirectives, render_domain_ack_directives
from buddy.services.buddy.brain.domain_evaluator_payload import adapt_domain_evaluator_payload
from buddy.services.buddy.brain.domain_interview import DOMAIN_PROMPT_KEYS, application_label
from buddy.services.buddy.brain.json_repair import (
    coerce_confidence_deep,
    normalise_enum_values_deep,
    parse_or_repair_evaluator_json,
)
from buddy.services.buddy.brain.m4_v13_ack_planner import M4V13AckDirectives
from buddy.services.buddy.brain.prompt_store import PromptStore
from buddy.services.buddy.brain.prompts.seed.m4_evaluator_prompt import m4_user_message
from buddy.services.buddy.brain.prompts.seed.m4_evaluator_v13_prompt import (
    M4V13ConversationTurn,
    M4V13Payload,
    m4_v13_user_message,
)
from buddy.services.buddy.brain.types._zod import safe_parse
from buddy.services.buddy.brain.types.evaluation import FastEvaluationSchema

# Local addition (improved mode): the second-opinion check on a "wrong" /
# "flawed" verdict from the fast judge, run on the larger background model.
CORRECTNESS_REVIEW_SYSTEM = (
    "You are a senior subject-matter expert double-checking one judgement made by a quick screening model. "
    "The screening model marked the candidate's method as \"wrong\" or \"flawed\". Decide whether the method or "
    "claim in the answer is actually correct for the question asked, using your own expert knowledge.\n"
    "- \"sound\": the method, reasoning or numbers are correct for this question, even if the answer is brief, "
    "terse, incomplete or gives no verification.\n"
    "- \"flawed\": mostly right, but contains a real technical error, a wrong number or a risky step that would "
    "mislead the decision.\n"
    "- \"wrong\": the method or numbers are incorrect, or it solves a different problem than the one asked.\n"
    "Missing detail, no verification step, short or list-like wording, and using standard expert shorthand are "
    "NOT errors. Check any arithmetic yourself. Do not reward confidence or length.\n"
    "Reply with exactly one JSON object: {\"correctness\": \"sound\" | \"flawed\" | \"wrong\", "
    "\"reason\": \"at most 20 words\"}"
)

logger = logging.getLogger("buddy.response_evaluator")


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Read a TS-keyed field off a dict, or an attribute off an object
    (tolerates either shape for values owned by other modules)."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _domain_m4_prompt_key() -> str:
    return _get(DOMAIN_PROMPT_KEYS, "m4", "m4_domain")


class ResponseEvaluatorArgs(TypedDict, total=False):
    sessionId: str
    # Domain track only: compact context block (candidate/role header + the
    # last few turns) the m4_domain prompt reads for its ack anchor. Not read
    # on the general track — the v13 payload carries `conversationTail`.
    compactContext: str
    question: str
    answer: str
    # Session's track challenge — PromptStore resolves it to the challenge and
    # loads the active m4 prompt (+ its model) for it. None → global prompts.
    trackChallengeId: Optional[int]
    # Stage of the current turn (e.g. `employment0`, `chronology`).
    stageId: str
    # Follow-up turns remaining in the active stage.
    depthRemaining: int
    # Consecutive META turns (nqc=no) — prior turns only.
    consecutiveMetaCount: int
    # Consecutive protected-topic deflections, a DISTINCT counter from the
    # generic off-topic one. Passed pre-increment (prior turns only) for M4's
    # ">= 2 AND current turn" 3-strike escalation rule.
    consecutiveProtectedTopicCount: int
    # Domain-expertise track context. Non-None switches the prompt key to
    # `m4_domain` and the user message to that prompt's INPUT contract.
    domain: Optional[dict]
    # M1's bar for the active stage. Both prompts open with "compare
    # `currentAnswer` against `minimumSufficientEvidence`" — without these they
    # classify against nothing. Missing metadata is sent as '' (brain team:
    # never retry M1, never scaffold).
    targetClaim: Optional[str]
    evidenceObjective: Optional[str]
    minimumSufficientEvidence: Optional[str]
    scopeIn: Optional[str]
    scopeOut: Optional[str]
    # Domain track: ack shape + connector window chosen by the orchestrator.
    ackDirectives: Optional[DomainAckDirectives]
    # Domain track: job tools the active stage is anchored on, and the tools
    # already ruled out this session (M4 domain v2.0 reads `toolSlots[0]`).
    toolSlots: Optional[list[dict]]
    ruledOutTools: Optional[list[str]]

    # ── General track — M4 v13 payload fields the orchestrator supplies ──────
    # Ack shape, legal connector openers, rotated nod phrase and opening variant
    # decided for this turn (M4V13AckPlanner.plan_m4_v13_ack). The prompt must
    # honour these; the orchestrator validates the result against them.
    ackPlan: Optional[M4V13AckDirectives]
    # Next stage's primary question — '' when none remains.
    nextPrimaryQuestion: str
    # Last few PRIOR turns, oldest first (may be empty).
    conversationTail: list[M4V13ConversationTurn]


class M4V13AckOutput(TypedDict):
    """The three ack fields M4 v13 emits ahead of the classification."""

    # Shape the model says it produced — must equal the requested one.
    chosenShape: Optional[str]
    ackReasoning: Optional[str]
    # The ack text as written, before the orchestrator validates it.
    rawAck: str


class FastEvaluatorOutput(TypedDict):
    evaluation: dict  # FastEvaluation
    inputTokens: int
    outputTokens: int
    # Tokens served from the provider's prompt cache (cache hit).
    cacheReadInputTokens: int
    # Tokens that wrote a new cache entry (cache miss — first call after expiry).
    cacheCreationInputTokens: int
    latencyMs: int
    repaired: bool
    # General track: the ack trio M4 v13 emitted, read off the raw response
    # before validation. None when the LLM output was unusable (the
    # orchestrator then speaks no ack — the brain team's safe fallback) and on
    # the domain track, whose ack is not post-processed.
    ack: Optional[M4V13AckOutput]


# B10 guard (improved mode): a repeat request is a short, explicit ask. An answer
# this long without one of these phrases is almost certainly a real answer the
# model misread as "please repeat".
B10_MIN_ANSWER_WORDS = 12
B10_REPEAT_PHRASES: tuple[str, ...] = (
    "repeat",
    "say that again",
    "didn't catch",
    "did not catch",
    "pardon",
    "come again",
    "what was the question",
)

# B10 step 2 (improved mode, general track): one framing line after the v13 JSON
# payload, so the newest reply is the last thing the model reads (a small model
# anchors on the end of the message, which is otherwise `conversationTail`).
M4_NEWEST_REPLY_FRAMING = "The candidate's newest reply (currentAnswer) is:"


FAST_UNCLEAR_FALLBACK: dict = {
    "nextQuestionCategory": "yes",
    "responseIfNo": None,
    "isWait": False,
    "classification": "unclear",
    "confidence": 0.3,
    "needsFollowup": True,
    "followupHint": None,
    "acknowledgement": None,
    "reasoning": None,
}


class ResponseEvaluator:
    def __init__(self, brain: BrainLlmClient | None = None, prompt_store: PromptStore | None = None) -> None:
        self.brain = brain or Container.get(BrainLlmClient)
        self.prompt_store = prompt_store or Container.get(PromptStore)

    def evaluate_fast(self, args: ResponseEvaluatorArgs) -> FastEvaluatorOutput:
        output = self._evaluate_fast_once(args)
        if get_properties().improved:
            output = self._review_correctness(args, output)
        return output

    def _review_correctness(self, args: ResponseEvaluatorArgs, output: FastEvaluatorOutput) -> FastEvaluatorOutput:
        """Local addition (improved mode): a second opinion on a damning verdict.

        The live judge is the small fast model. When it says an answer's method
        is "wrong" or "flawed" - the verdicts that put the answer score at 1-2 -
        the larger background model checks only that point, and its verdict
        replaces the small model's. On the eval workbook the 8B marked expert
        reference answers "wrong" on hard material (counterfactual ranking,
        confidence intervals); everything else is left as the fast model said.
        Off with BUDDY_CORRECTNESS_REVIEW=false. Never raises."""
        import os

        if os.environ.get("BUDDY_CORRECTNESS_REVIEW", "true").strip().lower() in ("0", "false", "no", "off"):
            return output
        if re.match(r"^bank\d+\Z", str(args.get("stageId") or "")) and \
                os.environ.get("BUDDY_POST_SESSION_RESCORE", "true").strip().lower() not in ("0", "false", "no", "off"):
            # Question-bank answers are all scored again on the background model
            # after the interview (answer_rescorer.py); the live second opinion
            # would only add ~3 s to the turn.
            return output
        evaluation = output.get("evaluation") if isinstance(output, dict) else None
        dims = (evaluation or {}).get("dims") if isinstance(evaluation, dict) else None
        if not isinstance(dims, dict) or dims.get("correctness") not in ("wrong", "flawed"):
            return output
        if dims.get("intent") not in (None, "answer"):
            return output
        question, answer = js_str(args.get("question") or ""), js_str(args.get("answer") or "")
        if len(answer.split()) < 6:
            return output
        try:
            result = self.brain.call(BrainCallArgs(
                model=None, system=CORRECTNESS_REVIEW_SYSTEM,
                user=json.dumps({"question": question, "answer": answer,
                                 "screeningVerdict": dims.get("correctness")}, ensure_ascii=False),
                maxTokens=160, reasoningEffort="minimal", sessionId=args.get("sessionId"),
                callType="m4_correctness_review", temperature=0.0, expectJson=True,
            ))
            match = re.search(r"\{.*\}", result.text or "", re.S)
            raw = json.loads(match.group(0)) if match else None
            verdict = raw.get("correctness") if isinstance(raw, dict) else None
            verdict = verdict.strip().lower() if isinstance(verdict, str) else None
        except Exception as err:  # noqa: BLE001 - the fast verdict stands
            logger.warning("[brain/ResponseEvaluator] correctness review unavailable; fast verdict kept %s",
                           {"sessionId": args.get("sessionId"), "error": type(err).__name__})
            return output
        if verdict not in ("sound", "flawed", "wrong"):
            return output
        # The second opinion only ever lifts a damning verdict (wrong -> flawed or
        # sound, flawed -> sound): it exists to protect a candidate from a false
        # "wrong", and on the eval workbook its downgrades (flawed -> wrong) were
        # mostly answers the reviewers had scored 2, not 1.
        rank = {"wrong": 0, "flawed": 1, "sound": 2}
        if rank[verdict] <= rank.get(dims.get("correctness"), 0):
            return output
        logger.info("[brain/ResponseEvaluator] correctness review %s",
                    {"sessionId": args.get("sessionId"), "stageId": args.get("stageId"),
                     "fast": dims.get("correctness"), "review": verdict, "latencyMs": result.latencyMs})
        new_dims = {**dims, "correctness": verdict, "correctnessReviewed": dims.get("correctness")}
        out = dict(output)
        out["evaluation"] = {**evaluation, "dims": new_dims}
        out["latencyMs"] = (output.get("latencyMs") or 0) + (result.latencyMs or 0)
        return out  # type: ignore[return-value]

    def _evaluate_fast_once(self, args: ResponseEvaluatorArgs) -> FastEvaluatorOutput:
        """M4 evaluation for one turn. Returns the branching fields the
        orchestrator needs to pick the next question: the meta gate
        (nextQuestionCategory / responseIfNo / isWait), classification +
        confidence, needsFollowup + followupHint, the acknowledgement, and a
        one-sentence reasoning used only in-memory for off-topic /
        protected-topic counter detection. On the general track the raw v13 ack
        trio is returned alongside for the orchestrator's validator.

        Failure mode: raises when the prompt row cannot be loaded or the LLM is
        unavailable on both providers (see module doc); returns a `fast unclear`
        result only for unparseable / schema-invalid model output. Caller widens
        the result into the in-memory `Evaluation` shape (drops `reasoning`).
        """
        session_id = args.get("sessionId")
        # `args.domain ?? null`, then JS truthiness (an object is truthy even
        # when it has no keys).
        domain = args.get("domain")
        prompt_key = _domain_m4_prompt_key() if js_truthy(domain) else "m4_evaluator_fast"
        try:
            cfg = self.prompt_store.get_system_prompt_with_model(prompt_key, args.get("trackChallengeId"))
            system_prompt = cfg.content
            # `cfg.modelName ?? undefined` → `model: modelOverride ?? null`
            model_override = cfg.modelName
            prompt_id = cfg.promptId
        except Exception as err:
            logger.error(
                "[brain/ResponseEvaluator] fast system prompt load failed; turn cannot be evaluated %s",
                {"sessionId": session_id, "trackChallengeId": args.get("trackChallengeId"), "promptKey": prompt_key},
                exc_info=err,
            )
            raise

        # Domain: one labelled block ahead of the question/answer pair. General:
        # the brain team's v13 JSON payload, sent as JSON because that is the
        # shape the prompt was validated against (their 32-scenario sim).
        user_message = (
            m4_user_message(
                self._domain_context_block(args, domain),  # type: ignore[arg-type]
                args.get("question", UNDEFINED),
                args.get("answer", UNDEFINED),
            )
            if js_truthy(domain)
            else m4_v13_user_message(
                self._general_payload(args), compact=get_properties().llm.runtime == "amd_dual_gpu",
            )
        )
        improved = get_properties().improved
        if improved and not js_truthy(domain):
            user_message = self._with_newest_reply_framing(user_message, args.get("answer"))

        result = self._call_m4(args, domain, system_prompt, user_message, model_override, prompt_id, None)
        output = self._output_from_result(result, domain, session_id)

        # Local addition (improved mode): output that could not be read as the
        # judge's JSON is retried once with a format reminder, instead of the
        # turn silently becoming "unclear" with no follow-up (toDo 4.3).
        if improved and output.get("parseFailed"):
            logger.warning("[brain/ResponseEvaluator] fast: unreadable output; retrying once %s",
                           {"sessionId": session_id, "stageId": args.get("stageId")})
            retry = self._call_m4(args, domain, system_prompt,
                                  f"{user_message}\n\nYour previous reply was not one valid JSON object. "
                                  "Reply with exactly one JSON object in the required format, nothing else.",
                                  model_override, prompt_id, 0.0)
            second = self._output_from_result(retry, domain, session_id)
            for key in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "latencyMs"):
                second[key] = (second.get(key) or 0) + (output.get(key) or 0)  # type: ignore[literal-required]
            output = second

        # B10 step 3 (improved mode only): M4 said "please repeat" on what looks
        # like a real answer -> re-run once at temperature 0 and accept that.
        if improved and self._is_suspect_repeat(output["evaluation"], args.get("answer")):
            logger.warning(
                "[brain/ResponseEvaluator] fast: repeat request on a long answer with no repeat phrase; "
                "re-running M4 at temperature 0 %s",
                {"sessionId": session_id, "stageId": args.get("stageId")},
            )
            retry_message = user_message
            if get_properties().llm.repeatable:
                # Greedy decoding returns the same output for the same input, so
                # the retry must differ: say plainly that this is an answer.
                retry_message = (
                    f"{user_message}\n\nNote: the candidate's reply is an attempt to answer, not a request to repeat "
                    "the question. Classify it as an answer (nextQuestionCategory \"yes\")."
                )
            retry = self._call_m4(args, domain, system_prompt, retry_message, model_override, prompt_id, 0.0)
            second = self._output_from_result(retry, domain, session_id)
            # Report the turn's real cost: both calls.
            for key in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "latencyMs"):
                second[key] = (second.get(key) or 0) + (output.get(key) or 0)  # type: ignore[literal-required]
            return second
        return output

    def warm_up(self, track_challenge_id: Optional[int] = None, domain: bool = False) -> None:
        """Prime the LLM server's prompt cache with this session's M4 system
        prompt (lever L2 / C4). Resolves the prompt + model exactly as
        `evaluate_fast` does. Never raises."""
        try:
            brain_warm_up = getattr(self.brain, "warm_up", None)
            if brain_warm_up is None or not get_properties().llm.warm_up:
                return
            prompt_key = _domain_m4_prompt_key() if domain else "m4_evaluator_fast"
            cfg = self.prompt_store.get_system_prompt_with_model(prompt_key, track_challenge_id)
            brain_warm_up("m4_domain" if domain else "m4_evaluator_fast", cfg.content, cfg.modelName)
        except Exception as err:  # noqa: BLE001
            logger.warning("[brain/ResponseEvaluator] M4 warm-up skipped: %s", err)

    def _call_m4(
        self,
        args: ResponseEvaluatorArgs,
        domain: Any,
        system_prompt: Any,
        user_message: str,
        model_override: Optional[str],
        prompt_id: Optional[str],
        temperature: Optional[float],
    ) -> Any:
        session_id = args.get("sessionId")
        try:
            return self.brain.call(
                BrainCallArgs(
                    model=model_override,
                    system=system_prompt,
                    user=user_message,
                    # Domain: the 11-field output runs ~150-220 tokens; 384 leaves
                    # headroom for a long followupHint. General (M4 v13): ack +
                    # ackReasoning + reasoning + followupHint run ~200-300; 512
                    # leaves headroom for a 14-word bridge plus a long hint.
                    # Reasoning models (gpt-5.x) get hidden-reasoning headroom
                    # added on top in BrainLlmClient.
                    # Local addition: the eight-part assessment adds ~60 tokens; 512 in improved mode.
                    maxTokens=(512 if get_properties().improved else 384) if js_truthy(domain) else 512,
                    # Hot path: ask for minimal reasoning so a reasoning-model fast
                    # evaluator stays fast and doesn't spend its token budget on
                    # reasoning instead of the JSON. BrainLlmClient clamps this
                    # for models that reject 'minimal'; non-reasoning models
                    # (local Ollama models, Haiku, gpt-4o) ignore it entirely.
                    reasoningEffort="minimal",
                    sessionId=session_id,
                    callType="m4_domain" if js_truthy(domain) else "m4_evaluator_fast",
                    promptId=prompt_id,
                    temperature=temperature,
                )
            )
        except Exception as err:
            # Both the configured model and its cross-provider fallback failed.
            logger.error(
                "[brain/ResponseEvaluator] fast: M4 unavailable on the configured model and its fallback; "
                "turn cannot be evaluated %s",
                {"sessionId": session_id},
                exc_info=err,
            )
            raise

    def _output_from_result(self, result: Any, domain: Any, session_id: Any) -> FastEvaluatorOutput:
        parsed = parse_or_repair_evaluator_json(result.text)
        if parsed is None:
            logger.warning(
                "[brain/ResponseEvaluator] fast: unparseable JSON, returning unclear %s",
                {"sessionId": session_id, "raw": (result.text or "")[:400]},
            )
            return self._unclear_from_result(result, False)

        # General track: read the ack trio off the RAW object before validation —
        # the schema strips `chosenShape` / `ackReasoning`, and the adapter below
        # folds `ack` into `acknowledgement`. A missing `ack` reads as '' — the
        # orchestrator's validator then falls back to a nod for a
        # planned-content shape, exactly as the brain team's reference does.
        raw = _get(parsed, "value")
        if raw is None:
            raw = {}
        parsed_repaired = bool(_get(parsed, "repaired", False))
        ack: Optional[M4V13AckOutput] = (
            None
            if js_truthy(domain)
            else {
                "chosenShape": raw.get("chosenShape") if isinstance(raw.get("chosenShape"), str) else None,
                "ackReasoning": raw.get("ackReasoning") if isinstance(raw.get("ackReasoning"), str) else None,
                "rawAck": raw.get("ack") if isinstance(raw.get("ack"), str) else "",
            }
        )

        # Both prompts call the acknowledgement `ack` on the wire — re-key it onto
        # the shared evaluation shape. Also normalise snake_case enum leaks and
        # 0-100 confidences (cheap & safe).
        validated_result = safe_parse(
            FastEvaluationSchema,
            coerce_confidence_deep(normalise_enum_values_deep(adapt_domain_evaluator_payload(raw))),
        )
        if not validated_result["success"]:
            err = validated_result["error"]
            issues: Any
            try:
                issues = err.errors()[:3]  # pydantic.ValidationError
            except Exception:
                issues = str(err)[:400]
            logger.warning(
                "[brain/ResponseEvaluator] fast: schema mismatch, returning unclear %s",
                {"sessionId": session_id, "issues": issues},
            )
            return self._unclear_from_result(result, parsed_repaired)

        validated = validated_result["data"]
        # Local addition: whether the answer addresses the question that was
        # asked ("yes" | "partly" | "no"). Not part of the ported schema, so it
        # is read off the raw object; absent from older prompt versions.
        answered = raw.get("answeredQuestion") if isinstance(raw, dict) else None
        if isinstance(answered, str) and isinstance(validated, dict):
            validated = {**validated, "answeredQuestion": answered.strip().lower()}
        # Local addition: the six-part answer assessment (`answer_assessment.py`),
        # also read off the raw object; absent from older prompt versions.
        if isinstance(raw, dict) and isinstance(validated, dict) and raw.get("dims") is not None:
            from buddy.services.buddy.brain.answer_assessment import parse_dims

            dims = parse_dims(raw.get("dims"))
            if dims:
                validated = {**validated, "dims": dims}
        usage = result.usage
        return {
            "evaluation": validated,
            "inputTokens": usage.inputTokens,
            "outputTokens": usage.outputTokens,
            "cacheReadInputTokens": usage.cacheReadInputTokens or 0,
            "cacheCreationInputTokens": usage.cacheCreationInputTokens or 0,
            "latencyMs": result.latencyMs,
            "repaired": parsed_repaired,
            "ack": ack,
        }

    @staticmethod
    def _with_newest_reply_framing(user_message: str, answer: Any) -> str:
        """B10 step 2: append one framing line plus the answer after the JSON
        payload (the payload itself is unchanged)."""
        if not isinstance(answer, str) or not answer.strip():
            return user_message
        return f"{user_message}\n\n{M4_NEWEST_REPLY_FRAMING}\n{json.dumps(answer, ensure_ascii=False)}"

    @staticmethod
    def _is_suspect_repeat(evaluation: Any, answer: Any) -> bool:
        """M4 classified the turn as a repeat request (a non-wait META hold whose
        reasoning names a repeat, or whose spoken reply is the "Sure - <question>"
        repeat pattern), yet the answer has >= 12 words and no repeat phrase."""
        if not isinstance(evaluation, dict) or not isinstance(answer, str):
            return False
        if evaluation.get("nextQuestionCategory") != "no" or evaluation.get("isWait"):
            return False
        reasoning = (evaluation.get("reasoning") or "").lower()
        response = (evaluation.get("responseIfNo") or "").strip().lower()
        says_repeat = "repeat" in reasoning or response.startswith("sure")
        if not says_repeat:
            return False
        if len(answer.split()) < B10_MIN_ANSWER_WORDS:
            return False
        normalised = re.sub(r"\s+", " ", answer.lower().replace("\u2019", "'"))
        return not any(phrase in normalised for phrase in B10_REPEAT_PHRASES)

    def _general_payload(self, args: ResponseEvaluatorArgs) -> M4V13Payload:
        """The M4 v13 INPUT contract for the general track — the brain team's
        `build_llm_payload` dict, key for key (and in order). The four
        orchestrator-decided ack constraints come from `ackPlan`; without one (a
        caller that predates the ack planner) the prompt is told to `skip`, so
        it still classifies and Buddy simply speaks no ack."""
        plan = args.get("ackPlan")
        if not js_truthy(plan):
            logger.warning(
                "[brain/ResponseEvaluator] general-track M4 call without an ack plan; asking the prompt to skip the ack %s",
                {"sessionId": args.get("sessionId"), "stageId": args.get("stageId")},
            )
        depth_remaining = args.get("depthRemaining")
        consecutive_meta = args.get("consecutiveMetaCount")
        consecutive_protected = args.get("consecutiveProtectedTopicCount")
        next_primary = args.get("nextPrimaryQuestion")
        stage_id = args.get("stageId")
        has_plan = js_truthy(plan)

        def nn(v: Any, default: Any) -> Any:  # `v ?? default`
            return default if v is None else v

        # Key order is the wire order the prompt was validated against;
        # `currentQuestion` / `currentAnswer` are passed through untouched
        # (JSON.stringify drops them if the caller left them undefined).
        return {
            "currentQuestion": args.get("question", UNDEFINED),
            "currentAnswer": args.get("answer", UNDEFINED),
            "targetClaim": js_trim(nn(args.get("targetClaim"), "")),
            "evidenceObjective": js_trim(nn(args.get("evidenceObjective"), "")),
            "minimumSufficientEvidence": js_trim(nn(args.get("minimumSufficientEvidence"), "")),
            "activeStageId": nn(stage_id, "unknown"),
            "depthRemaining": nn(depth_remaining, 0),
            "nextPrimaryQuestion": nn(next_primary, ""),
            "preferredAckShape": nn(plan.get("preferredAckShape") if has_plan else None, "skip"),  # type: ignore[union-attr]
            "availableConnectors": list(plan["availableConnectors"]) if has_plan else [],  # type: ignore[index]
            "preferredShortNodPhrase": nn(plan.get("preferredShortNodPhrase") if has_plan else None, None),  # type: ignore[union-attr]
            "preferredOpeningVariant": nn(plan.get("preferredOpeningVariant") if has_plan else None, None),  # type: ignore[union-attr]
            "consecutiveMetaCount": nn(consecutive_meta, 0),
            "consecutiveProtectedTopicCount": nn(consecutive_protected, 0),
            "conversationTail": nn(args.get("conversationTail"), []),
        }

    def _domain_context_block(self, args: ResponseEvaluatorArgs, domain: dict) -> str:
        """The M4 domain INPUT contract. One labelled block ahead of the
        question/answer pair: the domain prompt grades an answer against the bar
        M1 set for the stage, and writes the acknowledgement for a shape the
        orchestrator already chose."""
        stage_id = args.get("stageId")
        depth_remaining = args.get("depthRemaining")

        def text(key: str) -> str:  # `(args.x ?? '').trim() || 'n/a'`
            v = args.get(key)
            return js_trim("" if v is None else v) or "n/a"

        lines: list[str] = [
            f"Domain: {js_str(_get(domain, 'domain', UNDEFINED))}",
            f"Application: {js_str(application_label(domain))}",
            f"activeStageId: {js_str('unknown' if stage_id is None else stage_id)}",
            f"targetClaim: {text('targetClaim')}",
            f"evidenceObjective: {text('evidenceObjective')}",
            f"minimumSufficientEvidence: {text('minimumSufficientEvidence')}",
            f"scope_in: {text('scopeIn')}",
            f"scope_out: {text('scopeOut')}",
            f"depthRemaining: {js_str(0 if depth_remaining is None else depth_remaining)}",
        ]
        tool_slots = args.get("toolSlots")
        if tool_slots is None:
            tool_slots = []
        if len(tool_slots) > 0:
            parts: list[str] = []
            for slot in tool_slots:
                role = _get(slot, "role")
                parts.append(js_str(_get(slot, "jobTool", UNDEFINED)) + (f" ({js_str(role)})" if js_truthy(role) else ""))
            rendered = " | ".join(parts)
            lines.append(f"toolSlots: {rendered}")
        else:
            # Explicit, not omitted: the prompt's Step 1 branches on "no jobTool
            # exists", and a silently missing line reads as an authoring slip.
            lines.append("toolSlots: none (tool-agnostic stage)")
        ruled_out = args.get("ruledOutTools")
        if ruled_out is None:
            ruled_out = []
        if len(ruled_out) > 0:
            lines.append(f"Tools already ruled out this interview: {', '.join('' if t is None else js_str(t) for t in ruled_out)}")
        # `!== undefined`: a key that is present (even null) prints.
        if "consecutiveMetaCount" in args:
            lines.append(f"Consecutive meta count: {js_str(args.get('consecutiveMetaCount'))}")
        if "consecutiveProtectedTopicCount" in args:
            # The domain prompt runs its own 3-strike protected-topic escalation
            # off this counter, so it must be passed pre-increment (prior turns
            # only).
            lines.append(f"Consecutive protected-topic count: {js_str(args.get('consecutiveProtectedTopicCount'))}")

        sections: list[str] = ["\n".join(lines)]
        if js_truthy(args.get("ackDirectives")):
            sections.append(render_domain_ack_directives(args["ackDirectives"]))  # type: ignore[arg-type]
        # compactContext already carries the candidate/role header plus the last
        # four turns; the domain prompt reads it for the ack anchor.
        compact = args.get("compactContext")
        tail = js_trim("" if compact is None else compact)
        if tail:
            sections.append(f"Conversation context:\n{tail}")
        return "\n\n".join(sections)

    @staticmethod
    def to_legacy_classification(c: Optional[str]) -> str:
        """Map the brain's classification taxonomy to the legacy 5-class one for
        downstream consumers.

        The three domain-track labels fold into `generic`: `insufficient` (named
        nothing concrete) and the two shape failures `workflowFragmented` /
        `verificationSubjective` all mean "the answer did not clear the bar",
        which is exactly what `generic` carries downstream.
        """
        if c == "specific":
            return "specific"
        if c in (
            "tooGeneric",
            "scopeMismatch",
            "ownershipUnclear",
            "metricUnverified",
            "knowledgeThin",
            "departureVague",
            "insufficient",
            "workflowFragmented",
            "verificationSubjective",
        ):
            return "generic"
        if c in ("dateConflict", "gapOrOverlap", "inconsistent"):
            return "contradictory"
        if c in ("evasive", "livenessRefused", "livenessSuspicious"):
            return "evasive"
        if c == "livenessComplied":
            return "specific"
        # 'unclear' and default
        return "unclear"

    def _unclear_from_result(self, result: Any, repaired: bool) -> FastEvaluatorOutput:
        """Unclear fallback that still reports the call's real usage + latency."""
        usage = result.usage
        return {
            "parseFailed": True,
            # Copy: callers widen / mutate the evaluation; never hand out the
            # module-level constant itself.
            "evaluation": dict(FAST_UNCLEAR_FALLBACK),
            "inputTokens": usage.inputTokens,
            "outputTokens": usage.outputTokens,
            "cacheReadInputTokens": getattr(usage, "cacheReadInputTokens", None) or 0,
            "cacheCreationInputTokens": getattr(usage, "cacheCreationInputTokens", None) or 0,
            "latencyMs": result.latencyMs,
            "repaired": repaired,
            "ack": None,
        }
