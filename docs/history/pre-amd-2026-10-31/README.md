# Alan Tech

Alan is a local interview application with three tracks: resume/background verification,
domain expertise, and a technical interview with voice, a code editor, tests and reviewer reports.
The technical track currently targets software engineering. It does **not** yet implement ten
separate, validated role-specific assessments.

## Documentation

- [Software design document](SDD.md): implemented behavior, contracts, failure handling and proposed extensions.
- [Architecture](architecture.md): components, data flow, concurrency and deployment boundaries.
- [Role-by-role interview flows](docs/role-interview-flows.md): all ten requested roles, actual support, proposed rounds and assessment criteria.
- [Review and optimization record](docs/optimization-review.md): findings, previous behavior, changes, measurements, limitations and priorities.
- [Previous version](docs/history/pre-optimization-2026-10-31/manifest.json): exact pre-edit copies and SHA-256 checksums, including the previous README and SDD. This is a local snapshot, not a Git commit.
- [Build guide](BUILD_GUIDE.md): existing implementation history and extension guide; dated test claims there are historical.
- [Prompt guide](backend/prompts/README.md), [porting map](PORTING.md), [data model](docs/alan-data-er-diagram.md).

## Run locally

Requires Python 3.11+, Node/npm and a compatible LLM service. The macOS local runner uses
`sandbox-exec`; the Docker runner is the option for shared code-execution deployments.

```bash
ollama pull qwen2.5:7b-instruct
./run.sh
```

Open http://localhost:8100. Use Assignments → Start interview as candidate. Use Sessions for
reviewer reports and Health for provider/prompt diagnostics. `run.sh` sets up the virtual environment,
seeds local data and builds the frontend when needed. After source changes, explicitly rebuild the UI:

```bash
cd frontend
npm run build
```

For development, run `RELOAD=1 ./run.sh` and, in another terminal, `cd frontend && npm run dev`
(UI at http://localhost:5174). The API serves `frontend/dist` for the production-style local build.

## Configure an interview

Challenge `alan_configuration` determines the track, not the candidate's job title:

1. Enabled `technical_interview` object plus active `m1_tech`, `m4_tech`, `m5_tech` prompts → technical track.
2. Otherwise valid `domain_interview` domain/application plus its required prompts → domain track.
3. Otherwise → general background screen. A missing prompt can therefore change the assessment;
   check the resulting session type before inviting candidates.

Technical example:

```json
{
  "technical_interview": {
    "format": "tech_screen",
    "target_level": "L4",
    "languages": ["python", "javascript"]
  }
}
```

Formats: `coding`, `coding_with_warmup`, `system_design`, `behavioral`, `tech_screen`, `full_loop`.
Levels are L3–L6; execution supports Python and JavaScript. The default `full_loop` does not include
a system-design section: configure sections explicitly if needed. Topic preferences rank available
questions; they do not create missing role content or enforce a hard domain boundary.

## Important settings

Use `.env.example` as the configuration reference; keep credentials out of shared artifacts.

| Setting | Purpose |
|---|---|
| `ALAN_LLM_BASE_URL`, `ALAN_LLM_MODEL` | Local/OpenAI-compatible provider and default model |
| `ALAN_LLM_FAST_MODEL` | Model for live calls |
| `ALAN_LLM_NUM_CTX` | Local context budget |
| `ALAN_FIDELITY_MODE` | `improved` for fixes; `production` for legacy parity |
| `ALAN_TECH_M1_LLM` | Optional background plan polish; default false |
| `ALAN_TECH_OBSERVER_LLM` | Optional background code observer; default true |
| `ALAN_TECH_HINT_LLM` | Optional hint rewording; default false |
| `ALAN_TECH_SANDBOX` | `local` or `docker` code runner |
| `ALAN_STT_PROVIDER`, `ALAN_TTS_PROVIDER` | Speech recognition and synthesis providers |
| `ALAN_AUTH_DISABLED` | Local convenience; must be false for shared use |
| `ALAN_ALLOW_REMOTE` | Explicit non-loopback deployment permission |

With authentication enabled, create an admin using
`cd backend && ../.venv/bin/python -m scripts.create_admin you@example.com`.
Media uses local storage and signed URLs. Durable preparation/scoring jobs live in
`alan_local_jobs`. The architecture is intended for one API process: its session locks and admission
controls are process-local. Scaling requires distributed coordination, not just more Uvicorn workers.

## Validation and benchmarks

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest -q backend/tests/test_tech_optimization.py
.venv/bin/python tools/benchmark_tech_reads.py
cd frontend && npm run build
```

On 31 October 2026, the combined suite passed **868 tests with 284 skipped**, including five new
optimization regression tests. The outer execution sandbox initially blocked nested macOS
`sandbox-exec`; the existing suite passed when permitted to launch that runner. Skipped parity tests
are not verified passes. No live-model speed or ten-role end-to-end validation is claimed.

Implemented in this review: compact database reads for polling/activity, one seed metadata lookup,
route-level frontend loading, atomic run cooldown and consistent UTF-8 code-size limits.
The synthetic benchmark measured 7.34 → 0.53 ms for the state run lookup and 8.05 → 1.09 ms for
activity loading. These helpers exclude network, transcription, LLM generation and speech playback.
See the review for raw results, previous behavior, remaining bottlenecks and rollback instructions.
