---
id: performance
num: 18
part: "Production engineering"
part_blurb: "Performance, security, reliability, observability and testing: what keeps the system fast, safe and diagnosable."
title: "Performance engineering and capacity planning"
labels: "{impl} Latency instrumentation (turn timing marks, LLM call latency and queue time, per-reply audio timing), latency and load tools, speculative decoding, prompt trimming, plan cache, job priority. {theory} Little's Law, M/M/1 queues, percentiles, roofline thinking. Capacity numbers are ESTIMATES unless marked."
summary: "A turn's latency is a budget: end-of-turn wait, transcription, the live judge, persistence and the first audio. Measured medians after optimisation: about 1.5 s of server time per turn with one interview, 5.35 s p50 with three on one 8B lane. Decode is memory-bandwidth-bound, so the live lane — not the background lane — limits concurrency. Little's Law and a simple queue model predict where one live GPU saturates."
---

## A. Learning objectives

::: objectives
- Build a latency budget for a voice turn from measured parts and explain why percentiles do not add.
- Apply Little's Law and an M/M/1 approximation to the live GPU lane.
- Estimate throughput and concurrency limits from service times and token rates.
- Identify Alan's real bottlenecks from the measurements and explain each optimisation's effect.
- Plan capacity for N concurrent interviews, stating every assumption.
:::

## B. Prerequisite knowledge

[[ch:llm-theory]] (bandwidth-bound decode), [[ch:llm-serving]] (lanes and gates), [[ch:audio]] and [[ch:tts]] (speech latencies).

## C. First-principles explanation

**Latency vs throughput.** *Latency* is how long one request takes; *throughput* is how many requests complete per second. A GPU running one request at a time has throughput = 1/service time; batching raises throughput but rarely lowers single-request latency.

**Percentiles.** The median (p50) describes a typical turn; p90/p95/p99 describe the slow tail candidates remember. Tails come from queueing, retries, cold caches and long prompts. Percentiles do not add: p95(A + B) ≤ p95(A) + p95(B), and is usually much less, because both parts are rarely slow at once.

**Queueing.** When requests arrive at rate λ to a server with service time S, utilisation is ρ = λS. As ρ → 1, waiting explodes; queueing theory quantifies how. **Little's Law** — L = λW — holds for any stable system: average number in the system equals arrival rate times average time in the system. It needs no distribution assumptions.

**Where time goes in Alan** (measured): the end-of-turn wait (0.9–2.2 s by rule), transcription, the live judge (2.0–2.3 s median before speculative decoding, {{fact:spec_judge}} after), persistence (milliseconds), and the first audio (≈ 0 with the browser voice; ≈ 2.2 s streamed with the cloned voice). Background work (plans, scoring) does not affect turn latency on the dual-GPU setup because it runs on the other card.

**Optimisation principle.** Measure first, then attack the largest *felt* term. The logs show this order: shorter live JSON (170 → 128 tokens), prefix warm-up, speculative decoding, adaptive endpointing with instant acknowledgement, sentence-first TTS streaming. Each was measured before and after.

## D. Visual explanation

::: fig chart_latency_budget

::: fig chart_littles

::: fig chart_vram

## E. Mathematical foundations

::: eq little
L = λ · W
:::

::: eq mm1
ρ = λ·S,   W<sub>q</sub> = ρ/(1 − ρ) · S  (M/M/1),   W = W<sub>q</sub> + S
:::

::: example Worked example: when does one live lane saturate? {E}
Assumptions: each interview produces one live judgement every 30 s on average (a ~22–30-turn interview of ~15 min, log.md Round 6) → λ per interview = 1/30 s⁻¹; service time S = 1.4 s (measured judge time after speculative decoding); follow-up writer calls ignored (they add load). One request at a time.

- n = 5 interviews: λ = 0.167/s, ρ = 0.23, W<sub>q</sub> = 0.30·1.4 = 0.42 s.
- n = 10: ρ = 0.47, W<sub>q</sub> = 0.875·1.4 = 1.23 s.
- n = 15: ρ = 0.70, W<sub>q</sub> = 2.33·1.4 = 3.27 s.
- n = 20: ρ = 0.93, W<sub>q</sub> = 14.0·1.4 = 19.6 s → unusable.
Little's Law check at n = 10: W = 1.23 + 1.4 = 2.63 s → L = 0.333 · 2.63 = 0.88 judgements in the system on average.
Measured reality check: with 3 concurrent interviews on one 8B (before speculative decoding, longer service), server time per turn was p50 5.35 s / p90 7.7 s {M}, higher than M/M/1 predicts for ρ ≈ 0.2 — because turns are bursty (synchronised starts), follow-up calls add load and the per-turn server time includes STT and more than one model call. Limitation: real arrivals are not Poisson; use the model for direction, measure for numbers.
:::

::: example Worked example: tokens per interview and per day {E}
Live judge: ~130 output tokens per answer (measured ~128) × 25 answers ≈ 3,250 output tokens per interview; at 200 tok/s ≈ 16 s of decode per interview. Prompts ≈ 2,000 tokens × 25 ≈ 50,000 prefill tokens (mostly cached prefix).
Background: plan (0 for banks, ~40 s compact domain plan), evidence, M5, re-scoring (~1.0 s × 20 answers), summary: on the order of 60–120 s of 27B time per interview (report ready 38–50 s after the interview in Round 6c {M}).
One background lane → ≈ 30–60 interviews per hour of background capacity if work is spread evenly — the background lane, not the live lane, bounds *daily* throughput; the live lane bounds *concurrency*.
:::

## F. Algorithms and data structures

**Percentile computation** (`latency_report.py`, monitoring `_percentile`): sort and index (O(n log n)); for streaming data a t-digest or HDR histogram would bound memory.

**Timing marks.** Both orchestrators call `mark(step)` at named points of a turn (`brain.advance.assessment`, …); the timings are logged per turn, so a slow turn shows which stage was slow. LLM calls record `latencyMs` and `queueMs`; the room records per-reply audio timing (`alan_local_turn_timings`), shown on the reviewer's audio timing card.

**Load test** (`evaluation/load_test.py`): runs 1/3/5/10 interviews at once against a running Alan to measure degradation; `latency_report.py` reports p50/p95/p99 per part. (The logs report the 3-at-once result; no 10-at-once numbers are recorded.)

## G. Actual repository implementation

| Lever | Where | Measured effect |
|---|---|---|
| Shorter live JSON | `m4_domain.md` (two discarded fields removed) | ~170 → ~128 output tokens/turn {M} |
| Prefix warm-up | [[src:backend/alan/services/alan/brain/evaluator_warm_up.py]] | prompt-cache hits on the judge (log.md Round 6, no rate given) |
| Speculative decoding | gateway `--spec-type` | {{fact:spec_turn}} |
| Compact domain plan | [[src:backend/alan/services/alan/brain/compact_domain_plan.py]] | ~130 s → ~40 s {M} |
| Plan cache | [[src:backend/alan/services/alan/brain/plan_cache.py]] | re-entry immediate |
| Job priority | [[src:backend/alan/queues.py#claim_next]] | {{fact:plan_slowest}} (with other fixes) |
| Adaptive endpointing + instant ack | [[src:frontend/src/lib/endOfTurn.ts]] | {{fact:eot_first_sound}} {S} |
| TTS streaming | [[src:voice/server.py#synthesize_stream]] | {{fact:voice_first_audio}} |
| Compact DB reads | `tools/benchmark_tech_reads.py` | {{fact:bench_reads}} |
| Thinking filler | `ALAN_THINKING_FILLER_MS` 1,800 | perceived latency only |

## H. End-to-end worked example

Planning a pilot: 8 concurrent interviews during working hours, 40 interviews per day, on the existing dual-GPU PC.

1. Live lane: n = 8 → ρ ≈ 8 × (1/30) × 1.4 = 0.37 → W<sub>q</sub> ≈ 0.83 s added on average per judgement {E}; acceptable, but tails during synchronised starts will be worse — stagger start times.
2. Background lane: 40 × ~90 s ≈ 1 hour of 27B time per day {E}; fine.
3. Voice: if the cloned voice is used, the R9700 also generates speech; voice generation and background scoring compete — keep the browser voice for the pilot or measure the overlap.
4. Storage: [[q:Q36]] computes media per interview; with 40/day, a few GB per month {E}.
5. Measure with `load_test.py` at 8 and record p50/p95 before committing.

## I. Architecture and design rationale

::: tcap perf_alts | Ways to raise live capacity
| Option | Effect on latency | Effect on capacity | Cost |
|---|---|---|---|
| Speculative decoding {impl} | −40 % per turn (measured) | +~2× tokens/s | none (config) |
| Smaller/quantised live model {alt} | faster | higher | quality risk (Gemma 12B was more accurate but slower) |
| Continuous batching on the live lane {alt} | slight increase per request | much higher | server support, memory for KV per request |
| Second live GPU {alt} | same | ×2 | hardware |
| Fewer live calls per turn (fast paths) {impl} | lower | higher | engineering |

## J. Failure scenarios and edge cases

- **Synchronised bursts** (several interviews started together): queueing spikes; observed as plan waits of up to 10.2 min before the priority fixes {M}.
- **Desktop applications on the live GPU**: Gemma 12B took 8.6 s per judgement with the desktop using ~7.4 GB vs 3.3 s on an empty card {S} — VRAM contention is a performance failure mode.
- **CPU contention**: slow voice runs (6.5–7.3 s) attributed to a test browser recording camera and screen on the same PC {INF}.
- **Cold starts**: first Whisper or model call after start is slower; warm-ups mitigate.

## K. Performance analysis

Summary of measured state (synthetic interviews, one machine): live judge {{fact:spec_judge}}; server time per turn {{fact:spec_turn}} (one interview); {{fact:ds_turn_p50}} (three on one 8B, before speculative decoding); 0 model errors in 296 calls (run 3). Not measured: real-candidate latency, more than 3 concurrent interviews after the latest changes, end-to-end p99.

## L. Testing and verification

`test_tech_optimization.py` (compact reads); `tools/benchmark_tech_reads.py`; evaluation latency tools (`latency_report.py`, `load_test.py`, `evaluation/latency/*`). Performance claims in this book cite log rounds; none come from unit tests.

## M. Improvements and production considerations

{PROP} Continuous load test in CI on recorded traffic; SLOs per stage (e.g. live judge p95 < 3 s); admission control at session start based on live-lane utilisation; stagger interview starts.

## N. Common misconceptions

::: myth
**"Average latency is what users feel."** Candidates remember the slow turns; track p95/p99.
:::

::: myth
**"Two GPUs double capacity."** Here the GPUs do different jobs; live concurrency is still one card's.
:::

## O. Key takeaways

::: takeaway
1. Budget a turn: end wait + STT + judge + first audio; medians do not add.
2. L = λW always; M/M/1 shows waiting explodes as ρ → 1.
3. One live lane at S ≈ 1.4 s and one judgement per 30 s saturates around 15–20 concurrent interviews (estimate).
4. Live lane bounds concurrency; background lane bounds daily volume.
5. Every optimisation in the logs was measured before and after.
:::

## P. Interview preparation

::: interview
**Q. Capacity-plan Alan for 1,000 concurrent interviews.** [[q:Q42]] works through arrival rates, tokens, GPUs, storage and queues.

**Q. Where is the bottleneck in a voice agent turn?** [[q:Q40]].
:::

## Q. Practical laboratory

::: lab Lab 18 — measure a percentile
1. Run two short test interviews on the hands-on Alan.
2. Extract `latency_ms` for `m4_*` calls from `alan_llm_calls` (database copy).
3. Compute p50 and p95 by sorting; compare with `python evaluation/latency_report.py` output if you have a run folder.
4. Expected: p50 ≈ 1.3–2 s on the dual-GPU setup with speculative decoding.
5. Troubleshooting: with few samples, p95 is unstable — report n alongside every percentile.
:::
