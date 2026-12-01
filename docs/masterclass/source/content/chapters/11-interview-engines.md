---
id: interview-engines
num: 11
part: "Interview engines"
part_blurb: "The three engines that conduct interviews, the coding sandbox, and the rules that turn evidence into verdicts."
title: "The general and domain interview engines: plans, follow-ups, guards and question banks"
labels: "{impl} BrainOrchestrator turn loop, 17-stage domain script, follow-up budgets and planned branches, dynamic follow-ups, conversation guards, candidate-question handling, recruiter question banks (fixed and auto), evidence ledger. Most guards are improved-mode local additions."
summary: "The brain advances one stage plan turn by turn. Deterministic guards (meta requests, candidate questions, repeated answers, off-target and don't-know answers) run around one live M4 call. Follow-ups use planned branches first and a live writer second, within per-stage and global caps set by depth. A recruiter question bank replaces the LLM plan with fixed or job-generated questions and a verdict from mean answer scores."
---

## A. Learning objectives

::: objectives
- Describe the general and domain tracks' plan structure (stages, stage types, depth budgets, branches).
- Trace one advance through the guards and the follow-up decision.
- Explain the question-bank mode end to end, including scoring and the auto bank.
- Explain how Alan avoids repeated questions, recycled answers and "you told me earlier" loops.
- Reason about follow-up budgets as both a time control and a scoring weight.
:::

## B. Prerequisite knowledge

[[ch:model-stages]] (M4 parts, plan generation), [[ch:state]] (interview state), [[ch:workflows]] (configuration and depth).

## C. First-principles explanation

**An interview as plan execution.** An interviewer has goals (topics to cover, claims to verify) and limited time. Alan represents goals as a *plan*: an ordered list of stages, each with a primary question, a stage type (opening/closing, claim verification, domain stage …), an evidence bar and a depth budget (how many follow-ups it may use). The brain executes the plan like a program counter (`stageIdx`) with local state per stage.

**Adaptive follow-up within budgets.** A good interviewer follows up on weak answers and moves on from strong ones. Two caps prevent loops: a per-stage cap (light depth: 1) and a global cap (light: 6, deep: 18). Follow-ups come first from the plan's pre-authored *branches*, keyed by the answer's classification ("tooGeneric", "ownershipUnclear" …), because planned wording was reviewed at plan time; if none fits, a live writer composes one question focused on the *missing part* (ownership, implementation, verification, trade-off, experience).

**Two tracks.** The *general background screen* verifies a résumé: stages follow claims (employment, project focus, role credibility, job fit) and the verdict comes from M5's tiered authenticity rules. The *domain track* tests hands-on expertise with tools named in the job: a fixed 17-stage script (`background_intro`, `application_experience`, … `verifying_correctness`, `expected_vs_actual`, `automated_verification`, … `candidate_questions`, `final_approach`) whose verdict comes from four rubric dimensions (application proficiency, workflow execution, systematic decomposition, output and verification).

**Why a question bank.** The dataset run (Round 6) showed the domain script could not fairly interview candidates the workbook asked case questions: it graded tool usage, so strong candidates failed on "missing hands-on artifacts". A recruiter *question bank* replaces the planner: the recruiter lists questions (or asks Alan to write them from the job description, `question_bank: "auto"`), Alan asks them verbatim, follows up on method (never on "your past project"), scores each answer 1–5, and passes at a mean of 3.3, sending borderline passes (below 3.6) to a recruiter.

**Conversation hygiene.** Interviews fail in human ways: asking the same thing twice, reading a prompt example aloud, interrogating a candidate who said "I don't know", talking in the third person ("How does the candidate…"). Alan's `conversation_guard.py` turns each observed failure into a pure function with a test. Round 1 to Round 3 measured the effect: questions asked again 39 → 19 → 16 across 15 interviews; prompt example read aloud 9 → 0; planned question replaced by a generic fallback 7 → 5 → 0 {M}.

## D. Visual explanation

::: fig brain_turn

::: fig followup_tree

## E. Mathematical foundations

**Bank verdict.** For n bank questions with per-question scores q<sub>i</sub> (unanswered = 1):

::: eq bank
S = (1/n) Σ q<sub>i</sub>;  pass ⇔ S ≥ 3.3;  borderline ⇔ 3.3 ≤ S < 3.6
:::

**Per-question score** from the direct answer a and the best probe answer p:

::: eq qscore
q = a if p ≤ a; otherwise q = min(p, a + 1)
:::

**Per-answer score** f = 0.4·live + 0.6·background ([[ch:evaluation]]).

::: example Worked example: a five-question bank
Direct answers (live/background): Q1 4/4, Q2 3/2, Q3 5/4, Q4 2/3, Q5 unanswered (interview ended).
Blended f: Q1 4.0; Q2 0.4·3 + 0.6·2 = 2.4; Q3 0.4·5 + 0.6·4 = 4.4; Q4 0.4·2 + 0.6·3 = 2.6; Q5 → 1.
A probe after Q2 scored 4.2 → q<sub>2</sub> = min(4.2, 2.4 + 1) = 3.4.
S = (4.0 + 3.4 + 4.4 + 2.6 + 1)/5 = 15.4/5 = 3.08 → **fail** (below 3.3). The reason string reports "1 answered at 2 or below" (Q5's 1) and "1 not reached".
Without the unanswered penalty (n = 4) S would be 3.6 → automatic pass: finishing the interview matters.
:::

**Budgets as weights.** On the general track a stage's planned follow-up budget is also its scoring weight (stated in `plan_coverage.py`), so plan coverage deliberately leaves budgets alone.

## F. Algorithms and data structures

**Recycled-answer handling.** First time: name it and re-ask the question; second time: record a non-answer and advance (`repeatedAnswerRedirect`, then `repeatedAnswerAdvance`).

**Don't-know ladder.** An "I'm not sure" answer is recorded and the interview moves on; after three in a row the optional stages are dropped; after four or more weak answers the sign-off is neutral rather than "really useful" (Round 2).

**Off-target answers.** The evaluator returns `answeredQuestion: yes | partly | no`. A concrete answer to a *different* question is re-asked once (`off_target_reask`) instead of being graded as good. The re-ask is the open question written by code — the model-written re-ask had been reading the prompt's example aloud 9 times in run 1.

**Candidate questions.** Detected by pattern; answered from `company_faq` or two sentences of job-description prose from the matching section (Round 6c: it had been reading headings aloud); otherwise Alan promises a follow-up. At most two, then the close; never graded.

**Skipping redundant stages.** `_skip_redundant_stages` skips a planned question already asked (similarity ≥ 0.8) and a "how many years" question when the years are known (`duration_already_given`).

**Auto bank generation.** The background model writes practical case questions from the JD under `AUTO_BANK_SYSTEM` rules (≤ 40 words, one ask, no trivia or definitions); `clean_auto_bank` drops questions matching trivia patterns, two-ask or over-long ones. The bank is cached per job (no candidate data in the payload) under a per-key lease lock so concurrent sessions wait instead of generating twice.

## G. Actual repository implementation

::: excerpt backend/alan/services/alan/brain/question_bank.py | 201-227 | FOLLOWUP_LIFT

| Concern | Symbol |
|---|---|
| Turn loop | [[src:backend/alan/services/alan/brain/brain_orchestrator.py#BrainOrchestrator]] `_advance`, `_decide_next`, `_compose_spoken_question`, `_handle_meta_request` |
| Domain script | [[src:backend/alan/services/alan/brain/domain_interview.py#DOMAIN_STAGE_IDS]] |
| Tool rule-out | [[src:backend/alan/services/alan/brain/domain_tool_ruleout.py]] |
| Acknowledgements | [[src:backend/alan/services/alan/brain/domain_ack_planner.py]], [[src:backend/alan/services/alan/brain/m4_v13_ack_planner.py]] |
| Guards | [[src:backend/alan/services/alan/brain/conversation_guard.py#find_repeated_answer]], `count_similar_questions`, `stay_on_case`, `one_ask`, `off_target_reask`, `followup_directive` |
| Bank | [[src:backend/alan/services/alan/brain/question_bank.py#bank_decision]], `build_bank_plan`, `clean_auto_bank` |
| Re-scorer | [[src:backend/alan/services/alan/brain/answer_rescorer.py#combine]] |
| Tuning | [[src:backend/alan/services/alan/brain/interview_tuning.py#resolve_interview_tuning]] |
| Domain scoring | [[src:backend/alan/services/alan/domain_scoring_pipeline.py]] (five-year rule only when the JD states a minimum, Round 2) |
| Opening line | `interview_format_line` — "Here's how this will go" |

The thinking filler: when a reply takes longer than 1.8 s, Alan says "Mm-hm." (`ALAN_THINKING_FILLER`, `ALAN_THINKING_FILLER_MS`); with the instant acknowledgement ([[ch:audio]]) the server drops its own acknowledgement for flagged turns (`ackDroppedClientAcknowledged`).

## H. End-to-end worked example

A vague candidate on the domain track, three turns:

1. Q: "Walk me through how you'd check that a Power BI report's totals are correct." A: "I always make sure the data is accurate." M4 parts: specificity general, completeness partial → score 3, focus verification. Depth 0, classification `insufficient` → planned level-1 branch exists → "Which specific check would you run first?"
2. A: "I'm not sure, I'd ask the data team." intent dont_know → recorded, `dontKnowAdvance`, next stage; no "you told me earlier".
3. Next stage question; A: same sentence as turn 1 → shingle overlap 0.9 ≥ 0.6 → `repeatedAnswerRedirect`: Alan names it and re-asks. If it happens again → `repeatedAnswerAdvance`.

In run 3, such vague candidates had 20–21 turns instead of 30–31 in run 1 {M}, and 0 of 5 proceeded.

## I. Architecture and design rationale

::: tcap engine_alts | Ways to drive an interview
| Design | Coverage guarantee | Adaptivity | Predictable time | Alan |
|---|---|---|---|---|
| Free-form chat with one big prompt {alt} | none | high | poor | no |
| Plan + planned branches + live writer + caps {impl} | high (plan + coverage) | medium-high | good | general/domain |
| Fixed question list, method follow-ups {impl} | exact | low-medium | very good | question bank |
| Deterministic phase machine + policy {impl} | exact | in code | very good | technical ([[ch:tech-engine]]) |

## J. Failure scenarios and edge cases

- **Live writer returns an unusable or duplicate follow-up** → dropped (`unusableDynamicFollowup`, `duplicateFollowup`) and the stage advances.
- **Planner placeholders** (`[TOOL n]`) in a branch → dynamic path instead.
- **Candidate says "no more questions"** → always closes (Round 4).
- **Candidate leaves after the sign-off** → completes and scores rather than abandoning (Round 4).
- **Interview ends early on a bank** → unanswered questions score 1 (worked example).

## K. Performance analysis

Measured: per-interview Alan turns {{fact:ds_turns}} (bank mode, Round 6); general-track Alan turns rose from 8–10 to 11–13 after the four-topic minimum (Round 3) — intended. Live judge latency per turn: {{fact:run3_judge_p50_domain}}, later {{fact:spec_judge}}. Reports ready 38–50 s after an interview in the Round 6c live re-run {M}.

## L. Testing and verification

`test_interview_quality.py`, `test_question_bank.py`, `test_domain_track_e2e.py`, `test_domain_scoring_pipeline_scenarios.py`, `test_domain_ack_and_payload.py`, `test_orchestrator_features.py`, `test_interview_tuning.py`, and the parity suite for the orchestrator (`test_parity_brain_orchestrator*.py`). Live checks: Round 6c re-ran five interviews and found 0 past-work probes on bank questions.

## M. Improvements and production considerations

{PROP} Re-ask on "partly answered" consistently on the general track (Model benchmark fix 1). {PROP} Add general-track examples to the judge prompt (fix 2c): the 8B agreed with hand labels 75 % on the general track vs 93 % on the domain track {S}.

## N. Common misconceptions

::: myth
**"More follow-ups find more truth."** Past a point they repeat themselves and depress scores through fatigue; caps and the evidence ledger exist for that reason.
:::

## O. Key takeaways

::: takeaway
1. A plan is executed stage by stage with per-stage and global follow-up caps.
2. Planned branches first, live follow-up writer second, always one ask.
3. Guards are pure functions with tests; each came from a measured failure.
4. Question banks: verbatim questions, method probes, mean score ≥ 3.3, band to 3.6.
5. Unanswered bank questions score 1; probes lift a score by at most 1.
:::

## P. Interview preparation

::: interview
**Q. How would you stop an LLM interviewer from asking the same question twice?** [[q:Q28]].

**Q. Design a question-bank interview product for 20 roles.** [[q:Q29]].
:::

## Q. Practical laboratory

::: lab Lab 11 — compute a bank verdict
1. Import `question_score` and `bank_decision` from `alan.services.alan.brain.question_bank`.
2. `question_score([(2.4, True), (4.2, False)])` → expect 3.4.
3. Build stages `[{"score": 4.0}, {"score": 3.4}, {"score": 4.4}, {"score": 2.6}, {"score": None}]` and call `bank_decision` → expect fail with mean 3.08 and "1 not reached" in the reason.
4. Remove the last stage → expect pass, borderline False (3.6 is not below 3.6).
:::
