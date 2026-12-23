# Porting conventions (TypeScript Vetting Engine Alan → Python)

Source of truth: `/Users/aman_mac/Documents/AA searchV3 4 june/vetting_engine` (read-only).
Ported revision: `develop` @ `5653beaea` (2026-11-25) — the first port matched `dd7c03e19`
(2026-10-29); `git -C ../vetting_engine diff dd7c03e19 5653beaea -- <path>` shows what the
second pass brought over (M5 v4 fraud stack / SC-6.0, idempotent `/start`, STT outage events,
claim upserts, screen snapshots).
Target: this project. Python package root: `backend/buddy` (run things from `backend/`;
venv at `.venv/` — use `.venv/bin/python`).

Goal: a **faithful 1:1 port** — every branch, rule, threshold, constant, regex, fallback,
log message intent and comment that explains *why*. Do not simplify logic, do not drop
features, do not "improve" behaviour. Only replace hosted infrastructure with local
equivalents (listed at the bottom).

## Already written (shared foundation — import, do not rewrite)

| Module | What |
|---|---|
| `buddy.config.get_properties()` | config (`.llm`, `.speech`, `.media_dir`, `.data_dir`, ...) |
| `alan.db` | `Base`, `db_session()` (commit-on-exit context manager), `SessionLocal`, `init_db()` |
| `buddy.container.Container` | `Container.get(Cls)` singleton DI (TypeDI replacement) |
| `buddy.errors` | `BadRequestError`, `UnauthorizedError`, `ForbiddenError`, `NotFoundError`, `ConflictError`, `PreconditionFailedError`, `UnprocessableEntityError`, `TooManyRequestsError`, `ServiceUnavailableError` |
| `buddy.queues` | `enqueue_job(queue, fn, *args, job_id=, attempts=, backoff_ms=, delay_ms=)` + queue name constants (BullMQ replacement, runs in-process threads) |
| `buddy.metrics` | `record_brain_call`, `record_brain_fallback`, `record_plan_generation_duration`, `record_plan_generation_failure`, `record_post_session_pipeline`, `record_interviewer_unavailable`, `record_turn`, `record_media_failure`, `record_session_event` — accept the TS args as kwargs (`record_turn(outcome="ok", durationMs=12)`) or a dict; never throw |
| `buddy.services.buddy.brain.brain_llm_client` | `BrainLlmClient.call(BrainCallArgs) -> BrainCallResult` (dataclasses with the TS camelCase field names: `model, system, user, maxTokens, sessionId, callType, temperature, reasoningEffort, promptId, expectJson`; result: `text, usage, latencyMs, model, isFallback, fallbackOf`), `BrainCircuitOpenError`, `TokenUsage` |
| `buddy.services.buddy.brain.brain_errors` | `BrainUnavailableError`, `PlanUnavailableError`, `PlanGenerationError`, `BrainAttemptFailure`, `is_interviewer_unavailable_error` |
| `buddy.services.buddy.brain.brain_fallback_policy` | `infer_provider`, `resolve_fallback_model`, `BRAIN_FALLBACK_MODEL_PAIRS` |
| `buddy.services.buddy.brain.prompt_store` | `PromptStore` with `get_system_prompt_with_model(key, track_challenge_id) -> SystemPromptConfig(content, modelName, promptId, version)`, `try_get_system_prompt_with_model`, `has_active_system_prompts`, `get_challenge_buddy_configuration` (returns dict or None), `get_stage_signals`, `get_role_overlays`, `get_one`, `invalidate`, static `defaults()` |
| `buddy.services.buddy.brain.prompts.version` | `PROMPT_VERSION`, `SCORER_PROMPT_VERSION` |
| `buddy.services.buddy.llm_service` | `LlmService.realtime_completion / batch_completion` (returns obj with `.data .latencyMs .tokens`) |
| `buddy.services.buddy.llm_call_log_service` | `LlmCallLogService` |
| `buddy.models.buddy` / `buddy.models.platform` | SQLAlchemy entities (same class names as TS) — being written now |
| `buddy.repositories.buddy` | ported custom repositories (methods take a `Session` first arg) — being written now |
| `buddy.services.buddy.types.enums` | all enums from `types/enums.ts` (str Enums, same member names) — being written now; do NOT overwrite |

## Naming rules (these make cross-module imports line up — follow exactly)

1. **Module path**: use the table at the bottom. (snake_case of the TS file name, same folders;
   `index.ts` of a use-case folder → that package's `__init__.py`; `server/services/alan/index.ts`
   is NOT ported.) Create missing `__init__.py` files (empty) for every package you create.
2. **Classes / types / enums / constants** keep their TS names exactly (`BrainOrchestrator`,
   `ClaimAssessment`, `EVAL_CONFIG`, `BUDDY_CURRENT_INTERVIEW_TYPE`).
3. **Functions and methods** → snake_case of the TS name (`parseOrRepairPlanJson` →
   `parse_or_repair_plan_json`, `startInterview` → `start_interview`, `getSystemPromptWithModel`
   → `get_system_prompt_with_model`). Exported `const fooBar = (...) =>` arrow functions are
   functions → `foo_bar`. Exported non-function consts keep their TS name.
4. Parameters: snake_case, same order as TS. TS options-object params stay a single dict/kwargs
   param keeping the TS keys.
5. **All JSON-shaped data is plain `dict`/`list` using the TS keys verbatim** (camelCase stays
   camelCase): LLM outputs, plans, claims, evaluations, scores, API payloads, JSON DB columns,
   TS interface/type values passed between functions, and return values of service methods
   that return TS object literals. `obj.foo` → `obj["foo"]`, `obj?.foo` → `obj.get("foo")`
   (guard None). Declare TS interfaces as `TypedDict(total=False)` for documentation only.
6. **zod schemas** → pydantic v2 models named after the inferred TS type (e.g. `ClaimAssessment`),
   plus an alias `ClaimAssessmentSchema = ClaimAssessment`. Field names = wire names. Keep
   defaults/optionality/coercions/`.catch`/`.transform`/refinements (use validators). Provide
   module-level helpers where TS did `Schema.parse(x)` / `safeParse(x)`:
   `Model.model_validate(x).model_dump(mode="json", exclude_none=False)` returns the dict.
   Use `model_config = ConfigDict(extra="allow" or "ignore")` matching zod's `.passthrough()`/
   default strip. Callers keep working with dicts.
7. **ORM entities** are objects; attribute names = the **DB column names** (snake_case, as in the
   TS `@Column({ name: ... })`), e.g. `session.track_challenge_id`, `session.status`. Enum
   columns hold the string value (`SessionStatus.IN_PROGRESS.value`); compare with `.value`.
   tinyint flags stay ints 0/1. Use `db_session()` for each unit of work like TypeORM's
   auto-commit repository calls; `@Transactional` → one `db_session()` around the block.
8. `async/await` → plain synchronous code. `Promise.all` → sequential calls (or a
   `ThreadPoolExecutor` when the TS relied on parallel LLM calls for latency).
   `void promise.catch()` fire-and-forget → `threading.Thread(target=..., daemon=True).start()`
   or `enqueue_job`. `setTimeout` → `threading.Timer`.
9. `Container.get(X)` → `from buddy.container import Container; Container.get(X)`. Import
   other Buddy service classes lazily inside methods when there is a risk of circular imports.
10. Logger: `logger = logging.getLogger("buddy.<module_name>")`; keep the `[Tag]` message prefixes.
11. Errors from `server/domain/errors` → `buddy.errors`. Custom Error subclasses in Buddy files
    stay in their module as `Exception` subclasses with the same name.
12. Dates: `datetime.utcnow()` (naive UTC, like the DB). `Date.now()` ms → `int(time.time()*1000)`.
13. Keep the TS comments that explain *why* (trim ticket chatter if very long). Each module starts
    with a docstring naming its TS source file.

## Local replacements for hosted infrastructure

| Hosted | Local |
|---|---|
| Anthropic / OpenAI brain models | `BrainLlmClient` → OpenAI-compatible local server (Ollama). Prompt rows with no model fall back to `BUDDY_LLM_MODEL` / `BUDDY_LLM_FAST_MODEL`. |
| BullMQ queues + worker process | `buddy.queues.enqueue_job` |
| Redis cache (`CacheManager`) | in-process dict with TTL (write a tiny helper locally in your module if needed) |
| GrowthBook flags | defaults from code (treat every flag as its code default); keep the flag names in comments |
| Mixpanel | log only (`BuddyMixpanelService` keeps API, logs events at debug) |
| Dyte meetings / recording | local: browser MediaRecorder uploads to `properties.media_dir / <sessionId>/...`; keep method names, return local ids/urls (`/api/buddy/media/<path>`) |
| Cartesia STT realtime token | `RealtimeTokenService` returns a local STT config (`{"provider": "browser"|"whisper", ...}`) |
| Cartesia / OpenAI TTS | `TextToSpeechService` → provider "browser" (client speaks text; endpoint returns 204/no audio) or "say" (macOS `say` → wav file) |
| Whisper transcription | `faster-whisper` if `BUDDY_STT_PROVIDER=whisper` and installed, else use the client transcript |
| GCS signed URLs | local file URLs under `/api/buddy/media/...` |
| Prometheus | `buddy.metrics` |
| `DeveloperChallengeSubmissionsService.getBuddySessionMedia` (signed GCS URLs) | `buddy.services.buddy.buddy_session_media.get_buddy_session_media` (local files under `properties.media_dir`) |
| Face models in GCS (`buddy/models/face/`) | local directory `<data_dir>/models/face/` (`BUDDY_FACE_MODELS_DIR`), same file names and sha256 pins |
| GPT vision for the Tier 4 checks | `BUDDY_LLM_VISION_MODEL` (any vision-capable model the local server hosts); unset → the three vision prompt rows stay inactive |
| Reality Defender (voice) | unchanged — needs `BUDDY_REALITY_DEFENDER_API_KEY`; without it the check reports NOT_CHECKED |
| `developer_detail` profile-country lookup (`DeveloperDetailRepository.getProfileCountryByUserId`) | `buddy.repositories.developer_detail_repository.get_profile_country_by_user_id` |
| JWT auth (`req.decodedJwt.userId`, admin) | handled by the API layer; services just receive `user_id` |

## Module map (TS → Python)

| TS source | Python file | import path |
|---|---|---|
| server/services/alan/AbandonStaleSessionsService.ts | backend/buddy/services/buddy/abandon_stale_sessions_service.py | buddy.services.buddy.abandon_stale_sessions_service |
| server/services/alan/AlanMixpanelService.ts | backend/buddy/services/buddy/buddy_mixpanel_service.py | buddy.services.buddy.buddy_mixpanel_service |
| server/services/alan/AnswerContinuation.ts | backend/buddy/services/buddy/answer_continuation.py | buddy.services.buddy.answer_continuation |
| server/services/alan/AuditLogService.ts | backend/buddy/services/buddy/audit_log_service.py | buddy.services.buddy.audit_log_service |
| server/services/alan/BrainScoringPipeline.ts | backend/buddy/services/buddy/brain_scoring_pipeline.py | buddy.services.buddy.brain_scoring_pipeline |
| server/services/alan/ChronologyEngineService.ts | backend/buddy/services/buddy/chronology_engine_service.py | buddy.services.buddy.chronology_engine_service |
| server/services/alan/ClaimExtractionService.ts | backend/buddy/services/buddy/claim_extraction_service.py | buddy.services.buddy.claim_extraction_service |
| server/services/alan/ClassificationService.ts | backend/buddy/services/buddy/classification_service.py | buddy.services.buddy.classification_service |
| server/services/alan/ContradictionService.ts | backend/buddy/services/buddy/contradiction_service.py | buddy.services.buddy.contradiction_service |
| server/services/alan/DomainScoringPipeline.ts | backend/buddy/services/buddy/domain_scoring_pipeline.py | buddy.services.buddy.domain_scoring_pipeline |
| server/services/alan/DomainTrackResolver.ts | backend/buddy/services/buddy/domain_track_resolver.py | buddy.services.buddy.domain_track_resolver |
| server/services/alan/DyteService.ts | backend/buddy/services/buddy/dyte_service.py | buddy.services.buddy.dyte_service |
| server/services/alan/EvidenceExtractionService.ts | backend/buddy/services/buddy/evidence_extraction_service.py | buddy.services.buddy.evidence_extraction_service |
| server/services/alan/FaceSnapshotService.ts | backend/buddy/services/buddy/face_snapshot_service.py | buddy.services.buddy.face_snapshot_service |
| server/services/alan/FraudStackPipeline.ts | backend/buddy/services/buddy/fraud_stack_pipeline.py | buddy.services.buddy.fraud_stack_pipeline |
| server/services/alan/InterviewSummaryService.ts | backend/buddy/services/buddy/interview_summary_service.py | buddy.services.buddy.interview_summary_service |
| server/services/alan/LivenessService.ts | backend/buddy/services/buddy/liveness_service.py | buddy.services.buddy.liveness_service |
| server/services/alan/LlmCallLogService.ts | backend/buddy/services/buddy/llm_call_log_service.py | buddy.services.buddy.llm_call_log_service |
| server/services/alan/LlmService.ts | backend/buddy/services/buddy/llm_service.py | buddy.services.buddy.llm_service |
| server/services/alan/MediaService.ts | backend/buddy/services/buddy/media_service.py | buddy.services.buddy.media_service |
| server/services/alan/NetworkTelemetryService.ts | backend/buddy/services/buddy/network_telemetry_service.py | buddy.services.buddy.network_telemetry_service |
| server/services/alan/OrchestratorService.ts | backend/buddy/services/buddy/orchestrator_service.py | buddy.services.buddy.orchestrator_service |
| server/services/alan/PostSessionPipelineService.ts | backend/buddy/services/buddy/post_session_pipeline_service.py | buddy.services.buddy.post_session_pipeline_service |
| server/services/alan/PromptSelectorService.ts | backend/buddy/services/buddy/prompt_selector_service.py | buddy.services.buddy.prompt_selector_service |
| server/services/alan/RealtimeTokenService.ts | backend/buddy/services/buddy/realtime_token_service.py | buddy.services.buddy.realtime_token_service |
| server/services/alan/ReportAssemblerService.ts | backend/buddy/services/buddy/report_assembler_service.py | buddy.services.buddy.report_assembler_service |
| server/services/alan/ReviewerService.ts | backend/buddy/services/buddy/reviewer_service.py | buddy.services.buddy.reviewer_service |
| server/services/alan/RoutingEngineService.ts | backend/buddy/services/buddy/routing_engine_service.py | buddy.services.buddy.routing_engine_service |
| server/services/alan/ScoringService.ts | backend/buddy/services/buddy/scoring_service.py | buddy.services.buddy.scoring_service |
| server/services/alan/SessionService.ts | backend/buddy/services/buddy/session_service.py | buddy.services.buddy.session_service |
| server/services/alan/StartInterviewMode.ts | backend/buddy/services/buddy/start_interview_mode.py | buddy.services.buddy.start_interview_mode |
| server/services/alan/SttOutage.ts | backend/buddy/services/buddy/stt_outage.py | buddy.services.buddy.stt_outage |
| server/services/alan/sttTokenRetry.ts | backend/buddy/services/buddy/stt_token_retry.py | buddy.services.buddy.stt_token_retry |
| server/services/alan/constants.ts | backend/buddy/services/buddy/constants.py | buddy.services.buddy.constants |
| server/services/alan/turnDetection.ts | backend/buddy/services/buddy/turn_detection.py | buddy.services.buddy.turn_detection |
| server/services/alan/brain/BrainErrors.ts | backend/buddy/services/buddy/brain/brain_errors.py | buddy.services.buddy.brain.brain_errors |
| server/services/alan/brain/BrainFallbackPolicy.ts | backend/buddy/services/buddy/brain/brain_fallback_policy.py | buddy.services.buddy.brain.brain_fallback_policy |
| server/services/alan/brain/BrainLlmClient.ts | backend/buddy/services/buddy/brain/brain_llm_client.py | buddy.services.buddy.brain.brain_llm_client |
| server/services/alan/brain/BrainLlmContent.ts | backend/buddy/services/buddy/brain/brain_llm_content.py | buddy.services.buddy.brain.brain_llm_content |
| server/services/alan/brain/BrainOrchestrator.ts | backend/buddy/services/buddy/brain/brain_orchestrator.py | buddy.services.buddy.brain.brain_orchestrator |
| server/services/alan/brain/BuildInfo.ts | backend/buddy/services/buddy/brain/build_info.py | buddy.services.buddy.brain.build_info |
| server/services/alan/brain/ClaimNormalizer.ts | backend/buddy/services/buddy/brain/claim_normalizer.py | buddy.services.buddy.brain.claim_normalizer |
| server/services/alan/brain/CounterRules.ts | backend/buddy/services/buddy/brain/counter_rules.py | buddy.services.buddy.brain.counter_rules |
| server/services/alan/brain/CxScorer.ts | backend/buddy/services/buddy/brain/cx_scorer.py | buddy.services.buddy.brain.cx_scorer |
| server/services/alan/brain/DomainAckPlanner.ts | backend/buddy/services/buddy/brain/domain_ack_planner.py | buddy.services.buddy.brain.domain_ack_planner |
| server/services/alan/brain/DomainCandidateContext.ts | backend/buddy/services/buddy/brain/domain_candidate_context.py | buddy.services.buddy.brain.domain_candidate_context |
| server/services/alan/brain/DomainEvaluatorPayload.ts | backend/buddy/services/buddy/brain/domain_evaluator_payload.py | buddy.services.buddy.brain.domain_evaluator_payload |
| server/services/alan/brain/DomainInterview.ts | backend/buddy/services/buddy/brain/domain_interview.py | buddy.services.buddy.brain.domain_interview |
| server/services/alan/brain/DomainScorer.ts | backend/buddy/services/buddy/brain/domain_scorer.py | buddy.services.buddy.brain.domain_scorer |
| server/services/alan/brain/DomainToolRuleout.ts | backend/buddy/services/buddy/brain/domain_tool_ruleout.py | buddy.services.buddy.brain.domain_tool_ruleout |
| server/services/alan/brain/DynamicFollowup.ts | backend/buddy/services/buddy/brain/dynamic_followup.py | buddy.services.buddy.brain.dynamic_followup |
| server/services/alan/brain/EvalConfig.ts | backend/buddy/services/buddy/brain/eval_config.py | buddy.services.buddy.brain.eval_config |
| server/services/alan/brain/JsonRepair.ts | backend/buddy/services/buddy/brain/json_repair.py | buddy.services.buddy.brain.json_repair |
| server/services/alan/brain/LocationV2Extractor.ts | backend/buddy/services/buddy/brain/location_v2_extractor.py | buddy.services.buddy.brain.location_v2_extractor |
| server/services/alan/brain/M1DomainNormalizer.ts | backend/buddy/services/buddy/brain/m1_domain_normalizer.py | buddy.services.buddy.brain.m1_domain_normalizer |
| server/services/alan/brain/M1V10Normalizer.ts | backend/buddy/services/buddy/brain/m1_v10_normalizer.py | buddy.services.buddy.brain.m1_v10_normalizer |
| server/services/alan/brain/M4V13AckPlanner.ts | backend/buddy/services/buddy/brain/m4_v13_ack_planner.py | buddy.services.buddy.brain.m4_v13_ack_planner |
| server/services/alan/brain/M5ClaimScorer.ts | backend/buddy/services/buddy/brain/m5_claim_scorer.py | buddy.services.buddy.brain.m5_claim_scorer |
| server/services/alan/brain/M5LightweightScorer.ts | backend/buddy/services/buddy/brain/m5_lightweight_scorer.py | buddy.services.buddy.brain.m5_lightweight_scorer |
| server/services/alan/brain/M5ScorecardWriter.ts | backend/buddy/services/buddy/brain/m5_scorecard_writer.py | buddy.services.buddy.brain.m5_scorecard_writer |
| server/services/alan/brain/OrchestratorFeatures.ts | backend/buddy/services/buddy/brain/orchestrator_features.py | buddy.services.buddy.brain.orchestrator_features |
| server/services/alan/brain/PlanGenerator.ts | backend/buddy/services/buddy/brain/plan_generator.py | buddy.services.buddy.brain.plan_generator |
| server/services/alan/brain/PromptStore.ts | backend/buddy/services/buddy/brain/prompt_store.py | buddy.services.buddy.brain.prompt_store |
| server/services/alan/brain/ResponseEvaluator.ts | backend/buddy/services/buddy/brain/response_evaluator.py | buddy.services.buddy.brain.response_evaluator |
| server/services/alan/brain/RoleResolver.ts | backend/buddy/services/buddy/brain/role_resolver.py | buddy.services.buddy.brain.role_resolver |
| server/services/alan/brain/Scorer.ts | backend/buddy/services/buddy/brain/scorer.py | buddy.services.buddy.brain.scorer |
| server/services/alan/brain/ToneGate.ts | backend/buddy/services/buddy/brain/tone_gate.py | buddy.services.buddy.brain.tone_gate |
| server/services/alan/brain/TuringResumeNormalizer.ts | backend/buddy/services/buddy/brain/turing_resume_normalizer.py | buddy.services.buddy.brain.turing_resume_normalizer |
| server/services/alan/brain/prompts/version.ts | backend/buddy/services/buddy/brain/prompts/version.py | buddy.services.buddy.brain.prompts.version |
| server/services/alan/brain/prompts/seed/dynamicFollowup.prompt.ts | backend/buddy/services/buddy/brain/prompts/seed/dynamic_followup_prompt.py | buddy.services.buddy.brain.prompts.seed.dynamic_followup_prompt |
| server/services/alan/brain/prompts/seed/m4Evaluator.prompt.ts | backend/buddy/services/buddy/brain/prompts/seed/m4_evaluator_prompt.py | buddy.services.buddy.brain.prompts.seed.m4_evaluator_prompt |
| server/services/alan/brain/prompts/seed/m4EvaluatorV13.prompt.ts | backend/buddy/services/buddy/brain/prompts/seed/m4_evaluator_v13_prompt.py | buddy.services.buddy.brain.prompts.seed.m4_evaluator_v13_prompt |
| server/services/alan/brain/scoring/FraudStackRules.ts | backend/buddy/services/buddy/brain/scoring/fraud_stack_rules.py | buddy.services.buddy.brain.scoring.fraud_stack_rules |
| server/services/alan/brain/scoring/IdentityConsistencyScorer.ts | backend/buddy/services/buddy/brain/scoring/identity_consistency_scorer.py | buddy.services.buddy.brain.scoring.identity_consistency_scorer |
| server/services/alan/brain/scoring/LivenessScorer.ts | backend/buddy/services/buddy/brain/scoring/liveness_scorer.py | buddy.services.buddy.brain.scoring.liveness_scorer |
| server/services/alan/brain/scoring/LocationSignals.ts | backend/buddy/services/buddy/brain/scoring/location_signals.py | buddy.services.buddy.brain.scoring.location_signals |
| server/services/alan/brain/scoring/LocationV2.ts | backend/buddy/services/buddy/brain/scoring/location_v2.py | buddy.services.buddy.brain.scoring.location_v2 |
| server/services/alan/brain/scoring/M5Aggregator.ts | backend/buddy/services/buddy/brain/scoring/m5_aggregator.py | buddy.services.buddy.brain.scoring.m5_aggregator |
| server/services/alan/brain/scoring/M5TieredRules.ts | backend/buddy/services/buddy/brain/scoring/m5_tiered_rules.py | buddy.services.buddy.brain.scoring.m5_tiered_rules |
| server/services/alan/brain/scoring/ScorecardPostProcess.ts | backend/buddy/services/buddy/brain/scoring/scorecard_post_process.py | buddy.services.buddy.brain.scoring.scorecard_post_process |
| server/services/alan/brain/scoring/TranscriptPairs.ts | backend/buddy/services/buddy/brain/scoring/transcript_pairs.py | buddy.services.buddy.brain.scoring.transcript_pairs |
| server/services/alan/brain/tier4/AudioPipeline.ts | backend/buddy/services/buddy/brain/tier4/audio_pipeline.py | buddy.services.buddy.brain.tier4.audio_pipeline |
| server/services/alan/brain/tier4/CurtainPipeline.ts | backend/buddy/services/buddy/brain/tier4/curtain_pipeline.py | buddy.services.buddy.brain.tier4.curtain_pipeline |
| server/services/alan/brain/tier4/IdentityPipeline.ts | backend/buddy/services/buddy/brain/tier4/identity_pipeline.py | buddy.services.buddy.brain.tier4.identity_pipeline |
| server/services/alan/brain/tier4/MediaSource.ts | backend/buddy/services/buddy/brain/tier4/media_source.py | buddy.services.buddy.brain.tier4.media_source |
| server/services/alan/brain/tier4/RealityDefenderClient.ts | backend/buddy/services/buddy/brain/tier4/reality_defender_client.py | buddy.services.buddy.brain.tier4.reality_defender_client |
| server/services/alan/brain/tier4/Tier4Compact.ts | backend/buddy/services/buddy/brain/tier4/tier4_compact.py | buddy.services.buddy.brain.tier4.tier4_compact |
| server/services/alan/brain/tier4/Tier4Context.ts | backend/buddy/services/buddy/brain/tier4/tier4_context.py | buddy.services.buddy.brain.tier4.tier4_context |
| server/services/alan/brain/tier4/Tier4Log.ts | backend/buddy/services/buddy/brain/tier4/tier4_log.py | buddy.services.buddy.brain.tier4.tier4_log |
| server/services/alan/brain/tier4/Tier4Runner.ts | backend/buddy/services/buddy/brain/tier4/tier4_runner.py | buddy.services.buddy.brain.tier4.tier4_runner |
| server/services/alan/brain/tier4/VideoPipeline.ts | backend/buddy/services/buddy/brain/tier4/video_pipeline.py | buddy.services.buddy.brain.tier4.video_pipeline |
| server/services/alan/brain/tier4/VisionVerdict.ts | backend/buddy/services/buddy/brain/tier4/vision_verdict.py | buddy.services.buddy.brain.tier4.vision_verdict |
| server/services/alan/brain/tier4/face/FaceVerifier.ts | backend/buddy/services/buddy/brain/tier4/face/face_verifier.py | buddy.services.buddy.brain.tier4.face.face_verifier |
| server/services/alan/brain/tier4/face/FaceVerifyConfig.ts | backend/buddy/services/buddy/brain/tier4/face/face_verify_config.py | buddy.services.buddy.brain.tier4.face.face_verify_config |
| server/services/alan/brain/tier4/face/OnnxFaceVerifier.ts | backend/buddy/services/buddy/brain/tier4/face/onnx_face_verifier.py | buddy.services.buddy.brain.tier4.face.onnx_face_verifier |
| server/services/alan/brain/tier4/face/embedding.ts | backend/buddy/services/buddy/brain/tier4/face/embedding.py | buddy.services.buddy.brain.tier4.face.embedding |
| server/services/alan/brain/tier4/face/geometry.ts | backend/buddy/services/buddy/brain/tier4/face/geometry.py | buddy.services.buddy.brain.tier4.face.geometry |
| server/services/alan/brain/tier4/face/scrfd.ts | backend/buddy/services/buddy/brain/tier4/face/scrfd.py | buddy.services.buddy.brain.tier4.face.scrfd |
| server/services/alan/brain/types/claimScore.ts | backend/buddy/services/buddy/brain/types/claim_score.py | buddy.services.buddy.brain.types.claim_score |
| server/services/alan/brain/types/claims.ts | backend/buddy/services/buddy/brain/types/claims.py | buddy.services.buddy.brain.types.claims |
| server/services/alan/brain/types/domainScore.ts | backend/buddy/services/buddy/brain/types/domain_score.py | buddy.services.buddy.brain.types.domain_score |
| server/services/alan/brain/types/evaluation.ts | backend/buddy/services/buddy/brain/types/evaluation.py | buddy.services.buddy.brain.types.evaluation |
| server/services/alan/brain/types/fraudStack.ts | backend/buddy/services/buddy/brain/types/fraud_stack.py | buddy.services.buddy.brain.types.fraud_stack |
| server/services/alan/brain/types/integrity.ts | backend/buddy/services/buddy/brain/types/integrity.py | buddy.services.buddy.brain.types.integrity |
| server/services/alan/brain/types/plan.ts | backend/buddy/services/buddy/brain/types/plan.py | buddy.services.buddy.brain.types.plan |
| server/services/alan/brain/types/score.ts | backend/buddy/services/buddy/brain/types/score.py | buddy.services.buddy.brain.types.score |
| server/services/alan/tts/TextToSpeechService.ts | backend/buddy/services/buddy/tts/text_to_speech_service.py | buddy.services.buddy.tts.text_to_speech_service |
| server/services/alan/tts/streamUtils.ts | backend/buddy/services/buddy/tts/stream_utils.py | buddy.services.buddy.tts.stream_utils |
| server/services/alan/tts/types.ts | backend/buddy/services/buddy/tts/types.py | buddy.services.buddy.tts.types |
| server/services/alan/tts/impl/CartesiaTextToSpeechService.ts | backend/buddy/services/buddy/tts/impl/cartesia_text_to_speech_service.py | buddy.services.buddy.tts.impl.cartesia_text_to_speech_service |
| server/services/alan/tts/impl/OpenAiTextToSpeechService.ts | backend/buddy/services/buddy/tts/impl/open_ai_text_to_speech_service.py | buddy.services.buddy.tts.impl.open_ai_text_to_speech_service |
| server/services/alan/types/claim-normalized.ts | backend/buddy/services/buddy/types/claim_normalized.py | buddy.services.buddy.types.claim_normalized |
| server/services/alan/types/dtos.ts | backend/buddy/services/buddy/types/dtos.py | buddy.services.buddy.types.dtos |
| server/services/alan/types/enums.ts | backend/buddy/services/buddy/types/enums.py | buddy.services.buddy.types.enums |
| server/services/alan/types/prompt-plan.ts | backend/buddy/services/buddy/types/prompt_plan.py | buddy.services.buddy.types.prompt_plan |
| server/services/alan_interview/assertAlanInterviewTrack.ts | backend/buddy/services/buddy_interview/assert_buddy_interview_track.py | buddy.services.buddy_interview.assert_buddy_interview_track |
| server/services/alan_interview/constants.ts | backend/buddy/services/buddy_interview/constants.py | buddy.services.buddy_interview.constants |
| server/services/alan_interview/FetchAllActiveAlanInterviewChallengesForAdminUserUsecase/dto.ts | backend/buddy/services/buddy_interview/fetch_all_active_buddy_interview_challenges_for_admin_user_usecase/dto.py | buddy.services.buddy_interview.fetch_all_active_buddy_interview_challenges_for_admin_user_usecase.dto |
| server/services/alan_interview/FetchAllActiveAlanInterviewChallengesForAdminUserUsecase/index.ts | backend/buddy/services/buddy_interview/fetch_all_active_buddy_interview_challenges_for_admin_user_usecase/__init__.py | buddy.services.buddy_interview.fetch_all_active_buddy_interview_challenges_for_admin_user_usecase |
| server/services/alan_interview/FetchUserAlanInterviewStatusUseCase/dto.ts | backend/buddy/services/buddy_interview/fetch_user_buddy_interview_status_use_case/dto.py | buddy.services.buddy_interview.fetch_user_buddy_interview_status_use_case.dto |
| server/services/alan_interview/FetchUserAlanInterviewStatusUseCase/index.ts | backend/buddy/services/buddy_interview/fetch_user_buddy_interview_status_use_case/__init__.py | buddy.services.buddy_interview.fetch_user_buddy_interview_status_use_case |
| server/services/alan_interview/GetTestStatusUseCase/index.ts | backend/buddy/services/buddy_interview/get_test_status_use_case/__init__.py | buddy.services.buddy_interview.get_test_status_use_case |
| server/services/alan_interview/LoadProblemUsecase/dto.ts | backend/buddy/services/buddy_interview/load_problem_usecase/dto.py | buddy.services.buddy_interview.load_problem_usecase.dto |
| server/services/alan_interview/LoadProblemUsecase/index.ts | backend/buddy/services/buddy_interview/load_problem_usecase/__init__.py | buddy.services.buddy_interview.load_problem_usecase |
| server/services/alan_interview/SubmitProblemUseCase/dto.ts | backend/buddy/services/buddy_interview/submit_problem_use_case/dto.py | buddy.services.buddy_interview.submit_problem_use_case.dto |
| server/services/alan_interview/SubmitProblemUseCase/index.ts | backend/buddy/services/buddy_interview/submit_problem_use_case/__init__.py | buddy.services.buddy_interview.submit_problem_use_case |
| server/services/admin/AlanMonitoringService/index.ts | backend/buddy/services/admin/buddy_monitoring_service/__init__.py | buddy.services.admin.buddy_monitoring_service |
| server/services/admin/AlanMonitoringService/rates.ts | backend/buddy/services/admin/buddy_monitoring_service/rates.py | buddy.services.admin.buddy_monitoring_service.rates |
| server/services/admin/AlanMonitoringService/sql-fragments.ts | backend/buddy/services/admin/buddy_monitoring_service/sql_fragments.py | buddy.services.admin.buddy_monitoring_service.sql_fragments |
| server/services/admin/AlanAiPromptService/index.ts | backend/buddy/services/admin/buddy_ai_prompt_service/__init__.py | buddy.services.admin.buddy_ai_prompt_service |

## API layer contract (shared by backend API porter and frontend porter)

* FastAPI app in `backend/buddy/main.py`; routers in `backend/buddy/api/`. Every TS route keeps its
  **exact URL and method** (`/api/buddy/sessions/{sessionId}/utterance`, `/api/admin/buddy_prompts/...`,
  `/api/buddy_interview/{trackChallengeId}/load_problem`, ...). Request/response JSON keys are the same as
  the TS `server/resources/api/**` DTOs (camelCase).
* Envelope (NewResponseBuilder): success → `{"success": true, "data": <payload>}` (status 200, or the
  status the TS route sets, e.g. 202 for complete). Errors → `{"success": false, "error": {"code", "message"}}`
  with the `buddy.errors` status.
* Auth: `Authorization: Bearer <jwt>` (also `?secret_token=` and `secret_token` header). JWT payload
  `{uid, role_id, admin}` signed HS256 with `JWT_SECRET`. When `BUDDY_AUTH_DISABLED=true` (default locally)
  a request without a token acts as `{userId: 1, admin: true}`; a request with a token uses it.
* Media files are served from `GET /api/buddy/media/{path:path}` (files under `properties.media_dir`).
* The built SPA (`frontend/dist`) is served at `/` with SPA fallback; Vite dev server proxies `/api` → `:8000`.

### Local-only endpoints (replace what the hosted platform/admin provided)

| Method + URL | Body / result |
|---|---|
| `POST /api/local/login` | `{userId?: int, email?: str, admin?: bool}` → `{token, userId, admin}` (creates the user if email is new) |
| `GET /api/local/candidates` | list of candidates |
| `POST /api/local/candidates` | `{email, fullName, resumeText?, linkedinUrl?, githubUrl?, summary?, yearsOfExperience?, country?, parsedResumeData?}` → candidate |
| `PUT /api/local/candidates/{userId}` | same fields, partial |
| `POST /api/local/candidates/{userId}/resume` | multipart `file` (pdf/txt/md) → extracts text into the resume fields → candidate |
| `GET /api/local/challenges` | list `{challengeId, challengeName, challengeDuration, alanConfiguration, jobTitle, jobDescription, jobId}` |
| `POST /api/local/challenges` / `PUT /api/local/challenges/{challengeId}` | create/update; also creates/updates the `Ms2Job`(+details) row holding title/description when given |
| `POST /api/local/assignments` | `{userId, challengeId}` → creates `Dv2TrackChallenge` + `Dv2ChallengeSubmit` → `{trackChallengeId, submitId, challengeId, userId, jobId}` |
| `GET /api/local/assignments?userId=` | list of the above |
| `GET /api/local/health` | `{llm: {baseUrl, reachable, models: [..], defaultModel, fastModel}, stt: {provider, whisperAvailable}, tts: {provider}, prompts: {activeKeys: [...], missingKeys: [...]}}` |
| `GET /api/local/jobs` | in-process queue history (`buddy.queues.job_history()`) |
| `GET /api/buddy/_metrics` | `buddy.metrics.snapshot()` |

## Fidelity checklist (verification pass)

Parity tests live in `backend/tests/parity/` and call the ORIGINAL TypeScript through
`tests/parity/ts_bridge.py` (`ts_call_batch(module, fn, [[args...], ...])`, `ts_call`, `normalize`,
`@requires_ts`). Module = repo-relative path without `.ts`, e.g.
`server/services/alan/brain/scoring/M5Aggregator`. `fn` may be `"Class.staticMethod"` or
`"new:Class.method"`. Infra imports (typeorm, logger, repositories, metrics, axios, ...) are stubbed
by permissive proxies, so pure logic runs; anything touching the DB/LLM does not. Compare with
`normalize(python_result) == ts_result`. Use a fixed-seed random generator plus hand-picked edge
cases; aim for hundreds of cases per pure function.

JS → Python traps to check on every line:
- Truthiness: `[]`, `{}` are TRUTHY in JS, falsy in Python; `0`, `''`, `NaN`, `null`, `undefined` falsy in both. `if (arr)` ≠ `if arr`.
- `a ?? b` (only null/undefined) vs `a || b` (any falsy) — must not be swapped.
- `x == null` matches null AND undefined; `===` comparisons between number and string are false in JS.
- `Math.round` rounds .5 toward +∞ (`Math.round(-2.5) = -2`); `toFixed` rounding; `String(1.0) = "1"`; `parseInt("12abc") = 12`; `Number("") = 0`; `Number(null)=0`; NaN comparisons.
- Integer division: JS has none; `/` is float. `%` sign follows the dividend in JS (Python follows divisor).
- `arr.sort()` with no comparator sorts as STRINGS; comparator sorts are stable in both.
- `str.slice/substring/length` count UTF-16 units; `split(sep, limit)` differs from Python `split(sep, maxsplit)`.
- `str.replace('x', y)` replaces the FIRST occurrence only (unless regex with /g); Python `str.replace` replaces all.
- Regex: JS `\b \w \d \s` without the `u` flag are ASCII (use `re.ASCII` for \b\w\d; JS `\s` includes some unicode spaces); `/g` + `.test()` keeps `lastIndex` state; `^`/`$` without `m`; JS `.` doesn't match `\n`; named groups syntax; `str.match(/g)` returns all matches.
- `JSON.stringify`: no spaces by default (`separators=(",", ":")`), key insertion order, drops `undefined` values and functions, `NaN`→`null`, non-ASCII not escaped (`ensure_ascii=False`), `2.0` → `2`. Prompt/user-message payloads must be BYTE-IDENTICAL.
- `Object.keys` order: integer-like keys first ascending, then insertion order.
- Dates: `new Date(str)` parsing, `toISOString()` always `.sssZ`, months 0-based, `getTime()` ms.
- Spread/merge order `{...a, ...b}`; `Array.prototype.includes` uses SameValueZero; `indexOf` returns -1.
- `for...in` over arrays yields string indices; optional chaining on calls `a?.b()`.
- Default params apply only for `undefined`, not `null`.
