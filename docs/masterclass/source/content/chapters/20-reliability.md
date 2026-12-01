---
id: reliability
num: 20
part: "Production engineering"
title: "Reliability, observability and testing: failing gracefully and knowing why"
labels: "{impl} Recovery mechanisms across queues, locks, model calls, speech and résumé jobs; degraded startup; Prometheus-text metrics; LLM call trace; audit log; per-reply timing; monitoring page; Health page; 1,633-pass test suite with parity tests against the TypeScript build; evaluation harnesses. {theory} SLI/SLO/SLA, property-based testing, fault injection. {PROP} Proposed SLOs."
summary: "Alan contains failures where they happen: durable jobs recover after crashes, breakers stop hammering a dead model, fallbacks keep interviews and pages usable, and continuation repairs early turn ends. It records timing marks, model calls, metrics, audits and per-reply audio timing, correlated by session id. The test suite combines 1,068 unit tests, 216 parity tests against the original TypeScript and 38 end-to-end tests, plus live evaluation harnesses."
---

## A. Learning objectives

::: objectives
- List Alan's failure modes and the recovery or degradation mechanism for each.
- Distinguish logs, metrics, traces and audits, and know where each lives in Alan.
- Define SLIs and SLOs for a voice interviewer and propose realistic targets from measured data.
- Explain Alan's testing strategy (unit, parity, end-to-end, evaluation) and its gaps (property-based tests, fault injection).
- Diagnose an incident from symptoms using Alan's signals.
:::

## B. Prerequisite knowledge

[[ch:concurrency]] (jobs, leases), [[ch:llm-serving]] (breakers), [[ch:state]] (continuation), [[ch:evaluation]] (measurement discipline).

## C. First-principles explanation

**Reliability = fewer failures that matter + faster, safer recovery.** Three strategies: *prevent* (validation, limits), *contain* (isolation, breakers, bounded waits), *recover* (retry, reset, re-enqueue, rollback). A fourth is *degrade gracefully*: keep the user's core task working with less (browser voice instead of cloned; CPU-only résumé checks instead of none; start without the GPU gateway so admins can work).

**Fail-open vs fail-closed.** Fail-open lets work proceed when a check cannot run; fail-closed blocks. Alan chooses per risk: M5 Tier 2 errors never win (open) but a Tier 3 failure is fatal (closed); a résumé score is withheld when coverage is low (closed); a missing voice server falls back (open).

**Observability.** *Logs* record events with context; *metrics* aggregate numbers over time (counters, histograms); *traces* follow one request across components; *audits* record who changed what, for accountability. Alan has all four in local form, correlated by session id rather than a distributed trace id.

**SLI, SLO, SLA.** A service-level *indicator* is a measured ratio or percentile (e.g. "fraction of turns with server time < 3 s"). An *objective* is the target (99 % over 28 days). An *agreement* is a contract with consequences. Error budget = 1 − SLO: the room for change before reliability work takes priority.

**Testing strategy.** *Unit tests* pin pure logic (most of Alan's rules are pure functions by design). *Parity tests* run the original TypeScript and the Python port on the same generated inputs and compare outputs — essential for a port whose correctness is defined by the original. *End-to-end tests* drive whole interviews with fake models. *Evaluation* measures quality with real models on datasets. *Property-based tests* {theory} generate random inputs to check invariants; *fault injection* {theory} deliberately breaks dependencies. Alan uses fakes for unavailable dependencies (vision model, face models, voice key) but has no systematic fault-injection suite.

## D. Visual explanation

::: fig recovery_map

::: fig observability

::: fig test_pyramid

## E. Mathematical foundations

::: eq availability
availability = MTBF / (MTBF + MTTR);  error budget = (1 − SLO) · window
:::

::: example Worked example: an SLO for live turns {PROP}
SLI: share of candidate turns whose server time is < 4 s. Measured p95 after speculative decoding = 2.5 s with one interview; with three at once, p90 was 7.7 s before speculative decoding {M}. A defensible first SLO for one-at-a-time operation: 99 % of turns < 4 s over 28 days. With ~25 turns/interview and 40 interviews/day → 28,000 turns per window → error budget = 1 % = 280 slow turns. If the first week burns 150, freeze changes that add live-path latency and investigate concurrency.
:::

**Retry amplification.** If a dependency fails with probability p and each call retries r times, expected attempts = Σ<sub>i=0..r</sub> p<sup>i</sup> ≈ 1/(1−p) for large r; during an outage (p → 1) load multiplies by (r + 1). Breakers cap this.

## F. Algorithms and data structures

**Incident runbook (diagnosis order).**

```text
1 Health page: model lanes, STT, TTS, code runner, image checks, voice analysis
2 /api/local/jobs: stuck 'active' rows? repeated failures (last_error)? attempts vs maxAttempts
3 alan_llm_calls for the session: errors, latency, queueMs (GPU busy vs model slow)
4 logs: brain.advance.* timing marks for the slow turn; breaker OPENED messages
5 alan_audit_log: state transitions, continuation_not_applied, consent, dispositions
6 alan_local_turn_timings: audio start/end per reply (client vs server view)
```

**Metrics export.** In-memory counters and histograms rendered as Prometheus text (`ve_alan_` prefix) at `/metrics` and JSON at `/api/alan/_metrics`; label names and values are sanitised. Counters cover brain calls and fallbacks, plan generation duration and failures, post-session pipeline outcomes, tier-4 pipelines, interviewer-unavailable events, turns, media failures, STT token mints and outages, session events.

## G. Actual repository implementation

| Signal | Where |
|---|---|
| Metrics | [[src:backend/alan/metrics.py#prometheus_text]], `record_*`; routes in [[src:backend/alan/api/media.py]] |
| Model call trace | [[src:backend/alan/services/alan/llm_call_log_service.py]] → `alan_llm_calls` |
| Audit | [[src:backend/alan/services/alan/audit_log_service.py]] → `alan_audit_log` |
| Per-reply timing | [[src:backend/alan/services/alan/local_turn_timing_service.py]] → `alan_local_turn_timings` |
| Monitoring page | [[src:backend/alan/services/admin/alan_monitoring_service/__init__.py#AlanMonitoringService]], [[src:frontend/src/admin/AlanMonitoring/index.tsx]] |
| Health | `GET /api/local/health`, [[src:frontend/src/pages/local/HealthPage.tsx]] |
| Session self-check | `GET /api/alan/_self-check` |
| Degraded start | [[src:backend/alan/amd_runtime.py]] `check_amd_at_startup` (Round 13) |
| Backups | [[src:backend/scripts/backup.py]] |
| Seed / prompts | [[src:backend/scripts/seed.py]], [[src:backend/scripts/import_prompts.py]] |

Test suite facts: {{fact:tests_pass}} on the snapshot; 379 skips are parity tests that need the TypeScript repository; earlier counts: {{fact:tests_oct}} (Oct), {{fact:tests_baseline}} (29 Nov baseline, failures from Docker-dependent and audio tests before setup). Parity harness: `tools/ts_parity/` bundles the upstream TypeScript with esbuild and shims (`shims/*.ts`), driven from `backend/tests/parity/*`.

## H. End-to-end worked example

Symptom: "Reports take forever today."

1. Health: background lane alive; live lane alive.
2. `/api/local/jobs`: 6 `post_session` rows `waiting`, one `scorecard` row `active` for 25 minutes.
3. `alan_llm_calls`: the scorecard's `m5_scorer_summary` call shows `queueMs` 0 and no completion; the background lane serves one request at a time.
4. Diagnosis: a long optional call holds the background lane. In the AMD profile, the in-process queue ranks the narrative scorecard *after* ordinary background work for new calls, but cannot pre-empt the one already running.
5. Action: wait for its timeout (120 s × multiplier) or restart; the janitor and startup reset re-queue it. Follow-up: lower its timeout or move narrative work to off-hours.

## I. Architecture and design rationale

::: tcap test_alts | Ways to gain confidence in a port
| Method | Catches | Cost | Alan |
|---|---|---|---|
| Parity tests against the original {impl} | behavioural drift from the source system | needs the original repo | 216 tests |
| Unit tests of local additions {impl} | logic regressions | low | 1,068 tests |
| End-to-end with fake models {impl} | integration and flow | medium | 38 tests |
| Live evaluation runs {impl} | real model behaviour, latency | GPU hours | log.md runs |
| Property-based tests {alt} | edge cases of invariants | low–medium | none |
| Fault injection {alt} | recovery paths under failure | medium | fakes only |

## J. Failure scenarios and edge cases

The complete map is [[fig:recovery_map]]. Remaining weaknesses: no global cap on sandbox containers; optional daemon-thread work (observer, warm-ups) lost on restart; long optional calls block the single background lane; process-local admission controls; no alerting (metrics are exposed but nothing pages anyone).

## K. Performance analysis

Reliability-related measurements: 0 model errors in 296 calls (run 3); all 77 dataset candidates completed in run 1 and run 2 (one bug fixed mid-run 2) {M}; Round 7 live: no errors in Alan's logs across the check interviews {M}. No long-duration soak test is recorded.

## L. Testing and verification

How to run: `.venv-win\Scripts\python.exe -m pytest -q` from the repository root (pytest is configured in `pyproject.toml` with `backend` on the path); frontend `npm run build` (includes `tsc`). Docker must be running for sandbox tests; the TypeScript repository must be present for parity tests (otherwise they skip).

## M. Improvements and production considerations

{PROP} Alerts on breaker opens, job failures and SLO burn; OpenTelemetry tracing with a trace id from request to job to model call; property-based tests for the queue, lease and answer-score invariants; chaos tests that kill the process during jobs; soak tests at target concurrency.

## N. Common misconceptions

::: myth
**"More tests = more reliable."** Alan's reliability gains came from recovery mechanisms found in live runs (runner bug, port race, null evidence item); tests then pinned them.
:::

::: myth
**"Skipped tests are passing tests."** The README says explicitly: "Skipped parity tests are not verified passes."
:::

## O. Key takeaways

::: takeaway
1. Prevent, contain, recover, degrade — each failure has a named mechanism.
2. Fail-open or fail-closed is chosen per risk, and documented.
3. Logs, metrics, model-call traces, audits and per-reply timing, correlated by session id.
4. Propose SLOs from measured percentiles; manage an error budget.
5. Tests: 1,068 unit, 216 parity, 38 end-to-end functions; evaluation outside pytest; no property-based or fault-injection suite yet.
:::

## P. Interview preparation

::: interview
**Q. Reports are slow — walk through your diagnosis.** [[q:Q45]].

**Q. Define SLOs for an AI interviewer.** [[q:Q46]].
:::

## Q. Practical laboratory

::: lab Lab 20 — run the suite and read the metrics
1. From the repository root: `.venv-win\Scripts\python.exe -m pytest -q` → expect about {{fact:tests_pass}} (Docker running; parity skipped without the TypeScript repo).
2. `curl http://127.0.0.1:18120/metrics` (with `x-metrics-token` or an admin token if auth is on) → Prometheus text with `ve_alan_` metrics.
3. Exercise: write a property-based test (with `hypothesis`, not installed by default) asserting `answer_score` never exceeds 2 when `specificity == "none"`.
4. Troubleshooting: failing sandbox tests usually mean Docker is not running or images are missing.
:::
