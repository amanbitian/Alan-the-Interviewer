---
id: llm-serving
num: 8
part: "AI and LLM engineering"
title: "Serving and routing models: BrainLlmClient, lanes, gates, breakers and prompts"
labels: "{impl} Per-call-type timeouts and retries, jittered backoff, circuit breakers, live/background semaphores, live-priority gate, AMD dual-GPU lanes with an in-process priority queue, prompt store with 5-minute cache, JSON repair, call tracing. {alt} Cross-provider fallback for local models, request preemption."
summary: "All model traffic goes through one client. Call types are classified as live or background; live calls get the fast model, a small context and priority. Each call has a timeout and retry budget; repeated failures open a circuit breaker. On one GPU a background call waits for a quiet window; with two GPUs each tier owns a lane and background calls queue by priority inside Alan."
---

## A. Learning objectives

::: objectives
- Trace one model call through resolution, admission, retry, breaker and logging.
- Explain why timeouts and retries are set per call type, and compute a worst case.
- Explain the circuit-breaker state machine and what "half-open" means in Alan's code.
- Compare the single-GPU priority gate with the dual-GPU lane design.
- Describe how prompts are versioned, resolved per challenge and cached.
- Explain the JSON repair algorithm and its complexity.
:::

## B. Prerequisite knowledge

[[ch:llm-theory]] (prefill, decode, KV cache, thinking), [[ch:concurrency]] (semaphores, backoff). A **semaphore** with count k lets at most k holders proceed; others block until one releases.

## C. First-principles explanation

**One client for all calls.** Centralising model access gives one place to enforce budgets, priorities, logging and failure policy. Alan's `BrainLlmClient` is that place: every step — claims, plans, live judging, follow-ups, scoring, summaries, vision checks, résumé judgements — calls `call(BrainCallArgs)`.

**Two kinds of calls.** The *live tier* (`FAST_TIER_CALL_TYPES`: `m4_evaluator_fast`, `m4_domain`, `dynamic_followup`, `classification`, `tone_check`, `m4_liveness`, `m4_tech`, `tech_hint`) runs while a candidate waits. It must be short, so it gets the fast model, the fast server, a small context and a 5–15 s budget. Everything else is *background*: larger model, long budgets, and it must yield to live calls.

**Budgets per call type.** A single global timeout is wrong for both kinds: 15 s is too short for a 20,000-token plan, 240 s is far too long for a live judgement. `CALL_TIMEOUTS_MS` sets each call type's budget, scaled by `ALAN_LLM_TIMEOUT_MULTIPLIER` (default 4) for local models, and `retries_for` gives hot-path calls one retry and others three, except where `CALL_RETRIES` overrides (plans and M5 scoring: 1). The comment on `m5_scorer` records why: in hosted production, 21 % of successful calls ran past 45 s, so a 60 s budget timed out healthy calls and re-sent the whole prompt.

**Retry only what may succeed.** Retrying a 400 (bad request) repeats the same failure. Alan retries status 0 (network), 429 and 5xx, with exponential backoff and jitter ([[fig:chart_backoff]]), and never retries résumé calls (private, 45 s cap, zero retries).

**Circuit breaker.** When a dependency is down, every caller waiting for its timeout wastes time and piles load on a recovering server. A breaker counts consecutive failures; past a threshold it *opens* and calls fail immediately. After a cool-down it lets a probe through (*half-open*); success closes it ([[fig:breaker_states]]). In Alan's code, half-open is implicit: `is_circuit_open` resets the counter when the window has elapsed, so the next call proceeds as a probe.

**Priority without preemption.** A GPU cannot pause an inference mid-way to serve a more urgent one (the server offers no preemption). So priority must be enforced *before* a call starts. On one GPU (default profile), Alan holds background calls while a live call is in flight or ran in the last 60 s, up to 900 s ([[fig:prio_gate]]). With two GPUs (AMD profile), the tiers never share hardware, so the gate is skipped; instead, because the background lane serves one request at a time, background calls queue *inside Alan* in a priority list (ordinary background work first, then the optional code observer and the narrative scorecard, then résumé rewrites, then résumé analysis), so that a long optional call never blocks a verdict.

**Fallback.** For hosted models, a failed provider can fail over to a paired model of another provider (`BRAIN_FALLBACK_MODEL_PAIRS`, e.g. GPT → Claude) if keys exist. Local models have no cross-provider fallback. {INF} Sending interview data to a hosted provider because the local GPU is busy would violate the local-only goal.

**Prompts as data.** Prompts live in `alan_brain_prompts`, keyed by `prompt_key`, optionally per challenge, with a version and an active flag. The store returns the newest active row for (key, challenge), falling back to the global row, and caches it for 5 minutes; the admin UI invalidates the cache on save. Seed prompts come from `backend/prompts/defaults/*.md`. This lets prompts change without deploys, and every LLM call log records which prompt and version produced an output.

## D. Visual explanation

::: fig llm_call_path

::: fig breaker_states

::: fig prio_gate

::: fig dual_gpu

## E. Mathematical foundations

**Worst-case latency of a call** with base budget T, multiplier μ, r retries and backoff b<sub>i</sub>:

::: eq worstcall
T<sub>worst</sub> = (r + 1) · μ · T + Σ<sub>i=0..r−1</sub> (0.2·2<sup>i</sup> + 0.1) s
:::

::: example Worked example: the live judge
`m4_domain`: T = 15 s, hot path → r = 1. With the default multiplier μ = 4: T<sub>worst</sub> = 2 · 60 + 0.3 ≈ 120 s {E}. That is far beyond what a candidate tolerates; in practice live calls finish in about 1.4–2 s (measured judge {{fact:spec_judge}}), and an outage opens the breaker after 5 failures, after which calls fail in microseconds. Interpretation: the budget protects against slow-but-alive servers; the breaker protects against dead ones. Limitation: μ is a global setting; the AMD profile does not change it.
:::

**Breaker cost model.** Without a breaker, k callers during an outage of duration D each wait up to T<sub>worst</sub>. With a breaker (threshold n = 5, window w = 30 s), after the first 5 failures callers fail fast; at most one probe per 30 s waits a full timeout.

**Priority gate delay.** A background call arriving at time t waits until max(t, t<sub>last-live</sub> + 60 s) or until t + 900 s, whichever is earlier — so during an interview with a judgement every 30 s, background work in the default profile can wait up to 900 s and then proceeds anyway (logged as a warning).

## F. Algorithms and data structures

**AMD background queue** — a priority queue built from a list and a condition variable:

```text
token = (priority, unique_object)
with cond:
    waiters.append(token)
    cond.wait_for(not busy and min(waiters, key=priority) is token)
    waiters.remove(token); busy = True
try: run call
finally:
    with cond: busy = False; cond.notify_all()
```

`min` over a list is O(w) per wake-up for w waiters; it returns the first minimum in list order, which is arrival order because tokens are appended, so ties are served first-come first-served. With a handful of waiters this beats a heap in simplicity; at hundreds a `heapq` would be the right structure.

**JSON repair** (`repair_truncated_json`) for a plan cut off by `max_tokens`:

```text
for cut from len(raw) down to 1:
    if raw[cut-1] not in '}],"': continue
    candidate = raw[:cut]
    (b, k) = unbalanced '{' and '[' counts in candidate
    if b < 0 or k < 0: continue
    attempt = strip_trailing_comma(candidate) + ']'*k + '}'*b
    if parse(attempt) succeeds: return it
return None
```

Each iteration costs O(n) (balance + parse), so the worst case is O(n²) for an n-character response. n is at most a few tens of thousands of characters, and the loop usually succeeds within the last few hundred characters. Note the bracket closing order is naive (all `]` then all `}`), which can fail for deeply interleaved nesting; the loop then walks further back to an earlier boundary. The evaluator variant keeps a dangling string's content instead, because truncation inside the reasoning string is the common case there.

## G. Actual repository implementation

::: excerpt backend/alan/services/alan/brain/brain_llm_client.py | 595-622 | amd_dual_gpu

::: tcap timeouts | Selected call types, budgets and tiers (from CALL_TIMEOUTS_MS, CALL_RETRIES, FAST_TIER_CALL_TYPES)
| Call type | Stage | Budget (before ×μ) | Retries | Tier |
|---|---|---|---|---|
| `m4_domain`, `m4_evaluator_fast`, `m4_tech` | M4 live judge | 15 s | 1 | live |
| `dynamic_followup` | follow-up writer | 15 s | 1 | live |
| `classification` | quick intent | 5 s | 1 | live |
| `tech_hint` | hint wording | 10 s | 1 | live |
| `m0_claim_extractor` | M0 | 60 s | 3 | background |
| `m1_plan`, `m1_domain` | M1 | 240 s | 1 | background |
| `m1_domain_compact` | fast domain planner | 120 s | 3 | background |
| `m5_scorer` | M5 | 120 s | 1 | background |
| `m5_answer_rescore` | bank re-scorer | 60 s | 3 | background |
| `tech_observer` | code observer | 30 s | 3 | background (yields to live) |
| `resume_*` | Resume Scorer | 10 s, cap 45 s | 0 | background, loopback only |

Other implementation points:

- **Résumé isolation.** `call()` refuses résumé call types unless the endpoint is loopback and the model local, uses a separate `httpx.Client(trust_env=False, follow_redirects=False)` (no proxy from the environment), its own breaker key, and résumé prompts/replies are excluded from content logs.
- **Tracing.** [[src:backend/alan/services/alan/llm_call_log_service.py]] writes `alan_llm_calls` through one writer thread with a bounded queue (Round 7), storing the request as actually sent; bodies are purged after `ALAN_LLM_LOG_RETENTION_DAYS` (30) by the janitor.
- **Warm-up.** [[src:backend/alan/services/alan/brain/evaluator_warm_up.py]] sends the live evaluator's system prompt at plan-ready and interview start so the server's prefix cache is hot; warm-ups bypass normal admission (architecture.md notes this as a source of contention on one GPU).
- **Vision.** Tier 4 checks send images as data-URI parts; a model without vision is refused up front, never asked to "classify" a frame it cannot see.
- **Prompt store.** [[src:backend/alan/services/alan/brain/prompt_store.py]]; seed text in [[src:backend/prompts/README.md]]; version constants in `prompts/version.py`. The fast domain planner runs only if `m1_domain`'s version equals `STOCK_COMPACT_PLAN_VERSION` (Round 1: bumping one alone would move every plan to the slow prompt, ~130 s vs ~40 s {M}).
- **Startup validation** in AMD mode: [[src:backend/alan/amd_runtime.py#validate_deployment]] — parallel models, each lane alive and dedicated, two distinct devices, enough context. Since Round 13 a failure no longer blocks startup unless `ALAN_REQUIRE_LLM_AT_STARTUP=true`.

## H. End-to-end worked example

During an interview on the dual-GPU machine, three calls arrive at once: a live `m4_domain` judgement, a `tech_observer` call from another session's editor, and an `m5_scorer` for a session that just finished.

1. `m4_domain` is live → live semaphore, `local:live` breaker, `/v1/9070xt/interviewer`. Runs at once on the 9070 XT.
2. `m5_scorer` and `tech_observer` are background. The AMD branch puts both in the background waiter list: m5 with priority 0, the observer with priority 1. The background lane is free → m5 runs first on the R9700.
3. The observer waits; when m5 finishes, `notify_all` wakes it and it runs.
4. Each call is traced to `alan_llm_calls` with call type, model alias, latency and queue time (`queue_ms`).
5. If the R9700 lane crashed, five consecutive background failures open `local:background`; live interviews continue unaffected on `local:live`.

## I. Architecture and design rationale

::: tcap gate_alts | Isolating interactive from batch inference
| Approach | Isolation | Utilisation | Complexity | Alan |
|---|---|---|---|---|
| One GPU, no priority {alt} | none | high | trivial | no |
| One GPU, live-priority gate {impl} | partial (no preemption; max wait) | medium | low | default profile |
| Two GPUs, one model each {impl} | strong (separate hardware) | each card idles part of the time | needs a gateway | AMD profile |
| One server with request priorities and preemption {alt} | strong | high | needs server support | not available in the stack used |

The measured outcome of the two-lane design is zero model errors in 296 calls in live run 3 and stable live judging while plans and scoring ran ({{fact:run3_calls}}).

## J. Failure scenarios and edge cases

| Failure | Detection | Result |
|---|---|---|
| Live lane down | connection error → retry → breaker | candidate sees an interviewer-unavailable error (metric `record_interviewer_unavailable`) |
| Background lane slow | per-call timeout | job retries per its queue policy |
| Prompt row missing | `_require_model` / store returns none | track fallback ([[ch:system]]) or call failure |
| Model emits thinking | `_strip_think_blocks` | JSON still parsed |
| Truncated JSON | `parse_or_repair_*` | partial object or a validated fallback |
| Hosted key absent | `infer_provider` + no fallback pair | local only, by design |

## K. Performance analysis

Queue time is now visible per call (`queue_ms`), which separates "the GPU was busy" from "the model was slow". Measured end-to-end effects: the live judge's median 2.0–2.3 s in runs 1–3, then {{fact:spec_judge}} after speculative decoding; zero model errors in 296 calls in run 3 {M}. The Round 6 log measured three concurrent interviews on one 8B lane: server time per turn p50 5.35 s, p90 7.7 s — evidence that the live lane, not the background lane, limits concurrency ([[ch:performance]]).

## L. Testing and verification

`test_llm_brain_client.py` (think flag per call type, fast-tier context, keep-alive, JSON format), `test_amd_runtime.py` (lane validation and the per-lane breaker keys), `test_llm_local_controls.py`, `test_brain_llm_content.py` (multimodal parts and trace redaction), `test_json_repair.py` and the parity test `test_parity_json_repair.py` (same repairs as the TypeScript build).

## M. Improvements and production considerations

{PROP} Expose breaker state and queue depth on the Health page and as metrics. {PROP} Give warm-ups normal admission on single-GPU setups. {PROP} Replace the waiter list with a heap if background concurrency grows. {PROP} Add a deadline propagated from the HTTP request to the model call so a live call never outlives the candidate's patience.

## N. Common misconceptions

::: myth
**"More retries = more reliability."** Retries multiply load during an outage. Budgets per call type plus a breaker are what keep the system responsive.
:::

::: myth
**"Priority means the urgent request interrupts the running one."** Not on this stack: priority only orders the *next* call.
:::

## O. Key takeaways

::: takeaway
1. One client; call types decide tier, budget and retries.
2. Retry only retriable statuses, with jittered exponential backoff.
3. Breakers per key (per lane in the AMD profile) fail fast and probe after 30 s.
4. Single GPU: live-priority window (60 s, max 900 s). Two GPUs: separate lanes plus an in-process priority queue.
5. Prompts are versioned database rows, cached 5 minutes, invalidated on edit.
6. Résumé inference is loopback-only, never retried and never content-logged.
:::

## P. Interview preparation

::: interview
**Q. Design admission control for a shared GPU serving interactive and batch requests.** [[q:Q23]].

**Q. A breaker keeps flapping open and closed. How do you debug it?** [[q:Q24]].
:::

## Q. Practical laboratory

::: lab Lab 8 — read the trace of one interview
1. On the hands-on Alan, finish a short test interview.
2. Query the call log (on a copy of the database): `SELECT call_type, model, latency_ms, is_error FROM alan_llm_calls WHERE session_id = '<id>' ORDER BY created_at;`
3. Expected: `m4_domain` (or `m4_evaluator_fast`) rows of 1–3 s during the interview; `m5_*`, `evidence_extractor`, `interview_summary` rows after it.
4. Verify that no live row overlaps a long background row on the same lane in the default profile (compare timestamps).
5. Troubleshooting: if bodies are empty, the retention purge ran; metadata stays.
:::
