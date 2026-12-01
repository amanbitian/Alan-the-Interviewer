---
id: concurrency
num: 5
part: "Backend and data foundations"
title: "Concurrency and distributed coordination: durable queues, leases and recovery"
labels: "{impl} Database-backed job queue with atomic claims, retries with exponential backoff, priority lanes, lease locks, claim tokens, startup and periodic recovery. {theory} Race conditions, deadlock, consistency models. {alt} Brokers, monotonic fencing tokens, distributed tracing."
summary: "Jobs are rows. Workers claim them with a compare-and-set UPDATE, retry with exponential backoff, and finish only if their claim token still matches. Lease locks in alan_locks coordinate threads and processes with bounded waits. A janitor resets orphans every 2 minutes and a startup sweep re-enqueues stranded sessions."
---

## A. Learning objectives

::: objectives
- Explain the producer–consumer pattern and how a table becomes a durable queue.
- Prove that Alan's claim cannot give one job to two workers.
- Explain leases, lease expiry and fencing tokens, and the exact guarantee Alan's claim token gives.
- Identify the race conditions Alan closes and the one `architecture.md` says remains.
- Design retry policies with exponential backoff and jitter, and compute their worst-case delay.
- Reason about deadlock with Alan's two-level locks.
:::

## B. Prerequisite knowledge

Threads and locks; ACID and the check-then-act problem ([[ch:storage]]). A **race condition** is a bug whose outcome depends on the timing of concurrent operations. **Mutual exclusion** means at most one actor is inside a critical section.

## C. First-principles explanation

**Producer–consumer.** Producers create work items; consumers process them; a buffer decouples their speeds. A *durable* buffer survives crashes, so accepted work is never lost. Brokers (Redis/BullMQ, RabbitMQ, SQS) provide this as a service. Alan's local port uses its database: every job is a row in `alan_local_jobs`, and worker threads poll it. This works because the database already gives atomic updates and durability, and the job rate is small (a few jobs per interview).

**Claiming without double work.** Two workers may both see the same due job. The fix is a *compare-and-set* (CAS): a write that succeeds only if the row is still in the expected state. `UPDATE … SET status='active' WHERE id=? AND status='waiting'` returns rowcount 1 to exactly one worker, because the database applies writes one at a time ([[fig:claim_race]]).

**Leases.** A lock held by a process that crashes is held forever unless it expires. A **lease** is a lock with an expiry time: the holder must finish (or renew) before it ends, after which others may take it. Leases trade safety for liveness: if a holder is merely *slow*, not dead, two holders can overlap. The classic defence is a **fencing token**: a number that increases with every grant and that the protected resource checks, rejecting writes with an older token.

**Alan's claim token.** Each claim stores a random UUID in `claim_token`; `_finish` writes only `WHERE claim_token = <mine>`. If the janitor reset the row and another worker re-claimed it, the late worker's final write matches zero rows ([[fig:fencing_token]]). This protects the *job row*. It does not stop the late worker's *side effects* (rows it wrote while running), because those writes do not check the token. Alan's processors are written to be re-runnable (upserts, delete-and-replace of report rows), which is the other half of the defence.

**Recovery.** Crash recovery needs two sweeps: *orphan reset* (rows stuck in `active` whose worker is gone or too old go back to `waiting`, without charging an attempt) and *stranded-session recovery* (a session left `preparing` or `processing` with no live job gets one enqueued).

**Deadlock** needs four conditions: mutual exclusion, hold-and-wait, no preemption, circular wait. Alan breaks *circular wait* by always acquiring in one order (process-local lock, then database lease) and breaks *no preemption* through bounded waits (`LockTimeout`) and lease expiry.

**Consistency models.** Within one SQLite file every committed write is immediately visible to new transactions: *strong consistency*. Distributed variants (eventual, causal, read-your-writes) become relevant only once data is replicated, which Alan does not do. A useful local analogue is the UI: the browser polls `/tech/state` every few seconds, so its view is *eventually* consistent with the server.

## D. Visual explanation

::: fig job_states

::: fig claim_race

::: fig fencing_token

::: fig lease_lock

::: fig worker_lanes

::: fig chart_backoff

## E. Mathematical foundations

**Exponential backoff.** After failed attempt n (1-based) the job waits

::: eq backoff
d<sub>n</sub> = b · 2<sup>n−1</sup>,  total wait before the last try = b·(2<sup>A−1</sup> − 1)
:::

for base b and A attempts. Claim extraction: b = 5 s, A = 3 → waits 5 s and 10 s, at most 15 s of backoff plus three run times. LLM calls use d<sub>n</sub> = 0.2·2<sup>n</sup> s + U(0, 0.1) s; the uniform jitter spreads retries of many clients so they do not hit a recovering server in lockstep (the "thundering herd").

**Worst-case LLM call time** for a background call type with timeout T and r retries: (r+1)·T plus the sleeps. For `m5_scorer` (120 s budget, 1 retry, timeout multiplier 4 for local models): (1+1)·480 s + 0.2 s ≈ 16 min per provider leg {E} — the code comment explains the 120 s choice from hosted measurements.

**Lease safety window.** A crashed holder blocks others for at most the lease L (60 s default for `held`, 300 s for `session-advance`). A slow-but-alive holder overlaps another holder if its critical section exceeds L; Alan keeps locked sections short (milliseconds to a model call) relative to L.

## F. Algorithms and data structures

**Claim (simplified from `claim_next`).**

```text
candidates = SELECT id FROM jobs WHERE status='waiting' AND next_run_at <= now
             [lane filters] ORDER BY priority, next_run_at, created_at LIMIT 10
for id in candidates:
    token = uuid4()
    if UPDATE jobs SET status='active', claim_token=token, attempts=attempts+1,
              locked_by=host:pid, started_at=now
       WHERE id=:id AND status='waiting'   → rowcount == 1:
        return load(id) with token
return None                                  # sleep POLL (1 s) or until woken
```

*Safety*: exactly one UPDATE per row can see `status='waiting'`. *Liveness*: a loser tries the next candidate; up to 10 per poll. *Cost*: one indexed SELECT plus ≤ 10 single-row UPDATEs.

**Lease acquire (`locks.held`).** Local `threading.Lock` (cheap ordering of threads in one process) → INSERT lease row; on IntegrityError → UPDATE takeover WHERE `expires_at < now`; else sleep 50 ms and retry until `wait_s`. Release deletes the row only if `owner` still matches. Polling costs one or two statements per 50 ms per waiter — acceptable for rare contention, wasteful for heavy contention (where a notification mechanism would be better).

**Dedupe on enqueue.** `(queue, job_key)` is unique. Enqueue with an existing *live* key returns False; with a *finished* key it resets the row and runs again. Passing `transaction=` writes the job inside the caller's transaction, so "data change + job" commit together — the essence of the *transactional outbox* pattern.

## G. Actual repository implementation

::: excerpt backend/alan/queues.py | 311-349 | claim_token

Recovery and periodic sweeps:

| Mechanism | Symbol | Trigger | Effect |
|---|---|---|---|
| Orphan reset at start | [[src:backend/alan/queues.py#reset_stale_active]] | startup | `active` rows older than 600 s, or whose worker pid on this host is dead → `waiting`, attempt refunded |
| Janitor | [[src:backend/alan/queues.py#_janitor_loop]] | every 120 s | same reset with 1,800 s threshold; daily LLM-log body purge |
| Stranded sessions | [[src:backend/alan/queues.py#recover_stuck_sessions]] | startup | re-enqueue claim extraction / post-session where no live job exists |
| Start only when serving | [[src:backend/alan/main.py#_start_background_when_serving]] | after bind | a process that lost the port never claims jobs |
| Lease locks | [[src:backend/alan/locks.py#held]] | answer submit, question bank, resume save | cross-process mutual exclusion, bounded wait |

Lanes (from `start_workers`): `ALAN_JOB_WORKERS` (default 2) general workers that exclude technical plans and scorecards, one reserved technical-plan worker, one scorecard worker, one résumé worker when the Resume Scorer is enabled, and the janitor. In improved mode the general lane orders by a `CASE`: claim extraction (plans) 0, pre-session 1, post-session 2, other 3, scorecard 4 — "jobs in the order someone is waiting on them", in the code's own words.

Other concurrency primitives worth knowing:

- `TechBrain._lock(session_id)` — per-session `threading.Lock` around a technical advance.
- `BrainLlmClient` — bounded semaphores for live and background calls and a condition variable for the AMD background queue ([[ch:llm-serving]]).
- `run_cooldown` — `_run_lock` + dictionary in `tech/workspace.py` ([[ch:backend]]).

## H. End-to-end worked example

Alan crashes while scoring session S.

1. 10:00 — post-session job J for S: worker A claims it (token tA), session status `processing`.
2. 10:03 — power loss. Row J: `active`, `locked_by = host:4711`, attempts 1.
3. 10:05 — restart. `startup()`: `reset_stale_active()` sees pid 4711 is not alive on this host → J back to `waiting`, attempts 0, `last_error` += "reset after restart".
4. `recover_stuck_sessions()`: S is `processing` and J is live (`waiting`) → nothing extra enqueued (no duplicate).
5. After the port is bound, workers start; a worker claims J (token tB) and runs it from the beginning; the processor rewrites evidence and report rows.
6. Result: one completed report, no double scoring, no lost job. If the post-session job instead fails twice (its `attempts=2`), it ends `failed` and the session is marked FAILED with an audit entry ([[ch:verdicts]]).

## I. Architecture and design rationale

::: tcap queue_alts | Durable queue options
| Criterion | DB rows + polling {impl} | Redis/BullMQ {alt} | Managed queue (SQS) {alt} |
|---|---|---|---|
| Extra infrastructure | none | Redis + worker process | cloud account |
| Atomic with data writes | yes (same DB, `transaction=`) | no (two systems) | no |
| Latency to pick up | ≤ 1 s poll (or wake event) | push, ms | long-poll, ms–s |
| Visibility timeout / lease | stale reset (600/1,800 s) | lock renewal | visibility timeout |
| Throughput ceiling | tens of jobs/s on SQLite | 10<sup>4</sup>+/s | very high |
| Ordering/priority | SQL `ORDER BY CASE` | priority queues | FIFO queues only |

{INF} For an interviewer that creates a handful of jobs per interview, the operational simplicity and transactional enqueue outweigh broker throughput.

## J. Failure scenarios and edge cases

- **Slow but alive worker past 1,800 s.** The janitor resets the row and another worker starts the same job; two copies run until the first finishes. The claim token prevents the late status write, not the duplicated work. {INF} The threshold is long because plans and scoring legitimately take minutes on a local GPU.
- **Clock skew across hosts.** Lease expiry uses each process's clock; on one machine this is moot.
- **Processor raises non-retriable errors.** Retried anyway until `max_attempts`; the job runner does not classify errors (the LLM client does).
- **Snapshot sequence race** — still open (architecture.md); see [[ch:storage]].
- **Poison job** — fails `max_attempts` times and stays `failed`; `/api/local/jobs` shows `last_error`.

## K. Performance analysis

Measured effect of the ordering change: "Due plan jobs now run before scoring jobs" (Round 3), together with Round 3's compact-planner repairs, preceded the slowest plan with 15 sessions created at once falling {{fact:plan_slowest}} (live run 3). The later plan → verdict → summary priority (Round 4) was not re-measured under that load. Polling costs one indexed query per worker per second when idle, negligible on SQLite. The real throughput limit is the background GPU lane, which serves one request at a time in the AMD profile ([[ch:llm-serving]]).

## L. Testing and verification

`test_gap_durable_jobs.py` (10 tests: enqueue dedupe, retries with backoff, failed state, recovery sweep), `test_locks.py` (2 tests: acquire and expiry takeover). The "start background work only when serving" rule was checked live in Round 7 ("a second process on a taken port no longer claims jobs; checked live"); no test references `_serving_pid` by name. Tests run jobs synchronously with `run_pending()` rather than threads, which makes them deterministic. Missing: a stress test with several processes on one database file; a property-based test that random interleavings of claim/finish/reset never lose or double-complete a job.

## M. Improvements and production considerations

{PROP} Monotonic fencing tokens (an integer version incremented on every claim) checked by processors' writes would also guard side effects. {PROP} Lease renewal (heartbeat) for long jobs instead of a fixed 1,800 s threshold. {PROP} Push wake-ups through a database notification (PostgreSQL `LISTEN/NOTIFY`) at multi-node scale. {PROP} Distributed tracing (OpenTelemetry spans from request to job to model call); today correlation is by session id in logs, `alan_llm_calls` and the audit log.

## N. Common misconceptions

::: myth
**"A lease lock guarantees mutual exclusion."** Only if every holder finishes within the lease. Slow holders need fencing.
:::

::: myth
**"Retries are free."** Each retry re-sends the whole prompt to the GPU; Alan caps retries per call type and uses one retry for long scoring calls.
:::

## O. Key takeaways

::: takeaway
1. A table + CAS UPDATE + index on (status, next_run_at) is a correct durable queue at low rates.
2. Claim tokens make late finishers harmless to the job row; idempotent processors handle side effects.
3. Leases bound the damage of crashes; bounded waits turn hangs into errors.
4. Backoff doubles per attempt; jitter de-synchronises clients.
5. Recovery = orphan reset + stranded-session re-enqueue + start-only-when-serving.
6. Priority by "who is waiting": plans, then verdicts, then narrative.
:::

## P. Interview preparation

::: interview
**Q. Two workers, one job — what guarantees exactly-once execution?** Nothing does in general; Alan gives at-most-one *concurrent claim* and at-least-once *execution* with idempotent processors. [[q:Q12]] has the full argument.

**Q. Design a lease with fencing for job processing.** [[q:Q13]].
:::

## Q. Practical laboratory

::: lab Lab 5 — watch a claim race in a test
1. From `backend`, run `..\.venv-win\Scripts\python.exe -m pytest -q tests/test_gap_durable_jobs.py tests/test_locks.py`.
2. Expected: all tests pass.
3. Exercise: write a test that enqueues one job, then calls `claim_next()` from two threads started together (use a `threading.Barrier`). Assert exactly one returns a job.
4. Verify by also asserting the row's `attempts == 1`.
5. Troubleshooting: SQLite in-memory databases are per connection; use the test fixture's file database.
:::
