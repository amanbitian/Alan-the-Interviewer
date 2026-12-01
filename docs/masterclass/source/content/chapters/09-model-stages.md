---
id: model-stages
num: 9
part: "AI and LLM engineering"
title: "The model stages: M0 claims, M1 plans, M4 live judging, M5 scoring"
labels: "{impl} Claim extraction and normalisation, chronology rules, plan generation with normalisers, plan coverage and cache, M4 evaluator with eight answer parts, conversation guard, tone gate, dynamic follow-ups, M5 scorers. Local additions are marked (improved mode)."
summary: "M0 turns a résumé into atomic claims; a rule engine checks the timeline; M1 writes a stage plan that code then normalises, repairs and tops up. During the interview M4 returns eight answer parts and code decides the label, the follow-up and a 1–5 score. After it, M5 scores with deterministic rules wrapped around model output. The repeated pattern: the model proposes, code decides."
---

## A. Learning objectives

::: objectives
- Name each model stage, its inputs, outputs, call type and lane.
- Explain why Alan decomposes a judgement into parts and decides the label in code.
- Compute an answer score from a set of parts by hand.
- Explain plan normalisation, coverage repair, the four-topic minimum and the plan cache.
- Describe the conversation guard's checks and their algorithms (shingles, similarity).
:::

## B. Prerequisite knowledge

[[ch:llm-serving]] (call types, lanes), [[ch:state]] (interview state). A **claim** is one checkable statement from a résumé ("led the migration to Kafka in 2023").

## C. First-principles explanation

**Why stages.** One giant prompt ("here is a résumé, interview this person and score them") is unreliable and impossible to debug. Alan splits the work by *when* it happens and *what* it needs:

| Stage | When | Input → output | Call type (lane) |
|---|---|---|---|
| M0 | before | profile/résumé → claims, timeline nodes | `m0_claim_extractor` (background) |
| chronology | before | timeline nodes → issues (rules) | none |
| M1 | before | claims + JD + config → stage plan | `m1_plan`, `m1_domain`, `m1_domain_compact`, `m1_tech` (background) |
| M4 | per answer | stage + answer + history → evaluation | `m4_evaluator_fast`, `m4_domain`, `m4_tech` (live) |
| follow-up | per answer | evaluation + missing part → one question | `dynamic_followup` (live) |
| M5 | after | transcript + claims + evidence → scores, verdict | `m5_scorer`, `m5_scorer_domain`, `m5_tech`, … (background) |

Each stage has a narrow contract, its own prompt row and version, its own timeout, and its own tests.

**The model proposes, code decides.** A small live model is good at reading an answer and noticing *properties* (does it address the question? is it concrete? is it the candidate's own work? is the method sound?) and worse at combining them into a consistent label. So M4 returns eight short fields ("dims"), and `answer_assessment.py` — plain code — combines them into the label, the follow-up decision, the focus of the follow-up and a 1–5 score ([[fig:dims_to_score]]). Advantages: consistency across candidates, explainability (the stored parts show *why*), tunability without re-prompting, and robustness to the model's label drift. The same philosophy appears in M5: "an LLM 'MUST' is a suggestion, `if count >= 2` is a guarantee" (the `m5_tiered_rules.py` docstring quoting the brain team).

**Planning with guard rails.** M1 decides wording; code guarantees structure. Normalisers convert the model's JSON into the internal plan schema (`m1_v10_normalizer`, `m1_domain_normalizer`). `plan_coverage` adds must-cover stages the model omitted and stages for uncovered high-importance claims; `_ensure_min_general_stages` adds standard topics until the general plan has at least four (Round 3: "the planner ignored the prompt rule"). Questions pass the same spoken-line repair as live questions. The *compact domain planner* asks the model only for a small question set and builds the standard 17-stage domain plan in code, which made domain planning ~40 s instead of ~130 s {M} (Round 1).

**Evidence ledger.** Per stage, Alan keeps the set of parts an earlier answer already established (`established_by`). A follow-up never asks for those again — the fix for "you told me earlier" loops.

## D. Visual explanation

::: fig model_pipeline

::: fig dims_to_score

::: fig plan_cache_key

## E. Mathematical foundations

**Answer score.** With parts p, the score is a minimum over a base and caps:

::: eq ascore
s(p) = min( base(p), cap<sub>spec</sub>(p), cap<sub>rel</sub>(p), cap<sub>contra</sub>(p) )
:::

base = 1 for refusal/don't-know/irrelevant/wrong, 2 for flawed, else {missing 2, partial 3, complete 4} with complete + verification → 5; cap<sub>spec</sub> = 2 (none) or 3 (general); cap<sub>rel</sub> = 3 if partly relevant; cap<sub>contra</sub> = 2 on a contradiction.

::: example Worked example: three answers to "How would you check the dashboard totals are right?"
1. "I'd reconcile totals against the source table and spot-check five accounts by hand." Parts: relevance yes, specificity concrete, completeness complete, evidence own_work, correctness sound, verification yes → base 4 → 5; no caps → **5**.
2. "Data quality is very important, I always make sure numbers are accurate." relevance yes, specificity general, completeness partial, correctness unclear → base 3; cap<sub>spec</sub> 3 → **3**.
3. A long, fluent answer that reconciles against the dashboard's own cache (circular check): correctness flawed → **2**, whatever its length.
Interpretation: length never enters; method soundness dominates.
:::

**Shingle overlap** for repeated answers. With word 3-gram sets A (new answer) and B (earlier answer):

::: eq overlap
overlap(A, B) = |A ∩ B| / |A|   (improved mode; production divides by the smaller set)
:::

A repeat needs overlap ≥ 0.6 and both answers ≥ 8 words. Dividing by |A| asks "how much of what the candidate just said was said before"; dividing by min(|A|,|B|) flagged a long new answer that reused one sentence of a short old one (Round 6 fix 1).

## F. Algorithms and data structures

**Repeated-answer detection** — shingling:

```text
words(t) = lower-cased word tokens
shingles(w) = { (w[i], w[i+1], w[i+2]) for i in 0..len(w)-3 }      # set of 3-grams
find_repeated_answer(a, earlier):
    if len(words(a)) < 8: return None
    best = argmax over e in earlier with len(words(e)) ≥ 8 of overlap(a, e), if ≥ 0.6
```

Time O(Σ|e|) with hash sets; space O(|a| + max|e|). Alternatives: MinHash/LSH for large corpora (unnecessary for ~30 answers), embedding similarity (catches paraphrase, needs a model, less explainable).

**Similar-question detection** strips a leading acknowledgement ("Got it — …") with a regex, then compares with threshold 0.8 (`SIMILAR_QUESTION_THRESHOLD`), so "Right — how did you test it?" equals "How did you test it?".

**Spoken-line repair** (`clean_spoken_line`): third person → second person ("How does the candidate use…" → "How do you use…"), instruction → question ("Ask the candidate to describe…" → "Could you describe…?"), drop the "Fictional" test-data prefix, reject lines containing plan internals (stage ids, JSON keys, braces). The **tone gate** is a deterministic regex filter that softens accusatory words ("prove" → "show", Round 3) and only falls back to a neutral generic question if the line is too damaged.

**Chronology rules** are interval algorithms on months-since-epoch: overlap of two employments = min(end) − max(start) > 1 month (`MAX_OVERLAP_MONTHS`); gap between consecutive nodes > 6 months (`MAX_GAP_MONTHS`); peak concurrency found by sweeping month sets. Sorting n nodes dominates: O(n log n).

## G. Actual repository implementation

| Stage | Main symbols |
|---|---|
| M0 | [[src:backend/alan/services/alan/claim_extraction_service.py]], [[src:backend/alan/services/alan/brain/claim_normalizer.py#ClaimNormalizer]], prompt `m0_claim_extractor.md` |
| chronology | [[src:backend/alan/services/alan/chronology_engine_service.py#MAX_GAP_MONTHS]] |
| M1 | [[src:backend/alan/services/alan/brain/plan_generator.py#PlanGenerator]], [[src:backend/alan/services/alan/brain/compact_domain_plan.py#STOCK_COMPACT_PLAN_VERSION]], [[src:backend/alan/services/alan/brain/plan_coverage.py]], [[src:backend/alan/services/alan/brain/plan_cache.py#cache_key]] |
| M4 | [[src:backend/alan/services/alan/brain/response_evaluator.py]], [[src:backend/alan/services/alan/brain/answer_assessment.py#assess]], [[src:backend/alan/services/alan/brain/conversation_guard.py#clean_spoken_line]], [[src:backend/alan/services/alan/brain/tone_gate.py]] |
| follow-ups | [[src:backend/alan/services/alan/brain/dynamic_followup.py]] (one ask, typed by the missing part: ownership, implementation, verification, trade-off, experience) |
| M5 | [[src:backend/alan/services/alan/brain/scorer.py]], [[src:backend/alan/services/alan/brain/m5_claim_scorer.py]], [[src:backend/alan/services/alan/brain/m5_lightweight_scorer.py]], [[src:backend/alan/services/alan/brain/scoring/m5_tiered_rules.py#combine_tiers]] |
| JSON | [[src:backend/alan/services/alan/brain/json_repair.py#parse_or_repair_evaluator_json]] |

The score function itself:

::: excerpt backend/alan/services/alan/brain/answer_assessment.py | 133-162 | def answer_score

Prompts (seeded from `backend/prompts/defaults/`): 25 Markdown files including `m1_domain.md`, `m4_domain.md`, `m4_evaluator_fast.md`, `m5_scorer*.md`, `dynamic_followup.md`, `evidence_extractor.md`, `interview_summary.md` and the technical-track prompts. Round 5 versions: `m4_domain` local-1.6 and `m4_evaluator_fast` local-1.5, both with a worked "confident but wrong" example and a rule not to reward length or fluency.

**Claim graph.** `GET /api/alan/sessions/{id}/claim-graph` returns claims (category: identity, education, employment, credential, role capability; importance high/medium/low) linked to evidence rows (direction supports / contradicts / unclear / requires follow-up). M5's per-claim verdicts and the evidence ledger are what reviewers read ([[ch:verdicts]]).

## H. End-to-end worked example

A data-analyst candidate's claim: "Built the weekly revenue dashboard in Power BI used by 40 managers."

1. **M0** extracts it as an employment/role-capability claim, importance high.
2. **M1** (domain track, compact planner) writes the practical-workflow stage's question about checking dashboard numbers; code inserts the tool name for `[TOOL]`, repairs the wording to second person, and `plan_coverage` confirms the must-cover verification stage exists. The plan is cached under its input hash.
3. **Live**: the candidate answers. Whisper (with "Power BI" in the vocabulary hint) transcribes correctly — Round 3 measured this hint fixing "PowerBuy" → "Power BI" {M}.
4. **M4** returns parts: relevance yes, specificity concrete, completeness partial (no check described), evidence own_work, correctness sound, verification no. Code: score 3; focus = verification; ledger records ownership and implementation as established.
5. **Follow-up** writer receives "ask about verification only" → "How did you check the totals matched the finance system?".
6. **M5** (after): the claim has supporting evidence with a quote; the stage's rubric dimension is scored; rule EV1 ("proceed needs at least one SUPPORTED claim") is satisfied.

## I. Architecture and design rationale

::: tcap judge_alts | Ways to turn a model's reading into a decision
| Design | Consistency | Explainability | Tunable without re-prompting | Alan |
|---|---|---|---|---|
| Model outputs the label {alt} | low (label drift) | low | no | production mode |
| Model outputs parts; code decides {impl} | high | high (parts stored) | yes | improved mode |
| Fine-tuned classifier {alt} | high | medium | retraining | prepared, not run (`evaluation/finetune/`) |

## J. Failure scenarios and edge cases

- **Missing or invalid parts** → `parse_dims` returns None → the model's own label is used (no score).
- **Truncated evaluator JSON** → evaluator-style repair keeps the dangling reasoning string.
- **Planner leaves `[TOOL 3]` placeholders** → fixed and blocked by plan coverage (Round 4); Gemma 4 wrote them in 16 of 102 questions in the benchmark {S}.
- **Planner prompt version mismatch** → silently slow path; guarded by a test.
- **Confident wrong answer** → correctness wrong/flawed → 1–2; in improved mode a 27B second opinion (`m4_correctness_review`) may *raise* the result when the 8B says wrong/flawed (never lower it; off for bank stages, which are re-scored anyway).

## K. Performance analysis

Measured: live evaluator output shortened from ~170 to ~128 tokens by removing two discarded fields (Round 1) {M}; compact domain planning ~40 s vs ~130 s for the full prompt {M}; plan cache makes a re-entry or retake immediate; question-bank plans need no plan call at all (45–75 s → 0) {M}.

## L. Testing and verification

`test_interview_quality.py` (created in Round 1 with 30 tests: spoken-line repair, repeats, candidate questions), `test_m1_normalizers.py`, `test_json_repair.py`, `test_llm_response_evaluator_b10.py`, `test_claim_extraction_scenarios.py`, `test_m5_*`, plus parity tests for normalisers, chronology and the M4 ack planner. Model quality is measured separately ([[ch:evaluation]]).

## M. Improvements and production considerations

{PROP} Calibrate the dims→score mapping against human labels per track (a hand-tuned mapping was tried in Round 6 and dropped for no gain — evidence that the simple ladder is near a local optimum on this data). {PROP} Use embeddings to catch paraphrased repeats.

## N. Common misconceptions

::: myth
**"A better prompt replaces validation."** Round 3 shows the planner ignoring an explicit rule ("at least four topics"); code had to enforce it.
:::

## O. Key takeaways

::: takeaway
1. Stages with narrow contracts: M0 claims, rules, M1 plan, M4 per answer, M5 after.
2. The model proposes parts; code decides labels, follow-ups and scores.
3. Answer score = min(base by completeness/correctness, caps); length never counts.
4. Plans are normalised, repaired, topped up, coverage-checked and cached by input hash.
5. Shingle overlap (÷ new answer) detects repeats; similarity ≥ 0.8 detects repeated questions.
:::

## P. Interview preparation

::: interview
**Q. Why should the live model output parts rather than a label?** [[q:Q25]] works through consistency, auditability and the measured gains.
:::

## Q. Practical laboratory

::: lab Lab 9 — score answers by hand, then by code
1. From `backend`, run Python and import `answer_score` from `alan.services.alan.brain.answer_assessment`.
2. Score the three parts dictionaries from the worked example above; expect 5, 3 and 2.
3. Change `verification` to `"yes"` on the second → still 3 (the specificity cap wins). Explain why.
4. Troubleshooting: pass dims as a plain dict with string values exactly as listed in the module docstring.
:::
