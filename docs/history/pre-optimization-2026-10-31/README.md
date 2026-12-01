# Alan Tech (local)

**Alan, specialised for technical interviews.** A copy of the local Python Alan with a third interview
track, `technical_interview`, that runs FAANG-style interviews by voice with a shared code editor:

- **Coding** — problem bank, clarifications answered from a table, approach → code → test → complexity →
  follow-ups, graded hint ladder, Alan stays quiet while you code, Python and JavaScript executed in a
  sandbox, hidden and large-input tests, adaptive difficulty after a warm-up.
- **Verbal technical screen** — spoken questions on concurrency, databases, APIs, debugging, testing; no
  editor.
- **System design** and **behavioral** sections, and candidate questions.
- **A hire level for a target level** (L3–L6): the model rates each rubric dimension with quoted
  evidence; code applies test results, hint penalties and the bar table and locks the decision.

It also closes every item in the local Alan bug register (face check, durable jobs, auth and media
signing, thinking switch, live-call priority, …). Start with **[SDD.md](SDD.md)** (design) and
**[BUILD_GUIDE.md](BUILD_GUIDE.md)** (how it was built, how to run and extend it).

Backend: Python (FastAPI + SQLAlchemy, SQLite by default). UI: React + antd. LLM: Ollama (or any
OpenAI-compatible server). The general and domain tracks of Alan still work unchanged:

| Stage | What runs |
|---|---|
| Session | create → claim extraction (M0 / deterministic resume normaliser) → chronology engine → M1 interview plan → consent → device check → start |
| Interview | BrainOrchestrator stage machine, M4 per-turn evaluator (v13 acks), dynamic follow-ups, tone gate, answer continuation / supersede, wait-and-resume, domain-expertise track |
| Integrity | proctoring events, network telemetry, face snapshots, liveness, identity consistency |
| Post-session | evidence extraction, M5 claim scorer → aggregator → tiered rules → lightweight tier → summary writer, CX scorer, counter rules, track scores, final report, risk flags, routing |
| Review / admin | reviewer session list + detail (report, transcript, summary, cost, debug, dispositions, rescore), monitoring dashboard, AI prompt admin, policies |

The mapping from every TypeScript file to its Python module is in [PORTING.md](PORTING.md).

## Docs

| Doc | What |
|---|---|
| [SDD.md](SDD.md) | **Alan Tech design**: architecture, live loop, policy engine, sandbox, scoring, data model, API, gaps closed |
| [BUILD_GUIDE.md](BUILD_GUIDE.md) | **How Alan Tech was built**, how to run, configure, test and extend it |
| [conversation/tech_interview.md](conversation/tech_interview.md) | The original Alan Tech product proposal |
| [docs/alan-vetting-vs-local.md](docs/alan-vetting-vs-local.md) | How the hosted Alan works vs this local one, every difference, and how parity was verified |
| [docs/local-alan-roadmap.md](docs/local-alan-roadmap.md) | Improvement roadmap and bug register for local Alan, with a fix plan per item |
| [docs/production-alan-data-and-latency-queries.md](docs/production-alan-data-and-latency-queries.md) | Where production Alan stores each kind of data, plus read-only SQL for latency, models, cost and transcripts |
| [docs/alan-data-er-diagram.md](docs/alan-data-er-diagram.md) | Alan data model and ER diagrams (from vetting_engine) |
| [docs/admin-api-auth-audit.md](docs/admin-api-auth-audit.md) | Admin API auth audit (from vetting_engine) |
| [backend/prompts/README.md](backend/prompts/README.md) | The default prompt set and how to import production prompts |

## Quick start

```bash
# 1. a local model (Ollama)
ollama pull qwen2.5:7b-instruct

# 2. run (creates .venv, builds the UI on first run, seeds a demo candidate + challenge)
./run.sh
```

Open **http://localhost:8100** (Alan Tech uses 8100 so it can run next to the original Alan on 8000).
- **Assignments → "Start interview as candidate"** on an *Alan Tech* challenge runs a technical interview; the other demo challenge runs the original background screen (Chrome/Edge: both use the browser's speech recognition and voice).
- **Sessions** shows the reviewer report once post-session scoring finishes.
- **Health** shows LLM reachability, models and missing prompts.

Dev mode with hot reload: `RELOAD=1 ./run.sh` for the API and `cd frontend && npm run dev` for the UI (http://localhost:5174).

## Configuration (`.env`)

See [.env.example](.env.example). The important ones:

| Variable | Default | Notes |
|---|---|---|
| `ALAN_LLM_BASE_URL` | `http://localhost:11434/v1` | Any OpenAI-compatible server. When it is Ollama the native `/api/chat` is used so `num_ctx` is honoured |
| `ALAN_LLM_MODEL` | `qwen2.5:7b-instruct` | M0/M1/M5 and any prompt without a model |
| `ALAN_LLM_FAST_MODEL` | same | M4 / follow-ups (the live hot path) |
| `ALAN_LLM_NUM_CTX` | `16384` | Must hold the biggest prompt (M1/M5 ≈ 6–8k tokens) |
| `ALAN_STT_PROVIDER` | `auto` | `auto` = faster-whisper when installed (`uv pip install faster-whisper`), else the browser transcript; `whisper` / `client` force one |
| `ALAN_TTS_PROVIDER` | `browser` | `say` = render Alan's voice with macOS `say` |
| `ALAN_FIDELITY_MODE` | `improved` | `production` reproduces the hosted build exactly, bugs included |
| `ALAN_AUTH_DISABLED` | `true` | Set `false` for anything shared, then create a login: `cd backend && ../.venv/bin/python -m scripts.create_admin you@example.com` |
| `HOST` / `ALAN_ALLOW_REMOTE` | `127.0.0.1` / `false` | `run.sh` refuses a non-loopback `HOST` unless `ALAN_ALLOW_REMOTE=true`, and always with auth disabled |

Background jobs (claim extraction, post-session scoring) are rows in the `alan_local_jobs` table, so a
restart loses nothing; `GET /api/local/jobs` lists them. Media URLs are HMAC-signed (verified when auth
is on). Prometheus metrics: `GET /metrics`. Backups: `cd backend && ../.venv/bin/python -m scripts.backup`
(SQLite online backup + `data/media` tarball into `data/backups/`, pruned after `ALAN_BACKUP_RETENTION_DAYS`).

Per-prompt models: in **AI Prompts**, point any prompt at a model from `alan_ai_models`. You can mix a
larger model for M1/M5 and a smaller one for M4, as the hosted build mixes providers.

## Prompts

Production system prompts live only in the hosted `alan_brain_prompts` table, not in the TypeScript repo.
`backend/prompts/defaults/` holds stand-ins written from each step's output schema and parser (see
[backend/prompts/README.md](backend/prompts/README.md)). To use the real ones:

```bash
cd backend
../.venv/bin/python -m scripts.import_prompts prompts_export.json --as-global --model qwen2.5:7b-instruct
```

## Tests

```bash
.venv/bin/python -m pytest
```

Includes Python ports of the TypeScript unit tests for the M5 aggregator / tiered rules / counter rules,
M4 v13 ack planner, orchestrator features, role resolver, M1 normalisers and domain interview helpers.

## Local replacements for hosted services

| Hosted | Local |
|---|---|
| Anthropic / OpenAI | local model via `BrainLlmClient` (hosted providers still work if keys are set and a prompt pins `claude-*` / `gpt-*`) |
| Cartesia STT/TTS | browser speech APIs, or faster-whisper / macOS `say` |
| Dyte recording, GCS | browser MediaRecorder → `data/media/` served at `/api/alan/media/…` |
| BullMQ + Redis worker | in-process job threads (`alan/queues.py`) |
| GrowthBook, Mixpanel, Prometheus | code defaults, debug logs, in-memory metrics (`/api/alan/_metrics`) |
| MySQL | SQLite (`ALAN_DATABASE_URL` accepts MySQL too) |
