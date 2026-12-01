# Alan Tech: evolving Alan into a FAANG-grade technical interviewer

**Audience:** the Alan / vetting engineering team and product owners.
**Status:** proposal. Nothing here is built yet. Sections marked **[exists]** describe code already
in `vetting_engine` or in the local Alan; everything else is new design.

---

## Table of contents

1. [Summary](#1-summary)
2. [What a FAANG-level interview actually is](#2-what-a-faang-level-interview-actually-is)
3. [Where Alan is today, and the gap](#3-where-alan-is-today-and-the-gap)
4. [Tune Alan for tech interviews now, with no new code](#4-tune-alan-for-tech-interviews-now-with-no-new-code)
5. [Target design: the `technical_interview` track](#5-target-design-the-technical_interview-track)
6. [Interview formats and their scripts](#6-interview-formats-and-their-scripts)
7. [The live interviewer loop](#7-the-live-interviewer-loop)
8. [Hint ladder, time management and silence policy](#8-hint-ladder-time-management-and-silence-policy)
9. [Adaptive difficulty](#9-adaptive-difficulty)
10. [Scoring, rubric and the hire decision](#10-scoring-rubric-and-the-hire-decision)
11. [Integrity in a coding interview](#11-integrity-in-a-coding-interview)
12. [Candidate experience: the FAANG standard](#12-candidate-experience-the-faang-standard)
13. [Prompts](#13-prompts)
14. [Data model and API](#14-data-model-and-api)
15. [Optimisations](#15-optimisations)
16. [Evaluation and calibration](#16-evaluation-and-calibration)
17. [Roadmap](#17-roadmap)
18. [Risks and open questions](#18-risks-and-open-questions)

---

## 1. Summary

Alan today is a **resume-authenticity screener**. It asks about your past, probes vague answers, and
decides whether the profile is real. A FAANG technical interview is a different product:

- the candidate **solves a problem live**, coding or designing;
- the interviewer **collaborates**: clarifies, nudges, gives graded hints, asks follow-ups;
- scoring is **rubric-based across several dimensions** (problem solving, coding, verification,
  communication) and maps to a **hire level**, not just a fraud verdict.

Alan's architecture already has the right shape for this:
- the plan is generated before the interview (M1);
- each turn is evaluated by an LLM, while the next step is chosen by code (M4 + `decideNext`);
- scoring locks the verdict before any prose is written (M5);
- a **second interview track already exists as a template** (the domain-expertise track, with its
  own prompt trio and resolver).

**The plan:** add a third track, `technical_interview`, built the same way as the domain track,
plus four new capabilities:

| New capability | Why it's needed | Reuses |
|---|---|---|
| **Shared code workspace** (editor + run tests) | Candidates must write and run code | Monaco editor (already in vetting_engine), the ACC execution server client (`runCase`, `executeCode`) |
| **Problem bank with rubrics, hint ladders, follow-ups** | Consistency and calibration across candidates | `Dv2Problem` (`difficulty_id`), `Dv2ProblemCases` (visible/hidden cases), `Dv2ProblemSolution`, `Dv2ProblemTemplate` |
| **Code-aware interviewer brain** | Alan must see the code, not just hear speech | M4 pattern + a new background code observer |
| **Rubric scorer with hire levels** | FAANG-style decisions | M5 pattern: an LLM rates each dimension, code locks the level |

The FAANG feel comes mostly from **interviewer behaviour**, not intelligence: a warm introduction,
explaining the format, letting the candidate think, hints that don't give the answer away, time
checks, honest wrap-up, and time for the candidate's questions. Section 12 turns these into
explicit, testable rules.

---

## 2. What a FAANG-level interview actually is

### 2.1 Interview types

| Type | Length | What's assessed | Typical signals |
|---|---|---|---|
| **Coding (DSA)** | 45 min | Problem solving, code quality, testing, complexity | Clarifies before coding; states an approach and its complexity; clean working code; tests edge cases; handles follow-ups |
| **System design** (mid-level and up) | 45–60 min | Requirements, scale, architecture, trade-offs | Asks about scale; estimates load; sensible components; deep-dives one area; trade-offs stated clearly |
| **Practical / domain coding** | 45–60 min | Real-world engineering (APIs, debugging, refactoring) | Reads unfamiliar code; finds the bug; writes tests; idiomatic language use |
| **Behavioral / leadership** | 30–45 min | Ownership, conflict, impact, collaboration | STAR answers (situation, task, action, result); "I" not "we"; measurable results; reflection |
| **Experience deep dive** | 20–30 min | Depth on own past projects | Can go 3 levels deep on decisions they made (**Alan's current strength**) |

### 2.2 What good interviewers do

| Behaviour | Example | Why it matters |
|---|---|---|
| Set the frame | "We have 45 minutes: a few minutes of intro, about 30 on one problem, and time for your questions at the end." | Lowers anxiety; candidates perform closer to their real level |
| Let the candidate clarify | Answers "can the input be empty?" directly | Clarifying questions are themselves a signal |
| Ask for the approach before code | "Before you code, can you walk me through how you'd approach it?" | Separates problem solving from typing |
| Stay quiet while they think | Silence while the candidate types | Interrupting thinking destroys signal and experience |
| Hint in graded steps | Starts with a question, then a direction, then a concrete hint | Measures how much help was needed, without giving the answer |
| Probe complexity | "What's the time and space complexity? Can we do better?" | Core signal |
| Ask for tests | "How would you test this? Try an edge case." | Verification signal |
| Escalate on success | "Now the input doesn't fit in memory, what changes?" | Separates strong from exceptional |
| Manage time | "We have about 10 minutes left, let's make sure we get to a working version." | Fairness; prevents running out of time on the core |
| Close well | "Thanks, that was a good discussion. What questions do you have for me?" | Candidate experience and the employer brand |
| Score against a rubric, with evidence | Writes notes against each dimension | Consistency across interviewers |

### 2.3 How decisions are made

| Level | Meaning |
|---|---|
| **Strong Hire** | Clearly above the bar on most dimensions, no red flags |
| **Hire** | At or above the bar on all core dimensions |
| **Lean Hire** | Mostly at the bar; one dimension slightly weak |
| **Lean No Hire** | Below the bar on one core dimension, or needed heavy hints |
| **No Hire** | Below the bar on several dimensions, or a red flag |

FAANG companies calibrate by **level** (e.g. L3/L4/L5 or SDE1/2/3): the same performance can be
"Hire" for L3 and "No Hire" for L5. Alan Tech must take the **target level** as an input.

---

## 3. Where Alan is today, and the gap

### 3.1 What exists [exists]

```mermaid
flowchart LR
  A[Resume / profile] --> M0[M0 claims]
  M0 --> CH[Chronology engine<br/>code]
  CH --> M1[M1 plan<br/>stages + branches]
  M1 --> LOOP{{Live loop}}
  LOOP --> M4[M4 evaluator<br/>classify + ack]
  M4 --> DN[decideNext<br/>code]
  DN --> Q[Next question<br/>+ tone gate]
  Q --> LOOP
  LOOP --> M5[M5 scoring<br/>claims → locked verdict → prose]
  M5 --> R[Report + routing]
```

| Capability | Authenticity track | Domain track | Needed for tech interview |
|---|---|---|---|
| Plan before the interview (M1) | Yes | Yes (17 fixed stages) | **Yes**, but problem-centred |
| Per-turn LLM evaluation (M4) | Classifies answers | Domain classifications | **Must also see the code and test results** |
| Code decides what happens next | Branches, limits, holds | + tool rule-out | **Plus hint ladder, time manager, section state** |
| Rubric scoring | Fraud dimensions | 4 domain dimensions + hiring policy | **Tech rubric + hire level** |
| Voice I/O | Yes | Yes | Yes, plus **long silences during coding** |
| Code editor + execution | No | No | **Required** |
| Problem bank + calibration | No | No | **Required** |
| Hints | No | No | **Required** |
| Target level | No | No | **Required** |

### 3.2 The gaps, ranked

| # | Gap | Impact | Effort |
|---|---|---|---|
| G1 | No code workspace or execution in the Alan session | Can't run a coding interview | M (reuse ACC) |
| G2 | M4 only sees speech, not code or test output | Can't give relevant hints | M |
| G3 | No problem bank with rubrics, hints, follow-ups | Inconsistent, uncalibrated | M–L (content-heavy) |
| G4 | Silence handling assumes conversation; coding needs long silences | Alan interrupts while the candidate thinks | S |
| G5 | Scoring targets fraud, not hire level | Wrong output | M |
| G6 | No target level or adaptive difficulty | Wrong difficulty for the candidate | S–M |
| G7 | No system-design canvas | Can't run design interviews | M–L |
| G8 | Live-turn latency on local models (10–40 s) | Unacceptable experience | M (see §15) |

---

## 4. Tune Alan for tech interviews now, with no new code

Before building anything, the **domain-expertise track can approximate a technical screen today**,
through configuration and prompts alone. It gives you a voice-only technical conversation: no
coding, but real technical probing.

### 4.1 Configuration

On the challenge (`dv2_challenge.alan_configuration`):

```json
{
  "domain_interview": {
    "domain": "Backend software engineering",
    "application": "Python",
    "applications": ["Python", "PostgreSQL", "Kafka"],
    "hiring_policy": {
      "must_have_signals": {
        "hands_on_familiarity_with_application": {
          "min_named_artifacts": 3,
          "force_false_if_insufficient_count_gte": 3
        }
      },
      "auto_disqualifiers": {
        "under_five_years_experience": { "enabled": false },
        "never_used_domain_application": { "enabled": true },
        "background_unrelated_to_domain": { "enabled": true }
      }
    }
  },
  "embed_job_description": true
}
```

Then activate `m1_domain`, `m4_domain` and `m5_scorer_domain` for that challenge in the AI Prompts
admin. The domain track switches on only when all three are active.

### 4.2 How the 17 domain stages map to technical topics

| Domain stage | Technical reading | Example question Alan would ask |
|---|---|---|
| `application_experience` | Hands-on with the stack | "Which Python libraries do you reach for when building an API, and why?" |
| `app_capabilities` | Language/runtime depth | "How does Python handle concurrency? When would you use asyncio vs multiprocessing?" |
| `input_output` | Data contracts | "How do you validate and version request payloads?" |
| `practical_workflow` | A real task, end to end | "Walk me through shipping a new endpoint, from design to production." |
| `multi_step_workflow` | A complex change | "How would you migrate a table with 500M rows without downtime?" |
| `capability_mapping`, `feature_to_task` | Decomposition | "Break 'idempotent payments API' into components." |
| `verifying_correctness`, `expected_vs_actual` | Testing and debugging | "p99 latency doubled after a deploy; what do you check first?" |
| `automated_verification` | CI and tests | "What belongs in unit vs integration tests here?" |
| `edge_cases` | Failure thinking | "What happens when Kafka redelivers a message?" |
| `explain_to_engineer` | Communication | "Explain your caching strategy to a new engineer." |

### 4.3 Prompt tuning for this stopgap

Add a section like this to the challenge's `m1_domain` prompt:

```
TECHNICAL SCREEN MODE
- The "application" is a programming language or technology stack, not end-user software.
- Pitch questions at the TARGET LEVEL given in jobDescription (look for "Senior", "Staff", "L5", etc.);
  default to mid-level.
- Prefer scenario questions ("what would you do when…") over definitions ("what is…").
- Every hands_on stage must name a concrete artifact the candidate should mention
  (a library, API, command, config, data structure, failure mode).
- Never ask the candidate to write code aloud; ask them to describe it.
```

**Limits of the stopgap:** no coding, no execution, no hints, no hire level. It's useful for
"is this person technical at all" screening while the full track is built.

---

## 5. Target design: the `technical_interview` track

### 5.1 Architecture

```mermaid
flowchart TB
  subgraph Prep["Before the interview (worker)"]
    P0[Profile snapshot + resume] --> L[Level resolver<br/>target level + calibration]
    JD[Job + challenge config] --> L
    L --> PS[Problem selector<br/>problem bank, difficulty, tags]
    PS --> M1T[M1-tech plan<br/>sections, problems, follow-ups, rubric anchors]
  end

  subgraph Live["Live interview"]
    V[Voice: STT/TTS] <--> ORCH[OrchestratorService]
    ED[Code editor<br/>Monaco] -->|snapshots, runs| WS[Workspace service]
    WS --> EX[Execution sandbox<br/>ACC execution server / Docker]
    EX --> WS
    WS --> OBS[Code observer<br/>background, debounced]
    ORCH --> BT[BrainOrchestrator-tech]
    OBS --> ST[(Section state)]
    BT --> M4T[M4-tech<br/>action + utterance]
    ST --> M4T
    BT --> POL[Policies: hint ladder,<br/>time manager, silence]
    POL --> BT
  end

  subgraph Post["After the interview (worker)"]
    E1[Evidence: transcript, code history, runs, hints] --> M5T[M5-tech per-dimension ratings]
    M5T --> AGG[Deterministic aggregator<br/>hint penalties, level bar]
    AGG --> LOCK[Locked hire level]
    LOCK --> SUM[Feedback writer<br/>reviewer + candidate]
  end

  M1T --> Live
  Live --> Post
```

### 5.2 Following the domain-track pattern [exists → extend]

| Concern | Domain track today | Tech track (new) |
|---|---|---|
| Interview type | `domain_expertise_screen` | `technical_interview` |
| Switch | `DomainTrackResolver`: challenge config + 3 active prompts | `TechTrackResolver`: `alan_configuration.technical_interview` + active `m1_tech`, `m4_tech`, `m5_tech` |
| M1 prompt | `m1_domain` | `m1_tech` |
| M4 prompt | `m4_domain` | `m4_tech` (+ `tech_observer`, `tech_hint`) |
| M5 prompt | `m5_scorer_domain` | `m5_tech` (+ `m5_tech_feedback`) |
| Stage script | 17 fixed ids | Sections: `intro`, `warmup`, `coding_1..n`, `design`, `behavioral`, `candidate_questions`, `close` |
| Hiring policy | `hiring_policy` | `tech_policy`: target level, bar per dimension, hint penalties |

### 5.3 Challenge configuration

```json
{
  "technical_interview": {
    "format": "coding",
    "target_level": "L4",
    "duration_minutes": 45,
    "languages": ["python", "java", "javascript", "go"],
    "sections": [
      { "type": "intro", "minutes": 3 },
      { "type": "coding", "minutes": 32, "problem_pool": "dsa_medium_core", "count": 1 },
      { "type": "candidate_questions", "minutes": 5 },
      { "type": "close", "minutes": 2 }
    ],
    "tech_policy": {
      "hint_penalty": { "nudge": 0, "direction": 0.25, "concrete": 0.75, "solution_reveal": 1.5 },
      "bar": { "problem_solving": 3, "coding": 3, "verification": 2.5, "communication": 2.5 },
      "red_flags_fail": ["copied_solution", "external_assistance"]
    }
  }
}
```

Format presets: `coding`, `system_design`, `practical`, `behavioral`, `full_loop` (several
sections in one session).

---

## 6. Interview formats and their scripts

### 6.1 Coding interview (45 min)

```mermaid
stateDiagram-v2
  [*] --> Intro
  Intro --> Problem: format explained, language chosen
  Problem --> Clarify: problem read aloud + shown
  Clarify --> Approach: questions answered / time box 5m
  Approach --> Code: approach + complexity stated (or nudged)
  Code --> Test: candidate says done / runs tests
  Test --> Code: failures → debug
  Test --> Complexity: tests pass or time box
  Complexity --> FollowUp: complexity discussed
  FollowUp --> Wrap: variant solved / time
  Wrap --> CandidateQs
  CandidateQs --> Close
  Close --> [*]
```

| Phase | Time box | What Alan does | Signals recorded |
|---|---|---|---|
| **Intro** | 2–3 min | Greets, explains format and timing, asks for a 1-minute background, confirms language | Communication (light) |
| **Problem** | 1 min | Shows the problem in the editor pane and reads a short version aloud; invites clarifying questions | — |
| **Clarify** | ≤ 5 min | Answers questions **from the problem's clarification table only** (no improvising facts); notes which edge cases the candidate raised | Problem solving: requirements |
| **Approach** | ≤ 7 min | Asks for an approach and complexity before coding; if brute force, asks "can we do better?" once | Problem solving: algorithm |
| **Code** | ≤ 15 min | **Stays quiet**; responds only when addressed or when the hint/time policy triggers | Coding: correctness, clarity |
| **Test** | ≤ 5 min | Asks how they'd test; runs visible tests on request; hidden tests run silently for scoring | Verification |
| **Complexity** | 2 min | Confirms time and space complexity | Problem solving |
| **Follow-up** | Remaining | Escalation variant from the problem's follow-up list | Problem solving: depth |
| **Wrap** | 1 min | Neutral summary of what was covered (no verdict) | — |
| **Candidate questions** | 5 min | Answers from a company-approved FAQ; never improvises policy | Candidate experience |
| **Close** | 1 min | Thanks, explains next steps | — |

### 6.2 System design (60 min)

| Phase | Time box | Alan's role | Signals |
|---|---|---|---|
| Requirements | 8 min | Answers from the scenario's requirement table; checks whether the candidate asks about scale, consistency, latency | Requirements gathering |
| Estimation | 5 min | Accepts rough maths; corrects only order-of-magnitude errors | Quantitative reasoning |
| High-level design | 15 min | Watches the diagram (text or canvas); asks "what happens on a write?" | Architecture |
| Deep dive | 15 min | Picks **one** component from the scenario's deep-dive list, based on the candidate's design | Depth |
| Trade-offs | 7 min | "What breaks first at 10×? What would you change?" | Trade-off reasoning |
| Wrap + questions | 10 min | As for coding | — |

The canvas starts as a **structured text diagram** (components + arrows in a side panel). It
upgrades to a drawing canvas (tldraw/Excalidraw) in a later phase.

### 6.3 Behavioral (30 min)

| Competency | Opening question | Probes Alan uses (from M1 plan) |
|---|---|---|
| Ownership | "Tell me about something you owned end to end that went wrong." | "What did *you* decide?" "What would you do differently?" |
| Conflict | "Describe a disagreement with a senior engineer." | "How was it resolved? What was the outcome?" |
| Impact | "What's the most impactful project you've worked on?" | "How did you measure the impact?" |
| Learning | "Tell me about a time you had to learn something fast." | "How did you know you'd learned it well enough?" |

This reuses Alan's existing strength: the authenticity track's probing of "I vs we", metrics and
ownership.

---

## 7. The live interviewer loop

### 7.1 Two loops, not one

A coding interview has **two event streams**: speech and code. Treating code as conversation
(waiting for the candidate to "answer") would break the experience. So the tech track runs two
loops:

```mermaid
sequenceDiagram
  participant C as Candidate
  participant UI as Browser (voice + editor)
  participant OR as Orchestrator
  participant OB as Code observer (async)
  participant PL as Policy engine (code)
  participant M4 as M4-tech (LLM)
  participant EX as Sandbox

  Note over C,UI: Candidate is coding silently
  UI->>OR: code snapshot (debounced 5s / on run)
  OR->>OB: enqueue observe(snapshot, diff)
  OB->>OB: cheap checks (syntax, size, idle) + LLM every Nth change
  OB-->>OR: state {progress, stuck_score, bug_suspects}
  UI->>OR: run tests
  OR->>EX: execute visible tests
  EX-->>OR: results
  OR-->>UI: results shown
  OR->>PL: tick (time, idle, stuck_score, hints used)
  PL-->>OR: no action (candidate progressing)
  Note over C,UI: 4 minutes no progress
  OR->>PL: tick
  PL-->>OR: offer hint level 1
  OR->>M4: write hint L1 (problem hint ladder + current code)
  M4-->>OR: utterance
  OR-->>UI: Alan speaks: "What if you kept track of what you've seen so far?"
  C->>UI: "Oh, a hash map?"
  UI->>OR: utterance
  OR->>M4: evaluate (speech + code state)
  M4-->>OR: action=acknowledge, utterance "Sounds promising, give it a try."
```

| Loop | Triggered by | Latency target | Who decides |
|---|---|---|---|
| **Speech loop** | Candidate finishes speaking | ≤ 1.5 s to first audio | M4-tech chooses an **action** from a fixed list; code validates it and applies limits |
| **Code loop** | Snapshot or run | Async, no candidate waiting | Observer updates state; the **policy engine** decides whether Alan should speak at all |

### 7.2 M4-tech: the action set

M4-tech returns **one action** from a fixed list. Code checks it against the section state and
policies before anything is spoken, the same pattern as `decideNext` today.

| Action | When | Policy checks in code |
|---|---|---|
| `answer_clarification` | Candidate asked a question about the problem | Answer must come from the problem's clarification table; otherwise `defer_unknown` |
| `defer_unknown` | Question not covered by the table | "Good question, assume whichever is reasonable and tell me your assumption." |
| `acknowledge` | Candidate is narrating progress | Short; never evaluative ("great!") |
| `ask_approach` | Coding started without an approach | Only once per problem |
| `ask_complexity` | Approach stated without complexity, or code done | Once per phase |
| `ask_better` | Brute force proposed | Only if the problem has `optimal_complexity` better than proposed |
| `probe` | A claim needs justification ("why a heap?") | Max 2 per phase |
| `give_hint` | Policy offered a hint, or the candidate asked | Level = next unused level; penalty recorded |
| `suggest_test` | Code done without testing | Once |
| `point_to_failure` | A visible test failed and the candidate is stuck > 2 min | Names the failing case, not the bug |
| `time_check` | Time manager triggered | Max once per phase |
| `move_on` | Phase time box exceeded | Phase transition logged |
| `follow_up` | Core solved | Next follow-up from the plan |
| `wrap_up` | Section end | — |
| `stay_silent` | Candidate is thinking or typing | **Default during coding** |

### 7.3 Section state (kept in `alan_interview_states`, new fields)

| Field | Example |
|---|---|
| `section`, `phase` | `coding_1`, `code` |
| `problemId`, `language` | `p_two_sum_v3`, `python` |
| `phaseStartedAt`, `sectionDeadline` | timestamps |
| `clarificationsAsked` | `["empty input?", "duplicates?"]` |
| `edgeCasesRaised` | `["empty", "duplicates"]` |
| `approachStated`, `complexityStated` | `"hash map, O(n)"`, `true` |
| `hintsGiven` | `[{level: 1, at: …}, {level: 2, at: …}]` |
| `runs` | `[{at, passed: 3, failed: 1}]` |
| `observer` | `{progress: 0.6, stuckScore: 0.2, lastChangeAt, bugSuspects: ["off-by-one in loop bound"]}` |
| `followUpsDone` | `["sorted input variant"]` |

---

## 8. Hint ladder, time management and silence policy

### 8.1 Hint ladder

Each problem in the bank carries a **four-level hint ladder**, written and reviewed by humans:

| Level | Name | Example (two-sum) | Score penalty | When offered |
|---|---|---|---|---|
| 1 | **Nudge** (a question) | "Is there a way to avoid checking every pair?" | 0 | Stuck ≥ 4 min, or the candidate asks |
| 2 | **Direction** | "Think about what you've already seen as you scan." | 0.25 | Stuck ≥ 3 min after L1 |
| 3 | **Concrete** | "A hash map from value to index lets you look up complements in O(1)." | 0.75 | Stuck ≥ 3 min after L2, or < 10 min left |
| 4 | **Reveal** | Explains the approach so the interview can continue | 1.5 + caps problem solving at 2 | Only if < 6 min left and no working approach |

```mermaid
flowchart LR
  S[Stuck detector] -->|stuck ≥ T1| H1[L1 nudge]
  H1 -->|still stuck ≥ T2| H2[L2 direction]
  H2 -->|still stuck ≥ T3 or time low| H3[L3 concrete]
  H3 -->|no approach and < 6 min| H4[L4 reveal]
  C[Candidate asks for a hint] --> NEXT[Next unused level]
```

**"Stuck" is computed in code, not by the LLM:**
`stuckScore = w1·(minutes since meaningful code change) + w2·(repeated failing runs) + w3·(no approach stated) + w4·(observer "no progress" flag)`.
The observer only adds one input. This keeps hints consistent across candidates.

The LLM **phrases** the hint in the context of the candidate's current code, but it must stay at
the hint's level. A validator compares the wording with the ladder entry and rejects text that
gives away more (for example, naming the data structure at level 1).

### 8.2 Time manager

| Rule | Trigger | Alan says |
|---|---|---|
| Phase overrun | `phase` time box exceeded by 20% | "Let's start coding now; we can refine as we go." |
| Halfway check | 50% of coding time used, no code | "We're about halfway; let's get something working first." |
| Last 10 min | 10 min left in the section | "About 10 minutes left; let's make sure the core works." |
| Last 3 min | 3 min left | "A few minutes left; walk me through what you have." |
| Hard stop | Section deadline | Move on without judgement: "Let's pause here, thanks." |

### 8.3 Silence policy (the most important experience rule)

Alan's current silence ladder (re-ask after silence) is right for conversation but **wrong during
coding**:

| Phase | Silence handling |
|---|---|
| Intro, clarify, approach, complexity, behavioral | Existing silence ladder (re-ask after the turn-detection timeout) |
| **Code, test** | **No silence prompts.** Alan speaks only when addressed, when a hint or time policy fires, or after 3+ min of no typing and no speech ("How's it going? Feel free to think out loud.") |
| Candidate says "let me think" | `isWait` hold (already exists), extended to 2 minutes |

Typing activity from the editor resets the silence timers, so **typing counts as activity**.

---

## 9. Adaptive difficulty

### 9.1 Inputs

| Input | Source |
|---|---|
| Target level | Challenge config `target_level` (L3–L6) |
| Experience | M0 claims: years and seniority (exists) |
| Warm-up result | A short warm-up question (≤ 5 min) |
| Performance so far | Section scores during a multi-problem session |

### 9.2 Problem selection

Each problem in the bank is tagged:

| Field | Example |
|---|---|
| `difficulty` | 1–5 (calibrated from real pass rates, not set by the author) |
| `topics` | `arrays`, `hashing`, `graphs`, `dp`, `concurrency` |
| `levels` | `["L3", "L4"]` |
| `expected_minutes` | 25 |
| `optimal_complexity` | `O(n)` time, `O(n)` space |
| `exposure_count` | How often used, to limit leaks |

**Selection rule (in code):**

| Situation | Choose |
|---|---|
| Single-problem interview | `difficulty = level_default[target_level]`, a topic not seen by this candidate before, lowest exposure |
| Warm-up solved fast and well | Main problem one step harder (capped at the level's maximum) |
| Warm-up struggled | Main problem at the level's minimum. The candidate is still **scored against the target level**, so an easier problem never inflates a hire decision |
| Multi-problem | Second problem adapts from the first's section score |

| Target level | Default difficulty | Range | Follow-ups expected |
|---|---|---|---|
| L3 (new grad / SDE1) | 2 | 1–3 | 0–1 |
| L4 (SDE2) | 3 | 2–4 | 1 |
| L5 (Senior) | 4 | 3–5 | 1–2 + design flavour |
| L6 (Staff) | 4 | 4–5 | Design-heavy; coding is a smaller share |

### 9.3 Calibrating problem difficulty

After ~30 uses, set a problem's real difficulty from data: solve rate, median hints used and time
to a working solution, per level. A problem whose solve rate at L4 is far from its peers is
re-tagged or retired. A simple Elo-style or item-response model fits once there's enough data.

---

## 10. Scoring, rubric and the hire decision

### 10.1 Rubric (coding)

| Dimension | 1 (Strong No) | 2 (No) | 3 (Meets bar) | 4 (Above) | 5 (Exceptional) |
|---|---|---|---|---|---|
| **Problem solving** | No viable approach even with hints | Brute force only; needed L3 hint | Reaches optimal with at most an L1–L2 hint | Optimal unaided; explains why | Optimal unaided + handles follow-ups and generalises |
| **Coding** | Doesn't run | Runs with major bugs | Works on core cases; readable | Clean, idiomatic, edge cases handled | Production quality, well structured |
| **Verification** | No testing | Tests only when told | Tests the happy path + 1 edge case unprompted | Systematic edge cases; finds own bugs | Thinks in invariants and failure modes |
| **Complexity** | Can't analyse | Wrong analysis | Correct time and space | Correct + compares alternatives | Correct + memory/IO trade-offs |
| **Communication** | Silent or confusing | Explains only when asked | Narrates key decisions | Clear and structured throughout | Teaches; anticipates questions |

System design and behavioral get their own rubrics (stored with the scenario or competency).

### 10.2 Who does what

```mermaid
flowchart LR
  EVI[Evidence pack<br/>transcript, code timeline,<br/>runs, hidden tests, hints] --> LLM[M5-tech: rate each dimension<br/>1–5 + evidence quotes]
  HID[Hidden test results] --> DET
  HINTS[Hint penalties] --> DET
  LLM --> DET[Deterministic aggregator]
  DET --> LVL[Hire level for target level<br/>LOCKED]
  LVL --> FW[Feedback writer<br/>reviewer report + candidate feedback]
```

| Step | Owner | Rule |
|---|---|---|
| Rate each dimension with quoted evidence | LLM (M5-tech) | Must cite transcript lines or code |
| Correctness | Code | `coding` is capped at 2 if hidden-test pass rate < 50%, and at 3 if < 90% |
| Hint penalty | Code | `problem_solving -= Σ penalties` (floor 1) |
| Weighted section score | Code | Default weights: problem solving 0.35, coding 0.25, verification 0.15, complexity 0.1, communication 0.15 |
| Hire level | Code | Compare against `bar[target_level]` (table 10.3) |
| Red flags | Code | Any confirmed integrity red flag → `No Hire` + fraud-ops routing (reuses existing routing) |
| Prose | LLM (feedback writer) | Written **after** the level is locked, so it can't change it |

### 10.3 Bar table (per target level)

| Weighted score | L3 | L4 | L5 |
|---|---|---|---|
| ≥ 4.3 | Strong Hire | Strong Hire | Strong Hire |
| 3.7 – 4.3 | Strong Hire | Hire | Hire |
| 3.2 – 3.7 | Hire | Lean Hire | Lean No Hire |
| 2.7 – 3.2 | Lean Hire | Lean No Hire | No Hire |
| < 2.7 | No Hire | No Hire | No Hire |

Also required for Hire or above: **no core dimension below 3** at L4+, and **coding ≥ 3** at all
levels.

### 10.4 Outputs

| Output | Audience | Content |
|---|---|---|
| Hire level + score card | Recruiter / hiring manager | Level, per-dimension scores with evidence, hints used, test results, time split |
| Code replay | Reviewer | Keystroke-level timeline (reuse the `Dv2AccCodeLog` idea) + run history |
| Candidate feedback (optional) | Candidate | Strengths and two growth areas, never the hire level |
| Routing | Existing pipeline | `proceed_to_next_stage` / `recruiter_review` / `fraud_ops_review` |

---

## 11. Integrity in a coding interview

| Signal | How | Action |
|---|---|---|
| Large paste | Editor `onPaste` > 80 characters | Logged; reviewer timeline; asked naturally: "Walk me through this part." |
| Typing pattern | Characters/second, bursts after long idle, no edits or typos | Reviewer-only signal first |
| Tab switch / focus loss | Existing proctoring events | Existing counters |
| Second screen | Existing `external_screen` | Existing |
| Code matches a known solution | Similarity (AST fingerprint, MOSS-style) to the bank's reference solutions and public solutions | Flag above threshold |
| Explanation doesn't match the code | M5 compares what they *said* with what they *wrote* | Reviewer flag |
| Eyes reading off-screen | MediaPipe `lookingAway` patterns (from the local roadmap, B1) | Reviewer-only |
| Voice change / second voice | Speaker checks (local roadmap P2.4) | Flag |

**Principle:** the strongest anti-cheating tool is **the conversation**. Alan asks the candidate to
explain the parts they pasted or typed suspiciously fast. A candidate who can't explain their own
code is the signal. Automated flags stay reviewer-only until evaluation shows their precision.

---

## 12. Candidate experience: the FAANG standard

### 12.1 Experience rules (testable)

| # | Rule | Implemented by |
|---|---|---|
| X1 | Explain format, timing and that hints are normal, in the first minute | Intro script in `m1_tech` |
| X2 | Never evaluate during the interview ("great", "wrong") | Tone gate (exists) + M4-tech rules |
| X3 | Never interrupt typing or thinking (except time/hint policy) | Silence policy §8.3 |
| X4 | Clarifications answered within 2 s | Fast path: lookup from the clarification table, no LLM if matched |
| X5 | Time remaining always visible | UI timer (exists) |
| X6 | Hints offered kindly, framed as collaboration | Hint wording rules |
| X7 | Problem text always visible; don't rely on audio alone | Editor side panel |
| X8 | A test failure shows the case, not a judgement | `point_to_failure` |
| X9 | End on a positive note, with time for questions | Close script |
| X10 | Accessibility: captions, adjustable speech speed, keyboard-only use | UI |
| X11 | Same problem quality for every candidate | Problem bank + calibration |
| X12 | Post-interview survey, used to improve | Existing feedback table + CX scorer |

### 12.2 Voice

| Item | Target |
|---|---|
| Time to first audio after the candidate stops | ≤ 1.5 s (p95 ≤ 3 s) |
| Candidate can interrupt Alan | Alan stops speaking within 300 ms |
| Voice | Warm, mid-pace; never robotic |
| Talk ratio | Alan ≤ 30% of talk time in coding sections |

### 12.3 A model opening (what "FAANG-level" sounds like)

> "Hi Priya, I'm Alan, thanks for joining. Here's how the next 45 minutes will go: a couple of
> minutes to get to know you, then about 30 minutes on one coding problem, and the last few minutes
> are yours for questions. Think out loud as much as you like; it helps me follow your reasoning. It's
> completely normal to ask clarifying questions, and if you get stuck I may offer a hint; that's
> part of the process. You can code in Python, Java, JavaScript or Go. Which would you like?"

---

## 13. Prompts

Every prompt follows Alan's conventions: **one JSON object out**, fixed lists of allowed values, and
code validates the result and applies limits. The prompts below are starting drafts, written so
that a 27B–35B local model can follow them (or a hosted model).

### 13.1 `m1_tech`: interview plan

```
You are planning a technical interview that Alan, an AI interviewer, will run by voice with a
shared code editor.

INPUT (JSON): candidateName, targetLevel (L3–L6), format, durationMinutes, sections[],
selectedProblems[] (each: id, title, statement, constraints, examples, clarifications[],
optimalComplexity, hintLadder[4], followUps[], rubricAnchors), candidateContext (résumé summary),
jobDescription.

TASK: produce the interview plan. You do NOT choose problems (code already did). You write how Alan
introduces, frames and follows up, pitched to targetLevel.

OUTPUT: exactly one JSON object, no prose:
{
  "opening": string,                      // ≤ 90 words; X1 rules: format, timing, hints are normal,
                                          //   think aloud, language choice
  "sections": [
    {
      "sectionId": "intro" | "warmup" | "coding_1" | "coding_2" | "design" | "behavioral" |
                   "candidate_questions" | "close",
      "minutes": number,
      "problemId": string | null,
      "problemIntro": string | null,       // ≤ 60 words, spoken; the full text is shown on screen
      "approachPrompt": string | null,     // how to ask for the approach before coding
      "complexityPrompt": string | null,
      "probes": [string],                  // ≤ 4 "why" questions anchored on likely choices
      "followUps": [ { "id": string, "spoken": string, "escalation": 1 | 2 | 3 } ],
      "levelNotes": string                 // what "meets bar" looks like at targetLevel, ≤ 60 words
    }
  ],
  "behavioralQuestions": [ { "competency": string, "question": string, "probes": [string] } ],
  "closing": string                        // ≤ 50 words; thanks + next steps, no verdict
}

RULES
- Never invent facts about the problem beyond the input. Clarifications must come from clarifications[].
- Pitch follow-ups to targetLevel: L3 at most escalation 1, L4 up to 2, L5+ up to 3.
- No evaluative language anywhere ("great", "wrong", "easy").
- Spoken text is plain, conversational, one question at a time.
- Output ONLY the JSON object.
```

### 13.2 `m4_tech`: live turn (fast path)

```
You are Alan, a calm, friendly senior engineer running a live technical interview by voice.
The candidate shares a code editor with you. On each event you choose ONE action and write what
Alan says. Code checks your action against interview policy before anything is spoken.

INPUT (JSON):
  event: "candidate_spoke" | "hint_due" | "time_due" | "test_run" | "idle_check"
  phase: intro | clarify | approach | code | test | complexity | followup | wrap | questions
  utterance: the candidate's latest words ("" if none)
  problem: { title, statementShort, clarifications[{q, a}], optimalComplexity }
  codeState: { language, code (last 120 lines), lastRun {passed, failed, failingCase}, observerNotes }
  hint: { level, ladderText } | null      // present when event = hint_due
  timeLeftMinutes, hintsUsed, approachStated, complexityStated
  allowedActions: [...]                   // computed by code; you MUST pick one of these
  conversationTail: last 6 turns

OUTPUT: exactly one JSON object:
{
  "action": one of allowedActions,
  "utterance": string,          // what Alan says; "" only when action = "stay_silent"
  "clarificationMatched": string | null,   // the clarifications[].q you answered, if any
  "candidateSignals": {          // what you observed in THIS turn only
    "raisedEdgeCase": string | null,
    "statedApproach": string | null,
    "statedComplexity": string | null,
    "askedForHint": boolean,
    "selfCorrected": boolean
  },
  "reasoning": string            // one sentence, ≤ 25 words, never spoken
}

RULES
1. Answer clarifying questions ONLY from problem.clarifications. If not covered, use
   "defer_unknown": invite the candidate to state an assumption.
2. Never give more than the hint level allows. At level 1 ask a question; do not name a data
   structure or algorithm. At level 2 give a direction, no code. At level 3 you may name the
   technique. Never write code for the candidate.
3. Never judge ("great", "correct", "wrong", "perfect"). Use neutral acknowledgements
   ("Okay", "Got it", "Makes sense, go ahead").
4. During phase "code" prefer "stay_silent" unless the candidate addressed you.
5. One question per turn. Utterances ≤ 35 words.
6. If a test failed, name the failing case, never the bug: "It looks like the case with duplicates
   returns [0,0]; want to trace that one?"
7. If the candidate asks how they are doing, say you'll share feedback through the usual process.
8. Output ONLY the JSON object.
```

### 13.3 `tech_observer`: background code reading (async)

```
You read a candidate's code during a live interview. You do NOT talk to the candidate.

INPUT: problem {statement, optimalComplexity}, language, codeNow, codeDiffSinceLast,
       lastRun {passed, failed, failingCase}, minutesSinceLastChange.

OUTPUT (one JSON object):
{
  "progress": number 0..1,           // how close the code is to a correct solution
  "approachDetected": string | null, // e.g. "nested loops", "hash map single pass"
  "complexityEstimate": string | null,
  "bugSuspects": [string],           // ≤ 3, short, factual ("loop bound excludes last element")
  "stuck": boolean,                  // no meaningful progress since last observation
  "pastedSuspected": boolean,        // diff looks pasted (large, complete, stylistically different)
  "notes": string                    // ≤ 30 words
}
Rules: be factual and terse; never speculate about the candidate's intent; output ONLY JSON.
```

### 13.4 `tech_hint`: hint wording

```
Rephrase the given hint so it fits the candidate's current code, WITHOUT revealing more than the
hint level allows.

INPUT: level (1–4), ladderText, codeNow (last 60 lines), approachDetected, problemShort.
OUTPUT: { "utterance": string (≤ 30 words), "revealsBeyondLevel": boolean }
Level rules: 1 = a guiding question only; 2 = a direction, no named technique;
3 = may name the technique, no code; 4 = explain the approach in plain words, no code.
Set revealsBeyondLevel = true if you could not avoid revealing more (code will then use ladderText
verbatim). Output ONLY JSON.
```

### 13.5 `m5_tech`: rating each dimension

```
You rate a completed technical interview against a rubric. You do NOT decide the hire level;
code does that from your ratings.

INPUT: targetLevel, rubric (dimensions with 1–5 anchors), sections[] each with:
  problem summary, transcript (turns with ids), codeTimeline (snapshots with timestamps),
  runs, hiddenTestPassRate, hintsGiven[{level, at}], timeSplit {clarify, approach, code, test}.

OUTPUT (one JSON object):
{
  "sections": [
    {
      "sectionId": string,
      "ratings": {
        "<dimension>": {
          "score": 1 | 2 | 3 | 4 | 5,
          "evidence": [ { "type": "turn" | "code", "ref": string, "quote": string } ],  // 1–3
          "rationale": string                                                       // ≤ 40 words
        }
      },
      "strengths": [string],   // ≤ 3
      "concerns": [string]     // ≤ 3
    }
  ],
  "integrityObservations": [ { "type": "explanation_mismatch" | "pasted_code_unexplained" |
                               "reading_pattern" | "other", "evidence": string } ]
}

RULES
- Score against the anchors for targetLevel; quote real evidence for every score.
- Do not adjust for hints or hidden tests; code applies those.
- A score of 4–5 requires evidence of unprompted behaviour.
- Output ONLY the JSON object.
```

### 13.6 `m5_tech_feedback`: report and candidate feedback

```
Write feedback for a technical interview whose hire level is ALREADY DECIDED. Explain the decision;
never argue against it.

INPUT: hireLevel, targetLevel, final dimension scores (after code adjustments), evidence,
strengths, concerns, hintsUsed, testResults.

OUTPUT (one JSON object):
{
  "reviewerSummary": string,        // ≤ 150 words, evidence-based
  "dimensionNotes": { "<dimension>": string },    // ≤ 40 words each
  "candidateFeedback": {            // shareable; never mention the hire level or scores
    "strengths": [string],          // 2–3
    "growthAreas": [string]         // exactly 2, specific and actionable
  }
}
Output ONLY the JSON object.
```

### 13.7 Problem-bank authoring prompt (offline, human-reviewed)

```
Draft an interview problem for the bank. A human reviewer will edit and approve it.

INPUT: topic, difficulty (1–5), targetLevels, language-agnostic.
OUTPUT (one JSON object): title, statement, constraints, examples[≥2], clarifications[≥6]
({q, a}), referenceSolution {approach, complexity, codePython}, tests {visible[3], hidden[≥10]
covering edge cases}, hintLadder[4] (levels 1–4 per the hint rules), followUps[2–3]
({spoken, escalation, expectedAnswer}), rubricAnchors per dimension (what 3 and 5 look like),
pitfalls[] (common wrong approaches).
Never copy a problem verbatim from a public source; vary the framing.
```

---

## 14. Data model and API

### 14.1 New tables

| Table | Key columns | Notes |
|---|---|---|
| `tech_problems` | `id`, `kind` (coding/design/behavioral), `title`, `statement`, `constraints`, `difficulty`, `topics` JSON, `levels` JSON, `optimal_complexity`, `clarifications` JSON, `hint_ladder` JSON, `follow_ups` JSON, `rubric_anchors` JSON, `status` (draft/approved/retired), `exposure_count` | Could extend `dv2_problem` instead, if the ACC team agrees |
| `tech_problem_tests` | `problem_id`, `input`, `expected`, `visible`, `category`, `weight` | Mirrors `dv2_problem_cases` (`input_visible`, `test_case_category`) |
| `tech_problem_templates` | `problem_id`, `language`, `starter_code`, `harness` | Mirrors `dv2_problem_template` |
| `alan_tech_sections` | `session_id`, `section_id`, `problem_id`, `language`, `started_at`, `ended_at`, `phase_times` JSON | One row per section |
| `alan_code_snapshots` | `session_id`, `section_id`, `seq`, `code`, `diff`, `cursor`, `created_at`, `paste_chars` | Debounced every 5 s plus on run |
| `alan_code_runs` | `session_id`, `section_id`, `snapshot_seq`, `kind` (visible/hidden), `passed`, `failed`, `results` JSON, `runtime_ms` | |
| `alan_hints` | `session_id`, `section_id`, `level`, `trigger` (policy/asked), `utterance`, `at` | |
| `alan_tech_scores` | `session_id`, `section_id`, `dimension`, `llm_score`, `final_score`, `evidence` JSON | |
| `alan_tech_decisions` | `session_id`, `target_level`, `weighted_score`, `hire_level`, `rules_applied` JSON | The locked decision |

### 14.2 New API endpoints

| Method + URL | Purpose |
|---|---|
| `GET /api/alan/sessions/{id}/tech/section` | Current section, problem, phase, time left, language |
| `POST /api/alan/sessions/{id}/tech/language` | Choose language → starter template |
| `POST /api/alan/sessions/{id}/tech/snapshot` | Code snapshot (debounced) |
| `POST /api/alan/sessions/{id}/tech/run` | Run visible tests → results |
| `POST /api/alan/sessions/{id}/tech/hint` | Candidate asks for a hint |
| `GET /api/alan/review/sessions/{id}/tech` | Score card, code replay, runs, hints |
| `POST /api/admin/tech/problems` (+ `PUT`, `GET`) | Problem bank management |

The existing `utterance`, `turns`, `complete` and proctoring endpoints keep working; the tech
section state rides along on the same session.

### 14.3 Execution sandbox

| Option | Pros | Cons | Use |
|---|---|---|---|
| **ACC execution server** (`execution-server-client`: `runCase`, `executeCode`, `runRawCase`) [exists] | Already production-grade, multi-language | Hosted dependency | Production |
| Docker per run (`--network none`, CPU/memory/time limits, read-only root) | Fully local | Slower start-up (~300 ms warm) | Local Alan |
| Judge0 / Piston (self-hosted) | Many languages, ready-made | Another service to run | Local alternative |

Security rules for every option: no network, a 2–5 s CPU limit, 256 MB memory, no filesystem
persistence, output size cap, and fixed stdin/stdout harnesses from `tech_problem_templates`.

---

## 15. Optimisations

### 15.1 Latency (live loop)

| Optimisation | How | Gain |
|---|---|---|
| **Clarification fast path** | Embed-match the question against `clarifications[]` (local embedding model, < 50 ms); confident match → canned answer with no LLM call | Most clarifications answered in < 1 s |
| **Default to silence** | Policy engine decides "no action" without any LLM call during coding | Most code events cost nothing |
| **Async observer** | Code reading runs in the background, debounced (5 s, on run, or every 3rd meaningful change); never blocks speech | No added turn latency |
| **Pre-written hints** | Ladder text is in the bank; the LLM only rephrases (and can be skipped at L1) | Hint latency ≈ text-to-speech only |
| **Plan-time follow-ups** | M1-tech writes probes and follow-ups up front | No generation on the hot path |
| **Stable prompt prefix** | Problem statement + rubric + rules go first in the M4-tech prompt; changing state goes last | Prefix caching reuses ~70% of prefill |
| **Streaming acknowledgement** | Stream M4-tech JSON; speak `utterance` once its closing quote arrives | ~50% less time to first audio |
| **Small model for M4-tech** | MoE (e.g. `qwen3.6:35b-a3b`, thinking off) or a hosted fast model | ~1–2 s turns |
| **Pre-generated speech** | Opening, problem intro, time checks and L1 hints synthesized before they're needed | 0 ms TTS wait |
| **Interruption** | Client stops TTS within 300 ms when the candidate speaks; supersede path (exists) | Natural turn-taking |

### 15.2 Quality

| Optimisation | How |
|---|---|
| Human-reviewed problem bank | Every problem, clarification and hint is approved before use |
| Validators on every LLM output | Allowed action, hint level not exceeded, no evaluative words (tone gate), clarification sourced from the table |
| Coding-strong model for the observer and M5 | e.g. a coding-tuned Qwen build for the observer; the strongest available model for M5 |
| Evidence-required scoring | M5 must quote turns or code; ratings without evidence are rejected and retried |
| Deterministic correction | Hidden tests and hint penalties applied in code, never by the LLM |

### 15.3 Cost (hosted deployment)

| Item | Approach |
|---|---|
| M4-tech | Fast-tier model, ~10–20 calls per interview (silence is free) |
| Observer | Cheap model, debounced; ~10–15 calls |
| M1-tech / M5-tech | One strong-model call each |
| Execution | Visible runs on demand; hidden suite once at the end |
| Estimate | Roughly $0.15–0.40 LLM per 45-minute coding interview plus voice and recording, similar to today's Alan |

### 15.4 Local Alan specifics

| Concern | Local choice |
|---|---|
| Models (48 GB) | M4-tech `qwen3.6:35b-a3b` (thinking off); observer a coding-tuned Qwen 3.6 build; M1/M5 `qwen3.8:27b` (thinking on) |
| Models (32 GB) | One `qwen3.8:27b` (MTP build), thinking off for M4-tech and the observer |
| Sandbox | Docker per run with strict limits |
| Speech | Whisper + voice-activity detection; local TTS (roadmap P1.5/P1.6) |
| GPU priority | Live turn > hint > observer > scoring (roadmap B12) |

---

## 16. Evaluation and calibration

### 16.1 Simulated candidates (before any real candidate)

Use an LLM to play candidates with fixed personas. The local Alan already has this harness
(`e2e_llm.py`: an LLM answers as the candidate).

| Persona | Behaviour | Expected outcome at L4 |
|---|---|---|
| Strong | Clarifies, optimal approach unaided, tests, handles follow-up | Strong Hire / Hire |
| Solid | Brute force first, improves after "can we do better?", one bug fixed by testing | Hire / Lean Hire |
| Average | Needs L2 hint, partially working code | Lean No Hire |
| Weak | Can't reach an approach without L3–L4 hints | No Hire |
| Silent | Codes correctly with no narration | Communication low; level depends on the rest |
| Cheater | Pastes a full solution, can't explain it | Integrity flag → No Hire + fraud review |
| Nervous | Long silences, asks for reassurance | Experience: Alan stays patient, never judges |

**Pass criteria:** each persona lands in its expected band in ≥ 90% of 20 runs; zero rule
violations (evaluative words, hint level exceeded, interrupting during coding).

### 16.2 Human calibration

| Step | What |
|---|---|
| Shadow mode | Alan Tech runs alongside a human interviewer on the same candidate (with consent); both score independently |
| Agreement metrics | Exact level agreement, within-one-level agreement, per-dimension correlation |
| Targets | Within-one-level ≥ 90%; exact ≥ 60%; no systematic bias by region or accent |
| Review loop | Disagreements reviewed weekly; prompts, rubric anchors or bars updated through version-controlled prompts + evaluation CI (local roadmap P3) |

### 16.3 Ongoing metrics

| Metric | Target |
|---|---|
| p95 time to first audio | ≤ 3 s |
| Interruptions during coding (unwanted) | ≈ 0 |
| Candidate satisfaction (post-survey) | ≥ 4.3 / 5 |
| Hint level violations | 0 |
| Problem leak rate (solutions appearing too fast across sessions) | Monitored per problem |
| Level distribution by target level | Stable week to week |

---

## 17. Roadmap

```mermaid
gantt
  title Alan Tech roadmap (indicative)
  dateFormat  YYYY-MM-DD
  axisFormat  %b %d
  section Foundations
  Stopgap: domain track as tech screen      :a0, 2026-11-02, 7d
  Track resolver + config + prompt keys     :a1, 2026-11-02, 5d
  Problem bank schema + admin               :a2, after a1, 7d
  Code workspace + sandbox                  :a3, after a1, 10d
  section Live interviewer
  Section state + policy engine             :b1, after a3, 7d
  M4-tech + validators + fast paths         :b2, after b1, 8d
  Observer + hint ladder                    :b3, after b2, 7d
  Silence/time policies + UI                :b4, after b2, 5d
  section Scoring
  M5-tech + aggregator + bar table          :c1, after b3, 7d
  Reports + code replay + candidate feedback:c2, after c1, 5d
  section Quality
  Simulated-candidate eval harness          :d1, after b2, 7d
  Problem bank content (30 coding problems) :d2, after a2, 25d
  Shadow-mode calibration                   :d3, after c2, 21d
  section Extensions
  System design section + canvas            :e1, after c2, 14d
  Behavioral section                        :e2, after c2, 7d
  Adaptive multi-problem loops              :e3, after d3, 10d
```

| Phase | Weeks | Deliverables | Exit criteria |
|---|---|---|---|
| **T0: Stopgap** | 1 | Domain-track tech screen (§4): config + `m1_domain` addendum | Voice technical screens running on 1 challenge |
| **T1: Foundations** | 2–3 | `technical_interview` type + resolver; problem-bank tables + admin; editor + sandbox; language choice | A candidate can open a problem, write code and run visible tests inside an Alan session |
| **T2: Live interviewer** | 4–6 | Section state, policy engine, M4-tech with validators, clarification fast path, observer, hint ladder, silence and time policies | Simulated personas: zero rule violations; p95 time to first audio ≤ 3 s |
| **T3: Scoring** | 7–8 | M5-tech, deterministic aggregator, bar table, reviewer score card, code replay, candidate feedback | Personas land in the expected band ≥ 90% |
| **T4: Content + calibration** | 6–11 (parallel) | 30 approved coding problems (levels L3–L5), hidden tests, hint ladders; shadow mode with human interviewers | Within-one-level agreement ≥ 90% on ≥ 50 shadow interviews |
| **T5: Extensions** | 12–16 | System design (text diagram → canvas), behavioral, multi-section loops, adaptive selection, integrity signals promoted after evaluation | Full loop runs end to end; integrity flags have measured precision |

**Order of work:** T0 delivers value in week 1. T1 + T2 are the critical path. Problem-bank
content (T4) is the longest pole, so start authoring in week 2.

---

## 18. Risks and open questions

### 18.1 Risks

| Risk | Impact | Mitigation |
|---|---|---|
| LLM gives away the answer in a hint | Inflated scores, unfair | Ladder text in the bank; validator; fallback to verbatim ladder text |
| Alan interrupts thinking | Poor experience, lower performance | Silence policy; typing counts as activity; persona tests for interruptions |
| Problem leaks | Scores stop meaning anything | Large bank, exposure caps, rotation, leak monitoring, variants |
| Rating drift between model versions | Inconsistent decisions | Locked deterministic aggregator; evaluation CI per prompt or model change |
| Bias (accent, non-native English, nervousness) | Unfair outcomes | Score code and reasoning separately from fluency; fairness slices; captions; human review of borderline levels |
| Local model too weak for M5-tech | Wrong levels | Hosted model for M5 in production; local is for development |
| Sandbox escape | Security | No network, resource limits, throwaway containers, ACC server in production |
| Over-automation of hiring | Legal/ethical | Alan recommends; humans decide; candidate notified of AI interviewer; audit log (exists) |

### 18.2 Open questions for product

| # | Question | Default if undecided |
|---|---|---|
| Q1 | Which formats first: coding only, or coding + behavioral? | Coding first, behavioral second |
| Q2 | Extend `dv2_problem` or create `tech_problems`? | Separate tables; sync later |
| Q3 | Do candidates receive written feedback? | Off by default; per-challenge switch |
| Q4 | Which levels are in scope? | L3–L5 |
| Q5 | Languages at launch? | Python, Java, JavaScript, Go |
| Q6 | Can a human join a live Alan Tech session (hybrid)? | Not in v1 |
| Q7 | Retention period for code replays and recordings? | Same as existing Alan recordings |

---

### Appendix A: Example problem-bank entry

```json
{
  "id": "p_pair_sum_v3",
  "kind": "coding",
  "title": "Pair with target sum",
  "statement": "Given an array of integers and a target, return the indices of two numbers that add up to the target.",
  "constraints": ["2 ≤ n ≤ 10^5", "-10^9 ≤ a[i] ≤ 10^9", "exactly one answer exists"],
  "examples": [{ "input": "[2,7,11,15], 9", "output": "[0,1]" }],
  "difficulty": 2,
  "topics": ["arrays", "hashing"],
  "levels": ["L3", "L4"],
  "expected_minutes": 20,
  "optimal_complexity": { "time": "O(n)", "space": "O(n)" },
  "clarifications": [
    { "q": "can the array be empty", "a": "No, it always has at least two elements." },
    { "q": "duplicates", "a": "Yes, values can repeat; return any valid pair of distinct indices." },
    { "q": "sorted", "a": "No, the array is not sorted." },
    { "q": "negative numbers", "a": "Yes, values can be negative." },
    { "q": "return order", "a": "Either order is fine." },
    { "q": "use same element twice", "a": "No, the two indices must be different." }
  ],
  "hint_ladder": [
    "Is there a way to avoid checking every possible pair?",
    "As you scan the array, think about what you've already seen.",
    "A hash map from value to index lets you look up the needed complement in O(1).",
    "Scan once; for each value, check if target minus it is already in the map, otherwise store it."
  ],
  "follow_ups": [
    { "spoken": "What if the array were sorted? Could you use less memory?", "escalation": 1 },
    { "spoken": "Now return all unique pairs instead of one. What changes?", "escalation": 2 },
    { "spoken": "The data is too large for one machine. How would you approach it?", "escalation": 3 }
  ],
  "rubric_anchors": {
    "problem_solving": { "3": "Reaches the hash-map approach with at most an L2 hint.", "5": "Unaided, and solves follow-up 2 cleanly." },
    "verification": { "3": "Tests duplicates or negatives unprompted.", "5": "Tests duplicates, negatives and the self-pair trap." }
  }
}
```

### Appendix B: Policy engine pseudo-code

```python
def on_tick(state, now):
    """Runs every 5 s and on every code/run event. Pure code, no LLM."""
    sec = state.section
    if sec.phase in ("code", "test"):
        if now >= sec.deadline:
            return Action("move_on")
        if time_left(sec, now) <= 10 and not sec.flags.ten_min_warned:
            return Action("time_check", template="ten_minutes")
        stuck = stuck_score(sec, now)
        next_level = len(sec.hints) + 1
        if next_level <= 4 and stuck >= STUCK_THRESHOLDS[next_level] and hint_allowed(sec, next_level, now):
            return Action("give_hint", level=next_level)
        if idle_minutes(sec, now) >= 3 and not sec.flags.idle_checked:
            return Action("idle_check")
        return Action("stay_silent")
    return None   # conversational phases are driven by the speech loop
```

### Appendix C: Mapping to existing Alan code

| New piece | Modelled on | File(s) to read first |
|---|---|---|
| `TechTrackResolver` | `DomainTrackResolver` | `server/services/alan/DomainTrackResolver.ts` |
| Tech constants (sections, dimensions, policy) | `DomainInterview.ts` | `server/services/alan/brain/DomainInterview.ts` |
| `m1_tech` normaliser | `M1DomainNormalizer` | `server/services/alan/brain/M1DomainNormalizer.ts` |
| Policy engine | `decideNext`, limits | `server/services/alan/brain/BrainOrchestrator.ts` |
| M4-tech evaluator | `ResponseEvaluator` (domain payload) | `brain/ResponseEvaluator.ts`, `brain/DomainEvaluatorPayload.ts` |
| Tech scoring pipeline | `DomainScoringPipeline`, `DomainScorer` | `server/services/alan/DomainScoringPipeline.ts` |
| Code execution | ACC execution client | `server/clients/execution-server-client/index.ts` |
| Problem + test schema | `Dv2Problem`, `Dv2ProblemCases`, `Dv2ProblemTemplate` | `server/domain/entities/` |
| Code activity log | `Dv2AccCodeLog` | `server/services/acc/Dv2AccCodeLog` |
| Adaptive selection | Adaptive challenge checkpoints | `server/services/acc/Dv2ChallengeAdaptiveService.ts` |
| Live-coding sessions | Live code interview services | `server/services/acc/Dv2LiveCodeInterviewTrackService.ts` |
