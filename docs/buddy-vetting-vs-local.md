# Buddy: vetting_engine vs. local Buddy

How the hosted Buddy in `vetting_engine` works, how this local Python Buddy works, and every place they
differ.

**Short version:** the interview logic is the same code path, ported file for file and checked against
the original TypeScript. That covers session lifecycle, claims, chronology, the M1 plan, the M4
turn-by-turn brain, M5 scoring, reports, routing, the reviewer and admin features, the database
tables and the API routes. What differs is the infrastructure around it: models, speech, video,
storage, queues and auth. The prompt text also differs (see [§4](#4-content-and-data)).

**Ported revision:** vetting_engine `develop` @ `5653beaea` (2026-11-25). The first port matched
`dd7c03e19` (2026-10-29); the second pass brought over everything upstream added in between — the
M5 v4 fraud stack (`SCORER_PROMPT_VERSION` SC-6.0), idempotent `/start`, STT-outage events, claim
upserts and screen snapshots — and removed what upstream removed (the SC-4.0 two-call path and its
summary writer). See [§3a](#3a-m5-v4-fraud-stack-local-replacements).

---

## 1. How the actual Buddy works (vetting_engine)

```mermaid
flowchart LR
    subgraph Client["Candidate app (supply-flow frontend, separate repo)"]
        UI[Interview room] -->|audio stream| CART_STT[Cartesia realtime STT<br/>+ turn-detection model]
        UI <-->|video| DYTE[Dyte meeting + recording]
    end
    subgraph API["vetting_engine (Node/Express)"]
        SES[SessionService] --> Q1[(BullMQ: claim extraction)]
        ORCH[OrchestratorService] --> BRAIN[BrainOrchestrator]
        BRAIN --> M4[M4 evaluator]
        ORCH --> TTS[Cartesia TTS]
        ORCH --> Q2[(BullMQ: post-session)]
    end
    subgraph Worker["Worker process (yarn start:worker)"]
        Q1 --> M0[M0 claims / resume normaliser] --> CHR[Chronology engine] --> M1[M1 plan]
        Q2 --> PIPE[Post-session pipeline: evidence, M5, CX, counter rules, report, routing]
    end
    M0 & M1 & M4 & PIPE --> LLM[Claude / GPT<br/>model per prompt row]
    PROMPTS[(alan_brain_prompts<br/>production DB)] --> M0 & M1 & M4 & PIPE
    API & Worker --> DB[(MySQL)]
    DYTE --> GCS[(Google Cloud Storage)]
    API --> MIX[Mixpanel / Prometheus / GrowthBook]
```

**Lifecycle**

1. **Create session.** `POST /api/buddy/sessions` → `SessionService` freezes a profile snapshot from
   platform tables (`user_list_v4`, `developer_detail`, `ms2_job`). It then enqueues claim extraction
   on BullMQ.
2. **Prepare** (worker; status `preparing`):
   - Claims come from the deterministic Turing-resume normaliser when the resume is structured,
     otherwise from the **M0** LLM claim extractor.
   - The **chronology engine** then flags gaps, overlaps and implausible progressions.
   - **M1** generates the interview plan: stages, primary questions, branches and depth budgets.
   - Status becomes `consent_pending`.
3. **Consent → device check → prepare recording → start.** The device check creates the Dyte meeting.
   Start launches cloud recording and speaks the plan's opening question.
4. **Each turn:**
   - The candidate's audio streams to **Cartesia STT**, and Cartesia's turn-detection model decides
     when the answer is finished.
   - `POST …/utterance` carries the audio and transcript.
   - `OrchestratorService` stores the candidate turn and calls `BrainOrchestrator.advance`.
   - `advance` runs the **M4 evaluator** (one LLM call that writes the acknowledgement and classifies
     the answer), picks the next step, and runs the tone gate. The next step is a plan branch, a
     dynamic follow-up, a meta/pause/protected-topic hold, a stage advance or the closing.
   - The next question is spoken with **Cartesia TTS**.
   - Proctoring events, network telemetry, face snapshots and liveness are recorded alongside.
5. **Complete.** `POST …/complete` → status `processing` → post-session job on BullMQ.
6. **Post-session** (worker):
   - evidence extraction
   - integrity scorers (identity, liveness)
   - **M5 scoring**: claim scorer, deterministic aggregator, tiered rules plus the lightweight
     location/abandonment tier, then the summary writer
   - CX scorer and counter rules
   - track scores, final report, risk flags, routing (`recommended_action`), interview summary
7. **Review.** The admin reviewer UI reads the report, transcript, recording, face snapshots,
   cost and debug data. Reviewers record dispositions and can rescore.

---

## 2. How this local Buddy works

```mermaid
flowchart LR
    subgraph Browser["Browser (frontend/, React + antd)"]
        UI[Interview room] -->|live transcript| WSR[Web Speech API<br/>or server-side Whisper]
        UI -->|speaks question| SYN[speechSynthesis<br/>or macOS say]
        UI -->|15s chunks| REC[MediaRecorder upload]
    end
    subgraph App["backend/ (FastAPI, one process)"]
        SES[SessionService] --> T1[[thread: claim extraction]]
        ORCH[OrchestratorService] --> BRAIN[BrainOrchestrator]
        BRAIN --> M4[M4 evaluator]
        ORCH --> T2[[thread: post-session]]
        T1 --> M0[M0 / resume normaliser] --> CHR[Chronology] --> M1[M1 plan]
        T2 --> PIPE[Post-session pipeline]
    end
    M0 & M1 & M4 & PIPE --> LLM[Ollama<br/>qwen2.5:7b-instruct]
    PROMPTS[(alan_brain_prompts<br/>seeded from backend/prompts/defaults)] --> M0 & M1 & M4 & PIPE
    App --> DB[(SQLite data/alan.db)]
    REC --> DISK[(data/media/)]
```

The lifecycle is **the same seven steps**. The same statuses, endpoints, database rows, LLM steps,
decision rules and report shapes are used. Only these change:

- Candidates, jobs and challenges come from local **Candidates / Challenges / Assignments** pages
  instead of the platform.
- Jobs run on threads inside the API process instead of a BullMQ worker.
- Each LLM step calls a local model through Ollama's native API, so the context-window setting is
  honoured.
- Speech uses the browser, or optional local Whisper and macOS `say`.
- Recordings are written to local disk.

---

## 3. Infrastructure differences

| Area | Buddy in vetting_engine | Local Buddy | Effect on behaviour |
|---|---|---|---|
| Language / stack | Node + Express + Next.js, TypeScript | Python (FastAPI + SQLAlchemy) + React (Vite + antd) | None — logic verified identical |
| LLM provider | Claude / GPT, model per prompt from `alan_ai_models` | Ollama (any OpenAI-compatible server); Claude/GPT still usable if a key is set and a prompt points at them | Different model, so different answer quality |
| LLM fallback | Automatic Claude ↔ GPT failover | Off by default (no second local provider) | Fewer retries on model failure |
| Prompt with no model | Error | Uses `BUDDY_LLM_MODEL` / `BUDDY_LLM_FAST_MODEL` | Works out of the box |
| LLM timeouts / concurrency | Tuned for hosted speed; 50 parallel calls | Timeouts ×4; 2 parallel calls | Slower but doesn't time out |
| Hosted-only LLM features | Prompt caching, reasoning effort, fast service tier | Not available on local models | None for logic |
| Speech-to-text | Cartesia realtime streaming | Browser speech recognition (Chrome/Edge) or local faster-whisper | Transcript accuracy depends on browser or Whisper |
| End-of-answer detection | Cartesia turn-detection model | Mic loudness + silence timing (same thresholds) + "Done answering" button | Slightly different turn-taking feel |
| Text-to-speech | Cartesia sonic (OpenAI fallback) | Browser speech synthesis or macOS `say` | Different voice |
| Video / recording | Dyte meeting, participants, cloud recording, watermark | Browser MediaRecorder uploads 15 s chunks to `data/media/` | No Dyte; recording state kept in memory |
| File storage | Google Cloud Storage signed URLs | Local disk at `/api/buddy/media/…` (no auth) | Local only |
| Background jobs | BullMQ + Redis, separate worker process | Threads inside the app; jobs for the same session run one at a time | Same results |
| Plan cache | Redis | In-memory with expiry | Lost on restart |
| Feature flags | GrowthBook | Code defaults; turn detection and answer continuation set by env vars | Flags not switchable remotely |
| Analytics / metrics | Mixpanel, Prometheus | Debug logs; in-memory counters at `/api/buddy/_metrics` | No dashboards |
| GeoIP for consent IP | Resolves IP to a location | Always empty (the IP itself is stored) | No consent location |
| Database | MySQL, manual SQL migrations | SQLite by default (MySQL supported); tables created at startup | Same schema |
| Auth | Platform JWT + service-to-service API key | Local JWT; no token = user 1 / admin; service API key not ported | Local use only |
| Stale-session sweep | Daily cron | At startup, then every 24 h | Same rule |

## 3a. M5 v4 fraud stack: local replacements

The fraud stack runs on the standard track only, as upstream ("the domain track has its own scoring
pipeline and never reaches this service"). The rule code — R13 / R14, the Location v2 classifier, the
INCOMPLETE short-circuit, verdict snapping, the scorecard projection — is the upstream logic verbatim.

| Piece | Buddy in vetting_engine | Local Buddy | Effect on behaviour |
|---|---|---|---|
| Vision calls (face / background / screen) | GPT vision | `BUDDY_LLM_VISION_MODEL` on the local server; the three prompt rows stay **inactive** until it is set | Off by default. A text-only model would only produce "could not verify" |
| Face matching | SCRFD + AdaFace ONNX models read from GCS, run in-process | Same two models from `data/models/face/` (`.[face]` extra: onnxruntime, numpy, Pillow), same sha256 pins | Files are not shipped; without them the face check is vision-model-only, as upstream without a bucket |
| Voice analysis | Reality Defender + ffmpeg | Same client; needs `BUDDY_REALITY_DEFENDER_API_KEY` and `ffmpeg` | "Not checked" by default |
| Session media lookup | `ChallengeSubmissionsService.getBuddySessionMedia` (signed GCS URLs) | `buddy_session_media.get_buddy_session_media` (files under `data/media/`) | Same selection and ordering rules |
| Profile picture | `developer_detail.avatar` in the developers bucket | Same column; nothing uploads one locally yet | Face check reads NO_REFERENCE (a review verdict, never fraud) |
| Profile country (Location v2) | `developer_detail.country` / `country_id` → `tpm_countries` | Same columns; the Candidates page's Country field writes `country` | Works once a candidate has a country |
| Device country (Location v2) | GeoIP of the consent IP | Always empty (no GeoIP locally) | Problems 3–5 need it, so locally only Problem 1 (said ≠ profile) and Problem 2 (never said) can fire |
| Timezone data | Node ICU (tzdata 2023c in Node 20.10) | Python `zoneinfo` (system tzdata, newer) | Offsets can differ for zones whose rules changed in between (e.g. `Asia/Almaty`) |
| Reviewer scorecard UI | The brain team's separate reviewer UI | A **Scorecard** tab on the session page | Local addition |
| Screen-frame capture | Candidate UI in another repo | Built from the server contract: 12 frames, one every 10 s after screen share starts | Same upload route and limits |
| Prompt rows as switches | Per challenge only | Global defaults count, so Location v2 and the scorecard are on for every standard-track session | Simpler rollout locally |
| Existing database | Hand-written SQL migrations | Missing nullable columns are added at startup (`buddy.db._add_missing_columns`) | An older local DB keeps working |

## 4. Content and data

| Area | Buddy in vetting_engine | Local Buddy | Effect on behaviour |
|---|---|---|---|
| System prompts | Production rows in `alan_brain_prompts`; not in the repo | Stand-ins in `backend/prompts/defaults/`, written from each step's parser and schema | **Biggest difference.** Import production prompts with `scripts/import_prompts.py` |
| Prompt lookup | Per challenge, no global fallback | Per challenge, then falls back to a global default | Works without per-challenge setup |
| Candidates / jobs / challenges | Live platform tables | Local Candidates, Challenges, Assignments pages | Data entered by hand |
| Resume | Downloaded from a URL | Pasted or uploaded text stored locally | Same normalisation afterwards |
| Platform helpers (`buddy_interview`) | Full implementations | Minimal: encryption and track timing work; developer-status update only logs; Dyte participants not ported | Platform side effects missing |

## 5. User interface

| Area | Buddy in vetting_engine | Local Buddy | Effect on behaviour |
|---|---|---|---|
| Candidate interview UI | Separate repo (supply-flow frontend) | Built new from the backend contract | Different look; same API calls |
| Screen share | Per the hosted UI | Required at device check | Stricter |
| Client-side liveness | Hosted implementation | Browser FaceDetector if available, else a brightness check | Weaker signal |
| Admin screens | Sessions, session detail, monitoring, AI prompts | Same screens ported, plus a Rescore button, setup and health pages, and dark mode | Superset |
| Admin data refresh | Original react-query defaults | Slightly different retry and refetch-on-focus settings | Cosmetic |

## 6. Original bugs and quirks

Copied on purpose, so behaviour stays identical, unless marked otherwise.

| Quirk | vetting_engine | Local |
|---|---|---|
| Domain-track recommendation reason is always blank | Yes | Yes (kept) |
| Tone gate carries regex state between calls | Yes | Yes (kept, plus a thread lock) |
| Sign-off repeats if input arrives after the end | Yes | Yes (kept) |
| Answer after an "answer + wait" hold can reuse a turn number and fail | Yes | Yes (kept) |
| Re-answer doesn't restore one acknowledgement field (`ackState`) | Yes | Yes (kept) |
| A current "present" job skips the chronology checks | Yes | Yes (kept) |
| Monitoring "cost by job" shows less than the total | Yes | Yes (kept) |
| `/review/_ping` always returns 401 | Yes | Yes (kept) |
| Inputs named `constructor` / `__proto__` misbehave | Yes | **No** — Python treats them normally |
| Case-insensitive matching on rare letters like `ſ` | JS rules | Approximate |
| Number-like JSON keys | Listed first | Kept in text order (values identical) |

## 7. Performance

Local figures are for qwen2.5:7b-instruct on a 16 GB Mac.

| Stage | vetting_engine (hosted models) | Local Buddy |
|---|---|---|
| Plan generation | Seconds | About 70–100 s |
| Each live interview turn | About 1–2 s | About 10–40 s |
| Post-session scoring | About 1–2 min | About 4–5 min |
| Judgement quality | GPT-5.4 / Claude Sonnet | Weaker. Sometimes mistakes a real answer for "please repeat"; a 14B model for the M4 step helps (set per prompt in AI Prompts) |

Local additions with no upstream counterpart (27 Nov 2026):

- **Uploaded résumé reaches the domain planner.** A PDF / text upload stores only résumé text, which the
  ported projection cannot read, so `m1_domain` received a one-line paragraph. It now receives the text
  (e-mail, phone and profile links removed; capped at 12,000 characters). Structured résumés are unchanged.
  `brain/domain_candidate_context.py::local_domain_candidate_context`.
- **Keep-alive and evaluator pre-warm.** In the recorded sessions the 30–40 s turns were the model being
  reloaded and re-reading the ~3,700-token evaluator prompt; warm turns took 9–12 s. Every Ollama call
  now carries `keep_alive` (`BUDDY_LLM_KEEP_ALIVE`), and the evaluator prompt is primed when a plan is
  ready and at `/start` (`BUDDY_LLM_WARM_UP`, `brain/evaluator_warm_up.py`). When a plan is ready the
  follow-up writer's prompt (`dynamic_followup`) is primed too, before the evaluator's, so a server that
  keeps one prompt per model still ends up holding the evaluator's. Not yet re-measured against a live
  server.
- **Context-window guard.** Ollama truncates an over-long prompt without an error. A call whose
  estimated prompt would not fit `BUDDY_LLM_NUM_CTX` is given a larger window for that call, up to
  `BUDDY_LLM_NUM_CTX_MAX`.
- **Question difficulty and interview depth.** `alan_configuration.interview_tuning` on a challenge
  (easy / intermediate / hard / auto, light / standard / deep / auto). Difficulty is an instruction added
  to the plan writer's message; depth is computed in code from the validated plan and stamped on it as
  per-stage follow-up counts plus two session limits, which the interview brain reads back. The stages'
  own `depthBudget` is never rewritten, because the background-screen scoring reads it as the stage's
  weight. A challenge without the key is untouched.
  `brain/interview_tuning.py`.
- **AMD dual-GPU mode.** `BUDDY_LLM_RUNTIME=amd_dual_gpu` routes live calls and background calls to two
  separately loaded models through the Dual GPU Studio gateway, with a readiness check at start-up and a
  thinking opt-out on live calls. See `docs/amd-dual-gpu.md` and `how_to_run.md`. Not run on AMD hardware.
- **Fixes from the 27 Nov independent review.**
  - A silent stretch after the candidate asks for a moment no longer ends the interview: the service
    marks the hold, the API reports `completeAvailable: false`, and the room keeps listening.
  - When an acknowledgement contains a word the tone gate treats as accusatory, only the acknowledgement
    is dropped; the question survives (`BUDDY_FIDELITY_MODE=improved`, the default; `production` keeps
    the original behaviour and is what the test suite pins).
  - The room re-sends an answer twice (after 5 s and 30 s) when the evaluator is briefly unavailable,
    before showing the "technical issue" screen. The server stores nothing for a failed evaluation.
  - Within `.env` the last assignment of a name wins.
  - A job description added after candidates were assigned now reaches those assignments.

## 8. How the match was verified

The original TypeScript was run side by side with the Python on the same inputs, and outputs had to
be identical. The bridge is in `tools/ts_parity` and `backend/tests/parity/`; it bundles the original
modules with esbuild and runs them in Node.

| Area | Method |
|---|---|
| In-interview brain | The real TS `BrainOrchestrator`, evaluator and follow-up code was driven through 27 interview scenarios. State, next question and LLM request bytes were compared at every turn |
| Post-session scoring | The real TS scoring pipeline vs the Python on 400 generated sessions. Every stored score, report, risk flag and routing decision was compared. Since the second pass this includes the fraud stack: the gates, Tier 4 outcome, Location v2 outcome and scorecard are canned on both sides and every branch (short-circuit, R13 / R14 verdict change, scorecard written / failed / deterministic INCOMPLETE card) must be hit |
| Fraud stack | Location v2 classifier and extractor, fraud rules, scorecard post-processing and schema, Tier 4 verdict parsing / compaction / logging, face geometry: each function against the original with generated inputs. Upstream's own new unit tests are ported too |
| Domain track | A domain-expertise session is created through the API on the seeded demo data with only the model call replaced; the single `m1_domain` request must carry the domain, the application set, the job description and the résumé projection, and the stored plan must have the 17 domain stages |
| Pure logic | Every function, with about 300–2,400 generated inputs each |
| Schemas / tables / queries | All 66 zod schemas, all 28 `buddy_*` tables, 38 repository queries |
| API | All 54 routes: URL, method, auth, validation rules (≈4,000 cases) and response shape |
| Result | First pass: about 150 deviations found and fixed. After the second pass (Nov 2026) 1,589 tests pass in this Buddy Tech copy (1,312 in the plain Buddy port it was merged from, 443 of which run the original TypeScript side by side, most as batches of hundreds of generated cases); all re-run against `5653beaea` with the parity harness installed |

Local audio path additions (27 Nov 2026, second pass):

- **Vocabulary hint for speech recognition** (`BUDDY_WHISPER_VOCABULARY`, off by default). The names in
  the session's interview plan are passed to Whisper as `hotwords` (`speech_vocabulary.py`), so a small
  model spells tool and employer names correctly. Tried on synthetic clips only.
- **Speech recognition on this server by default.** `BUDDY_STT_PROVIDER=auto` uses local Whisper when
  `faster-whisper` is installed; the model is loaded at start-up from the local cache. The audio is
  decoded in `speech_to_text_service.py::decode_audio` because `faster-whisper` 1.2.1's own loader fails
  with PyAV 19.
- **Installed voices first.** `frontend/src/lib/tts.ts` prefers a voice installed on the device over a
  network voice (which starts late and fails offline); a network voice is used only when the device has
  no English voice of its own, and the device check says so.
- **Speech test in the device check.** `POST /api/buddy/sessions/:id/speech_check` runs one spoken
  sentence through the recognition the interview will use; Continue is disabled until it is understood.
- **Per-reply audio timing.** Table `alan_local_turn_timings`, `POST .../turn_timing` (browser half),
  `GET /api/local/sessions/:id/audio_timing`, shown under Debug → Latency & Metrics.
- **End-of-answer detection without the browser recognizer.** When the browser recognizer reports a
  service error, or returns nothing while the candidate has audibly spoken for 2 s, the turn ends on the
  microphone level after the normal pause instead of waiting for the hard timeout. The level is also
  sampled from a timer, so a hidden tab no longer reads the candidate's voice as silence.

Document uploads (27 Nov 2026):

- **Word `.docx` résumés**, read with the standard library (`api/document_text.py`); old `.doc` files are
  refused with instructions. Uploads are capped at 10 MB.
- **Job description from a file.** `POST /api/local/documents/extract_text` returns the text of a PDF,
  `.docx`, TXT or MD file; the Challenges form puts it in the job description box. Nothing is stored
  until the challenge is saved.

## 9. Not verifiable locally

| Item | Why |
|---|---|
| MySQL-only telemetry JSON updates, decimal precision, order of unsorted queries | Only SQLite is available locally |
| Request validation | Follows Joi's documented defaults; Joi itself couldn't be run |
| Disposition, prompt-edit and rescore UI actions | Not clicked, to avoid changing data |
| A live interview in a real browser with a microphone | All testing was scripted |
| Tier 4 with real media | No vision model, face-model files, `ffmpeg` or Reality Defender key on this machine; the pipelines are tested with fakes and temp files |
| Screen-frame capture in a real browser | Simulated (fake clock, video and fetch); not run against a real screen share |
| MySQL upserts (`ON DUPLICATE KEY UPDATE`) | Compile-checked only; SQLite runs for real |
