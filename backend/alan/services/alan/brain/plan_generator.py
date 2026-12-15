"""Port of server/services/alan/brain/PlanGenerator.ts.

Brain M1 plan generator. Mirrors `prompt_plan_generator.generate` from
ai_interviewer_brain/prompt_plan_generator.py (PROMPT_VERSION 1.12).

Runs once per session, before the interview starts. Output is the
complete 9-stage plan persisted to AlanInterviewPlan.plan_json; the
BrainOrchestrator reads from it on every turn.

Model + prompt are DB-driven per challenge (PromptStore). The token budget
is sized from the resolved model — see `_plan_token_budget`.

Failure mode: raises PlanGenerationError. BrainLlmClient has already
retried the DB-configured model and failed over to the other provider's
paired model by then, so there is nothing left to try — no scaffold plan,
no static questions. ClaimExtractionService marks the session's plan
FAILED and the candidate sees a generic "technical issue" message.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from typing import Any, Optional, TypedDict

from pydantic import ValidationError

from alan.container import Container
from alan.services.alan.brain.brain_errors import PlanGenerationError
from alan.services.alan.brain.brain_llm_client import BrainCallArgs, BrainCallResult, BrainLlmClient
from alan.services.alan.brain.compact_domain_plan import (
    COMPACT_DOMAIN_SYSTEM,
    STAGE_GOALS,
    STOCK_COMPACT_PLAN_VERSION,
    domain_question_schema,
    expand_domain_questions,
)
from alan.services.alan.brain.domain_candidate_context import (
    _MISSING,
    local_domain_candidate_context,
    js_json_stringify,
    js_len,
    js_slice,
    js_trim,
)
from alan.services.alan.brain.domain_interview import DOMAIN_HANDS_ON_STAGE_IDS, DOMAIN_PROMPT_KEYS
from alan.config import get_properties
from alan.services.alan.brain.interview_tuning import (
    add_tuning_to_user_message,
    apply_interview_tuning,
    resolve_interview_tuning,
)
from alan.services.alan.brain.json_repair import (
    coerce_stage_type_deep,
    normalise_enum_values_deep,
    parse_or_repair_plan_json,
    snake_to_camel_deep,
)
from alan.services.alan.brain.m1_domain_normalizer import is_domain_plan_shape, normalize_domain_plan
from alan.services.alan.brain.m1_v10_normalizer import is_v10_plan_shape, normalize_v10_plan
from alan.services.alan.brain.prompt_store import PromptStore
from alan.services.alan.brain.types._zod import safe_parse
from alan.services.alan.brain.types.plan import PlanSchema, is_domain_plan, is_v10_plan

logger = logging.getLogger("alan.plan_generator")

# Visible-output token budget for the M1 call, and the larger budget used for
# the single truncation retry.
#
# The M1 v10 prompt asks for 10-12 substantive stages, each carrying one
# pre-generated question for all 10 branch keys — roughly 7k output tokens of
# JSON before any hidden reasoning. The previous 8192/12000 pair was sized for
# the pv2.x 4-8 stage plan and truncates a v10 plan (which then either fails
# or, worse, gets silently trimmed to the last well-formed stage by
# repair_truncated_json). The brain's reference implementation uses
# max_output_tokens=24000 for the same prompt.
#
# BrainLlmClient adds REASONING_OUTPUT_HEADROOM_TOKENS on top for reasoning
# models (gpt-5.x / o-series), so the request cap is higher than the numbers
# here. These are ceilings, not spend — a pv2.5 plan still emits ~4k tokens.
M1_MAX_TOKENS = 24_000
M1_MAX_TOKENS_RETRY = 32_000

# Models whose API `max_output_tokens` / `max_tokens` ceiling sits below
# M1_MAX_TOKENS. Sending more is a hard 400 from the provider, which would
# fail the plan. The model is admin-selectable per challenge, so this is
# defensive: anything not listed gets the full budget.
# Prefix-matched, longest-specific first.
M1_MODEL_TOKEN_CEILINGS: tuple[tuple[str, int], ...] = (
    ("gpt-4o", 12_000),  # provider cap 16_384
    ("gpt-4.1", 24_000),  # provider cap 32_768
    ("claude-3-5", 8_192),  # provider cap 8_192
    ("claude-3.5", 8_192),
    ("claude-3-", 4_096),
)


def _plan_token_budget(model_name: Optional[str]) -> dict[str, int]:
    """Resolve the (first-attempt, retry) token budgets for a resolved model id."""
    model_id = (model_name if model_name is not None else "").lower()
    ceiling = next((c for prefix, c in M1_MODEL_TOKEN_CEILINGS if model_id.startswith(prefix)), None)
    if ceiling is None:
        return {"first": M1_MAX_TOKENS, "retry": M1_MAX_TOKENS_RETRY}
    return {"first": min(M1_MAX_TOKENS, ceiling), "retry": min(M1_MAX_TOKENS_RETRY, ceiling)}


class PlanGeneratorArgs(TypedDict, total=False):
    sessionId: str
    claims: dict[str, Any]
    timelineIssues: list[dict[str, Any]]
    # Optional role overlay text (loaded by caller from PromptStore + role resolver).
    roleOverlay: Optional[str]
    # Optional job description (ms2_job_details.summarised_public_description) for
    # the role the candidate is interviewing for. When present, M1 weights the
    # plan toward it (e.g. a jobSpecificFit stage). None → no JD available
    # (legacy/unlinked session); the plan is generated from the resume alone.
    #
    # NOTE: the JD is only embedded in the M1 prompt when the challenge's
    # `alan_configuration.embed_job_description` flag is true (resolved here from
    # `trackChallengeId`). When the flag is false/unset the JD is dropped even if
    # provided.
    jobDescription: Optional[str]
    # Session's track challenge — PromptStore resolves it to the challenge and
    # loads the active + latest m1_plan prompt (+ its model) for it, falling
    # back to the global default. None → global prompts.
    trackChallengeId: Optional[int]
    # Domain-expertise track context (DomainInterviewContext dict), resolved once
    # at session creation and re-read here from the session's stamp. Non-None
    # switches the prompt key to `m1_domain` and the user message to the domain
    # INPUT contract (domain + application, no claim graph). None → the general
    # `m1_plan` path.
    domain: Optional[dict[str, Any]]
    # `alan_profile_snapshots.raw_profile` — the whole parsed profile, used as
    # `candidate_context` on the DOMAIN path only (Shahriar's enrichment
    # proposal, 2026-09-24). The general M1 path keeps the short prose
    # paragraph; see `domain_candidate_context` for why the domain path needs
    # more. Optional and best-effort: a missing snapshot degrades to the same
    # paragraph the general path uses.
    profileSnapshot: Optional[dict[str, Any]]


class PlanGeneratorOutput(TypedDict):
    plan: dict[str, Any]
    inputTokens: int
    outputTokens: int
    latencyMs: int
    repaired: bool


def _parsed_get(parsed: Any, key: str) -> Any:
    """`parse_or_repair_plan_json` returns `{value, repaired}` (a dict per the
    porting rules); tolerate an attribute-style result too."""
    if isinstance(parsed, dict):
        return parsed.get(key)
    return getattr(parsed, key)


def _safe_parse_plan(value: Any) -> tuple[bool, Optional[dict[str, Any]], list[Any]]:
    """`PlanSchema.safeParse(value)` → (success, data, issues)."""
    res = safe_parse(PlanSchema, value)
    if res["success"]:
        return True, res["data"], []
    err = res["error"]
    issues = err.errors() if isinstance(err, ValidationError) else [str(err)]
    return False, None, issues


class PlanGenerator:
    def __init__(
        self,
        brain: Optional[BrainLlmClient] = None,
        prompt_store: Optional[PromptStore] = None,
    ) -> None:
        self.brain = brain if brain is not None else Container.get(BrainLlmClient)
        self.prompt_store = prompt_store if prompt_store is not None else Container.get(PromptStore)

    def generate(self, args: PlanGeneratorArgs) -> PlanGeneratorOutput:
        session_id = args.get("sessionId")
        track_challenge_id = args.get("trackChallengeId")
        claims = args.get("claims") or {}
        timeline_issues = args.get("timelineIssues") or []
        role_overlay = args.get("roleOverlay")

        domain = args.get("domain")
        # JS truthiness: any object (even `{}`) selects the domain path.
        prompt_key = DOMAIN_PROMPT_KEYS["m1"] if _js_truthy(domain) else "m1_plan"
        try:
            cfg = self.prompt_store.get_system_prompt_with_model(prompt_key, track_challenge_id)
            system_prompt: str = cfg.content
            model_override: Optional[str] = cfg.modelName if cfg.modelName is not None else None
            prompt_id: Optional[str] = cfg.promptId
        except Exception as err:  # noqa: BLE001 — every load failure aborts the plan
            logger.error(
                "[brain/PlanGenerator] system prompt load failed; plan generation aborted %s",
                {"sessionId": session_id, "trackChallengeId": track_challenge_id, "promptKey": prompt_key},
                exc_info=err,
            )
            raise PlanGenerationError("prompt_load_failed", err) from err

        # Only embed the job description in the M1 prompt when the challenge has
        # opted in via `alan_configuration.embed_job_description`. Best-effort: a
        # config lookup failure degrades to "do not embed" rather than blocking
        # plan generation.
        embed_job_description = False
        alan_config: Any = None
        try:
            alan_config = self.prompt_store.get_challenge_alan_configuration(track_challenge_id)
            embed_job_description = _js_truthy(alan_config.get("embed_job_description")) if alan_config else False
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[brain/PlanGenerator] alan_configuration lookup failed; not embedding JD %s",
                {"sessionId": session_id, "error": str(err)},
            )
        effective_job_description: Optional[str] = (
            args.get("jobDescription") if embed_job_description else None
        )

        user_message = (
            self._build_domain_user_message(
                claims, domain, effective_job_description, args.get("profileSnapshot")
            )
            if _js_truthy(domain)
            else self._build_user_message(claims, timeline_issues, role_overlay, effective_job_description)
        )

        # Local addition — per-challenge difficulty / depth
        # (`alan_configuration.interview_tuning`, see interview_tuning.py). None
        # when the challenge does not set it: the message and the plan are then
        # exactly what they were. `auto` reads the level off the job description
        # whether or not the JD is embedded in the prompt.
        tuning = resolve_interview_tuning(alan_config, args.get("jobDescription"))
        if tuning:
            logger.info(
                "[brain/PlanGenerator] interview tuning resolved %s", {"sessionId": session_id, **tuning}
            )
        user_message = add_tuning_to_user_message(user_message, tuning)
        # Local addition: this candidate's interview length (interview_time.py).
        from alan.services.alan.brain.interview_time import add_time_to_user_message, apply_time_budget

        interview_minutes = alan_config.get("interview_minutes") if isinstance(alan_config, dict) else None
        user_message = add_time_to_user_message(user_message, interview_minutes)
        bank_plan = self._question_bank_plan(args, domain, alan_config, tuning)
        if bank_plan is not None:
            apply_time_budget(bank_plan["plan"], interview_minutes)
        if bank_plan is not None:
            return bank_plan
        local_amd = get_properties().llm.runtime == "amd_dual_gpu"
        first_message = user_message
        if local_amd:
            first_message += (
                "\n\nReturn compact JSON and keep every required stage, branch and field. "
                "Use short spoken questions with a single focus. Keep metadata, rationales and "
                "condition descriptions to a short phrase. Preserve the required artifacts "
                "and the detail that distinguishes each question from earlier questions."
            )

        token_budget = _plan_token_budget(model_override)
        compact = None
        if local_amd and domain and cfg.version == STOCK_COMPACT_PLAN_VERSION and cfg.isUnmodifiedSeed:
            compact = self._generate_compact_domain(args, domain, effective_job_description, model_override, prompt_id)

        try:
            result = compact[0] if compact else self.brain.call(
                BrainCallArgs(
                    model=model_override,
                    system=system_prompt,
                    user=first_message,
                    maxTokens=token_budget["first"],
                    sessionId=session_id,
                    callType="m1_domain" if _js_truthy(domain) else "m1_plan",
                    promptId=prompt_id,
                )
            )
        except Exception as err:  # noqa: BLE001
            # BrainLlmClient already retried the configured model and failed over
            # to the other provider; both legs failed.
            logger.error(
                "[brain/PlanGenerator] M1 unavailable on the configured model and its fallback; "
                "plan generation aborted %s",
                {"sessionId": session_id},
                exc_info=err,
            )
            raise PlanGenerationError("llm_unavailable", err) from err

        # Single retry on truncation: if the parser fails on the first response,
        # try again with a higher token budget per the handoff doc.
        parsed = {"value": compact[1], "repaired": False} if compact else parse_or_repair_plan_json(result.text)
        if parsed is None:
            logger.warning(
                "[brain/PlanGenerator] first plan unparseable; retrying with a larger token budget %s",
                {"sessionId": session_id, "maxTokens": token_budget["retry"]},
            )
            try:
                # NOTE: callType is 'm1_plan' here even on the domain path — kept
                # verbatim from the TS.
                retry = self.brain.call(
                    BrainCallArgs(
                        model=model_override,
                        system=system_prompt,
                        user=user_message,
                        maxTokens=token_budget["retry"],
                        sessionId=session_id,
                        # Local fix: a domain plan retry is an m1_domain call (its timeout and
                        # model lane), not m1_plan as the ported code had it off the AMD runtime.
                        callType="m1_domain" if _js_truthy(domain) else "m1_plan",
                        promptId=prompt_id,
                    )
                )
                parsed = parse_or_repair_plan_json(retry.text)
                # Use the retry's token count + latency since that's what's authoritative now.
                result = retry
            except Exception as err:  # noqa: BLE001
                logger.error(
                    "[brain/PlanGenerator] truncation retry unavailable on the configured model and its "
                    "fallback; plan generation aborted %s",
                    {"sessionId": session_id},
                    exc_info=err,
                )
                raise PlanGenerationError("llm_unavailable", err) from err

        if parsed is None:
            logger.error(
                "[brain/PlanGenerator] retry still unparseable; plan generation aborted %s "
                "(M1 plan unparseable after the truncation retry)",
                {"sessionId": session_id},
            )
            raise PlanGenerationError("unparseable")

        normalised = compact[1] if compact else self._normalise_plan_shape(
            _parsed_get(parsed, "value"), session_id, args, domain,
        )
        ok, validated, issues = _safe_parse_plan(normalised)
        if not ok or validated is None:
            logger.error(
                "[brain/PlanGenerator] plan schema mismatch; plan generation aborted %s "
                "(M1 plan failed PlanSchema validation)",
                {"sessionId": session_id, "issues": issues[:3]},
            )
            raise PlanGenerationError("schema_mismatch")

        # pv2.0 BC-032 — deterministic skim coverage post-validator. If the
        # resume has 3+ employers and any non-deep-probed employer carries a
        # specific claim, the plan must contain >=1 employmentSkim stage. On
        # miss, retry M1 once with a larger budget and an explicit reminder.
        #
        # NOT applied to M1 v10 plans: that prompt retires employmentSkim outright
        # ("Do not create an `employmentSkim` section" — §Section flow) and covers
        # secondary roles through projectFocus / normal employment stages instead.
        # Leaving the gate on would fire a guaranteed-to-fail extra M1 call on
        # every 3+ employer session, costing a full plan-generation round trip
        # before falling back to the plan we already had.
        plan = validated
        used_tokens = {
            "input": result.usage.inputTokens,
            "output": result.usage.outputTokens,
            "latency": result.latencyMs,
        }
        repaired = bool(_parsed_get(parsed, "repaired"))
        # The skim coverage gate is an employment-history rule. A domain plan has
        # no employment stages at all, so it can never satisfy the gate and would
        # burn a full extra M1 round trip on every session before falling back to
        # the plan we already had — the same reason v10 plans are exempt.
        if not is_v10_plan(plan) and not is_domain_plan(plan) and not _skim_coverage_ok(plan, claims):
            logger.info(
                "[brain/PlanGenerator] skim coverage gate failed; retrying M1 once with a larger token budget %s",
                {"sessionId": session_id, "maxTokens": token_budget["retry"]},
            )
            try:
                retry_message = self._build_user_message(
                    claims,
                    timeline_issues,
                    role_overlay,
                    effective_job_description,
                    "The previous plan attempt was missing required employmentSkim stages. "
                    "The candidate has 3+ employers and at least one non-deep-probed employer carries a specific claim. "
                    "You MUST include >=1 employmentSkim<N> stage at depthBudget=0 with skippable=true, placed at the "
                    "end of the plan immediately before closing, anchored to a SPECIFIC named claim from that employer.",
                )
                retry_message = add_tuning_to_user_message(retry_message, tuning)
                retry = self.brain.call(
                    BrainCallArgs(
                        model=model_override,
                        system=system_prompt,
                        user=retry_message,
                        maxTokens=token_budget["retry"],
                        sessionId=session_id,
                        callType="m1_plan",
                        promptId=prompt_id,
                    )
                )
                reparsed = parse_or_repair_plan_json(retry.text)
                if reparsed is not None:
                    renormalised = self._normalise_plan_shape(
                        _parsed_get(reparsed, "value"), session_id, args, domain
                    )
                    re_ok, revalidated, _ = _safe_parse_plan(renormalised)
                    if re_ok and revalidated is not None and _skim_coverage_ok(revalidated, claims):
                        plan = revalidated
                        used_tokens = {
                            "input": retry.usage.inputTokens,
                            "output": retry.usage.outputTokens,
                            "latency": retry.latencyMs,
                        }
                        repaired = bool(_parsed_get(reparsed, "repaired"))
                    else:
                        logger.warning(
                            "[brain/PlanGenerator] skim coverage retry still missing skim stages; "
                            "keeping original plan %s",
                            {"sessionId": session_id},
                        )
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "[brain/PlanGenerator] skim coverage retry failed; keeping original plan %s",
                    {"sessionId": session_id, "error": str(err)},
                )

        # Local addition — stamp `interviewTuning` (follow-up counts and the two
        # session limits for the configured depth) on the validated plan. The
        # stages are not modified: `depthBudget` is also the scoring weight.
        if tuning:
            from alan.services.alan.brain.eval_config import EVAL_CONFIG

            limits = EVAL_CONFIG["interview_limits"]
            domain_plan = is_domain_plan(plan)
            apply_interview_tuning(
                plan,
                tuning,
                domain=domain_plan,
                standard_followup_cap=limits["max_global_followups_domain" if domain_plan else "max_global_followups_deep"],
            )
        apply_time_budget(plan, interview_minutes)

        return {
            "plan": plan,
            "inputTokens": used_tokens["input"],
            "outputTokens": used_tokens["output"],
            "latencyMs": used_tokens["latency"],
            "repaired": repaired,
        }

    def _question_bank_plan(
        self, args: PlanGeneratorArgs, domain: Any, alan_config: Any, tuning: Any,
    ) -> Optional[PlanGeneratorOutput]:
        """Improved mode, domain track: when the challenge lists its own questions,
        build the plan from them without an LLM call (see question_bank.py)."""
        from alan.services.alan.brain.question_bank import build_bank_plan, question_bank

        if not _js_truthy(domain) or not isinstance(domain, dict):
            return None
        bank = question_bank(alan_config)
        session_id = args.get("sessionId")
        if not bank and isinstance(alan_config, dict) and alan_config.get("question_bank") == "auto":
            bank = self._auto_question_bank(args, domain, alan_config, session_id)
        if not bank:
            return None
        tools = list(dict.fromkeys(
            tool.strip() for tool in [domain.get("application"), *(domain.get("applications") or [])]
            if isinstance(tool, str) and tool.strip()
        ))
        claims = args.get("claims") or {}
        raw = build_bank_plan(bank, domain=domain.get("domain"), tools=tools,
                              first_name=_first_name(claims.get("candidateName")), alan_config=alan_config)
        plan = self._normalise_plan_shape(raw, session_id, args, domain)
        ok, validated, issues = _safe_parse_plan(plan)
        if not ok or validated is None:
            logger.error("[brain/PlanGenerator] question-bank plan failed validation %s",
                         {"sessionId": session_id, "issues": issues[:3]})
            raise PlanGenerationError("schema_mismatch")
        if tuning:
            from alan.services.alan.brain.eval_config import EVAL_CONFIG

            apply_interview_tuning(validated, tuning, domain=True,
                                   standard_followup_cap=EVAL_CONFIG["interview_limits"]["max_global_followups_domain"])
        # The follow-ups for these questions, if the role's save did not already
        # prepare them. The interview starts without waiting for them.
        from alan.services.alan.brain.bank_probes import edited_points, prepare_in_background
        from alan.services.alan.brain.question_bank import is_bank_stage

        prepare_in_background(self.brain, [s["primaryQuestion"] for s in validated["stages"]
                                           if is_bank_stage(s.get("stageId"))
                                           and not edited_points(alan_config, s["primaryQuestion"])], domain.get("domain") or "", session_id)
        logger.info("[brain/PlanGenerator] question-bank plan built %s",
                    {"sessionId": session_id, "questions": len(bank)})
        return {"plan": validated, "inputTokens": 0, "outputTokens": 0, "latencyMs": 0, "repaired": False}

    def _auto_question_bank(self, args: PlanGeneratorArgs, domain: dict, alan_config: dict,
                            session_id: Optional[str]) -> list[dict[str, str]]:
        """Improved mode, `question_bank: "auto"`: the background model writes the
        bank from the job description - practical cases on the skills the job
        needs, instead of the 17-stage tool script. Questions that fail the
        checks are dropped; an empty result falls back to the tool script."""
        key, payload, count = self._auto_bank_request(args.get("jobDescription"), domain, alan_config)
        if payload is None:
            return []
        from alan.locks import held

        # A session that starts while the job's bank is being written (by a
        # challenge save or another session, in any process) waits for it.
        with held(f"auto-question-bank:{key}", wait_s=180, lease_s=180):
            return self._auto_question_bank_locked(key, payload, count, session_id)

    def cached_auto_bank(self, job_description: Any, domain: dict, alan_config: dict) -> list[dict[str, str]]:
        """The job's written questions if they exist already; never calls a model."""
        from alan.services.alan.brain import plan_cache

        key, _payload, _count = self._auto_bank_request(job_description, domain, alan_config)
        bank = ((plan_cache.get(key) or {}).get("plan") or {}).get("bank")
        return bank if isinstance(bank, list) else []

    @staticmethod
    def _auto_bank_request(job_description: Any, domain: dict, alan_config: dict):
        """(cache key, model payload, question count) for a job's bank; all None
        without a job description."""
        from alan.services.alan.brain.question_bank import AUTO_BANK_SYSTEM

        count = alan_config.get("question_bank_count")
        count = count if type(count) is int and 5 <= count <= 25 else 12
        jd = (job_description if isinstance(job_description, str) else "").strip()
        if not jd:
            return None, None, None
        # One bank per job, not per candidate: every candidate for the job gets the
        # same questions (comparable scores), so the bank depends only on the job
        # and is cached on that (plan_cache; the first session for a job pays the
        # ~17 s model call, every later one starts at once).
        payload = {"domain": domain.get("domain"), "jobDescription": jd[:6000], "count": count,
                   "level": (alan_config.get("interview_tuning") or {}).get("difficulty")}
        from alan.services.alan.brain import plan_cache

        return plan_cache.cache_key({"autoQuestionBank": payload}, {"auto_bank": AUTO_BANK_SYSTEM}), payload, count

    def _auto_question_bank_locked(self, key, payload, count, session_id):
        from alan.services.alan.brain import plan_cache
        from alan.services.alan.brain.question_bank import AUTO_BANK_SYSTEM, clean_auto_bank, question_bank

        cached = ((plan_cache.get(key) or {}).get("plan") or {}).get("bank")
        if isinstance(cached, list) and cached:
            logger.info("[brain/PlanGenerator] auto question bank from cache %s", {"sessionId": session_id})
            return cached
        try:
            result = self.brain.call(BrainCallArgs(
                model=None, system=AUTO_BANK_SYSTEM, user=json.dumps(payload, ensure_ascii=False), maxTokens=2400,
                sessionId=session_id, callType="m1_domain_compact", temperature=0.2, expectJson=True,
            ))
            raw = json.loads(re.search(r"\{.*\}", result.text or "", re.S).group(0))
        except Exception as err:  # noqa: BLE001 - the tool script is the fallback
            logger.warning("[brain/PlanGenerator] auto question bank unavailable; using the domain script %s",
                           {"sessionId": session_id, "error": type(err).__name__})
            return []
        bank = question_bank({"question_bank": clean_auto_bank(raw)})
        logger.info("[brain/PlanGenerator] auto question bank written %s",
                    {"sessionId": session_id, "questions": len(bank), "asked": count})
        if len(bank) < min(5, count):
            return []
        plan_cache.put(key, {"plan": {"bank": bank}})
        return bank

    def _generate_compact_domain(
        self,
        args: PlanGeneratorArgs,
        domain: dict[str, Any],
        job_description: Optional[str],
        model: Optional[str],
        prompt_id: Optional[str],
    ) -> Optional[tuple[BrainCallResult, dict[str, Any]]]:
        claims = args.get("claims") or {}
        tools = list(dict.fromkeys(
            tool.strip() for tool in [domain.get("application"), *(domain.get("applications") or [])]
            if isinstance(tool, str) and tool.strip()
        ))
        if not tools:
            return None
        ctx = local_domain_candidate_context(args.get("profileSnapshot"), claims)
        payload = {
            "domain": domain.get("domain"),
            "tools": tools,
            "jobDescription": job_description,
            "candidateContext": ctx["text"],
            "stageGoals": {
                stage: {"goal": goal, "handsOn": stage in DOMAIN_HANDS_ON_STAGE_IDS}
                for stage, goal in STAGE_GOALS.items()
            },
        }
        session_id = args.get("sessionId")
        try:
            response = self.brain.call(BrainCallArgs(
                model=model, system=COMPACT_DOMAIN_SYSTEM, user=json.dumps(payload, ensure_ascii=False),
                maxTokens=2300, sessionId=session_id, callType="m1_domain_compact",
                promptId=prompt_id, temperature=0.15, expectJson=True,
                jsonSchema=domain_question_schema(len(tools)),
            ))
            value = expand_domain_questions(json.loads(response.text), tools, _first_name(claims.get("candidateName")))
            if value is not None:
                plan = self._normalise_plan_shape(value, session_id, args, domain)
                ok, validated, issues = _safe_parse_plan(plan)
                if ok and validated is not None:
                    return response, plan
                logger.warning(
                    "[PlanGenerator] compact domain plan schema issues session=%s issues=%s",
                    session_id, str(issues)[:600],
                )
            logger.warning("[PlanGenerator] compact domain plan failed validation; using full prompt session=%s", session_id)
        except Exception as err:
            logger.warning("[PlanGenerator] compact domain plan unavailable; using full prompt session=%s error=%s", session_id, type(err).__name__)
        return None

    def _normalise_plan_shape(
        self,
        value: Any,
        session_id: Optional[str],
        args: PlanGeneratorArgs,
        domain: Optional[dict[str, Any]],
    ) -> Any:
        """Run the shared key/enum normalisers, then — when the response carries the
        M1 v10 shape — the v10 adapter, so what reaches PlanSchema (and what we
        persist to plan_json) is always the canonical orchestrator shape.

        Detection is per-response rather than flag-driven on purpose: prompts are
        resolved per challenge from `alan_brain_prompts`, so one challenge can be
        on v10 while another is still on pv2.5, in the same process.
        """
        shaped = self._normalise_plan_shape_inner(value, session_id, args, domain)
        from alan.config import get_properties

        if not get_properties().improved:
            return shaped
        # Local addition: the same spoken-line repair the live turn gets, applied
        # once to every planned question, plus a log of quiz-style or two-part
        # questions so a reviewer can see what the model wrote.
        from alan.services.alan.brain.conversation_guard import lint_plan_questions

        from alan.services.alan.brain.plan_coverage import enforce_coverage

        is_domain = bool(_js_truthy(domain) or is_domain_plan_shape(shaped))
        from alan.services.alan.brain.question_bank import is_bank_plan

        if is_bank_plan(shaped):
            # Recruiter-authored questions: asked as written, no stock stages added.
            return shaped
        # Deterministic coverage: every must-cover domain stage and every
        # high-importance résumé claim gets a stage, whatever the model wrote.
        shaped, _coverage = enforce_coverage(shaped, domain=is_domain, claims=args.get("claims"), session_id=session_id)
        if not is_domain:
            shaped = _ensure_min_general_stages(shaped, session_id)
        shaped, findings = lint_plan_questions(shaped)
        if findings:
            logger.warning(
                "[brain/PlanGenerator] plan question check %s",
                {"sessionId": session_id, "count": len(findings), "findings": findings[:12]},
            )
        return shaped

    def _normalise_plan_shape_inner(
        self,
        value: Any,
        session_id: Optional[str],
        args: PlanGeneratorArgs,
        domain: Optional[dict[str, Any]],
    ) -> Any:
        normalised = coerce_stage_type_deep(normalise_enum_values_deep(snake_to_camel_deep(value)))
        # Domain first: a domain plan can also look v10-ish (no openingMessage),
        # and only the domain normalizer knows how to fill in candidateName / role
        # / stageLabel from the session's domain context.
        if _js_truthy(domain) or is_domain_plan_shape(normalised):
            logger.info(
                "[brain/PlanGenerator] M1 domain plan shape detected; normalising %s",
                {"sessionId": session_id, "domainConfigured": _js_truthy(domain)},
            )
            claims = args.get("claims") or {}
            candidate_name = claims.get("candidateName")
            d = domain or {}
            return normalize_domain_plan(
                normalised,
                {
                    "candidateName": candidate_name if candidate_name is not None else "Candidate",
                    "domain": d.get("domain") if d.get("domain") is not None else "",
                    "application": d.get("application") if d.get("application") is not None else "",
                    "applications": d.get("applications") if d.get("applications") is not None else [],
                },
            )
        if not is_v10_plan_shape(normalised):
            return normalised
        logger.info("[brain/PlanGenerator] M1 v10 plan shape detected; normalising %s", {"sessionId": session_id})
        return normalize_v10_plan(normalised)

    def _build_domain_user_message(
        self,
        claims: dict[str, Any],
        domain: dict[str, Any],
        job_description: Optional[str],
        profile_snapshot: Optional[dict[str, Any]],
    ) -> str:
        """The M1 domain INPUT contract, verbatim from the domain prompt: only
        `domain` and `application` are required; everything else is optional
        context. Key casing matches the prompt's documented contract exactly
        (`candidate_context` is the one snake_case key in it).

        Deliberately NOT sent: the claim graph, timeline arithmetic and metric
        claims the general M1 reads. A domain interview probes proficiency with one
        application, and the prompt invents its own scenario from
        domain + application — feeding it résumé fraud surface area would pull its
        17 fixed stages off-script.
        """
        # Local: an uploaded résumé (text only, no structured fields) is sent as
        # scrubbed text instead of the paragraph — see `local_domain_candidate_context`.
        ctx = local_domain_candidate_context(profile_snapshot, claims)
        candidate_context = ctx["text"]
        logger.info(
            "[brain/PlanGenerator] domain candidate_context assembled %s",
            {"source": ctx["source"], "chars": js_len(candidate_context) if candidate_context is not None else 0},
        )
        applications = domain.get("applications")
        applications = applications if applications is not None else []
        # A key the TS reads as `undefined` is dropped by JSON.stringify — `_MISSING`
        # reproduces that.
        payload: dict[str, Any] = {
            "candidateName": _first_name(claims.get("candidateName")),
            "domain": domain.get("domain", _MISSING),
            "application": domain.get("application", _MISSING),
        }
        # Multi-app mode. Sent ONLY when the challenge actually names more than
        # one application, so a single-app plan's user message is byte-identical
        # to what it was before multi-app existed — M1 v5.1 dedupes the two
        # fields anyway, but an unchanged prompt is an unchanged plan.
        if len(applications) > 1:
            payload["applications"] = applications
        # `jobDescription?.trim() || null`
        payload["jobDescription"] = (js_trim(job_description) if job_description is not None else None) or None
        payload["candidate_context"] = candidate_context
        return f"{js_json_stringify(payload, 2)}\n\nGenerate the full plan now. Output ONLY JSON."

    def _build_user_message(
        self,
        claims: dict[str, Any],
        timeline_issues: list[dict[str, Any]],
        role_overlay: Optional[str],
        job_description: Optional[str],
        reminder: Optional[str] = None,
    ) -> str:
        sections: list[str] = []
        sections.append("CANDIDATE PROFILE:")
        sections.append(js_json_stringify(claims, 2))

        if len(timeline_issues) > 0:
            sections.append("\nTIMELINE ARITHMETIC:")
            for issue in timeline_issues:
                line = f"- [{str(issue['severity']).upper()}] {issue['rule']}: {issue['description']}"
                if issue.get("note"):
                    line += f" ({issue['note']})"
                sections.append(line)
        else:
            sections.append("\nTIMELINE ARITHMETIC: clean (no flagged gaps or overlaps)")

        # Surface metric claims so the M1 prompt's "METRIC CLAIMS DETECTED" rule
        # can fire. We do a light heuristic scan on employment description fields.
        metric_claims = self._extract_metric_claims(claims)
        if len(metric_claims) > 0:
            sections.append("\nMETRIC CLAIMS DETECTED:")
            for m in metric_claims:
                company = m["company"] if m["company"] is not None else "unknown"
                sections.append(f"- {company}: {m['text']}")

        # pv2.2 BC-032 — surface derived seniority-change signals separately so
        # M1's CLAIM-GRAPH FIELDS TO READ block treats them as first-class
        # fraud-probe surface area.
        seniority_changes = claims.get("seniorityChanges")
        if seniority_changes and len(seniority_changes) > 0:
            sections.append("\nSENIORITY CHANGES DETECTED:")
            for c in seniority_changes:
                sections.append(
                    f"- {c['kind']}: {_q(c.get('fromTitle'))} at {_q(c.get('fromCompany'))} → "
                    f"{_q(c.get('toTitle'))} at {_q(c.get('toCompany'))}"
                )

        if role_overlay and len(js_trim(role_overlay)) > 0:
            sections.append("\nROLE OVERLAY:")
            sections.append(role_overlay)

        # Job description (ms2_job_details.summarised_public_description) for the role the candidate
        # applied to. M1 reads this as `jobDescription` to weight interview focus
        # and (optionally) author a jobSpecificFit stage. Passed in full per
        # product decision — no truncation.
        if job_description and len(js_trim(job_description)) > 0:
            sections.append("\nJOB DESCRIPTION:")
            sections.append(js_trim(job_description))

        if reminder and len(js_trim(reminder)) > 0:
            sections.append(f"\nREMINDER (this is a retry):\n{js_trim(reminder)}")

        sections.append("\nGenerate the full plan now. Output ONLY JSON.")
        return "\n".join(sections)

    def _extract_metric_claims(self, claims: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        employment = claims.get("employment")
        for e in employment if employment is not None else []:
            candidates = [
                s for s in (e.get("keyResponsibilities"), e.get("description")) if isinstance(s, str) and len(s) > 0
            ]
            for text in candidates:
                if _METRIC_REGEX.search(text):
                    company = e.get("company")
                    out.append({"company": company if company is not None else None, "text": js_slice(text, 0, 240)})
        return out


# JS `\s` is Unicode-aware even without the `u` flag (NBSP, U+2000-200A, U+3000,
# BOM, ...), while `\d`, `\b` and `/i` stay ASCII — so `\s` is spelled out and the
# rest compiled with re.ASCII.
_JS_S = "[\\t\\n\\x0b\\x0c\\r \\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff]"
_METRIC_REGEX = re.compile(
    (
        r"(\d+(?:\.\d+)?\s*(?:%|percent|million|billion|m\b|k\b|x\b|fold|points?|bps))"
        r"|(\$\s*\d+(?:[,.]\d+)*\s*[kmb]?)"
        r"|(\d+\s*(?:users?|customers?|clients?|requests?|qps|rps|transactions?|trades?|engineers?|reports|hires?))"
    ).replace(r"\s", _JS_S),
    re.IGNORECASE | re.ASCII,
)


MIN_GENERAL_SUBSTANTIVE_STAGES = 4

# Standard topics used to top up a short general-track plan, in order. Each is
# about the candidate's own work, so it applies to any role.
_STANDARD_GENERAL_STAGES: tuple[dict[str, Any], ...] = (
    {
        "stageId": "projectFocus",
        "stageLabel": "Project Focus",
        "primaryQuestion": "Tell me about the piece of work from the last two years you're proudest of. What part of it was yours?",
        "targetClaim": "Own contribution to a recent piece of work",
        "evidenceObjective": "What they personally did on one recent piece of work, and the result",
        "minimumSufficientEvidence": "Names their own actions on one specific piece of work and one concrete result",
        "branch": "Could you give one specific example of a decision you made in it?",
    },
    {
        "stageId": "roleCredibility",
        "stageLabel": "Role Credibility",
        "primaryQuestion": "In your current role, which decisions are yours to make rather than your manager's?",
        "targetClaim": "Scope of their current role",
        "evidenceObjective": "The decisions and responsibilities that are really theirs",
        "minimumSufficientEvidence": "Names at least one decision they own and how they made it recently",
        "branch": "Could you walk me through the last time you made one of those decisions?",
    },
    {
        "stageId": "behavioralPlausibility",
        "stageLabel": "Something That Went Wrong",
        "primaryQuestion": "Tell me about something in your current role that didn't go to plan. What did you change afterwards?",
        "targetClaim": "Handling of a setback in their current role",
        "evidenceObjective": "A real setback, their part in it and what they changed",
        "minimumSufficientEvidence": "Describes one specific setback and one concrete change they made",
        "branch": "What would you do differently if it happened again?",
    },
)


def _ensure_min_general_stages(plan: Any, session_id: Optional[str]) -> Any:
    """Local addition (improved mode): a general-track plan with fewer than
    four real topics gets standard ones added before the candidate's
    questions. The planner is asked for four but does not always comply, and
    two topics are too little evidence for a verdict."""
    if not isinstance(plan, dict) or not isinstance(plan.get("stages"), list):
        return plan
    stages = plan["stages"]
    real = [
        s for s in stages
        if isinstance(s, dict) and s.get("stageType") == "substantive" and s.get("stageId") != "candidateAddendum"
    ]
    missing = MIN_GENERAL_SUBSTANTIVE_STAGES - len(real)
    if missing <= 0:
        return plan
    present = {s.get("stageId") for s in stages if isinstance(s, dict)}
    branch_shape_list = any(isinstance(s.get("branches"), list) for s in real)
    added = []
    for template in _STANDARD_GENERAL_STAGES:
        if missing <= 0:
            break
        if template["stageId"] in present:
            continue
        branch_q = template["branch"]
        stage = {k: v for k, v in template.items() if k != "branch"}
        stage.update({
            "stageType": "substantive",
            "depthBudget": 1,
            "branches": [{"key": "ifTooGeneric", "question": branch_q}] if branch_shape_list else {"ifTooGeneric": branch_q},
        })
        added.append(stage)
        missing -= 1
    if not added:
        return plan
    insert_at = next(
        (i for i, s in enumerate(stages) if isinstance(s, dict) and s.get("stageId") in ("candidateAddendum", "closing")),
        len(stages),
    )
    logger.info(
        "[brain/PlanGenerator] general plan topped up to the minimum number of topics %s",
        {"sessionId": session_id, "added": [s["stageId"] for s in added]},
    )
    return {**plan, "stages": [*stages[:insert_at], *added, *stages[insert_at:]]}


def _q(value: Any) -> Any:
    """JS `value ?? '?'`."""
    return "?" if value is None else value


def _js_stringify_pretty(value: Any) -> str:
    """`JSON.stringify(value, null, 2)`."""
    return js_json_stringify(value, 2)


def _js_truthy(value: Any) -> bool:
    """JS truthiness: `[]` / `{}` are truthy; `0`, `''`, NaN, null are falsy."""
    if value is None or value is False:
        return False
    if isinstance(value, (dict, list, tuple)):
        return True
    if isinstance(value, float) and value != value:
        return False
    return bool(value)


_JS_WS_SPLIT = re.compile(_JS_S + "+")


def _first_name(full_name: Optional[str]) -> Optional[str]:
    """First name only — the domain prompt greets with it ("Hey Priya — …")."""
    first = _JS_WS_SPLIT.split(js_trim(full_name if full_name is not None else ""))[0]
    return first or None


def _skim_coverage_ok(plan: dict[str, Any], claims: dict[str, Any]) -> bool:
    """pv2.0 BC-032 skim coverage gate.

    Returns True when the plan satisfies: if the candidate has >=3 employers
    AND any non-deep-probed employer carries a specific claim (metric,
    description, responsibilities), the plan contains >=1 employmentSkim stage.

    Returns True (gate satisfied) for:
      - candidates with <3 employers (skims not required)
      - candidates whose non-deep-probed employers are all claim-empty
      - plans that already contain >=1 employmentSkim stage
    """
    employers = claims.get("employment")
    employers = employers if employers is not None else []
    if len(employers) < 3:
        return True

    deep_stage_targets: set[str] = set()
    has_skim = False
    for stage in plan.get("stages") or []:
        stage_id = stage.get("stageId") or ""
        if stage_id.startswith("employmentSkim"):
            has_skim = True
            continue
        if stage_id.startswith("employment") and isinstance(stage.get("targetClaim"), str):
            deep_stage_targets.add(stage["targetClaim"].lower())
    if has_skim:
        return True

    def non_deep_with_claim(e: dict[str, Any]) -> bool:
        company = (e.get("company") or "").lower()
        if not company:
            return False
        if company in deep_stage_targets:
            return False
        description = e.get("description")
        responsibilities = e.get("keyResponsibilities")
        return (isinstance(description, str) and js_len(description) > 20) or (
            isinstance(responsibilities, str) and js_len(responsibilities) > 20
        )

    return len([e for e in employers if non_deep_with_claim(e)]) == 0
