# Interview Buddy architecture

Verified against local source on 31 October 2026. This describes the application as implemented;
the multi-role expansion in the SDD is proposed. No GitHub publication was performed.

## Components and boundaries

```mermaid
flowchart TD
  Candidate[Candidate browser: voice + optional editor] --> API[FastAPI routers + auth]
  Admin[Admin and reviewer browser] --> API
  API --> Session[SessionService: identity, consent, status, track]
  Session --> Jobs[Durable job rows + in-process workers]
  Jobs --> Prep[General/domain normalization or technical plan]
  API --> Orch[OrchestratorService: transcript and turn persistence]
  Orch --> General[BrainOrchestrator: general/domain]
  Orch --> Tech[TechBrain: deterministic phases and policies]
  Tech --> LLM[BrainLlmClient: model routing, HTTP pool, retry, gates]
  General --> LLM
  API --> Workspace[TechWorkspace: snapshots and visible runs]
  Workspace --> Runner[Local subprocess or Docker runner]
  Workspace --> Observer[Optional background code observer]
  Observer --> LLM
  Jobs --> Scoring[Track scoring and report pipeline]
  Scoring --> Runner
  Scoring --> LLM
  API --> Media[Local media and speech services]
  Prep --> DB[(SQLAlchemy / SQLite WAL by default)]
  Tech --> DB
  Workspace --> DB
  Scoring --> DB
```

Frontend routes are loaded with React `lazy`/`Suspense`; the shell loads first and the active page
loads on demand. Interview/editor dependencies remain substantial. Route splitting does not reduce
model inference latency, and visiting every page still downloads its respective chunks.

## Source map

| Boundary | Source | Responsibility |
|---|---|---|
| Entry/lifecycle | `backend/buddy/main.py`, `run.sh` | Startup, seeding, jobs, stale-session sweeper, SPA serving |
| Configuration/DI | `config.py`, `container.py`, `tech/config.py` | Environment settings and shared services |
| Authentication | `api/auth.py`, `security.py` | Candidate/admin identity, bind safety, media signing |
| API contracts | `api/buddy_sessions.py`, `api/buddy_tech.py`, `api/buddy_review.py` | Request validation, ownership and envelopes |
| Session orchestration | `services/buddy/session_service.py`, `orchestrator_service.py` | Lifecycle and live turn integration |
| Track selection | `tech/resolver.py`, `services/buddy/domain_track_resolver.py` | Challenge configuration and prompt readiness gates |
| Technical planning | `tech/plan.py`, `problem_bank.py`, `profile.py` | Bank selection, resume/JD relevance, deterministic plan |
| Technical live loop | `tech/brain.py`, `state.py`, `policy.py`, `clarify.py` | Transitions, intent fast paths, hints and timing |
| Workspace/execution | `tech/workspace.py`, `sandbox.py` | Snapshots, observer, test execution |
| Scoring/review | `tech/scoring.py`, `review.py`, `services/buddy/post_session_pipeline_service.py` | Evidence, adjusted scores, report and review routing |
| LLM transport | `services/buddy/brain/brain_llm_client.py`, `prompt_store.py` | Provider/model resolution, pooling, timeouts, retries and logging |
| Persistence | `db.py`, `models/`, `tech/models.py`, `queues.py` | SQLAlchemy tables and durable job state |
| Browser flow | `frontend/src/pages/interview/{InterviewFlow,Room,TechWorkspace}.tsx` | Consent/devices, voice loop, editor and heartbeat |

Paths in the table are relative to `backend/buddy` unless otherwise shown.

## Live technical turn

```mermaid
sequenceDiagram
  participant UI as Browser
  participant O as Orchestrator
  participant T as TechBrain
  participant DB as Database
  participant M as LLM
  UI->>O: Candidate answer / transcript
  O->>DB: Validate session and persist answer context
  O->>T: advance
  T->>DB: Read plan, state, relevant activity
  alt Deterministic intent or coding narration
    T->>T: Policy/template or silence
  else Free-form answer needing evaluation
    T->>M: Bounded M4 JSON request
    M-->>T: Proposed action, utterance, signals
    T->>T: Validate action and wording; fallback on failure
  end
  T->>DB: Persist state
  T-->>O: Next turn / silent / complete
  O->>DB: Persist interviewer turn and continuation data
  O-->>UI: Response
  UI->>UI: Playback / listen again
```

The editor sends debounced snapshots separately. A roughly five-second heartbeat runs policy checks
and may produce a turn. Visible tests run synchronously in an API worker; optional observer calls
run in daemon threads. Post-session hidden tests and scoring run through the durable job queue.

## Data ownership

- Session, profile snapshot, plan, interview state, turns and transcripts describe the interview.
- `tech_problems` and `tech_problem_tests` are the mutable shared question bank.
- `alan_tech_sections` records selected items and timings.
- `alan_code_snapshots`, `alan_code_runs`, `alan_tech_hints` preserve work and assistance evidence.
- `alan_tech_scores` and `alan_tech_decisions` hold adjusted scores and the locked recommendation.
- Shared report, evidence, audit and LLM-call tables support review and diagnostics.
- `alan_local_jobs` persists preparation and scoring work; local media files are outside the DB.

The full existing ER reference is [here](docs/buddy-data-er-diagram.md). Technical tables are defined in
`tech/models.py`. References use foreign-key declarations, but the SQLite connection hook currently
does not enable `PRAGMA foreign_keys=ON`; do not assume SQLite enforces those declarations.

## Concurrency and consistency

Sync FastAPI handlers run blocking DB/provider work outside the async event loop. TechBrain uses
per-session locks. Workspace rows are separate, but this does not eliminate all races: snapshot
sequence allocation reads `max/latest + 1` without a unique constraint or shared transaction lock.
The new run cooldown lock is process-local and does not cap the total number of active sandboxes.

LLM clients already reuse HTTP connections. Live/background semaphores and a priority window exist;
background work can still proceed after its maximum wait, and an already-running inference cannot
be preempted. Warm-up calls bypass normal admission. One GPU can therefore still have contention.

`db_session` commits on successful exit and keeps ORM objects usable after detaching. This review
uses explicit lightweight projections on the high-frequency activity path and loads only the last
result payload. It introduces no shared response cache, stale-state expiry policy or schema migration.

## Deployment and operational limits

The default installation is one API process, SQLite WAL, local media and in-process worker threads.
A MySQL URL is supported by configuration, but this review did not validate a remote database.
`create_all` creates missing tables; it is not a schema migration system for existing tables.

Before scaling: add migrations, DB/distributed session coordination, lease-based job recovery,
bounded sandbox/observer workers, shared object storage and separate inference capacity. Authenticate
and authorize every external entry point, define retention/deletion for candidate media and logs,
and calibrate role-specific scoring with human reviewers. These are remaining work, not changes
claimed by this optimization patch.

Backups use the existing `backend/scripts/backup.py` workflow. A restore drill should verify both
SQLite data and associated media. Shutdown/restart can lose optional daemon-thread polish/observer
work even though primary jobs are durable.

## Optional AMD deployment

In `amd_dual_gpu` mode, BrainLlmClient talks to the GPU service gateway, which forwards each tier to
its configured preloaded llama-server lane. GPU ownership, ROCm, model placement and memory budgets
stay outside Buddy. `amd_runtime.py` validates a parallel deployment at startup and supplies health
status. No deployment or unload API is called by Buddy. Two lanes use independent circuit breakers;
the background priority wait is bypassed only in this explicit profile. Candidate code uses Docker
by default and does not share the inference runtime. See [setup](docs/amd-dual-gpu.md).
