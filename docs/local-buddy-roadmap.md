# Local Buddy: improvement roadmap and bug register

This plan turns the local Python Buddy from a faithful port into something you can trust for
evaluation and, eventually, real screening. Every item names the files involved, the fix,
how to prove it works, and a rough size. Sizes assume one engineer who knows the codebase:
S ≈ ½–1 day, M ≈ 2–4 days, L ≈ 1–2 weeks.

All paths are relative to the Buddy folder.

---

## 0. One design decision first: a "fidelity mode" switch

About half the bugs below are **production bugs that the port reproduces on purpose**, so the parity
tests stay green. Fixing them silently would make local Buddy stop matching production, and the
parity suite would start failing.

**Solution:** add one setting, `BUDDY_FIDELITY_MODE`, in `backend/buddy/config.py`:

| Value | Behaviour | Used by |
|---|---|---|
| `production` (default) | Reproduces production exactly, bugs included | Parity tests, comparing against production |
| `improved` | Applies the fixes marked **[fidelity-gated]** below | Day-to-day local use, demos, evaluations |

- Each gated fix reads `get_properties().fidelity_mode == "improved"`.
- The parity suite pins `production` through a pytest fixture.
- Every gated fix also gets a unit test in `improved` mode.
- Local-only bugs (marked **[local]**) are fixed unconditionally.

Size: S.

---

## 1. Roadmap at a glance

| Phase | Goal | Main items | Size |
|---|---|---|---|
| **P0: Trust** (week 1–2) | Results you can believe | Face check rebuilt on MediaPipe; production prompts imported; thinking switch; durable jobs; auth on; real browser end-to-end test | ~2 weeks |
| **P1: Speed & voice** (week 3–4) | Conversation that feels live | Model sizing; per-step context window; GPU priority for the live turn; streaming M4 and early acknowledgement; early start on end-of-turn; Whisper + voice detection; local TTS | ~2 weeks |
| **P2: Fraud signals** (week 5–6) | Catch what production misses | Multiple faces end-to-end; server-side snapshot checks; virtual-camera detection; same-speaker / second-voice checks; reading-pattern signals | ~2 weeks |
| **P3: Measure** (week 7–8) | Know whether a change helps | Evaluation sets from reviewed sessions; prompts in version control; per-stage metrics; calibration and fairness dashboards | ~2 weeks |
| **P4: Product** (week 9–10) | Recruiter control | Domain difficulty setting; configurable stage script; role overlays; using speech-recognition confidence; acting on candidate-experience scores | ~2 weeks |
| **P5: Hardening** (ongoing) | Safe to share | Fallback model; backups; MySQL verification; metrics endpoint; load test | ~1 week |

---

## 2. Bug register

Severity: **Critical** = wrong outcome for a candidate · **High** = breaks an interview or a
key signal · **Medium** = wrong data or poor experience · **Low** = cosmetic.

| ID | Bug | Sev | Origin | Status |
|---|---|---|---|---|
| B1 | Face check sends an empty result → honest candidate scored identity 1 / highRisk | **Critical** | Local UI | Open |
| B2 | No per-step thinking switch → Qwen 3.x thinks on every live turn | High (latent) | Local | Open |
| B3 | Background jobs held in memory → restart leaves sessions stuck in `preparing` / `processing` | High | Local | Open |
| B4 | `multiple_faces_seen` / `virtual_background_active` never written → second-person penalty never fires | High | Production (reproduced) | Open [fidelity-gated] |
| B5 | Turn-number clash after an "answer + wait" hold → unique-key error mid-interview | High | Production (reproduced) | Open [fidelity-gated] |
| B6 | Auth off by default and media served without auth | High if exposed | Local | Open |
| B7 | Candidate `ended_at` stamped after the silence wait → local latency reads better than production | Medium | Local UI | Open, decision needed |
| B8 | Current ("present") job never reaches the chronology rules | Medium | Production (reproduced) | Open [fidelity-gated] |
| B9 | Domain-track recommendation reason always blank | Medium | Production (reproduced) | Open [fidelity-gated] |
| B10 | Small model misreads real answers as "please repeat" | Medium | Local (model) | Mitigated in prompt; open |
| B11 | Chrome speech recognition sends candidate audio to Google | Medium (privacy) | Local | Open |
| B12 | One GPU shared by live turns and background scoring | Medium | Local | Open |
| B13 | Liveness reads one frame per minute instead of a 60-second window | Medium | Local UI | Open |
| B14 | Tone gate keeps regex state between calls → a harsh phrase can slip through on the next session | Low | Production (reproduced) | Open [fidelity-gated] |
| B15 | Re-answer rollback doesn't restore `ackState` | Low | Production (reproduced) | Open [fidelity-gated] |
| B16 | Monitoring "cost by job" shows one session instead of the job total | Low | Production (reproduced) | Open [fidelity-gated] |
| B17 | `GET /api/buddy/review/_ping` always returns 401 | Low | Production (reproduced) | Open [fidelity-gated] |
| B18 | Identity card shows PASS while the score is forced to 3 / unclear | Low (confusing) | Production (reproduced) | Open [fidelity-gated] |
| B19 | Text cut in the middle of an emoji is stored as U+FFFD | Low | Local storage choice | Accept |

### B1: Face check sends an empty result (Critical)

- **Where:** `frontend/src/lib/media.ts` → `computeLiveness()`; `frontend/src/pages/interview/integrity.ts` → `submitLivenessWithSnapshot()`.
- **Root cause:** `computeLiveness` uses `window.FaceDetector`, which most desktop browsers don't
  provide. When it's missing and the room is bright, the function returns `{}`, so the UI omits
  `clientResult`. The backend, like production, reads a missing `detected` value as `not_detected`.
  After 3 checks the face-visible ratio is 0, so identity becomes 1 / highRisk.
- **Fix:**
  1. Add `@mediapipe/tasks-vision` to `frontend/package.json`. Ship `face_landmarker.task` (~4 MB)
     under `frontend/public/models/` so it works offline.
  2. New `frontend/src/lib/faceTracker.ts`: load FaceLandmarker once (GPU delegate, CPU fallback),
     with `numFaces: 3` and blendshapes plus the facial transformation matrix enabled. Run it on
     the webcam video at 2–4 frames per second.
  3. Every 60 seconds, summarise the window into the production `clientResult` shape:

     | Field | How |
     |---|---|
     | `detected` | Face present in ≥ 50% of frames |
     | `confidence` | Average per-frame score: 0.1 when there's no face; 0.5 floor when a face is present; raised towards 1.0 by how directly the face is looking at the screen |
     | `framing` | `ok` / `partial` / `absent`, from the landmark box against a target rectangle (centre ±20% wide, ±25% tall, area ≥ 2%) |
     | `inFrame`, `centered` | From the same box |
     | `lookingAway` | Head turned more than ~30° side to side or ~20° up/down, or eyes looking away (blendshape `eyeLookOut*`/`eyeLookIn*` > 0.6), in ≥ 40% of frames |
     | `multipleFaces` | Two or more faces in ≥ 2 frames (used by B4) |

  4. **Never send an empty result.** If MediaPipe fails to load, send
     `{detected: false, confidence: 0.1, framing: "absent"}` with `challengeType: "tracker_unavailable"`,
     so the result is explicit, and show a banner to the candidate.
  5. Remove the `FaceDetector` and brightness-only code paths.
- **Thresholds:** production's exact values live in the hosted candidate app. Mark the ones above as
  provisional in `faceTracker.ts`, and replace them once the supply-flow frontend code is read.
- **Prove it:** Playwright test with a fake camera feed (Chrome
  `--use-file-for-fake-video-capture`): a face video gives `detected: true`, and an empty-room video
  gives `detected: false`. Backend scenario: 5 detected checks → identity 5. A real Chrome run
  shows `framing` and `lookingAway` in the session's Debug tab.
- **Size:** M.

### B2: No per-step thinking switch (High, latent)

- **Where:** `backend/buddy/services/buddy/brain/brain_llm_client.py` → `_invoke_ollama_native()`.
- **Root cause:** Ollama's `think` flag is never sent, so Qwen 3.x and Gemma 4 think by default,
  which can take tens of seconds on M4.
- **Fix:**
  1. Add to `config.py`: `BUDDY_LLM_THINK_CALL_TYPES` (default `m1_plan,m1_domain,m5_scorer,m5_scorer_domain,m5_scorer_summary`).
  2. In `_invoke_ollama_native`, set `body["think"] = call_type in think_set`. Ollama ignores the
     flag for models that don't support it.
  3. Per-step context window: `BUDDY_LLM_NUM_CTX_FAST` (default 8192) for the fast call types,
     `BUDDY_LLM_NUM_CTX` for the rest.
  4. Keep the existing `<think>` stripping as a safety net.
- **Prove it:** unit test on the request body for each call type; measure M4 latency on
  `qwen3.8:27b` with thinking on vs off.
- **Size:** S.

### B3: Background jobs lost on restart (High)

- **Where:** `backend/buddy/queues.py` (thread pool); queue users in `claim_extraction_service.py` and `post_session_pipeline_service.py`.
- **Root cause:** jobs live only in memory, so a restart drops them and their sessions stay in
  `preparing` or `processing` forever.
- **Fix:** a job table in the database. No Redis, keeping the local setup simple.
  1. New model `alan_local_jobs` (id, queue, job_key, args JSON, status, attempts, max_attempts,
     next_run_at, last_error, timestamps), with a unique index on (queue, job_key) for de-duplication.
  2. `enqueue_job()` inserts a row. Worker threads claim rows atomically (`UPDATE … WHERE status='waiting' AND next_run_at<=now` with a claim token) and run them.
     Processors are looked up by queue name instead of passing a function.
  3. On startup, reset rows stuck in `active` for more than 10 minutes back to `waiting`.
  4. **Recovery sweep:** sessions in `preparing` or `processing` with no live job get re-enqueued
     (claim extraction or post-session respectively).
  5. `/api/local/jobs` and the Health page read from the table.
- **Prove it:** start a post-session job, kill the server mid-run, restart; the session reaches
  `completed`. Test that a duplicate `job_key` doesn't create a second row.
- **Size:** M.

### B4: Multiple faces and virtual background never recorded (High) [fidelity-gated]

- **Where:** `backend/buddy/api/schemas/buddy_sessions.py` → `SubmitBuddyLivenessClientResult`;
  `backend/buddy/services/buddy/liveness_service.py` → `record_challenge()`.
- **Root cause (production):** the API doesn't accept `multipleFaces` or `virtualBackground`, and
  `record_challenge` never sets the columns the scorer reads.
- **Fix (improved mode):**
  1. Accept optional `multipleFaces` and `virtualBackground` booleans in the liveness request.
  2. In `record_challenge`, write `multiple_faces_seen` and `virtual_background_active`.
  3. The UI sends `multipleFaces` from B1. For `virtualBackground`, add a cheap check: very
     uniform edges around the head, or an unusually low-variance background; mark it provisional.
- **Prove it:** a scenario with 4 multiple-face checks caps identity at 2. Parity tests in
  production mode still pass.
- **Size:** S once B1 is done.

### B5: Turn-number clash after an "answer + wait" hold (High) [fidelity-gated]

- **Where:** `backend/buddy/services/buddy/orchestrator_service.py:925`.
- **Root cause:** the candidate turn is numbered from the last *interviewer* turn + 1. A silence
  hold writes no interviewer turn, so the next answer reuses an existing number, hits the
  `uq_turns_session_seq` unique key, and the request fails with a 500.
- **Fix:** number from `MAX(sequence_num)` for the session + 1, inside the same transaction.
  Interviewer turns follow on from the candidate turn's number.
- **Prove it:** a scenario covering answer → wait → silence hold → answer, which today raises
  `IntegrityError`.
- **Size:** S.

### B6: Auth off by default, media unauthenticated (High if exposed)

- **Where:** `.env` (`BUDDY_AUTH_DISABLED=true`); `backend/buddy/api/media.py`.
- **Fix:**
  1. Bind to `127.0.0.1` unless `BUDDY_ALLOW_REMOTE=true`. Refuse to start with auth disabled on a
     non-localhost address.
  2. Media links get HMAC signatures (`?exp=…&sig=…`, 1-hour lifetime) generated by `MediaService.signed()`; `media.py` verifies them.
  3. Add a Login page to the UI for when auth is on, and a `scripts/create_admin.py`.
- **Prove it:** with auth on, an unsigned media URL returns 403; an expired signature returns 403.
- **Size:** M.

### B7: Candidate `ended_at` stamped after the silence wait (Medium, decision needed)

- **Where:** `frontend/src/lib/answerCapture.ts:289` (`endedAt: new Date()`).
- **Root cause:** `ended_at` is set when the silence timer fires. Production's Monitoring code says
  Human → AI latency "includes VAD silence threshold", which suggests production stamps the end of
  actual speech.
- **Fix:** record `lastSpeechAt` whenever loudness crosses the speech threshold or the speech
  recognizer returns words, and send `endedAt = lastSpeechAt`. Confirm against the supply-flow
  frontend before switching.
- **Prove it:** the Monitoring Human → AI number grows by roughly the silence wait.
- **Size:** S.

### B8: Current job skipped by the chronology checks (Medium) [fidelity-gated]

- **Where:** `backend/buddy/services/buddy/chronology_engine_service.py:478` → `_to_months()`.
- **Root cause:** the normaliser writes `end_date: "present"`, and `_to_months("present")` returns
  None, so the current role drops out before any rule runs.
- **Fix:** in improved mode, map `"present"` to the session's creation month (not "now", so
  rescores give the same result). Check each rule that assumed current roles were excluded:
  CHR-012 (multiple current roles) already handles them separately.
- **Prove it:** a gap between the last past role and the current role now produces a timeline issue.
- **Size:** S.

### B9: Domain-track recommendation reason always blank (Medium) [fidelity-gated]

- **Where:** `backend/buddy/services/buddy/domain_scoring_pipeline.py:447`.
- **Root cause:** reads `report["decisionRationale"]`, which doesn't exist. The rationale is at
  `report["m5"]["decisionRationale"]`, the same place line 623 already reads it.
- **Fix:** read `(report.get("m5") or {}).get("decisionRationale")` and fall back to the first
  decision reason.
- **Prove it:** a domain session shows a non-empty reason in the reviewer header.
- **Size:** S.

### B10: Small model misreads real answers as "please repeat" (Medium)

- **Where:** `backend/prompts/defaults/m4_evaluator_fast.md`; model choice.
- **Root cause:** a 7B model anchors on the last message in the conversation history.
- **Fix, in order:**
  1. A stronger or MoE model for M4 (P1).
  2. Put a sentence like "The candidate's newest reply is:" right before `currentAnswer`, without
     changing the JSON contract.
  3. Guard in improved mode only: if M4 says "repeat" but the answer has ≥ 12 words and no
     repeat phrase, re-run M4 once at temperature 0, then accept its result.
- **Prove it:** a fixed set of 50 tricky turns, scored by repeat-misclassification rate.
- **Size:** S for the prompt and guard; the model is P1.

### B11: Chrome speech recognition leaves the machine (Medium, privacy)

- **Fix:** see P1 "Whisper + voice detection". Make `BUDDY_STT_PROVIDER=whisper` the default once
  it's installed, and keep browser recognition for live captions only (display, not scoring).
- **Size:** part of P1.

### B12: One GPU shared by live turns and scoring (Medium)

- **Where:** `queues.py`; `brain_llm_client.py`.
- **Fix:** a priority gate in `BrainLlmClient`. Fast call types take the GPU first. Background
  calls (`m0`, `m1`, `m5*`, `evidence`, `cx`, `interview_summary`) wait while any session is
  `in_progress` and a live call happened in the last 60 seconds (configurable). Implement as
  separate semaphores plus an "active live sessions" counter.
- **Prove it:** p95 M4 latency during a concurrent scoring job stays within 10% of an idle GPU.
- **Size:** S.

### B13: Liveness uses one frame instead of a window (Medium)

- Fixed by B1, which summarises a 60-second window at 2–4 frames per second.

### B14–B18: Low-severity production bugs [fidelity-gated]

| ID | Fix | Where |
|---|---|---|
| B14 | Reset each rule's `last_index` at the start of `_apply_tone_gate` | `brain/tone_gate.py` |
| B15 | Add `ackState` to `STATE_SNAPSHOT_FIELDS` | `answer_continuation.py:45` |
| B16 | Sum brain cost across a job's sessions instead of taking one | `admin/buddy_monitoring_service/__init__.py` → `_get_cost_by_job` |
| B17 | Use the normal `auth` + `require_admin` chain | `api/buddy_review.py:40` |
| B18 | Show "UNCLEAR" when a gate forces the score to 3, instead of PASS | identity/liveness label mapping in `brain_scoring_pipeline.py` |

Each is size S, with a scenario test in improved mode.

---

## 3. Phase plan in detail

### P0: Trust (weeks 1–2)

| # | Item | Steps | Done when |
|---|---|---|---|
| P0.1 | **Fidelity mode switch** | §0 | The parity suite passes in `production`; improved-mode tests pass |
| P0.2 | **B1 face check** | §2 B1 | A real Chrome run shows correct identity on a present face |
| P0.3 | **Import production prompts** | Export `alan_brain_prompts` + `alan_ai_models` from a read replica (JSON or SQL dump) → `python -m scripts.import_prompts dump.json --as-global --model <local-model>`. Keep the stand-ins under `prompts/defaults` as fallback | Health shows 0 missing keys; `created_by` ≠ `seed` on active rows |
| P0.4 | **B2 thinking switch + per-step context** | §2 B2 | M4 request body has `think: false` |
| P0.5 | **B3 durable jobs** | §2 B3 | The kill-and-restart test passes |
| P0.6 | **B5, B9 quick fixes** | §2 | Scenario tests pass |
| P0.7 | **B6 auth / media signing** | §2 B6 | Unsigned media returns 403 with auth on |
| P0.8 | **Browser end-to-end test** | Playwright + Chrome with a fake camera/mic (`--use-fake-device-for-media-stream`, a WAV of scripted answers). Drives login → assignment → consent → device check → 6 turns → complete → report | The suite passes in CI; Human → AI metrics are filled |

### P1: Speed and voice (weeks 3–4)

| # | Item | Design | Done when |
|---|---|---|---|
| P1.1 | **Model sizing by VRAM** | Presets in `.env.example`: 16 GB → `gemma4:12b`; 32 GB → `qwen3.8:27b-mtp-q4_K_M` (thinking off for M4); 48 GB → `qwen3.6:35b-a3b` (M4) + `qwen3.8:27b` (M1/M5). `OLLAMA_KEEP_ALIVE=-1`, `OLLAMA_MAX_LOADED_MODELS=2` | Health shows the preset loaded and warm |
| P1.2 | **B12 GPU priority** | §2 B12 | p95 M4 latency unaffected by scoring |
| P1.3 | **Stream M4, speak the acknowledgement early** | Ollama `stream: true`; an incremental JSON scanner finds the closing quote of `"ack"`. The server sends the ack to the client over a server-sent-events channel (`GET …/turns/stream`) while it keeps parsing; the UI speaks it at once. The normal `utterance` response still returns the full `nextTurn`. Parsing, validation and fallbacks are unchanged, and the full text is parsed exactly as today | Time to first audio drops by ~50% |
| P1.4 | **Early start on end-of-turn** | The UI sends a provisional `utterance` when its early end-of-turn signal fires (`eagerEndThreshold`). If the candidate keeps talking, the existing re-answer path (`supersedesAnswerToTurnId`) replaces it. Throttle to one provisional call per turn | Measured silence before Buddy replies drops |
| P1.5 | **Whisper + voice detection** | `uv pip install faster-whisper`; model `large-v3-turbo` on GPU, `small.en` on CPU. Silero VAD for end-of-speech detection. `SpeechToTextService` transcribes the uploaded audio; stream partial transcripts for captions | Live captions in Firefox and Safari; no audio leaves the machine |
| P1.6 | **Local TTS** | Add a `kokoro` (or `piper`) provider to `tts/impl/`, writing wav files to `media/<sid>/tts/`. Pre-generate speech for the plan's next primary question while the candidate is answering | Natural voice; next-question audio ready on cache hit |
| P1.7 | **Prefix caching option** | Optional `BUDDY_LLM_BACKEND=vllm` pointing at a vLLM/SGLang server with automatic prefix caching (the M4 system prompt is reused across turns) | M4 prefill time drops on repeated turns |

### P2: Fraud signals (weeks 5–6)

| # | Signal | Design | Output |
|---|---|---|---|
| P2.1 | **Multiple faces** | §2 B4 | Identity penalty fires |
| P2.2 | **Server-side snapshot check** | New `SnapshotVerifier` job: run MediaPipe Python (or InsightFace) on each stored face snapshot; compare face count and presence with what the browser reported; flag disagreements | New `alan_risk_flags` type `client_server_mismatch` |
| P2.3 | **Same person throughout** | Face embeddings (InsightFace) from the snapshots; cosine similarity against the first identity-check snapshot; flag below 0.5 | Risk flag `face_identity_change` + reviewer timeline |
| P2.4 | **Same speaker, no second voice** | Speaker embeddings (SpeechBrain ECAPA) per candidate answer; similarity to the first answers; diarization (pyannote) on the recording to detect a second speaker | Risk flags `speaker_change` / `second_voice` |
| P2.5 | **Virtual camera** | Device-label heuristics (`OBS`, `Virtual`, `ManyCam`, `Snap Camera`) at device check, plus frame-timing regularity | Proctoring event `virtual_camera_suspected` |
| P2.6 | **Reading-aloud pattern** | Combine words per second, filler-word rate, eyes moving sideways (from B1's blendshapes), answer-start latency and how much it varies | Reviewer-only signal first; promote to scoring only after the P3 evaluation shows it holds up |

All new signals start as **reviewer-only** (no effect on the verdict), as production treats
liveness. Each is promoted to scoring only once P3 shows its precision.

### P3: Measure (weeks 7–8)

| # | Item | Design |
|---|---|---|
| P3.1 | **Evaluation sets from reviewed sessions** | Export production sessions that have reviewer dispositions (turns, claims, plans, reports; anonymised) → `evals/datasets/*.jsonl`. Labels: reviewer action as the verdict; for M4, a sample of turns hand-labelled with classifications |
| P3.2 | **Evaluation runner** | `python -m evals.run --stage m4|m1|m5 --model X --prompts Y`. M4: classification accuracy and repeat-misread rate. M5: verdict agreement with reviewers (accuracy, FAKE recall). M1: rubric scored by a strong model as judge, plus coverage checks (deterministic). Reports go to `evals/reports/` |
| P3.3 | **Prompts in version control** | `prompts/` becomes the source of truth; `seed.py` loads by content hash; a CI job runs the evaluation subset whenever a prompt changes and fails on regression |
| P3.4 | **Calibration dashboard** | Monitoring tab: verdict mix by role, region and week; agreement with reviewers; drift alerts |
| P3.5 | **Fairness slices** | Transcription word-error rate and verdict mix by accent/region (self-reported or inferred country). Alert when gaps exceed set thresholds |

### P4: Product (weeks 9–10)

| # | Item | Design |
|---|---|---|
| P4.1 | **Domain difficulty setting** | `alan_configuration.domain_interview.difficulty`: `junior` / `mid` / `senior` / `expert`, plus optional `focus_dimensions`. Passed into the `m1_domain` input; a prompt rule maps each level to scenario complexity and depth budgets. The code clamps total depth per level |
| P4.2 | **Configurable stage script** | `domain_interview.stages` overrides `DOMAIN_STAGE_IDS` (validated against known stage templates, with dimension mapping kept) |
| P4.3 | **Role overlays** | Fill `roleOverlay` from `alan_brain_prompts` `role_overlay` rows using `resolve_role()`. The code path exists; it's passed as null today |
| P4.4 | **Use speech-recognition confidence** | Store Whisper per-word confidence on the turn; when confidence is low, M4 gets an "unclear audio" hint and Buddy asks to repeat, instead of labelling the answer evasive |
| P4.5 | **Act on candidate-experience scores** | Low CX scores and feedback ratings below 3 feed a weekly report and become evaluation cases for M4 tone |

### P5: Hardening (ongoing)

| # | Item | Design |
|---|---|---|
| P5.1 | **Fallback model** | `BUDDY_LLM_FALLBACK_MODEL` (a smaller local model, or a hosted model if a key is set); the circuit breaker switches to it |
| P5.2 | **Backups** | Nightly SQLite `.backup` plus `data/media` snapshot; 14-day retention |
| P5.3 | **MySQL verification** | Run the scenario suite against MySQL 8 in Docker; covers the native `JSON_ARRAY_APPEND` / `JSON_SET` paths |
| P5.4 | **Metrics endpoint** | Expose `buddy.metrics` in Prometheus format at `/metrics` |
| P5.5 | **Load test** | Locust: N concurrent scripted interviews; record p95 turn latency and job backlog for each hardware preset |

---

## 4. Order and dependencies

```
P0.1 fidelity switch ──┬─> B5, B8, B9, B14–B18 fixes
                       └─> P2 signals (improved mode)
P0.2 face check (B1) ───> P2.1 multiple faces ──> P2.3 face identity
P0.3 prod prompts ──────> P3 evaluations (meaningful baselines)
P0.4 thinking switch ───> P1.1 model presets ──> P1.3 streaming
P0.5 durable jobs ──────> P2.2 / P2.3 / P2.4 background checks
P0.8 browser end-to-end > every UI change afterwards (regression guard)
P1.5 Whisper ───────────> P2.4 speaker checks, P4.4 transcription confidence
P3.1 eval sets ─────────> promoting any P2 signal into scoring
```

## 5. Definition of done for "local Buddy is trustworthy"

1. Parity suite green in `production` mode; improved-mode suite green.
2. A browser end-to-end interview passes, with a real face → identity ≥ 4, and an empty room → identity ≤ 2.
3. Production prompts active; M5 verdict agreement with reviewers measured on ≥ 100 sessions.
4. p95 live-turn latency ≤ 3 s on the chosen hardware preset.
5. Restart during scoring loses nothing.
6. Auth on, media signed, nothing listening beyond localhost unless explicitly enabled.
