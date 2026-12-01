# Alan Tech — Software Design Document

| | |
|---|---|
| **System** | Alan Tech: Alan specialised for live technical interviews (coding, system design, behavioral) |
| **Location** | `Alan_tech/` (a copy of the local Python Alan; the original `Alan/` and `vetting_engine/` are untouched) |
| **Status** | Implemented and tested locally: 832 backend tests passing; coding and verbal technical interviews verified end to end through the API (offline and with the local model) and in headless Chrome |
| **Audience** | Engineers who will run, review or extend Alan Tech |
| **Companion docs** | [BUILD_GUIDE.md](BUILD_GUIDE.md) (how it was built, how to run and extend it), [conversation/tech_interview.md](conversation/tech_interview.md) (the original product proposal), [docs/local-alan-roadmap.md](docs/local-alan-roadmap.md) (bug register), [conversation/reduce_latency.md](conversation/reduce_latency.md) (latency study) |

---

## Contents

1. [Purpose and scope](#1-purpose-and-scope)
2. [Design principles](#2-design-principles)
3. [Architecture](#3-architecture)
4. [Track selection and configuration](#4-track-selection-and-configuration)
5. [Preparation: the plan](#5-preparation-the-plan)
6. [The live interviewer](#6-the-live-interviewer)
7. [Policy engine: time, hints, silence](#7-policy-engine-time-hints-silence)
8. [Code workspace and sandbox](#8-code-workspace-and-sandbox)
9. [Scoring and the hire decision](#9-scoring-and-the-hire-decision)
10. [Problem bank](#10-problem-bank)
11. [Data model](#11-data-model)
12. [API](#12-api)
13. [Frontend](#13-frontend)
14. [Prompts](#14-prompts)
15. [Latency and local optimisation](#15-latency-and-local-optimisation)
16. [Existing gaps closed](#16-existing-gaps-closed)
17. [Security](#17-security)
18. [Testing and verification](#18-testing-and-verification)
19. [Known limitations and next steps](#19-known-limitations-and-next-steps)

---

## 1. Purpose and scope

Alan is a resume-authenticity screener: it asks about the candidate's past and decides whether the
profile is real. Alan Tech reuses Alan's machinery to run a **FAANG-style technical interview**:

- the candidate **solves a problem live** in a shared editor and runs tests;
- Alan **collaborates like a good interviewer**: answers clarifying questions, asks for the approach and
  complexity, stays quiet while the candidate codes, gives graded hints, asks follow-ups, manages time;
- the result is a **rubric-based hire level** (Strong Hire … No Hire) **for a target level** (L3–L6), with
  quoted evidence, not a fraud verdict.

**In scope (built):** coding interviews (with optional warm-up and adaptive difficulty), **verbal
technical screens** (spoken questions on concepts, practical experience and debugging — no editor),
system-design and behavioral sections, candidate questions, the problem bank with admin UI, Python and JavaScript
execution, the reviewer score card with code replay, and every bug in the local Alan bug register.

**Out of scope (see §19):** drawing canvas for design, more languages, streaming TTS, shadow-mode
calibration against human interviewers.

## 2. Design principles

| # | Principle | How it shows up |
|---|---|---|
| P1 | **The LLM proposes, code disposes** (Alan's core rule) | M4-tech picks an action from a list code computed; code validates wording and decides every transition. The hire level is locked by code before any prose is written. |
| P2 | **Most turns need no LLM** | Clarifications are answered from the problem's table, hints from a human-written ladder, "I'm done", "repeat that", "how am I doing", intros, time checks and all policy turns are templates. |
| P3 | **Silence is thinking during coding** | In the code/test phases a narration returns `silent`, there is no no-speech timeout, typing counts as activity, and only the policy engine may speak first. |
| P4 | **Deterministic fallback everywhere** | Plan, live turns and scoring all work with the LLM unreachable. Rule-based scores are capped at 3 and routed to a human. |
| P5 | **Same contracts as the existing tracks** | `TechBrain` has the same `start / preload / advance` interface as `BrainOrchestrator`, so STT, answer continuation, persistence, audio upload, integrity and post-session plumbing are reused unchanged. |
| P6 | **Fidelity switch** | Production bugs the port reproduces are fixed behind `ALAN_FIDELITY_MODE=improved` (Alan Tech's default). `production` mode still matches the hosted build, so parity tests keep passing. |
| P7 | **Fairness over fluency** | Communication is scored on clarity of reasoning, not accent; the candidate is always scored against the target level even if adaptive selection gave an easier problem. |

## 3. Architecture

```mermaid
flowchart TB
  subgraph Prep["Before the interview (job)"]
    R[TechTrackResolver<br/>config + active prompts] --> SEL[Problem selection<br/>code: level, exposure, history]
    SEL --> DP[Deterministic plan<br/>opening, intros, follow-ups, closing]
    DP --> POL[m1_tech polish<br/>optional, validated]
  end

  subgraph Live["Live interview"]
    UI[Room: voice + editor] -- utterance --> ORCH[OrchestratorService<br/>STT, continuation, persist]
    ORCH --> TB[TechBrain.advance]
    TB --> FP{Fast path?<br/>intent / clarification}
    FP -- yes --> SAY[Speech]
    FP -- no --> M4[m4_tech<br/>action + utterance + signals]
    M4 --> VAL[Validator + phase logic<br/>code]
    VAL --> SAY
    UI -- tick every 5 s --> TICK[TechBrain.tick]
    TICK --> PE[Policy engine<br/>time, stuck score, hints, idle]
    PE --> SAY
    UI -- snapshot / run --> WS[TechWorkspace]
    WS --> SB[Sandbox<br/>sandbox-exec / docker]
    WS -. every 3rd snapshot .-> OBS[tech_observer<br/>background]
  end

  subgraph Post["After the interview (job)"]
    HT[Hidden + large tests<br/>on final code] --> AGG
    M5[m5_tech ratings<br/>with quoted evidence] --> AGG[Deterministic aggregator<br/>caps, penalties, weights, bar]
    AGG --> LOCK[Locked hire level]
    LOCK --> FB[m5_tech_feedback<br/>explains, never changes]
    LOCK --> RPT[Report tables + routing]
  end

  Prep --> Live --> Post
```

### 3.1 Where Alan Tech plugs into Alan

Six small hooks in shared code; everything else is the new package `backend/alan/tech/`.

| Hook | File | Change |
|---|---|---|
| Track stamp | `services/alan/session_service.py` `create_session` | `TechTrackResolver` checked first; stamps `interview_type = technical_interview` |
| Preparation | `services/alan/claim_extraction_service.py` `extract_claims` | Tech sessions skip M0 + chronology + M1 and run `TechPlanGenerator.prepare` |
| Live brain | `services/alan/orchestrator_service.py` `_brain_for` | Tech sessions use `TechBrain`; also B5 numbering, `silent` replies, `emit_interviewer_turn` for policy turns |
| Scoring | `services/alan/post_session_pipeline_service.py` `run` | Tech sessions run `TechScoringPipeline`; existing idempotency guards skip the general steps |
| State | `models/alan/alan_interview_state.py`, `answer_continuation.py` | New `tech_state` JSON column, included in the continuation snapshot |
| API | `api/alan_tech.py`, `main.py`, `api/schemas/alan_sessions.py` | New router; `silent` flag on next-turn responses |

### 3.2 Package map (`backend/alan/tech/`)

| Module | Responsibility |
|---|---|
| `constants.py` | Track id, levels, formats, sections, phases, actions, hint penalties, rubric + anchors, weights, bar table, evaluative-word list |
| `config.py` | `ALAN_TECH_*` settings |
| `models.py` | 8 tables (§11) |
| `resolver.py` | `TechTrackResolver`, `normalize_tech_config` |
| `bank/coding.py`, `bank/conversational.py` | Seed content: 11 coding problems, 5 technical-discussion topics, 2 design scenarios, 4 behavioral competencies |
| `problem_bank.py` | Seeding (expected outputs from reference solutions), validation, selection, public view |
| `plan.py` | `TechPlanGenerator`: deterministic plan + `m1_tech` polish |
| `state.py` | Tech state shape and helpers |
| `clarify.py` | Intent detection, clarification matcher, heuristic signals |
| `policy.py` | Allowed actions, tick decisions, stuck score, hint eligibility, templates |
| `brain.py` | `TechBrain`: start / preload / advance / tick / request_hint / public_state |
| `llm.py` | JSON-schema LLM helper over `BrainLlmClient`; never raises |
| `sandbox.py` | Code execution and grading |
| `workspace.py` | Snapshots, visible runs, background observer |
| `scoring.py` | `TechScoringPipeline`, `adjust_section`, `decide_hire_level` |
| `review.py` | Reviewer payload |

## 4. Track selection and configuration

A challenge runs Alan Tech when **both** gates pass (same rule as the domain track):

1. `dv2_challenge.alan_configuration.technical_interview` is an object (and `enabled` is not `false`);
2. `m1_tech`, `m4_tech` and `m5_tech` are active for the challenge or globally (seeded globally by default).

The resolver runs once at session creation and stamps the session; later steps read the stamp, so a
config change mid-interview cannot split a session across tracks.

```json
{
  "technical_interview": {
    "format": "coding_with_warmup",
    "target_level": "L4",
    "languages": ["python", "javascript"],
    "sections": [ { "type": "coding", "minutes": 30, "count": 1, "problem_ids": ["lru_cache"], "topics": ["hashing"], "difficulty": 4 } ],
    "tech_policy": {
      "hint_penalty": { "nudge": 0, "direction": 0.25, "concrete": 0.75, "solution_reveal": 1.5 },
      "red_flags_fail": ["copied_solution"],
      "allow_hints": true
    },
    "candidate_feedback": false,
    "company_faq": ["Q: What are the next steps? A: The recruiting team gets back to you within a week."]
  }
}
```

`normalize_tech_config` fills defaults and clamps everything: unknown formats → `coding`, unknown level →
`L4`, unsupported languages dropped, every interview starts with `intro` and ends with
`candidate_questions` + `close`. Format presets:

| Format | Sections (minutes) |
|---|---|
| `coding` | intro 3 · coding 32 · questions 5 · close 1 |
| `coding_with_warmup` | intro 3 · warm-up 8 · coding 27 · questions 4 · close 1 |
| `tech_screen` | intro 3 · **experience deep dive 10** · technical discussion 20 (2 topics) · questions 5 · close 1 — **no coding** |
| `system_design` | intro 3 · design 45 · questions 5 · close 1 |
| `behavioral` | intro 2 · behavioral 25 (3 questions) · questions 4 · close 1 |
| `full_loop` | intro 3 · coding 30 · experience deep dive 8 · behavioral 6 · questions 4 · close 1 |

## 5. Preparation: the plan

### 5.0 What Alan knows about the candidate (tailoring)

`profile.load_context` reads the candidate's profile snapshot (name, summary, résumé experiences and text)
and the job description of the challenge's job. All tailoring is code, no model call:

| Use | How |
|---|---|
| **Topic choice** | Discussion, design and behavioral topics are ranked by `relevance`: distinct topic keywords that appear in the job description (counted twice) and the résumé (once); families that match everyone ("backend") are ignored. Example: a payments JD mentioning on-call, incident response, query tuning and idempotent APIs ranks *debugging 16, databases 12, API design 9, concurrency 1, testing 0*. |
| **Coding problems** | Relevance only breaks ties **after** difficulty and level, so the bar stays the same for every candidate. |
| **Experience deep dive** | `deep_dive_problem` picks the candidate's most relevant recent role (technology overlap with the JD, current role, has a description), names it in the opening, and turns their most concrete claim into a follow-up: *"You mention you designed an idempotent ledger-posting API. How did that work, and why did you build it that way?"*. Five key points (own decisions, alternatives, numbers, failures, reflection) drive the probes. No résumé → a generic "project you're proudest of" opening. |


`TechPlanGenerator.prepare` runs in the job slot that normally runs M0 + chronology + M1, so a tech
session is ready in about a second (or one LLM call with the polish).

1. **Select problems in code** (`problem_bank.select_problems`): pinned `problem_ids` first; otherwise
   approved problems of the section's kind, ranked by distance from the target difficulty, level tag,
   topic match, **lowest exposure**, then a deterministic tie-break seeded by the session id. Problems this
   candidate has seen before are excluded.
2. **Build a complete deterministic plan**: opening (format, timing, "hints are normal", think aloud,
   language choice, background question), a spoken intro per problem, follow-ups filtered by the level's
   escalation cap (L3 ≤ 1, L4 ≤ 2, L5+ ≤ 3), closing.
3. **Optional `m1_tech` polish** (`ALAN_TECH_M1_LLM`, **off by default**) of problem intros, probes and
   level notes. When on, it runs in the background after the plan is marked ready, is skipped if the
   interview has already started, and is merged only into sections that haven't started. It's off because
   deterministic intros plus key-point probes cover its value, and a polish still running when the
   interview starts competed with the first live turn (measured: first reply 15–31 s instead of ~3 s). Each
   LLM field is accepted only if it passes: length cap, no evaluative words, no solution-leaking terms
   (derived from the reference approach). The **opening and closing are always deterministic**: the
   opening carries the format/timing/hint/language rules, and a 7B model was observed inventing facts
   there ("we'll be coding" in a no-code screen, wrong minutes); the closing must never hint at an outcome.

Target difficulty per level: L3 → 2 (range 1–3), L4 → 3 (2–4), L5 → 4 (3–5), L6 → 4 (4–5); warm-ups use
one below the level's minimum.

## 6. The live interviewer

### 6.1 Section and phase script

```mermaid
stateDiagram-v2
  [*] --> intro
  intro --> clarify: background answered → problem intro
  clarify --> approach: approach stated / asked / time
  approach --> code: approach + complexity known (ask_complexity, ask_better once each)
  clarify --> code: code appears (ask approach once if never stated)
  code --> test: visible tests all pass (silent) / "I'm done" without testing
  test --> complexity: "I'm done" and complexity unknown
  code --> followup: "I'm done", tested, complexity known
  complexity --> followup: complexity stated
  followup --> followup: next follow-up (≤ 1 probe each)
  followup --> next_section: follow-ups exhausted / < 3 min left
  next_section --> candidate_questions
  candidate_questions --> close: "no more questions" / 4 turns / time
  close --> [*]
```

Design and **technical-discussion** sections use one `discuss` phase: questions about the scenario are
answered from its table, M4 may probe (≤ 2 per follow-up in design, 1 in discussion; never a probe that
repeats an earlier one), follow-ups run in order and are filtered by the level's escalation cap. In a
verbal screen a hint request gets "tell me how you'd reason about it, or how you'd find out" — there is
no solution to hint at. Behavioral sections ask the
competency question, then up to three follow-ups, one optional LLM probe.

### 6.2 A candidate turn (`TechBrain.advance`)

Order of evaluation, cheapest first:

| Step | Detection | LLM? | Result |
|---|---|---|---|
| Empty utterance | — | no | `silent` in quiet phases, else "Sorry, I didn't catch that" + last line |
| Repeat / progress | regex intents | no | Repeat last line / fixed "feedback comes through the usual process" |
| Intro answer | section = intro | no | Thanks + next section's intro |
| Hint request | regex intent | no | Next ladder level, recorded with its penalty |
| Clarifying question | question + keyword match on the table (several per breath) | no | Table answer verbatim |
| "I'm done" | regex intent | no | Suggest testing / ask complexity / first follow-up, by state |
| Code already written while planning | ≥ 40 chars in the editor | no | Move to `code` |
| Thinking aloud while coding (code/test phase, not a question) | phase | no | `silent`; edge cases mentioned are recorded by pattern |
| Approach **and** complexity stated (clarify/approach) | regex + `meets_optimal` (code compares big-O with the problem's optimum) | no | "Sounds like a plan, go ahead" / "can we do better?" |
| Hint request or clarifying question in a deep dive / behavioral answer | intent | no | Neutral template |
| Discussion / design / behavioral answer with no probe left to ask, or every key point covered | code | no | Next prepared follow-up |
| Anything else | — | **m4_tech** | Action from the allowed list + signals → phase logic in code |

**Validation of M4 output** (`_validate_m4`): the action must be in the allowed list (else
`stay_silent`/`acknowledge`); the utterance is cut to 45 words and dropped if it contains evaluative words,
code or `return`/`def`/`=>`; `answer_clarification` is accepted only if `clarificationMatched` maps to a
table row (≥ 50% token overlap), and then the **table's** answer is spoken, never the model's; complexity
signals must look like complexity. Missing signals are filled from `heuristic_signals` (complexity regex,
approach heuristics). Probes that mostly repeat Alan's previous line are discarded. Every spoken line also
passes the shared tone gate.

### 6.3 Key points and probes

Every discussion and design topic lists 4–5 **key points** a strong answer covers (behavioral questions
share three STAR points: own decision, measured outcome, reflection). Each point has keywords and a
neutral human-written probe.

- After every answer, code marks the points the candidate touched (keyword match, no model).
- A probe is attempted only if one is still allowed (1 per follow-up in a verbal screen, 2 in design,
  1 per behavioral question) and some point is uncovered, not already probed, and not about to be asked
  by the next prepared follow-up.
- `m4_tech` gets up to three uncovered points and words one probe that builds on what the candidate said.
  If the model's probe is not a question, leads the candidate ("Have you considered…"), or repeats an
  earlier line, the human-written probe for that point is used instead; if the model is down, likewise.
- Scoring receives the covered/missed points as a hint about depth (confirmed against the transcript),
  and reviewers see them on the score card.

Coding follow-ups pass the bank's `expectedAnswer` to the model as `goodAnswerCovers` (never spoken), and
the problem's common weak approaches are part of the stable problem block.

**Spoken-line validation** (every model-written line): praise and assessment sentences are dropped
("That's an interesting approach.", "That sounds practical."), lines that echo the candidate's own
question are dropped, and code-like text is rejected; a template is spoken when nothing valid remains.

### 6.4 Concurrency

`advance` (candidate turn) and `tick` / `request_hint` (code loop) mutate the same `tech_state`:

- a per-session lock serialises them;
- `advance` re-reads the latest `tech_state` after taking the lock (a tick may have written it after the
  orchestrator's preload);
- `tick` skips while an advance is in flight and for 1.5 s after one finishes (the orchestrator persists the
  advance's state right after it returns);
- editor traffic never touches `tech_state`: snapshots and runs go to their own tables and are read by
  `load_activity`.

## 7. Policy engine: time, hints, silence

`policy.tick` is pure code and runs every 5 s while the candidate is listening (never while they are
mid-utterance, never while Alan speaks). It returns `None` almost always.

| Rule | Trigger | Alan says |
|---|---|---|
| Hard stop | section time used up | "Let's pause this one here…" + next section |
| Code while planning | ≥ 40 chars written in clarify/approach | ask approach once, then move to `code` silently |
| Clarify overrun | clarify > 15% of section × 1.2 | "Whenever you're ready, walk me through how you'd approach it." |
| Approach overrun | approach > 22% × 1.2 | "Let's start turning that into code…" |
| Visible tests pass | all visible pass in `code` | silent move to `test` |
| Halfway, no code | 50% used, < 40 chars | "We're about halfway…" |
| 10 / 3 minutes left | once each | time checks |
| Point to failure | same visible test failing on ≥ 2 runs, ≥ 2 min | names the case, input, output and expected — never the bug |
| Hint | stuck score ≥ threshold for the next level | ladder text |
| Idle check-in | 3 min with no typing and no speech in a quiet phase | "How's it going? Feel free to think out loud…" |

**Stuck score** = minutes since the latest sign of progress (meaningful code change ≥ 8 chars, a newly
passing test, the approach being stated, the last hint, the phase start) + 0.5 per failing run (max 3)
+ 1 if the observer says stuck + 0.5 if no approach was stated.

**Hint ladder** (per problem, human-written, 4 levels): L1 nudge (question) after 4 min stuck, L2
direction after 3 more, L3 concrete after 3 more or when ≤ 10 min left, L4 reveal only when ≤ 6 min left
and no working approach. At least 2 min between policy hints. Penalties (configurable): 0 / 0.25 / 0.75 /
1.5; a reveal also caps problem solving at 2. With `ALAN_TECH_HINT_LLM=true`, `tech_hint` may reword the
hint to fit the code; the rewording is rejected if it reveals more than the level allows (self-report,
evaluative words, code, or naming the technique at L1–L2), and the ladder text is spoken instead.

## 8. Code workspace and sandbox

**Editor** (CodeMirror 6, Python/JavaScript): snapshots are sent 3 s after the last keystroke, on language
change and before every run, with the largest paste and keystroke count since the previous snapshot.
`chars_added` (common prefix/suffix diff) drives "meaningful change". Every 3rd changed snapshot triggers
the background observer.

**Harness**: function-style problems. A fixed harness loads the candidate's file, finds the function
named in the problem's `signature` (or a `Solution` class method), calls it once per test with
deep-copied JSON args, captures prints, and emits one JSON line per case — so a timeout still reports every
finished case. Expected values never reach the harness; grading (`exact`, `unordered`,
`unordered_nested`, `float`, `any_of`) happens in the server. Hidden case inputs/outputs are never sent to
the browser.

**Isolation**

| Backend | Isolation | Use |
|---|---|---|
| `local` (default) | Fresh temp dir, scrubbed env, `python -I -B` / Node `vm` context with no `require`/`process`, RLIMIT_CPU / FSIZE / NOFILE (+ AS on Linux), new session, wall-clock timeout, output cap; on macOS **`sandbox-exec` denies all network and all writes outside the temp dir** | One machine |
| `docker` | `--network none --memory 256m --cpus 1 --pids-limit 64 --read-only --tmpfs /tmp --security-opt no-new-privileges`, code mounted read-only | Anything shared |

Measured: a visible run takes ~25–70 ms (Python) and ~100 ms (JavaScript). Large-input tests run in a
separate call, so an O(n²) solution passes the normal hidden tests but fails the large one (that is the
efficiency signal), instead of starving the rest.

## 9. Scoring and the hire decision

```mermaid
flowchart LR
  A[Final code] --> H[Hidden tests<br/>basic/edge/trap]
  A --> L[Large tests<br/>separate call]
  T[Section transcript] --> M5[m5_tech: 1–5 per dimension<br/>+ quoted evidence]
  H --> ADJ
  L --> ADJ
  M5 --> ADJ[adjust_section<br/>code]
  HN[Hints] --> ADJ
  ADJ --> W[Weighted section score]
  W --> D[decide_hire_level<br/>bar table + floors + red flags]
  D --> F[m5_tech_feedback]
```

| Step | Owner | Rule |
|---|---|---|
| Attempted? | code | A section with < 8 candidate words and no code is **not scored**; the decision gets `section_not_attempted` and goes to human review |
| Ratings | m5_tech | Every rubric dimension, 1–5, 1–3 quotes whose refs must exist (`tN` turn ids or `code`/`finalCode`). Invalid ratings are retried once, then replaced by rule-based scores (never above 3) and the decision goes to human review |
| Hidden tests | code | coding capped at 2 below 50% pass, 3 below 90%, 1 at 0% |
| Efficiency | code | large tests failed while normal ≥ 50% → problem solving ≤ 2.5, complexity ≤ 3 |
| Complexity | code | never stated → complexity ≤ 2 |
| Testing | code | never ran and no edge case raised → verification ≤ 2; tested only after being prompted → ≤ 3 |
| Hints | code | problem solving (architecture for design) minus Σ penalties, floor 1; any reveal → ≤ 2 |
| Section score | code | weights: coding 0.35/0.25/0.15/0.10/0.15 (problem solving, coding, verification, complexity, communication); design and behavioral have their own |
| Overall | code | sections weighted by minutes; warm-up × 0.4. Technical discussion weights: knowledge 0.35, practical experience 0.30, trade-offs 0.20, communication 0.15 |
| Level | code | bar table for the target level (below); at L4+ any core dimension < 3 caps at Lean Hire; coding < 3 caps at Lean Hire at every level; a configured red flag (`copied_solution` = large paste the candidate couldn't explain) → No Hire + fraud review |
| Prose | m5_tech_feedback | Written after the level is locked; candidate feedback (if enabled) is checked for leaks of level/score/hints |

| Weighted score | L3 | L4 | L5 | L6 |
|---|---|---|---|---|
| ≥ 4.3 (L6: 4.5) | Strong Hire | Strong Hire | Strong Hire | Strong Hire |
| 3.7 – 4.3 (L6: 4.0) | Strong Hire | Hire | Hire | Hire |
| 3.2 – 3.7 (L6: 3.5) | Hire | Lean Hire | Lean No Hire | Lean No Hire |
| 2.7 – 3.2 (L6: 3.0) | Lean Hire | Lean No Hire | No Hire | No Hire |
| below | No Hire | No Hire | No Hire | No Hire |

Routing reuses the existing vocabulary: Strong Hire / Hire → `proceed_to_next_stage`; others →
`recruiter_review`; red flag → `fraud_ops_review`; rule-based or incomplete → `recruiter_review` regardless
of level. The pipeline also writes `alan_track_scores` (`tech_<dimension>`), `alan_final_reports`
(`schema_version = tech-1`), `alan_interview_summaries` and `recommended_action`, so the session list,
routing and monitoring keep working.

## 10. Problem bank

Seeded content (all approved):

| Kind | Problems |
|---|---|
| Coding (difficulty) | valid_brackets (1), pair_sum (2), count_islands, longest_unique_substring, merge_intervals, top_k_frequent (3), course_order, lru_cache, meeting_rooms (4), sliding_window_max, word_ladder (5) |
| Design | design_url_shortener, design_rate_limiter |
| Technical discussion | concurrency, databases (indexes/transactions), API design, debugging a production regression, testing strategy |
| Experience deep dive | built per candidate from their résumé (not stored in the bank) |
| Behavioral | ownership, conflict, impact, learning |

Each coding problem has a statement, constraints, examples, a clarification table with keywords (≥ 4),
a 4-level hint ladder, level-tagged follow-ups, rubric anchors, pitfalls, a signature, starter code in both
languages, a reference solution, and visible + hidden (basic/edge/trap) + large tests. **Expected values
are computed at seed/save time by running the reference solution**, so the bank can't ship a wrong expected
value; the admin "Verify" button re-runs it through the sandbox. Seeding is idempotent and content-hashed:
changed seed problems are refreshed, problems edited in the admin are never overwritten.

## 11. Data model

```mermaid
erDiagram
  alan_interview_sessions ||--o| alan_interview_states : "tech_state JSON"
  alan_interview_sessions ||--o{ alan_tech_sections : has
  alan_interview_sessions ||--o{ alan_code_snapshots : has
  alan_interview_sessions ||--o{ alan_code_runs : has
  alan_interview_sessions ||--o{ alan_tech_hints : has
  alan_interview_sessions ||--o{ alan_tech_scores : has
  alan_interview_sessions ||--o| alan_tech_decisions : has
  tech_problems ||--o{ tech_problem_tests : has
```

| Table | Key columns |
|---|---|
| `tech_problems` | id, kind, title, statement, constraints, examples, difficulty, topics, levels, expected_minutes, optimal_complexity, clarifications, hint_ladder, follow_ups, rubric_anchors, pitfalls, signature, starter_code, reference_solution, extra, status, exposure_count |
| `tech_problem_tests` | problem_id, idx, args, expected, visible, category (basic/edge/trap/large), weight |
| `alan_tech_sections` | session_id, section_id, kind, problem_id, language, started_at, ended_at, phase_times, final_code |
| `alan_code_snapshots` | session_id, section_id, seq, language, code, reason, chars_added, paste_chars, keystrokes, observer |
| `alan_code_runs` | session_id, section_id, snapshot_seq, kind (visible/hidden), passed, failed, total, pass_rate, results, error_kind, error, runtime_ms |
| `alan_tech_hints` | session_id, section_id, level, trigger (policy/asked), utterance, penalty, verbatim |
| `alan_tech_scores` | session_id, section_id, dimension, llm_score, final_score, evidence, rationale, adjustments |
| `alan_tech_decisions` | session_id (unique), target_level, weighted_score, hire_level, dimension_scores, rules_applied, feedback, provenance |
| `alan_interview_states.tech_state` | `{sectionIdx, phase, interviewStartedAt, sectionStartedAt, phaseStartedAt, lastAlanAt, lastAlanText, done, sections: {id: {problemId, clarificationsAsked, edgeCasesRaised, approachStated, complexityStated, approachOptimal, asked[], probesUsed, hints[], timeChecks[], followUpsDone[], followUpIdx, turns, phaseTimes, pointedFailures[]}}}` |

The plan lives in the existing `alan_interview_plans.plan_json` with `track = technical_interview`.
Intentional schema/route/DTO differences from production are declared in
`backend/tests/alan_tech_extensions.py`, which the parity tests read.

## 12. API

| Method + path | Who | Purpose |
|---|---|---|
| `GET /api/alan/sessions/{id}/tech/state` | candidate | Section, phase, quiet flag, time left, public problem (visible tests only), language, saved code, hints used, last run |
| `POST /api/alan/sessions/{id}/tech/tick` | candidate | `{typing, speaking, alanSpeaking, lastTypingAt, lastSpeechAt}` → `{turn | null, state}` |
| `POST /api/alan/sessions/{id}/tech/snapshot` | candidate | `{sectionId, language, code, pasteChars, keystrokes, reason}` |
| `POST /api/alan/sessions/{id}/tech/run` | candidate | Visible tests; ≥ 1.5 s between runs |
| `POST /api/alan/sessions/{id}/tech/hint` | candidate | Same as asking for a hint aloud |
| `GET /api/alan/review/sessions/{id}/tech` | admin | Decision, score card, snapshots, runs, hints, live-decision timeline |
| `GET/PUT /api/admin/tech/problems[/{id}]` | admin | List / read / create-or-replace (validated) |
| `POST /api/admin/tech/problems/{id}/verify` | admin | Run the reference solution against every test |
| `POST /api/admin/tech/problems/{id}/status` | admin | draft / approved / retired |
| `GET /api/admin/tech/config` | admin | Levels, formats, bar table, example config |

Existing endpoints are unchanged except that next-turn responses may carry `silent: true` ("keep
listening on the same question").

## 13. Frontend

| Piece | File | Notes |
|---|---|---|
| Room, tech mode | `pages/interview/Room.tsx` | Detects tech from `/tech/state` (works after a refresh); compact Alan card + problem panel + video on the left, editor + conversation on the right; handles `silent`; no no-speech timeout in quiet phases; 5 s tick; policy turns interrupt only while listening and only if the candidate hasn't started speaking; section/phase/time tags; face-tracker-unavailable banner |
| Workspace | `pages/interview/TechWorkspace.tsx` | CodeMirror 6, language switch with per-language drafts, debounced snapshots, paste tracking, run tests with per-case input/expected/output/prints, hint button disabled while Alan speaks |
| Reviewer | `admin/AlanReviewer/TechReviewTab.tsx` | Decision + warnings (rule-based, incomplete), score card with model vs final score, rules applied and quotes, integrity observations, candidate feedback, code replay slider with observer notes, runs, hints, live-decision table (via code / fast path / LLM, latency) |
| Problem bank | `pages/local/ProblemBankPage.tsx` | List, detail drawer, verify, approve/retire, JSON editor with a template |
| Challenge editor | `pages/local/ChallengesPage.tsx` | Alan Tech block: enable, format, level, languages, candidate feedback |

CodeMirror was chosen over Monaco: it bundles fully offline, needs no worker setup and is a fraction of the
size, which matters for a local app.

## 14. Prompts

All six are global defaults in `backend/prompts/defaults/` (seeded as active), editable per challenge in
the AI Prompts admin, and all return one JSON object (JSON-schema constrained when the server supports it).

| Key | When | Tier | Notes |
|---|---|---|---|
| `m1_tech` | plan | background, thinking allowed | Problem intros, probes, level notes only; code chose the problems |
| `m4_tech` | free-form candidate speech | live | Compact (~700 tokens); stable problem block placed first for prefix caching |
| `tech_hint` | hint rewording (opt-in) | live | Level rules; self-reports "revealsBeyondLevel" |
| `tech_observer` | every 3rd snapshot | background | Never speaks; yields to live calls |
| `m5_tech` | post-session | background, thinking allowed | Evidence required; must not adjust for hints/tests |
| `m5_tech_feedback` | after the level is locked | background | Explains, never argues |

## 15. Latency and local optimisation

Measured on the development machine (Apple M4, 16 GB, Ollama, `qwen2.5:7b-instruct` Q4):

| Turn type | Time to Alan's reply (server) |
|---|---|
| Fast path (clarification, hint, "done", intros, transitions, policy turns) | **5–40 ms** |
| `m4_tech` turn | **~2.8 s average** (2.1–3.8 s in the last verbal-screen run; was ~6.1 s before this round) |
| Approach + complexity stated | **~5 ms** (no model; was a model call) |
| Perceived gap on a slow reply | ~0.9 s, then a neutral filler ("Okay.") while the reply is prepared (`ALAN_TECH_FILLER_ACK`) |
| Thinking aloud while coding | **~7 ms** (no model; was a ~5 s model call) |
| Original Alan general-track M4 on the same machine (baseline, reduce_latency.md §1) | ~21.6 s average |
| Share of turns needing no LLM in the scripted interview | ~60% |
| Plan ready (polish now runs in the background) | **~0.2 s** (was ~25 s) |
| Verbal technical screen, `m4_tech` turns | ~5.5 s average |
| Post-session scoring (2 sections) | ~80–130 s |

What makes it fast:

| Lever | Implementation |
|---|---|
| Most turns skip the LLM | §6.2 fast paths, §7 policy templates |
| Small, stable live prompt | `m4_tech` ≈ 1,000 tokens incl. the problem block; problem block first, changing state last (prefix cache hits: ~1 s prefill) |
| Small output | Per-phase output shape: utterance first, only the signals that phase reads, no null fields: ~74 → ~40 tokens (writing output is ~80% of a live turn) |
| Fewer model calls | Narration while coding, approach + complexity statements, and follow-ups with nothing to probe skip the model |
| Filler acknowledgement | The room says "Okay." / "Mm-hm." / "Right." if a reply takes > 0.9 s; the "wasn't finished" listener is paused while it plays so Alan's voice can't trigger it |
| Constrained output | JSON schema → no repairs; `max_tokens` 220 |
| Thinking off on live calls | `think` flag per call type (B2) |
| Model kept loaded, cache primed | `keep_alive`, warm-up at start and at each new problem section |
| Live calls first | Background calls (observer, scoring, plan) wait while live activity is recent (B12) |
| Optional dedicated live server | `ALAN_LLM_FAST_BASE_URL` (separate Ollama instance keeps the live prefix cache hot) |
| No M0/chronology for tech sessions | Plan ready in < 1 s without the polish |

Recommended Ollama server env (documented in `.env.example`): `OLLAMA_KEEP_ALIVE=-1`,
`OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_NUM_PARALLEL=2`. With a 32–48 GB machine,
a MoE model for `m4_tech` (e.g. `qwen3.6:35b-a3b`, thinking off) and a stronger model for `m5_tech` are
the next step (per-prompt models are set in the AI Prompts admin).

## 16. Existing gaps closed

Status of every item in the local Alan bug register (`docs/local-alan-roadmap.md` §2) plus the latency
levers (`conversation/reduce_latency.md` §8). "Gated" = active in `improved` mode (Alan Tech's default);
`production` mode keeps the hosted behaviour for parity.

| ID | Gap | Status in Alan Tech | Where |
|---|---|---|---|
| B1 | Face check sent an empty result | **Fixed** — MediaPipe FaceLandmarker, offline model + WASM, 60 s window summary, never empty (`tracker_unavailable` otherwise) | `frontend/src/lib/faceTracker.ts`, `integrity.ts`, `media.ts` |
| B2 | No per-step thinking switch | **Fixed** — `think` per call type, per-tier `num_ctx`, `keep_alive` | `brain_llm_client.py` |
| B3 | Jobs lost on restart | **Fixed** — DB-backed queue `alan_local_jobs`, atomic claim, retries, stale reset, recovery sweep | `queues.py` |
| B4 | Multiple faces / virtual background never recorded | **Fixed (gated)** | `liveness_service.py`, liveness schema |
| B5 | Turn-number clash after a hold | **Fixed (gated; always on for tech)** — number from max sequence | `orchestrator_service.py` |
| B6 | Auth off / media unauthenticated | **Fixed** — loopback bind unless allowed, refuse remote with auth off, HMAC-signed media URLs, credentials + `create_admin.py`, login page | `security.py`, `run.sh`, `main.py`, `media.py`, `LoginPage.tsx` |
| B7 | `ended_at` after the silence wait | **Fixed** — end of actual speech | `answerCapture.ts` |
| B8 | Current job skipped by chronology | **Fixed (gated)** | `chronology_engine_service.py` |
| B9 | Domain recommendation reason blank | **Fixed (gated)** | `domain_scoring_pipeline.py` |
| B10 | "Please repeat" misreads | **Fixed (gated)** — newest-reply framing + temperature-0 re-check | `response_evaluator.py` |
| B11 | Browser STT sends audio to Google | **Fixed** — `ALAN_STT_PROVIDER=auto` uses faster-whisper when installed (`uv pip install faster-whisper`) | `speech_to_text_service.py` |
| B12 | One GPU for live + scoring | **Fixed** — live/background semaphores + priority window | `brain_llm_client.py` |
| B13 | Liveness used one frame | **Fixed** by B1 | `integrity.ts` |
| B14–B18 | Tone-gate state, ackState rollback, cost by job, `_ping` 401, identity label | **Fixed (gated)** | see roadmap §2 |
| B19 | Emoji cut stored as U+FFFD | Accepted (as in the roadmap) | — |
| **B20** (new) | Device-check re-run after a mid-interview refresh rolled `in_progress` back to `ready`, so every later turn failed (found while testing Alan Tech in Chrome; production has it too) | **Fixed (gated)** — status kept, recording token re-issued | `session_service.py` |
| C1 | Separate live LLM server | **Done** (`ALAN_LLM_FAST_BASE_URL`) | `brain_llm_client.py` |
| C2 | Per-call think / ctx / JSON schema | **Done** | `brain_llm_client.py` |
| C3 | Priority gate | **Done** | `brain_llm_client.py` |
| C4 | Warm-up at start | **Done** (general M4 and `m4_tech`) | `brain_orchestrator.py`, `tech/brain.py` |
| P5.2 / P5.4 | Backups / Prometheus `/metrics` | **Done** | `scripts/backup.py`, `api/media.py` |
| C5–C7, C10 | Streaming ack, eager end-of-turn, parallel follow-up, local streaming TTS | **Not done** — see §19 | — |
| P2–P4 | Server-side face/voice checks, evaluation sets, product overlays | **Not done** — roadmap items beyond the bug register | — |

## 17. Security

- Code runs only in the sandbox (§8); expected outputs and hidden inputs never leave the server.
- Candidate tech routes require the session's own user; reviewer/admin routes require an admin token.
- The server binds to 127.0.0.1 by default; non-loopback needs `ALAN_ALLOW_REMOTE=true` and auth on.
- Use `ALAN_TECH_SANDBOX=docker` whenever anyone other than the operator can reach the server; the
  `local` backend is a convenience jail, not a security boundary for hostile multi-tenant use.
- Integrity signals (paste size, typing, observer "pasted") are reviewer-only unless the candidate cannot
  explain pasted code and `copied_solution` is a configured red flag.

## 18. Testing and verification

| Suite | What it proves |
|---|---|
| `test_tech_units.py` (84) | Sandbox grading, compile errors, timeouts, jail (network/writes), JS isolation; bank integrity (every reference solution passes its tests, starter code names the function, clarifications have keywords); clarification matcher and intents; signals; config normalisation; every policy rule; aggregator caps, penalties, bar table, floors, red flags, warm-up weighting, unattempted sections |
| `test_tech_e2e.py` (14) | A whole verbal technical screen (3 topics, no editor, discussion rubric), and a whole coding interview through the HTTP API in a subprocess with the LLM unreachable: stamping, opening rules, intro → warm-up, fast-path clarification, approach → code, silent narration, follow-ups, adaptive problem, hint button, policy hard stop, close, hidden tests, locked decision routed to review, reviewer endpoints |
| `test_llm_*.py` (65) | Request bodies per call type, routing, priority gate, warm-up, new call types, B10 guard |
| `test_gap_*.py` (51) | Durable jobs incl. kill-and-restart, security matrix, fidelity fixes, liveness, STT/backup/metrics, B20 |
| Existing suite | All 614 original tests still pass; parity tests read the declared extensions |

Total: **863 passed, 284 skipped** (the skipped TypeScript parity tests need `tools/ts_parity` node modules
and `../vetting_engine`). Also verified manually: the same interview against the real local model (latency
in §15), and the candidate flow, workspace, hint button, reviewer tab and problem bank in headless Chrome
with fake camera and microphone.

## 19. Known limitations and next steps

| # | Item | Why it matters | Suggested next step |
|---|---|---|---|
| 1 | Live voice not yet tested with a real microphone and speaker | Browser speech recognition, barge-in and silence handling need a human check | Run one interview in Chrome (BUILD_GUIDE §5) |
| 2 | 7B scorer compresses scores toward 3 | Strong candidates can land at Lean Hire | Use a stronger model for `m5_tech` (AI Prompts admin) and calibrate (shadow mode, tech_interview.md §16) |
| 3 | `m4_tech` ~2.8 s on a base M4 (plus ~2.4 s end-of-turn silence, masked by the filler) | Good, not yet seamless | Streaming the utterance (C5); faster hardware or a MoE model. End-of-turn is deliberately not tightened: candidates pause to think mid-answer in technical interviews, and cutting them off costs more than it saves |
| 4 | Face tracker not validated on a real face | Thresholds are provisional | Roadmap B1 "prove it" test with a fake-camera video |
| 5 | Only Python and JavaScript | Java/Go/C++ candidates | Add a harness per language in `sandbox.py`, starter code per problem |
| 6 | Design is voice + text only | No diagramming | Text diagram panel, then tldraw/Excalidraw |
| 7 | 17 problems | Leakage risk with heavy use | Grow the bank (authoring prompt in tech_interview.md §13.7); retire by exposure |
| 8 | No simulated-candidate evaluation suite | Can't measure persona banding | Personas from tech_interview.md §16.1 driven through `tech_e2e_driver.py` with an LLM candidate |
