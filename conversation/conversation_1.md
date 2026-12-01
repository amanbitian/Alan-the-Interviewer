# Conversation 1: Local Alan, from port to roadmap

**Document type:** Source of truth (summary record of one working session).
**Session dates:** 29 October 2026 to 30 October 2026.
**Owner:** Aman Anand.
**Writing standard:** ASD-STE100 (Simplified Technical English). Sentences are short. Verbs are active.
Each sentence gives one idea.

---

## 0. How to use this document

### 0.1 Purpose

This document records what we did in this session, and why. Use it when you forget why a decision
was made. Use it before you change a decision.

This document is a **summary**. It is not a word-for-word transcript. To get the full transcript, use
the Claude Code `/export` command in a terminal session.

### 0.2 Status labels

Each important statement has one of these labels.

| Label | Meaning |
|---|---|
| **Verified** | We checked it in code, in data or with a test. |
| **Measured** | We measured it on the local machine (Apple M4, 16 GB). |
| **Reported** | An external source states it. We did not test it. |
| **Estimate** | We calculated or judged it. It is not measured. |
| **Proposal** | It is a plan. It is not built. |

### 0.3 Locations

| Item | Path |
|---|---|
| Original product (read-only reference) | `/Users/aman_mac/Documents/AA searchV3 4 june/vetting_engine` |
| Local Python Alan | `/Users/aman_mac/Documents/AA searchV3 4 june/Alan` |
| Session documents | `Alan/conversation/` |
| Project documents | `Alan/docs/` |

### 0.4 Rule that applies to all work

**Do not commit or push to git.** The user gave this rule on 30 October 2026. Alan is a local folder.
It is not a git repository. vetting_engine has no commits from this session. This rule is also saved in
Claude memory (`no-git-push`).

---

## 1. Session timeline

| # | User request (summary) | Result | Section |
|---|---|---|---|
| 1 | Build a local Alan in Python, with a UI, on a local LLM. Include everything Alan has. | Full port built. 102 TypeScript files mapped to Python. React UI built. | §3 |
| 2 | Make sure the port works exactly like Alan. | Parity harness built. About 150 deviations found and fixed. 898 tests pass. | §4 |
| 3 | List the differences between vetting_engine Alan and local Alan (also as tables). | Difference tables written. | §5 |
| 4 | Add the md files to a new repo. Move docs from vetting_engine. Do not push to git. | Docs moved to `Alan/docs`. Comparison doc written. Nothing pushed. | §15 |
| 5 | How many models do we use? | One local model. Hosted Alan uses 6 to 7. | §6.1 |
| 6 | Cost of one interview online. | About $1 for 20 minutes. | §6.2 |
| 7 | How many interviews? Where is the transcript? | 3 stored sessions. Transcript is in `alan_interview_turns`. | §8.3 |
| 8 | Latency: production vs local. | Mechanism tables. | §7 |
| 9 | Do we need a SOTA model? | No, not for every step. | §6.3 |
| 10 | Models for 48, 32 and 16 GB VRAM. Why not Qwen 3.8? | Recommendations. Qwen 3.8 27B added after correction. | §6.4 |
| 11 | Reduce latency, as a FAANG interview answer (local, then production). | Two structured answers. | §7.3, §7.4 |
| 12 | Production table names and queries. | Query doc written. One earlier statement corrected. | §8 |
| 13 | Is local Alan computing the same latency? | Same formula. No local data yet. | §8.4 |
| 14 | How does production check that the candidate looks at the screen? | Browser-side detection. Local bug found. | §9 |
| 15 | Is the bug in local or production? MediaPipe proof? | Local bug. MediaPipe is shown by comments only. | §9.3, §9.4 |
| 16 | How are questions generated? Difficulty for domain? M-series? | Detailed explanation. No M2 or M3 in code. | §10 |
| 17 | Full business and technical walkthrough. | Lifecycle explanation. | §11 |
| 18 | Limitations, gaps, improvement scope, roadmap with bugs. | Roadmap doc with bug register B1 to B19. | §12 |
| 19 | Tune Alan for FAANG-level tech interviews. | `tech_interview.md` design doc. | §13 |
| 20 | Data storage for training. Human-like voice. | Storage design and voice plan. | §14 |
| 21 | Optimise the face detection check. | 12 optimisations and parameters. | §9.6 |
| 22 | Reduce latency further. MTP and other options. | `reduce_latency.md` with 18 experiments. | §7.6 |
| 23 | Save the conversation. | This document. | — |

---

## 2. Glossary

| Term | Meaning |
|---|---|
| **Alan** | The AI voice interviewer in vetting_engine. |
| **Authenticity track** | Interview type `non_technical_authenticity_screen`. It checks that the resume is true. |
| **Domain track** | Interview type `domain_expertise_screen`. It checks hands-on skill with one application in one domain. |
| **M0** | LLM step that extracts claims from the resume. It is skipped when the resume is structured. |
| **M1** | LLM step that writes the interview plan before the interview. |
| **M4** | LLM step that evaluates each candidate answer during the interview. |
| **M5** | LLM steps that score the interview after it ends. |
| **M6** | A planned "specificity gate". It is not built. |
| **Plan** | Ordered stages. Each stage has a primary question, an evidence bar, a depth budget and branches. |
| **Branch** | A follow-up question written in advance for one type of weak answer. |
| **decideNext** | Code that selects the next question. It is not an LLM. |
| **Tone gate** | Code that removes filler and accusatory phrases from Alan's speech. |
| **Parity test** | A test that runs the original TypeScript and the Python port on the same input, and compares the outputs. |
| **Fidelity mode** | Proposed switch: `production` copies production exactly; `improved` applies bug fixes. |
| **Prefill** | Time the model uses to read the prompt. It is limited by compute. |
| **Decode** | Time the model uses to write the answer. It is limited by memory bandwidth. |
| **Prefix cache** | Reuse of earlier prompt computation when the start of the prompt is the same. |
| **MTP** | Multi-token prediction. Extra model heads guess several tokens. The main model checks them. |
| **MoE** | Mixture of experts. Only a part of the model runs for each token. |
| **STT / TTS** | Speech-to-text / text-to-speech. |
| **Human → AI latency** | Time from the end of candidate speech to the start of Alan's audio. |

---

## 3. Part A: Build of local Alan

### 3.1 Goal and constraints

| Item | Value |
|---|---|
| Goal | Run Alan on a local machine with a local LLM. |
| Backend | Python. |
| Frontend | A UI for candidates and admins. |
| Scope | Everything that Alan has in vetting_engine. |
| Machine | Apple M4, 16 GB memory. Ollama installed. Python 3.13. Node 20. |

### 3.2 Size of the original (Verified)

| Area | Files | Lines |
|---|---|---|
| `server/services/alan` | 88 | 31,983 |
| `server/services/alan_interview` | 11 | 921 |
| Alan routes (`router/api/alan`, `alan_interview`) | 38 | 2,340 |
| Alan entities | 29 | 2,568 |
| Alan repositories | 28 | 640 |
| Admin React (reviewer, monitoring, prompts) | 4 | about 6,100 |
| Admin services (monitoring, prompt admin) | 4 | 2,160 |

### 3.3 Key discovery: the prompts are not in the repo (Verified)

All system prompts live in the production table `alan_brain_prompts`. The code loads them at run time.
The repo contains only user-message builders, schemas and parsers. The Alan guides (`.docx`) say the
same.

**Decision D1.** Write stand-in prompts from the parsers and schemas. Add an import script for the
production prompts.
**Why:** Without prompts, no LLM step can run. The parsers define the exact output that each prompt
must produce. The import script lets the team load production prompts later without code changes.

Fifteen stand-in prompts were written:
- **Before the interview:** `m0_claim_extractor`, `m1_plan`, `m1_domain`.
- **During the interview:** `m4_evaluator_fast`, `m4_domain`, `dynamic_followup`.
- **After the interview:**
  - M5 scoring: `m5_scorer`, `m5_scorer_summary`, `m5_scorer_lightweight`, `m5_scorer_domain`.
  - Supporting steps: `cx_scorer`, `evidence_extractor`, `interview_summary`.
- **Not called by current code:** `contradiction_detector`, `classification`.

### 3.4 Architecture decisions

| ID | Decision | Why | Alternative not used |
|---|---|---|---|
| D2 | FastAPI + SQLAlchemy 2 + Pydantic 2 | Mature, typed, fast to write. | Django (too heavy). |
| D3 | SQLite by default; MySQL by URL | Zero setup on a laptop. Same schema as production. | Postgres only. |
| D4 | Synchronous Python code | Much simpler to port line by line than async. | asyncio everywhere. |
| D5 | In-process thread queue instead of BullMQ | No Redis needed locally. | Redis + RQ. |
| D6 | React + Vite + antd 5 UI | Admin screens in vetting_engine use antd. Ports stay close to the original. | Plain HTML. |
| D7 | One TypeScript file maps to one Python module | Parallel porters can import each other's modules with predictable names. | Free redesign. |
| D8 | JSON data stays as dicts with TypeScript keys | Avoids mapping errors between modules. | Python classes for every type. |
| D9 | ORM attributes use database column names | One rule for every porter. | camelCase attributes. |
| D10 | One LLM client for all steps, OpenAI-compatible | Works with Ollama, LM Studio and llama.cpp. Hosted models still work with keys. | One client per provider. |

The rules are in `Alan/PORTING.md`. It has the module map and the "fidelity checklist".

### 3.5 Local replacements (Verified)

| Hosted part | Local part |
|---|---|
| Anthropic and OpenAI models | Ollama (local model). Hosted models work if a key is set. |
| Cartesia speech-to-text | Browser speech recognition, or faster-whisper (optional). |
| Cartesia text-to-speech | Browser speech synthesis, or macOS `say`. |
| Dyte meetings and recording | Browser MediaRecorder. Chunks go to `data/media/`. |
| Google Cloud Storage | Local disk at `/api/alan/media/...`. |
| BullMQ, Redis and worker process | Threads in the app process. |
| GrowthBook | Code defaults and environment variables. |
| Mixpanel and Prometheus | Logs and in-memory counters. |
| MySQL | SQLite (MySQL is supported). |
| Platform data (candidates, jobs) | Local setup pages. |

### 3.6 How the build was done

1. Write the shared foundation: config, database, DI container, errors, queue, metrics, LLM client and
   prompt store.
2. Write `PORTING.md` with naming rules and the module map.
3. Run 11 porting agents in parallel. Each agent owned a set of files.
4. Pass interface details between agents when one agent depended on another.
5. Run all tests. Import every module. Start the server. Run real interviews on the local model.

Result: about 41,400 lines of Python and 11,600 lines of TypeScript UI.

### 3.7 Problems found during the build

| # | Problem | Evidence | Cause | Solution | Why this solution |
|---|---|---|---|---|---|
| P1 | M5 returned the input text, not a score | The M5 output repeated the request JSON. | Ollama's OpenAI endpoint ignores `num_ctx`. It cut each prompt to 4,096 tokens. The system prompt was lost. | The client uses Ollama's native `/api/chat` when the server is Ollama. It warns when a prompt fills the context. | Native API honours `num_ctx`. Other servers still use `/v1`. (Verified) |
| P2 | Alan asked about a "40 percent latency reduction" that the candidate did not claim | The phrase was in the M4 prompt example. | The 7B model copied example text. | Examples now use placeholders. A rule says: never copy example wording. | Removes the source of the leak. (Verified) |
| P3 | Real answers were treated as "please repeat" | M4 output said "repeat request" for full answers. | The 7B model reacted to an old repeat request in the history. | Prompt rule: judge only the newest answer. A list of answers that are never meta-requests. | Reduced the error. It did not remove it. This is a model limit. (Measured) |
| P4 | The closing message repeated | The test script continued after the end. | The script ignored `awaiting = interview_complete`. | No code change. The UI already handles it. | Not a product bug. (Verified) |
| P5 | `realtime_token` response had no `provider` field | Response check removed unknown fields. | Field not in the response schema. | Field added to the schema. | Small fix. (Verified) |
| P6 | Changed prompt files did not reach the database | Seed skips existing rows. | Seed design. | Seed refreshes a default prompt only when the seed created it and nobody edited it. | Prompt fixes reach old installs. Admin edits stay safe. (Verified) |

### 3.8 End-to-end runs on the local model

| Run | Candidate | Plan time | Outcome | Notes |
|---|---|---|---|---|
| 1 | Fixed scripted answers | 67 s | proceed (wrong) | Before fix P1. M5 lost its prompt. |
| 2 | Scripted answers with a contradiction | 80 s | recruiter_review | After fix P1. Fraud signal "wildly wrong domain" found. Post-session 220 s. |
| 3 | LLM plays the candidate | 65 s | recruiter_review | Post-session 260 s. |
| 4 | LLM plays the candidate (after verification) | 100 s | proceed_to_next_stage | Post-session 300 s. No server errors. |

---

## 4. Part B: Verification that local Alan matches production

### 4.1 Why

The user asked: "make sure you made everything exactly as Alan works". Compile checks and a few
tests do not prove this. A side-by-side comparison does.

### 4.2 Method

1. Build a harness that runs the original TypeScript modules in Node. Use esbuild. Replace
   infrastructure imports with stubs. Location: `Alan/tools/ts_parity`.
2. Write a Python bridge: `backend/tests/parity/ts_bridge.py`. It sends the same inputs to both sides.
3. Write a "fidelity checklist" of JavaScript-to-Python traps in `PORTING.md`.
4. Run 7 verification agents. Each agent owned one area. Each agent fixed deviations in its own files.

**Decision D11.** Copy production bugs on purpose.
**Why:** The goal is "exactly like Alan". A copied bug keeps the local behaviour equal to production. A
later "fidelity mode" can switch fixes on (see §12.5).

### 4.3 JavaScript-to-Python traps (Verified)

| Trap | JavaScript | Python |
|---|---|---|
| Empty list and empty object | True | False |
| `a ?? b` vs `a or b` | Only null/undefined fall through | Any false value falls through |
| Rounding of .5 | Up toward +infinity | To the even number |
| `toFixed` | Rounds half up | `format()` rounds half to even |
| `str.replace("x", y)` | Replaces the first match only | Replaces all matches |
| `trim()` | Removes U+FEFF | Removes `\x1c`–`\x1f` and `\x85` |
| Regex `\b`, `\w`, `\d` | ASCII | Unicode |
| Global regex `.test()` | Keeps `lastIndex` | No state |
| `JSON.stringify` | `2.0` → `2`, no spaces, drops `undefined` | Different defaults |
| String length | UTF-16 units | Code points |
| `Date` | Millisecond precision | Microsecond precision |

### 4.4 Results by area (Verified)

| Area | Main deviations fixed | Evidence of match |
|---|---|---|
| Interview brain (BrainOrchestrator, M4, ack planner, follow-ups, tone gate) | 30+ (trim, `??`, JSON bytes, rounding, regex state) | Real TS orchestrator vs Python: 27 scenarios, every turn compared. Pure functions: 300 to 900 cases each. |
| Runtime and sessions | About 15 (profile checksum, `{}` truthiness, millisecond time, duplicate-key retry) | 6 functions with 250 to 650 cases. 169 status transitions. 26 scenarios. |
| Pre-interview (claims, chronology, M1) | About 12 (regex, emoji truncation, `2019.0` years, LLM message bytes) | 300 to 1,500 cases per function. Plan generation with scripted LLM. |
| M5 scoring rules | 12 (abandonment regex, liveness text, counter rules) | 500 to 1,200 cases per function. Mutation check: 17 tests fail on old code. |
| Post-session pipelines | About 30 (rounding, transactions, emoji crash) | Real TS pipeline vs Python on 400 sessions. |
| Shared types, schemas, entities | Null handling, int fields, repository updates | 66 schemas × 2,400 inputs. 28 tables. 38 queries. |
| API, admin services, UI | 2 missing routes, 555 validation rules, service fixes | 54 routes compared. About 4,000 validation cases. Screenshots. |

**Final state:** 898 tests pass. About 850 of them compare against the original TypeScript.

### 4.5 Production bugs that local Alan copies on purpose (Verified)

| Bug | Effect |
|---|---|
| Domain recommendation reason is always blank | Reviewers see no reason on domain sessions. |
| Tone gate keeps regex state between calls | A harsh phrase can pass in the next call. A thread lock was added locally. |
| Sign-off repeats after the interview ends | Extra input gets the closing again. |
| Turn number clash after an "answer + wait" hold | The next answer can fail with a unique-key error. |
| `ackState` is not restored after a re-answer | One acknowledgement field stays changed. |
| A current ("present") job skips chronology rules | Gaps around the current job are not checked. |
| Monitoring "cost by job" shows less than the total | The dashboard undercounts. |
| `GET /alan/review/_ping` always returns 401 | Health check fails. |
| `multiple_faces_seen` is never written | The second-face penalty never fires. |

### 4.6 Original quirks that local Alan does not copy

| Quirk | Reason |
|---|---|
| Keys named `constructor` or `__proto__` | JavaScript object behaviour. Real data does not contain them. |
| Case folding of rare letters (`ſ`, Kelvin sign) | Very small effect. Approximate match only. |
| Order of number-like JSON keys | Values are the same. Only key order differs. |

---

## 5. Part C: Differences between vetting_engine Alan and local Alan

### 5.1 Infrastructure

| Area | vetting_engine Alan | Local Alan | Effect |
|---|---|---|---|
| Stack | Node, Express, Next.js, TypeScript | Python (FastAPI, SQLAlchemy), React (Vite, antd) | None. Logic verified. |
| LLM provider | Claude / GPT per prompt row | Ollama; hosted models with a key | Different quality. |
| LLM fallback | Claude ↔ GPT failover | Off by default | Fewer retries. |
| Prompt with no model | Error | Uses `ALAN_LLM_MODEL` / `ALAN_LLM_FAST_MODEL` | Works at once. |
| Timeouts / concurrency | Hosted values, 50 calls | Timeouts × 4, 2 calls | Slower, no timeout. |
| Hosted LLM features | Prompt caching, reasoning effort, fast tier | Not available | None for logic. |
| Speech-to-text | Cartesia streaming | Browser recognition or faster-whisper | Accuracy depends on browser. |
| End of answer | Cartesia turn model | Mic loudness + silence timing + button | Different feel. |
| Text-to-speech | Cartesia sonic | Browser voice or macOS `say` | Robotic voice. |
| Video | Dyte meeting and recording | Browser recorder, 15 s chunks | No Dyte. |
| Storage | GCS signed URLs | Local `/api/alan/media/` without auth | Local only. |
| Jobs | BullMQ, Redis, worker | Threads in the app | Lost on restart. |
| Plan cache | Redis | Memory | Lost on restart. |
| Flags | GrowthBook | Code defaults, env vars | Not remote. |
| Analytics | Mixpanel, Prometheus | Logs, `/api/alan/_metrics` | No dashboards. |
| GeoIP | Location from IP | Always empty | No location. |
| Database | MySQL | SQLite (MySQL supported) | Same schema. |
| Auth | Platform JWT + service key | Local JWT; no token = admin | Local only. |
| Stale sweep | Daily cron | Startup + every 24 h | Same rule. |

### 5.2 Content, data and UI

| Area | vetting_engine Alan | Local Alan | Effect |
|---|---|---|---|
| System prompts | Production rows | Stand-ins | **Largest difference.** |
| Prompt lookup | Per challenge, no global fallback | Per challenge, then global | Works without setup. |
| Candidates, jobs | Platform tables | Local pages | Manual data. |
| Resume | Downloaded from URL | Text stored locally | Same processing. |
| Platform helpers | Full | Minimal; status update only logs | Fewer side effects. |
| Candidate UI | Separate repo | Built new from the API contract | Different look. |
| Screen share | Hosted rule | Required at device check | Stricter. |
| Client liveness | MediaPipe (comments say so) | FaceDetector or brightness | **Bug B1.** |
| Admin screens | Original | Same + Rescore, setup pages, dark mode | Superset. |

---

## 6. Part D: Models and cost

### 6.1 Models in use (Verified)

| | vetting_engine Alan | Local Alan |
|---|---|---|
| LLM steps | gpt-5.4, gpt-5.4-mini, claude-sonnet-4-6, claude-haiku-4-5 (per prompt row; final set is in the database) | `qwen2.5:7b-instruct` for every step |
| Lightweight / legacy | gpt-4o-mini, gpt-4o | — |
| Speech-to-text | Cartesia ink-2 | Browser (Whisper not installed) |
| Text-to-speech | Cartesia sonic-3.5 (OpenAI tts-1 fallback) | Browser |

All 48 logged local calls used `qwen2.5:7b-instruct`.

### 6.2 Cost of one interview online (Estimate)

**Token use.** We measured a 5.5-minute test interview, then scaled to 20 minutes and about 22 turns.

| Step | Calls | Input tokens | Output tokens |
|---|---|---|---|
| M1 plan | 1 | about 5,000 | about 1,300 |
| M4 per turn | about 22 | about 95,000 | about 3,000 |
| Post-session | 5 | about 16,000 | about 2,800 |
| **Total** | **about 28** | **about 115,000** | **about 7,000** |

**LLM cost by setup.** Prices are per million tokens, input / output.

| Setup | Plan + scoring model | Live model | Cost per interview |
|---|---|---|---|
| Hosted Alan pairing | gpt-5.4 ($2.50 / $15) | gpt-5.4-mini ($0.75 / $4.50) | $0.15–0.20 with caching |
| Claude, previous generation | Sonnet 4.6 ($3 / $15) | Haiku 4.5 ($1 / $5) | $0.17–0.24 |
| Claude, current generation | Sonnet 5.5 ($2 / $10) | Haiku 5.5 ($0.10 / $0.50) | $0.10–0.13 |

**Voice and video for 20 minutes.** Rates come from `AlanMonitoringService/rates.ts`.

| Item | Cost |
|---|---|
| Speech-to-text (gpt-4o-transcribe rate) | $0.18–0.30 |
| Text-to-speech (tts-1 rate) | about $0.08 |
| Video (Cloudflare RealtimeKit) | about $0.08 |
| Recording | about $0.40 |
| **Total voice and video** | **about $0.75** |

**Total:** about $0.95–1.05 per interview with the hosted setup. About $0.85–0.90 with current Claude
models. Recording is the largest single cost.

### 6.3 Do we need a state-of-the-art model? (Judgement)

| Step | Need a top model? | Why |
|---|---|---|
| M4 live evaluator | **No.** Use a fast mid-size model. | Speed is critical. The task is narrow, with fixed labels. 7B is too weak. |
| M1 plan | **Yes.** | One call. Nobody waits. It shapes the whole interview. |
| M5 scoring | **Yes.** | It feeds the hire decision. Nobody waits. |
| Small steps | No. | Simple extraction. |
| Chronology, aggregation, routing | No model. | Deterministic code. |

**Recommended split:** a strong model for M1 and M5, and a fast model for M4. Production already does
this. Before you choose models, make an evaluation set from reviewed production sessions.

### 6.4 Local models by GPU memory (Reported + Estimate)

**Correction.** The first answer recommended Qwen 3.6. The user asked about Qwen 3.8. Qwen 3.8 27B was
released on 14 August 2026. It is newer and stronger. The first search missed it because only one
unverified blog post mentioned it.

| VRAM | Live turn (M4) | Plan + scoring | Notes |
|---|---|---|---|
| 16 GB | `gemma4:12b` | `gemma4:12b` | One model. Qwen 3.8 27B 4-bit (~16 GB) leaves no room for context. |
| 32 GB, best quality | `qwen3.8:27b-mtp-q4_K_M`, thinking off | Same model, thinking on | Dense model. Slower live turns. |
| 32 GB, fastest turns | `gemma4:12b` (~8 GB) | `qwen3.8:27b` 4-bit (~17 GB) | Two models, about 30 GB. |
| 48 GB | `qwen3.6:35b-a3b` (MoE, ~24 GB) | `qwen3.8:27b` 4-bit (~17 GB) | Two models loaded. |

Facts about the candidates:
- **Qwen 3.8 27B** has no MoE version. It "overthinks by default", so turn thinking off for M4.
- **Qwen 3.6 35B-A3B** has about 3B active parameters, so it decodes fast.
- **Gemma 4 26B** is a MoE model with about 3.8B active parameters.

Ollama does not yet receive the `think` flag from our client. This is bug B2.

---

## 7. Part E: Latency

### 7.1 Production latency mechanisms (Verified)

| Mechanism | Where |
|---|---|
| Plan made before the interview, cached in Redis | Claim extraction worker, PromptSelector |
| Live streaming speech-to-text with turn detection | RealtimeTokenService, turnDetection |
| Per-turn database reads in parallel | OrchestratorService |
| M4: minimal reasoning, 512-token cap, OpenAI fast tier | ResponseEvaluator, BrainLlmClient |
| Prompt caching on the system prompt | BrainLlmClient |
| 15 s timeout, 1 retry, circuit breaker, provider failover | BrainLlmClient, BrainFallbackPolicy |
| Answer continuation (candidate keeps talking) | AnswerContinuation |
| Recording warm-up; scoring in a separate worker | prepareRecording, BullMQ |
| Per-step perf logs and voice-latency charts | OrchestratorService, AlanMonitoringService |

**Gaps in production (Verified):**
- The LLM response is not streamed.
- A slow call can take 30 s or more before failover.
- Alan waits for the final end of speech.
- The follow-up call runs after M4, not in parallel.
- Speech for the next question is made on demand.

### 7.2 Local latency, measured on 29 M4 calls (Measured)

| Part | Value |
|---|---|
| Average turn | 21.6 s |
| Prefill with cache hit | 3–4 s |
| Prefill with cache miss | 23–31 s (14 of 29 calls missed) |
| Decode | about 7 s (125 tokens at 18 tokens per second) |
| Cold prefill speed | about 150 tokens per second |
| Model reload | 0–2.4 s |

**Root cause of misses:** another call to the same model evicts the cached prompt prefix. In the
tests, the simulated candidate used the same model. In real use, background scoring has the same
effect.

### 7.3 Interview answer: reduce local latency (summary)

1. Define the metric: candidate stops speaking → Alan's first audio. Targets: p50 under 1.5 s and p95
   under 3 s.
2. Measure a latency budget per stage.
3. Apply quick wins:
   - turn thinking off for M4;
   - keep the model loaded;
   - use an MTP build or a draft model;
   - stop background work from competing with live turns;
   - use a smaller M4 context.
4. Apply structural changes:
   - use vLLM or SGLang for prefix caching;
   - use a fast MoE model;
   - constrain JSON output;
   - stream the M4 answer and speak the acknowledgement early;
   - start M4 at the early end-of-speech signal;
   - run the follow-up call in parallel;
   - hedge slow requests.
5. Do not shorten M4 fields without an evaluation, because that changes decisions.
6. Put each change behind a flag. Measure latency and decision agreement.

### 7.4 Interview answer: reduce production latency (summary)

Priorities:
1. Stream M4 and speak the acknowledgement early.
2. Hedge requests across providers at about p90 latency.
3. Start M4 at Cartesia's eager end-of-speech signal.
4. Pre-generate speech for the next planned question.

Also:
- check prompt-cache hits;
- place servers in the same region as the providers;
- reserve provider capacity.

Keep the `patient` turn profile unless an A/B test shows a better interruption rate.

### 7.5 Interview answer: the M-series and why it is split

| Stage | When | Job | LLM calls |
|---|---|---|---|
| M0 | Before | Claims from resume (skipped if structured) | 0–1 |
| M1 | Before | Interview plan | 1 |
| M4 | Every turn | Classify answer, acknowledgement, meta detection | 1 per turn + follow-up |
| M5 | After | Per-claim verdicts → locked verdict → narrative | 3 |

Why it is split:
1. Each stage has a different latency budget.
2. Cheap models run often; strong models run once.
3. Code makes the decisions, so they can be audited.
4. The verdict is locked before the explanation is written.
5. The plan is made before the conversation starts.
6. Each step can fail and recover on its own.
7. Each step can be tested on its own.
8. Each step needs only part of the context.
9. Every candidate gets the same plan structure and the same verdict rules.

### 7.6 Further latency plan (`conversation/reduce_latency.md`)

| Step on the M4 laptop | Turn latency | Basis |
|---|---|---|
| Today | about 22 s | Measured |
| + cache protection, keep-alive, priority gate | about 10–11 s | Measured hit path |
| + flash attention, 8k context | about 9–10 s | Estimate |
| + streaming acknowledgement | about 5–6 s | Estimate |
| + MTP or draft speculation | about 4–5 s | Reported 1.3–1.9× decode |
| + early start | about 3–4 s perceived | Estimate |
| NVIDIA 48 GB + SGLang/vLLM + speculation | about 1–1.5 s | Estimate |
| Hosted fast model for M4 only | about 1–2 s | Estimate |

The document lists 25 levers, 8 engines, 6 decoding methods, 18 experiments (E0 to E18), a
benchmark harness and 12 code changes.

---

## 8. Part F: Production data and latency queries

### 8.1 Where production stores data (Verified)

| Data | Table |
|---|---|
| Interviews | `alan_interview_sessions` |
| Transcript (one row per spoken turn) | `alan_interview_turns` |
| Every LLM call | `alan_llm_calls` |
| M4 evaluation per turn | `alan_turn_evaluations` |
| Configured model per step | `alan_brain_prompts` + `alan_ai_models` |
| Production prompts | `alan_brain_prompts.content` |
| Scores, report, routing | `alan_track_scores`, `alan_final_reports`, `alan_risk_flags`, `alan_interview_summaries` |
| Video | `vetting_video_recording` |
| Audio and snapshots | `alan_media_artifacts` |
| Reviewer decisions, feedback | `alan_reviewer_dispositions`, `alan_interview_session_feedback` |
| Unused | `alan_transcripts` |

### 8.2 Timing columns (Verified)

| Column | Meaning |
|---|---|
| `response_start_latency_ms` | **Candidate thinking time** (Alan stops → candidate starts). It is not Alan's latency. |
| `answer_duration_ms` | How long the candidate spoke. |
| `brain_processing_duration_ms` | Server brain time for the turn. |
| `tts_delivery_ms` | How long Alan's audio played. |
| Alan's latency (calculated) | Candidate turn `ended_at` → next interviewer turn `tts_playback_started_at`, gaps 0 to 60 s. |

**Correction.** An earlier answer said that `response_start_latency_ms` was Alan's latency. That was
wrong. The query document and this table are correct.

The queries are in `docs/production-alan-data-and-latency-queries.md`. They are read-only. They return
totals and averages, not individual records. Run them on a read replica.

**Decision D12.** Claude does not connect to the production database.
**Why:** It holds candidate personal data. The owner decides about access and uses read-only
credentials.

### 8.3 Local data at the time of the session (Verified)

| Item | Value |
|---|---|
| Stored sessions | 3 completed (2 earlier test runs were deleted when the database was reset) |
| Turns | 63 (33 Alan, 30 candidate) |
| LLM calls | 48 |
| `alan_transcripts` | Empty in both versions |
| Candidate side | Simulated. No real audio. |

### 8.4 Does local Alan compute the same latency? (Verified)

- The timing formulas match production line by line.
- The Monitoring "Human → AI" calculation matches production.
- The UI sends real playback start and end times.

Two problems:
1. **No local data yet.** Scripted runs did not send playback times. A browser run fills the data.
2. **`ended_at` meaning (B7).** The local UI sets `ended_at` after the silence wait. Production comments
   suggest it is set at the end of speech. This makes local latency look lower. The user must decide.

---

## 9. Part G: Face and video signals

### 9.1 How production detects video signals (Verified from backend; detection code is not in the repo)

| Signal | Detected by | Stored in | Used for |
|---|---|---|---|
| Face present | Browser (comments say MediaPipe), every 60 s | `alan_liveness_results.outcome` | Identity score |
| Face confidence | Browser | `alan_liveness_results.confidence` | Can raise identity 4 → 5 |
| Looking away | Browser | `raw_signal` JSON | Reviewers only |
| Framing (ok / partial / absent) | Browser | `raw_signal` JSON | Reviewers only |
| Face snapshot | Browser | GCS + `alan_media_artifacts` | Reviewers |
| Tab switch, fullscreen exit, second screen | Browser events | Session counters + audit log | Liveness score |
| Camera/mic off, device change | Browser events | Audit log | Reviewers |
| Full video | Dyte | `vetting_video_recording` | Reviewers |

The server does no image analysis. Liveness signals never fail a session on their own.

### 9.2 Identity scoring rules (Verified)

| Rule | Effect |
|---|---|
| No biometric consent, or fewer than 3 checks | Score 3, unclear |
| Face-visible ratio ≥ 0.92 / 0.82 / 0.68 / 0.50 / below | 5 / 4 / 3 / 2 / 1 |
| Average confidence ≥ 0.78 and base 4 | Raised to 5 |
| Multiple faces: 2–3 checks / 4 or more | −2 / cap at 2 |

### 9.3 Bug B1 is in local Alan only (Verified)

- **Cause:** the local UI uses the browser `FaceDetector`. Most desktop browsers do not have it. Then
  the UI sends no `detected` value. The backend reads this as "face not detected".
- **Effect:** after about 3 minutes, an honest candidate gets identity 1 / highRisk.
- **Production is not affected.**

The "117 sessions" note in the code describes a different, older production bug. That bug went in
the opposite direction (absent faces scored 5/5). Production fixed it in September 2026. Local Alan
includes that fix.

### 9.4 MediaPipe evidence (Verified)

| Evidence | Strength |
|---|---|
| Comments in the liveness DTO, LivenessService, entity and integrity types | Comment only |
| Diagram in the Alan `.docx` guides | Probably written from the comments |
| `package.json` / `yarn.lock` | **No MediaPipe** |

**Conclusion:** MediaPipe is very likely but not verified. To verify, search the supply-flow frontend for
`FaceLandmarker`. Or look for `face_landmarker.task` in browser DevTools during an interview.

### 9.5 Production finding: second-face signal is dead (Verified)

`multiple_faces_seen` and `virtual_background_active` are read by scoring. No code writes them. Check
with this query:

```sql
SELECT SUM(multiple_faces_seen), SUM(virtual_background_active), COUNT(*) FROM alan_liveness_results;
```

### 9.6 Face check optimisations (Proposal)

| # | Problem | Optimisation |
|---|---|---|
| 1 | 1920 px snapshots at quality 0.92 (15–30 MB per interview) | 640 px, quality 0.75, binary upload |
| 2 | Detection on the full frame | Detect on 320–480 px |
| 3 | One frame per minute | 2–4 fps, summarised per 60 s window |
| 4 | Main thread | Web Worker, GPU delegate |
| 5 | Fixed frame rate | Adaptive 1–4 fps, short burst on change |
| 6 | Flicker | 1.5 s hysteresis |
| 7 | Snapshot always | Keep per check + event snapshots |
| 8 | No setup guidance | Light and framing check at device check |
| 9 | No anti-spoofing | Blink, movement, screen texture, head-turn challenge |
| 10 | No same-person check | Face embedding at identity check |
| 11 | Server trusts the browser | Re-check 1 in 5 snapshots on the server |
| 12 | Biometric privacy | On-device detection, no face crops in training |

Starting parameters:
- detection at 384 px;
- a 60 s window;
- "detected" means a face in at least 50% of frames;
- "looking away" means more than 30° sideways or 20° up/down;
- confidence anchors of 0.1 (no face) and a 0.5 floor (face present).

---

## 10. Part H: How questions are generated

### 10.1 Authenticity track (Verified)

M1 (`m1_plan`) receives these text sections:
- candidate profile (the claims);
- timeline arithmetic;
- metric claims;
- seniority changes;
- role overlay (passed as null);
- the job description (if enabled).

M1 writes stages:
- opening;
- identity;
- employment deep probes;
- employment skims;
- chronology;
- education;
- role capability;
- candidate addendum;
- closing.

Each stage has a primary question, a target claim, an evidence bar, a depth budget and branches. The
branches are keyed by weak-answer type, for example `ifTooGeneric`, `ifEvasive` or
`ifMetricUnverified`.

**Code rule:** with 3 or more employers, the plan must include a skim stage when needed.

### 10.2 Domain track (Verified)

| Item | Value |
|---|---|
| Switch on | Challenge `domain_interview` has domain and application, AND `m1_domain`, `m4_domain`, `m5_scorer_domain` are active. Decided once at session creation. |
| M1 input | First name, domain, application(s), job description, `candidate_context` (resume summary with tool names) |
| Plan | 17 fixed stages in fixed order, with tool-specific and generic questions, tool slots, `depthTier`, `depthBudget` (0–3), `skippable` |
| Dimensions | Application proficiency, workflow execution, systematic decomposition, output & verification |

### 10.3 How the next question is chosen during the interview (Verified)

| Condition | Next question |
|---|---|
| Opening/closing stage, or no follow-up needed | Next stage's primary question |
| A limit is reached (stage budget, 4 per claim, 11 per interview) | Next stage |
| First follow-up and the plan has a matching branch | Planned level-1 branch |
| Second follow-up and a nested branch matches | Planned level-2 branch |
| No branch, placeholder text, or depth ≥ 2 | Dynamic follow-up (LLM) |

After that, the acknowledgement is added in front of the question, and the tone gate cleans the
wording.

### 10.4 Domain question difficulty (Verified)

**There is no difficulty setting in the code.** Difficulty comes from these controls:

| Control | Effect |
|---|---|
| Resume summary + `m1_domain` prompt | The LLM pitches the scenarios to the candidate's seniority. |
| Fixed stage order | Escalation from background to edge cases |
| `depthBudget` 0–3 (clamped in code) | Depth per stage |
| `depthTier` surface / hands-on | Concrete tool actions on hands-on stages |
| Live M4 classifications | Weak answers get harder follow-ups |
| Tool rule-out | Generic question when the candidate never used the tool |
| Time pressure | Optional stages drop first |

The pass bar is `hiring_policy`:
- at least 2 named artifacts;
- 3 or more "insufficient" answers force the hands-on signal to false;
- an under-5-years disqualifier;
- a "never used the app" disqualifier;
- an "unrelated background" disqualifier.

### 10.5 M2 and M3 (Verified from code)

| Name | In code? |
|---|---|
| M0, M1, M4, M5 | Yes |
| M2, M3 | **No.** 0 mentions in the whole repo. |
| M6 | Comments only. Not shipped. |

The M1–M4 names in the Alan guides' action plan are **project milestones**, not pipeline stages.

**Lesson (user feedback):** use code as evidence. Use documents only to support code, and say so.

---

## 11. Part I: End-to-end flow

### 11.1 Business view

| Verdict | Routing | Meaning |
|---|---|---|
| REAL | proceed_to_next_stage | Claims are supported |
| UNCERTAIN | recruiter_review | A human must check |
| FAKE | fraud_ops_review | Strong fraud signals |
| INCOMPLETE | followup_interview | Not enough evidence |

Guardrails:
- A human decides the hire.
- Video signals do not fail a candidate on their own.
- Deterministic rules lock the verdict.
- Consent is recorded.

### 11.2 Technical phases (Verified)

| Phase | Main steps | Status after |
|---|---|---|
| 0. Config | Challenge type, `alan_configuration`, prompts per challenge | — |
| 1. Create | Profile snapshot with checksum; interview type; enqueue claim extraction | created |
| 2. Prepare | Claims (normaliser or M0) → chronology (11 rules) → M1 plan | preparing → consent_pending |
| 3. Start | Consent → device check (Dyte) → token → recording → start | device_check → ready → in_progress |
| 4. Turn loop | Utterance → transcript → timings → M4 → decideNext → one transaction → next turn | in_progress |
| 5. Complete | Complete → queue; leave → abandoned; daily sweep | processing |
| 6. Post-session | Evidence → scoring (M5 + rules) → routing → report → summary → end meeting | completed / failed |
| 7. Review | Reviewer screens, dispositions, rescore, monitoring, prompts | — |

---

## 12. Part J: Limits, gaps and roadmap

### 12.1 What local Alan is good for now

| Use | Ready? |
|---|---|
| Development, experiments, demos, learning | Yes |
| Model and prompt comparison against reviewed sessions | Yes, after prompt import |
| Real candidates | No |

### 12.2 Main gaps

| Type | Gap |
|---|---|
| Broken | B1 face check; B2 no thinking switch |
| Missing | Production prompts, gaze tracking, Whisper, local voice, durable jobs, fallback model, strong model, auth |
| Not verified | Real browser interview, voice-latency data, MySQL statements, Joi itself, admin write actions |
| Decisions open | `ended_at` meaning, production bug fixes, face count, pre-push hook, `.docx` conversion |
| Production questions | MediaPipe use, second-face columns, real latency and cost numbers |

### 12.3 Improvement scope (Proposal)

| Area | Top items |
|---|---|
| Production bugs | Write second-face signal; blank domain reason; turn-number clash; tone gate state |
| Fraud | Server-side video checks; virtual camera; same voice; reading patterns |
| Measurement | Reviewer agreement evaluations; prompts in version control; fairness checks |
| Latency | Stream M4; hedge requests; eager start; pre-synthesis |
| Design | Domain difficulty setting; configurable stages; role overlays |

### 12.4 Bug register (from `docs/local-alan-roadmap.md`)

| ID | Bug | Severity | Origin |
|---|---|---|---|
| B1 | Empty face result → identity 1 / highRisk | Critical | Local UI |
| B2 | No per-step thinking switch | High (latent) | Local |
| B3 | Jobs lost on restart | High | Local |
| B4 | Second-face columns never written | High | Production (copied) |
| B5 | Turn-number clash after wait hold | High | Production (copied) |
| B6 | Auth off, media without auth | High if exposed | Local |
| B7 | `ended_at` after silence wait | Medium | Local UI |
| B8 | Current job skips chronology | Medium | Production (copied) |
| B9 | Blank domain reason | Medium | Production (copied) |
| B10 | "Please repeat" misreads | Medium | Local model |
| B11 | Chrome sends audio to Google | Medium | Local |
| B12 | One GPU shared | Medium | Local |
| B13 | One frame per minute | Medium | Local UI |
| B14 | Tone gate state | Low | Production (copied) |
| B15 | `ackState` not restored | Low | Production (copied) |
| B16 | Cost by job undercount | Low | Production (copied) |
| B17 | `_ping` returns 401 | Low | Production (copied) |
| B18 | PASS label on a forced 3 | Low | Production (copied) |
| B19 | Emoji cut stored as U+FFFD | Low | Local choice |

### 12.5 Roadmap phases (Proposal)

**Decision D13.** Add `ALAN_FIDELITY_MODE` (`production` / `improved`).
**Why:** It keeps parity tests valid. Bug fixes are still possible.

| Phase | Weeks | Content |
|---|---|---|
| P0 Trust | 1–2 | Fidelity switch, face check, prompt import, thinking switch, durable jobs, quick fixes, auth, browser test |
| P1 Speed & voice | 3–4 | Model presets, GPU priority, streaming acknowledgement, early start, Whisper, local TTS, prefix caching |
| P2 Fraud | 5–6 | Multiple faces, server snapshot check, face identity, speaker checks, virtual camera, reading pattern |
| P3 Measure | 7–8 | Evaluation sets, prompts in version control, calibration, fairness |
| P4 Product | 9–10 | Difficulty setting, stage script, overlays, speech-recognition confidence, candidate experience |
| P5 Hardening | Ongoing | Fallback model, backups, MySQL check, metrics, load test |

Definition of "trustworthy":
1. Parity tests pass in both modes.
2. A browser test passes for a real face and for an empty room.
3. Production prompts are active, and agreement with reviewers is measured.
4. p95 latency is 3 s or less.
5. A restart loses no work.
6. Auth is on, and media URLs are signed.

---

## 13. Part K: Alan for FAANG-level technical interviews (`conversation/tech_interview.md`)

| Item | Decision | Why |
|---|---|---|
| Stopgap now | Use the domain track with technical configuration | No code needed. |
| Target | New track `technical_interview` | The domain track already shows the pattern. |
| Reuse | ACC execution client, `Dv2Problem`, test cases, templates, code logs, adaptive checkpoints | These already exist in vetting_engine. |
| Live loop | Speech loop + code loop; silence is the default during coding | Interrupting thinking ruins the signal and the experience. |
| Hints | 4-level ladder from a reviewed bank; LLM only rephrases; validator | Consistency. No answer leaks. |
| Stuck detection | Code, not LLM | Same rule for every candidate. |
| Scoring | LLM rates 5 dimensions with evidence; code applies tests and hint penalties; level locked | Audit and fairness. |
| Levels | Strong Hire to No Hire, per target level L3–L6 | The FAANG calibration model. |
| Experience | 12 testable rules (X1–X12) | Experience must be measurable. |
| Evaluation | 7 simulated candidate types; shadow mode with human interviewers | Calibration before real use. |
| Roadmap | T0–T5, about 16 weeks | Content (the problem bank) is the longest task. |

The document has 7 draft prompts:
- `m1_tech`, `m4_tech`, `tech_observer`, `tech_hint`, `m5_tech`, `m5_tech_feedback`;
- one problem-authoring prompt.

It also has 9 proposed tables and 7 endpoints.

---

## 14. Part L: Data for training and a human-like voice

### 14.1 Current storage (Verified)

| Layer | Content |
|---|---|
| `data/alan.db` (SQLite, 2.1 MB) | 40 tables, every LLM call with full request and response |
| `data/media/<session>/...` | Utterance audio (placeholders in tests), TTS, recording, snapshots |

### 14.2 Problems for training

| # | Problem |
|---|---|
| 1 | LLM calls are not linked to turns |
| 2 | Prompt text can change without a new version |
| 3 | Requests are stored in provider-specific formats |
| 4 | The system prompt is repeated in every row |
| 5 | No human labels below session level |
| 6 | No training consent; personal data mixed in |
| 7 | Audio is not aligned to text |
| 8 | No dataset versions or splits |

### 14.3 Proposed design

**Three layers:**
1. The live store, with small additions.
2. A media store with content hashes.
3. Parquet datasets queried with DuckDB.

**Additions to the live store:**
- on `alan_llm_calls`: `turn_id`, `prompt_sha256`, `params`, `parse_status`, `output_used`, and a
  normalised `messages` field;
- new tables `alan_prompt_blobs`, `alan_labels`, `alan_consents` and `alan_media_manifest`;
- turn audio segments with Whisper word timings.

**Datasets:**
- `llm_examples`
- `m4_turn_labels`
- `m5_claim_labels`
- `session_outcomes`
- `preferences`
- `audio_segments`
- `timing_events`

**Rules:**
- Split by candidate.
- Make each dataset version immutable, with a manifest.
- Export only data with consent.
- Redact personal data.
- Never export faces.
- Make deletion requests flow through to every dataset version.

**Biggest training win:** distil from a strong teacher model into the local model.
**Rule:** never use candidate audio to train Alan's voice.

### 14.4 Human-like voice (Reported + Proposal)

| Model | Licence (reported) | Fit |
|---|---|---|
| Kokoro (82M) | Apache 2.0 | Default; runs on CPU |
| Chatterbox / Turbo | MIT | Best warmth; GPU; licensed voice only |
| Qwen3-TTS | Apache 2.0 | Style by instruction |
| CosyVoice2-0.5B | Check | Streaming |
| Fish Speech / OpenAudio, Breeze TTS 2 | Non-commercial | Avoid |

Techniques that matter as much as the model:
- streaming;
- writing for the ear;
- text normalisation;
- natural pauses;
- a consistent persona;
- stopping when the candidate interrupts;
- pre-generated speech;
- a latency mask (a product decision).

---

## 15. Part M: Decision log

| ID | Decision | Why | Status |
|---|---|---|---|
| D1 | Stand-in prompts + import script | Prompts are only in the production database | Done |
| D2–D10 | Architecture choices (§3.4) | Simplicity, fidelity, parallel work | Done |
| D11 | Copy production bugs | "Exactly like Alan" | Done |
| D12 | No production database access by Claude | Personal data; owner decides | Standing |
| D13 | Fidelity mode switch | Keep parity and allow fixes | Proposal |
| D14 | Ollama native API | `num_ctx` is ignored on `/v1` | Done |
| D15 | Seed refreshes untouched seeded prompts only | Fixes reach old installs; edits are safe | Done |
| D16 | Tone gate lock | Python threads vs Node single thread | Done |
| D17 | Move `.md` files from vetting_engine/docs to Alan/docs | User request | Done (the tracked file shows as deleted in vetting_engine) |
| D18 | Never commit or push | User rule | Standing |
| D19 | Strong model for M1/M5, fast model for M4 | Latency vs quality | Recommendation |
| D20 | Code is the evidence; documents support | User feedback | Standing |

---

## 16. Part N: Open items

| # | Item | Owner |
|---|---|---|
| 1 | Fix B1 (face check, MediaPipe) | Engineering |
| 2 | Import production prompts | Engineering + data access |
| 3 | Add thinking switch, choose stronger M4 model | Engineering |
| 4 | Run one real browser interview | Engineering |
| 5 | Decide `ended_at` meaning | User |
| 6 | Decide which production bugs to fix in improved mode | User |
| 7 | Decide face-count field | User |
| 8 | Decide pre-push hook | User |
| 9 | Convert `Alan_*.docx` guides to `.md` | User |
| 10 | Check MediaPipe in the supply-flow frontend | User / frontend team |
| 11 | Run production queries 3.2, 3.4, 3.5, 3.9 | User |
| 12 | Restore `docs/admin-api-auth-audit.md` in vetting_engine if needed (`git checkout`) | User |

---

## 17. Part O: File index

| File | Content |
|---|---|
| `Alan/README.md` | Quick start, configuration, docs index |
| `Alan/PORTING.md` | Porting rules, module map, API contract, fidelity checklist |
| `Alan/run.sh`, `.env.example`, `pyproject.toml` | Run and configuration |
| `Alan/backend/alan/` | Python backend |
| `Alan/backend/prompts/defaults/*.md` + `README.md` | 15 stand-in prompts |
| `Alan/backend/scripts/seed.py`, `import_prompts.py` | Seed and prompt import |
| `Alan/backend/tests/` | 898 tests, including `parity/` |
| `Alan/tools/ts_parity/` | TypeScript harness |
| `Alan/frontend/` | React UI |
| `Alan/docs/alan-vetting-vs-local.md` | How each works + differences |
| `Alan/docs/production-alan-data-and-latency-queries.md` | Production tables and read-only queries |
| `Alan/docs/local-alan-roadmap.md` | Roadmap and bug register |
| `Alan/docs/alan-data-er-diagram.md` | ER diagrams (moved from vetting_engine) |
| `Alan/docs/admin-api-auth-audit.md` | Admin auth audit (moved from vetting_engine) |
| `Alan/conversation/tech_interview.md` | Tech interview design |
| `Alan/conversation/reduce_latency.md` | Latency plan and experiments |
| `Alan/conversation/conversation_1.md` | This document |

---

## 18. Part P: Interview questions and answers

These questions are at FAANG level. The answers use this session's facts. Part P1 has 50 general
questions. Part P2 has 10 questions about local Alan.

### P1. FAANG-level questions (1–50)

#### A. System design of an AI interviewer

**Q1. Design an AI voice interviewer that screens 10,000 candidates per day. What are the main
components?**
A. Use five parts:
1. A **preparation pipeline** that extracts claims and writes a plan before the interview.
2. A **real-time turn loop**: streaming speech-to-text, an LLM evaluator, code that picks the next
   question, and text-to-speech.
3. An **integrity layer** for proctoring and liveness.
4. A **post-session pipeline**: evidence, scoring, locked verdict, then the report.
5. A **review console**.

Put batch work on queues with workers. Keep only one LLM call on the live path. Store every LLM call
for audit and training. Alan uses this exact shape.

**Q2. Why split the LLM work into M0, M1, M4 and M5 instead of one large prompt?**
A. Each stage has a different latency budget, quality need and failure mode:
- M4 must answer in about 1 second, so it uses a small fast model.
- M1 and M5 run once, and nobody waits, so they use a strong model.

Splitting also lets code make the decisions, which gives audit and repeatability. It limits each
prompt to the context it needs. It allows a separate test, version and rollback for each step. It
lets the system lock the verdict before the prose is written.

**Q3. Why should code, not the LLM, decide the verdict?**
A. Code gives the same result for the same input. You can audit it. You can change a threshold without
retraining or re-prompting. Alan's report lists each rule that moved the verdict. The LLM only gives
structured labels (per-claim verdicts). The aggregator, tiered rules and counter rules make the
decision.

**Q4. Why write the explanation after the verdict is locked?**
A. Persuasive prose must not change the decision. If one call writes both, the model can argue itself
into a different outcome. Alan's M5 summary writer receives the locked verdict and only explains it.
If that call fails, a deterministic fallback text is used, and the verdict does not change.

**Q5. How do you keep interviews consistent across candidates?**
A. Generate a plan before the interview, with fixed stage types, depth budgets and branches written in
advance. Use deterministic rules to choose follow-ups and to set the limits: 4 per claim and 11 per
interview in deep mode. Use the same scoring rules for every candidate. The LLM changes the wording,
but the structure stays fixed.

**Q6. How would you handle a candidate who keeps talking after the system sends their answer?**
A. Use an answer-continuation design:
1. Keep a snapshot of the interview state before each turn.
2. If new speech arrives while the model is thinking, merge it with the earlier text.
3. Mark the earlier answer as superseded.
4. Restore the snapshot and evaluate the full answer.

Alan does this with `supersedesAnswerToTurnId`. Note the edge case: Alan's snapshot omits `ackState`.

**Q7. How do you design for a slow or failed LLM provider in a live interview?**
A. Use these layers:
- a timeout for each call type;
- one retry;
- a circuit breaker for each provider;
- failover to a second provider.

Better still: hedge the request after about p90 latency, and use the first answer. Show a neutral
"technical issue" message as the last fallback. Alan has timeouts, retries, breakers and failover.
Hedging is a proposed improvement.

**Q8. How do you make the interview plan robust to bad LLM output?**
A. Validate the output against a strict schema. Normalise known variants, such as snake_case keys and
enum spellings. Clamp numeric fields, such as a depth budget of 0–3. Retry once with a bigger token
budget if the output was cut off. Fail the session clearly before the candidate starts if the plan
is still invalid. Alan's PlanGenerator has four failure reasons and a coverage check that retries.

**Q9. How would you add a new interview type without breaking the existing ones?**
A. Copy the domain-track pattern:
- a new interview-type value;
- a resolver that checks the challenge config and that all prompts for the new type are active;
- its own set of three prompts;
- its own normaliser and scorer.

Decide the type once, when the session is created, and store it. Then a config change during the
interview cannot split one session across two tracks.

**Q10. How do you support different difficulty levels in an AI technical interview?**
A. Take a target level as input (L3–L6). Select problems from a calibrated bank by difficulty and
topic. Use a warm-up to adjust. Always score against the target level, so an easier problem never
raises a hire decision. Set problem difficulty from real data: solve rate, hints used and time to
solve.

#### B. Latency engineering

**Q11. Define the latency metric for a voice AI interviewer.**
A. Use **Human → AI latency**: the end of the candidate's speech to the start of the AI's audio. Track
p50 and p95. Do not use `response_start_latency_ms` for this. That column measures the candidate's
thinking time. In Alan, calculate the latency by joining each candidate turn's `ended_at` to the next
interviewer turn's `tts_playback_started_at`.

**Q12. Break down the time in one AI turn.**
A. End-of-turn wait + model load + prefill (uncached prompt tokens ÷ prefill speed) + decode (output
tokens until the first spoken word ÷ decode speed) + time to first TTS audio. On the local Apple M4,
prefill was 3–4 s on a cache hit and 23–31 s on a miss. Decode was about 7 s for 125 tokens.

**Q13. Why is prefill compute-bound and decode memory-bound?**
A. Prefill processes all prompt tokens in parallel, so it uses the full compute of the GPU. Decode
makes one token at a time, and each token reads all active weights from memory. So decode speed is
about memory bandwidth ÷ bytes of active weights. That is why MoE, quantisation and speculative
decoding help decode most.

**Q14. What is prefix caching, and why did it matter so much here?**
A. The engine keeps the computed state (KV cache) of a prompt prefix. A new request with the same
prefix skips recomputing it. Alan's M4 system prompt is about 3,300 of 4,000 tokens, so a hit cuts
prefill from about 27 s to about 3.5 s on the laptop. Other calls evicted the cache, which caused half
of the misses. The fix: a dedicated slot or instance, and no background calls during live turns.

**Q15. How does speculative decoding keep the output identical?**
A. A cheap drafter proposes k tokens. The target model checks all k in one forward pass. It accepts the
longest prefix that matches its own choices and computes the next token itself. With greedy
decoding, the output equals the target model's output. With sampling, standard rejection sampling
keeps the same distribution. Only speed changes.

**Q16. Compare MTP, draft models, EAGLE-3 and prompt-lookup decoding.**
A.
- **MTP:** extra heads trained with the model; needs a model with MTP heads.
- **Draft model:** a small separate model; needs the same tokenizer family.
- **EAGLE-3:** a light trained head on the target model's features; usually the highest speed-up; best
  supported in vLLM, SGLang and TensorRT-LLM.
- **Prompt-lookup:** drafts from text already in the prompt; free; good when the output copies the
  input.

All four speed up decode only.

**Q17. How would you cut perceived latency without making the model faster?**
A. Stream the model output and speak the first useful field (the acknowledgement) as soon as it is
complete. Start inference at an early end-of-speech signal, and cancel it if the user continues.
Pre-synthesise known speech. Use a short neutral opener as a latency mask, if product agrees. In
Alan, the acknowledgement arrives after about 30–40 tokens, so streaming saves about 5 s on the laptop.

**Q18. What are the risks of starting inference before the user finishes speaking?**
A. You waste compute when the user continues. You can also give a wrong reply if you do not cancel
correctly. Mitigate both: limit to one provisional call per turn, supersede on new speech, never
speak a provisional reply after more speech arrives, and track the waste rate. Target 30% or less.

**Q19. How do you set timeouts for different LLM calls?**
A. Use the latency budget and the output size of each call type. Live calls get short timeouts and one
retry. Batch calls get long timeouts and more retries. Alan uses 15 s for M4, 240 s for M1 and 120 s for
the M5 summary. For slow local models, scale the timeouts instead of failing.

**Q20. How do you measure that a latency optimisation did not reduce quality?**
A. Replay recorded requests under each configuration. Compare the outputs with the baseline: for
example, classification and next-question category agreement of 97% or more. Also measure accuracy on
a labelled set. Use temperature 0 for speed comparisons. Report p50 and p95 with confidence intervals.

#### C. LLM quality, prompts and evaluation

**Q21. A 7B model keeps classifying real answers as "please repeat". How do you debug it?**
A.
1. Inspect the raw model input and output from the call log.
2. Look for the pattern. Here it was the last item in the conversation history: an old repeat request.
3. Fix the prompt. Tell the model to judge only the newest answer, and list answers that are never
   meta-requests.
4. Measure again.
5. If the error stays, use a stronger model or add a guarded re-check.

Fix by evidence, not by guessing.

**Q22. Why must prompt examples avoid realistic but specific content?**
A. Small models copy example text. In this session, M4 repeated "how did you measure the 40 percent
latency reduction" from an example. The candidate never said it. Use placeholders such as
`<CURRENT QUESTION TEXT>`. State that examples show format only.

**Q23. How do you evaluate an AI interviewer without ground truth?**
A. Use reviewer decisions as labels for the session verdict. Label a sample of turns by hand for M4.
Rate plans with a rubric. Measure agreement (exact and within one level), calibration, and fairness by
segment. Before launch, use simulated candidates with known profiles. Run in shadow mode next to
human interviewers.

**Q24. How do you version prompts safely?**
A. Keep prompts in version control as the source of truth. Store each prompt by content hash. Record
the hash on every LLM call. Run an evaluation suite in CI when a prompt changes, and fail on
regression. Alan stores prompts in the database, and admins can edit text in place. That is a
reproducibility gap.

**Q25. How would you use LLM call logs for training?**
A. Link each call to its turn and its prompt hash. Store normalised messages and the parsed output. Add
human labels and corrections. Export versioned datasets, split by candidate, with consent and
redaction. Use them for supervised fine-tuning, preference pairs (DPO) and distillation from a
stronger teacher model into a smaller local model.

**Q26. What is distillation, and why is it useful for local Alan?**
A. A strong teacher model labels many examples. Humans review a sample. A small student model is
fine-tuned on the labels, for example with LoRA. The student gets close to the teacher's quality at
the student's speed. For local Alan, this targets the 7B model's M4 errors directly.

**Q27. How do you stop data leakage between training and test sets?**
A. Split by the entity that repeats, here the candidate, using a stable hash of the user ID. Never split
by row. Keep a fixed test set. Record dataset versions with hashes, so later runs use the same split.

**Q28. How do you check an AI interviewer for bias?**
A. Measure outcomes and errors by segment: accent or region, gender where lawful, device and network.
Check speech-recognition error rates, because transcription errors become "vague" or "evasive"
labels. Check verdict mix and reviewer agreement for each segment. Score reasoning separately from
fluency. Send borderline cases to humans.

#### D. Data and storage

**Q29. Design storage for an AI interview product so that the data can be used for training.**
A. Use three layers:
1. An operational database for the live app.
2. Content-addressed media storage.
3. Versioned analytical datasets (Parquet, queried with DuckDB).

Add links between rows (call → turn → session), prompt hashes, human label tables, consent tables and
a media manifest. Export with redaction and per-candidate splits.

**Q30. How do you handle a deletion request for training data?**
A. Keep lineage: a manifest that lists which dataset versions contain each person's rows. On deletion,
remove the source rows, then rebuild every affected dataset version. Do not keep raw biometric data in
datasets.

**Q31. Why store every LLM request and response?**
A. For debugging, audit (why the AI decided something), cost and latency analysis, replay
benchmarks and training data. In this session the stored responses gave the prefill and decode
breakdown that found the cache-miss problem.

**Q32. How do you reduce storage cost of LLM call logs?**
A. Store each repeated system prompt once and reference it by hash. Compress large JSON with zstd.
Keep raw requests for a fixed period, then keep only the normalised form. Here, most of the 0.9 MB of
call data was repeated prompt text.

#### E. Reliability and background jobs

**Q33. What breaks if background jobs live only in process memory?**
A. A restart loses every queued and running job. Sessions stay in "preparing" or "processing"
forever. The fix:
- a durable job table with atomic claims, attempts and backoff;
- reset stale "active" jobs at startup;
- a recovery sweep that re-enqueues stuck sessions.

**Q34. How do you make a post-session pipeline safe to re-run?**
A. Make each step idempotent: skip it if its output exists. For a rescore, delete the derived outputs
first. Use a lock per session so two runs do not race. Alan's pipeline skips existing evidence, scores,
routing, report and summary.

**Q35. Why did the local port add a thread lock to the tone gate?**
A. The original regexes keep state between calls. Node runs one call at a time. Python request threads
can run calls at the same time and mix that state. The lock keeps the same behaviour as Node.

**Q36. What is a unique-key clash bug, and how would you fix the one in Alan?**
A. The next candidate turn uses the last interviewer turn's number + 1. A silence hold writes no
interviewer turn, so the number can repeat and hit the unique index. Fix: use the session's highest
turn number + 1 inside the same transaction.

#### F. Porting and verification

**Q37. How do you prove that a port from TypeScript to Python is exact?**
A. Run the original code and the port on the same inputs, and compare the outputs (differential, or
parity, testing). Bundle the original modules for Node. Stub infrastructure. Generate hundreds of
inputs per function, including edge cases. For stateful code, use in-memory fakes on both sides and
compare every state change. In this session, this found about 150 deviations that normal tests missed.

**Q38. Name five JavaScript-to-Python traps that change results.**
A.
1. Empty lists and objects are true in JavaScript but false in Python.
2. `??` is not `or`.
3. `Math.round` and `toFixed` round half up; Python rounds half to even.
4. `str.replace` replaces only the first match in JavaScript.
5. `JSON.stringify` writes `2.0` as `2`, uses no spaces and drops `undefined`.

Also watch UTF-16 string lengths and regex `\b` / `\s` differences.

**Q39. How do you know a parity test is sensitive enough?**
A. Use a mutation check: change the code on purpose and confirm the test fails. In this session,
changing one constant in the orchestrator failed a scenario. Reverting fixes made 17 M5 tests fail.

**Q40. Should a faithful port copy the original's bugs?**
A. Yes, by default, if the goal is equal behaviour. Copied bugs keep comparisons valid. Then add a
switch (here, a proposed fidelity mode) to apply fixes. This separates "the same as production" from
"better than production".

#### G. Integrity and fraud

**Q41. How would you detect a second person helping the candidate?**
A. On camera: a face count in the browser, checked again on the server from snapshots. In audio:
speaker embeddings for each turn, plus diarisation for a second voice. Behaviour: reading patterns
and unnatural fluency. Start these signals as reviewer-only, and measure their precision. In Alan, the
multiple-faces penalty exists in scoring, but production never writes its input columns.

**Q42. Why is trusting browser-side detection a risk, and how do you reduce it?**
A. A modified client or a virtual camera can send any result. Re-check a sample of snapshots on the
server. Detect virtual-camera device names. Check that what the client says matches the snapshot.
Make the conversation the main test: ask the candidate to explain their own work.

**Q43. How would you optimise a browser face check for performance?**
A. Detect on a downscaled frame (about 384 px). Run in a Web Worker with the GPU. Sample 2–4 frames
per second, adaptively. Summarise each 60 s window, with hysteresis. Upload small 640 px snapshots as
binary. This cuts bandwidth by about 85–90% and stops UI stutter.

**Q44. How do you avoid false "absent" results for honest candidates?**
A. Guide lighting and framing at the device check. Use window ratios, not one frame. Never send an
empty result. Test detection rates across skin tones and lighting. The local Alan bug B1 shows the
risk: an empty result turned an honest candidate into "highRisk".

#### H. Product, cost and candidate experience

**Q45. Estimate the cost of one AI voice interview.**
A. Count tokens per step and multiply by the prices. Add speech-to-text, text-to-speech, video and
recording minutes. For Alan's 20-minute interview: LLM about $0.15–0.30, voice and video about $0.75,
total about $1. Recording is the largest single item.

**Q46. When should you use a top model, and when a small model?**
A. Use a top model where quality drives a decision and latency is not critical: planning and scoring.
Use a fast model on the real-time path: per-turn evaluation. Check the choice with an evaluation set,
not opinion.

**Q47. What makes an AI technical interview feel FAANG-level?**
A.
- Explain the format, timing and hints at the start.
- Let the candidate clarify.
- Ask for the approach before the code.
- Stay silent while the candidate codes.
- Give hints in graded levels.
- Do time checks.
- Never judge during the interview.
- Give time for the candidate's questions.

Make each of these a testable rule.

**Q48. How do you stop an AI interviewer from giving away the answer in a hint?**
A. Write a hint ladder for each problem and review it. Let the LLM only rephrase the hint for the
candidate's code. Validate the wording against the hint level. Fall back to the ladder text if the
check fails. Record each hint level and apply score penalties in code.

**Q49. How do you calibrate hire levels across interviewers, human or AI?**
A. Use a shared rubric with anchors for each level. Run shadow interviews where humans and the AI
score the same candidate. Measure exact and within-one-level agreement. Review disagreements every
week. Adjust anchors or thresholds through versioned changes with evaluations.

**Q50. What are the legal and ethical guardrails for an AI interviewer?**
A.
- Tell candidates that the interviewer is an AI, and record their consent.
- Let humans make the final hiring decision.
- Do not fail anyone automatically on liveness signals.
- Keep audit logs.
- Limit and protect biometric data.
- Test for bias.
- Give a route to appeal or to human review.

### P2. Questions about local Alan (51–60)

**Q51. What is local Alan, and how close is it to production?**
A. It is a Python and React port of vetting_engine Alan that runs on a local LLM. Its logic matches
production: 898 tests pass, and about 850 of them compare directly against the original TypeScript.
Its infrastructure, models and prompts differ. The largest difference is the stand-in prompts.

**Q52. Why did M5 return the input text in the first local run?**
A. Ollama's OpenAI-compatible endpoint ignored `num_ctx` and cut prompts to 4,096 tokens. The M5 system
prompt was lost. The fix was to use Ollama's native `/api/chat`, which honours `num_ctx`. After the fix,
M5 found the planted contradiction and routed to recruiter review.

**Q53. Why is a local live turn about 22 seconds, and what is the first fix?**
A. On the Apple M4, a cache miss means about 27 s of prefill, and decode adds about 7 s. Half of the
calls missed the cache because other calls evicted it. The first fix costs nothing: a dedicated live
instance or slot, keep-alive, and no background calls during interviews. That gives about 10–11 s.

**Q54. Where is the local transcript, and why is `alan_transcripts` empty?**
A. The transcript is in `alan_interview_turns`: one row per spoken turn with `content_text`. The
`alan_transcripts` table exists in both versions, but no code writes to it.

**Q55. What is the most critical local bug, and how do you fix it?**
A. B1. The local UI sends an empty face result when the browser has no `FaceDetector`, so honest
candidates score identity 1. Fix: MediaPipe FaceLandmarker in a Web Worker, a 60 s window summary,
and never send an empty result.

**Q56. Why does local Alan copy production bugs, and how will they be fixed?**
A. Copying them keeps behaviour equal, so parity tests stay valid. A proposed `ALAN_FIDELITY_MODE`
switch will keep `production` as the default for tests. It will add an `improved` mode that applies
fixes B4, B5, B8, B9 and B14–B18.

**Q57. Which local models should you use with 16, 32 and 48 GB of VRAM?**
A.
- **16 GB:** `gemma4:12b` for all steps.
- **32 GB:** `qwen3.8:27b-mtp` with thinking off for M4, or `gemma4:12b` for M4 plus `qwen3.8:27b` for
  planning and scoring.
- **48 GB:** `qwen3.6:35b-a3b` for M4 and `qwen3.8:27b` for planning and scoring.

Check every choice with an evaluation set first.

**Q58. How do you make local Alan's voice sound human?**
A. Replace the browser voice with Kokoro (CPU, Apache 2.0) now, and Chatterbox (GPU, MIT, licensed
voice) later. Stream the speech sentence by sentence. Write replies for the ear. Normalise numbers and
acronyms. Add natural pauses. Stop speaking within 300 ms when the candidate talks. Pre-generate known
lines.

**Q59. How would you prepare local Alan data for training?**
A.
1. Add `turn_id` and `prompt_sha256` to LLM calls.
2. Add tables for labels, consents and a media manifest.
3. Cut turn audio from the recording, with word timings.
4. Export versioned Parquet datasets, split by candidate, with consent and redaction.
5. Never use candidate audio to train Alan's voice.

**Q60. What must be true before local Alan is used with real candidates?**
A.
- Parity passes in both modes.
- The face-check fix is done and tested in a browser.
- Production prompts are imported, and agreement with reviewers is measured.
- p95 turn latency is 3 s or less.
- A restart loses no work.
- Auth is on, and media URLs are signed.
- One real browser interview has passed.

---

*End of document. Update §15 (decision log) and §16 (open items) when a decision changes.*
