---
id: tech-engine
num: 12
part: "Interview engines"
title: "The technical interview engine: deterministic plans, policy, hints and problem selection"
labels: "{impl} TechPlanGenerator (deterministic, optional LLM polish), TechBrain phases, policy engine and tick, clarification fast path, hint ladder, adaptive main problem, role/topic-aware problem selection, problem pinning with versioned tests, coding round for spoken roles."
summary: "Alan Tech builds a complete plan in code from a problem bank in about a second. A phase machine drives each coding section; a pure policy engine decides when Alan speaks during coding (hints, time checks, idle check-ins). Most utterances are handled by fast paths; M4-tech only proposes actions that the policy allows. Problems are chosen by a lexicographic key over topic, role, difficulty and fit, and pinned per interview with a tests version."
---

## A. Learning objectives

::: objectives
- Explain why the technical track is mostly deterministic and where the model is still used.
- Trace a coding section through its phases and the policy's tick decisions.
- Compute "stuck minutes" and decide whether a hint is due.
- Rank problems with the lexicographic key and predict which problem a role and level get.
- Explain problem pinning and test versioning and the consistency bug they prevent.
:::

## B. Prerequisite knowledge

[[ch:state]] (phase machine), [[ch:llm-serving]] (live calls), [[ch:workflows]] (levels, topics, coding round). Lexicographic order: compare first elements; only on a tie look at the next.

## C. First-principles explanation

**Why deterministic.** A coding interview must be fair and comparable across candidates: same bar, same hint policy, same timing. Those are rules, and rules are best written as code. A model is good at natural conversation and at reading code, so it is used narrowly: optional wording polish of the plan (`ALAN_TECH_M1_LLM`, default off), live replies to free-form utterances (M4-tech, constrained to allowed actions), an optional background code observer (`ALAN_TECH_OBSERVER_LLM`, default on) and post-session scoring (M5-tech). The plan itself is built in code from the bank in about a second.

**Sections and phases.** A technical plan is a list of sections: intro, warm-up, coding, design, behavioural, technical discussion (optionally a recruiter question list), experience deep dive, candidate questions, close. Formats (`coding`, `coding_with_warmup`, `system_design`, `behavioral`, `tech_screen`, `full_loop`) choose the sections. Coding sections run the phase machine of [[fig:tech_phases]] with time budgets per phase.

**Speaking while the candidate codes.** In the quiet phases (code, test) Alan should mostly be silent but must notice when a candidate is stuck, running out of time or idle. The room sends a heartbeat about every five seconds; the policy's `tick` returns `None` almost always — which costs nothing — or one action. "Stuck" is computed in code from activity, not judged by the model, so hints are consistent: minutes since the last meaningful code change, newly passing test, stated approach, hint or phase start, plus bonuses for a failing-run streak, the observer's "stuck" flag and no stated approach.

**Fast paths.** Most utterances in a coding interview are clarifications ("can the array be empty?"). The bank stores an approved clarification table per problem; a lexical match answers in milliseconds. Cheap intent detection catches hint requests, "I'm done", "repeat that", "how am I doing?" (Alan never evaluates mid-interview) and "no more questions".

**Validated model actions.** For free-form utterances, M4-tech returns a JSON action, an utterance and signals (e.g. approach stated, complexity stated, edge cases). `_validate_m4` checks the action against `allowed_actions(section, phase)`, strips praise, checks for solution leakage and length, and falls back to a template on failure.

**Choosing problems.** The bank holds general problems (11 seeded classics + 18 topic problems) and 20 role-specific problems for six role families (backend, frontend, platform, data, ML, quant) — Round 9 and 11. Selection must respect: recruiter-chosen topics, the role, the target difficulty for the level, what the candidate saw before and fair rotation. A lexicographic sort key encodes the priority order ([[fig:problem_rank]]).

**Pinning.** A bank problem can be edited while an interview using it is in progress or before it is scored. Round 13 pins a snapshot of each problem and its tests version into the plan; tests are versioned (an edit adds a version), and runs, hidden tests, the observer and polishing use the pinned version. This is *snapshot isolation* applied at the application level.

## D. Visual explanation

::: fig tech_turn

::: fig hint_ladder

::: fig problem_rank

## E. Mathematical foundations

::: eq stuck
stuck = (now − max(last change, last progress run, approach, last hint, phase start)) + 0.5·min(3, failing streak) + 1·[observer stuck] + 0.5·[no approach]
:::

(minutes). Hint level ℓ = (hints used) + 1 is due when stuck ≥ θ<sub>ℓ</sub> with θ = (4, 3, 3, 2) and at least 2 minutes since the last hint; level 3 also when ≤ 10 minutes are left and stuck ≥ 1.5; level 4 only when ≤ 6 minutes are left, nothing works, and stuck ≥ 2.

::: example Worked example: is a hint due?
Phase started 6 min ago; last meaningful code change 3.5 min ago; two failing runs in a row; observer not stuck; approach stated; no hints yet. 25 minutes left.
stuck = 3.5 + 0.5·2 + 0 + 0 = 4.5 ≥ θ<sub>1</sub> = 4 → **level-1 nudge due**. If the approach had not been stated: 5.0. If the candidate had changed code 1 minute ago: 1 + 1 = 2.0 → no hint.
The level-1 penalty is 0; a later level-2 hint would subtract 0.25 from problem solving.
:::

**Adaptive main problem.** After a warm-up: solved with no hints in ≤ 70 % of its time → main problem one step harder (capped at the level's max); not solved or ≥ 2 hints → the level's minimum; otherwise unchanged. The candidate is still scored against the target level.

## F. Algorithms and data structures

**Problem ranking** (`choose_from_pool`): pinned ids first; then `sorted(pool, key=rank)` with an 11-element tuple: (topic tier, topic order, role tier, |difficulty − target|, family order, specificity, level listed?, section topic match?, −relevance, exposure count, SHA-1 tie). Complexity O(P log P) for P approved problems (≈ 50). Determinism: the tie-break is a hash of the interview seed and the problem id — stable for one interview, different across interviews, so rotation happens without randomness that would make tests flaky.

**Role inference** (`infer_role_families`): regex families scored 3 per title hit and 1 per JD hit; full-stack titles add both backend and frontend; a second family is kept only if its score ≥ max(2, top // 2).

::: trace Trace: "Senior Quant Developer", JD mentions order books and Python services
1. Assume {I} one quant keyword matches the title (+3) and one each of quant and backend match the JD (+1 each) → quant 4, backend 1. (The actual keyword lists are `ROLE_FAMILY_KEYWORDS` in `tech/profile.py`.)
2. Second family needs ≥ max(2, 4//2 = 2) → backend (1) dropped. Families = [quant].
3. Target level L5 (senior) → target difficulty 4 (LEVEL_DIFFICULTY).
4. Rank: no topics chosen → topic tier 0 for all; role tier 0 for quant problems within ±1 of 4 (vwap, max_drawdown, match_orders); then closest difficulty.
5. Log.md Round 9 records the live result: "Senior Quant default → L5 match_orders" {M}.
:::

**Relevance score**: distinct topic keywords in the JD counted twice and in the résumé once (`relevance`), used after difficulty so the bar stays the same for everyone.

## G. Actual repository implementation

::: excerpt backend/alan/tech/policy.py | 81-99 | failingRunStreak

| Concern | Symbol |
|---|---|
| Plan | [[src:backend/alan/tech/plan.py]] TechPlanGenerator (runs in the claim-extraction job slot) |
| Live loop | [[src:backend/alan/tech/brain.py#TechBrain]] `advance`, `tick`, `request_hint`, `_adapt_problem`, `_validate_m4` |
| Fast paths | [[src:backend/alan/tech/clarify.py]] |
| Policy | [[src:backend/alan/tech/policy.py#tick]], `allowed_actions`, `hint_due`, `stuck_minutes` |
| Constants | [[src:backend/alan/tech/constants.py#HINT_STUCK_MINUTES]], `PHASE_BUDGET_FRACTION`, `LEVEL_DIFFICULTY`, `CODING_TOPICS` |
| Bank | [[src:backend/alan/tech/problem_bank.py#choose_from_pool]], `pinned`, `ensure_tests_version` |
| Problems | [[src:backend/alan/tech/bank/coding.py]], [[src:backend/alan/tech/bank/role_coding.py]], [[src:backend/alan/tech/bank/topic_coding.py]], [[src:backend/alan/tech/bank/conversational.py]] |
| Role inference | [[src:backend/alan/tech/profile.py#infer_role_families]], `relevance` |
| Editor service | [[src:backend/alan/tech/workspace.py]] (debounced snapshots, visible runs, observer) |
| Coding round | [[src:backend/alan/services/alan/coding_round.py]] |
| Browser | [[src:frontend/src/pages/interview/TechWorkspace.tsx]] (snapshots 3 s after the last keystroke) |

Each role problem has hints, clarifications, follow-ups, tests and Python and JavaScript reference solutions; Round 9 and 11 state both references pass every test in the Docker sandbox, and the bank tests run them.

## H. End-to-end worked example

Platform Engineer, `tech_screen`, overall hard, interview easy (from [[ch:workflows]]): coding L5, spoken L3.

1. Plan (≈ 1 s, no model): intro, experience deep dive, coding (critical_path, L5 difficulty 4 within the platform family), candidate questions, close.
2. Coding section: problem statement spoken; candidate asks "Can the graph have cycles?" → clarification table match → approved answer in milliseconds.
3. Candidate types for 3 minutes; ticks return None. Then 4 minutes without a meaningful change and one failing run: stuck = 4 + 0.5 = 4.5 → level-1 nudge (template wording; `tech_hint` may reword it if `ALAN_TECH_HINT_LLM` is on).
4. Candidate runs visible tests: 2 of 3 pass; says "I'm done" → intent `done` with failing tests → one offer: "your last run passed 2 of 3 tests, want another look?" (Round 2).
5. Candidate declines → Alan skips extension questions and moves to complexity, then wrap.
6. After the interview the scoring job runs hidden tests on the pinned version ([[ch:sandbox]]).

## I. Architecture and design rationale

::: tcap tech_alts | Where to put the interview logic for coding rounds
| Design | Fairness | Latency | Flexibility | Alan |
|---|---|---|---|---|
| LLM-driven conversation {alt} | varies per run | model call per turn | high | no |
| Code-driven phases + policy, LLM for language {impl} | rule-equal | most turns without a model | medium | yes |
| Fully scripted bot {alt} | equal | none | low (cannot answer free text) | no |

## J. Failure scenarios and edge cases

- **M4-tech returns a disallowed action or leaks a solution** → template fallback (`_coding_fallback`).
- **A heartbeat arrives during an answer** → the tick is skipped while the candidate or Alan is speaking, while an advance is in flight (up to 120 s) or within 1.5 s after one finished (`_advance_recent`); state writes are under the per-session lock.
- **Candidate pastes a solution** → the snapshot records the paste for reviewers (TechWorkspace).
- **Bank edited mid-interview** → pinned snapshot and tests version keep the interview consistent.
- **Missing technical prompt** → whole session falls back to the general track (decided, Round 13).

## K. Performance analysis

Plans: "a tech session is ready in about a second (or one LLM call with the polish)" (plan.py docstring). Polling: `/tech/state` and activity reads optimised from 7.34/8.05 ms to 0.53/1.09 ms (synthetic) {M}. Live: most coding-section turns use fast paths or templates; no per-phase latency breakdown is recorded in the logs.

## L. Testing and verification

`test_tech_units.py`, `test_tech_e2e.py` (+ `tech_e2e_driver.py`), `test_tech_optimization.py`, `test_role_coding_bank.py` (131 tests incl. both references in the sandbox, a problem per family at every level, selection and inference), `test_topic_coding_bank.py`. Docker-dependent tests need Docker running (they were among the 20 baseline failures in log.md's first table before Docker was set up).

## M. Improvements and production considerations

{PROP} Calibrate hint thresholds on real timings per difficulty. {PROP} Store the clarification table hit rate to find problems with ambiguous statements. {PROP} Cross-process run limiter ([[ch:backend]]).

## N. Common misconceptions

::: myth
**"An LLM interviewer must decide when to give hints."** Alan computes "stuck" in code so two candidates in the same situation get the same help.
:::

## O. Key takeaways

::: takeaway
1. The technical plan is deterministic and built in about a second; the model polishes words, not structure.
2. Phases with time budgets; quiet phases speak only through the policy tick.
3. Stuck minutes = time since progress + bonuses; hint thresholds 4/3/3/2 minutes, penalties 0/0.25/0.75/1.5.
4. Problem choice = 11-key lexicographic sort; role families from title (×3) and JD (×1).
5. Problems and tests are pinned per interview (snapshot isolation in the application).
:::

## P. Interview preparation

::: interview
**Q. Design a hint policy that is fair across candidates.** [[q:Q30]].

**Q. Implement problem selection with topics, role and difficulty.** [[q:Q31]] (coding question).
:::

## Q. Practical laboratory

::: lab Lab 12 — predict a problem choice
1. Load the pool: `from alan.tech.problem_bank import list_problems, choose_from_pool`.
2. `choose_from_pool(list_problems(), {"type": "coding", "count": 1}, "L5", seed="x", exclude=set(), role_families=["quant"])`.
3. Expected: a quant problem near difficulty 4 (log.md: match_orders for Senior Quant).
4. Add `coding_topics=["dynamic_programming"]` → expect a DP problem first.
5. Troubleshooting: run against a seeded database (`scripts.seed`); an empty pool returns [].
:::
