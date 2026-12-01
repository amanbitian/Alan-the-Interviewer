---
id: state
num: 6
part: "Backend and data foundations"
title: "State machines, session state and answer continuation"
labels: "{impl} Session FSM with a forward-transition graph, persisted interview state, tech_state JSON, state snapshots, answer supersede with rollback, stale-session sweeper. {theory} Finite-state machines, event sourcing. {alt} Event-sourced state."
summary: "A session moves through an explicit forward-transition graph; illegal moves are rejected with 422. The interview's working memory is a persisted row (alan_interview_states) plus a tech_state JSON for coding interviews. Before each advance Alan snapshots the mutable columns, which lets a continued answer roll back the premature advance — but only the last exchange."
---

## A. Learning objectives

::: objectives
- Model a business process as a finite-state machine and enforce it in code.
- Explain why interview state is persisted on every turn and what that buys (resumption, review, rollback).
- Describe answer continuation precisely: when rollback is allowed and which rows it touches.
- Contrast snapshot-and-restore with event sourcing.
- Trace the technical interview's phase machine and its timers.
:::

## B. Prerequisite knowledge

[[ch:storage]] (transactions), [[ch:concurrency]] (locks). A **finite-state machine (FSM)** is a set of states, an initial state and a transition relation; at any time the system is in exactly one state.

## C. First-principles explanation

**Why make the lifecycle explicit.** A session is touched by many actors: the candidate's browser, worker threads, the stale-session sweeper, reviewers. If each actor sets `status` freely, impossible histories appear ("completed" then "in_progress"). An explicit transition graph turns each status change into a checked operation: `assert_transition(from, to)` raises `UnprocessableEntityError` for anything not in `FORWARD_TRANSITIONS`. The graph is *forward-only*: no edge returns to an earlier state, so status is monotone and easy to reason about. Terminal states (`completed`, `failed`, `abandoned`) have no outgoing edges.

**Persisted working memory.** An interviewer needs memory: which stage, how many follow-ups were used, which topics are denied, which question is open, what concerns arose. Alan stores this in `alan_interview_states` (one row per session) and, for the technical track, a JSON document in `tech_state`. Persisting after every turn gives three properties: (1) **resumption** — a page reload or server restart continues where it stopped; (2) **auditability** — reviewers can see why Alan asked what it asked; (3) **rollback** — the previous state can be restored.

**Snapshot-and-restore vs event sourcing.** Event sourcing stores every change as an immutable event and rebuilds state by replay; rollback = replay to an earlier point. Alan instead stores the *current* state plus a snapshot taken immediately before each advance (`alan_turn_state_snapshots`). Restoring writes the snapshot's columns back onto the row. This is cheaper and simpler, but only supports the rollbacks it was designed for — which is exactly one step back.

**The continuation problem.** A speech recogniser ends a turn when the speech "sounds" finished. Candidates pause to think. If the turn ends during a pause, the half-answer is submitted and Alan starts preparing the next question; when the candidate continues, Alan would talk over them. No silence threshold prevents this completely (the recogniser was *confident*, not uncertain). So Alan recovers *after* the fact: the browser keeps listening, and if the candidate resumes before Alan speaks, it re-submits the merged answer, and the server undoes the premature advance ([[fig:continuation_seq]]).

**The invariant.** A supersede may rewrite *only the last exchange*. Once anything exists after the question generated from the half-answer, the interview has moved on and rollback is refused. Refusal is never an error for the candidate: the merged answer is simply submitted as a new turn.

## D. Visual explanation

::: fig session_states

::: fig continuation_seq

::: fig tech_phases

## E. Mathematical foundations

An FSM is a tuple M = (S, s<sub>0</sub>, T, F) with states S, initial state s<sub>0</sub> = `created`, transitions T ⊆ S × S and terminal set F. Alan's graph is a **directed acyclic graph** apart from the self-loop "same status" (allowed by `assert_transition`). Acyclicity gives a bound on history length: any valid history visits each state at most once, so it has at most |S| = 10 states.

Supersede rule as a predicate over sequence numbers. Let q be the interviewer turn being answered, a = q.seq + 1 the half-answer, and m the maximum sequence in the session:

::: eq supersede
allowed ⇔ turn(q) is interviewer ∧ turn(a) is candidate ∧ m ≤ a + 1
:::

Example: q = 11, a = 12, generated question 13 → m = 13 ≤ 13 → allowed. If the candidate already answered 13 (m = 14) → refused.

## F. Algorithms and data structures

**Supersede (from `plan_answer_supersede` and `_supersede_previous_answer`).**

```text
recent = last 8 turns
plan = plan_answer_supersede(recent, q_id)            # pure function
if not plan.ok: audit("turn.continuation_not_applied", reason); submit normally
else in one transaction:
    delete plan.candidateTurn and its evaluation
    delete plan.generatedInterviewerTurn (if any)       # never played
    restore state row columns from the snapshot saved before that advance
merged = merge_continuation_transcript(previous_text, continuation_text)
advance(merged)
```

The snapshot covers every mutable column listed in `STATE_SNAPSHOT_FIELDS` (`stageIdx`, `stageState`, `pendingBranch`, `followupPerStage`, …; improved mode adds `ackState`). A dedicated test ("restores every mutable column") fails if someone adds a column to the entity but not to the list — a guard against silent drift. Complexity: O(1) rows; the pure planner is O(k) over k ≤ 8 recent turns.

**Tech phase machine.** `tech_state` holds `sectionIdx`, `phase`, timestamps (`sectionStartedAt`, `phaseStartedAt`, `lastAlanAt`, `lastCandidateAt`) and per-section state (clarifications asked, edge cases raised, approach and complexity stated, hints with level and trigger). Only `TechBrain.advance` and `TechBrain.tick` mutate it, both under the per-session lock; editor activity is stored in separate tables so typing never races the brain's state write.

## G. Actual repository implementation

::: excerpt backend/alan/services/alan/answer_continuation.py | 174-223 | moved on

| Concern | Symbol |
|---|---|
| Transition graph and check | [[src:backend/alan/services/alan/session_service.py#FORWARD_TRANSITIONS]], `assert_transition`, `is_terminal` |
| State row | [[src:backend/alan/models/alan/alan_interview_state.py#AlanInterviewState]] |
| Snapshot table | [[src:backend/alan/models/alan/alan_turn_state_snapshot.py]] |
| Snapshot fields | [[src:backend/alan/services/alan/answer_continuation.py#STATE_SNAPSHOT_FIELDS]] |
| Rollback | [[src:backend/alan/services/alan/orchestrator_service.py#_supersede_previous_answer]] |
| Tech state shape | [[src:backend/alan/tech/state.py#new_section_state]] |
| Stale sessions | [[src:backend/alan/services/alan/abandon_stale_sessions_service.py#STALE_IN_PROGRESS_MS]] (24 h) |
| Sign-off completes | `OrchestratorService.reached_sign_off` (Round 4: leaving after Alan's sign-off completes and scores the session) |

Browser side: `Room.tsx` passes `supersedesAnswerToTurnId` instead of `answersTurnId` for a continuation; the continuation listener reuses the answer's measured noise floor rather than re-calibrating after the filler sound (Round 8 review fix), because the candidate may already be talking.

## H. End-to-end worked example

Turn numbers in a domain interview:

| seq | role | text |
|---|---|---|
| 11 | interviewer | "How would you check the dashboard totals are right?" |
| 12 | candidate | "I'd reconcile them against the source table…" (pause 1.8 s, turn ends) |
| 13 | interviewer | "What would you do if they disagree?" — generated, TTS not yet played |

The candidate continues: "…and spot-check five accounts by hand." The browser sends merged text with `supersedesAnswerToTurnId = 11`. Planner: q = 11 interviewer ✓, a = 12 candidate ✓, m = 13 ≤ 13 ✓ → ok. The server deletes 12 (and its evaluation) and 13, restores the state snapshot saved before seq 12 was processed, and advances with "I'd reconcile them against the source table and spot-check five accounts by hand." The brain now sees a verification step and may move on instead of asking the follow-up that 13 contained.

## I. Architecture and design rationale

::: tcap state_alts | Ways to support "undo the last advance"
| Approach | Storage | Rollback depth | Complexity |
|---|---|---|---|
| Snapshot before each advance {impl} | one row per turn | 1 (by policy) | low |
| Event sourcing {alt} | every event | any | high (replay, projections) |
| Delay the advance until certain {alt} | none | n/a | adds latency to every turn |

The design note in `answer_continuation.py` explains the rejection of the third: "No turn-detection threshold prevents it — the model was confident, not uncertain — so the fix is to recover after the end, not to delay it."

## J. Failure scenarios and edge cases

- **Continuation after Alan already spoke**: the generated turn was played; the interview moved on (m > a + 1) → refused, audit event `turn.continuation_not_applied`, merged text submitted as a new answer.
- **Empty continuation** (noise transcribed to nothing): `merge_continuation_transcript` ignores empty halves.
- **Previous advance ended the interview**: no generated question to delete; only state is restored.
- **Session stuck in `in_progress` for 24 h**: the sweeper marks it abandoned.
- **Illegal status move from a bug**: 422 instead of corrupt history.

## K. Performance analysis

The rollback adds a few row deletes and one row update — milliseconds. Its benefit is measured in conversation quality rather than time: Round 8's live test reports that a 2.2 s pause followed by more speech was "merged, both rules, every run" {M}. The cost avoided is a wasted question and the candidate being interrupted.

## L. Testing and verification

`test_answer_continuation.py` and the parity test `test_parity_answer_continuation.py` (Python equals the TypeScript planner on generated cases), `test_session_orchestrator_scenarios.py` (lifecycle), `test_live_room_fixes.py`. The "restores every mutable column" test protects the snapshot field list.

## M. Improvements and production considerations

{PROP} Allow a configurable rollback window measured in time as well as sequence. {PROP} Store the effective challenge configuration with the session so a restored state is always interpreted with the same rules ([[ch:workflows]]).

## N. Common misconceptions

::: myth
**"A longer silence threshold fixes interruptions."** It trades interruptions for slow replies on every turn and still fails on long thinking pauses; recovery after the fact fixes the rare case without taxing the common one.
:::

## O. Key takeaways

::: takeaway
1. Status changes are checked against a forward-only transition graph.
2. Interview memory is a persisted row (plus tech_state JSON), saved every turn.
3. A snapshot before each advance enables a one-step rollback.
4. Supersede is allowed only for the last exchange (m ≤ a + 1).
5. Refused rollbacks degrade to normal submission, never to an error.
:::

## P. Interview preparation

::: interview
**Q. Why not event sourcing for interview state?** Only one-step undo is needed; snapshots give it with one table and no replay logic. Full comparison: [[q:Q14]].
:::

## Q. Practical laboratory

::: lab Lab 6 — exercise the supersede planner
1. In Python (from `backend`): build fake turns with `types.SimpleNamespace(id=..., role="interviewer"/"candidate", sequence_num=...)` for seq 11, 12, 13.
2. Call `plan_answer_supersede(turns, "q11")` → expect `ok: True` with candidate turn 12 and generated turn 13.
3. Add a candidate turn 14 → expect `ok: False` with reason "interview has moved on (latest turn #14, answer was #12)".
4. Verify against the predicate in [[eq:supersede]].
:::
