---
id: system
num: 1
part: "Orientation"
part_blurb: "What Alan is, how its parts fit together, and how one request travels through them."
title: "Alan at a glance: architecture and the life of a request"
labels: "{impl} Every component named here exists in the repository snapshot on the cover."
summary: "Alan is one FastAPI process with in-process durable job workers, a SQLite database in WAL mode and three external local processes (dual-GPU model gateway, voice server, Docker runner). Three interview engines share one LLM client. The challenge configuration, not the job title, selects the engine."
---

## A. Learning objectives

::: objectives
After this chapter you can:

- draw Alan's system context from memory and name each process, port and protocol;
- explain the difference between the request path (synchronous, a candidate is waiting) and the job path (durable, nobody blocks on it);
- trace one candidate answer from the microphone to the next spoken question, naming the modules it passes;
- say which of the three interview engines runs for a given challenge configuration, and why a missing prompt row can change it;
- use the repository's own vocabulary (track, plan, stage, turn, M0/M1/M4/M5, lane, fidelity mode) precisely.
:::

## B. Prerequisite knowledge

You need basic Python, HTTP (methods, status codes, JSON bodies) and the idea of a database table. Everything else is introduced here and deepened later: the API layer in [[ch:backend]], storage in [[ch:storage]], background jobs in [[ch:concurrency]], language models in [[ch:llm-theory]].

Three terms appear on every page:

- **Session** — one candidate's interview, a row in `alan_interview_sessions`.
- **Turn** — one utterance, by Alan (`interviewer`) or the candidate (`candidate`), a row in `alan_interview_turns`.
- **Model stages** — M0 extracts claims from the résumé, M1 writes the interview plan, M4 judges each answer live (the *live judge*), M5 scores the finished interview; the large background model also re-scores answers ([[ch:model-stages]]).
- **Fidelity mode** — `ALAN_FIDELITY_MODE`. `production` reproduces the ported TypeScript behaviour exactly (the parity tests check this); `improved`, the default, enables the local fixes recorded in `log.md`. Many behaviours in this book exist only in improved mode, and the text says so.

## C. First-principles explanation

**What Alan is.** Alan is an automated interviewer. It reads a candidate's résumé and a job description, plans an interview, speaks questions, listens to answers, judges each answer while the interview runs, and after the interview writes a scored report that a human reviewer acts on. It also contains a separate Resume Scorer workspace. The code is a Python port of a hosted TypeScript system ("vetting engine") plus local additions that make it run on one Windows or macOS machine with local models.

**The problem the architecture solves.** An interview has two very different kinds of work:

1. *Interactive work* — a candidate has just stopped talking and is waiting. Every second of delay is felt. Here Alan needs low latency and predictable behaviour.
2. *Batch work* — extracting claims from a résumé, writing a 10-stage plan, scoring 30 turns, writing a narrative summary. Nobody watches these happen, but they must not be lost if the process restarts, and they must not steal capacity from interactive work.

A design that mixes the two on one queue and one GPU makes the candidate wait behind batch work. Alan separates them three times: by **path** (HTTP request vs durable job), by **model lane** (a small live model vs a large background model, on different GPUs in the AMD profile) and by **priority** (job ordering and a live-priority gate in the LLM client).

**Why one process.** The repository targets a single machine. One process with threads avoids a message broker, a separate worker deployment and a network hop between API and workers. The price is that locks and admission controls are process-local; `architecture.md` states plainly that scaling needs distributed coordination, not more Uvicorn workers. The local lease locks in `locks.py` ([[ch:concurrency]]) are a first step that already works across processes on one database.

**When this design is right, and when it is not.** It is right for a single interviewer box with a handful of concurrent interviews, where operability (one command to start, one SQLite file to back up) matters more than horizontal scale. It is wrong for a multi-tenant service with hundreds of concurrent interviews: there you want a shared database server, an external queue with leases, object storage for media and separately scaled inference. [[ch:performance]] calculates where the single-box design runs out.

## D. Visual explanation

::: fig sys_context

Read [[fig:sys_context]] from left to right. Browsers only ever talk to Alan. Alan alone talks to the model gateway, the voice server and Docker. This gives one trust boundary to defend ([[ch:security]]). Background work (dashed) is triggered by Alan's own worker threads, never by a browser call that waits for it.

::: fig module_layers

[[fig:module_layers]] shows the code layers. The rule "calls flow downward only" is a convention, not an enforced import rule; it holds in the files read for this book and is why the interview engines can be tested without HTTP.

::: fig dep_graph

::: fig track_tree

## E. Mathematical foundations

The quantitative idea of this chapter is a **latency budget**: the time a candidate waits after finishing an answer is a sum of stages that happen one after another.

::: eq budget
T<sub>wait</sub> = T<sub>end-of-turn</sub> + T<sub>upload+STT</sub> + T<sub>server</sub> + T<sub>TTS first audio</sub>
:::

Every term is measured in seconds. The assumption is that stages do not overlap; Alan breaks that assumption on purpose with the instant acknowledgement ([[ch:audio]]), which plays a short "Mm-hm." while the server stage runs.

::: example Worked example: where a turn's time goes
End-of-turn wait with server transcription: 1.7 s {C} (a code constant). Server time per turn after speculative decoding, which in that setup includes server-side transcription and the judge: {{fact:spec_turn}}. With the browser voice, speech starts almost at once (≈0 s). The budget is

T<sub>wait</sub> ≈ 1.7 + 1.49 + 0 ≈ 3.2 s (medians from different measurements, so a budget rather than a measured total).

The instant acknowledgement changes what the candidate *hears*. In the latency benchmark, with server transcription the first sound moved from 3,241 to 2,000 ms {S}; with a browser transcript it moved {{fact:eot_first_sound}}. Interpretation: the largest single term the candidate can feel is the end-of-turn wait, which is why Round 8 attacked it first. Limitation: medians do not add; the p95 of a sum is not the sum of p95s.
:::

## F. Algorithms and data structures

The chapter's algorithmic content is the **track decision** in [[fig:track_tree]]. It is a fixed-order rule list (first match wins):

```text
function choose_engine(challenge):
    cfg = challenge.alan_configuration          # with difficulty layers applied
    if cfg.technical_interview.enabled and prompts_active(m1_tech, m4_tech, m5_tech):
        return TECHNICAL
    if cfg.coding_round.enabled:                 # local addition
        return TECHNICAL_WITH_BANK
    if valid(cfg.domain_interview) and prompts_active(domain prompts):
        return DOMAIN                            # question_bank → bank plan
    return GENERAL
```

The check costs O(p) for p prompt keys (each a keyed lookup). The important property is not speed but **determinism**: the same configuration always gives the same engine. Its weakness is an easy-to-miss fallback — a deactivated `m4_tech` prompt turns a coding interview into a general background screen. The resolver writes a log warning (`tech/resolver.py`), but nothing tells the admin in the UI; the README calls this out, and Round 13 records the decision to keep the fallback and add a visible warning later.

## G. Actual repository implementation

| Concern | Where | Key symbols |
|---|---|---|
| Process entry and lifecycle | [[src:backend/alan/main.py#lifespan]] | `lifespan`, `_start_background_when_serving`, `check_bind_safety` |
| Settings | [[src:backend/alan/config.py#get_properties]] | `LlmConfig`, `get_properties` |
| Service lookup | [[src:backend/alan/container.py#Container]] | `Container.get(cls)` singleton map |
| Track selection | [[src:backend/alan/tech/resolver.py]] · [[src:backend/alan/services/alan/domain_track_resolver.py]] | technical first, then domain |
| Coding round for spoken roles | [[src:backend/alan/services/alan/coding_round.py]] | `coding_round` config |
| Live turn | [[src:backend/alan/services/alan/orchestrator_service.py#OrchestratorService]] | `submit_turn`, `_advance_turn` |
| LLM transport | [[src:backend/alan/services/alan/brain/brain_llm_client.py#BrainLlmClient]] | `call`, `FAST_TIER_CALL_TYPES` |
| Durable jobs | [[src:backend/alan/queues.py#enqueue_job]] | `claim_next`, `start_workers` |
| Browser shell | [[src:frontend/src/App.tsx]] | React `lazy` routes per page |

Startup order matters and is easy to get wrong. `lifespan` seeds the database, then starts job recovery, workers and the abandon sweeper **only after this process is serving its port** (`_start_background_when_serving`). Round 7 introduced this after a second process that failed to bind still claimed queued jobs and died with them ([[ch:reliability]]).

::: excerpt backend/alan/main.py | 157-168 | _start_background_when_serving

**Build, run and documentation files.** These are not code but shape how the system is built, run and understood. They were read for context (first lines and headings) and the facts used in this book were checked against the code; they are design records and guides, partly historical.

::: tcap repo_docs | Repository documents, configuration and evidence files
| File | What it is |
|---|---|
| `run.sh` | Unix start script: builds the UI if needed, serves API + UI on 127.0.0.1:8100; flags `--amd-dual-gpu`, `--check-amd`, `--default` |
| `pyproject.toml` | Python package `alan-local` with optional extras `whisper`, `resume`, `face`, `dev`; pytest path config |
| `.env.example`, `.env.amd.example` | Settings reference and the AMD profile template (`.env` itself was not read) |
| `frontend/package.json`, `vite.config.ts`, `tsconfig.json`, `index.html` | React + Vite build of the browser app (lazy-loaded routes) |
| `tools/ts_parity/package.json` | Node set-up for the TypeScript parity harness |
| `.gitignore` | Ignore rules (the folder is not a Git repository, see the cover) |
| `README.md`, `architecture.md` | Current overview and architecture notes (31 Oct 2026, updated since) |
| `SDD.md` | Software design document: implemented behaviour and a *proposed* ten-role design |
| `BUILD_GUIDE.md`, `how_to_run.md` | How Alan Tech was built from the local Alan; step-by-step set-up including Windows/PowerShell and the AMD profile |
| `PORTING.md`, `docs/alan-vetting-vs-local.md` | Conventions of the TypeScript → Python port and every known difference from the hosted build |
| `docs/alan-data-er-diagram.md` | Data model and ER diagrams |
| `docs/role-interview-flows.md` | Recommended (not implemented) flows for ten role families |
| `docs/local-alan-roadmap.md`, `toDo.md`, `offline_plan.md` | Roadmap, bug register and deferred work |
| `docs/offline-audit-findings.md`, `docs/admin-api-auth-audit.md` | Raw findings of earlier code audits |
| `docs/production-alan-data-and-latency-queries.md` | Read-only queries for the hosted MySQL build |
| `docs/amd-dual-gpu.md`, `docs/amd-validation.json` | AMD profile set-up and its validation record (31 Oct 2026 test run) |
| `docs/optimization-review.md`, `docs/optimization-benchmark.json`, `docs/optimization-benchmark-initial.json`, `docs/optimization-validation.json` | Review of the October optimisation pass and its raw benchmark output |
| `docs/alan-architecture.html` | An earlier visual architecture page |
| `log.md` | The optimisation log, Rounds 1–13 — the source of most measurements in this book |

The process serves ten routers. Their prefixes come from the `APIRouter(prefix=...)` lines: `/api` for sessions, review, interview launcher, admin and tech routes; `/api/local` for local administration. The inventory found {{fact:inv_routes}} route decorators in total, including the voice server's own routes; [[ch:backend]] covers them.

## H. End-to-end worked example

Follow one answer in a domain interview, using the names a log line would show.

1. **Capture.** The candidate stops speaking. `answerCapture.ts` sees 1.7 s of quiet after more than 1.5 s of voice (no browser transcript), so it ends the turn ([[ch:audio]]).
2. **Upload.** The room posts the audio and `answersTurnId` (the id of the question being answered) to `POST /api/alan/sessions/{id}/utterance`.
3. **Transcribe.** `SpeechToTextService.transcribe` decodes the WebM/Opus audio to 16 kHz mono and runs faster-whisper with the plan's tool names as `hotwords`.
4. **Serialize.** `_advance_turn` takes the lease lock `session-advance:{id}`; a duplicate of this answer would now get the current question back ([[fig:idempotent_answer]]).
5. **Snapshot.** The orchestrator saves the interview state (for answer continuation).
6. **Think.** `BrainOrchestrator` runs the guards (repeat answer? candidate question?), calls the live model (call type `m4_domain`, 15 s budget, fast lane) and combines its eight answer parts into a label and a 1–5 score in code ([[ch:model-stages]]).
7. **Speak.** The next question passes `clean_spoken_line`; the row is written; with a cloned voice the room streams PCM from `/tts` ([[ch:tts]]).
8. **Later.** When the session completes, a durable post-session job extracts evidence, scores on the background lane and assembles the report ([[ch:verdicts]]).

## I. Architecture and design rationale

::: tcap arch_alts | Single-process design compared with two alternatives
| Criterion | Alan today: one process + DB-backed jobs | API + Redis queue + worker fleet {alt} | Serverless functions + managed queue {alt} |
|---|---|---|---|
| Operability | one command, one SQLite file | broker and workers to run | provider-managed, cold starts |
| Durability of jobs | rows survive restart | depends on Redis persistence | managed |
| Latency isolation | thread lanes + LLM gate | separate worker pool | separate functions |
| Horizontal scale | no (process-local admission) | yes | yes |
| GPU locality | direct loopback to gateway | network hop | usually remote GPU |
| Fit for Alan's target | strong (one interviewer box) | over-built | poor (local models) |

The original hosted build used BullMQ on Redis with a separate worker process (the `queues.py` docstring says so). The local port replaced that with database rows. {INF} The likely reason is the local-only goal recorded in `offline_plan.md`: nothing external to install, and job state backed up together with the data it acts on.

## J. Failure scenarios and edge cases

| Failure | What happens now | Remaining weakness |
|---|---|---|
| GPU gateway down at startup | Alan starts, logs it, Health shows models unavailable (Round 13); `ALAN_REQUIRE_LLM_AT_STARTUP=true` restores refusal | live interviews fail at the first model call until the gateway returns |
| Second Alan process on the same port | it cannot bind, so it never starts workers (Round 7) | none known |
| Process crash mid-job | rows left `active` are reset at startup or by the janitor ([[ch:concurrency]]) | optional daemon-thread work (observer, warm-ups) is lost |
| Missing prompt row | track falls back (technical → general) with a log warning | an admin-visible warning is planned, not implemented |
| Non-loopback bind with auth off | refused at startup (`check_bind_host`) | none for this case |

## K. Performance analysis

Measured end-to-end figures for this architecture come from the live runs on the dual-GPU machine: run-3 live evaluator {{fact:run3_judge_p50_domain}}, and after speculative decoding {{fact:spec_turn}} per turn with one interview at a time. Under three concurrent interviews on one 8B model, server time per turn was {{fact:ds_turn_p50}}. These are synthetic interviews (scripted candidates, synthesised audio for the first answer only); no real-candidate production latency has been measured. [[ch:performance]] turns these into a capacity model.

## L. Testing and verification

The backend suite reports {{fact:tests_pass}} on the snapshot. The 379 skips are parity tests that need the original TypeScript repository. Architecture-level checks that matter for this chapter:

- `test_api_smoke.py` — the app starts and core routes answer;
- `test_route_parity.py` — the Python routes match the TypeScript route table;
- `test_gap_durable_jobs.py`, `test_locks.py` — jobs and cross-process locks;
- `test_amd_runtime.py` — gateway readiness validation.

Missing: no automated test starts the real voice server, GPU gateway and Docker together; those paths were verified by hand in the live rounds.

## M. Improvements and production considerations

{PROP} For a multi-machine deployment: a server database with real migrations (today `create_all` plus additive column repair), lease-based job claiming that does not rely on a shared SQLite file, object storage for media, and a gateway that schedules across many GPUs. {PROP} A startup warning when a challenge's configured track would silently fall back.

## N. Common misconceptions

::: myth
**"More Uvicorn workers = more capacity."** Session locks, the live-priority gate and job workers live inside one process. Several processes would each run their own gate and workers against one database; the lease locks protect answer submission and question banks, but nothing coordinates GPU admission across processes.
:::

::: myth
**"The job title decides the interview."** The challenge's `alan_configuration` decides ([[fig:track_tree]]).
:::

## O. Key takeaways

::: takeaway
1. Alan is one FastAPI process with daemon worker threads, SQLite in WAL mode and three helper processes reached over loopback.
2. Interactive and batch work are separated by path, by model lane and by priority.
3. The configuration selects one of three engines; a missing prompt changes the engine with only a log warning.
4. Improved fidelity mode holds the local fixes; production mode keeps ported behaviour for parity tests.
5. Background threads start only after the process owns its port.
6. All measured latencies in this book come from synthetic interviews on one dual-GPU PC.
:::

## P. Interview preparation

::: interview
**Q. Why do the job workers run inside the API process?** Because the deployment target is one machine: no broker, one file to back up, job rows in the same transaction scope as the data they change. The cost is no horizontal scaling. Full system-design treatment: [[q:Q41]].

**Q. What would break first at 50 concurrent interviews?** The single live GPU lane — see the capacity calculation in [[q:Q42]].
:::

## Q. Practical laboratory

::: lab Lab 1 — map the running system
**Prerequisites.** The hands-on Alan running on 127.0.0.1:18120 (test data in `data/my-interview` only).

**Steps.**

1. `curl http://127.0.0.1:18120/api/local/health` — read which model lanes, STT and TTS providers are reported.
2. `curl http://127.0.0.1:18120/api/local/jobs` — see recent job rows with `attempts` and `maxAttempts`.
3. Run `python docs/masterclass/source/inventory.py` and open `generated/inventory.json`; count routes per file.

**Expected output.** Health lists the live and background lanes; jobs show `completed` rows for plans and post-session work; the inventory prints {{fact:inv_files}} files.

**Verify.** Match each process in [[fig:sys_context]] to an entry in the health output.

**Troubleshooting.** 401 means authentication is on: log in through the UI or use an admin token. An empty jobs list on a fresh database is normal.
:::
