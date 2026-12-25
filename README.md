# Interview Buddy

Buddy is a local interview application with three tracks: resume/background verification,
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
- [Prompt guide](backend/prompts/README.md), [porting map](PORTING.md), [data model](docs/buddy-data-er-diagram.md).

## Running it, and which model to use

**One command (this Windows PC, both AMD GPUs):**

```powershell
python main.py
```

It starts the Dual GPU gateway and loads both models (Qwen3-8B on the RX 9070 XT for live judging,
Qwen3.8-27B on the R9700 for planning and scoring), then the cloned-voice server, Docker for coding
rounds, and Buddy on http://127.0.0.1:18120 (rebuilding the interface if its source changed), and opens
the browser. Ctrl+C stops everything it started, in order. Closing the window or killing the launcher
also stops it all, so no GPU or port is left in use. Parts already running are reused and left running.

| Command | What it does |
|---|---|
| `python main.py --check` | Checks that everything needed is in place; starts nothing |
| `python main.py --status` | Shows what is running |
| `python main.py --stop` | Stops a stack left running |
| `python main.py --no-voice` / `--no-docker` / `--no-browser` | Leaves that part out |
| `python main.py --no-gateway --llm-url http://127.0.0.1:11434/v1` | Uses another model server instead (e.g. Ollama) |
| `python main.py --help` | Lists all options: ports, model files, data folder, gateway paths |

**On your phone or another computer (same Wi-Fi):**

```powershell
.\.venv-win\Scripts\python.exe backend\scripts\serve_lan.py
```

Then open **https://interviewbuddy.local** on any device. The first run asks for a password; sign in with
`admin@alan.local`. It uses `.env` and `data/alan.db`, so stop the normal server first. The browser warns once per
device, because the certificate is made on this computer: continue past it, or install
`data/lan/interviewbuddy.local-authority.crt` on that device. Another name: `--name mybuddy`. The model gateway must be
running with both models loaded, as for the normal server.

The data (database and media) of `python main.py` is in `data/my-interview/`, logs in `data/logs/`. Buddy runs in strict
offline mode on 127.0.0.1 with no login. The settings are at the top of `main.py`.

[how_to_run.md](how_to_run.md) is the step-by-step guide: install, tests, Ollama mode, **AMD dual-GPU
mode** (`./run.sh --amd-dual-gpu`, details in [docs/amd-dual-gpu.md](docs/amd-dual-gpu.md)), which model
suits which call, and troubleshooting.

## Question difficulty and interview depth

Each challenge can set **Difficulty** (easy / intermediate / hard / auto) and **Depth**
(light / standard / deep / auto) on the Challenges page. Auto reads the level from the job description.
Difficulty shapes the questions and their pass bar; depth sets the number of follow-ups and whether
optional topics are asked, and is enforced in code. Not set = the interview behaves as before.
Stored as `alan_configuration.interview_tuning`; logic in
`backend/buddy/services/buddy/brain/interview_tuning.py`.

## System design interview

Every question in **System design & LLM** has an **Interview with Buddy** button. Buddy asks the question by voice,
follows up, challenges weak choices, and gives a hint or explains an idea when asked ("give me a hint", "explain it to
me"). At the end it writes the same report as a full practice interview, because it is one: 45 minutes for a
question with a full solution, 15 or 30 for a short one. Logic in `backend/buddy/services/buddy/blueprint/design_bank.py`;
the questions and expected points come from `frontend/src/pages/design/topics`.

## Full practice interview

**Mock Interview → Full interview** runs a whole interview by voice for a role, a resume, a job description, or both.

- **You choose** the role, level, company, length, difficulty, and if you like the sections and coding topics. The card on the right shows the exact plan before you start.
- **Sections:** coding (with an editor and real tests), system design, case study, projects, skills and behaviour. The role and company decide the usual mix. Where a company does not publish its rounds, the page says "Estimate".
- **Now or later:** book a time and join from 10 minutes before it.
- **After it:** a score for each section with your own words as proof, better answers, a study plan, and one extra round on your weak spots.
- **Three ways to practise:** Learn teaches one idea without a score, Coach gives hints and a score, Real is like the real thing.
- **Hiring mode** (switch `blueprint_hiring`) is built but off. Its scores must first be compared with about 100 interviews that people have reviewed.

Load two models before you start, both in Coding agent mode: Qwen 4 35B on the r9700 (context 49152) and Qwen3 8B on the 9070xt (context 8192). The start page tells you when something is missing. Coding needs Docker Desktop.

| Where | What |
|---|---|
| `docs/interview-blueprint-plan.md` | The plan: flow, rules, scoring, edge cases |
| `docs/scorer-report.md` | How well the scoring model scores |
| `docs/rubrics-and-harness.md` | The rules for questions, follow-ups and scores, how they are tested, and what to improve next |
| `docs/interview-models.md` | Which model runs the interview, and why |
| `docs/interview-simulation.md` | The test interviews on both GPUs, and what they changed |
| `docs/company-packs.md` | What is known about each company's interview, with sources |
| `backend/buddy/services/buddy/blueprint/` | The code and the question banks |
| `tools/blueprint_simulator.py` | Checks the rules on thousands of random setups, without a model |
| `tools/realism_check.py` | Lets the model write questions for nine made-up candidates, or for real resumes in a CSV file (`--csv`), and checks how realistic they are ([rules](docs/question-writing.md)) |
| `tools/talk_check.py` | Tests Buddy's follow-up questions and scores with real resumes (`--csv`) and six kinds of answers ([rules and results](docs/rubrics-and-harness.md)) |
| `backend/scripts/blueprint_gpu_sim.py` | Whole interviews with made-up candidates on the real models |

## Coaching

| Page | What it does |
|---|---|
| **Pre Buddy** | A plan for every day until your interview, from your goal, level, time and deadline. It says how ready you are, and why. |
| **Skill map** | What you have shown for each topic, and what your job needs. |
| **What Buddy remembers** | Everything Buddy keeps about you. Correct it, delete it, or switch it off. |
| **Project deep dive** | An interview about one project of yours, from its README or files. Lines with passwords or keys are left out. |
| **Company rounds** | All interviews of one company, one after another or on different days. |
| **Admin: Question check** | What Buddy can ask, how each question did in its tests, and 40 answers to score yourself. |

New questions are drafts. Only the ones that pass the checks are asked. The code is in `backend/buddy/services/buddy/coach/` and `questions/`.
Run every check with `python scripts/check.py quick`.

## Resume Scorer

Open **Resume Scorer** in Buddy's admin navigation. Upload a PDF, DOCX, TXT, or Markdown document, or create a draft. Buddy shows the original extraction, checks resume presentation, and can match the saved revision to a pasted job description, a Buddy challenge, or a dated sample of job postings. Use the Editor to apply individual suggestions, confirm factual changes, compare saved versions, and download a single-column PDF or DOCX.

Install the export, second-parser, and OCR rasterization libraries in Buddy's existing virtual environment using `python -m pip install -e ".[resume]"`. OCR also needs a local Tesseract installation with the requested language data. Native text extraction, deterministic checks, and editing work with the base application. Tesseract is used only for pages without usable text, with a four-page OCR limit per PDF. A missing parser comparison or missing model judgment reduces assessment coverage, and a score is withheld when critical checks are unavailable.

Resume evaluation uses Buddy's configured model only when it is served on loopback. Resume jobs use a separate worker, prefer interactive rewrites, and use the background model lane in the AMD profile. Model prompts and replies for this workspace are excluded from Buddy's LLM content logs. Uncheck **Use the local model** to run CPU-only checks. This workspace has separate database rows and stores originals under `data/resume-originals/` by default. Resume assessments do not change interview tracks or recommendations.

Market snapshots are manually imported JSON arrays of job postings with `title`, `description`, and optional `employer` fields. Buddy deduplicates postings and reports the sample date, size, and employer count. The resulting frequencies describe the sample. If you replace the model behind a stable endpoint alias, update `BUDDY_RESUME_MODEL_REVISION` to invalidate cached semantic judgments.

## Trending questions and mock interviews

Buddy stays offline. **Admin → Trending questions** is the only place it goes online, and only
when you press **Go live**: that one search starts a local SearXNG container (DuckDuckGo through
`ddgs` if Docker or SearXNG is not available; neither needs an API key), reads up to 8 public pages
about the company and role, has the local model list the questions those pages report (each one is
checked against the page text, so invented questions are dropped), saves them with their source
links, then stops the container and goes offline again. Nothing runs on a timer. Sites behind a
login or that forbid automated reading (Glassdoor, LinkedIn, Blind, LeetCode) are skipped, and so
are sites that refuse automated readers. `BUDDY_LIVE_RESEARCH=false` removes the option.

Install the backup search with `python -m pip install -e ".[research]"`. The first live search
downloads the `searxng/searxng` image. To use a SearXNG you already run, set `BUDDY_SEARXNG_URL`.

Use the saved questions offline in a challenge's configuration:

```json
{
  "mock_interview": true,
  "question_bank": "trending",
  "trending": {"company": "Google", "role": "Backend Engineer", "count": 10}
}
```

`question_bank: "trending"` applies on the domain track. On the technical track, give a
`tech_discussion` section `"questions": "trending"` (optionally `round_types`, e.g.
`["system_design"]`). Questions switched off on the Trending questions page are not used.

`mock_interview: true` makes it a practice interview: no fullscreen, any screen-share surface,
and switching tabs or windows and copy/cut/paste are allowed. They are still recorded (Audit Log on
the session page, with `mockInterview: true`; only character counts, never clipboard text), but
they do not raise the integrity counters that feed the proctoring score. Copy/cut/paste and window
switches are now recorded in normal interviews too, where tab switches and fullscreen exits still
count as before.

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

## AMD dual-GPU mode

With Dual GPU Studio running and one model preloaded on each GPU:

```bash
./run.sh --check-amd
./run.sh --amd-dual-gpu
```

On native Windows, use the [PowerShell setup and start commands](how_to_run.md#windows-powershell).
The switch routes live interview calls and background scoring to separate GPU lanes. Use
`./run.sh --default` to return to existing settings. See [AMD setup and compatibility](docs/amd-dual-gpu.md)
and [configuration template](.env.amd.example) for lane keys, context, Docker runners and validation.
Both lanes have been verified with concurrent structured-output requests on an RX 9070 XT and an AI PRO R9700.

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
| `BUDDY_LLM_BASE_URL`, `BUDDY_LLM_MODEL` | Local/OpenAI-compatible provider and default model |
| `BUDDY_LLM_FAST_MODEL` | Model for live calls |
| `BUDDY_LLM_NUM_CTX` | Local context budget |
| `BUDDY_LLM_NUM_CTX_MAX` | Largest window one oversized call may be given instead of a truncated prompt (Ollama only) |
| `BUDDY_LLM_WARM_UP` | Prime the live evaluator's prompt at plan-ready and interview start (general, domain and technical tracks). On the general and domain tracks the follow-up writer's prompt is primed too at plan-ready, before the evaluator's |
| `BUDDY_FIDELITY_MODE` | `improved` for fixes; `production` for legacy parity |
| `BUDDY_TECH_M1_LLM` | Optional background plan polish; default false |
| `BUDDY_TECH_OBSERVER_LLM` | Optional background code observer; default true |
| `BUDDY_TECH_HINT_LLM` | Optional hint rewording; default false |
| `BUDDY_TECH_SANDBOX` | `local` or `docker` code runner |
| `BUDDY_STT_PROVIDER`, `BUDDY_TTS_PROVIDER` | Speech recognition and synthesis providers |
| `BUDDY_AUTH_DISABLED` | Local convenience; must be false for shared use |
| `BUDDY_ALLOW_REMOTE` | Explicit non-loopback deployment permission |
| `BUDDY_LLM_VISION_MODEL` | Vision-capable model for the three fraud-stack image checks; unset = those checks stay off |
| `BUDDY_FACE_MODELS_DIR` | Directory holding `det_10g.onnx` + `adaface_ir_101.onnx` for in-process face matching (`.[face]` extra); default `data/models/face` |
| `BUDDY_REALITY_DEFENDER_API_KEY` | Voice-clone detection (hosted service + `ffmpeg`); unset = reported as "not checked" |

With authentication enabled, create an admin using
`cd backend && ../.venv/bin/python -m scripts.create_admin you@example.com`.
Media uses local storage and signed URLs. Durable preparation/scoring jobs live in
`alan_local_jobs`. The architecture is intended for one API process: its session locks and admission
controls are process-local. Scaling requires distributed coordination, not just more Uvicorn workers.

## Fraud stack (M5 v4)

Ported from vetting_engine `develop` @ `5653beaea` (2026-11-25, `SCORER_PROMPT_VERSION = SC-6.0`)
together with idempotent `/start`, claim upserts, `stt_outage` events and screen snapshots; the full
account is in [docs/buddy-vetting-vs-local.md](docs/buddy-vetting-vs-local.md). It runs after the tiered
verdict on the **general background screen only** — the domain and technical tracks keep their own
scoring, as upstream. Each layer is switched on by its prompt row:

| Layer | Prompt key | Local default |
|---|---|---|
| Location check (said-country extractor + five-problem classifier) | `m5_location_extractor` | on |
| Reviewer scorecard (verdict locked in code, snapped back if the model disagrees) | `m5_scorer_summary` | on |
| Face verification / background analysis / screen recording analysis | `m5_tier4_face`, `m5_tier4_curtain`, `m5_tier4_video` | off until `BUDDY_LLM_VISION_MODEL` is set |
| Voice analysis | none (API key) | off until `BUDDY_REALITY_DEFENDER_API_KEY` is set |

A fraud verdict from any image or voice check makes the session FAKE; a location problem holds a REAL at
UNCERTAIN. A session that is INCOMPLETE at Tier 1 or Tier 2 skips everything after it. The session page
has a **Scorecard** tab, Health shows which layers are on, and Candidates accepts a profile picture (the
reference photo for face verification). A domain-expertise demo challenge is seeded next to the others.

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

On 27 November 2026, after the fraud-stack port, the suite passed **1,589 tests with none skipped**,
with the TypeScript parity harness installed (`tools/ts_parity/node_modules`) against vetting_engine
`5653beaea` and the optional `face` packages present. No live-model run, real vision model, face-model
files, `ffmpeg` or Reality Defender key was available, so those paths are covered by fakes only.

Implemented in this review: compact database reads for polling/activity, one seed metadata lookup,
route-level frontend loading, atomic run cooldown and consistent UTF-8 code-size limits.
The synthetic benchmark measured 7.34 → 0.53 ms for the state run lookup and 8.05 → 1.09 ms for
activity loading. These helpers exclude network, transcription, LLM generation and speech playback.
See the review for raw results, previous behavior, remaining bottlenecks and rollback instructions.
