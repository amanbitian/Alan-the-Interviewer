# Interview Buddy — Build and Run Guide

This guide covers three things:

1. **How Buddy Tech was built from the local Buddy**, step by step, so the work can be reviewed or
   repeated (for example on a fresh copy of Buddy, or when porting it into vetting_engine).
2. **How to run, configure and test it** on one machine.
3. **How to extend it**: new problems, new languages, new formats, better models.

The design itself (why each piece works the way it does) is in [SDD.md](SDD.md).

---

## Part A — How it was built

### A.0 Starting point and ground rules

| | |
|---|---|
| Source | `Buddy/` — the local Python port of the vetting_engine Buddy interviewer (FastAPI, SQLAlchemy, React + antd, Ollama) |
| Target | `Alan_tech/` — a copy; **`Buddy/` and `vetting_engine/` were not modified** (vetting_engine was only read, to check production behaviour) |
| Spec | `conversation/tech_interview.md` (product design), `docs/local-buddy-roadmap.md` (bug register), `conversation/reduce_latency.md` (latency study) |
| Baseline | 614 tests passing in the copy before any change |

### A.1 Copy the project

```bash
cd "AA searchV3 4 june"
rsync -a --exclude .venv --exclude 'data/' --exclude node_modules --exclude frontend/dist \
      --exclude __pycache__ --exclude .pytest_cache --exclude .DS_Store --exclude .env \
      Buddy/ Alan_tech/
cd Alan_tech && cp .env.example .env
uv venv .venv --python 3.13 && uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q          # baseline: 614 passed
```

`data/` (database, recordings) is deliberately not copied: Buddy Tech starts with a clean database.

### A.2 Shared plumbing first (so later work never collides)

Done before anything else, because several streams of work touch the same files:

1. **Settings** in `backend/buddy/config.py`: `BUDDY_FIDELITY_MODE` (default `improved`), the latency knobs
   (`BUDDY_LLM_FAST_BASE_URL`, `BUDDY_LLM_NUM_CTX_FAST`, `BUDDY_LLM_THINK_CALL_TYPES`, `BUDDY_LLM_KEEP_ALIVE`,
   `BUDDY_LLM_LIVE_PRIORITY_WINDOW_S`, `BUDDY_LLM_BACKGROUND_MAX_WAIT_S`, `BUDDY_LLM_WARM_UP`,
   `BUDDY_LLM_JSON_SCHEMA`), security (`BUDDY_ALLOW_REMOTE`, `BUDDY_MEDIA_URL_TTL_SECONDS`), backups, and
   `BUDDY_STT_PROVIDER=auto`.
2. **Test conftest** (`backend/tests/conftest.py`): pins `production` fidelity for the parity suite and
   provides an `improved_mode` fixture.
3. **Declared extensions** (`backend/tests/buddy_tech_extensions.py`): the tables, columns, DTO fields and
   routes Buddy Tech adds on purpose. The parity tests (which compare against the TypeScript sources)
   read this list instead of being weakened.
4. **Track hooks** in shared services (SDD §3.1): session stamp, plan job, brain dispatch, post-session
   dispatch, `tech_state` column, router include, `silent` flag on next-turn responses.

### A.3 Close the existing gaps (three parallel streams)

Each stream owned a disjoint set of files.

| Stream | Items | Main files |
|---|---|---|
| LLM client and latency | B2, B10, B12, C1–C4, JSON-schema output, tech call types | `brain/brain_llm_client.py`, `brain/response_evaluator.py`, `brain/brain_orchestrator.py` |
| Jobs, security, register bugs | B3, B6, B8, B9, B11, B14–B18, backups, `/metrics`, env docs | `queues.py`, `security.py`, `run.sh`, `main.py`, `api/media.py`, `scripts/create_admin.py`, `scripts/backup.py`, … |
| Frontend integrity and login | B1, B4, B13, B6 login page | `lib/faceTracker.ts`, `pages/interview/integrity.ts`, `lib/media.ts`, `LoginPage.tsx`, `liveness_service.py` |

Then, in the main stream: B5 (turn numbering), B7 (`endedAt` = end of speech), and **B20**, found
while testing (a device-check re-run after a mid-interview refresh rolled the session back to `ready`).
Each production bug is fixed only in `improved` mode, with a test in each mode. The status of every
item is in SDD §16.

### A.4 Build the tech track backend (`backend/buddy/tech/`)

Built in this order, each step testable on its own:

| # | Step | Check before moving on |
|---|---|---|
| 1 | `constants.py`, `models.py`, `resolver.py` | Tables create; config normalises |
| 2 | `sandbox.py` (harness + grading + isolation) | Correct/wrong/syntax/timeout/network/write cases in Python and JS |
| 3 | `bank/` content + `problem_bank.py` (expected values from reference solutions) | Every reference solution passes all its tests; brute force fails the large test |
| 4 | `state.py`, `clarify.py`, `policy.py` (pure code) | Unit tests for intents, matcher, every tick rule |
| 5 | `llm.py` + six prompts in `backend/prompts/defaults/` | Prompts seed as active globals |
| 6 | `plan.py` | Deterministic plan without the LLM; polish validated |
| 7 | `brain.py` | Whole interview through the API with the LLM unreachable |
| 8 | `workspace.py`, `review.py`, `api/buddy_tech.py` | Snapshots, runs, reviewer payload |
| 9 | `scoring.py` | Locked decision with rule-based fallbacks |
| 10 | `scripts/seed.py`: bank + demo challenges | Fresh DB shows 4 demo challenges |

Then the same interview against the real local model, then in headless Chrome. Each pass found
something worth fixing: evidence-reference validation, a probe-repetition guard, a stale-state race
between candidate turns and policy ticks, unattempted sections dragging the score down, an invented
fact in the LLM-written opening, and B20.

### A.5 Build the frontend

| File | What |
|---|---|
| `frontend/src/api/tech.ts` | Typed client for the tech endpoints |
| `pages/interview/TechWorkspace.tsx` | Problem panel + CodeMirror editor + test results + hint button |
| `pages/interview/Room.tsx` | Tech mode: layout, `silent` replies, quiet phases, 5 s tick, policy interjections |
| `admin/BuddyReviewer/TechReviewTab.tsx` + `SessionDetail.tsx` | Reviewer score card, code replay, runs, hints, decision log |
| `pages/local/ProblemBankPage.tsx` + nav + route | Problem bank admin |
| `pages/local/ChallengesPage.tsx` | Buddy Tech block in the challenge editor |

New dependencies (exact versions): `@uiw/react-codemirror@4.23.6`, `@codemirror/lang-python@6.1.6`,
`@codemirror/lang-javascript@6.2.2`, `@mediapipe/tasks-vision@0.10.18`. The MediaPipe model and WASM are
copied into `frontend/public/models/` so the face check works offline.

### A.6 Ports

Buddy Tech defaults to **8100** (API + UI) and **5174** (Vite dev), so it can run next to the original Buddy
(8000 / 5173).

---

## Part B — Run it

### B.1 Prerequisites

| Need | Version used | Notes |
|---|---|---|
| macOS or Linux | macOS 27 | `sandbox-exec` jail on macOS; on Linux use `BUDDY_TECH_SANDBOX=docker` for real isolation |
| Python | 3.13 (≥ 3.11) | via `uv` |
| Node.js | 20 | builds the UI; also runs candidates' JavaScript |
| Ollama | any recent | `ollama serve` |
| Chrome or Edge | recent | browser speech recognition and voice |
| Docker | optional | `BUDDY_TECH_SANDBOX=docker` |

### B.2 First run

```bash
cd Alan_tech
ollama pull qwen2.5:7b-instruct          # or a stronger model, see B.4
./run.sh                                 # venv, deps, UI build, DB + seed, serves http://localhost:8100
```

The seed creates the demo candidate (Priya Raman), the problem bank (11 coding, 5 technical discussion,
2 design, 4 behavioral) and four demo challenges, all assigned to the candidate:

| Challenge | Format | Level |
|---|---|---|
| Buddy Tech — Software Engineer L4 coding | warm-up + coding | L4 |
| Buddy Tech — Backend Engineer L4 technical screen | résumé deep dive + 2 spoken topics chosen from the job description, no code | L4 |
| Buddy Tech — Senior Engineer L5 full loop | coding + behavioral | L5 |
| Buddy Interview — Senior Backend Engineer | original Buddy background screen | — |

### B.3 Take an interview (with your microphone and speaker)

1. Open **http://localhost:8100 → Assignments**, pick a Buddy Tech challenge, **Start interview as
   candidate** (Chrome/Edge).
2. Consent → device check (camera, mic, screen share, speaker test) → **Start interview**.
3. Answer the background question aloud. The problem appears with an editor.
4. Talk as you would to a person: ask clarifying questions, explain your approach, say "I'm done" when
   finished. While you code, Buddy stays quiet unless you speak to him or a hint/time rule fires. Use
   **Run tests** and **Ask for a hint** in the editor.
5. When it ends, open **Sessions → the session → Technical interview** for the decision, score card, code
   replay and the log of how each turn was handled. Scoring takes about 1–3 minutes on a 7B local model.

What to check the first time you test voice (not yet done with a real mic): Buddy's voice plays; your
answer is transcribed live; after you stop talking Buddy replies (~5 s for an LLM turn, instantly for
clarifications); while you type silently Buddy doesn't interrupt; a hint or time check interrupts only
when you're not talking.

### B.4 Configuration

All settings are in `.env` (documented in `.env.example`). The ones that matter most:

| Setting | Default | Notes |
|---|---|---|
| `BUDDY_LLM_MODEL` / `BUDDY_LLM_FAST_MODEL` | `qwen2.5:7b-instruct` | Background vs live models |
| `BUDDY_LLM_FAST_BASE_URL` | empty | A second Ollama (`OLLAMA_HOST=127.0.0.1:11435 ollama serve`) for live calls keeps their prompt cache hot |
| `BUDDY_FIDELITY_MODE` | `improved` | `production` reproduces hosted Buddy's bugs (used by parity tests) |
| `BUDDY_TECH_SANDBOX` | `local` | `docker` for shared servers |
| `BUDDY_TECH_M1_LLM` | `false` | Background polish of problem intros with the model; off because key-point probes cover it and it can compete with the first live turn |
| `BUDDY_TECH_FILLER_ACK` | `true` | Say "Okay." when a reply takes longer than ~0.9 s |
| `BUDDY_TECH_HINT_LLM` | `false` | Reword hints to the candidate's code (validated) |
| `BUDDY_TECH_OBSERVER_LLM` | `true` | Background code reading during quiet stretches |
| `BUDDY_STT_PROVIDER` | `auto` | Uses faster-whisper when installed: `uv pip install --python .venv/bin/python faster-whisper` |
| `BUDDY_AUTH_DISABLED` | `true` | Set `false` + `JWT_SECRET` + `backend/scripts/create_admin.py` before exposing |

Model choice per prompt is set in **AI Prompts** (e.g. point `m5_tech` at a stronger model). Suggested
Ollama env: `OLLAMA_KEEP_ALIVE=-1 OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 OLLAMA_NUM_PARALLEL=2`.

| Machine | Live (`m4_tech`) | Scoring (`m5_tech`) |
|---|---|---|
| 16 GB | `qwen2.5:7b-instruct` | same |
| 32 GB | a 27B dense or ~4B-active MoE, thinking off | 27B, thinking on |
| 48 GB+ / NVIDIA | `qwen3.6:35b-a3b` (MoE), thinking off | `qwen3.8:27b` |

### B.5 Configure a challenge

**Admin → Challenges → edit → "Technical interview — Buddy Tech"**: enable, choose the format
(`coding`, `coding_with_warmup`, `tech_screen`, `system_design`, `behavioral`, `full_loop`), the target
level, languages and candidate feedback. For anything else (custom sections, pinned problems, hint
penalties, company FAQ) edit the raw JSON below it; see SDD §4 for every key.

### B.6 Tests

```bash
.venv/bin/python -m pytest -q                               # everything: 863 passed, 284 skipped
.venv/bin/python -m pytest -q backend/tests/test_tech_units.py backend/tests/test_tech_e2e.py   # tech only
cd frontend && npx tsc --noEmit && npm run build            # UI typecheck + build
```

The 284 skipped tests are the TypeScript parity tests. To run them, install `tools/ts_parity`
(`cd tools/ts_parity && npm install`) with `../vetting_engine` next to `Alan_tech`.

To watch a whole interview in the terminal against your local model, run the end-to-end driver
(it uses its own temporary database):

```bash
cd backend
BUDDY_LLM_BASE_URL=http://localhost:11434/v1 ../.venv/bin/python tests/tech_e2e_driver.py          # coding
BUDDY_LLM_BASE_URL=http://localhost:11434/v1 ../.venv/bin/python tests/tech_e2e_driver.py screen   # verbal screen
```

(The driver forces the LLM offline by default; edit its `BUDDY_LLM_BASE_URL` line to use the real model.)

### B.7 Operate

| Task | How |
|---|---|
| Health | **Admin → Health** or `GET /api/local/health` (LLM reachability, prompts, jobs, STT) |
| Metrics | `GET /metrics` (Prometheus text) |
| Jobs | `GET /api/local/jobs` — durable; a restart resumes them |
| Rescore | Session detail → **Rescore** (re-runs hidden tests, M5-tech and the decision) |
| Backup | `.venv/bin/python backend/scripts/backup.py` (SQLite online backup + media tarball) |

---

## Part C — Extend it

### C.1 Add a problem

**Admin → Problem bank → New problem**, or add an entry to `backend/buddy/tech/bank/*.py` (seeded on the
next start). A coding problem needs: `id`, `title`, `statement`, ≥ 4 `clarifications` with `keywords`,
a 4-level `hint_ladder`, `follow_ups` with `escalation` 1–3, `signature` (`python`/`javascript` function
names, `params`, `compare`), `starter_code`, `reference_solution.python`, and tests (≥ 1 visible, ≥ 3
hidden; add a `large` test generated by a function to catch inefficient solutions). Leave out
`expected` — it is computed from the reference solution. Then **Verify** and **Approve**.

Clarification keywords decide the fast path: list the words candidates actually say ("empty",
"duplicates", "sorted"). A question that matches no keyword goes to the LLM, which may only answer from
the same table.

### C.2 Add a language

1. `sandbox.py`: add a harness template (read the solution, find the function, run each case, print one
   JSON line per case) and an interpreter/compile command; add the language to `SUPPORTED_LANGUAGES`.
2. `constants.py`: add it to `LANGUAGES` and `LANGUAGE_LABELS`.
3. Each problem: `signature.<language>` and `starter_code.<language>`; typed languages (Java, Go, C++)
   also need a per-problem type mapping for arguments.
4. `TechWorkspace.tsx`: add the CodeMirror language package (exact version).

### C.3 Add a format or section

Add a preset to `FORMAT_PRESETS`; a new section kind needs entries in `SECTION_KINDS`,
`SECTION_DIMENSIONS`, `DIMENSION_WEIGHTS`, `CORE_DIMENSIONS`, `RUBRIC_ANCHORS`, `policy.allowed_actions`,
a handler in `TechBrain._on_candidate`, an intro in `plan.deterministic_problem_intro`, and bank content.
`tech_discussion` (the verbal technical screen) is a worked example: it reuses the design handler.

### C.4 Tune behaviour without code

| Want | Change |
|---|---|
| Fewer or later hints | `tech_policy.hint_penalty` per challenge; thresholds in `constants.HINT_STUCK_MINUTES` |
| Different bar | `constants.BAR_TABLE` |
| Different wording | AI Prompts admin (per challenge) or `backend/prompts/defaults/*.md` |
| Stricter on pasted code | add `copied_solution` to `tech_policy.red_flags_fail` (default) |

### C.5 Porting into vetting_engine (later)

The Python modules map one-to-one onto the TypeScript layout described in tech_interview.md Appendix C:
`TechTrackResolver` next to `DomainTrackResolver`, `TechBrain` next to `BrainOrchestrator`,
`TechScoringPipeline` next to `DomainScoringPipeline`, the problem tables next to `Dv2Problem`, and the
sandbox replaced by the ACC execution server client.
