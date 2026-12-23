# How to run Alan_tech locally

This file is written for a Claude agent (or a person) setting Alan_tech up on a local machine. Read it top to
bottom once; sections 3 to 6 are the ones you act on.

Alan_tech is a local build of the Buddy AI interviewer: a FastAPI backend (`backend/`), a React UI
(`frontend/`), SQLite under `data/`, and a local LLM server that you provide. It serves the API and the UI
together on **http://127.0.0.1:8100**.

## 0. Read this first

**What has and has not been verified.** The full test suite passed on the development Mac on
28 Nov 2026 after all changes to that date: **1,720 passed, 0 failed, 0 skipped**, including the
comparisons against the original TypeScript. The tests use canned model answers, so they prove the
logic, not the quality or speed of any real model. No live interview has been run on this code.
Run the suite again on the target machine (section 4) and report any failure to the user instead of
working around it.

Concurrent LLM requests were verified on an RX 9070 XT and an AI PRO R9700. Use section 5.6 to
verify full interviews on the models and hardware you plan to use.

**Rules for the agent.**

- Never `git commit`, `git push`, or upload this code or its documents anywhere. Local files only.
- Do not edit the `vetting_engine/` reference repository if it is present.
- Do not load, replace or unload models on the GPU service without asking the user first: a deploy
  replaces whatever is loaded, and other applications may be using it.
- Do not paste secrets (`.env` values, API keys) into chat or logs.
- If a step fails, stop and say what failed with the output. Do not disable a check to get past it.

## 1. Choose how the LLM is served

| Mode | Use when | Section |
|---|---|---|
| **AMD dual GPU** | The machine has two AMD GPUs served by the Dual GPU Studio gateway ([repo](https://github.com/amanbitian/AMD-RCOM-configuration-for-dual-GPU-for-LLM)) | 5 |
| **Ollama** | One GPU, or a Mac | 6 |
| Any other OpenAI-compatible server | LM Studio, llama.cpp `llama-server`, vLLM | 6 (set `BUDDY_LLM_BASE_URL`) |

In every mode the browser talks only to Alan_tech, and only Alan_tech talks to the model server.

## 2. Prerequisites

- Python 3.11 or newer, Node.js 18 or newer with npm.
- A Chromium browser (Chrome or Edge) for the interview room. Speech recognition runs on this server
  (local Whisper, section 7.5) and Buddy's voice is one installed on the computer, so neither needs the
  internet. If Whisper is not installed, Chrome's own recognition is used, and that does need the internet.
- For AMD mode: the Dual GPU Studio service running with two models loaded (section 5).
- For Ollama mode: Ollama installed and the model pulled (section 6).
- For technical (coding) interviews on Linux or Windows: Docker, with the runner images pulled
  (`docker pull python:3.12-alpine` and `docker pull node:20-alpine`). On macOS the built-in sandbox is used.

## 3. Install

### Linux and macOS

Install without starting the server (needed before section 4, the tests):

```bash
python3 -m venv .venv
```

```bash
.venv/bin/python -m pip install -e ".[dev,whisper]"
```

```bash
(cd frontend && npm install && npm run build)
```

```bash
[ -f .env ] || cp .env.example .env
```

`./run.sh` does all four and then **starts the server**, so use it once the tests pass and `.env` is
configured (sections 5 or 6). `./run.sh --help` only prints the flags. To force a UI rebuild after
pulling new code:

```bash
REBUILD_UI=1 ./run.sh
```

### Windows (PowerShell)

On native Windows, use PowerShell from the project root. Create a Windows virtual environment in
`.venv-win`, which can coexist with a Unix `.venv` in the same checkout.

```powershell
python -m venv .venv-win
```

```powershell
.\.venv-win\Scripts\python.exe -m pip install -e ".[dev,whisper]"
```

```powershell
cd frontend; npm install; npm run build; cd ..
```

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Start the server (after configuring `.env`, sections 5 or 6):

```powershell
.\.venv-win\Scripts\python.exe -m uvicorn buddy.main:app --app-dir backend --host 127.0.0.1 --port 8100
```

The `whisper` extra installs local speech recognition (section 7.5). Its model (about 145 MB) is
downloaded on the first server start; ask the user before that download.

`.env` in the project root is read automatically on every start. Do not copy a `.venv` from another
machine; create it on the machine that runs it.

On Windows the coding rounds must use Docker: set `BUDDY_TECH_SANDBOX=docker` (the AMD profile does this
by default through `BUDDY_AMD_SANDBOX`). The local runner relies on a macOS-only sandbox.

## 4. Run the tests before the first interview

```bash
.venv/bin/python -m pytest backend/tests -q
```

On Windows:

```powershell
.\.venv-win\Scripts\python.exe -X utf8 -m pytest backend/tests -q
```

- Last full run on the development Mac (28 Nov 2026, after all changes): 1,720 passed, 0 failed,
  0 skipped.
- Tests marked "TS parity" compare against the original TypeScript and are **skipped** unless the
  `vetting_engine` repository sits next to this folder and `tools/ts_parity/node_modules` is installed.
  Skips there are expected on a machine without it.
- No test needs a GPU or a model server.

If a test fails on the target machine but passed here, suspect the environment first (Python
version, a missing package, a path with different separators), then report it to the user.

## 5. AMD dual-GPU mode

Full background: [docs/amd-dual-gpu.md](docs/amd-dual-gpu.md). This section is the short path.

### 5.1 How it is wired

Alan_tech does not use ROCm itself. The GPU service runs one `llama-server` per GPU and exposes an
OpenAI-compatible gateway (default `http://127.0.0.1:8090`). Alan_tech sends:

- **live** calls (the per-answer evaluator and follow-ups) to `/v1/<fast-lane>/interviewer`;
- **background** calls (résumé claim extraction, question planning, scoring) to
  `/v1/<background-lane>/scorer`.

Each lane has its own circuit breaker and concurrency limit, so a scoring job never delays a live answer.
Models pinned on individual prompts in the AI Prompts admin are ignored in this mode: every call goes to
the model loaded on its lane.

The GPU repository's example config names the lanes `9070xt` (Radeon RX 9070 XT, 16 GB) and `r9700`
(Radeon AI PRO R9700, 32 GB). Alan_tech's defaults are: fast lane `9070xt`, background lane `r9700`.
Check the real keys with `GET http://127.0.0.1:8090/api/bootstrap` (`catalog.lanes[].key`).

### 5.2 Start the GPU service

Follow the GPU repository's own README for drivers, `llama-server` and the model folder. Then:

```bash
python3 launch_service.py --start --config /path/to/dual_gpu.toml
```

On Windows, from that repository:

```powershell
python app.py --config .\example.dual_gpu.toml
```

Keep the gateway on loopback. It has no authentication.

### 5.3 Load two models (ask the user first)

In the GPU dashboard choose the **Coding agent** workload and a **Two models** deployment with one
model per GPU. Use these context sizes with the AMD configuration template.

| Lane | Load with a context window of at least | Why |
|---|---|---|
| fast (`9070xt`) | 8,192 (16,384 is fine) | The evaluator prompt is about 4,000 to 5,000 tokens plus 512 of output |
| background (`r9700`) | **32,768** | Planning and scoring send the whole plan and transcript; the gateway rejects a request that does not fit rather than cutting it |

The **Coding agent** workload matters: it loads the server with an uncapped reasoning budget, which the
gateway requires. A model loaded in Evaluation mode with a fixed budget is refused.

The same deployment through the API (`POST http://127.0.0.1:8090/api/deploy`), per the repository's
`API_CONTRACT.md`. It **replaces whatever is loaded**:

```json
{
  "mode": "parallel_models",
  "workload_kind": "coding_agent",
  "models": [
    {"model": "<live model name from /api/bootstrap>", "lane": "9070xt", "context_window": 16384},
    {"model": "<background model name>", "lane": "r9700", "context_window": 32768}
  ]
}
```

Which models to load: section 7.

### 5.4 Configure Alan_tech

Append the lines of [.env.amd.example](.env.amd.example) to the end of `.env` (do not replace the file).
When a name appears twice in `.env`, the **last** one wins, so appending is enough. The ones that matter:

```text
BUDDY_LLM_RUNTIME=amd_dual_gpu
BUDDY_AMD_GATEWAY_URL=http://127.0.0.1:8090
BUDDY_AMD_FAST_LANE=9070xt
BUDDY_AMD_BACKGROUND_LANE=r9700
BUDDY_LLM_NUM_CTX_FAST=8192
BUDDY_LLM_NUM_CTX=32768
BUDDY_AMD_SUPPRESS_THINKING=true
```

`BUDDY_LLM_NUM_CTX_FAST` and `BUDDY_LLM_NUM_CTX` are the **minimum** context each lane must have been
loaded with. If the startup check says a lane needs a larger context, reload that model with more; do
not lower the number to get past the check unless the user accepts shorter interviews being the limit.

### 5.5 Check, then start

Read-only readiness check (two distinct GPUs, both lanes alive, contexts large enough, both routes
answering):

```bash
./run.sh --check-amd
```

From the project root in PowerShell, with `BUDDY_LLM_RUNTIME=amd_dual_gpu` in `.env`:

```powershell
.\.venv-win\Scripts\python.exe -m buddy.amd_runtime
```

The JSON result shows `"ready": true` when both lanes pass. On Windows, start Buddy with the PowerShell
command in section 3. On Linux or macOS, start it with:

```bash
./run.sh --amd-dual-gpu
```

Alan_tech refuses to start in this mode if the check fails, and says why. `./run.sh --default` goes back
to the settings in `.env` without the AMD profile.

Open http://127.0.0.1:8100/admin/health . It shows each lane with the model, GPU and context loaded on it,
or the reason the deployment is not ready. The same data is in `GET /api/local/health` under `llm.lanes`.

### 5.6 Acceptance test on the real hardware

Do these once, in order, and tell the user the result of each:

1. `--check-amd` passes and names the two models you expect.
2. Run one background interview and one domain interview end to end (section 9).
3. In the session's LLM calls (section 9), no `m4_*` call has `is_error = 1`, and the evaluator replies
   parse (the interview keeps asking sensible follow-ups rather than repeating "could you say that again").
4. Start a second interview while the first one is being scored. Live answers must stay fast.
5. Record the per-call latencies (section 9) and give them to the user. They are the first real numbers
   for this setup.

If the live model returns empty answers or the evaluator keeps failing, the usual cause is the model
spending its short output budget on reasoning. See section 10.

## 6. Ollama mode (one GPU, or a Mac)

```bash
ollama serve
```

```bash
ollama pull qwen2.5:7b-instruct
```

`.env` (these are the defaults in `.env.example`):

```text
BUDDY_LLM_BASE_URL=http://localhost:11434/v1
BUDDY_LLM_MODEL=qwen2.5:7b-instruct
BUDDY_LLM_FAST_MODEL=qwen2.5:7b-instruct
BUDDY_LLM_NUM_CTX=16384
BUDDY_LLM_NUM_CTX_MAX=32768
BUDDY_LLM_KEEP_ALIVE=-1
BUDDY_LLM_WARM_UP=true
```

```bash
./run.sh
```

What the last three settings do:

- `BUDDY_LLM_KEEP_ALIVE=-1` keeps the model loaded between a candidate's answers. In the recorded
  sessions without it, most turns took 30 to 40 seconds because the model was reloaded and re-read the
  evaluator prompt; warm turns took 9 to 12 seconds.
- `BUDDY_LLM_WARM_UP=true` primes the evaluator prompt when a plan is ready and when an interview starts.
  When a plan is ready it also primes the follow-up writer's prompt, and it does that first, so a server
  that keeps only one prompt per model still ends up holding the evaluator's. In the one recorded
  follow-up, 9.7 s of the 10.5 s call was the model re-reading that prompt. Not measured since.
- `BUDDY_LLM_NUM_CTX_MAX` lets one over-long call use a larger window instead of a silently truncated
  prompt. Ollama reloads the model when the window changes, so only the rare oversized call pays.

On Ollama you can give the live path a smaller, faster model than planning and scoring by setting
`BUDDY_LLM_FAST_MODEL` to a different tag, or pin a model per prompt in **AI Prompts**.

## 7. Which model for which task

### 7.1 What each call needs

Sizes are measured from recorded local sessions unless marked "est.".

| Call | When | Tier / AMD lane | Input tokens | Output tokens | What it needs from the model |
|---|---|---|---|---|---|
| `m4_evaluator_fast`, `m4_domain`, `m4_tech`, `tech_hint` | After every candidate answer; the candidate is waiting | live / fast lane | 3,700 to 4,500 | about 125 (cap 384 to 512) | Fast decode, strict JSON, **no thinking** |
| `dynamic_followup` | Occasional follow-up question | live / fast lane | about 1,500 | about 15 | Fast, one plain sentence |
| `m0_claim_extractor` | Once, only for a text-only résumé | background | 2,500 + résumé | est. 500 to 1,500 | Accurate extraction into JSON |
| `m1_plan` | Once per background interview | background | about 5,000 | about 1,300 | Follows a long format spec exactly |
| `m1_domain` | Once per domain interview | background | est. 5,000 to 8,000 | est. 3,500 to 4,500 | Same, with the largest output of any call: 17 stages of JSON |
| `evidence_extractor` | After the interview | background | about 2,600 | about 600 | Faithful quoting |
| `m5_scorer_lightweight` | After the interview | background | about 1,600 | about 75 | Short classification |
| `m5_scorer`, `m5_scorer_domain`, `m5_tech` | After the interview | background | 5,000 and up; grows with the transcript | about 900 to 1,500 | Careful reasoning over the whole transcript; thinking allowed |
| `m5_scorer_summary` | After a background interview | background | about 3,400 | about 850 | Clear reviewer prose in JSON |
| `cx_scorer` | After the interview | background | about 1,700 | about 150 | Short rating |
| `m5_tier4_face`, `_curtain`, `_video` | After the interview, only if switched on | background | image + short prompt | under 300 | **A vision model** (see 7.4) |

Nobody waits on the background calls except the plan: the candidate cannot press Start until `m1_*`
finishes. Plan time is roughly output tokens divided by the model's tokens per second.

### 7.2 AMD dual GPU: starting points

Speeds below are the GPU repository's own measurements on its reference machine (`app_overview.md`,
17 Oct 2026). **Quality on Alan_tech's prompts has not been measured for any of them.** Validate with
section 5.6 before relying on a choice.

| Lane | What to optimise | Candidates measured in the GPU repo | Rough effect on Alan_tech (arithmetic from the table above) |
|---|---|---|---|
| fast, 16 GB `9070xt` | Decode speed and reliable JSON without thinking | gpt-oss-20b MXFP4: about 137 tokens/s. gemma-4-12B QAT Q4_0: about 63 tokens/s | A 125-token evaluator reply takes about 1 s at 137 tokens/s and about 2 s at 63 tokens/s, plus prompt reading |
| background, 32 GB `r9700` | Reasoning quality and long, well-formed JSON | Qwen3.8-27B Q4_K_M: about 31 tokens/s. gpt-oss-20b MXFP4: about 140 tokens/s | A 4,500-token domain plan takes about 2.5 minutes at 31 tokens/s and about 35 s at 140 tokens/s |

How to choose:

1. **Background lane first, for quality.** Start with the largest instruction-following model that fits
   32 GB with a 32,768-token context. If the 2 to 3 minute domain-plan wait is too long for the user,
   try the faster model and compare the plans and the reviewer reports side by side.
2. **Fast lane for speed, but only if it stays correct.** The evaluator must return one JSON object with
   exact enum spellings. A model that is fast but misclassifies real answers as "please repeat" makes
   the interview worse than a slower one.
3. **Reasoning models on the fast lane.** Alan_tech asks for no thinking on live calls
   (`reasoning_effort: "none"` and `enable_thinking: false`; the gateway honours both). Whether a given
   model's chat template obeys is model-specific. If the live model still reasons, its 384 to 512 output
   tokens can run out before the JSON appears. Prefer a non-reasoning model for this lane, or confirm in
   the gateway's run history that thinking tokens are zero on `m4_*` calls.
4. **Do not split one model across both GPUs.** Alan_tech rejects that deployment (no independent live
   capacity), and the GPU repository reports corrupt output for split models on its reference build.
5. Keep a note of which model was on which lane for every interview batch: Alan_tech's logs record the
   lane, the gateway's records the model.

### 7.3 Ollama: starting points

| Machine | `BUDDY_LLM_FAST_MODEL` | `BUDDY_LLM_MODEL` | Notes |
|---|---|---|---|
| 16 GB Mac or one 12 to 16 GB GPU | `qwen2.5:7b-instruct` | same | The measured baseline: about 10 s per warm turn, 90 s plan, 4 to 5 minutes scoring |
| 24 GB or more | a 7B to 8B instruct model | a 14B-class instruct model | Using two different tags lets the live path keep its own smaller window (`BUDDY_LLM_NUM_CTX_FAST`) |

Pull only what fits in memory together with a 16,384-token context. If you use a reasoning model for
planning and scoring, leave `BUDDY_LLM_THINK_CALL_TYPES` at its default so live calls are sent
`think: false`.

### 7.4 The image checks (face, background, screen)

They are **off** unless `BUDDY_LLM_VISION_MODEL` is set, and they need a model that can read images.

- Ollama: pull a vision model and set `BUDDY_LLM_VISION_MODEL` to its tag, then restart.
- AMD mode: every call goes to the lane's loaded model, and the GPU service loads models **without**
  their vision projector by default (`no_mmproj = true`). Leave the image checks off unless the
  background lane's model is a vision model loaded with its projector. A text-only model would be asked
  to judge frames it cannot see.

The rest of the fraud stack (location check, scorecard, rules) is text-only and runs in every mode.

### 7.5 Speech recognition and Buddy's voice

Speech recognition is a third model, separate from the two LLMs. It is Whisper (the `faster-whisper`
package), it runs on the CPU of the machine that runs Alan_tech, and it does not use either GPU lane.

| Setting | Default | Meaning |
|---|---|---|
| `BUDDY_STT_PROVIDER` | `auto` | `auto`: Whisper on this server when `faster-whisper` is installed, otherwise the browser's own recognition. `whisper`: the same, stated explicitly. `client`: browser only |
| `BUDDY_WHISPER_MODEL` | `small.en` | Which Whisper model. See the table below |
| `BUDDY_WHISPER_PRELOAD` | `true` | Load the model when the server starts, so the first answer does not wait for it |
| `BUDDY_WHISPER_DEVICE` | `auto` | `auto`, `cpu` or `cuda`. The installed engine supports NVIDIA CUDA and the CPU, so on the AMD machine this is the CPU |
| `BUDDY_WHISPER_CPU_THREADS` | `0` | CPU threads for recognition; `0` leaves it to the library |
| `BUDDY_WHISPER_VOCABULARY` | `true` | Tell Whisper which names to expect (tools, employers), taken from each session's interview plan. See "Vocabulary hint" below |

Why local recognition is the default: Chrome's built-in recognition sends the microphone audio to an
online service. Without Whisper, an interview on a machine with no internet has no transcript at all.

| Model | Download | Measured on the development Mac (M4, CPU, 27 Nov 2026) | Use it when |
|---|---|---|---|
| `base.en` | about 145 MB | 2 s of speech in 0.3 s; 23 s in 0.6 to 0.9 s; 69 s in 1.8 s. Model load 0.4 s once downloaded | Faster, less accurate. It misheard "idempotency key" as "item potency key" in the test clip, so expect some wrong technical terms |
| `small.en` | about 480 MB | Not measured here | Technical and domain interviews on a stronger CPU. Measure it with the speech test (section 9.1) before relying on it |

- The first start with a new model downloads it from Hugging Face. **Ask the user before that download.**
  After it, recognition needs no network: the model is loaded from the local cache first.
- Alan_tech decodes the audio itself before handing it to Whisper. This is deliberate: `faster-whisper`
  1.2.1's own file loader fails on every file with PyAV 19 ("unexpected keyword argument
  'metadata_errors'"). Do not "simplify" `speech_to_text_service.py` back to passing a file path.
- To measure recognition speed on a machine without a browser, a GPU or a model server (on macOS it
  speaks its own test clip; elsewhere pass audio files):

  ```bash
  cd backend && ../.venv/bin/python -m scripts.check_speech
  ```

- **Vocabulary hint** (`BUDDY_WHISPER_VOCABULARY`, on by default). A small Whisper model spells
  unfamiliar names by sound: on a test clip `base.en` wrote "Kubernetes" as "Cuban eats". With the
  setting on, the names in the session's interview plan (tools, employers, products from the résumé and
  the job description) are passed to Whisper as words to expect. Nothing is downloaded and recognition
  is no slower. On synthetic clips it fixed the misheard names and did not add a listed name to speech
  that did not contain it (sound-alike sentences, one-word answers, noise and silence were tried).
  **It has not been tried with a real voice**, which is why it is off. Try it on real recordings first;
  each clip is recognised twice and both texts are printed:

  ```bash
  cd backend && ../.venv/bin/python -m scripts.check_speech --session <session id> ../data/media/<session id>/utterances/*
  ```

  `--vocabulary "Kafka, Kubernetes"` gives the names by hand instead. The Health page shows whether
  the hint is on. Code: `backend/buddy/services/buddy/speech_vocabulary.py`.
- Buddy's voice is the browser's speech synthesis. A voice installed on the computer is preferred over a
  network voice (Chrome's "Google ..." voices), because a network voice starts late and does not work
  offline. The device check names the voice in use and warns when it is a network one.

## 8. Interview settings

All of these are on the **Challenges** page (http://127.0.0.1:8100/admin/challenges ).

### 8.1 Interview type

| Type | How to select | Questions come from |
|---|---|---|
| Background screen | Leave Domain and Application empty | The candidate's résumé claims, weighted by the job description |
| Domain expertise | Fill **both** Domain and Application(s) | The domain, the application(s), the job description, and the tools and experience on the résumé |
| Technical (coding) | Enable **Technical interview** on the challenge | A problem bank, chosen by target level and adapted to the candidate's warm-up result |

Keep **Embed Job Description** on so the plan is written from the job description. A résumé uploaded
as PDF or text is sent to the domain planner as text with e-mail, phone and profile links removed.

### 8.2 Question difficulty and interview depth

Two selectors on the challenge:

| Difficulty | Effect on the questions and the pass bar of each one |
|---|---|
| Easy | Early-career: everyday tasks, core features, one idea per question |
| Intermediate | Mid-level: realistic end-to-end work, reasons for choices |
| Hard | Senior: scale, failure modes, trade-offs, design decisions; follow-ups press on why |
| Auto | Read from the job description (below) |
| Not set | The interview behaves as it did before this setting existed |

| Depth | Follow-ups | Optional topics | Typical length (domain interview) |
|---|---|---|---|
| Light | At most 1 per topic, 6 in total | Skipped | About 12 questions + up to 6 follow-ups |
| Standard | The plan's own (up to 12 in total) | Asked if there is time | 17 questions + up to 12 follow-ups |
| Deep | One level deeper on every topic that has follow-ups, up to 18 in total | Always asked | 17 questions + up to 18 follow-ups |
| Auto | Easy → Light, Intermediate → Standard, Hard → Deep, from the job description | | |

**Auto** reads the job description. Years of experience decide first: the largest requirement written
as "N+ years", a range such as "3-5 years", "at least N years", or "N years" next to the word experience
(6 or more is hard, 2 or fewer is easy). Other mentions of years (contract length, age, "up to N years")
are ignored. With no such requirement, seniority words used as a job title decide (Senior, Sr., Staff
Engineer, Principal Engineer, Lead Engineer, Architect; Junior, Jr., Intern and similar). With no job
description it uses Intermediate and Standard. The value it chose and where it came from are stored on
the plan (`interviewTuning` in `alan_interview_plans.plan_json`). Auto is a heuristic: when the level
matters, set it explicitly.

If only one of the two selectors is set, the other is treated as Auto.

Difficulty is an instruction to the question planner. Depth is enforced in code after the plan is
written, so it does not depend on the model. Both apply to **new** sessions; a session whose plan is
already generated keeps what it had.

**Depth does not change scoring.** On the background screen each topic's planned follow-up budget is
also its scoring weight. Depth leaves that number alone and keeps its own follow-up counts, so the same
answers produce the same verdict at any depth. What does change is how much evidence a deeper or
lighter interview collects.

The raw setting, if you prefer the JSON box:

```json
{"interview_tuning": {"difficulty": "hard", "depth": "deep"}}
```

The technical track has its own controls instead of these two: **Target level** (L3 entry, L4 mid,
L5 senior, L6 staff) sets the starting problem difficulty and how far follow-ups escalate, and each
section can pin a difficulty from 1 to 5. Difficulty and depth above apply to the background and domain
interviews.

### 8.3 Candidates

- Add the candidate's **country** on the Candidates page. The location check compares it with the
  country the candidate says they are in; without it that check reports "not checked".
- A profile picture is only needed for the face check (7.4).
- **Résumé:** paste the text, or upload a file: PDF, Word `.docx`, TXT or Markdown, up to 10 MB. The
  text is extracted on upload and the original file is kept under `data/media/resumes/`.
- Not readable: old Word `.doc` files (save as `.docx` or PDF first) and scanned PDFs (pictures of
  pages; there is no text recognition for those). Both are refused with a message that says so.

### 8.4 Job description

On the Challenges page, paste the job description into its box, or press **Load from file** (PDF, Word
`.docx`, TXT, MD, up to 10 MB). Loading a file only fills the box, so the text can be checked and
edited; it is stored when the challenge is saved. Nothing reads the job description from a file later.

## 9. Run one interview and read the result

1. http://127.0.0.1:8100/admin/assignments → **Start interview as candidate** on a demo assignment.
   Seeded demos cover the background screen, a domain interview (PostgreSQL and Kafka) and the technical formats.
2. Pass the device check, including the **Speech test** (section 9.1). Wait for "plan ready", press
   Start, answer by voice in Chrome or Edge.
3. After the last question, scoring runs in the background. The report appears under **Sessions**.

Per-call timing for the most recent session, without touching the app (read-only):

```bash
sqlite3 "file:data/alan.db?mode=ro" "select call_type, count(*) n, round(avg(latency_ms)/1000.0,1) avg_s, round(max(latency_ms)/1000.0,1) max_s, round(avg(input_tokens)) tok_in, round(avg(output_tokens)) tok_out, sum(is_error) errors from alan_llm_calls where session_id=(select id from alan_interview_sessions order by created_at desc limit 1) group by 1 order by min(created_at);"
```

What good looks like: no errors; `m4_*` average well under the candidate's patience (a few seconds on a
GPU, about 10 s on the 7B Mac baseline); `m1_*` finishing before the candidate has completed the
device checks.

### 9.1 Check the audio before and after an interview

No interview with a real microphone had been run on this code when this was written (27 Nov 2026). The
audio path is covered by unit tests and by a real-model test with synthetic speech, not by a person
talking. Treat the first real interview as the measurement, and read these three places:

1. **Health page** (http://127.0.0.1:8100/admin/health ), Speech card: "Speech recognition: on this
   server (Whisper)" and the model shown as "loaded". "browser" there means recognition needs internet.
2. **Device check**, before every interview: the candidate presses Start under **Speech test** and says
   "I am ready to start my interview". The screen shows the words that were heard, whether this server
   or the browser recognised them, and how long it took. Continue stays disabled until the sentence is
   understood.
3. **After the interview**: Sessions → the session → Debug → Latency & Metrics → **Silence before Buddy
   replies**. One row per reply: the total silence from the candidate's last word to Buddy's first, and
   its parts (waiting for the answer to end, speech recognition, model, voice starting).

The same numbers, read-only, for the most recent session:

```bash
sqlite3 "file:data/alan.db?mode=ro" "select t.sequence_num turn, x.total_silence_ms total_ms, x.end_of_speech_wait_ms wait_ms, x.stt_latency_ms stt_ms, c.brain_processing_duration_ms model_ms, x.speech_start_delay_ms voice_ms, x.transcript_source heard_by, x.voice_name voice from alan_local_turn_timings x join alan_interview_turns t on t.id=x.interviewer_turn_id left join alan_interview_turns c on c.id=x.candidate_turn_id where x.session_id=(select id from alan_interview_sessions order by created_at desc limit 1) order by 1;"
```

How to read it:

- Total silence under 3 s feels like a conversation; over 6 s feels broken.
- "Waiting for the answer to end" is about 2.4 s by design (the pause that proves the candidate has
  finished; `BUDDY_TURN_PROFILE`, all three profiles land between 2.2 and 2.4 s). The total cannot be
  lower than that plus the model time.
- Speech recognition should be well under 1 s for a normal answer. If it is not, the CPU is busy or the
  Whisper model is too large for it.
- "Voice starting" should be near zero with an installed voice. Seconds there means a network voice.

## 10. Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Start-up fails with "AMD dual-GPU preflight failed: ..." | The message names it: gateway not reachable, not a Two models deployment, a lane not loaded, context too small, or a capped reasoning budget | Fix that one thing in the GPU dashboard, re-run `--check-amd` |
| "... needs context_window >= 32768; reload it with that budget" | Background model loaded with a smaller context | Reload that lane with 32,768 (ask the user first) |
| "Reload lane ... in Coding-agent mode" | Model was loaded in Evaluation mode | Reload it under the Coding agent workload |
| Interview keeps saying it could not understand, or follow-ups never happen | The evaluator's JSON is failing to parse, often an empty answer from a model that is still thinking | Check `m4_*` rows for `is_error` and empty responses. Try a non-reasoning model on the fast lane. As a diagnostic only, `BUDDY_AMD_SUPPRESS_THINKING=false` shows whether the opt-out is what the model objects to |
| HTTP 400 from the gateway mentioning context size | A prompt longer than the lane's context | Reload the background lane with a larger context; do not shorten prompts |
| HTTP 503 from the gateway | The lane is busy or being reloaded | Alan_tech retries; if it persists, check the dashboard for a deployment in progress |
| "Plan in progress" for many minutes | Planning is slow on this model (a domain plan is about 4,000 tokens of output) | Check the `m1_domain` row's latency; consider a faster background model or the Light depth |
| Every turn takes 30 s or more on Ollama | The model is being reloaded between turns | Confirm `BUDDY_LLM_KEEP_ALIVE=-1`; check nothing else is using Ollama with a different model or context size |
| Log line "prompt ... would not fit ... using num_ctx=..." (Ollama) | An over-long prompt; Alan_tech enlarged the window for that call | Expected for long interviews. If it happens on every call, raise `BUDDY_LLM_NUM_CTX` |
| The Challenges page has no difficulty or depth selectors | The UI bundle is older than the code | `REBUILD_UI=1 ./run.sh`, or `npm run build` in `frontend/` |
| Image checks show "not checked" | No vision model configured | Section 7.4; this is the default |
| "Old Word .doc files cannot be read" on upload | The file is the old binary Word format | Open it in Word, save as `.docx` or PDF, upload that |
| "No text could be extracted" on upload | A scanned PDF or an empty document | Paste the text instead, or export a text PDF |
| Health page says speech recognition is "browser" | `faster-whisper` is not installed, or `BUDDY_STT_PROVIDER=client` | `pip install -e ".[dev,whisper]"` in the project's `.venv`, set `BUDDY_STT_PROVIDER=auto`, restart |
| Whisper model shows "failed to load" on the Health page | The model was never downloaded and there is no network, or the name in `BUDDY_WHISPER_MODEL` is wrong | Start once with a network (ask the user first), or fix the name. Until then the browser's recognition is used |
| Speech test says "Buddy could not make out any words" | Wrong microphone selected, microphone muted, or (browser-only mode) no internet | Pick the right microphone in the browser's site settings; check the Health page says recognition is on this server |
| Buddy says "I didn't catch that" after a clear answer | Nothing was transcribed for that turn | Check the session's "Heard by" column (section 9.1) and the server log lines starting `[BuddyStt]` |
| The device check shows "a network voice" | The computer has no installed English voice | Install one in the operating system's speech settings, then reload the page |
| Long silence before every reply | Read the parts in section 9.1 | Large "Model": use a faster live model. Large "Speech recognition": smaller Whisper model or more CPU. Large "Voice starting": a network voice |
| Coding round: "sandbox" or runner errors on Linux or Windows | Docker is not running or the images are missing | Start Docker, pull the two runner images, keep `BUDDY_TECH_SANDBOX=docker` |
| Refuses to listen on a non-loopback address | Safety check: remote access needs auth on and `BUDDY_ALLOW_REMOTE=true` | Use `127.0.0.1`, or configure auth first (README) |

## 11. Where things are

| What | Where |
|---|---|
| Settings and their meaning | `.env.example`, `.env.amd.example`, `backend/buddy/config.py` |
| LLM client: routing, retries, lanes, keep-alive, warm-up | `backend/buddy/services/buddy/brain/brain_llm_client.py` |
| AMD readiness check | `backend/buddy/amd_runtime.py` |
| Difficulty and depth | `backend/buddy/services/buddy/brain/interview_tuning.py` |
| Résumé and job description file reading | `backend/buddy/api/document_text.py` |
| Question planning | `backend/buddy/services/buddy/brain/plan_generator.py` |
| Speech recognition (Whisper) | `backend/buddy/services/buddy/speech_to_text_service.py` |
| Speech recognition speed check | `backend/scripts/check_speech.py` |
| Per-reply audio timing | `backend/buddy/services/buddy/local_turn_timing_service.py`, table `alan_local_turn_timings` |
| Microphone capture and end-of-answer detection | `frontend/src/lib/answerCapture.ts` |
| Buddy's voice | `frontend/src/lib/tts.ts` |
| Live interview logic | `backend/buddy/services/buddy/brain/brain_orchestrator.py` |
| Prompts as shipped | `backend/prompts/defaults/*.md` (edit live copies in the AI Prompts admin) |
| Database and uploaded media | `data/alan.db`, `data/media/` |
| What differs from the hosted original | `docs/buddy-vetting-vs-local.md` |
| What is left to tune or fix later | `toDo.md` |
