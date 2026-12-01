---
id: verdicts
num: 14
part: "Interview engines"
title: "From evidence to decisions: verdict rules, fraud checks, routing, reviewers and monitoring"
labels: "{impl} Post-session pipeline, M5 tiered rules with max-severity combination, local rules EV1/HL1V/HL1C, fraud stack (location v2, Tier 4 vision and face, voice analysis), routing engine, report assembler, reviewer service and dispositions, monitoring overview with cost estimates. Vision, face models and voice analysis are verified with fakes only."
summary: "After an interview a durable job extracts evidence, scores with the track's scorer, routes and assembles a report. The general track's verdict is the most severe of three tiers, with rules in code applied over model output; local rules require supporting evidence to proceed and keep vague answers out of fraud review. Reviewers see the locked recommendation, evidence, transcript and media and record dispositions; a monitoring page aggregates sessions, funnel, latency and estimated cost."
---

## A. Learning objectives

::: objectives
- Describe the post-session pipeline and its failure behaviour.
- Combine tier verdicts by maximum severity and explain the fail-open default.
- Explain the local rules EV1, HL1V and HL1C, and why each was added.
- Trace the routing rule list for a given result and say which recommendation it produces.
- Describe the reviewer workflow and the monitoring overview, including how costs are estimated.
:::

## B. Prerequisite knowledge

[[ch:model-stages]] (M5), [[ch:concurrency]] (durable jobs), [[ch:evaluation]] (precision and recall: false fraud flags are costly).

## C. First-principles explanation

**Separate judgement from decision.** A *judgement* is an assessment of evidence (this claim is supported; this answer contradicts the résumé). A *decision* is what to do (proceed, review, investigate). Alan has models produce judgements and code produce decisions, with explicit rule tables, because decisions must be reproducible from stored facts, auditable and stable across model versions.

**Severity ordering.** When several independent checks each produce a verdict, a conservative combination takes the most severe one. Alan orders INCOMPLETE (4) > FAKE (3) > UNCERTAIN (2) > REAL (1); CLEAN, ERROR and SKIPPED never win. If only errors remain, the result is REAL: the brain team's documented fail-open ("hard-failing a candidate because our model is down is worse than passing them through to a human").

**Asymmetric costs.** Labelling an honest candidate as fraud is worse than sending a weak candidate to a recruiter. Round 2 and Round 4 rules encode this: vague "no knowledge" concerns cap at UNCERTAIN (HL1V); contradicted claims alone go to recruiter review unless an integrity signal (impersonation, identity, liveness, outside help) also fires (HL1C, `ALAN_FRAUD_NEEDS_INTEGRITY_SIGNAL`); and REAL/proceed needs at least one SUPPORTED claim (EV1).

**First-match rule lists.** Both the Tier 3 aggregate and the routing engine are ordered rule lists where the first match wins — easy to read and test, but the order is part of the semantics (the brain team's Oct 16 fix moved FAKE rules before UNCERTAIN rules).

**Human in the loop.** The reviewer workflow is the final control. It shows the locked recommendation with every applied rule, evidence with quotes, the transcript with timings, media through signed links, the technical tab, and lets the reviewer record a disposition (approve/proceed, reject, escalate, request re-interview, request documentation, add note).

## D. Visual explanation

::: fig m5_tiers

::: fig fraud_stack

::: fig review_flow

## E. Mathematical foundations

**Max-severity combination** over tier verdicts v<sub>1..k</sub> with rank r(·):

::: eq maxsev
final = argmax<sub>v ∈ {v<sub>i</sub>} \ {CLEAN, ERROR, SKIPPED}</sub> r(v), or REAL if that set is empty
:::

**Routing mean** on the 0–5 scale: proceed requires mean ≥ 3.5 (70 %), recruiter review below 2.5 (50 %).

**Face match** {impl}: embeddings e<sub>1</sub>, e<sub>2</sub> are L2-normalised, so cosine similarity = e<sub>1</sub>·e<sub>2</sub> ∈ [−1, 1]; the verdict compares it with a threshold in `face_verify_config.py`.

::: example Worked example: combining tiers
Tier 1: CLEAN (identity and liveness fine, 14 turns ≥ 6). Tier 2: UNCERTAIN (location: said country differs from device timezone). Tier 3: REAL (EV1 satisfied: two SUPPORTED claims; no FAKE rule fired).
Ranks: CLEAN ignored, UNCERTAIN 2, REAL 1 → final **UNCERTAIN** → routing "recruiter review". The final trigger string records `[tier1:CLEAN] … | [tier2:UNCERTAIN] … | [tier3:REAL] …`, and `finalTier` = tier2.
If Tier 1 had said INCOMPLETE (5 turns), Tiers 2–3 would be SKIPPED and the final verdict INCOMPLETE.
:::

## F. Algorithms and data structures

**Routing engine** (`RoutingEngineService`, first match wins):

```text
1 any high-severity contradiction or risk flag        → fraud_ops_review
2 identity_consistency or liveness high_risk          → fraud_ops_review
3 any inconsistent track dimension                    → manual_trust_review
4 mean score < 2.5                                    → recruiter_review
5 high-severity timeline issue                        → request_additional_documentation
6 ≥ 2 medium contradictions                           → followup_interview
7 mean score ≥ 3.5                                    → proceed_to_next_stage
8 default                                             → recruiter_review
```

O(r) for r rules. Its docstring notes a v2 could read rules from `alan_policy_configs` with the same interface — an example of designing for a data-driven replacement.

**Communication clarity** is derived from per-claim clarity with a strict rubric (`derive_comm_clarity`) that overrides the model's own top-level rating; the eight-dimension roll-up is computed in code so labels, scores and status never come from the model.

**Monitoring percentiles** (`_percentile`): sort values, index by quantile — O(n log n) per metric per request; fine for an admin page over a time window.

## G. Actual repository implementation

::: excerpt backend/alan/services/alan/brain/scoring/m5_tiered_rules.py | 128-145 | fail-open

| Concern | Symbol |
|---|---|
| Pipeline | [[src:backend/alan/services/alan/post_session_pipeline_service.py]] evidence → scoring → routing → report → summary |
| General verdict | [[src:backend/alan/services/alan/brain_scoring_pipeline.py]], [[src:backend/alan/services/alan/brain/scoring/m5_tiered_rules.py#aggregate]], `pre_llm_aggregate`, `combine_tiers` |
| Domain verdict | [[src:backend/alan/services/alan/domain_scoring_pipeline.py]], [[src:backend/alan/services/alan/brain/domain_scorer.py]] |
| Technical verdict | [[src:backend/alan/tech/scoring.py#decide_hire_level]] |
| Fraud stack | [[src:backend/alan/services/alan/fraud_stack_pipeline.py]], [[src:backend/alan/services/alan/brain/tier4/tier4_runner.py]], [[src:backend/alan/services/alan/brain/tier4/face/embedding.py#cosine_similarity]], [[src:backend/alan/services/alan/brain/scoring/location_v2.py]] |
| Routing | [[src:backend/alan/services/alan/routing_engine_service.py]] |
| Report | [[src:backend/alan/services/alan/report_assembler_service.py]], [[src:backend/alan/services/alan/interview_summary_service.py]] |
| Reviewer | [[src:backend/alan/services/alan/reviewer_service.py]], [[src:backend/alan/api/alan_review.py]], [[src:frontend/src/admin/AlanReviewer/SessionDetail.tsx]] |
| Monitoring | [[src:backend/alan/services/admin/alan_monitoring_service/__init__.py]] (`get_overview`), [[src:backend/alan/services/admin/alan_monitoring_service/rates.py]] |
| Audit | [[src:backend/alan/services/alan/audit_log_service.py]] |

The standalone contradiction detector was removed from the pipeline on 2026-09-21 (docstring): it was a second, less-informed authenticity judgement whose backstop could override M5 and had held a legitimate two-university résumé for review. The service remains so historical rows stay readable — an example of removing a redundant judge rather than adding more.

**Costs.** The monitoring page estimates what the hosted build would have cost: per-token rates and voice rates from `rates.py` (USD, "verified 2026-06-24" per its docstring). Locally every call runs on a local model, so these are *estimates of hosted cost*, not local cost {E}.

## H. End-to-end worked example

The vague product-manager candidate from live run 3 (REPORT.md note 2):

1. The 27B scorer marked one claim WRONG_CLAIM: the résumé says "drove product strategy"; the candidate said "my manager handled most of the decisions".
2. Rule: a contradiction plus a second concern → FAKE → fraud review.
3. The report flagged it as a policy question; Round 4 then added HL1C: contradicted claims *alone* go to recruiter review unless an integrity signal also fires.
4. With HL1C on (default), this session would route to recruiter review instead of fraud ops — the human sees the contradiction without an accusation.

## I. Architecture and design rationale

::: tcap verdict_alts | Who decides the verdict
| Design | Reproducible | Explainable | Robust to model change | Alan |
|---|---|---|---|---|
| Model writes the verdict {alt} | no | weak | no | no |
| Rules over model judgements {impl} | yes (stored facts) | rule trace | yes | all tracks |
| Learned meta-classifier {alt} | yes | weak | retrain | no |

## J. Failure scenarios and edge cases

- **Pipeline step raises** → session FAILED + audit entry (post-session docstring); the job retries per its attempts (2).
- **Evidence item with null strength** → dropped in improved mode (Round 6 run 2 bug: it took the whole report down).
- **Vision model absent** → image checks stay off ("not checked"); a non-vision model is refused rather than asked to classify an unseen frame.
- **Reality Defender key absent** → voice analysis reported as "not checked".
- **Model disagrees with the locked verdict in the reviewer scorecard** → snapped back to the code's verdict.
- **Tier 3 failure** → fail-closed in this pipeline (Tier 3 is fatal rather than an ERROR tier).

## K. Performance analysis

Measured report readiness: 38–50 s after the interview in the Round 6c live re-run {M}. Skipping the M5 tool rubric on question-bank interviews saved about 30 s of 27B time per interview (Round 6b) {M}. Verdict outcomes on synthetic data: live run 3 strong {{fact:run3_strong_proceed}} proceeding, vague {{fact:run3_vague_proceed}}.

## L. Testing and verification

`test_m5_tiered.py`, `test_m5_claim_aggregate.py`, `test_m5_scoring_sc30_counter_rules.py`, `test_m5_fraud_stack.py`, `test_fraud_stack_e2e.py`, `test_location_v2.py`, `test_tier4_*.py`, `test_post_session_pipeline_service.py`, `test_reviewer_admin_services.py`, `test_alan_monitoring_service.py`, plus parity tests against the TypeScript build for fraud-stack rules, scoring pipelines and location. README: vision, face-model files, ffmpeg and the voice key were unavailable, so those paths "are covered by fakes only".

## M. Improvements and production considerations

{PROP} Move routing rules to `alan_policy_configs` (already anticipated). {PROP} Track reviewer overrides of Alan's recommendation as a quality metric. {PROP} Validate the fraud stack on real, consented data before enabling it for decisions.

## N. Common misconceptions

::: myth
**"Fraud detection should err on the side of flagging."** Every false flag is an accusation against an honest person; Alan's rules require integrity signals for fraud review.
:::

## O. Key takeaways

::: takeaway
1. Models judge; code decides, with ordered rule lists and a rule trace.
2. Final verdict = most severe tier; ERROR/SKIPPED never win; empty → REAL (fail-open).
3. EV1 (evidence to proceed), HL1V (vague ≠ fraud), HL1C (contradiction alone → recruiter).
4. Routing: 8 ordered rules from fraud ops to proceed.
5. Reviewers see rule traces, quotes, transcript, media and record dispositions.
6. Cost figures on the monitoring page are hosted-cost estimates.
:::

## P. Interview preparation

::: interview
**Q. How do you combine multiple risk checks into one decision without over-flagging?** [[q:Q34]].
:::

## Q. Practical laboratory

::: lab Lab 14 — trace a verdict
1. Open a completed test session in Sessions → Scorecard tab.
2. Read the `finalTrigger` string and identify each tier's verdict and rule.
3. In Python, call `max_severity(["CLEAN", "UNCERTAIN", "REAL"])` from `alan.services.alan.brain.scoring.m5_tiered_rules` → expect `UNCERTAIN`; `max_severity(["ERROR"])` → `REAL`.
4. Troubleshooting: domain and technical sessions do not run the tiered general-track rules; use a general-track session.
:::
