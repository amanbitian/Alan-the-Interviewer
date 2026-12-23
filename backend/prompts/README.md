# Buddy brain prompts: local defaults

In production every LLM step's **system prompt** is a row in `alan_brain_prompts`, loaded by
`PromptStore` (`server/services/alan/brain/PromptStore.ts`). None of that text is in the
TypeScript repo. The files in `defaults/` are **reverse-engineered stand-ins** written for a
local 7B–14B model (qwen2.5 via Ollama). They were derived from:

- the user-message builders,
- the parsers and JSON repair (`brain/JsonRepair.ts`),
- the zod schemas (`brain/types/*.ts`) and the normalisers,
- the code comments describing each prompt version.

Each one asks for exactly the output shape the parsing code accepts.

`scripts/seed.py` loads every `defaults/*.md` as a **global** row (`challenge_id IS NULL`,
`category = system_prompt`, `is_active = 1`). The local `PromptStore` falls back to the global row
when a challenge has no row of its own. Note that the TS PromptStore has no global fallback.

**Replacing them with production text:** export `alan_brain_prompts` from the hosted DB and load
it with `scripts/import_prompts.py`. Imported rows take precedence:

- a challenge-scoped row beats a global one;
- among rows in the same scope, the newest `created_at` wins.

These defaults are only the floor.

## File format

```
---
prompt_key: <alan_brain_prompts.prompt_key>
category: system_prompt
version: local-1.0
call_type: <BrainCallType used for the call>
description: <one line>
---
<system prompt text>
```

## Keys

| Key | Used by (TS → Python module) | User message | Output contract |
|---|---|---|---|
| `m0_claim_extractor` | `ClaimExtractionService.extractClaims`. Only runs when the deterministic `TuringResumeNormalizer` fast path returns null. | Guidance sentence + `Profile to extract from:` + pretty-printed raw profile JSON | One JSON object `{claims[], timeline_nodes[]}` with snake_case keys. Each claim has `claim_id`, `category` (identity\|education\|employment\|credential\|role_capability), `subtype`, `claim_text`, `normalized{…}`, `source_*`, `importance` (high\|medium\|low) and `verification_strategy`. Timeline nodes have dates as `YYYY-MM`. The identity claim must come first, because the candidate name is read from the first claim with `candidate_name`/`name`. |
| `m1_plan` | `PlanGenerator.generate` (general track) → `parseOrRepairPlanJson` → camel/enum coercion → `normalizeV10Plan` → `PlanSchema` | Labelled sections: `CANDIDATE PROFILE:`, `TIMELINE ARITHMETIC:`, optionally `METRIC CLAIMS DETECTED:`, `SENIORITY CHANGES DETECTED:`, `ROLE OVERLAY:`, `JOB DESCRIPTION:`, and a retry `REMINDER`. | v10 plan `{candidateName, role, rationale, stages[], candidateAddendum, closingMessage}`. Each stage has `stageId`, `stageType`, `primaryQuestion`, `targetClaim`, `depthBudget` (0/1/2/4; exactly one stage at 4; total ≤ 14), `evidenceObjective`, `minimumSufficientEvidence` and `branches[{key, question}]`. |
| `m4_evaluator_fast` | `ResponseEvaluator.evaluateFast` (general track) → `parseOrRepairEvaluatorJson` → `FastEvaluationSchema`. `postProcessM4V13Ack` reads the raw ack fields, then `BrainOrchestrator.advance` uses the result. | M4 v13 JSON payload (`m4V13UserMessage`): currentQuestion/Answer, targetClaim, evidence bar, activeStageId, depthRemaining, nextPrimaryQuestion, preferredAckShape, availableConnectors, preferredShortNodPhrase, preferredOpeningVariant, meta/protected counters, conversationTail. | `{chosenShape, ackReasoning, ack, nextQuestionCategory (yes\|no), responseIfNo, isWait, classification (11 general labels \| unclear), confidence 0–1, needsFollowup, followupHint, reasoning}`. The ack follows the chosen shape, is ≤ 14 words and never contains a question. Meta replies use the phrases that `deriveM4V13TurnState` matches on. |
| `dynamic_followup` | `DynamicFollowup.generate`. Called when `decideNext` returns `dynamic`: no planned branch, depth ≥ 2, or the opening location-mismatch override. | `dynamicFollowupUserMessage`: last-4-turns context, optional classification chain, BC-032 previous-questions list, the classification, the claim being probed, an optional evaluator hint, and the VE-4828 rules block. | **Plain text**: ONE question, ≤ ~30 words, with no JSON, quotes, labels or ack opener. Output is trimmed and one pair of surrounding quotes is stripped; empty output becomes `BrainUnavailableError`. The question never combines a clarification with a new probe. |
| `m5_scorer` | `M5ClaimScorer` (Tier 3 of the tiered M5 / call 1 of SC-4.0) → `M5TieredRules` / `M5Aggregator`. Strict schema: if it fails, the session fails. | Pretty JSON `{sessionId, userId, roleApplied, rationale, jobDescription, resumeData, locationSignals?, claimThreads[], openingTurns?}` | `{sessionId, claimAssessments[] (one per thread, in order; status SUPPORTED\|PARTIALLY_SUPPORTED\|CONCERNING; fraudPattern NONE\|NO_KNOWLEDGE\|WRONG_CLAIM\|IMPERSONATION\|RELEVANCE_VIOLATION\|ABUSIVE_LANGUAGE; clarity fields), communicationClarity, jobFit, interviewCompletion, sessionAssistAssessment, locationAssessment}`. **No verdict, routing or trackScores.** |
| `m5_scorer_summary` | `M5ScorecardWriter.write` (M5 v2.x scorecard, the only summariser since SC-6.0). Non-fatal: if it fails, the claim-derived prose stays and the report is marked `narrativeStatus: pending_rescore`. An active row is the scorecard switch; it no longer selects an M5 path. | `Produce the scorecard JSON for this session following all rules.` + `INPUT:` + the pretty-printed persisted report blob (camelCase, without `summaryNarrative`) plus `transcript[{q, question, candidateResponse, …}]`, `evidenceIndex`, and `tier4` / `locationV2` when they ran. | snake_case scorecard: `overview{result, recommended_action, fraud_severity, headline_reason, candidate_summary_bullets[3], …}`, `top_cards.fraud_assessment{severity_label, concerns[], one_line}`, `concerns_list[]`, `resume_authenticity{fraud_verdict, fraud_summary}`, `interview_assessments[{category_key, summary_bullet, why_concerning_bullet, evidence_refs[{q, excerpt}]}]`, `reviewer_notes`. Unknown keys pass through verbatim. The verdict-bearing fields are overwritten in code when they disagree with the locked verdict. |
| `m5_location_extractor` | `LocationV2Extractor.extract`. An active row is the switch for Location v2 as a whole. Failure → Location v2 "unavailable" for the session; the legacy location rule stays. | Up to five `[Q#] BUDDY: … / CANDIDATE: …` blocks. | `{"country_iso": "XX" \| "BLANK", "city", "verbatim"}` |
| `m5_tier4_face` | Tier 4 identity pipeline (vision). Seeded **inactive** unless `BUDDY_LLM_VISION_MODEL` is set. | Prompt text, then `Photo A (Buddy interview):` + image, `Photo B (Turing profile pic):` + image. | Two lines: `REASONING: …` / `VERDICT: SAME_PERSON \| DIFFERENT_PERSON \| AI_IMAGE \| NO_FACE \| DARK \| UNCERTAIN` |
| `m5_tier4_curtain` | Tier 4 background pipeline (vision), five evenly spaced face snapshots. Same activation rule. | One-line system message; the prompt row as user text, then the frame. | `REASONING: …` / `VERDICT: FABRIC_CURTAIN \| HEAVILY_DARK \| HEAVILY_BLURRED \| REAL` |
| `m5_tier4_video` | Tier 4 screen pipeline (vision), the screen snapshots. Same activation rule. | Prompt text, then the frame. | `CONTENT: …` / `REASONING: …` / `VERDICT: FAKE \| REAL` |
| `m5_scorer_lightweight` | `M5LightweightScorer` (Tier 2). **An active row for this key is what turns on the tiered M5 v3 path** (`BrainScoringPipeline.run`). If the call fails, the tier is ERROR, which never wins. | Plain text: `locationSignals: {json}`, `candidateTurnCount: N`, `openingTurns:`, `closingTurns:` | `{verdict FAKE\|UNCERTAIN\|CLEAN\|INCOMPLETE, location_mismatch, explicit_abandonment, candidate_stated_location (ISO-2\|null), interview_completion completed\|cut_off\|candidate_abandoned\|technical_failure, reasoning}` |
| `cx_scorer` | `CxScorer`. Informational only; it never affects routing. | `Evaluate the candidate experience in this interview transcript:` + `Buddy:`/`Candidate:` lines | `{candidateExperienceScore 1–5, label Excellent\|Good\|Mixed\|Poor\|Bad, dimensions{singleQuestion, followUpCoherence, transitionQuality, toneSafety, questionLength: 1–5}, compoundQuestionExamples[], jarringTransitionExamples[], worstMoment, bestMoment}`. Strict: every key is required. |
| `m1_domain` | `PlanGenerator.generate` (domain branch) → `normalizeDomainPlan` → `PlanSchema` | Pretty JSON `{candidateName, domain, application, applications?, jobDescription, candidate_context}` + "Generate the full plan now. Output ONLY JSON." | `{planVersion "M1_domain_*", rationale, sessionMeta, closingMessage, stages[17 fixed snake_case ids in script order]}`. Each stage has `depthTier`, `depthBudget` 0–3 (total ≤ 12), `skippable`, scope, the evidence bar, `branches` (ifInsufficient\|ifWorkflowFragmented\|ifVerificationSubjective\|ifEvasive) and tool slots. |
| `m4_domain` | `ResponseEvaluator.evaluateFast` (domain) → `adaptDomainEvaluatorPayload` → `FastEvaluationSchema`. `toolStatuses` → `applyToolStatus`. | `m4UserMessage(domainContextBlock, question, answer)`: labelled domain/stage/tool/ack-directive lines, conversation context, `Question asked:`, `Candidate's answer:`, `Evaluate.` | camelCase `{nextQuestionCategory, responseIfNo, isWait, classification specific\|insufficient\|workflowFragmented\|verificationSubjective\|evasive\|unclear, confidence, needsFollowup, followupHint, chosenShape, ackReasoning, ack, reasoning, toolStatuses[]}` |
| `m5_scorer_domain` | `DomainScorer.score` → `M5DomainOutputSchema` → `recomputeDomainDecision`. The decision is re-derived deterministically; any parse or schema failure throws. | Pretty JSON `{sessionId, talent_id, domain, application, hiringPolicy, plan.stages, transcript, claim_assessments}` | snake_case `{auto_disqualifiers{…, any_triggered}, must_have_signals{…, all_present}, dimensions{application_proficiency, workflow_execution, systematic_decomposition, output_and_verification: {rating Strong\|Acceptable\|Weak, reasoning}}, decision pass\|fail, decision_reason, decision_rationale, top_strengths, top_concerns, notable_transcript_quotes[{stage, quote}]}` |
| `evidence_extractor` | `EvidenceExtractionService.extractEvidence`. This is post-session pipeline step 1, so it runs on every session. | `Claim graph:` (`id [category/importance]: text`) + `Full transcript:` (`Q#n:` / `A#n:` lines) | `{evidence[{evidence_id ≤ 50, claim_id (exact id from the graph), source_type "interview_turn", source_ref "turn-<n>", snippet, direction supports\|contradicts\|unclear\|requires_followup, strength 1–5 int, notes\|null}]}` |
| `interview_summary` | `InterviewSummaryService.composeNarrative`. **Fallback only**: domain sessions and SC-4.0/tiered sessions use the scorer's own narrative, so this runs only on SC-3.0 sessions or when that narrative is missing. Failure falls back to empty arrays. | `Claims (sample):`, `Evidence (top by strength):`, `Contradictions:`, `Track scores:` (`dimension=score: summary`) | `{key_highlights[], key_concerns[], reviewer_followups[]}` (string arrays) |
| `contradiction_detector` | `ContradictionService.detectContradictions`. **Legacy: no current caller** (removed from the post-session pipeline); kept so the service is runnable. Rows with high severity also write a `contradiction_high_severity` risk flag. | `Claim graph:`, `Evidence:` (or `(none)`), `Transcript:` | `{contradictions[{contradiction_id ≤ 50, related_claim_ids[], type ≤ 100, severity low\|medium\|high, description, sources[], recommended_followup\|null}]}` |
| `classification` | `ClassificationService.classifyAnswer`. **Legacy circuit-open fallback: no current caller**. Any failure falls back to `unclear`. | `Claim graph:`, `Recent turns (oldest first):` (`interviewer#n:` / `candidate#n:`), `Question being answered:`, `Candidate answer:` | `{classification specific\|generic\|contradictory\|evasive\|unclear, key_signals[], inline_evidence[{claim_id\|null, direction, snippet}]}` |

Every JSON-returning step is parsed leniently in this order:

1. strict parse;
2. extract the first JSON object, which tolerates fences and prose;
3. close truncated brackets.

The prompts still demand a single bare JSON object, because a small model's extra prose or a
second object can fail the stricter zod validation that follows.

## Notes and caveats

- **The `m5_scorer` key has two contracts.**
  - The legacy single-call SC-3.0 path (`brain/Scorer.ts`: `trackScores` + `finalVerdict`) runs only when `m5_scorer_lightweight` is *not* active.
  - The default here targets the `M5ClaimScorer` contract (tiered path), so keep `m5_scorer_lightweight` active alongside it.
  - The SC-4.0 two-call path and its v6.x summariser were retired upstream (Nov 2026); `m5_scorer_summary` now holds the v2.x scorecard prompt.
  - Seeding `m5_scorer` + `m5_scorer_lightweight` gives the tiered path; `m5_scorer_summary` + `m5_location_extractor` (+ the three `m5_tier4_*` rows) add the M5 v4 fraud stack on top (`SCORER_PROMPT_VERSION = SC-6.0`).
- **Vision prompts** carry `requires: vision` in their front matter. `scripts/seed.py` seeds them inactive, and activates them pinned to `BUDDY_LLM_VISION_MODEL` once that is set. A text-only model cannot read images, and an active row IS the switch.
- **An imported v6.x summariser row must not stay active under `m5_scorer_summary`.** The key now feeds the scorecard writer; replace it with the v2.x scorecard text (upstream did the same in its release).
- **The domain track** switches on only when BOTH gates pass in `DomainTrackResolver.resolve()`:
  - **Gate 1:** the challenge's `alan_configuration.domain_interview` has a `domain` and at least one application.
  - **Gate 2:** `m1_domain`, `m4_domain` and `m5_scorer_domain` are all active.
  - Seeding the domain prompts globally satisfies only gate 2, so ordinary challenges stay on the general track. A session with no `trackChallengeId` is never on the domain track.
- **No stage_signal or role_overlay files.** `PromptStore.get_stage_signals` / `get_role_overlays` exist, but no code calls them. `ClaimExtractionService.generateBrainPlan` passes `roleOverlay: null` ("deferred to brain 1B follow-up"). The `m1_plan` prompt still follows a `ROLE OVERLAY:` section if one is ever supplied.
- **Call types with no prompt.** `m4_liveness`, `evidence_consolidator` and `tone_check` appear in the `BrainCallType` union, but nothing loads a prompt for them. Tone enforcement is the deterministic `ToneGate`.
- **The production wording is unknown.** That covers the M4 v13 text, M5 v4.5, the v2.9 scorecard, the Location v2 extractor, the three Tier 4 vision prompts and M1 v10 / domain v5.1. Where the code fixes no rule, the defaults make documented choices. Examples:
  - lightweight verdict table;
  - CX label cut-offs;
  - evidence `strength` scale 1–5;
  - ack length ≤ 14 words;
  - general M1 sized to 8–11 stages so a small model fits in its output budget.

  Check scenario behaviour against production before relying on scores.
