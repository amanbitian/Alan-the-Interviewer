# Codebase review and optimization record

31 October 2026. Scope: local source review of interview routing/planning, live technical loop,
workspace, scoring boundaries, persistence, LLM admission and frontend loading. This is a broad
engineering assessment, not an exhaustive security audit or production capacity certification.
No GitHub push, commit or remote publication was performed.

## Previous version preserved

The folder was not a Git repository, so there is no trustworthy commit/tag version identifier.
[pre-optimization-2026-10-31/manifest.json](history/pre-optimization-2026-10-31/manifest.json)
records SHA-256 checksums and exact previous copies of all six edited files:

- `README.md` and `SDD.md`;
- `backend/buddy/tech/brain.py`, `workspace.py`, `problem_bank.py`;
- `frontend/src/App.tsx`.

Snapshots exclude credentials, environment files, databases, candidate data and media. They are a
rollback record for edited files, not a complete backup of the application. Existing build/docs
claims about closed bugs or earlier test counts are historical, not evidence from this review.

## Previous behavior and what changed

| Area | Previous behavior and cost | Implemented behavior | Tradeoff / evidence |
|---|---|---|---|
| State polling | `_section_runs` loaded every visible run including JSON results just to use the last summary | `_latest_run` fetches one row with only summary columns | Less DB/JSON/ORM work; explicit tie-break for equal timestamps |
| Activity checks | Up to 40 complete source copies and every run's case payload deserialized on repeated checks | Read snapshot metadata, latest source, all run summaries and last run's case JSON | Four queries instead of two for non-empty history, but much smaller payload; exact policy history retained |
| Preparation seed check | One DB session/full-row lookup for each of 22 seeded problems on every preparation | One ID/extra metadata query, writes only for changed seed content | No persistent cache/invalidation problem; admin content still preserved |
| Frontend startup | Eager imports included interview, code editor, monitoring and admin pages in entry graph | Lazy route imports with a loading fallback | Smaller entry; additional route requests and deferred first-navigation cost |
| Visible-run admission | Wall clock, unsynchronized dictionary check/update, retained historical session IDs; byte limit absent on run path | Monotonic time, atomic cooldown lock, expiry cleanup, same UTF-8 byte limit as snapshots | Correctness/resource protection; not a measured inference speed improvement or distributed rate limiter |

Existing optimizations retained: deterministic intent/clarification/hint paths, quiet coding phases,
bounded M4 context/output, optional background M1 polish, optional hint rewording, reusable HTTP client,
model tier selection, warm-up, JSON schemas, live/background gates, background scoring and debounced
editor snapshots. These existed before this review and are not attributed to this patch.

## Measurements and validation

Reproduce with `.venv/bin/python tools/benchmark_tech_reads.py` from the repository root. It imports
the archived brain helper, uses a temporary SQLite database, checks old/new activity equality and
measures 50 repetitions. It never benchmarks against candidate data or calls an LLM.

Synthetic stress fixture: 40 snapshots of 60,000 bytes; 100 visible runs with ten roughly 3 KB cases
per run. These are deliberately substantial histories, not a claim about a typical interview.

| Helper | Before median / p95 | After median / p95 |
|---|---:|---:|
| Run lookup used by state | 7.341 / 9.670 ms | 0.527 / 0.559 ms |
| Activity loading | 8.049 / 9.301 ms | 1.085 / 1.109 ms |

[Final raw results](optimization-benchmark.json); [initial measurement](optimization-benchmark-initial.json). The activity dictionary matched exactly for the fixture.
These are same-machine helper timings, not full HTTP/voice latency or a hardware-independent promise.
Tiny histories or remote databases may see smaller gains; extra activity queries can cost more on a
high-RTT database. The full lightweight run history still grows with run count.

Frontend `npm run build` (TypeScript check plus Vite) passed before and after:

| Build output | Before | After |
|---|---:|---:|
| Entry JavaScript, uncompressed | 2,464.18 KB | 685.03 KB |
| Entry JavaScript, gzip | 791.95 KB | 219.40 KB |

About 72% smaller **entry file**; this is not total route transfer. The interview chunk is still
704.14 KB uncompressed and shared dependencies add bytes. Total assets are split, not removed.
No browser startup timing or interactive visual QA was performed in this review.

Tests: initial restricted run had 844 passed, 284 skipped and 19 failures from nested macOS sandbox
execution being denied (including downstream grading/adaptive-selection assertions). With permission
to launch the sandbox runner, the existing suite passed: **863 passed, 284 skipped**. Five added
optimization tests then passed separately; the combined final run passed **868 tests with 284 skipped**.
The final snapshot-ID consistency refinement also passed the five focused regressions.
Skips include optional parity dependencies; they are not
counted as successes. Existing UTC and short-local-JWT-key warnings remain.

## Principal design findings, ordered by priority

| Priority | Finding and evidence | Impact / follow-up |
|---|---|---|
| High | `tech/resolver.py` and `domain_track_resolver.py` return no match when required prompts are missing | Candidate can receive a different assessment. Add challenge preflight and explicit degraded-mode approval/status |
| High | `tech/brain.py` M4 passes `track_challenge_id=None`; workspace observer does likewise | Challenge-specific prompt readiness and actual runtime selection can disagree. Persist/pass prompt scope and test overrides |
| High | `tech/constants.py` uses engineering dimensions and L3–L6 bars; bank has only five backend-oriented discussion topics | No valid basis for claiming equivalent coverage of PM, content, analyst or trader roles. Add separate role profiles/content/rubrics |
| High | `problem_bank.select_problems` ranks topic matches rather than requiring them; plan builder can omit an empty section | “Frontend” topics can still select backend content; required skills may go unassessed. Validate hard coverage before start |
| High | `tech/brain.py` session locks and workspace controls live in one process; snapshot sequence lacks a unique constraint | Multiple workers/concurrent snapshots can race. Add DB coordination, unique sequences and idempotency tests before scaling |
| High | Selected bank content is loaded by mutable problem ID throughout the interview | Admin edits can change an active task or later scoring reference. Freeze versioned task/test/rubric/prompt assets in plan |
| High | Sandbox/environment failures are represented among run errors and can affect scoring | Separate infrastructure failure from candidate failure; test unavailable runner and partial retries with human review |
| Medium | `BrainLlmClient` background gate eventually proceeds, warm-up bypasses admission, observer threads are per-session | Shared GPU contention remains. Use bounded admission per inference endpoint and measure wait separately from inference |
| Medium | LLM semaphore acquisition has no timeout; request retry budgets do not bound all waiting | Candidate latency can exceed nominal provider timeout. Add total deadline/cancellation and fallback including queue wait |
| Medium | `Room.tsx` async interval has no dedicated in-flight tick guard | Slow ticks can overlap and stale responses can arrive. Add single-flight/cancellation and lifecycle tests |
| Medium | `TechWorkspace` snapshot seq uses latest+1, and run cooldown is not a concurrency cap | Add bounded sandbox workers and atomic snapshot allocation; new cooldown only fixes same-process admission race |
| Medium | Code services validate global languages rather than challenge-configured languages | Enforce the plan's permitted language/tool set server-side |
| Medium | `db.py` only uses `create_all`, and SQLite connection hook omits foreign-key enablement | Existing databases do not migrate automatically and declared relations may not be enforced; add audited migrations and integrity checks |
| Medium | Background optional polish/observer uses daemon threads, while primary jobs are durable | Shutdown loses optional work; consider bounded recoverable jobs with stale-result rejection |
| Medium | Candidate context/coverage rely on keyword and textual heuristics | Relevance/coverage signals are not proof of skill; validate against real rubric evidence and human calibration |
| Medium | Local auth defaults, media, transcript and audit retention require deployment-specific controls | Define authenticated access, secret management, retention/deletion, backups and restoration; not a completed security audit |
| Low | Monolithic orchestration and duplicated state reads remain | Separate state retrieval, policy, effects and persistence incrementally; profile before introducing caches |

These findings are **not all fixed**. The implemented changes are only those in the before/after table.
The review intentionally retains existing interview/scoring semantics rather than silently inventing
role-specific hiring logic or broadly changing fidelity behavior.

## Remaining response-time work

The dominant delay on model-driven turns may still be inference, transcription endpointing, queued
GPU work or TTS startup. DB milliseconds cannot establish which dominates without traces.

1. Instrument answer-end → request → queue admission → inference start/end → persisted reply → first
   audible response. Correlate session/turn/call IDs without logging unnecessary candidate content.
2. Measure cold/warm model and short/long answers at 1, 5 and 20 concurrent sessions, with observer
   and scoring traffic both enabled and disabled. Record p50/p95/p99, tokens and fallback/error rates.
3. If GPU contention dominates, isolate live capacity or defer optional work; merely using separate
   semaphores does not isolate a shared inference server.
4. Bound total live request deadlines, not just individual provider attempts. Include semaphore wait,
   retry/backoff and fallback in the budget.
5. If speech startup dominates, investigate validated sentence streaming and cancellation. Streaming
   arbitrary unvalidated model text could leak an invalid question or answer, so preserve output gates.
6. If DB payload still dominates, add measured query/index changes through migrations. Avoid caching
   mutable plans, authorization or candidate state without a clear invalidation/ownership design.
7. Expand browser tests for route loading, recording, final snapshot flush, tick overlap and supersede
   behavior. Route splitting is build-verified here, not a substitute for those interaction tests.

## Rollback and provenance

To restore previous behavior, stop the service, compare current files with their matching archived
copies, copy back the six manifest-listed files as needed, and rebuild `frontend` with `npm run build`.
No schema changes or data conversion need reversal. New docs, benchmark and regression tests may be
kept as historical evidence, but the projection-specific tests expect the optimized implementation.
The SHA-256 manifest verifies archived originals; do not use it to overwrite later user changes blindly.
