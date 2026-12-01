# Offline audit findings (28 Nov 2026)

Raw output of the audit behind `offline_plan.md`. Each finding was written by one reviewer; where a
verdict is shown, a second reviewer re-read the code and tried to refute it. The text is the
reviewers' own and has not been edited. "Not double-checked" means no second reviewer looked.
Nothing here was run on the target machine, with a real model, or with a real voice.

## Network use by the backend

Backend outbound audit (area NET), both projects. With default settings the backend itself is clean: the only hosts it contacts are the local LLM server and, when the Whisper model is not yet cached, huggingface.co. The gaps are at the edges: how a missing local asset is handled, the start script, the browser recogniser, one stale doc line, and the Docker runner in Alan_tech. Seven findings: 4 high, 1 medium, 2 low.

Answers to the four questions:
- (a) Hosted fallback: no. `ALAN_BRAIN_FALLBACK_ENABLED` defaults to false, is forced false in AMD mode, and `resolve_fallback_model` returns None for any local model even when the flag is true. A failed or timed-out local call never goes to Anthropic or OpenAI. No prompt row in either database pins a model.
- (b) Whisper model missing and no network: the hub attempt runs on a background thread at start-up, holding the model lock. The installed huggingface_hub 2.5.0 sends that request with `timeout=None`. With the hub forced offline and an empty cache it failed in 0.09 s; with a black-holed network it is bounded only by the OS (inferred). The server still logs "Alan API ready". The candidate's speech test fails with a "check your microphone" message, becomes skippable after two failures, and the interview then runs on empty transcripts (NET-1).
- (c) Phone-home at import or first use: none found. huggingface_hub's update check lives only in its CLI, telemetry is explicit-call only, faster-whisper's VAD model and tokenizer are local files, and opentelemetry is the API package with no exporter. With the model cached, Whisper loaded in 0.23 s with the hub forced offline.
- (d) Data leaving when the internet is present, default settings: nothing from the backend. From the browser, the Web Speech recogniser is started for every answer even when Whisper does the transcription, so answer audio goes to the browser vendor's online service (NET-3).

Other default-off paths (Reality Defender, Cartesia/OpenAI TTS, vision checks, hosted LLMs) all fail before any network call when no key or model is set.

Seen outside my area, not reported as findings:
- Alan's `run.sh` hard-codes `--host 127.0.0.1`, so the LAN scenario cannot connect at all; Alan_tech has a `HOST` switch that requires auth.
- A plain `http://<lan-ip>` page is not a secure context, so Chrome will likely refuse the microphone there (inferred).
- The default `ALAN_LLM_BASE_URL` uses `localhost`, and httpx drops idle connections after 5 s; on Windows an IPv6-first lookup could add a delay per call (inferred, not checked).

I did not read `.env` values. The only values seen were the non-secret ones the app's own status call prints (speech provider resolves to auto, model base.en).

Plan-level suggestion: one `ALAN_OFFLINE=true` switch that sets `HF_HUB_OFFLINE=1`, refuses hosted providers, sets `trust_env=False`, and tells the UI not to start the browser recogniser, plus one preflight that fails loudly on any missing local asset (Whisper model, Docker images).

### Checked and found sound

- backend/alan/config.py:107,169 + brain/brain_fallback_policy.py:44-50 + brain/brain_llm_client.py:361-381: hosted fallback is off by default, forced off in AMD mode, and returns None for any local model, so a failed local call never goes to Anthropic/OpenAI.
- data/alan.db in both projects (sqlite3 -readonly): every alan_brain_prompts.model_id is empty and alan_ai_models holds only the local default, so no prompt row routes to a hosted provider.
- backend/alan/services/alan/speech_to_text_service.py:141 with the model cached: local_files_only=True is tried first; reproduced a 0.23 s load with HF_HUB_OFFLINE=1, so no hub contact when the cache is complete (cache on this Mac has all four files plus the tree listing).
- Installed faster_whisper 1.2.1: VAD model is bundled (faster_whisper/assets/silero_vad_v6.onnx) and the tokenizer is read from the snapshot's tokenizer.json (transcribe.py:700-704); no download on first transcription.
- Installed huggingface_hub 2.5.0: update check exists only in cli/_cli_utils.py, cli/extensions.py and cli/_skills.py; send_telemetry is explicit-call only and faster-whisper never calls it; nothing runs at import.
- Both .venv package lists (identical set): no analytics or error-reporting packages; opentelemetry is the API package only, with no SDK or exporter.
- backend/alan/services/alan/alan_mixpanel_service.py: track() only logs at DEBUG and bumps a local counter; no network.
- backend/alan/services/alan/dyte_service.py + orchestrator_service.py:361-379: meetings and recording state are in-process; start_recording flips state synchronously so the ported 10 s wait returns on its first poll.
- backend/alan/services/alan/realtime_token_service.py: the STT token is generated in-process; the ported retry wrapper has no network hop.
- backend/alan/services/alan/tts/: default provider is browser (no server audio); the Cartesia and OpenAI implementations raise TtsNotAvailableError before any HTTP call when no key is set; say is local subprocess only.
- backend/alan/services/alan/brain/tier4/: Reality Defender audio check gated on an API key (unset by default); vision checks gated on prompt rows that need ALAN_LLM_VISION_MODEL; face ONNX models read from a local directory with sha256 pins; media_source.py reads local files and uses a bounded timeout for real URLs.
- backend/alan/services/alan/network_telemetry_service.py + session_service.py:172-180 + api/common.py:181-221: IP is taken from the request; no external geo-IP or IP-lookup call.
- backend/alan/main.py lifespan (both projects): only local work at start-up (AMD gateway preflight on the configured gateway, init_db, seed, job recovery, sweeper, Whisper preload on a background thread).
- backend/alan/api/local.py:570-609 + backend/alan/amd_runtime.py:51-74: health and AMD probes use 3 s timeouts and only the configured LLM URLs.
- backend/alan/services/alan/brain/build_info.py:44-62: git rev-parse is local with a 2 s timeout.
- Whole backend/alan tree in both projects: no imports of requests, aiohttp, boto, google.cloud, smtplib, or websockets clients; httpx is imported only in brain_llm_client.py, api/local.py, amd_runtime.py, the two hosted TTS impls and three tier4 files.
- Alan_tech-only backend code (alan/tech/, security.py, queues.py, scripts/backup.py, api/alan_tech.py): no outbound HTTP; queues.py uses socket.gethostname only; sandbox.py is the only subprocess user (see NET-5).
- frontend/dist in both projects: index.html and the bundles load no external scripts, fonts or CDNs (only two reviewer-page hyperlinks); Alan_tech bundles CodeMirror and the MediaPipe face model and wasm under /models.

### NET-1: Whisper model missing from the local cache: server still says ready, the speech test becomes skippable, and the interview runs on empty transcripts

- Verdict: confirmed, narrowed. Severity: high (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/speech_to_text_service.py:104-117,140-143,145-170; Alan/backend/alan/main.py:134-149,170-171; Alan/backend/alan/api/alan_sessions.py:803-830; Alan/frontend/src/pages/interview/Screens.tsx:418-420,533-548,594; Alan/.venv/lib/python3.13/site-packages/huggingface_hub/_snapshot_download.py:275-306 and utils/_http.py:342-350. Same files, identical, in Alan_tech.

**Scenario.** The operator sets up the target machine, but the model never fully lands in ~/.cache/huggingface: the first start was stopped before the silent 145 MB background download finished, or the server later runs as a different OS user, or the project folder was copied (the cache is outside it). On interview day, offline, ./run.sh starts and prints ready with one WARNING line. The candidate's speech test says 'Alan could not make out any words. Check that the right microphone is selected' twice, then Continue unlocks with a warning. Every answer in the interview is transcribed as empty, Alan repeats 'I didn't catch that clearly', stages are skipped after three tries, and the session is scored on nothing. If the network is a LAN with no uplink rather than no network, the start-up hub attempt has no timeout and any speech_check or utterance arriving meanwhile waits on the model lock.

**Evidence.** Reproduced with an empty HF cache and HF_HUB_OFFLINE=1: _get_model() returned None in 0.09 s and status() reported provider 'whisper', modelLoaded False, modelError set. So effective_provider() and the realtime token keep saying whisper after the load failed. Code: _build_model tries local_files_only=True, then WhisperModel(model_name) against the hub (line 143); huggingface_hub 2.5.0 sends that request with timeout=None on a client built with timeout=None, and faster-whisper 1.2.1's download_model has no fallback of its own. The attempt runs on the alan-stt-warm-up thread holding _model_lock, and lifespan logs '[startup] Alan API ready' regardless. Screens.tsx:420 makes the speech test skippable after two failures, and the error text for provider 'whisper' is 'Check that the right microphone is selected'. The response's modelLoaded flag is not used by the candidate UI. how_to_run.md 9.1 says Continue stays disabled until the sentence is understood, which the code contradicts. Inferred: that Chrome's recogniser returns nothing offline (the project's own comments say so) and how long the hub attempt blocks on a black-holed network.

**Second reviewer.** The core claim is real in both projects (the relevant files are identical; Alan_tech main.py differs elsewhere but has the same preload and ready lines at 116-150). Two parts are overstated.

What I confirmed:
- Reproduced with an empty HF cache and HF_HUB_OFFLINE=1: _get_model() returned None, and status() gave provider 'whisper', modelLoaded False, modelError set. provider() still said 'whisper' and transcribe() returned None.
- effective_provider() only checks that faster-whisper is importable, so a failed model load never changes it.
- The load failure is one WARNING line, and lifespan logs '[startup] Alan API ready' regardless.
- In speech_check, an offline candidate gets problem 'nothing_recognized'. The 'local_recognition_failed' branch is only reached when the browser heard something, so the UI shows microphone advice.
- After two failures Continue unlocks with a generic warning. This contradicts how_to_run.md 9.1 ('Continue stays disabled until the sentence is understood').
- In the interview, a None server result falls back to the empty client transcript, which goes to the brain as silence.

What is overstated:
1. The operator can detect it beforehand. The Health page shows a red 'failed to load' tag with the error text. how_to_run.md 9.1 step 1 tells the operator to check the model shows 'loaded', and there is a troubleshooting row for it. scripts.check_speech also prints the failure. The gap is that nothing forces any of these, and the Health page shows a green 'on this server (Whisper)' tag next to the red one.
2. The 'no timeout' hub stall is minor. It is only reached when the model is already unusable, and it runs once on the background warm-up thread. In practice it is bounded by DNS or TCP connect failure, and immediate with no route. That part is inferred, as the reviewer said.

Why severity stays high: no non-default setting is needed, and the precondition is easy to hit. There is no explicit model-download step; the 145 MB download is silent and in the background on first server start. In AMD mode, require_amd_ready runs before the preload, so a failed preflight or a './run.sh --check-amd' run during the online setup window never downloads the model. The test suite does not download it either. The result is a candidate-visible failure with wrong advice and a whole interview with no transcript. The audio is still stored, so the answers are not lost outright. It sits at the lower edge of high because of the Health page.

**Fix (as corrected).** Minimal, in order of value:
1. Frontend only (Screens.tsx, both projects). When the result is not usable, result.provider === 'whisper' and result.serverTranscript == null (both fields are already in the response), show 'Speech recognition on the server is not working. Tell the organiser; this is not your microphone.' Do not count that attempt toward speechSkippable, so Continue stays locked.
2. Backend, a few lines in alan_sessions.py. Set problem='local_recognition_failed' whenever status provider is 'whisper' and server is None, including when nothing was heard, so the log and response name the real cause.
3. speech_to_text_service.py _get_model. Log the load failure at ERROR with an action line: model not in the local cache; offline interviews will have no transcript; run scripts.check_speech once with a network. Do not refuse to start, since the load is in the background.
4. Docs only, no new download code. Make 'cd backend && ../.venv/bin/python -m scripts.check_speech' the explicit model-download-and-verify step in how_to_run.md section 3; it already loads synchronously and prints a failure. Correct 9.1 (Continue unlocks after two failed attempts). Correct the row at line 573 (offline, the browser fallback gives no transcript).
5. Optional, low priority. Gate the second WhisperModel(model_name) hub attempt (line 143) behind an explicit allow-download setting once step 4 is the download path. Setting HF_HUB_OFFLINE=1 globally would break the documented first-start download, so do not do that unless step 4 is in place.

### NET-2: run.sh re-installs Python packages on every start; without uv the pip step needs PyPI and aborts the start when offline

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/run.sh:3,33 (also 30, 41); Alan_tech/run.sh:3,57 (also 54, 65); Alan/pyproject.toml build-system (setuptools>=68)

**Scenario.** The target machine was set up as how_to_run.md section 3 describes (python3 -m venv plus pip, no uv). On interview day with no internet the operator runs ./run.sh or ./run.sh --amd-dual-gpu. pip retries PyPI, fails on setuptools, the script exits, and uvicorn never starts. The only documented direct start command is in the Windows section. With uv present the same happens whenever uv decides a rebuild is needed.

**Evidence.** run.sh runs under set -euo pipefail and on every start executes 'uv pip install -q ... -e ".[dev,whisper]"' if uv is on PATH, else '.venv/bin/pip install -q -e ".[dev,whisper]"'. Reproduced the pip branch on a scratch copy of pyproject.toml with 'pip install --isolated --no-index --dry-run -e': it fails with 'Could not find a version that satisfies the requirement setuptools>=68' in the build-dependency subprocess, even though setuptools is installed. So an editable install needs a package index every time. This was a no-index simulation, not a real offline start. Inferred: the uv branch skips network only when the editable install is already present and pyproject.toml is unchanged. Alan's own .venv has no editable install of the package at all (no alan_local dist-info), so its first ./run.sh must build it.

**Second reviewer.** The code does what is claimed, and the uv branch is worse than the reviewer assumed.

1. Code. Alan/run.sh:3 sets `set -euo pipefail`. Line 33 (Alan_tech/run.sh:57) runs unconditionally on every start, before the AMD check (35-38) and before uvicorn (55): `uv pip install -q --python .venv/bin/python -e ".[dev,whisper]"` if uv is on PATH, else `.venv/bin/pip install -q -e ".[dev,whisper]"`. The install is in the body of the `if`, so a non-zero exit aborts the script. There is no skip flag, no env switch and no `|| true`. pyproject.toml:27-29 (identical in both projects) declares `requires = ["setuptools>=68"]` with the setuptools backend, so every editable install builds in an isolated environment that must resolve setuptools from an index.

2. pip branch, reproduced in scratch. A venv that could already see setuptools 72.1.0, with pip 25.2 and the same build-system table, failed `pip install --no-index -q -e .` with "Could not find a version that satisfies the requirement setuptools>=68 (from versions: none)" then "subprocess-exited-with-error". Having setuptools installed does not help. Inferred: that pip behaves the same with the network down as with --no-index (it revalidates the index page on every run and has no stale-cache fallback).

3. uv branch, tested in scratch with uv 0.9.16 (the version on this Mac), --offline and a private cache. The reviewer's inference that uv skips the build when the editable is already installed and pyproject.toml is unchanged is wrong. uv logs "Marking explicit source tree for reinstall" and rebuilds the editable on every invocation; an untouched second run printed "Building ... Uninstalled 1 package ... Installed 1 package". Each rebuild goes through "Resolving build requirements" for setuptools>=68. So having uv does not avoid the per-start index dependency. Inferred: that uv without --offline errors when PyPI is unreachable instead of falling back to its cache.

4. The install step is not needed to start. run.sh does `cd backend` before `uvicorn alan.main:app`, so `alan` is imported from the working directory. Alan/.venv has no alan_local dist-info at all and still runs the suite. A redundant step is therefore what blocks the start.

5. Reachability. `./run.sh` is the only documented Linux/macOS start (how_to_run.md:72, 237, 284), and section 3 (lines 57-61) sets up exactly the venv-plus-pip environment with no uv. Not in toDo.md or the "verified" section.

Narrowing that does not change the verdict: a native Windows host is unaffected, because how_to_run.md:100-104 starts uvicorn directly with no install step. docs/amd-dual-gpu.md:60-62 says the launcher targets Ubuntu/Linux and macOS, so the gap applies to those and to WSL.

Severity high is right. The documented start fails on every offline start, and a rehearsal with the internet on passes, so the operator cannot detect it beforehand. It is not a blocker because a one-line direct uvicorn start works and nothing is lost mid-interview.

**Fix (as corrected).** Guard the install line in both run.sh files (Alan line 33, Alan_tech line 57) so it runs only when the environment is actually missing packages or the operator asks for it:

if [ "${REINSTALL:-0}" = "1" ] || ! .venv/bin/python -c "import fastapi, uvicorn, sqlalchemy, pydantic, httpx, multipart, jwt, pypdf, faster_whisper" 2>/dev/null; then
  <existing uv / pip install line, unchanged>
fi

Do not include `import alan` in the probe: the server imports it from backend/ and Alan's own .venv has no editable install, so it would force an install forever.

Leave out the reviewer's "warn and continue on install failure". With the guard, the install only runs when a dependency is really missing, and then stopping with the error is correct.

Document in how_to_run.md section 3, next to REBUILD_UI=1: `REINSTALL=1 ./run.sh` after pulling new code (needs internet), and the direct Linux/macOS start as the offline fallback: `cd backend && ../.venv/bin/uvicorn alan.main:app --host 127.0.0.1 --port 8000` (8100 for Alan_tech).

### NET-3: The browser's online speech recogniser is always started alongside Whisper, so with internet present every answer's audio also goes to the browser vendor

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: M.
- Where: Alan/frontend/src/lib/answerCapture.ts:163-196 (identical file in Alan_tech); callers Alan/frontend/src/pages/interview/Room.tsx:191,305 and Screens.tsx:323; Alan_tech/frontend/src/pages/interview/Room.tsx:226,344

**Scenario.** Default settings, Whisper working, but the interview machine or the candidate's LAN computer happens to have internet. The candidate answers in Chrome. Whisper transcribes locally as intended, and at the same time the browser streams the same microphone audio to its vendor's speech service for the whole interview. Nothing on screen says so, and the Health page shows 'on this server (Whisper)'. When truly offline nothing leaves and the recogniser just errors.

**Evidence.** AnswerCapture.start() creates and starts SpeechRecognition/webkitSpeechRecognition whenever the browser has it. Nothing checks the provider the server returns in the realtime token; there is no setting to turn it off. It runs for the device-check speech test and for every answer. how_to_run.md 7.5 and .env.example give 'Chrome's built-in recognition sends the microphone audio to an online service' as the reason Whisper is the default, which implies the default avoids it. Inferred: that Chrome and Edge implement this API by streaming audio to Google and Microsoft services (browser behaviour, stated by the project's own docs).

**Second reviewer.** The code does what is claimed, in both projects (answerCapture.ts is byte-identical).

AnswerCapture.start() creates and starts SpeechRecognition/webkitSpeechRecognition whenever the browser exposes it, with continuous=true and an onend handler that restarts it (answerCapture.ts:163-204). The constructor options are only mimeType, lang and noSpeechTimeoutMs (line 110), so no caller can turn it off. No provider value, env setting or UI switch is consulted.

All capture sites use it:
- Alan: Room.tsx:191 (every answer), Room.tsx:305 (the keep-listening capture while Alan thinks), Screens.tsx:323 (device-check speech test).
- Alan_tech: Room.tsx:226 and 344, plus the same Screens.tsx.
- The served bundles contain the same code (Alan dist/assets/index-KhTtZNy0.js; Alan_tech dist/assets/InterviewFlow-Bej2LnWZ.js).

Three corrections to the reviewer's wording, none of which changes the gap:
- "For the whole interview" is slightly broad. The recogniser runs during every listening window and during the thinking-time continuation capture, not while Alan is speaking. That still covers all candidate speech.
- "Nothing checks the provider the server returns in the realtime token": the provider never reaches the browser. mint_token() returns "provider" (realtime_token_service.py:233), but PostAlanRealtimeTokenResponse has no such field and ResponseModel uses extra="ignore" (schemas/alan_sessions.py:267-275, schemas/_types.py:52), so it is stripped. Only `model` ("faster-whisper:<name>" or "browser-speech-recognition") gets through, and Room.tsx:464-469 reads only turnDetection and continuation.
- The device-check speech test runs before the Room fetches the token, so a gate delivered only in the token response would not cover Screens.tsx:323.

Reachability: default settings (ALAN_STT_PROVIDER=auto, Whisper installed), Chrome or Edge, and a candidate machine that has internet. That last condition is environmental, not a setting, and it is plausible: a LAN laptop on office Wi-Fi, or the development Mac. With no internet nothing leaves; the recogniser reports a 'network' error and is marked broken (lines 183-187). This is exactly the case the offline definition's "nothing may silently send data to it" clause covers.

Inferred, not confirmable from code: that Chrome and Edge implement this API by streaming microphone audio to a vendor service. The project's own docs assert it for Chrome (how_to_run.md:391-392, .env.example:45, answerCapture.ts:17).

Severity stays high. It is a privacy and disclosure failure, not a functional one: candidate answer audio goes to a third party while every operator-facing surface says recognition is local, and the operator has no way to detect it beforehand. It is not in toDo.md or the "verified" section of how_to_run.md.

The proposed fix is workable but incomplete as stated; see corrected_fix. Its one real cost is that the browser transcript is today the fallback when Whisper returns empty or raises (orchestrator_service.py:705-724, alan_sessions.py:816-819) and feeds the Room's "Live transcript" card. Gating removes both when online, which is already the truly-offline behaviour. End-of-turn detection already works on microphone level alone without the recogniser (recognizerActive, lines 126-129 and 289-290).

**Fix (as corrected).** Apply to both projects.

1. frontend/src/lib/answerCapture.ts: add an option such as `browserRecognizer?: boolean`, default false, and change line 165 to `if (SR && this.opts.browserRecognizer)`. Nothing else in the class needs to change: with `recognition` null, `recognizerActive` is false and the eager end runs on microphone level, as it already does offline.

2. Get the provider to the browser. Either add `provider: JStr = None` to PostAlanRealtimeTokenResponse (mint_token already returns it; the schema drops it), or have the Room derive it from the existing `model` field (`tok.model === 'browser-speech-recognition'`). Store it in a ref next to td/continuationEnabled at Room.tsx:464-469 and pass it to both AnswerCapture constructions (Alan Room.tsx:191 and 305; Alan_tech Room.tsx:226 and 344). If the token call fails, leave the recogniser off.

3. Device check (Screens.tsx:323) runs before the token is fetched, so it needs the provider separately. Two options:
   - Expose the STT provider on a response InterviewFlow already has before the device check and pass it down as a prop.
   - Run the speech test with the recogniser off and enable it for the retry only when the speech_check response reports provider !== 'whisper' (that field is already returned; see Screens.tsx:546).

4. Rebuild frontend/dist in both projects, since the backend serves the built output.

5. Adjust what depends on the browser text:
   - The Room's "Live transcript" card (Room.tsx:641-650) and the "you" history line (Room.tsx:294-295) will be empty during listening when Whisper is the provider. Hide or relabel the card, or fill it from the transcript the utterance response returns.
   - State in how_to_run.md 7.5 that the browser recogniser is started only in browser mode.
   - Accept that the Whisper-empty fallback to the client transcript (orchestrator_service.py:722-724) no longer has anything to fall back on when online. That matches offline behaviour today.

6. Re-check end-of-answer timing with the recogniser off. It becomes the pure microphone-level path, the same as the offline case.

### NET-5: Alan_tech AMD profile runs candidate code through Docker with no readiness check; a missing image or stopped daemon is charged to the candidate's code

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: Alan_tech. Size: M.
- Where: Alan_tech/backend/alan/tech/config.py:33-36,39-42; Alan_tech/backend/alan/tech/sandbox.py:245-251,292-299,308-316,329-331; Alan_tech/backend/alan/tech/workspace.py:140-154; Alan_tech/backend/alan/tech/scoring.py:362-385; Alan_tech/backend/alan/api/local.py (health has no sandbox entry)

**Scenario.** On the AMD machine the operator forgot one docker pull, or Docker is not running after a reboot. Offline, a candidate in a technical interview presses Run on correct code. Docker tries to pull from Docker Hub; the candidate sees 'Time limit exceeded (6s)' or a runtime error and Alan may coach them on a bug that does not exist. After the interview the hidden tests fail the same way and the coding section is scored 0. The operator learns of it from the report.

**Evidence.** With ALAN_LLM_RUNTIME=amd_dual_gpu the sandbox defaults to docker. _execute runs 'docker run --rm ... python:3.12-alpine' with no --pull never, under a 6 s (visible) or 12 s (hidden) timeout. available_languages() returns both languages whenever the sandbox is docker, without checking Docker. Only a missing docker binary maps to sandbox_error; any other Docker failure with stderr becomes 'runtime_error' with the last stderr line, and a slow failure becomes 'Time limit exceeded'. _run_hidden turns unrun cases into a 0.0 pass rate. Neither /api/local/health, run.sh nor --check-amd inspects Docker or the images. The docs list the two docker pull commands and an acceptance step, but nothing enforces them. Inferred: that docker run on a missing image attempts a registry pull and how long that takes offline.

**Second reviewer.** The code behaves as the reviewer describes, but the scenario is narrower and the severity is one step too high.

**What I confirmed in the code**
- **Sandbox choice:** `ALAN_LLM_RUNTIME=amd_dual_gpu` switches the runner to Docker (`ALAN_AMD_SANDBOX` defaults to `docker`); `ALAN_TECH_SANDBOX` is ignored in that mode.
- **Run command:** `docker run --rm ...` has no `--pull never` and runs under the 6 s visible / 12 s hidden timeout.
- **Error mapping:** only a missing `docker` binary becomes `sandbox_error`. Any other Docker failure with stderr and no harness output becomes `runtime_error` carrying only the last stderr line; a slow failure becomes "Time limit exceeded".
- **No readiness check:** `available_languages()` returns both languages for Docker without checking it. `/api/local/health`, `run.sh`, `amd_runtime.py` (`--check-amd`) and `main.py` contain no Docker or sandbox check.
- **Candidate impact:** the workspace shows the run as "runtime error" or "Time limit exceeded" with 0/N passed. Failed runs raise the stuck score, so hints come earlier, and after two failing runs Alan speaks the error text back to the candidate.
- **Scoring impact:** `_run_hidden` counts unrun cases as failed, returns 0.0, and the coding dimension is capped at 1.0 (`hidden_tests_none_pass`). This also happens for `sandbox_error`; nothing marks the section "not graded".

**Why it is narrower than claimed**
- **Not the default configuration.** `config.py`, `.env.example` and the project's `.env` leave the runtime at `default` with the local sandbox. Docker is used only with `ALAN_LLM_RUNTIME=amd_dual_gpu` or `ALAN_TECH_SANDBOX=docker`, and only for challenges with Technical interview enabled.
- **It needs an operator omission or a stopped daemon.** The two `docker pull` commands are a documented prerequisite, and the AMD doc has an acceptance step to run Python and JavaScript tests through Docker.
- **The operator can detect it beforehand, manually.** The Problem Bank page has a "Verify reference solution" button that runs the same `Sandbox.run` path and shows the error. So "cannot detect beforehand" is really "is not told automatically".

**What is inferred, not confirmed from code**
- That `docker run` on a missing image tries a registry pull and how long that takes offline.
- That with the daemon down the last stderr line is Docker's generic "see `docker run --help`" hint, which would hide the real cause.

**Severity**
Medium under the audit's rule that a non-default setting lowers severity. If the AMD profile is treated as the primary target, high is defensible: the outcome is a candidate-visible false failure plus a coding score silently capped at 1.

**The proposed fix** would work but is larger than needed; a smaller version is in `corrected_fix`.

**Fix (as corrected).** A minimal fix in four small parts, none of which blocks start-up (non-technical interviews do not need Docker):

1. **Fail fast and label it correctly** (`sandbox.py`, Docker branch of `_execute`):
   - Add `"--pull", "never"` to the `docker run` arguments so a missing image fails at once offline.
   - When no harness JSON lines came back and the exit code is 125, return `sandbox_error` with the first stderr line, not the last, and log the full stderr. Exit 125 is the Docker CLI/daemon's own failure code; requiring zero harness lines keeps candidate crashes classified as before.

2. **Do not charge it to the candidate**:
   - `scoring.py` `_run_hidden`: if any run has `error_kind == "sandbox_error"`, return `(None, False)`. A `None` hidden rate already skips the caps (`scoring.py:85`) and the report lines (`479`, `592`). Add a concern such as "hidden tests not graded: code runner unavailable" so the report flags it.
   - `heuristic_ratings` (`scoring.py:166`) treats `None` as 0; skip the coding heuristic when the rate is `None`.
   - `brain.py:1104-1141`: leave `sandbox_error` runs out of the failing-run streak and `lastRun`, so Alan neither points at a phantom error nor brings hints forward.
   - `TechWorkspace.tsx:250-257`: for `sandbox_error` show "The code runner is unavailable. This is not a problem with your code; please tell the organiser."

3. **Tell the operator beforehand**: add a small cached probe (about 60 s) that runs `docker run --rm --pull never --network none <image> <binary> --version` for both configured images when the sandbox is Docker.
   - Show it as a `sandbox` entry in `/api/local/health` and on the Health page.
   - Include it in the `--check-amd` JSON (`amd_runtime.main`).
   - Log a warning at start-up.

4. **Docs**: add a coding-round check to `how_to_run.md` section 5.6 (Health page sandbox row, or Problem Bank > Verify reference solution).

### NET-4: docs/amd-dual-gpu.md tells the AMD operator to set ALAN_STT_PROVIDER=client, which is browser recognition and needs the internet

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/docs/amd-dual-gpu.md:148-150; Alan_tech/docs/amd-dual-gpu.md:158-160; contradicts Alan/.env.amd.example:26 and how_to_run.md 7.5

**Scenario.** The person or agent setting up the AMD machine follows the acceptance checklist in docs/amd-dual-gpu.md and sets ALAN_STT_PROVIDER=client. Offline, the browser recogniser returns nothing, the speech test fails twice and becomes skippable, and the interview has no transcripts. With internet, all answer audio goes to the browser vendor by design. The Health page does show a gold 'browser, needs internet in Chrome' tag, so it is detectable if the operator looks.

**Evidence.** The 'Acceptance checks on the actual AMD host' section in both projects reads: "Configure `ALAN_STT_PROVIDER=client` and `ALAN_TTS_PROVIDER=browser` for the cross-platform browser voice path." how_to_run.md section 5 points to this file as the full background for AMD mode. .env.amd.example and how_to_run.md say auto (local Whisper). With client, effective_provider() returns 'client' (speech_to_text_service.py:114-117) and the server never transcribes.

**Second reviewer.** The doc text is exactly as claimed and it contradicts the rest of the project.

What I confirmed by reading:
- Alan/docs/amd-dual-gpu.md:149-150 and Alan_tech/docs/amd-dual-gpu.md:159-160, under "Acceptance checks on the actual AMD host", both say: "Configure `ALAN_STT_PROVIDER=client` and `ALAN_TTS_PROVIDER=browser` for the cross-platform browser voice path." (Reviewer's line ranges are off by one; content is right.)
- Alan/.env.amd.example:26 and Alan_tech/.env.amd.example:25 set ALAN_STT_PROVIDER=auto, and the same doc's own step 6 (line 51) tells the operator to add those settings, so the doc contradicts itself as well as how_to_run.md 7.5 (line 384) and line 44-46.
- backend/alan/services/alan/speech_to_text_service.py:114-117: anything other than whisper/auto resolves to "client"; line 229 returns None from transcription when not enabled, so the server never transcribes.
- how_to_run.md:136 points to this doc as "Full background" for AMD mode, and how_to_run.md 5.4 notes the last duplicate name in .env wins, so an appended `client` line overrides the `auto` from .env.amd.example.
- frontend/src/pages/interview/Screens.tsx:420 and 594: after two failed speech tests Continue is enabled with only a warning, so a candidate can enter an interview with no working recognition.

Mitigations that exist (none remove the wrong instruction): HealthPage.tsx:165 shows a gold "browser — needs internet in Chrome" tag plus the configured value; how_to_run.md 9.1 (lines 529-530) tells the operator to check for "on this server (Whisper)"; the troubleshooting row at how_to_run.md:572 names `ALAN_STT_PROVIDER=client` as a cause and `auto` as the fix; how_to_run.md 5.6 has its own acceptance list that does not mention `client`. Not listed in either toDo.md.

Reachability: requires the operator or setup agent to act on the background doc's acceptance bullet rather than only how_to_run.md section 5. That is plausible because the bullet is titled for the exact target machine and is phrased as an instruction.

Severity: medium is right. The result if followed is severe (offline interview with no transcripts), but it is a non-default setting and is detectable before a candidate sits down in three places, so it does not meet the 'cannot detect beforehand' bar for high.

Inferred, not confirmable from code: that Chrome/Edge browser recognition returns nothing offline and sends audio to the vendor when online. The project's own UI strings and how_to_run.md:392 assert the same.

**Fix (as corrected).** Edit one sentence in each of the two files (Alan/docs/amd-dual-gpu.md:149-150 and Alan_tech/docs/amd-dual-gpu.md:159-160). Replace "Configure `ALAN_STT_PROVIDER=client` and `ALAN_TTS_PROVIDER=browser` for the cross-platform browser voice path." with: "Leave `ALAN_STT_PROVIDER=auto` (local Whisper on the CPU) and `ALAN_TTS_PROVIDER=browser`, as in `.env.amd.example`; do not set `client`, which is the browser's online recognition and needs the internet. Confirm the Health page Speech card shows 'on this server (Whisper)' with the model loaded." Keep the following sentence about no ROCm-accelerated Whisper/TTS. No code change is needed. Optional and smaller still: add the same Health-page line as a step in how_to_run.md 5.6, since that is the list operators actually act on.

### NET-6: A local model named like a hosted one is routed to api.openai.com or api.anthropic.com; there is no local-only guard

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain/brain_fallback_policy.py:25-35; Alan/backend/alan/services/alan/brain/brain_llm_client.py:419-421,571,654-657,928-957; Alan/backend/alan/api/local.py:605-608. Identical in Alan_tech.

**Scenario.** The operator serves gpt-oss-20b (the model how_to_run.md 7.2 recommends for speed) from llama-server and sets ALAN_LLM_MODEL=gpt-oss-20b. The Health page is green. Every plan, evaluation and scoring call fails with 401 and no interview can be planned. If an OpenAI key is in .env and the internet is up, the résumé and transcript prompts are sent to api.openai.com instead.

**Evidence.** infer_provider returns 'anthropic' for an id starting with 'claude' or containing 'anthropic', and 'openai' for one matching ^(gpt-|o1|o3|o4|chatgpt-) with no colon. _call_once then posts to the hosted URL: with no key it fails with HTTP 401 'OPENAI_ALAN_API_KEY not set' before any network call; with a key the full prompt is sent. warm_up silently skips non-local providers. The health probe only compares the name with the local server's model list, so it shows the model as available. Non-default: needs ALAN_LLM_MODEL or ALAN_LLM_FAST_MODEL (or a prompt row's model) set to such a name. Ollama tags (with a colon) and AMD mode (dgpu:<lane>) are safe.

**Proposed fix.** Treat every model as local unless an explicit allow-hosted setting is on. At start-up and on the Health page, show the provider each configured model resolves to and fail loudly when it is not local.

### NET-7: The HTTP clients for the local LLM honour system and environment proxies, so localhost traffic can be sent to a proxy

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:341; Alan/backend/alan/api/local.py:587,598; Alan/backend/alan/amd_runtime.py:59; Alan/.venv/lib/python3.13/site-packages/httpx/_utils.py:28-66 and _client.py:685-686. Identical in Alan_tech.

**Scenario.** The interview machine has HTTP_PROXY set without localhost in NO_PROXY, or an OS-level proxy from a corporate image or VPN client. Every LLM call to http://localhost:11434 or the AMD gateway is sent to the proxy. Offline the proxy is unreachable, so the Health page shows the LLM as unreachable (and AMD start-up preflight fails) while curl to the same URL works. Online, prompts containing résumé and transcript text are handed to the proxy host.

**Evidence.** All three clients are created with httpx defaults (trust_env=True). httpx 0.28.1 builds its proxy map from urllib.request.getproxies() and bypasses localhost only when the 'no' list names it. Nothing in either project sets trust_env=False or NO_PROXY. Inferred: that getproxies() returns OS-level proxy settings on macOS and Windows without their bypass lists. No proxy variables are set on the development Mac, so this does not occur there.

**Proposed fix.** Pass trust_env=False to the three httpx clients that talk to the local LLM server or gateway.

## Browser and network needs of the UI

Area WEB (what the frontend needs from the browser and the network), both projects. Paths below are relative to "". Nothing was changed; no browser was run, so every statement about how Chrome/Edge behave is marked inferred.

On the default path (candidate uses Chrome/Edge on the server machine at http://127.0.0.1:PORT, Windows or macOS with an installed English voice) the bundle is self-contained: no CDN, font, wasm or worker is fetched from outside, and Alan_tech's MediaPipe model and wasm are served locally. The gaps are elsewhere:
1. The LAN path does not work at all: plain HTTP only, no secure-context check, and the candidate dead-ends at the device check after waiting for the plan (WEB-01). In Alan_tech the auth setting that run.sh demands for a LAN bind also removes every way for a candidate to start (WEB-06).
2. "Local" recognition is not fully local: the browser's online recogniser is still started on every answer even when Whisper is the transcriber, so candidate audio leaves the machine whenever internet is present (WEB-02).
3. A time bomb that will hit on day 2 of real use: the admin token stored on first visit expires after 24 h and is never dropped, so the admin console returns 401 although auth is disabled (WEB-03, reproduced on the server side).
4. A reload or tab close during the interview permanently abandons the session; there is also no way to re-acquire a lost microphone without doing exactly that (WEB-04).
5. Alan can be silent with no warning that blocks: the speaker test is optional and a missing or network-only voice does not stop the candidate (WEB-05, mainly Linux).
The operator has no way to test a candidate browser without starting a real session (WEB-07), which is why 1 and 5 would first be seen with a candidate present.

Not verified: .env values were not read (names only), so the effective ALAN_STT_PROVIDER / ALAN_TTS_PROVIDER in each project's own .env are unknown; both files set those names. Confirm on the Health page that speech recognition says "on this server (Whisper)".

### Checked and found sound

- Alan/frontend/dist (index.html + 2 assets) and Alan/frontend/src: no external script, stylesheet, font, CDN, wasm, Worker, importScripts or serviceWorker reference; the only external URLs are two click-through links in the reviewer pages (admin/AlanReviewer/SessionList.tsx:188 to matching.turing.com, SessionDetail.tsx:880 to app.dyte.io) plus library doc strings
- Alan_tech/frontend/src/lib/faceTracker.ts:28-29: MediaPipe loads its model and wasm from /models on the same server; the files exist in frontend/public/models and frontend/dist/models and the wasm sizes equal node_modules/@mediapipe/tasks-vision/wasm; the only 'googleapis' string in dist/assets/vision_bundle-*.js is a protobuf type name, not a fetch
- Alan_tech/frontend/src/pages/interview/TechWorkspace.tsx:14-16, 230-238: the code editor (CodeMirror + Python/JS language packs) is bundled, no worker or CDN, autocompletion off
- Both projects: frontend/dist is newer than every file under frontend/src (built 28 Nov 00:40), so the served UI matches the source audited
- frontend/src (both): crypto.randomUUID is not used anywhere; the two crypto.subtle uses have try/catch fallbacks (lib/media.ts:72-82, 98-112)
- frontend/src/lib/answerCapture.ts:68-70, 126-129, 183-197, 288-290: when the browser recogniser reports a fatal error (offline) it is not restarted and end-of-turn falls back to the microphone level alone, so there is no restart loop and no wait for the 8 s hard end on normal-length answers
- frontend/src/lib/answerCapture.ts:235-236, 275-278: end-of-turn detection keeps sampling the microphone from a timer when the tab is hidden and animation frames stop
- frontend/src/lib/tts.ts:68-72, 110, 215-219: voices are requested at module load and the voice is chosen at speak time, so the voiceschanged race at page load does not affect the first question; an installed (localService) English voice is always preferred over a network one
- frontend/src/pages/interview/Screens.tsx:476 and InterviewFlow.tsx:297-300, 321-336: every first utterance follows a click in the same document (Play test, Start interview, or Continue on resume), so the speech-synthesis user-gesture rule is met on all entry paths (the rule itself is browser behaviour, not run here)
- frontend/src/pages/interview/Room.tsx:165-181, 339-350, 445-454: a failed answer upload keeps the recorded answer in memory behind a Retry button, and a 503 is retried automatically twice (5 s, 30 s)
- backend/alan/services/alan/local_turn_timing_service.py:83-101 and services/admin/alan_monitoring_service/__init__.py:1064-1074: the silence and latency figures are differences between two browser-clock values, so clock skew between two machines does not distort them; backend/alan/api/auth.py:63-74 issues and verifies JWT expiry on the server clock only
- backend/alan/main.py:178-184 (CORS allow_origin_regex for localhost/127.0.0.1): irrelevant to same-origin use from any address; it does not block the SPA's own requests
- backend/alan/services/alan/speech_to_text_service.py:69: audio is decoded by content (PyAV), so webm/ogg/mp4 recordings are all accepted; there is no hard browser block, and Screens.tsx:81-88 tells a browser without SpeechRecognition that server transcription still works
- frontend/src/api/client.ts:20-23, 39-60: auth is a bearer token in localStorage per role, no cookies, so there is no Secure/SameSite cookie problem over plain http
- Alan_tech/run.sh:34-51, backend/alan/security.py:46-60, backend/alan/main.py:86-96, 136: a non-loopback bind is refused unless auth is on and ALAN_ALLOW_REMOTE=true (Alan has no such check, see WEB-01)

### WEB-01: LAN candidates cannot run an interview: HTTP only, no secure-context check, dead end at the device check

- Verdict: confirmed, narrowed. Severity: high (reported as blocker). Projects: both. Size: M.
- Where: Alan/run.sh:55; Alan/frontend/src/pages/interview/Screens.tsx:339-357, 429-438, 594; Alan/frontend/src/pages/interview/InterviewFlow.tsx:198-267

**Scenario.** Default settings. A candidate on another computer opens http://<lan-ip>:8000. With ./run.sh the connection is refused (Alan). If the operator starts uvicorn by hand on 0.0.0.0 (Alan) or sets HOST + auth + ALAN_ALLOW_REMOTE (Alan_tech), the candidate ticks consent, waits one to several minutes for 'Alan is preparing your interview', gives recording consent, and then sees 'Camera / microphone unavailable: Cannot read properties of undefined (reading 'getUserMedia')' with a Retry button that cannot work and a disabled Continue. No interview is possible from any LAN address. Use on the server machine itself (127.0.0.1 / localhost) is not affected.

**Evidence.** Alan/run.sh:55 hard-codes `--host 127.0.0.1` (no HOST variable); Alan_tech/run.sh:34-51,79 accepts HOST but only with auth on and ALAN_ALLOW_REMOTE=true. Neither run.sh nor main.py passes TLS options to uvicorn; grep for ssl/cert/https recipes in how_to_run.md, README.md, docs/ and .env.example finds only one sentence (Alan/docs/amd-dual-gpu.md:109-111, Alan_tech/docs/amd-dual-gpu.md:119-121: a remote browser 'needs a suitable secure origin'). `isSecureContext` appears nowhere in frontend/src or frontend/dist of either project. Screens.tsx:342 calls `navigator.mediaDevices.getUserMedia` directly; the TypeError is caught at 349-351 and shown as the alert at 429-438; Continue is disabled without a stream (594). The session is created and the plan awaited before that screen (InterviewFlow.tsx:198-230, 247-255); lib/media.ts:72-82, 98-112 fall back when crypto.subtle is missing, so nothing stops the candidate earlier. Alan has no bind-safety check (main.py:152-173), so hand-running uvicorn with --host 0.0.0.0 serves the admin API to the LAN with auth disabled. Inferred (browser behaviour, not run): Chrome/Edge leave navigator.mediaDevices undefined on http://<lan-ip>.

**Second reviewer.** The code facts are all correct, but the severity and the "no interview is possible from any LAN address" wording are overstated.

**What I confirmed in the code**
- Neither project serves HTTPS: both run.sh files start uvicorn with no TLS options, and main.py has none.
- Nothing in frontend/src or frontend/dist of either project checks `isSecureContext`.
- The device check calls `navigator.mediaDevices.getUserMedia` unguarded; the TypeError is caught and its raw message becomes the alert text. Retry calls the same function, and Continue is disabled without a stream.
- The session is created and the plan awaited (step `preparing`, then `consent`) before the device screen, so the candidate hits the wall only after the planning wait (70-100 s recorded per toDo.md).
- The earlier `crypto.subtle` calls have try/catch fallbacks, so nothing stops the flow sooner.
- This is not in toDo.md or the "verified" part of how_to_run.md.

**Why it is narrower than claimed**
1. **Not reachable with defaults.** Both run.sh files bind 127.0.0.1. Alan hard-codes it; Alan_tech needs HOST plus `ALAN_AUTH_DISABLED=false` plus `ALAN_ALLOW_REMOTE=true` (both default the other way). With defaults a LAN candidate gets an immediate connection refused, which the operator sees on the first try. The device-check dead end needs a deliberately non-default setup, or bypassing run.sh in Alan.
2. **The documented topology works.** how_to_run.md only ever tells the operator to open http://127.0.0.1:PORT on the server machine. The blocker definition ("an offline interview cannot run") is therefore not met.
3. **The projects already acknowledge it.** docs/amd-dual-gpu.md says a candidate browser against a remote Alan host "needs a suitable secure origin" and recommends localhost. It is a known deployment concern with no recipe, not a silent trap.
4. **Zero-code workarounds exist.** An SSH local forward to http://localhost:PORT works with the default loopback bind in both projects. Chrome/Edge's "Insecure origins treated as secure" flag also works offline. Neither is documented.
5. **The operator can detect it beforehand.** One walk-through from the second computer shows it before any candidate sits down, though the message is cryptic and nothing says how to fix it.

**What stays real**
- The audit brief names LAN use as a supported topology, and it cannot work without undocumented manual steps.
- When it fails, it fails late with an unintelligible message and a Retry that cannot succeed.
- Alan has no bind guard: main.py has no `check_bind_safety`, and auth is disabled by default in config.py. Hand-running uvicorn on 0.0.0.0, the only way to serve the LAN in Alan, exposes the unauthenticated admin API.

The browser behaviour (Chrome/Edge leave `navigator.mediaDevices` undefined on http://<lan-ip>) is inferred, not run, though it is long-standing documented behaviour.

**Fix (as corrected).** Smallest safe set, in order of value:

1. **Frontend pre-check (both projects, identical files).** On the intro screen, before `createSession` (InterviewFlow.tsx:198), test `!window.isSecureContext || !navigator.mediaDevices?.getUserMedia`. If true, show a plain message and disable Continue, so no session is created and no plan is generated. Suggested text: "This address cannot use the microphone. Open the interview at http://localhost:PORT on the interview computer, or ask the operator for the secure address." Apply the same guard in `requestMedia` (Screens.tsx:339-352) so the alert never shows the raw TypeError. Rebuild frontend/dist.

2. **how_to_run.md, new "Candidate on another computer" section (both projects).**
   - **(a) SSH forward, recommended.** `ssh -N -L PORT:127.0.0.1:PORT user@server`, then open http://localhost:PORT. The server stays on loopback, so no bind change and no TLS. Caveat to state: with `ALAN_AUTH_DISABLED=true` the tunnelled browser has admin rights, so turn auth on for real candidates. It also needs an SSH server on the interview host.
   - **(b) Browser flag.** In Chrome/Edge set chrome://flags/#unsafely-treat-insecure-origin-as-secure to http://<lan-ip>:PORT on the candidate computer. This needs a LAN bind, which only Alan_tech supports safely (HOST + auth + `ALAN_ALLOW_REMOTE`).
   - **(c) TLS, optional.** Pass uvicorn `--ssl-keyfile`/`--ssl-certfile` with a locally generated certificate. The candidate must click through the browser warning once. That getUserMedia then works after the click-through is inferred.

3. **Alan only.** Port Alan_tech's HOST variable and bind guard (run.sh:34-51, security.py `check_bind_host`, main.py `check_bind_safety`), so a LAN bind is possible through run.sh and refused while auth is disabled.

A built-in self-signed HTTPS mode in run.sh, as the reviewer proposed, would work but is the largest change. Items 1 and 2 alone remove the dead end and give the operator a working recipe.

### WEB-02: The browser's online recogniser is started for every answer even when Whisper transcribes, so candidate audio leaves the machine whenever internet is present

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/frontend/src/lib/answerCapture.ts:163-204; Alan/frontend/src/pages/interview/Room.tsx:191-213, 305-328, 463-469; Alan/frontend/src/pages/interview/Screens.tsx:323-336

**Scenario.** Default ALAN_STT_PROVIDER=auto with faster-whisper installed, Health page says 'on this server (Whisper)'. The machine happens to have internet during an interview. For the whole interview, including the thinking pauses, Chrome streams the candidate's voice to a third-party speech service; nobody is told. Offline, the same code depends on Chrome reporting a 'network' error quickly: on a network that is up but has no route out, an answer with under 2 s of voiced audio ('Yes, I have') can wait for the 8 s hard end instead of 2.4 s (inferred).

**Evidence.** answerCapture.ts:164-204 creates and starts SpeechRecognition whenever the browser has it; the class has no option to switch it off. It is constructed for the answer (Room.tsx:191), for the 'keep listening while Alan thinks' capture (Room.tsx:305; Alan_tech Room.tsx:226, 344) and for the device-check speech test (Screens.tsx:323). The server tells the client which provider is active (services/alan/realtime_token_service.py:178, 233 `provider`), but Room.tsx:463-469 reads only turnDetection and continuation. With Whisper on, the browser text is only a fallback (services/alan/orchestrator_service.py:704-725). how_to_run.md:391-392 gives the opposite impression ('Why local recognition is the default: Chrome's built-in recognition sends the microphone audio to an online service'). Inferred (the project's own docs and answerCapture.ts:17-18 say it; not run here): Chrome and Edge implement SpeechRecognition by streaming the microphone to Google / Microsoft.

**Second reviewer.** The code does what is claimed, in both projects, under default settings, and nothing else handles it.

(1) Code: AnswerCapture.start() constructs and starts SpeechRecognition/webkitSpeechRecognition whenever the browser exposes it (answerCapture.ts:164-204). The constructor options are only mimeType, lang and noSpeechTimeoutMs (line 110), so there is no way to switch it off. It is created for every answer (Alan Room.tsx:191), for the "keep listening while Alan thinks" capture (Room.tsx:305) and for the device-check speech test (Screens.tsx:323). Alan_tech has the same three sites (Room.tsx:226, 344; Screens.tsx:323) and an identical answerCapture.ts. The built bundle frontend/dist/assets/index-KhTtZNy0.js contains webkitSpeechRecognition, so the served app does this.

(2) Reachability: default ALAN_STT_PROVIDER=auto (config.py:178) with faster-whisper installed gives provider "whisper". The server returns `provider` in realtime_token (realtime_token_service.py:233), but Room.tsx:463-469 reads only turnDetection and continuation. Every Chrome/Edge candidate therefore runs the browser recogniser for the whole interview. With Whisper on, its text is only a fallback (orchestrator_service.py:704-725).

(3) Mitigation: none. Not in toDo.md. The docs and Health page state the opposite: how_to_run.md:39 ("In every mode the browser talks only to Alan"), 44-46, 391-392, and HealthPage.tsx:163 ("on this server (Whisper)"). The consent screens (Screens.tsx:76-90, 183) mention recording only.

(4) Severity: high stands for the privacy half. It breaks one of the three defining conditions of offline mode ("nothing may silently send data to it") whenever the machine still has the internet it was set up with, and the operator cannot detect it. The stall half is milder than a "high" on its own: the default turn profile is "patient" (config.py:194; constants.py:52-57), so eager end is 2.4 s and hard end 8 s. A short answer (under 2 s voiced, answerCapture.ts:70, 126-129, 289-290) can wait up to 5.6 s extra, only if Chrome is slow to report a 'network' error. That is under 10 s and the "Done answering" button (Room.tsx:614) bypasses it. recognizerBroken is per capture instance, so the wait can recur each turn.

Inferred, not confirmed from code: that Chrome/Edge implement SpeechRecognition by streaming audio to Google/Microsoft (the project's own comments at answerCapture.ts:17-18 and how_to_run.md:391 say so), and how quickly Chrome reports 'network' on a LAN with no route out.

(5) The proposed fix works but needs two corrections; see corrected_fix.

**Fix (as corrected).** Add `browserRecognizer?: boolean` (default true) to AnswerCapture's opts and skip the block at answerCapture.ts:163-204 when it is false. recognizerActive is then false, so every answer ends at the 2.4 s eager end on microphone level alone, which also removes the offline short-answer wait.

In Room.tsx (both projects), keep `tok.provider` from realtime_token in a ref and pass `browserRecognizer: provider !== 'whisper'` at both capture sites.

Two corrections to the reviewer's version:
- The server's value for the non-Whisper case is "browser", not "client" (speech_to_text_service.py:122-124), so key on `=== 'whisper'`.
- provider is "whisper" whenever faster-whisper is importable, even if the model failed to load (effective_provider, lines 105-117; load failure at 163 only sets _load_error). Gating on provider alone would remove the only transcript source in that state. Add `modelLoaded` (already in stt.status(), line 212) to the realtime_token response and disable the recogniser only when provider is 'whisper' AND modelLoaded is true. Otherwise keep it and warn.

For the device-check speech test (Screens.tsx:323) the provider is not known before the first capture. Pass it into DeviceCheckScreen from a response already in hand (the session payload's `stt` field, types.ts:222), or run the test without the recogniser by default.

With the recogniser off the Room's live caption area (Room.tsx:643-647) stays on "Start speaking when you are ready…", so replace it with a level/"listening" indicator in the same change (the reviewer's WEB-08).

Smallest interim step if no code change is wanted yet: correct how_to_run.md:39 and 391-392 to say the browser recogniser still runs, and that the machine must be disconnected from the internet during interviews.

### WEB-03: After 24 hours the admin console returns 401 on every page although auth is disabled; the stored token is never dropped

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/frontend/src/App.tsx:27-36; Alan/backend/alan/api/auth.py:47-52, 77-84; Alan_tech/frontend/src/layout/AppLayout.tsx:63-90

**Scenario.** Default settings. The operator sets up and tests on day 1; everything works. On interview day, more than 24 h after the first visit in that browser profile (or after changing JWT_SECRET, as .env.example suggests), /admin/assignments shows 'Unauthorized' and an empty table, /start has an empty candidate list, Sessions fails to load. 'Start interview as candidate' cannot be reached, so no interview can be started from that browser until site data is cleared. Nothing in the docs mentions it and the Health page shows no problem.

**Evidence.** App.tsx:27-36 mints an admin token on first visit and returns early for ever after (`if (getAuth('admin')) return`; Alan_tech App.tsx:32). client.ts:135-136 (Alan_tech 150-151) sends the stored token on every call. auth.py:77-84 uses the no-login default only when NO token is sent; a token that is present is always verified (47-52), and tokens carry exp = now + JWT_TOKEN_LIFE_HOURS (auth.py:66-73, config.py:241, default 24). Alan has no 401 handling in the client. Alan_tech's handler returns without doing anything when auth is disabled (AppLayout.tsx:77 `if (disabled === true) return`). Reproduced against Alan's auth.py with ALAN_AUTH_DISABLED=true: no token -> admin user; fresh token -> ok; expired token -> UnauthorizedError 401; token signed with another JWT_SECRET -> 401. /api/local/health has no auth dependency (api/local.py health route), so the Health page stays green.

**Second reviewer.** The code does exactly what is claimed, in both projects, under default settings.

1. Token is minted once and never refreshed. Alan/frontend/src/App.tsx:27-36 (Alan_tech App.tsx:30-39) runs loginAs(..., 'admin') only when localStorage has no 'alan.auth.admin' entry; it returns early otherwise. The only other callers of setAuth/loginAs are startCandidate.ts:14 (candidate role only) and, in Alan_tech, LoginPage and the AppLayout 401 handler. Nothing checks the stored token's age.
2. The stored token is sent on every admin call: client.ts:135-136 (Alan_tech 150-151).
3. Server: auth.py:77-84 applies the auth-disabled default user only when NO token is present; any presented token goes to decode_token (47-52), where jwt.decode enforces exp and every PyJWTError becomes UnauthorizedError 401. generate_token (63-74) sets exp = now + JWT_TOKEN_LIFE_HOURS*3600; config.py:241 default 24; neither .env.example nor the project's .env sets JWT_TOKEN_LIFE_HOURS. No middleware or other code path strips a bad token (grep for auth_disabled / decode_token across backend/alan shows only these sites).
4. No recovery on the client. Alan has no 401 handling at all for the admin role. Alan_tech fires 'alan-auth-required' (client.ts:185) but AppLayout.tsx:76-77 does `if (disabled === true) return` before the setAuth(null,'admin') on line 79, so with the default ALAN_AUTH_DISABLED=true the dead token is kept.
5. Reachability: the 24 h clock starts at the first visit of that browser profile to that origin and is never reset, so any operator who sets up/tests on one day and returns more than 24 h later (or leaves the tab open overnight; reload does not help) hits it. That is the normal offline workflow (prepare, then interview another day). It also hits a candidate's LAN computer if that browser opened the console/start page on an earlier day.
6. Effect: /api/local/candidates, /challenges, /assignments, /jobs and the admin review routes all depend on get_current_user/require_admin, so they return 401. StartInterviewPage.tsx:17-22 gets no candidates, the Select is empty, and both Start and the manual 'Open' button need a userId (lines 25, 97) - a dead end, with no error text shown on that page. AssignmentsPage/CandidatesPage show only a red 'Unauthorized'. /api/local/health has no auth dependency (local.py:702) so the Health page gives no hint.
7. Not documented: how_to_run.md and toDo.md in both projects contain nothing about tokens, 401, expiry or clearing site data.

I reproduced the server half against Alan's auth.py with ALAN_AUTH_DISABLED=true: no token -> admin user; fresh token -> ok; expired token -> UnauthorizedError 401; token signed with another secret -> 401.

Minor corrections to the report: (a) the JWT_SECRET-change trigger is rarer than implied, since .env.example already ships a JWT_SECRET line and the project's .env already has one, so it only bites if the operator edits it after first use; the 24 h expiry is the main trigger. (b) Workarounds exist but are undiscoverable: clearing site data, a private window, switching between 127.0.0.1 and localhost (different origin), and in Alan_tech manually opening /login. (c) The candidate role is not affected in normal use because startCandidate.ts re-mints the candidate token on every Start. Severity high stands: it is a certain, time-triggered failure of the operator console on interview day with no documented way out, but not a blocker because the data and server are intact and a private window fixes it.

**Fix (as corrected).** Smallest safe fix is two small changes, same in both projects.

1. Server (one line, covers the 24 h case for both admin and candidate tokens): in backend/alan/api/auth.py decode_token, when get_properties().auth_disabled is true call jwt.decode(token, props.jwt_secret, algorithms=["HS256"], options={"verify_exp": False}). The signature is still checked and the token's own uid/admin are still used, so the 'local login can switch users' behaviour is kept. Do NOT implement the reviewer's alternative of treating a failed token as token-less: that would silently turn an expired or foreign candidate token into LOCAL_DEFAULT_USER (userId 1, admin) and attach a candidate's requests to the wrong user.

2. Client (covers a changed JWT_SECRET and any other bad token): on a 401 for the admin role while a token is stored, call setAuth(null, 'admin'), re-run the bootstrap loginAs once, and refetch/reload. In Alan_tech this is a change to AppLayout.tsx:77: when disabled === true, drop the token and re-bootstrap instead of returning. In Alan add the same 401 hook to client.ts request() (one retry only, guarded so a failing login cannot loop).

Add one backend test: with ALAN_AUTH_DISABLED=true an expired but correctly signed token still lists /api/local/candidates; with auth enabled it still gets 401. Optionally add a line to how_to_run.md troubleshooting: 'Unauthorized on every admin page -> clear site data for this address or open a private window'.

### WEB-04: A reload or tab close during the interview permanently abandons the session; a lost microphone can only be re-acquired by doing that

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/InterviewFlow.tsx:166-182; Alan/backend/alan/services/alan/orchestrator_service.py:1377-1402; Alan/backend/alan/services/alan/session_service.py:282-283

**Scenario.** Default settings. Alan shows 'Alan is thinking...' for 30-40 s on a slow turn (the recorded Mac baseline); the candidate presses F5 and confirms Chrome's 'Reload site?' dialog. The session becomes 'abandoned'. After the reload the candidate is taken through consent, a new plan wait of minutes, the device check, and question 1 again; all earlier answers sit in an abandoned session that is never scored. Second case: a Bluetooth or USB headset disconnects mid-interview; the room shows 'Your microphone stopped', the level meter stays flat, and the only way to get the microphone back is a reload, which abandons the interview.

**Evidence.** While step is 'room', InterviewFlow.tsx:173-177 sends `api.leave(sessionId, true)` (keepalive) on every pagehide. orchestrator_service.py:1397-1402 turns an in_progress session into `abandoned` (Alan_tech: same method at 1411). `abandoned` is terminal, so the next POST /api/alan/sessions creates a brand-new session (session_service.py:282-283) with a new plan. The resume path the code documents (InterviewFlow.tsx:13-15; session_service.py:601-609 'IN_PROGRESS after a mid-interview reload') is therefore unreachable after a reload; it only works when pagehide never fired (crash, power loss). The only guard is the browser's generic beforeunload prompt (InterviewFlow.tsx:169-172). The room holds one fixed microphone stream for its lifetime (Room.tsx:126); a track that ends is only reported as a proctoring event (integrity.ts:190-201); getUserMedia is called only on the device-check screen (Screens.tsx:342). Browser assumption: pagehide fires on reload and tab close (standard behaviour, not run here).

**Second reviewer.** I tried to break each link of the claim and could not.

(1) The code does what is claimed. While step === 'room', InterviewFlow.tsx:167-182 registers a pagehide handler that calls api.leave(sessionId, true); client.ts:147-153 sends it as a keepalive fetch with the bearer token. The route (api/alan_sessions.py:481-485) calls OrchestratorService.leave_interview, which turns any in_progress session into abandoned (orchestrator_service.py:1397-1437 -> session_service.py:760-818). `abandoned` has no outgoing transitions (session_service.py:108) and is in is_terminal, so the next POST /api/alan/sessions skips the "return existing" branch (session_service.py:282-283) and inserts a new row with plan_generation_status=QUEUED (295-322). Claims and the plan are per session (claim_extraction_service.py:193-205, 482-498), so the candidate waits for a full new plan. load_problem also treats abandoned as "attempt over" and resets the step (load_problem_usecase/__init__.py:41-46, 85-91).

(2) The earlier answers yield no result. Scoring is enqueued only from complete_interview (orchestrator_service.py:1374) and startup recovery of `processing` sessions (main.py:115). The admin rescore accepts only COMPLETED/FAILED (post_session_pipeline_service.py ~200, 235). The turn rows stay in the database, but there is no code path that scores or reopens an abandoned session.

(3) The resume path is real but only reachable when the beacon does not land. record_consent and device check both allow IN_PROGRESS (session_service.py:418-428, 602-610), the room recovers the prompt via current_turn (Room.tsx:477-498; orchestrator_service.py:629-640), and load_problem's own comment says a mid-interview reload must not reset the candidate. The pagehide beacon defeats that for every ordinary reload or tab close; resume only works after a crash, power loss or an unreachable server.

(4) Microphone: getUserMedia is called once, in the device-check screen (Screens.tsx:342). The room builds micStream once from that stream (Room.tsx:126; Alan_tech Room.tsx:148) and every AnswerCapture reuses it. A track 'ended' or 'mute' event only posts a proctoring event and shows "Your microphone stopped — this was recorded." (integrity.ts:190-201; InterviewFlow.tsx:104). answerCapture.ts never checks track state. There is no re-acquire action in the room, so the only way back to getUserMedia is a reload, which abandons.

(5) Nothing else handles it. toDo.md and how_to_run.md do not mention reload, tab close, leave or abandon. The only guard is the generic beforeunload prompt (InterviewFlow.tsx:169-172), whose browser text does not say the interview will end. The explicit Leave modal does warn ("cannot be resumed", Room.tsx:697), but that is a different path.

Alan_tech: InterviewFlow.tsx, Screens.tsx, answerCapture.ts and abandon_stale_sessions_service.py are identical; leave_interview has the same in_progress check (orchestrator_service.py ~1431) and session_service.py:282 is the same. The built bundles in both frontend/dist folders contain the pagehide handler.

Inferred, not confirmed from code: that Chrome/Edge fire pagehide on reload and tab close and deliver the keepalive request (standard behaviour), and that a headset disconnect ends the audio track rather than Chrome following the new default device. The reviewer flagged the first but not the second.

Severity stays high. Reload needs a deliberate key press plus confirming the browser dialog, which puts it at the lower edge, but a candidate facing a 30-40 s "Alan is thinking..." or a dead microphone is likely to do exactly that, and the result is a whole interview's answers left unscored and a restart from question 1.

**Fix (as corrected).** Smallest change: in frontend/src/pages/interview/InterviewFlow.tsx (same file in both projects) delete the pagehide listener and its api.leave(sessionId, true) call at lines 173-177/180; keep the beforeunload prompt. Then rebuild frontend/dist. The explicit Leave button (leave(), lines 364-381) still abandons, and no backend change is needed: a reloaded or closed tab leaves the session in_progress, POST /api/alan/sessions returns it (session_service.py:282-283), and the existing path consent -> device check -> room -> current_turn resumes it. The 24 h sweeper (abandon_stale_sessions_service.py:30) still closes sessions nobody returns to.

That one change also gives a microphone recovery route, because the resume passes through the device check, which calls getUserMedia again. To make it discoverable, change the mic_disabled note at InterviewFlow.tsx:104 to tell the candidate to reload the page to reconnect the microphone. An in-room "Reconnect microphone" button (getUserMedia({audio}) then replace micStream.current, which each new AnswerCapture reads) is a nicer follow-up, not required.

Before relying on it, add one test of reload-then-resume, including a reload while an answer is still being evaluated: the server keeps processing the aborted request, so current_turn may return the old question for a few seconds and the candidate could answer it twice. A duplicate-eval guard exists (orchestrator_service.py:1182-1197) but this path has never been exercised through the room.

### WEB-05: Alan can be completely silent offline and nothing blocks the candidate: speaker test optional, missing or network-only voice is not a failure, in-room speech failure is not detected

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/frontend/src/lib/tts.ts:68-72, 95-157; Alan/frontend/src/pages/interview/Screens.tsx:406-410, 467-490, 594; Alan/frontend/src/pages/interview/Room.tsx:219-257

**Scenario.** Offline, default ALAN_TTS_PROVIDER=browser, candidate browser on a machine with no installed English voice (Linux server machine, or any LAN computer of unknown setup). The device check shows at most a small yellow line; the candidate never presses 'Play test' and continues. In the room every question appears as text only, with either no pause or a 12-40 s 'Alan is speaking' stall before the microphone opens. The operator is not told; the Health page shows a green 'speechSynthesis' tag on the same machine.

**Evidence.** tts.ts:68-72 falls back from an installed English voice to a network English voice, then to any voice, then to none. Screens.tsx:594 gates Continue on the camera stream and the speech test only; `speakerOk` ('I heard it', 479-481) is never required. The voice line is rendered only when a voice exists (485) and a network voice is a yellow note ('can start late', 488), so with zero voices nothing is shown at all. In the room a failed utterance is silent: onerror advances like onend (tts.ts:147-148), `finish` resolves with no start time (119-125), and Room.tsx:248-256 goes straight to listening with no banner. If the engine fires no event at all, the guard waits max(4 s, words/2.3 x 1.8 s) + 8 s (tts.ts:117-118), about 39 s for a 40-word question, on every turn. The only server-side voice is macOS `say` (config.py:191-193). how_to_run.md:426-428 and the troubleshooting row at 576 describe the network-voice warning. Inferred (not run): Chrome/Edge on Windows and macOS expose installed OS voices offline; Chrome on Linux exposes none or only Google network voices unless speech-dispatcher is set up, and network voices do not work offline.

**Second reviewer.** Every code claim checks out, but the consequence is milder and the affected machines are narrower than the title suggests.

**What is real (both projects; tts.ts and Screens.tsx are byte-identical, and Alan_tech's Room.tsx has the same paths):**
- Continue is gated only on the camera stream and the speech test. `speakerOk` is display-only, and "Play test" gives no feedback on whether speech actually started.
- With zero voices the device check shows no voice line at all. A network-only voice gets a small yellow note worded as a latency issue ("can start late"), not as "will not work offline".
- In the room a playback that never starts is treated like one that ended: no banner, straight to listening.
- The Health page tag only tests that the `speechSynthesis` API exists, so it is green on a machine with no voice.
- how_to_run.md never tells the operator to press Play test, and has no row for "no voice at all".

**Why it is narrower than claimed:**
- The two known machines are the Windows 11 AMD box and the macOS dev Mac. Chrome or Edge on either has an installed English voice (inferred), and `pickVoice` takes installed voices first. The silent case needs a browser machine with no installed English voice: Chrome on Linux, or a non-English OS on a LAN computer. Linux is a documented install path, so it is not exotic, but it is not the default target.
- Nothing is lost and there is no dead end. The question text is always on screen, the microphone opens, the no-speech timeout is 90 s, and a "Skip to answer" button is shown during the speaking phase. The interview degrades to text questions with voice answers.
- The 12-40 s stall per turn needs the engine to fire no event at all. Neither the reviewer nor I can confirm that from code. If `onerror` fires, as the code expects, there is no stall. The arithmetic is right if it does happen: max(4 s, words/2.3 × 1.8 s) + 8 s, about 39 s for 40 words.

**One thing the reviewer missed:** "Skip to answer" only calls `stop()`, which sets a flag and calls `synth.cancel()`. `finish()` is reached only through `onend`/`onerror` or the guard timer. In the exact no-event case the Skip button would also do nothing until the guard fires.

**Severity:** medium. It is a silent degradation with a workaround (read the question, or install a voice) on machines outside the two known targets. It would be high for a deployment where candidates sit at a Linux machine, because the operator gets no warning beforehand.

**On the proposed fix:** a hard block on "no voice" would create a dead end, which Screens.tsx:418-420 explicitly avoids for the speech test. A 1.5 s start cap would also cut off working voices that start slowly.

**Fix (as corrected).** Frontend and docs only; no server-side voice and no download needed.

1. **tts.ts, `speakWithBrowser`:**
   - Make `stop()` resolve the playback itself (call `finish()` after `synth.cancel()`), so "Skip to answer" works even when the engine fires no event.
   - Add a start watchdog: if `onstart` has not fired within about 4 s for an installed or absent voice, cancel and finish with `via: 'none'`. Use a longer limit for a network voice, or finish immediately when `navigator.onLine === false`. Do not use 1.5 s; a working voice can start slower than that on its first utterance.
   - Return `via: 'none'` whenever nothing started, instead of `'speech'`.
2. **Room.tsx, `presentTurn` (both projects):** when the result is `via: 'none'` or `started` resolved null, show a persistent warning such as "Alan's voice is not working on this computer. Please read each question on screen." Then start listening as now.
3. **Screens.tsx device check:**
   - Make "Play test" report the real outcome from `h.started`: started, or "no sound could be played".
   - Show an error-level alert when `currentVoice()` is null after voices have loaded, or when the voice is network-only, with per-OS install instructions. Reword the network note to say it will not work without internet.
   - Require the speaker row to be answered before Continue, but keep an explicit "Continue without Alan's voice (questions shown as text)" escape, mirroring `speechSkippable`. Do not hard-block.
4. **HealthPage.tsx:205:** replace the API-presence check with the `currentVoice()` result: voice name, installed / network / none.
5. **how_to_run.md:** in section 9 step 2 and section 9.1, add "press Play test on the candidate's computer and confirm you hear Alan". Add a troubleshooting row for "no voice line / Alan is silent", covering Chrome on Linux.

A server-side offline voice for Linux is optional follow-up and needs a one-time download, so ask the user first.

### WEB-06: Alan_tech with auth on (required by run.sh for any LAN bind): no candidate can start an interview from the UI

- Verdict: confirmed. Severity: high (reported as high). Projects: Alan_tech. Size: M.
- Where: Alan_tech/frontend/src/pages/local/startCandidate.ts:14; Alan_tech/frontend/src/api/client.ts:417-439; Alan_tech/backend/alan/api/local.py:242-243, 263-265

**Scenario.** The operator follows the run.sh message to allow a LAN candidate: sets ALAN_AUTH_DISABLED=false, creates an admin, sets ALAN_ALLOW_REMOTE=true and HOST. On the Assignments page 'Start interview as candidate' answers 'Could not log in as candidate: Email and password are required'. A candidate with their own login signs in, opens /interview/<id> and gets 'Unauthorized'. No interview can start, on the LAN or on the server machine itself, until auth is switched off again.

**Evidence.** Setting: ALAN_AUTH_DISABLED=false, which run.sh:39-44 and security.py:50-55 demand for every non-loopback HOST. 'Start interview as candidate' calls loginAs({userId}, 'candidate') (startCandidate.ts:14), and loginAs always sends the login request without a token (client.ts:425 `noAuth: true`). With auth on, local.py:263-265 only mints a token for another user when the request carries an admin bearer; otherwise it runs the password login, which raises 'Email and password are required' (242-243). The API path that works needs the admin Authorization header (backend/tests/test_gap_security.py:208), which the UI never sends. A candidate created with `create_admin --candidate` can only sign in on LoginPage.tsx:57, which stores the token under the admin role (client.ts:437-439), while /interview/* reads the candidate role (client.ts:33-37); those requests go out token-less and get 401, shown as 'Something went wrong / Unauthorized' (InterviewFlow.tsx:155-158).

**Second reviewer.** The code does what the reviewer says, and I found no guard, fallback or documented workaround.

**Start as candidate fails with auth on.** Both UI entry points (Assignments page and /start) call `startAsCandidate`, which calls `loginAs({userId}, 'candidate')`. `loginAs` always sends the login request with `noAuth: true`, so the stored admin token is never attached. With `ALAN_AUTH_DISABLED=false`, the backend only mints a token for another user when the request carries an admin bearer; otherwise it runs the password login, which raises 401 "Email and password are required" because the body is `{userId}` only. I reproduced this against the app object on a scratch database with auth on: the token-less `{userId}` login returns 401 with that message. The built bundle that is actually served contains the same `noAuth` call.

**A candidate with their own login cannot get in either.** The only sign-in form is LoginPage, which stores whatever token comes back under the admin role. The /interview pages read only the candidate role, so their requests go out token-less and get 401. InterviewFlow turns that into its error step.

**Nothing else handles it.** No other code path writes the candidate token. The App.tsx admin bootstrap is also token-less and fails silently with auth on. how_to_run.md has no LAN procedure; its troubleshooting row only says to "configure auth first (README)", and the README covers creating an admin only.

**Reachability.** This does not appear under the default configuration (`ALAN_AUTH_DISABLED=true`, `HOST=127.0.0.1`), where the token-less login succeeds. It appears only with `ALAN_AUTH_DISABLED=false`. But run.sh and the startup bind check force that setting for any non-loopback HOST, so it is the only supported route to the LAN candidate mode. With auth on it also fails on the server machine itself.

**Severity.** In that mode no interview can start from the UI, which would be a blocker; because it needs a non-default setting, high is right. The operator does see the error the moment they click the button, before a candidate sits down, but the only way forward is turning auth off and going back to loopback.

**On the proposed fix.** Part 1 (send the admin token) works for both auth states. On its own, though, it requires the admin to sign in on the candidate's browser for LAN use, which leaves an admin token in that browser. So a candidate sign-in path is also needed for LAN.

**Fix (as corrected).** 1. In Alan_tech/frontend/src/api/client.ts, let `loginAs` send the admin token when minting for another user: for the `startAsCandidate` call use `{ body, role: 'admin' }` instead of `{ body, noAuth: true }`. Keep `noAuth` for the App.tsx bootstrap and `loginAdmin`. This is safe with auth off: the backend skips the bearer check, and `_bearer_admin` swallows an invalid token.

2. For LAN candidates, so no admin token is left in the candidate's browser: in LoginPage.tsx store the token under the role the server returned (`res.admin ? 'admin' : 'candidate'`). In InterviewFlow.tsx, on a 401, send the candidate to `/login?next=/interview/<id>`; `safeNext` already allows that path. Candidates are created with `create_admin --candidate`.

3. Add a test with `ALAN_AUTH_DISABLED=false`: admin login, start as candidate, interview test-status call succeeds with the candidate token.

4. Rebuild frontend/dist, and add a short "candidate on another computer" procedure to how_to_run.md.

### WEB-07: No operator-side browser check: the Health page only shows that speech APIs exist, and the real checks need a live candidate session

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/local/HealthPage.tsx:203-218; Alan/backend/alan/api/alan_sessions.py:783-784; Alan/frontend/src/pages/interview/InterviewFlow.tsx:198-267, 465-476

**Scenario.** The operator opens the Health page on the computer a candidate will use: all green. The candidate sits down and only at the device check, after waiting for the plan, is it found that the machine has no webcam, no usable voice, the wrong microphone, or an http origin. The only way to test a browser beforehand is to start a real session as a candidate, which queues an LLM plan each time.

**Evidence.** HealthPage.tsx:203-218 renders green tags for `'speechSynthesis' in window`, SpeechRecognition and `typeof MediaRecorder`; these are green on a machine with no voice, no microphone, or an insecure origin. It does not show the page origin, the chosen voice, camera/microphone access, or a speech round trip. The only real checks are in the candidate device check, reached after session creation and the plan wait (InterviewFlow.tsx:198-267, 465-476), and the speech round trip is a session-scoped route (alan_sessions.py:783-784). The server also refuses the device check without camera, microphone and entire-screen share (services/alan/session_service.py:614-620), a requirement how_to_run.md section 2 does not list.

**Second reviewer.** Checked in code, both projects. HealthPage.tsx:203-218 only tests that speechSynthesis / SpeechRecognition / MediaRecorder exist; nothing under frontend/src/pages/local or layout calls getUserMedia, isSecureContext, currentVoice or speaks (grep: no hits). The real checks live only in DeviceCheckScreen (Screens.tsx:255-630), and the speech round trip is session-bound (alan_sessions.py:783-801 calls load_for_candidate). The device check is reached only after the plan wait: sessions are created with plan_generation_status=QUEUED (session_service.py:321), planReady is false while queued/running (session_service.py:385-400), and InterviewFlow.tsx:247-255 leaves 'preparing' only when planReady. Camera, microphone and entire-screen share are all mandatory (session_service.py:614-620; InterviewFlow.tsx:490 renders no room without a camera stream; getUserMedia asks for video+audio together at Screens.tsx:342-345, so a machine with no webcam also gets no microphone). how_to_run.md section 2 (lines 41-48) lists Python, Node and a Chromium browser only. Existing mitigation, which is why this is medium and not high: how_to_run.md section 9 (lines 507-510) and 9.1 already tell the operator to run a demo interview through the device check and Speech test, so the operator CAN find these problems beforehand, but only by starting a real session (LLM plan of 70 s to 4.5 min each time, per toDo.md section 6) on each candidate computer. Not in toDo.md (item 1 there is only that the Speech test was never spoken into). Most likely real hit: a desktop GPU machine with no webcam.

**Fix (as corrected).** Smallest useful version, no new backend route: (1) add to how_to_run.md section 2 that the candidate computer needs a webcam, a microphone, speakers and must share its entire screen, and that the Health page does not test them. (2) Add a client-only 'Check this browser' card to HealthPage.tsx reusing existing code: window.location.origin + window.isSecureContext, a getUserMedia({video,audio}) button showing camera/microphone found or the error text, and currentVoice() name with installed/network plus the existing speakWithBrowser test from lib/tts. The session-less Whisper round trip is optional: the Health card already shows Whisper loaded, scripts.check_speech covers speed, and the per-session Speech test still gates every interview.

### WEB-08: Offline the candidate never sees their own words: live transcript and 'You' lines come only from the browser recogniser

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/Room.tsx:294-296, 641-651; Alan/frontend/src/lib/answerCapture.ts:170-182

**Scenario.** Offline, default settings, Chrome. The candidate answers; the transcript box keeps saying 'Start speaking when you are ready...' and the Conversation panel shows only Alan's lines. The only sign of being heard is the level bar. Candidates repeat themselves, speak louder or stop mid-answer, and cannot notice when Whisper misheard a key term. After WEB-02 is fixed this becomes the behaviour online too.

**Evidence.** The 'Live transcript' card shows finalText/interim, which only the recogniser's onresult sets (answerCapture.ts:170-182, Room.tsx:195-198), and keeps 'Start speaking when you are ready...' while both are empty (Room.tsx:647), i.e. the whole time the candidate is speaking offline. The 'You' lines in the Conversation panel are added only when the browser transcript is non-empty (Room.tsx:294-296; Alan_tech Room.tsx:333). The server returns what Whisper heard in every utterance response (api/alan_sessions.py:751-754, api/types.ts:145-151), but Room.tsx never reads `res.transcript`. The idle text promises 'Your answer will appear here as you speak' (Room.tsx:650).

**Second reviewer.** Checked in code, both projects. finalText/interim are set only from AnswerCapture.onTranscript (Room.tsx:195-198, 315-318), which fires only inside the browser recogniser's onresult (answerCapture.ts:170-182). With no result the card shows 'Start speaking when you are ready...' for the whole listening phase (Room.tsx:643-648; Alan_tech 877). The 'You' line is added only when the browser transcript is non-empty (Room.tsx:294-296; Alan_tech 333-334). The server returns the Whisper text on every utterance (alan_sessions.py:748-751, schema SubmitAlanUtteranceResponse.transcript, types.ts:145-151) and grep shows Room.tsx never reads res.transcript in either project. No fallback exists: the only other signals are the level bar and the 'Listening...' tag. Reachable at defaults: Whisper is the default recogniser and the project's own comment (answerCapture.ts:17-22) states Chrome's recogniser returns nothing offline. Inferred part: that Chrome/Edge produce no onresult offline (browser behaviour, consistent with the code's own handling); that candidates then repeat themselves or stop is plausible but not provable. Medium is right: wrong on-screen text for the entire interview in the primary mode, no answer lost. Not in toDo.md.

**Fix (as corrected).** In submitPayload after a successful send (Room.tsx ~line 354): if p.result.transcript was empty and res.transcript is non-empty, append {role:'you', text: res.transcript}; when res.supersededPreviousAnswer is true, replace the last 'you' line instead of appending (the server text is then the merged answer). Keep retry()'s h.slice(0,-1) condition as is, since a server line is only added on success. Change the placeholder at Room.tsx:647 so that once speech has been detected with no recogniser text (set a flag from the existing onSpeechStart callback) it reads 'Listening. Your words appear in the conversation after you finish.' Same edit in Alan_tech Room.tsx (333, 877).

### WEB-09: Retry after a network error re-sends the answer with no question id; if the first attempt was already stored it becomes the answer to the next question

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/Room.tsx:165-181, 261-287, 445-454; Alan/backend/alan/api/schemas/alan_sessions.py:338-347; Alan/frontend/src/api/client.ts:145-156

**Scenario.** Candidate on Wi-Fi (LAN use) or a laptop that sleeps briefly. The answer upload takes 10-40 s; the connection resets after the server stored the answer and chose the next question. The room shows 'Network error: Failed to fetch' with Retry. Retry posts the same audio; the server records it as the answer to the question the candidate never heard and moves on again. One question is skipped and one answer is evaluated against the wrong question. If the connection dies silently instead, 'Alan is thinking...' stays up with no Retry until the browser gives up.

**Evidence.** The utterance body carries audio, mime type, timings and clientTranscript but nothing naming the question being answered (schemas/alan_sessions.py:338-347; Room.tsx:278-284). The server attaches each answer to whatever the latest interviewer turn is (services/alan/orchestrator_service.py:1068). On a fetch failure the room keeps the payload and Retry posts it again unchanged (Room.tsx:177-179, 445-454). The unique key on (session, sequence) only catches two requests racing on the same question (orchestrator_service.py:1179-1188), not a retry after the first one committed. The fetch has no timeout or abort (client.ts:145-156; Room never passes `signal`). Which network events drop a response after the server finished is not something the code shows; the mechanism is.

**Second reviewer.** The mechanism is real in both projects: the utterance body has no field naming the question (schemas/alan_sessions.py:338-347; Room.tsx:278-284), _advance_turn attaches the answer to the latest interviewer turn (orchestrator_service.py:1031-1034, 1069), a resend after the first commit gets a new sequence number so the unique key does not catch it (1166-1208 only handles the same-sequence race), Retry re-posts the stored payload unchanged (Room.tsx:177-179, 445-454), and fetch has no timeout (client.ts:145-156; Room passes no signal). No server- or client-side guard exists. Narrower than described: the trigger is a response lost AFTER the server committed. In the documented default the browser is on 127.0.0.1 (run.sh:55 and how_to_run.md:103 bind loopback only; Alan_tech refuses a non-loopback host while ALAN_AUTH_DISABLED=true, security.py check_bind_host), so the Wi-Fi scenario needs a non-default bind, and on loopback only rare events remain (inferred: Chrome failing in-flight requests on a network-interface change, or a server kill in the instant between commit and reply). All other error paths I followed fail before the single persist transaction, so Retry is safe there; a page reload is also safe (currentTurn recovery, Room.tsx:477-498). Impact when it does hit: one question skipped and one answer evaluated against the wrong question, silently. The 'spinner forever' part is real code-wise (no client timeout) but its duration depends on browser/TCP behaviour, not confirmed.

**Fix (as corrected).** Server-side idempotency, one optional field: add answersTurnId to SubmitAlanUtteranceBody / the turns body; the client sends p.answeredTurn.turnId. In submit_utterance / submit_turn, when answersTurnId is present, no supersedesAnswerToTurnId is given, and the latest interviewer turn is a later turn than answersTurnId with a candidate turn already stored for it, return that stored transcript and the current latest interviewer turn as nextTurn without transcribing or advancing. Do NOT add a client-side abort timeout before this exists: aborting while the server is still working creates exactly this duplicate. Once it exists, a timeout a little above the server's worst-case turn time plus the existing Retry is safe.

### WEB-10: A candidate at the server machine can open the admin console (other candidates' reports, scoring prompts); in Alan no setting prevents it

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/api/auth.py:77-84; Alan/backend/alan/api/local.py:220-246; Alan/frontend/src/App.tsx:27-55; Alan/frontend/src/pages/interview/InterviewFlow.tsx:446, 555

**Scenario.** Default settings, candidate sits at the server machine's browser (the documented way). After any error screen they click 'Back to start', or they simply type /admin/alan/sessions: they can read other candidates' transcripts and scores, their own evaluation as it is written, and the evaluator and scorer prompts on the AI Prompts page, and they can edit them.

**Evidence.** Default ALAN_AUTH_DISABLED=true: a request with no token is user 1 / admin (auth.py:77-84). The interview page and the admin console are one origin and one bundle (App.tsx:42-55); App.tsx:27-36 mints and stores an admin token on every page load, including /interview/*. The interview flow's own error screen and 'not logged in' notice link to /start (InterviewFlow.tsx:446, 555), which renders inside the admin layout with the Sessions, AI Prompts and Candidates menu (layout/AppLayout.tsx:22-43). In Alan, /api/local/login mints an admin token for anyone regardless of the auth setting (local.py:220-246, `admin` defaults to true, no check), so ALAN_AUTH_DISABLED=false does not close it. In Alan_tech real auth exists but switching it on breaks candidate start (WEB-06).

**Second reviewer.** Every code claim checks out. Default ALAN_AUTH_DISABLED=true makes a token-less request user 1 / admin (config.py:243; auth.py:77-84). App.tsx:27-39 runs useAdminBootstrap for every route including /interview/*. The candidate flow links to /start from the error screen and the not-logged-in notice (InterviewFlow.tsx:446, 555), and /start renders inside AppLayout with the full Admin menu (App.tsx:43-45; AppLayout.tsx:22-43). In Alan, /api/local/login has no dependency and defaults admin=true (local.py:220-247), so ALAN_AUTH_DISABLED=false does not close it. In Alan_tech real auth exists (local.py:253-291), but startAsCandidate logs in with noAuth (startCandidate.ts, client.ts:422-425), which with auth on falls into _password_login and returns 401, and the operator's admin token sits in the same origin's localStorage anyway. The review debug route exposes the session's plan (reviewer_service.py:1018-1127), so a candidate can read their own upcoming questions as well as other candidates' reports and the prompts. Why partly: this is a documented, intentional local default, not an undiscovered gap (docs/alan-vetting-vs-local.md:139 'no token = user 1 / admin ... Local use only'; docs/local-alan-roadmap.md:59 and 171-180 list it as B6, Open; Alan_tech .env.example security block). It is not in toDo.md or how_to_run.md, so by the audit's rule it is not 'known', but it also does not touch whether an offline interview runs or whether the operator can detect a broken setup. It matters only when a candidate is left unsupervised at the operator's browser. Kept at medium because the workaround is manual (supervise the candidate) and one click on 'Back to start' is enough to land in the admin console.

**Fix (as corrected).** Small steps first: (1) remove the two <Link to="/start"> from candidate-facing screens in InterviewFlow.tsx (446, 555) and replace with 'Ask the person running the interview'; (2) state in how_to_run.md section 9 that with default settings the candidate's browser has full admin access, so do not leave a candidate alone at it. Real protection needs auth on: in Alan_tech, make startAsCandidate send the admin bearer on its login call (so _bearer_admin passes) and then remove the admin token from localStorage before navigating to /interview/..., so the candidate tab gets 401 and the login page on any admin route; skip useAdminBootstrap on /interview/*. Alan needs Alan_tech's login/credential code ported before any setting can close it; until then the doc warning is the fix.

### WEB-11: The UI's JavaScript is served with whatever MIME type the operating system reports; on a Windows machine that maps .js to text/plain the page is blank

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/main.py:259-274; Alan_tech/backend/alan/main.py:244-259

**Scenario.** First start on a Windows target whose registry maps .js to text/plain. The operator opens http://127.0.0.1:8000 and gets a white page; the server log shows 200 for every request. Nothing in the troubleshooting table covers it. Separately, after REBUILD_UI=1 a tab that still holds the old page (Alan_tech loads pages as separate chunks) asks for a chunk that no longer exists, receives index.html, and goes blank until reloaded.

**Evidence.** The SPA route returns `FileResponse(candidate)` with no media type (main.py:273; Alan_tech 258). Starlette 1.10.0 in the project venv then uses `mimetypes.guess_type`, and Python's mimetypes.init() loads the Windows registry over the built-in table (read from the venv's Python 3.13 source: `db = MimeTypes(); db.read_windows_registry()`). The page loads its code as `<script type="module" ... src="/assets/index-*.js">` (frontend/dist/index.html:7), which browsers refuse unless the MIME type is a JavaScript one. The same route answers a missing /assets/* or /models/* file with index.html and status 200 (main.py:274), and index.html is sent without Cache-Control. how_to_run.md:80-104 documents a Windows install. Inferred: whether the target Windows machine has a registry entry that maps .js to text/plain (a known effect of some installed software) cannot be known from here; on this Mac .js resolves to text/javascript and .wasm to application/wasm.

**Second reviewer.** The code path is as described in both projects: the SPA route returns FileResponse(candidate) with no media type (Alan main.py:273; Alan_tech main.py:258), the installed Starlette (1.10.0 in the venv, inspected) falls back to mimetypes.guess_type, and Python 3.13's mimetypes.init() calls read_windows_registry() over the built-in table (source inspected). The bundle is loaded as <script type="module"> (frontend/dist/index.html:7), a missing /assets/* path is answered with index.html and 200 (main.py:274), and how_to_run.md:80-104 documents a Windows install. No explicit type registration exists for the SPA route (media.py has its own table, used only for /api/alan/media). What cannot be confirmed: that the target machine runs Windows at all, and that its registry maps .js to text/plain; both are inferred, as is the browser refusing the module. It is also milder than medium under the audit's bar: the white page appears the first time the operator opens the UI, during setup and long before a candidate, so it is detectable beforehand; what is missing is a way to diagnose it (server log shows 200s, no troubleshooting row). The stale-tab-after-rebuild case is operator-only and cleared by a reload.

**Fix (as corrected).** Three lines at the top of backend/alan/main.py in both projects, before the app is created: mimetypes.add_type('text/javascript', '.js'); mimetypes.add_type('text/css', '.css'); mimetypes.add_type('application/wasm', '.wasm'). add_type writes into the same module-level table Starlette's guess_type reads, so it overrides a registry value. Optionally, in _spa return the 404 JSON body instead of index.html when full_path starts with 'assets/' and the file is missing, and add one troubleshooting row to how_to_run.md ('White page on Windows: check the browser console for a module MIME type error').

### WEB-12: Two places compare the candidate computer's clock with the server's clock (matters only when they are different machines)

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/reviewer_service.py:894-904; Alan_tech/backend/alan/tech/policy.py:254-259; Alan_tech/backend/alan/tech/brain.py:1142-1147

**Scenario.** LAN use (once WEB-01 is solved), candidate clock 3 or more minutes behind the server. Alan_tech: during the coding phase Alan interrupts an actively typing candidate once with 'How's it going? Feel free to think out loud...'; with the clock ahead, a candidate who really is idle is never nudged. Both projects: in the reviewer's transcript, clicking a candidate answer jumps the recording to the wrong moment (all answers at 0:00 when the clock is far behind).

**Evidence.** Both projects: a candidate turn's started_at is the browser's timestamp (services/alan/orchestrator_service.py:759-764, 1086) and the reviewer's recording offset is that value minus the server's session start (reviewer_service.py:894-904; Alan_tech 904-907), clamped at 0. Alan_tech only: the coding-round heartbeat sends lastTypingAt (Date.now(), TechWorkspace.tsx onTyping) and lastSpeechAt as absolute browser times (frontend/src/pages/interview/Room.tsx:560-566); the server measures idleness as server-now minus those (tech/brain.py:1142-1147, tech/policy.py:254-259, tech/state.py:87-90) against IDLE_CHECK_MINUTES = 3.0 (tech/constants.py:175). Machines on an offline LAN have no time sync, so minutes of difference are normal.

**Proposed fix.** Have the browser send ages ('ms since last typing / last speech') instead of absolute times in the tick, and compute candidate-turn offsets from the server's receive time minus the client-measured answer length.

## Speech in: microphone to transcript

Area: microphone to transcript. Verdict: not airtight. The server half is in good shape, but the browser half and the failure handling have 11 confirmed gaps, 6 of them high. Paths below are relative to  and apply to both projects unless a finding says otherwise.

What the confidence rests on (run offline against the cached base.en model, not just read):
- Whisper loads from the local cache with the network disabled, in 0.5 s.
- The server decodes every format a browser recorder produces (webm/opus, ogg/opus, mp4/aac).
- Silence, noise and key clicks come back as empty text, with no invented words.
- A 10-minute answer is accepted and recognised in 14 s; nothing caps or rejects it.
- A short answer is not queued behind a long one (0.9 s while a 10-minute answer was in progress).

What is not sound, in the order I would fix it:
1. **STT-1 (Alan only, reproduced):** after "answer + give me a moment", one silent or noise-only turn makes every later answer fail with a 500. Alan_tech already has the fix.
2. **STT-2:** if Whisper cannot load, every answer is treated as silence, the candidate can skip the failed speech test, and the interview runs to scoring with empty answers.
3. **STT-4:** the browser's own recogniser is started on every answer even when Whisper does the work. With any internet present that sends microphone audio out; offline it can make a one-word answer wait 8 s.
4. **STT-8:** if the candidate is already talking when listening starts, speech is never detected: about 77 s of dead air in Alan, and discarded speech in Alan_tech's coding phase.
5. **STT-5:** a microphone that disconnects mid-interview has no recovery path.
6. **STT-3:** from another computer over plain http the browser gives no microphone at all.
7. **STT-6, STT-7:** the "candidate kept talking" rollback can lose half an answer, and a cough while Alan thinks doubles the wait.
8. **STT-9, STT-10, STT-11:** no on-screen sign of being heard offline; the speech pre-flight script does nothing on a non-Mac; Alan_tech's coding-phase recording grows without bound.

Limits of this audit:
- No real microphone or browser was used. Findings that depend on browser behaviour are marked inferred and say which part.
- I did not read `.env` values. Both projects' `.env` set `ALAN_STT_PROVIDER`, `ALAN_WHISPER_MODEL` and `ALAN_TURN_PROFILE`; I assumed the shipped defaults (auto, base.en, patient). Confirm on the Health page.
- Outside my area, seen in passing and not examined: `run.sh` re-runs `pip install` on every start, and Alan's `run.sh` binds 127.0.0.1 only.

Probe scripts are in /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit (b5_repro.py, cont_repro.py, stt_probe.py, stt_long.py, calib_sim.py, nomodel.py, quiet_phase.py). Nothing under either project folder was created or changed.

### Checked and found sound

- backend/alan/services/alan/speech_to_text_service.py decode_audio: ran it (PyAV 19.0.2) on clips I encoded locally as webm/opus, ogg/opus and mp4/aac; all decode to the full 13.3 s. A webm cut to 60% still transcribes the part that arrived.
- speech_to_text_service.py:141 local-cache-first load: with HF_HUB_OFFLINE=1 the cached base.en model loaded in 0.5 s and transcribed a spoken clip in 0.9 s; no network needed once cached.
- Empty-text behaviour with the real model: 20 s of digital silence, 20 s of white noise and 6 s of key clicks each returned empty text in under 60 ms; no invented words (synthetic audio only).
- Long answers: no size limit anywhere on the utterance path (schemas/alan_sessions.py:339 audio is an unbounded string, alan_sessions.py:724-730, no body-limit middleware in main.py). Measured on the Mac: 1 min in 1.7 s, 5 min in 7.5 s, 10 min in 14.4 s, with a 10 MB request body. A long answer is not rejected or lost.
- Two candidates at once: a short answer submitted while a 10-minute answer was being recognised came back in 0.9 s (ran it in two threads). The utterance route is a sync def (alan_sessions.py:711), so it runs in the thread pool and does not block the event loop.
- Transcript choice rule (orchestrator_service.py:705-726, mirrored in alan_sessions.py:816-819): the server text wins, and an empty server text does not erase a browser transcript.
- Recognition errors never fail the turn (orchestrator_service.py:712-719); vocabulary_for_session never raises and is off by default (speech_vocabulary.py:199-209).
- Browser without SpeechRecognition: the recogniser is null, so end-of-answer runs on microphone level alone (answerCapture.ts:126-129, 289); the intro screen says so (Screens.tsx:81-86).
- Recogniser fatal errors (network, not-allowed) stop the restart loop and release the 2.4 s end-of-answer (answerCapture.ts:183-197). Code path only; how quickly Chrome reports the error offline is not confirmed.
- A failed submit keeps the recorded answer in memory and Retry resends it (Room.tsx:165-182, 445-454); a 503 is retried automatically after 5 s and 30 s (Room.tsx:339-350).
- A capture with no recording falls back to the transcript-only route instead of failing (Room.tsx:271-276).
- Stored audio is attached to its turn by id, so a superseded half-answer's recording cannot attach to the merged turn (orchestrator_service.py:784-797).
- Turn settings: a bad ALAN_TURN_DETECTION or ALAN_TURN_PROFILE falls back to the code default and never throws (turn_detection.py:194-260, realtime_token_service.py:115-154); the realtime_token call is fully local.
- Silence cannot loop forever: an empty answer is re-asked, and the third consecutive one skips the stage (brain_orchestrator.py:715-780).
- Health page shows the provider, whether the model is loaded or failed, and the error text (frontend/src/pages/local/HealthPage.tsx:158-190).
- The built UI (frontend/dist, 28 Nov 00:40) is newer than answerCapture.ts, Room.tsx and Screens.tsx and contains the current capture code, in both projects.
- Speech test size cap of 3 MB decoded (alan_sessions.py:765) is ample for its 15 s hard stop (Screens.tsx:335).
- "Done answering" works while listening and during a resumed continuation, and a double submit is guarded (Room.tsx:404-418, 604-616).
- Hidden tab: the 200 ms timer takes level readings when animation frames stop (answerCapture.ts:272-278).
- Alan_tech: speech_to_text_service.py, speech_vocabulary.py, turn_detection.py, constants.py, api/alan_sessions.py, scripts/check_speech.py, answerCapture.ts and Screens.tsx are identical to Alan (diff -rq); the differences in my area are in Room.tsx, orchestrator_service.py and answer_continuation.py.

### STT-1: Alan only: after "answer + give me a moment", one silent or noise-only turn makes every later answer fail

- Verdict: confirmed, narrowed. Severity: high (reported as high). Projects: Alan. Size: S.
- Where: Alan/backend/alan/services/alan/orchestrator_service.py:1069 (numbering), 1179-1208 (error re-raised); Alan/backend/alan/services/alan/brain/brain_orchestrator.py:429-447 and 475-485; Alan/frontend/src/pages/interview/Room.tsx:44, 205-209, 382-389. Fix already in Alan_tech/backend/alan/services/alan/orchestrator_service.py:1084-1092 and 1474-1491.

**Scenario.** Default settings. The candidate answers and adds "give me a second"; the evaluator marks it as answer-plus-wait and Alan says "take your time". While they think, a cough or a chair noise (150 ms of sound) starts a capture that ends 2.4 s later, or 300 s pass in silence. Whisper hears no words and the server stores a hold. When the candidate speaks again the room shows "Something went wrong" with Retry, and Retry fails the same way every time. The only way out is Leave, and the interview is lost.

**Evidence.** The candidate turn is numbered "last interviewer turn + 1" (line 1069). A hold stores an empty candidate turn and no interviewer turn, so the next answer gets the same number. Reproduced with the project's own scenario harness on a scratch database: turns 1-3, then the empty hold as turn 4, then every further submit raised "UNIQUE constraint failed: alan_interview_turns.session_id, alan_interview_turns.sequence_num", twice in a row. The same script on Alan_tech succeeded (turns 5 and 6 written). The resume branch has no evaluation row, so the duplicate-key retry path at 1182 does not apply and the error becomes a 500. This is B5 "Open" in Alan/docs/local-alan-roadmap.md:58 and 159; it is not in toDo.md.

**Second reviewer.** The numbering clash is real and I reproduced it, but in a default browser session the candidate never reaches it: the first silent turn after "answer + wait" ends the interview instead, and that happens in Alan_tech as well as Alan.

**What holds up**
- Alan numbers the candidate turn as last interviewer turn + 1 (`orchestrator_service.py:1069`).
- The silence hold stores an empty candidate turn and no interviewer turn (`brain_orchestrator.py:429-447`).
- The next answer reuses that number and fails on `uq_turns_session_seq` (`alan_interview_turn.py:22`).
- The resume branch has no evaluation row (`brain_orchestrator.py:475-485`), so the duplicate-key retry at `orchestrator_service.py:1179-1208` does not apply and the error propagates.

**What is different from the report**
- **Symptom:** `submit_utterance` returns only `transcript`, `nextTurn` and `supersededPreviousAnswer` (`orchestrator_service.py:823-827`), dropping the `isWait` flag that `_advance_turn` sets at 1250-1257. The `/utterance` route then computes `completeAvailable = true` (`alan_sessions.py:753`). The room's hold branch only fires on `completeAvailable === false`, so it calls `finish()` (`Room.tsx:382-391`), which calls `api.complete` (`InterviewFlow.tsx:339-350`). The session goes to processing and is scored with the queued question and all later ones unasked.
- **"Something went wrong / Retry fails":** this is reached only through the transcript-only `/turns` route, which keeps `isWait` (`alan_sessions.py:703`). The room uses that route only when the recording is empty (`Room.tsx:285-289`), which is not the case in Chrome or Edge.
- **"Alan only":** the `isWait` drop is identical in Alan_tech (`orchestrator_service.py:837-841`, same room logic), so the early ending hits both projects.
- **Alan_tech's numbering fix is gated:** it applies to tech interviews or when `ALAN_FIDELITY_MODE` is not `production` (`orchestrator_service.py:1474-1480`). With `production`, a non-tech interview in Alan_tech still raises the clash.

**Severity** stays high: a candidate-visible dead end in a plausible situation, and the operator gets a truncated interview scored as if complete. The proposed fix alone would not change what the candidate sees.

It is not in `toDo.md`; the numbering half is B5 "Open" in `docs/local-alan-roadmap.md:58,159`.

**Fix (as corrected).** Two changes are needed; the numbering port alone leaves the interview ending at the hold.

1. **Both projects:** keep the hold flag in `submit_utterance`'s return value by adding `"isWait": bool(result.get("isWait"))` (Alan `orchestrator_service.py:823-827`, Alan_tech `837-841`). The `/utterance` route then reports `completeAvailable=false` and the room's existing hold branch keeps listening.
2. **Alan:** number the candidate turn from the session's highest sequence number + 1 by porting `_max_sequence_num` from Alan_tech (`orchestrator_service.py:1483-1491`) and using it at line 1069. Do not gate it on fidelity mode. In Alan_tech, drop the `_number_from_max_sequence` gate so `ALAN_FIDELITY_MODE=production` non-tech sessions are covered too. Once change 1 lands, this clash becomes reachable on the default path, so the two must ship together.
3. **Test through the `/utterance` route, not `_advance_turn`:** answer + wait, then an empty transcript, asserting `completeAvailable` is false and the session is still in progress; then an answer, asserting the queued question comes back with a new sequence number.

A smaller alternative to change 2 is not inserting a candidate turn for an empty silence hold at all. That also avoids one empty transcript row per 300 s of waiting, but the max-sequence approach is already proven in Alan_tech.

### STT-2: When Whisper cannot load or run, every answer is treated as silence and the interview completes with empty answers

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: backend/alan/services/alan/speech_to_text_service.py:105-117, 140-170, 229-233, 282-287; backend/alan/services/alan/orchestrator_service.py:705-726; backend/alan/services/alan/brain/brain_orchestrator.py:715-780; backend/alan/api/alan_sessions.py:803-857; frontend/src/pages/interview/Screens.tsx:420, 533-551, 594, 620-626; backend/alan/main.py:134-149; run.sh:44-52

**Scenario.** The model is not in the cache of the user running the server: the operator changed ALAN_WHISPER_MODEL to small.en as toDo suggests, runs under another OS account, or never started the server while online (pip install does not fetch the model). The server starts normally. The candidate fails the speech test twice, is told to check the microphone, and continues. In the room every question is answered, followed by "I didn't catch that clearly" and the same question, twice, then skipped. The interview finishes and is scored on empty answers. The audio files are kept, but the session is unusable.

**Evidence.** Ran the service with an empty model cache and the network disabled: status() still reports provider "whisper" with modelError set, and transcribe() returns None for a clear spoken clip. The load error is kept until restart (lines 148-149). submit_utterance then uses the browser transcript, which is empty offline, and passes the empty string to the brain as silence (705-726). The brain re-asks twice and skips the stage on the third (715-780). The speech test returns "nothing_recognized"; the UI shows "Check that the right microphone is selected…" because provider is still "whisper" (Screens.tsx:543-548), ignores modelLoaded in the response, and enables Continue after two failures (line 420). The result is only logged (alan_sessions.py:831-840). Start-up logs one WARNING; run.sh checks only the LLM. A single undecodable recording takes the same path for that one turn.

**Second reviewer.** The code path is real and I reproduced it, but the reviewer's framing overstates reachability and omits three existing detection points, so it is narrower than "high / operator cannot detect".

What holds (same code in Alan and Alan_tech; speech_to_text_service.py, alan_sessions.py, Screens.tsx, HealthPage.tsx and check_speech.py are byte-identical):
- speech_to_text_service.py:105-117 effective_provider() depends only on whether faster-whisper is importable, never on whether the model loaded. _get_model() (145-170) stores _load_error and never retries until restart; transcribe() (229-233) then returns None for every clip.
- orchestrator_service.py submit_utterance: server_stt None -> transcript stays the client transcript (empty when Chrome's online recogniser has no internet; that part is inferred browser behaviour) -> passed to the brain as "". No guard for "whisper mode but the model is not loaded".
- brain_orchestrator.py:715-780: empty answer on a substantive stage -> "I didn't catch that clearly." + same question twice, stage skipped on the third (MAX_CONSECUTIVE_META_SUBSTANTIVE = 3); opening gets one re-ask.
- alan_sessions.py speech_check: heard empty -> problem "nothing_recognized"; the "local_recognition_failed" branch is only reached when the browser did recognise, and that code is never rendered anywhere in the frontend. Screens.tsx:543-548 shows the microphone advice because provider is still "whisper"; modelLoaded in the response is unused; Screens.tsx:420 enables Continue after two failures.
- main.py:134-149 only starts a background thread; the load failure is one WARNING from that thread. run.sh:44-52 checks only the LLM.

What is narrower than claimed:
1. Not reachable with the default configuration when the documented setup is followed. Default model is base.en (config.py:179; both .env files hold the default name and provider auto), how_to_run.md:106 states the model is downloaded on the first server start, and run.sh always ends by starting the server, so an online first run caches it (it is cached on this Mac). The scenario needs a setup slip: the first server start happens offline, a different OS account / HF cache, an interrupted download, or a changed ALAN_WHISPER_MODEL (non-default; toDo.md:31-33 tells the operator to re-run scripts.check_speech after changing it, which exits 1 with "failed to load").
2. "Operator cannot detect beforehand" is wrong. HealthPage.tsx:180-187 shows a red "failed to load" tag plus the error text; how_to_run.md section 9.1 step 1 instructs the operator to confirm the model shows "loaded"; the troubleshooting table has a "failed to load" row; scripts/check_speech.py:118-120 reports it. All are passive (nothing forces the operator to look), which is the genuine residual gap.
3. The candidate is not let through silently: the speech test fails twice and a warning "You can continue, but Alan may not understand your answers" is shown. The real defect is that the text blames the microphone and offers a skip for a fault no candidate can fix.
4. The "single undecodable recording" tail is ordinary one-turn handling (re-ask, audio kept), not part of this gap.

Additional doc defects found that make it worse than the docs describe: how_to_run.md 9.1 step 2 says "Continue stays disabled until the sentence is understood" (false, Screens.tsx:420), and the troubleshooting row says "Until then the browser's recognition is used", which offline means no recognition at all.

Severity: when it happens the whole session is unusable, but it needs a setup slip plus an operator skipping the documented Health check plus a candidate overriding a failed test. That is a detectable-but-unenforced setup fault: medium, not high.

**Fix (as corrected).** Smallest safe change, in order of value (same in both projects):
1. backend/alan/api/alan_sessions.py speech_check: before the "nothing_recognized" branch, if status["provider"] == "whisper" and the model is not loaded after the attempt (stt.status()["modelError"] is set or modelLoaded is false), return problem "local_recognition_failed" (the code already exists in the schema and types.ts). Key it on modelError/modelLoaded, not on "server is None", because server is also None when the browser recorded nothing (the 1-byte "AA==" payload).
2. frontend/src/pages/interview/Screens.tsx: render that problem as "Speech recognition on this computer's server is not working. Please tell the organiser." and do not count it toward speechFails, so Continue stays disabled (the skip remains for genuine microphone problems). Rebuild frontend/dist.
3. Start-up visibility without refusing to start: in SpeechToTextService.warm_up._run, when _get_model() returns None log at ERROR with the model name and the remedy ("start once with a network or run scripts.check_speech; offline interviews will have no transcript"). Refusing to start is heavier than needed and would break setups that rely on the browser transcript while online.
4. Docs: add an explicit setup step in how_to_run.md section 3 ("after the first online start, open /admin/health and confirm the Whisper model shows loaded, or run python -m scripts.check_speech"), fix 9.1 step 2 (Continue is enabled after two failed tests) and the troubleshooting row (offline there is no browser fallback).
Not needed: changing submit_utterance to return a retryable error. A load failure is permanent from start-up, so blocking at the device check covers it, and a per-turn retry error would alter the hot-path contract for a single-clip decode failure that the existing re-ask already handles.

### STT-3: From another computer over plain http the browser exposes no microphone, and the device check dead-ends with a cryptic error

- Verdict: confirmed, narrowed. Severity: high (reported as high). Projects: both. Size: M.
- Where: frontend/src/pages/interview/Screens.tsx:339-352 and 385-404; Alan/run.sh:55; Alan_tech/run.sh:34-52 and 79; how_to_run.md (no LAN or HTTPS section)

**Scenario.** Non-default setting: Alan_tech with HOST=0.0.0.0 and ALAN_ALLOW_REMOTE=true. A candidate on a laptop opens http://192.168.x.x:8100, reaches the device check and sees "Camera / microphone unavailable" with a JavaScript error text. Retry gives the same and the interview cannot start. This blocks the LAN use case entirely. In Alan, run.sh binds 127.0.0.1 only, so the page is not reachable from another computer at all.

**Evidence.** requestMedia calls navigator.mediaDevices.getUserMedia with no guard, and nothing in frontend/src checks isSecureContext. The server is started as plain-http uvicorn; neither run.sh nor the docs offer TLS. Inferred (browser behaviour, not confirmable from code): Chrome and Edge expose navigator.mediaDevices only on https or localhost origins, so on http://<lan-ip>:PORT the call throws a TypeError. The catch at line 349 would then show "Cannot read properties of undefined (reading 'getUserMedia')" and Continue stays disabled because there is no stream (line 594). Screen share uses the same API.

**Second reviewer.** The code does what is claimed, and nothing in the frontend, run.sh or the docs handles it. The finding is narrower than "both projects": the described scenario exists only in Alan_tech and only after three non-default settings.

1. Code: requestMedia (Screens.tsx:339-352) calls navigator.mediaDevices.getUserMedia with no check that mediaDevices exists. The call is inside the try, so a TypeError is caught and its raw message becomes the description of the "Camera / microphone unavailable" alert (Screens.tsx:429-437). Retry calls the same function. Continue is disabled while there is no stream (Screens.tsx:594). shareScreen (385-404) has the same unguarded call. No isSecureContext check exists anywhere in frontend/src of either project, and the served dist bundles contain the same unguarded call. Screens.tsx is byte-identical in both projects.

2. Reachability: not reachable by default in either project.
- Alan_tech: run.sh:34-49 defaults HOST to 127.0.0.1 and refuses a non-loopback HOST unless ALAN_AUTH_DISABLED=false and ALAN_ALLOW_REMOTE=true. main.py:86-95 re-checks at startup. The project's .env has auth disabled, ALLOW_REMOTE not true and no HOST. So the scenario needs HOST plus two settings changed, plus JWT_SECRET and an admin account.
- Alan: run.sh:55 hard-codes --host 127.0.0.1 and how_to_run.md:103 gives the same for Windows. The page is not reachable from another computer at all, so the mic dead end cannot occur via the documented start. Alan's gap is different: no LAN option exists, and it has no bind-safety check (no security.py) while auth is off by default.

3. Mitigation: none. how_to_run.md and README in both projects mention only localhost/127.0.0.1. The only remote-related doc line is the Alan_tech troubleshooting row "Refuses to listen on a non-loopback address". No HTTPS, certificate or Chrome-flag guidance exists. uvicorn in the venv supports --ssl-keyfile/--ssl-certfile, but run.sh never passes them.

4. Severity: the audit brief names "another computer on the same LAN over http" as one of the two candidate placements. For that placement the interview cannot start, deterministically, with a cryptic message. Because it needs non-default settings and fails before the interview (no lost answer, visible the first time anyone opens the candidate link from a LAN machine), high rather than blocker is right. The operator-detection angle is real: the server starts cleanly and the admin UI works from the LAN machine; only the candidate device check fails.

5. Fix: the proposed TLS route works but is heavier than needed. A JS guard only improves the message; it cannot make the mic work. "Turn Permission denied into instructions" is unrelated scope. For Alan, a fix must first add a HOST option together with Alan_tech's bind-safety check, otherwise it exposes an unauthenticated admin API on the LAN.

Inferred, not confirmable from code: that Chrome/Edge leave navigator.mediaDevices undefined on http://<lan-ip> origins, the exact TypeError text, and that a self-signed certificate accepted through the browser warning yields a secure context. The first is long-standing documented browser behaviour.

**Fix (as corrected).** Smallest fix that makes LAN work offline, in order:

1. Docs (both how_to_run.md): add a "Candidate on another computer" section. State that Chrome/Edge only expose the microphone on https or localhost. Give the no-certificate route for a closed LAN: on the candidate computer open chrome://flags/#unsafely-treat-insecure-origin-as-secure (edge://flags in Edge), enter http://<server-ip>:<port>, enable, relaunch. Add a pre-flight step: open the candidate link from that computer and pass the device check before any candidate arrives.

2. Frontend guard (Screens.tsx requestMedia and shareScreen, both projects): before the call, if !window.isSecureContext or !navigator.mediaDevices?.getUserMedia, set a plain message such as "This browser blocks the camera and microphone on this address. Open the interview on the interview computer itself, or ask the organiser to enable this address (see how_to_run.md)". This replaces the raw TypeError text; it does not make the mic work.

3. Optional TLS route (Alan_tech run.sh:79): when two new settings (for example ALAN_SSL_CERTFILE and ALAN_SSL_KEYFILE) are set, append --ssl-certfile/--ssl-keyfile to the uvicorn command, and document creating a self-signed certificate during the one-time online setup. Not required if step 1 is acceptable.

4. Alan only: it has no LAN path at all. If LAN candidates are wanted there, port Alan_tech's HOST handling and bind-safety check (run.sh:21-51, security.py check_bind_host, main.py check_bind_safety) rather than just changing --host, because auth is off by default. Otherwise state in Alan's how_to_run.md that it is same-machine only.

Drop the "Permission denied" rewording from this finding; it is a separate polish item.

### STT-4: The browser's own recogniser is started on every answer even when Whisper transcribes: audio leaves the machine if any internet exists, and short answers can wait 8 s offline

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: S.
- Where: frontend/src/lib/answerCapture.ts:163-204, 126-129, 289-290, 68-70; frontend/src/pages/interview/Room.tsx:191-211, 305-323, 463-469; frontend/src/pages/interview/Screens.tsx:323-333; backend/alan/services/alan/realtime_token_service.py:233; backend/alan/services/alan/constants.py:52-57

**Scenario.** A) The machine has internet at interview time (the setup cable left in, or Wi-Fi on). Every answer and the device-check sentence are streamed to the browser vendor's speech service while the Health page says "on this server (Whisper)". Nothing on screen says so. B) Offline on a LAN where name lookups hang instead of failing. The candidate answers the opening city question with one word; the capture is still waiting for the recogniser and ends after 8 s of silence instead of 2.4 s, before recognition and the model even start.

**Evidence.** AnswerCapture creates and starts SpeechRecognition whenever the browser has it; nothing checks the speech provider, although realtime_token already returns provider "whisper" and Room.tsx never reads it. The project's own documents say Chrome's recognition sends microphone audio to an online service (how_to_run.md section 7.5; docs/local-alan-roadmap.md:64 and 228-232, B11 "Open"). Separately, the capture waits for a recogniser result until it errors or 2 s of voiced sound have passed (126-129); otherwise the turn ends only at endTimeoutMs, which is 8000 on the default patient profile. Inferred: that Chrome and Edge do stream the audio when a connection exists, and how long they take to report "network" when DNS hangs.

**Second reviewer.** The code facts are right; the consequences are narrower and milder than claimed.

**What the code does (confirmed, both projects)**
- `frontend/src/lib/answerCapture.ts:164-204` builds and starts `SpeechRecognition` for every capture whenever the browser exposes it. Nothing gates it on the speech provider.
- `realtime_token_service.py:233` already returns `provider`, and `frontend/src/api/types.ts:252` types it, but `Room.tsx:464-469` reads only `turnDetection` and `continuation`.
- The same class is used for the main answer (`Room.tsx:191`), the "keep listening while Alan thinks" capture (`Room.tsx:305`) and the device-check sentence (`Screens.tsx:323`).
- `answerCapture.ts`, `Screens.tsx`, `realtime_token_service.py` and `constants.py` are byte-identical in Alan_tech. Alan_tech's `Room.tsx` differs only in tech-track additions.

**Scenario A (audio leaves the machine): real, but not an offline-mode failure**
- With no internet, nothing can leave. A needs a live connection during the interview (office Wi-Fi, a cable left in), which is plausible.
- No candidate-visible failure follows; the interview works. It is a silent breach of the "nothing may silently send data" rule.
- That Chrome and Edge actually stream the audio is browser behaviour I could not confirm from code. The project's own documents assert it (`how_to_run.md:391`).
- It is not in `toDo.md` or the "verified" paragraph. `docs/local-alan-roadmap.md:64` lists it as B11, "Medium (privacy)", Open.
- The roadmap's planned fix (lines 230-231) keeps browser recognition for live captions, so that fix would not stop the audio leaving.
- `how_to_run.md:391-392` and `529-530` imply that Whisper as default keeps audio local. That is misleading, and the operator has no screen that shows otherwise.

**Scenario B (8 s wait): mechanism confirmed, but narrow**
- `recognizerActive` (126-129) stays true until the recogniser errors or 2 s of voiced sound accumulate. `evaluateEnd` (289-290) then falls through to `endTimeoutMs`.
- Under the default `patient` profile (`config.py:194`, `constants.py:52-57`) that is 8000 ms against a 2400 ms eager end, so 5.6 s extra.
- Limit 1: it only bites if the recogniser neither errors nor returns. With no network at all, Chrome is expected to report "network" at once, which sets `recognizerBroken` (186). The slow-DNS case is inferred, not confirmed.
- Limit 2: it only affects answers with under 2 s of voiced time. Because `voicedMs` resets on every dip below threshold (262-268), that covers roughly the first 3 s of normal speech.
- Limit 3: 5.6 s extra is under the 10 s bar for high.
- Limit 4: the candidate has a "Done answering" button (`Room.tsx:614`).
- The authors already wrote the 2 s fallback for exactly this case (file header, lines 17-22). The gap is the residue of that fallback, not an unhandled case.

**Severity**
Medium. Neither half produces a lost answer, a dead end or a stall over 10 s. A is an undetectable privacy leak only when online; B is a conditional delay of about 5.6 s on short answers.

**The proposed fix**
It works for both halves: with `recognition` null, `recognizerActive` is false and the eager end runs on microphone level from the first frame. It has two side effects the reviewer did not mention; both are in the corrected fix.

**Fix (as corrected).** A small frontend-only change, the same in both projects:

1. **`answerCapture.ts`:** add `browserRecognizer?: boolean` to `opts` (default true) and wrap the block at 164-204 in `if (SR && this.opts.browserRecognizer !== false)`. Nothing else in the class changes; `recognizerActive` is already false when `recognition` is null, so the eager end runs on microphone level.

2. **`Room.tsx` boot (464-469):** store `tok.provider` in a ref and pass `browserRecognizer: provider !== 'whisper'` to both `AnswerCapture` constructions (191 and 305). If the token call fails, keep today's behaviour (recogniser on), so browser-only mode never ends up with no transcript.

3. **`Screens.tsx` device check (323):** the provider is not known before the first speech check. Either add `sttProvider` to a response the flow already has before the device check, or run the first test as today and reuse `speech.result.provider` for retries. The first option is cleaner.

4. **Side effects to handle in the same change:**
   - `result.transcript` becomes empty under Whisper, so the "Live transcript" card and the "you" history line (`Room.tsx:294-295`, `449`) go blank. Fill the history line from the server's transcript in the utterance response, and reword the card to something like "Listening…" when the server transcribes.
   - The server's fallback to the client transcript when Whisper returns empty or raises (`orchestrator_service.py:719-726`) loses its input. That fallback only ever worked online, so this is acceptable offline, but it should be a conscious choice.

5. **Docs:** until this ships, add one line to `how_to_run.md` section 7.5 saying the browser recogniser still runs for captions under Whisper and sends audio out whenever the machine is online.

Rebuild `frontend/dist` afterwards; the served bundle (`frontend/dist/assets/index-KhTtZNy0.js`) contains the recogniser code.

### STT-5: A microphone that disconnects or mutes mid-interview has no recovery: silent turns, 90 s waits, and a reload abandons the session

- Verdict: confirmed, narrowed. Severity: high (reported as high). Projects: both. Size: M.
- Where: frontend/src/pages/interview/Room.tsx:126, 41, 271-276; frontend/src/lib/answerCapture.ts:146-161, 280-286; frontend/src/pages/interview/integrity.ts:189-201; frontend/src/pages/interview/InterviewFlow.tsx:97-107, 167-182; backend/alan/services/alan/orchestrator_service.py:1377-1437

**Scenario.** Default settings. A USB or Bluetooth headset drops out at question 6. The candidate sees a small blue note and nothing else. Alan waits 90 s, says "I didn't catch that clearly" and repeats the question, twice, then moves on, for every remaining question. Reconnecting the headset does not help because the room keeps the dead track. Reloading the page ends the interview as abandoned.

**Evidence.** The room builds its microphone stream once (Room.tsx:126). Neither Room.tsx nor answerCapture.ts listens for the track ending or muting; integrity.ts only reports a proctoring event and sets the note "Your microphone stopped — this was recorded." With no detected speech the only exit from a capture is the 90 s no-speech timeout (answerCapture.ts:280-286), which submits a silent or empty answer. There is no control to re-acquire a microphone. Leaving the page fires the pagehide beacon, which abandons an in-progress session (InterviewFlow.tsx:173-175, leave_interview). Inferred: that the browser ends the track and delivers silence when the device is unplugged.

**Second reviewer.** The core claim holds in both projects: once the microphone track dies in the room there is no way to get a working microphone back, and the natural reaction (reload) abandons the session. Three details are overstated.

What I confirmed by reading the code:
- The room takes the audio tracks once (Alan Room.tsx:126, Alan_tech Room.tsx:148) and every AnswerCapture is built from that same ref (Room.tsx:192, 306). Nothing in Room.tsx or answerCapture.ts looks at track readyState, 'ended' or 'mute', and there is no getUserMedia call outside the device check (Screens.tsx:342).
- The only listener is the proctoring one (integrity.ts:190-201), which posts an event and sets the note "Your microphone stopped — this was recorded." (InterviewFlow.tsx:104).
- With no detected speech, the capture ends only via the 90 s no-speech timer (answerCapture.ts:280-286, Room.tsx:41, 201), which submits the turn.
- The server treats an empty transcript as silence: "I didn't catch that clearly. <question>" on the first and second silent turn, and the stage is skipped on the third (brain_orchestrator.py:261, 272, 716-780). The opening stage re-asks once.
- Reload fires pagehide, which posts /leave (InterviewFlow.tsx:173-175), and leave_interview moves an in_progress session to abandoned (orchestrator_service.py:1377-1437). Abandoned is terminal (session_service.py:108), so create_session starts a brand-new session rather than resuming (session_service.py:282-283).

Where it is narrower or milder than claimed:
- 90 s is not the only exit. "Done answering" and "Repeat question" are shown throughout listening (Room.tsx:604-630). The candidate is not forced to wait, but neither button lets them give an audible answer.
- The mute half mostly self-recovers. A muted track stays live, so unmuting restores capture on the next sample with no code change. Only a track that has ended (device removed) is unrecoverable.
- The candidate is not left with "nothing else": the note is a full-width alert that names the microphone (Room.tsx:572), and the level bar stays flat. It gives no instruction, and a later proctoring event overwrites it.
- It needs a hardware event mid-interview. A candidate on a built-in or wired microphone that stays connected never reaches it.

Still inferred, not confirmed from code: that Chrome/Edge end the track when a USB or Bluetooth device is removed rather than rebinding to the new default device, and that MediaRecorder.start() on an ended track throws or yields an empty blob (either way the result is an empty transcript).

Severity stays high for the disconnect case: the rest of the interview yields skipped stages, there is no in-session workaround for candidate or operator, and the one thing a candidate will try (reload) throws away the session.

**Fix (as corrected).** Keep it inside Room.tsx (same change in both projects); answerCapture.ts and the backend need no change.

1. Add an 'ended' listener on micStream.current's audio track, and check readyState === 'live' at the top of startListening.
2. When the track is dead: cancel the open capture without submitting (if it already has speech, submit that partial answer first), stop playback, and switch to a blocking state with the message "Your microphone was disconnected. Reconnect it and press Continue".
3. On Continue: call navigator.mediaDevices.getUserMedia with the same audio constraints as Screens.tsx:344, set micStream.current = new MediaStream(newStream.getAudioTracks()), re-attach the listener, and call startListening() on the same currentTurn. The existing retry() path at Room.tsx:451-452 already does this last step. Because micStream is a ref read at each AnswerCapture construction, nothing else needs swapping. If getUserMedia fails, stay on the blocking message and show the error.
4. In onNoSpeech, do not submit when the track is not live, so a dead microphone can never feed the silence ladder.
5. Stop the replacement track on unmount.

Do not block on 'mute': a muted live track recovers by itself. At most show a hint such as "Your microphone looks muted".

Known limit of this fix: the full-session recording (integrity.ts:270-274) keeps recording the original stream, so its audio stays silent after the swap. That recording is best-effort; the per-answer audio and transcripts are unaffected.

Leave the pagehide abandon behaviour alone here. Changing it would let reload resume an in_progress session, but that is a separate and riskier change.

### STT-8: If the candidate is already talking when listening starts, speech is never detected: about 77 s of dead air in Alan, discarded speech in Alan_tech's coding phase

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: frontend/src/lib/answerCapture.ts:246-254 (floor = median of the first 24 samples, no upper bound), 257 (threshold), 280-287 (no speech start means only the timeout ends the turn); frontend/src/pages/interview/Room.tsx:41 and 205-209; Alan_tech/frontend/src/pages/interview/Room.tsx:221, 240-246, 527-531, 570, 747

**Scenario.** Default settings. The candidate starts "Yes, so…" as Alan's last word ends. The level bar moves and the tag says Listening, but after they finish nothing happens for over a minute unless they find "Done answering". If they talk past 90 s they are cut off mid-sentence, the follow-on listener miscalibrates the same way, and Alan talks over them. In Alan_tech's coding phase what they say is never sent, the server believes they are silent, and the audio is thrown away at the next hint or time check.

**Evidence.** I ported onRms and evaluateEnd to Python and ran them over a 13 s spoken clip at three loudness levels. When speech begins 0.3 s or more after the capture starts, the turn ends 2.2 s after the last word. When it begins within 0.1 s, the calibrated floor becomes 0.05-0.19, the threshold 0.16-0.64, speech is never registered, and the turn ends only at the 90 s no-speech timeout, 77 s after the last word. In Alan_tech's coding and testing phases there is no timeout (240-246), "Done answering" is hidden (747), and a server interjection cancels a capture that has not registered speech (527-531, 570). The mechanism is fixed by the code; how often real candidates start within about 0.2 s, or how much of Alan's voice leaks from loudspeakers into the first samples, is inferred.

**Second reviewer.** The mechanism is real, identical in both projects, and present in the built bundles the backend serves. I reproduced it with my own port of onRms/evaluateEnd.

What the code does:
- frontend/src/lib/answerCapture.ts:247-253 sets noiseFloor to the median of the first 24 level samples, with a lower bound (0.004) and no upper bound.
- Line 257 sets the voice threshold to 3.4x that floor at the default startThreshold 0.8.
- Lines 280-287: while speechStartedAt is null, evaluateEnd only checks the no-speech timeout, so the 2.24 s end-of-turn rule can never fire.
- The only other path that marks speech is the browser recognizer (line 180). Offline it is dead by the file's own account (lines 17-22), so nothing rescues the turn in offline mode.

Reachability with defaults:
- Room.tsx:248-256 starts the capture the moment the speech-synthesis promise resolves. There is no barge-in handling and no settle delay.
- A candidate who talks over Alan's last words, answers "Yes"/"Sure, so..." at once, or clicks "Skip to answer" and speaks is voicing during the calibration window.
- Alan_tech adds an HTTP round trip (`await refreshTech()`, Room.tsx:293 and 459) before startListening, which widens the window.
- Every capture creates a fresh AnswerCapture, so nothing is carried over from a quiet moment.

Alan consequences:
- Room.tsx:205-209 gives 90 s before onNoSpeech submits. The audio is still recorded and sent, so an answer under 90 s is not lost.
- The dead air lasts until the candidate presses "Done answering" or the 90 s mark; 77 s is the worst case.
- For an answer longer than 90 s, the turn is cut mid-sentence. The continuation capture (Room.tsx:305-327) starts while they are still talking and miscalibrates the same way. `resumed` stays false, the capture is cancelled at 376, and the next question plays over the candidate.

Alan_tech coding/testing consequences:
- No timeout in quiet phases (Room.tsx:240-246) and "Done answering" is hidden (747).
- The tick reports speaking=false (562) and any policy turn cancels the capture because hasSpeech is false (527-535, 570). cancel() discards the recording.
- backend/alan/tech/policy.py confirms time checks, hints and the 3-minute idle check fire in the code and test phases.

Narrowing:
- The trigger window is tight: voicing must fill at least 12 of the first 24 frames. In my run that meant speech starting within about 0.15 s of capture start on a 60 Hz display and about 0.05 s at 120 Hz.
- How often real candidates hit that window is inferred, as the reviewer said. Talking over the end of the question is the robust trigger and needs no precise timing.

Not in toDo.md or the "not verified" section of how_to_run.md of either project. Severity stays high by the definitions: a stall over 10 s in a plausible situation in Alan (it would be medium on its own given the manual button), and silently discarded speech with no workaround in Alan_tech quiet phases.

**Fix (as corrected).** In frontend/src/lib/answerCapture.ts (shared by both projects):

1. Let the floor recover downward after calibration. In onRms, when rms is below noiseFloor, pull the floor toward it (for example noiseFloor = max(0.004, 0.8*noiseFloor + 0.2*rms)). Speech always has gaps between words, so a floor set by speech falls back to room level within about a second and the normal onset rule then fires. This is the piece that fixes the bug.

2. Seed each new capture from the last floor measured in the session (a module-level value), using min(new median, about 2x the previous floor). The follow-on capture during "thinking" and captures restarted mid-speech then do not depend on a quiet first 400 ms.

3. Optionally clamp the calibrated floor (about 0.03) as a safety net. A cap alone is not enough: at low microphone gain the speech median in my run was 0.033, and a hard cap misbehaves in a genuinely noisy room.

The reviewer's "low percentile" does not help when the candidate talks through the whole window, because every sample is then speech. Their "sustained level above the floor counts as speech" backstop cannot fire when the floor is the speech level.

In Alan_tech/frontend/src/pages/interview/Room.tsx:
- Drop the `!tech.current.quiet` condition at line 747 so a manual send exists in the coding and testing phases.
- In interjectTurn (527-535), do not silently discard a long capture; cancelling only when the level never rose is the smaller change.

Rebuild frontend/dist in both projects afterwards.

### STT-6: "Kept talking" rollback is committed before the new evaluation; if that evaluation fails, the first half of the answer is gone

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: backend/alan/services/alan/orchestrator_service.py:746-776 (rollback, then advance), 897-923 (deletes committed), 844-859 (retry finds nothing to merge); backend/alan/services/alan/answer_continuation.py:176-185; frontend/src/pages/interview/Room.tsx:339-350

**Scenario.** The candidate pauses 2.4 s mid-answer, Alan starts thinking, the candidate carries on. The merged evaluation hits a model timeout or a busy lane. The room retries 5 s later and succeeds, but Alan evaluates and stores only the second half. If the "continuation" was just a cough (see STT-7), the stored answer is empty and Alan says "I didn't catch that clearly" and asks the question again.

**Evidence.** Reproduced in both projects with the scenario harness on scratch databases. Submit "FIRST HALF…"; submit a continuation while the model call fails (503). After that the session holds only the question: the first-half turn and its follow-up are deleted. The room's automatic retry sends the same continuation; the server finds no previous answer, so supersededPreviousAnswer is False and the brain evaluated only 'second half'. The first half survives only in the audit log entry and as an unlinked audio file.

**Second reviewer.** Real in both projects. I read the code and re-ran the scenario on scratch databases (script: /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit/stt6_verify.py).

- **Code:** `submit_utterance` calls `_supersede_previous_answer` (orchestrator_service.py:746-751), which deletes the half-answer turn, its evaluation, its snapshot and the generated question, and restores the state in its own committed transaction (897-923). Only then does it call `_advance_turn` (766). The failure handler there (1224-1234) re-raises and restores nothing.
- **Retry:** the room re-sends the same payload, including `supersedes`, both on the automatic 503 retry (Room.tsx:340-349) and on the manual Retry button (445-451). The server then finds no answer at sequence+1 (answer_continuation.py:176-185), returns None, and advances on the continuation text alone.
- **Reproduced:** after a failed continuation the session held only the question, at stage 0. The retry returned `supersededPreviousAnswer=False` with transcript `'second half'`. The audit log showed `turn.answer_continued` then `turn.continuation_not_applied`. Same result in Alan and Alan_tech.
- **No guard found:** the room's comment "Nothing was stored for this answer, so send it again" (Room.tsx:341-342) is false for a continuation. how_to_run.md and toDo.md do not mention it.
- **Cough sub-case:** an empty stored answer followed by "I didn't catch that clearly." (brain_orchestrator.py:272) fits the code but depends on Whisper returning nothing for the noise; that part is inferred.

Medium is right. It needs two things at once: a continuation, and a model call that fails after its own retries and fallback, or any other exception in the advance. The loss is half an answer, and the text survives in the audit entry. Not in toDo.md.

**Fix (as corrected).** Smallest: in `_supersede_previous_answer`, when the plan fails only because no answer is recorded for that question, read the latest `turn.answer_continued` audit entry for the same session and `interviewerTurnId`. If one exists, return its `previousTranscript` so the retry merges both halves. "Latest" is correct even after repeated continuations, because each rollback logs the full text it deleted. The audit payload has no start time, so the merged turn takes the retry's own timing.

Cleaner alternative: wrap the `_advance_turn` call in `submit_utterance`, and when it raises after a rollback, re-insert the deleted turn, evaluation, snapshot and generated question and put the post-advance state back, so a retry rolls back normally. This needs the evaluation row and the post-advance state captured before the delete.

Also correct the comment at Room.tsx:341-342.

### STT-7: Any 150 ms sound while Alan is thinking discards the ready reply and runs the model a second time

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: frontend/src/pages/interview/Room.tsx:304-328 and 357-374; frontend/src/lib/answerCapture.ts:257-265; backend/alan/services/alan/orchestrator_service.py:746-776; backend/alan/services/alan/answer_continuation.py:124-129

**Scenario.** The candidate finishes an answer and clears their throat while "Alan is thinking…" is shown. The note "Keep going — we'll add this to your previous answer." appears. With the 10 s per turn recorded in toDo section 6, the silence before Alan speaks becomes about 22 s (10 + 2.4 + 10) instead of 10. It also opens the path in STT-6.

**Evidence.** The continuation listener sets "resumed" on the first sound above max(0.015, 3.4 x floor) for 150 ms. The room then drops the reply it receives, waits for 2.4 s of quiet and re-submits with supersedesAnswerToTurnId. The server rolls back and re-advances even when the continuation's own transcript is empty; merge_continuation_transcript's docstring names the "stray noise that transcribed to nothing" case. toDo section 2 lists loudness-based detection, but only as "can hold a turn open". This is materially worse: a finished reply is thrown away and a second full model call is made. That a cough crosses the threshold is inferred.

**Second reviewer.** The code does what is claimed, in both projects.

- **Trigger:** the continuation listener starts as soon as the answer is submitted (Alan Room.tsx:304-328; Alan_tech 340-365). `onSpeechStart` fires after 150 ms continuously above `max(0.015, 3.4 x floor)` (answerCapture.ts:257-265; `startThreshold` is 0.8 in the default balanced profile). It sets `resumed` and shows "Keep going — we'll add this to your previous answer."
- **Effect:** when the reply arrives it is dropped and the continuation is re-submitted with `supersedes` (Room.tsx:357-374). There is no check of how much sound was heard or whether anything was transcribed.
- **Server:** it rolls back and re-advances with no empty-transcript guard (orchestrator_service.py:746-776). On a scratch database, an empty continuation gave `supersededPreviousAnswer=True`, an unchanged transcript and one more brain call.
- **Default:** continuation is on unless `ALAN_ANSWER_CONTINUATION` is set to off (realtime_token_service.py:156-167).

Two corrections:
- **Timing:** the continuation's 2.2 s quiet wait usually overlaps the first model call, so the added silence is about one extra recognition plus model call (roughly 20 s total at 10 s per turn, not 22). On a faster model it is a few seconds.
- **Other cost:** if the browser recogniser is present and silent but has not reported an error, the continuation waits for the 5.6 s hard end (answerCapture.ts:126-129, 289-290).

That a cough or throat-clear holds the level above threshold for 150 ms is inferred browser and microphone behaviour.

toDo.md section 2 lists loudness-based detection only as "can hold a turn open". A discarded reply and a second model call are not listed, so this is a new consequence of a known cause. Medium stands, because the extra delay depends on unmeasured model speed. It also opens STT-6.

**Fix (as corrected).** Client only, no server change. The room already holds the first reply.

- Expose `voicedMs` from `AnswerCapture`.
- In the continuation branch (Room.tsx:357), after `cont.stop()`, if the continuation heard less than about 0.5 s of voiced sound, do not re-submit; fall through and present the reply already received.
- Show the "Keep going" note and switch phase only once that threshold is reached, for example by checking `voicedMs` in `onLevel`, not on the first 150 ms.
- If the continuation capture auto-ends below the threshold, restart it. Otherwise its already-resolved end would cut off real speech that starts later.

Optional server guard: when a continuation's own transcript is empty, skip the rollback. Returning the stored next question from the server is riskier, because the complete and wait flags of that turn would have to be rebuilt; the client-side fall-through avoids that.

### STT-9: Offline the candidate gets no sign of being heard: the transcript panel says "Start speaking when you are ready…" throughout, and their answers never appear in Conversation

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/Room.tsx:294-296, 641-651; Alan_tech/frontend/src/pages/interview/Room.tsx:333-334, 871-877; backend/alan/api/alan_sessions.py:748-751

**Scenario.** Default offline setup. During every answer the "Live transcript" card keeps showing "Start speaking when you are ready…" while the candidate is mid-sentence, and the Conversation panel lists only Alan's lines. A candidate reasonably concludes they are not being heard, stops, repeats themselves or raises their voice. When recognition really does fail (STT-2), nothing on screen looks different.

**Evidence.** The live transcript and the "You" entries in Conversation are filled only from the browser recogniser's text (p.result.transcript). The server returns the Whisper transcript in the utterance response (alan_sessions.py:750), but Room.tsx never reads res.transcript (searched in both projects). Offline the browser recogniser produces nothing, which is the project's own premise.

**Second reviewer.** The mechanics are confirmed in both projects.

- **Live transcript:** `finalText` and `interim` are set only from the browser recogniser's `onTranscript` (Alan Room.tsx:195-198, 315-318). Offline, the card therefore shows "Start speaking when you are ready…" for the whole of every answer (Alan 641-651; Alan_tech 871-880).
- **Conversation:** a "You" line is added only when `p.result.transcript` is non-empty (Alan 294-296; Alan_tech 333-334), and that is the browser text.
- **Unused server text:** the server returns the Whisper transcript (alan_sessions.py:748-751; types.ts:147). No code in either Room.tsx reads `res.transcript`.
- **Served build:** the built bundle contains the same string, so this is what candidates get.

The claim "no sign of being heard" is overstated:
- The same card has a live level bar that turns green above 0.08 (Room.tsx:653-658).
- The header shows a green "Listening…" tag (Room.tsx:520-521).
- The device check's speech test has already shown the candidate their recognised words (how_to_run.md:531-534).

So the gap is a wrong on-screen instruction and a Conversation panel with only Alan's lines, on every turn in the default offline setup. That candidates stop or repeat themselves because of it is inferred. No answer is lost and nothing stalls. Not in toDo.md. I kept medium as a degraded experience, at the low end.

**Fix (as corrected).** Two small changes in Room.tsx; rebuild the UI in both projects.

1. In `startListening`, pass `onSpeechStart` to set a "heard" flag. When it is set and there is no browser text, show "Hearing you…" in place of "Start speaking when you are ready…". Change the idle text so it does not promise live words when recognition is on the server.
2. On the accepted-reply path in `submitPayload` (after the continuation branch, before `presentTurn`), if no browser "You" line was added and `res.transcript` is non-empty, append it to Conversation. On the `api.turns` fallback, `send` already copies the browser text into `transcript`, so guard against adding it twice.

### STT-10: The speech pre-flight script does nothing on a non-Mac machine: no test clip, and it exits before loading the model

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: backend/scripts/check_speech.py:48-54, 104-110, 116; toDo.md:11; how_to_run.md:404-409

**Scenario.** On the AMD machine (Linux or Windows) the operator runs the documented check before the first interview. It prints one line and exits. They learn nothing about whether Whisper is installed, whether the model is cached, or how fast it is. The first real evidence comes from a candidate's speech test.

**Evidence.** _say_clip returns None unless the platform is macOS with the say command. main() then prints "Pass one or more audio files…" and returns 2 at line 110, before warm_up at line 116, so the model is neither loaded nor checked. Neither project ships an audio file (searched for wav, webm, ogg, mp3, m4a outside data/). toDo.md item 1 tells the operator to run the command with no arguments on the target machine.

**Second reviewer.** The narrow claim is true. With no arguments on Linux or Windows, `_say_clip` returns None (check_speech.py:48-51) and `main` exits 2 at line 110, before `warm_up` at line 116. No audio file ships in either project, and toDo.md:11 gives the no-argument command.

The stated impact is wrong in three ways:
- **Whisper installed:** the script checks this on every platform, before the clip step (check_speech.py:96-98), and prints the install command.
- **Documented:** how_to_run.md:404-405 says "on macOS it speaks its own test clip; elsewhere pass audio files", and the script prints the same instruction.
- **Other checks exist and work on any platform:** how_to_run.md section 9.1 points the operator to them.
  - The Health page speech card shows whether recognition is on this server and whether the model is loaded or failed to load (HealthPage.tsx:163-182; local.py:685-699). Preload is on by default.
  - The device-check speech test runs real Whisper on real microphone audio, returns the latency, and keeps Continue disabled until the sentence is understood (alan_sessions.py:800-856). how_to_run.md section 9 step 2 has the operator do this themselves.

So the operator can find out before a candidate sits down. What is missing is a server-only speed number without a browser on a non-Mac machine, plus a toDo line that contradicts how_to_run. That is polish.

**Fix (as corrected).** - In `check_speech.py`, move the model load (`warm_up` and the status print) above the no-clip exit, so a no-argument run on any platform still reports the model, device, load time or load error before saying a clip is needed.
- Change toDo.md:11 to say that on a non-Mac machine an audio file must be passed (any recording, or `data/media/<id>/utterances/*` after the first interview), and that the Health page and the device-check speech test are the pre-interview checks there.
- Shipping a short test clip is optional.

### STT-11: Alan_tech coding phase: one recording stays open with no limit, so the first sentence after a long quiet stretch uploads the whole stretch

- Verdict: not double-checked. Severity: low (reported as low). Projects: Alan_tech. Size: S.
- Where: Alan_tech/frontend/src/pages/interview/Room.tsx:221, 240-246; frontend/src/lib/answerCapture.ts:155-158; backend/alan/services/alan/orchestrator_service.py:784-786

**Scenario.** A candidate codes silently for 20-30 minutes, then asks a question aloud. The browser uploads the entire stretch, the reply takes about 3-4 s longer than normal, and a 10-16 MB audio file is saved for a one-sentence turn. It works, but slower and with more disk use than needed.

**Evidence.** In quiet phases noSpeechTimeoutMs is undefined, so the capture keeps recording until speech is detected and then 2.4 s of quiet, or until a server interjection cancels it. Measured with the real model on synthetic "typing then one 13 s sentence" clips: 5 min gave a 3.7 MB request and 1.3 s recognition; 20 min gave 14 MB and 3.6 s; 30 min gave 21 MB and 5.2 s, against 0.9 s for the sentence alone. The whole recording is also stored as that turn's audio file.

**Proposed fix.** While no speech has been detected, restart the recorder every minute or so and keep only the last few seconds as lead-in, so a turn's upload is the speech plus a short lead-in.

## Alan's voice and the interview room

Area UX (Alan's voice and the interview room). Verdict: not air tight. 16 gaps confirmed by reading the code; 3 of them reproduced against a scratch database with the real service code (no project file was touched, no server started, no network used).

Most serious:
- UX-01 (blocker, LAN mode only): a candidate on another computer cannot get camera, microphone or screen share over plain HTTP; Alan's run.sh also listens on 127.0.0.1 only. Same-machine use is not affected.
- UX-02 and UX-03 (high, Alan only, reproduced): resuming an in-progress interview fails, and "give me a moment" followed by any silent stretch makes the next answer fail for good with a raw SQL error. Alan_tech already has both fixes; they were never ported to Alan.
- UX-04 (high, both): nothing checks that Alan's voice actually works. The "I heard it" step is optional, and in the room a silent speech engine costs 12 to 42 seconds per question with the microphone closed.
- UX-05 (high, both): the browser's own speech recognition is started for every answer even when Whisper does the transcription, so the candidate's voice goes to an online service whenever the computer has internet.

The rest are medium or low: no ceiling on "Alan is thinking", Retry that can attach an answer to an unheard question, no visible transcript offline, reload ending the interview, noise during thinking doubling the wait, no microphone recovery, the session video stored as unlinked fragments, one-shot noise calibration, raw error text and dead-end screens.

Limits of this audit: browser behaviour (speech engine events, secure-context rules, recognition service) could not be executed and is marked "inferred" where a finding rests on it. The Alan_tech coding workspace (TechWorkspace.tsx), plan generation and scoring were not examined. One read-only lookup in the vetting_engine folder was attempted to compare with the original code; it was refused and not retried, so no comparison with the original was made.

Scratch repro scripts (outside both projects): /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit/ux_resume_repro.py, /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit/ux_hold_repro.py, /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit/ux_recording_repro.py

### Checked and found sound

- Alan/frontend/dist: built 28 Nov 00:40, no file under frontend/src is newer; the bundle (dist/assets/index-KhTtZNy0.js) and index.html load no web fonts, CDN scripts or other external hosts (only link strings such as w3.org namespaces)
- Alan_tech/frontend/dist: same check; the MediaPipe face model and wasm are bundled under dist/models and referenced by local paths (src/lib/faceTracker.ts:28-29), so the face tracker does not need the internet
- frontend/src/lib/tts.ts:68-72: an installed English voice is always preferred; a network voice is used only when the device has no installed English voice
- frontend/src/lib/tts.ts:48-50,81-93 with data/alan.db (read-only): the 33 recorded questions average 147 characters, longest 276, so each fits in one utterance for an installed voice (600-character chunks); network voices get 220-character chunks
- Text shown equals text spoken: Room.tsx:581 renders turn.contentText and tts.ts:169-170 speaks the same string; with the default ALAN_TTS_PROVIDER=browser the server returns no audio URL (orchestrator_service.py:1512-1513), so no audio fetch is attempted
- A failed evaluation stores nothing for that answer (orchestrator_service.py:1224-1234); the room keeps the recorded answer in memory, re-sends it after 5 s and 30 s on a 503 (Room.tsx:48,339-349) and offers Retry with the same payload on other errors (Room.tsx:177,445-450)
- A continuation that transcribes to nothing does not erase the earlier half of the answer (answer_continuation.py:124-129)
- Server transcript is preferred, and an empty server transcript never overrides a non-empty browser one (orchestrator_service.py:720-726)
- Device check speech test goes through the same server recognition as the interview and blocks Continue until understood, with an explicit escape after two failures so it is not a dead end (Screens.tsx:291-337,594,615-627; alan_sessions.py:783-857)
- frontend/src/lib/answerCapture.ts:126-129,183-187: the end-of-answer rule stops waiting for the browser recognizer after a fatal recognizer error or 2 s of voiced audio with no result
- frontend/src/lib/answerCapture.ts:235-236,275-278: end-of-answer evaluation keeps sampling the microphone on a timer when animation frames stop (hidden tab)
- Candidate controls exist in the standard room layout: Skip to answer (Room.tsx:617-624), Repeat question (626-630), Done answering (604-616), I wasn't finished (631-637), Leave with confirmation (685-698)
- Ready screen: Start is disabled until the plan is ready, and a failed /start leaves the button usable (Screens.tsx:663; InterviewFlow.tsx:321-336)
- Ending: the closing turn is spoken before the room finishes (Room.tsx:252-255); completing has a Retry and tolerates an already-completed session; feedback can be skipped (InterviewFlow.tsx:339-362,529-532)
- Server does not abandon a paused or slept interview quickly: the stale-session sweeper threshold is 24 hours (abandon_stale_sessions_service.py:30)
- Alan_tech, default improved mode: resume after a device-check re-run and an answer after a hold both work (reproduced on a scratch DB; Alan_tech session_service.py:660-680, orchestrator_service.py:1084-1092)
- Alan_tech filler speech: the 'wasn't finished' listener is cancelled while the filler is spoken, so Alan's own voice is not taken as the candidate resuming (Alan_tech Room.tsx:376-386)
- Whisper is called with vad_filter=True (speech_to_text_service.py:257), so a silent submission should come back as empty text rather than invented words (read only, not run)

### UX-01: From another computer on the LAN the device check is a dead end: camera, microphone and screen share need HTTPS

- Verdict: confirmed, narrowed. Severity: high (reported as blocker). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/Screens.tsx:339-352,385-404; Alan/run.sh:55; Alan_tech/run.sh:34-48,79

**Scenario.** The operator serves on the LAN (Alan_tech: HOST=<lan-ip> with ALAN_ALLOW_REMOTE=true; Alan: uvicorn started by hand with --host 0.0.0.0). The candidate opens http://<lan-ip>:PORT on another computer, passes Meet Alan, waits for the plan, gives consent, and the device check then shows "Camera / microphone unavailable: Cannot read properties of undefined (reading 'getUserMedia')". Retry repeats it and Continue never enables. The interview cannot start. Use on the server machine itself (127.0.0.1) is not affected.

**Evidence.** Screens.tsx:342 calls navigator.mediaDevices.getUserMedia and :388 getDisplayMedia with no secure-context check; the catch at :350 shows the raw exception text and Continue stays disabled while there is no stream (:594). The server is plain HTTP only. Alan run.sh:55 hard-codes --host 127.0.0.1, so it does not listen on the LAN at all. Alan_tech run.sh:79 can bind another address when ALAN_ALLOW_REMOTE=true and auth is on, but still over HTTP. Neither project has a TLS option, and neither how_to_run.md mentions HTTPS or secure origins. Inferred part: Chrome and Edge expose navigator.mediaDevices only on https or localhost, so on http://<lan-ip> it is undefined.

**Second reviewer.** The code does what is claimed, but the scenario needs non-default settings in both projects and the limitation is already stated in one project doc, so it is not a blocker for the default (same-machine) setup.

**What is confirmed**
- `Screens.tsx:342` calls `navigator.mediaDevices.getUserMedia` and `:388` calls `getDisplayMedia` with no `isSecureContext` or `navigator.mediaDevices` check. No such check exists anywhere in either frontend.
- The catch at `:350` puts the raw exception message into the "Retry" alert (`:429-436`), and Continue is disabled while there is no stream (`:594`).
- The device check comes after session creation, the plan wait and consent (`InterviewFlow.tsx:220/254/276`), so the candidate reaches the dead end late.
- `Screens.tsx` is identical in both projects.
- Neither `run.sh` has any TLS option; uvicorn is started over plain HTTP.

**What is inferred**
- That Chrome and Edge leave `navigator.mediaDevices` undefined on `http://<lan-ip>` is browser behaviour, not something the code shows. It is long-standing, well-known behaviour, so I accept it.

**Why it is narrower than claimed**
- **Alan:** `run.sh:55` hard-codes `--host 127.0.0.1`, so the launcher never listens on the LAN. The scenario needs a hand-started uvicorn with a different host.
- **Alan_tech:** a LAN bind needs three non-default settings: `HOST=<lan-ip>`, `ALAN_ALLOW_REMOTE=true` (default false) and `ALAN_AUTH_DISABLED=false` (default true). `run.sh:39-49` and `check_bind_host` in `security.py:46-60` enforce this.
- **Docs:** every URL in both `how_to_run.md` files is `http://127.0.0.1:PORT`. An operator following them never hits this.
- **One claim is wrong:** the reviewer said the secure-origin need is undocumented. `docs/amd-dual-gpu.md` states it in both projects (Alan `:109-111`, Alan_tech `:119-121`), and `how_to_run.md` links that file as background.

**Other secure-context APIs are not a second problem**
- `crypto.subtle` in `lib/media.ts:73,99` is wrapped in try/catch with fallbacks.
- `navigator.clipboard` and the `devicechange` listener use optional chaining.

**Severity**
For the LAN use the audit brief names, the failure is total and nothing in the product explains or fixes it. It is deterministic, so an operator dry run from the second computer would catch it before a candidate does. That makes it high, not blocker.

**Fix (as corrected).** Smallest safe fix, in two parts:

1. **Fail early with a plain message (frontend, both projects).** In `IntroScreen` or `InterviewFlow`, before `createSession`, check `window.isSecureContext && navigator.mediaDevices?.getUserMedia`. If it fails, show: "Camera and microphone are blocked because this page was opened over plain http from another computer. Open it on the server machine at http://127.0.0.1:PORT, or ask the operator to enable HTTPS." Apply the same guard in `requestMedia` and `shareScreen` so the raw TypeError is never shown. This also stops a plan being generated for a session that cannot start.

2. **Document LAN use in both `how_to_run.md` files.** Add a short section and a troubleshooting row with the supported options:
   - Run the candidate browser on the server machine (the default).
   - On the candidate computer, forward the port with `ssh -L PORT:127.0.0.1:PORT user@server` and open `http://127.0.0.1:PORT`. This needs no certificate and no bind change, and works with Alan's hard-coded 127.0.0.1.
   - On the candidate computer, set the Chrome/Edge flag `unsafely-treat-insecure-origin-as-secure` for `http://<lan-ip>:PORT`.

Optional, larger: add `ALAN_SSL_CERTFILE` / `ALAN_SSL_KEYFILE` pass-through to uvicorn in both `run.sh` files, plus `HOST` support in Alan's. A self-signed certificate then has to be trusted on each candidate machine, so the first two documented options are the lower-risk default.

### UX-02: Resuming an in-progress interview fails: the device-check re-run sets the session back to 'ready' and the next answer is refused

- Verdict: confirmed. Severity: high (reported as high). Projects: Alan. Size: S.
- Where: Alan/backend/alan/services/alan/session_service.py:606-612,650-659; Alan/backend/alan/services/alan/orchestrator_service.py:694-695,448-453,546-554; Alan/frontend/src/pages/interview/InterviewFlow.tsx:297-300,504-509

**Scenario.** Default settings. The candidate is mid-interview and one of these happens: the local model is unavailable for about 35 s and the 'Interviewer unavailable' screen appears, the browser or computer crashes, the Back button is pressed (the room was opened by in-app navigation from /start, so no warning and no leave call), or the same link is opened in a second tab. They reopen the link, redo consent and the device check, hear the last question again, answer it, and get 'This interview is no longer in progress: Cannot submit a turn while session is ready'. That answer is lost. A third attempt reaches the Ready screen, where Start first returns a raw database error. In the second-tab case the original tab's interview dies the same way.

**Evidence.** record_device_check uses is_re_run only to skip the transition check; lines 650-659 then write status DEVICE_CHECK and READY unconditionally, although the docstring says the status does not roll back. On resume the UI goes straight to the room (InterviewFlow.tsx:297-300) and submit_utterance refuses with 422 'Cannot submit a turn while session is ready' (orchestrator_service.py:694-695), which the room turns into the 'This interview is no longer in progress' screen (Room.tsx:59-61,172-176). Reproduced on a scratch DB with the real services (ux_resume_repro.py): after consent and device-check re-run the status was 'ready', the next answer raised that 422, and a following /start raised IntegrityError 'UNIQUE constraint failed: alan_interview_turns.session_id, sequence_num' after it had already overwritten started_at. Alan_tech has the fix (its session_service.py:660-680, 'B20') and passed the same script. Existing tests cover a re-run only from 'ready' (tests/scenarios/alan_session_scenarios.py:478-479).

**Second reviewer.** The code does what is claimed, in Alan only, under default settings, and nothing else catches it.

1. Code: in Alan's record_device_check (backend/alan/services/alan/session_service.py:585-660) `is_re_run` only skips assert_transition. For a passing check the function then writes status `device_check` and `ready` unconditionally (lines ~650-659), even when the session was `in_progress`. The comment above says "status doesn't roll back", which is false. record_consent (404-470) correctly keeps the status on re-acknowledgement, so the device check is the only step that rolls it back.

2. Frontend path: createSession returns the existing non-terminal session (session_service.py:~280), InterviewFlow sets `resuming.current = true` for `in_progress` (InterviewFlow.tsx:216, 253), forces consent then device check, and on success goes straight to the room with firstTurn=null (297-300). Room boot calls current_turn, which has no status check (orchestrator_service.py:629-640), so the candidate hears the last question. Their answer hits submit_utterance's `status != in_progress` guard (694-695) and gets 422; Room.tsx isSessionNotInProgress -> onEnded -> "This interview is no longer in progress". The answer is discarded (no retry payload kept on that branch).

3. Reachability with defaults (ALAN_FIDELITY_MODE defaults to improved; Alan has no fidelity gate here at all, so every mode is affected):
 - "Interviewer unavailable" mid-interview: the server leaves the session `in_progress` (orchestrator_service.py:1224-1234 raises 503, no status change); the UI moves to step `unavailable`, which removes the pagehide/leave listener (InterviewFlow.tsx:167-183 is bound to step==='room'), and the screen text says "Please try again later". Trying again is exactly the broken path.
 - Browser/computer crash: no pagehide beacon, session stays in_progress.
 - Back button when the interview was opened from /start: StartInterviewPage.tsx:27 uses react-router navigate(), so Back is an in-app pop with no unload and no leave call. (Opened from the Assignments page it is window.open in a new tab, so Back is not available there.)
 - Second tab: confirmed by the same logic; the first tab's next answer gets the 422.
 A plain reload or tab close is NOT this path: pagehide sends /leave and the session becomes `abandoned`. The reviewer did not claim otherwise.

4. No existing mitigation: toDo.md and how_to_run.md do not mention it; Alan has no test for a re-run from in_progress (tests/scenarios/alan_session_scenarios.py:478-479 covers only `ready`); Alan_tech has the fix (its session_service.py:660-680) and tests/test_gap_b20_resume.py, Alan has neither. The frontend InterviewFlow.tsx is identical in both projects, so the fix is backend-only.

5. Follow-on failure confirmed: once status is `ready` with turns on record, /start resolves mode "fresh" (start_interview_mode.py: any non-in_progress status), overwrites started_at and status, then fails inserting turn #1 on the unique (session_id, sequence_num) constraint -> 500. One detail the reviewer missed: that failed /start leaves status `in_progress`, so pressing Start a second time on the same Ready screen takes the "resume" branch and the interview continues (I ran this: step 8b/8c succeeded). That is an accidental, undiscoverable recovery after two lost attempts and a raw error, with started_at reset, so it does not lower the severity.

Severity high is correct: candidate-visible dead end plus a lost answer in plausible situations (a local-model outage of roughly 35 s, a crash, Back), and the operator cannot detect it beforehand.

**Fix (as corrected).** Minimal, backend-only (no frontend rebuild needed): in Alan/backend/alan/services/alan/session_service.py record_device_check, after the `if len(missing) > 0:` block and before the `session.status = SessionStatus.DEVICE_CHECK.value` write, add an early return for `session.status == SessionStatus.IN_PROGRESS.value`: update device_metadata only, append an audit entry (e.g. session.device_check_rerun), call OrchestratorService.prepare_dyte_meeting inside try/except to re-issue the recording token, and return {session, ready: True, missing: [], dyteAuthToken}. This is the Alan_tech block at its session_service.py:660-680; copy it as is (its `fidelity_mode == "improved"` gate is true by default in Alan too) and copy Alan_tech/backend/tests/test_gap_b20_resume.py alongside it. Optionally add one scenario test: in_progress -> record_consent -> record_device_check -> submit_utterance succeeds.

The second half of the proposed fix (reordering /start to create turn 1 before writing status/started_at) is not needed once the status can no longer fall back to `ready` with turns on record, and reordering the start path carries its own risk. If defence in depth is wanted, the smaller change is in start_interview: look up the latest interviewer turn regardless of status and treat "turn exists" as resume (do not touch started_at, do not insert turn 1).

### UX-03: After 'give me a moment' and a silent stretch, the next answer fails for good with a raw SQL error

- Verdict: confirmed. Severity: high (reported as high). Projects: Alan. Size: S.
- Where: Alan/backend/alan/services/alan/orchestrator_service.py:1069,1179-1208,1250-1256; Alan/backend/alan/services/alan/brain/brain_orchestrator.py:429-445,476-487; Alan/frontend/src/pages/interview/Room.tsx:383-389

**Scenario.** Default settings (ALAN_FIDELITY_MODE=improved does not cover this in Alan). The candidate answers and adds 'give me a moment'; Alan says 'Sure, take your time'. While they think, any sound over the loudness threshold (cough, chair, keyboard) or 300 s of silence submits a turn that transcribes to nothing. When they then speak, the room shows 'Something went wrong' with '(sqlite3.IntegrityError) UNIQUE constraint failed ... [SQL: INSERT INTO alan_interview_turns ...]' and a Retry button that fails the same way every time. The only exit is Leave, which abandons the interview.

**Evidence.** The candidate turn number is always 'last interviewer turn + 1' (orchestrator_service.py:1069). A silent turn during an answer-plus-wait hold stores a candidate turn with no interviewer turn after it (brain_orchestrator.py:434-445; orchestrator 1250-1256) and the room keeps listening (Room.tsx:383-389). The next submission computes the same number and hits the unique key. The recovery branch needs an evaluation row (1182), and both the hold and resume branches return evalRow None (brain_orchestrator.py:444,487), so the error is re-raised and main.py:237-246 sends str(err) to the browser. Nothing is persisted, so Retry repeats it. Reproduced on a scratch DB with the real OrchestratorService and a stand-in brain returning exactly those shapes (ux_hold_repro.py): step 3 raised 'UNIQUE constraint failed: alan_interview_turns.session_id, alan_interview_turns.sequence_num'. Alan_tech numbers from the highest turn (its orchestrator_service.py:1084-1092) and passed. Alan's docs/alan-vetting-vs-local.md:192 lists this as an original quirk 'kept', but it is not in toDo.md, and the 27 Nov change that keeps the room listening after a hold now leads every such hold into it.

**Second reviewer.** The code does what is claimed and I reproduced it independently on a scratch DB with the real OrchestratorService.

1. Numbering: Alan numbers the candidate turn as "last interviewer turn + 1" (orchestrator_service.py:1069). `_find_recent_turns` orders by sequence_num DESC (269-280), so after a silent hold the last interviewer turn is still the "take your time" turn.
2. Hold shape: the silence-hold branch returns nextQuestion None and evalRow None (brain_orchestrator.py:429-445), so the orchestrator inserts a candidate turn with no interviewer turn after it and returns isWait (1247-1257). The API reports completeAvailable=false (api/alan_sessions.py:703,753) and the room keeps listening (Room.tsx:382-389).
3. Failure: the next submission computes the same number and hits the unique key. The only recovery branch requires eval_row not None (1182); the resume branch returns evalRow None (brain_orchestrator.py:476-487), so the IntegrityError is re-raised. `_to_candidate_facing_error` passes it through unchanged (1283-1291), and the catch-all handler sends str(err) to the browser (main.py:237-246).
4. No exit: Room.tsx handleApiError stores the payload and shows "Something went wrong" with the raw text (177-179, 590-601); Retry re-sends the same payload (445-454). The colliding empty turn is persisted, so every later submission fails, including a second silent one and (inferred from the persisted rows) one after a page reload.

Reachable by default: Alan has no fidelity gate on this line, so ALAN_FIDELITY_MODE=improved does not help. Alan_tech has the fix (orchestrator_service.py:1084-1092, 1472-1491) and passed the same repro.

Narrowing that does not change the verdict:
- Only the answer-plus-wait path leads here: the candidate answers and asks to pause in the same utterance and the model returns nextQuestionCategory "yes" with isWait true. The default prompt instructs exactly that (backend/prompts/defaults/m4_evaluator_fast.md:98). The closing-stage variant (brain_orchestrator.py:1133-1149) reaches it too.
- A plain "give me a moment" with no answer takes the meta-hold branch, which always speaks a reply (brain_orchestrator.py:798-917), so alternation holds and that path is safe.
- A noise must stay above the loudness threshold for more than 150 ms to count as speech (answerCapture.ts:257-264), so a cough or chair scrape qualifies but a single key click probably does not. The 300 s no-speech timeout also submits (Room.tsx:44, 205-209; answerCapture.ts:280-285).
- Inferred, not confirmed from code: that the model sets isWait on such an answer, and that Whisper with vad_filter=True (speech_to_text_service.py:257) returns empty text for a cough rather than invented words. If it invents words, the queued question is simply spoken and no error occurs.

Severity stays high: when it fires, the interview dead-ends with a raw SQL error and the only way out is Leave. The situation is plausible because people who ask for a moment often do so to cough, drink or deal with a noise.

Not in toDo.md or how_to_run.md. It is documented as open bug B5, rated High, in Alan/docs/local-alan-roadmap.md:58 and 159-169, and as a "kept" quirk in docs/alan-vetting-vs-local.md:192.

**Fix (as corrected).** Number the candidate turn after the session's highest turn in Alan's `_advance_turn` (orchestrator_service.py:1069); the next interviewer turn already uses candidate_seq + 1.

Do not copy Alan_tech's `_number_from_max_sequence` verbatim: it imports `alan.tech.constants`, which does not exist in Alan (there is no backend/alan/tech), so it would raise ImportError on every turn. Port `_max_sequence_num` as is (`func` is already imported at line 46) and gate only on `get_properties().fidelity_mode == "improved"`. That is the default, and the test suite pins "production" in tests/conftest.py:14, so parity tests are unaffected.

A smaller equivalent: `recent_turns_desc` is already ordered by sequence_num DESC, so `candidate_seq = (recent_turns_desc[0].sequence_num if recent_turns_desc else 0) + 1` needs no extra query.

Then:
- Add a scenario test under improved mode: answer plus wait, silent hold, second silent hold, spoken resume.
- Update docs/alan-vetting-vs-local.md:192 and roadmap entry B5.
- Optional hardening: have the catch-all handler in main.py:237-246 return a generic message instead of str(err), so SQL text never reaches a candidate.

### UX-04: Nothing checks that Alan's voice works; with a silent speech engine every question costs 12 to 42 s with the microphone closed

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/frontend/src/lib/tts.ts:107-125,141-165; Alan/frontend/src/pages/interview/Screens.tsx:406-410,467-490,594; Alan/frontend/src/pages/interview/Room.tsx:227-256,617-624

**Scenario.** A candidate sits at a computer with no installed English voice, for example Chrome on Linux where only the online 'Google' voices exist, with no internet. The device check lets them continue without hearing anything. In the room each question appears as text under 'Alan is speaking' in silence. If they start answering after reading it, the first 12 to 42 seconds are not recorded because listening has not started, and 'Skip to answer' does nothing. If the engine reports an error instead, the microphone opens at once with no explanation. Separately, when the voice works but an end event is lost, the microphone opens about 17 s after Alan stops on an average question.

**Evidence.** Device check: 'Play test' discards the result (Screens.tsx:406-410 is a no-op on done), 'I heard it' is optional (speakerOk is not in the Continue condition at :594), a network voice is a 12px warning line and a device with no voice shows nothing ({voice && ...} at :485). The voice is not sent with the device check (Screens.tsx:601-609), so the operator cannot see it. Room: the microphone opens only after playback resolves (Room.tsx:248-256). Playback resolves on engine events or on a guard of max(4 s, words/2.3 x 1.8 s) + 8 s (tts.ts:117-118): 19 s for the 14-word opening, 27 s for the average recorded question (24 words), 42 s for the longest (44 words). stop() only calls synth.cancel() (tts.ts:161-164), so 'Skip to answer' also depends on an engine event. If an utterance errors, the code advances silently (tts.ts:147-148) and the room shows no notice. The only offline server-side voice is macOS 'say' (text_to_speech_service.py:47-59). Inferred part: how Chrome and Edge behave with no installed voice or a network voice offline (no events, or an immediate error), and that an end event can be lost (the code comment at tts.ts:115 calls it a known Chrome bug).

**Second reviewer.** The code facts are right, but the damaging branch (12-42 s with the microphone closed, Skip dead) is narrower than claimed and rests on browser behaviour the code cannot confirm.

Confirmed by reading the code (identical in Alan and Alan_tech: tts.ts and Screens.tsx are byte-identical; the Room.tsx differences do not touch this path):
- Device check never verifies the voice. "Play test" throws its result away (Screens.tsx:406-410, the setter returns the same value), "I heard it" is not in the Continue condition (Screens.tsx:594), and the voice line is hidden when the browser has no voice at all (Screens.tsx:485). The device-check body carries no voice or speaker field (Screens.tsx:601-609; backend schema alan_sessions.py:119-126).
- In the room the microphone opens only after playback resolves (Room.tsx:248-256). Playback resolves on onend/onerror or on the guard max(4 s, words/2.3 x 1.8 s) + 8 s (tts.ts:117-118). The arithmetic is right: 12 s minimum, 19 s for 14 words, 27 s for 24, 42 s for 44. There is no start watchdog.
- stop() only sets a flag and calls synth.cancel() (tts.ts:161-164); it does not resolve the promise itself.
- An utterance error advances silently and is reported as via 'speech' even when nothing was spoken (tts.ts:124,147-148); the room shows no notice.

Where the claim is weaker than stated:
1. Reachability on the default targets. pickVoice prefers an installed English voice (tts.ts:68-72). Windows 11 (the reference AMD machine) and macOS ship installed English voices, so on those the engine speaks and fires events. The silent-engine case needs a candidate browser with no installed voice, in practice Chrome or Edge on Linux. how_to_run.md does document Linux as a server platform (section 3, "Linux and macOS"), so it is not excluded, but it is not the primary target.
2. The 12-42 s stall requires the engine to fire neither end nor error. Whether an offline network voice does that or errors at once is inferred, and the reviewer says so. If it errors, the microphone opens immediately and the candidate reads the on-screen question: degraded, not a stall and not a lost answer.
3. "Skip to answer does nothing" is not established. In Chrome, cancel() normally delivers an error event to the utterance being spoken, which runs advance -> next -> finish because stopped is true (tts.ts:127-128), and Room.tsx:249-256 then starts listening. So Skip most likely works; only the code-level dependence on an engine event is confirmed.
4. The "lost end event, microphone opens about 17 s late" case rests on a code comment (tts.ts:115) about an old Chrome bug. Nothing in the code shows it happens with an installed voice today. Real as a worst-case bound, unproven as a plausible event.
5. Not in toDo.md or the "verified" section, so it is not a known item. But "the operator cannot see the voice" is only true before the interview: the voice name and installed/network flag are sent per turn once playback has started (Room.tsx:232-246) and shown in how_to_run.md section 9.1. A fully silent engine never sends that row, because of the `if (!at) return`.

What survives: a candidate whose speakers are muted, routed to the wrong output, or whose browser has no offline voice passes the device check unchallenged and gets a text-only interview with no explanation, and neither the candidate nor the operator is told beforehand. On a Linux candidate browser this may additionally cost 12-42 s per question. That is a degraded experience with a manual escape on the default targets (medium). It would be high if Linux candidate machines are intended.

**Fix (as corrected).** Smallest safe set, all in the frontend except one schema addition.

1. tts.ts, stop(): make it finish the playback itself (hoist `finish` so stop can call it after synth.cancel()). This removes any dependence on an engine event for "Skip to answer" and for stopAll. Two lines.

2. tts.ts, start watchdog: if no onstart, onend or onerror arrives within about 4 s of speak(), call synth.cancel(), resolve with via 'none', and have the room show one line, "Alan's voice is not working on this computer - please read the question", before opening the microphone. The reviewer's 2.5 s is too tight (a first SAPI utterance or a network voice can start later). The watchdog must cancel the synth, otherwise late-starting speech would be recorded by the open microphone.

3. tts.ts, on error with realStart === null: resolve with via 'none' instead of 'speech', so the room can show the same notice instead of advancing silently.

4. tts.ts, end guard: time it from onstart and cut the margin from +8 s to about +2-3 s. The estimate already allows 1.8x the reading time.

5. Screens.tsx, device check: use the `started` promise in testSpeaker. If nothing starts within about 4 s, or currentVoice() is null or not local, show an error Alert with the install instruction, not a 12 px line. Gate Continue on "I heard it" OR an explicit "Continue without sound" acknowledgement, mirroring speechSkippable so it is not a dead end.

6. Send voiceName, voiceLocal and speakerConfirmed in the device-check body and add them to SubmitAlanDeviceCheckBody (alan_sessions.py:119-126). The request model uses extra="ignore", so sending them before the schema change is harmless but they would be dropped. Show them on the session page so the operator sees them before the interview starts.

7. how_to_run.md: add that Chrome and Edge on Linux may have no offline voice by default, and that the candidate browser should be on Windows or macOS for offline use until a server-side voice exists. Treat this as inferred until tried on a Linux machine.

Defer the server-side Linux/Windows voice, as the reviewer proposed: it needs a download and a user decision.

### UX-05: The browser's online speech recognition is started for every answer even when Whisper transcribes on the server

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/frontend/src/lib/answerCapture.ts:164-204,126-129,289-290; Alan/frontend/src/pages/interview/Room.tsx:191-213,305-327,463-469; Alan/frontend/src/pages/interview/Screens.tsx:323-336

**Scenario.** Default settings with Whisper installed. If the interview computer has an internet connection at the time, every answer, every pause while Alan thinks and the speech test are streamed to the browser vendor's recognition service while the Health page and device check say recognition is local. On a LAN with no internet, short answers such as the opening 'I'm in Pune' can wait 8 s instead of 2.4 s before Alan reacts.

**Evidence.** AnswerCapture.start() creates and starts webkitSpeechRecognition whenever the browser has it (answerCapture.ts:164-204); there is no option to turn it off. The room builds every capture without knowing the server's provider (Room.tsx:191-213 for answers, 305-327 for the listener that runs while Alan thinks), the device-check speech test does the same (Screens.tsx:323-336), and the room reads only turnDetection and continuation from realtime_token (Room.tsx:463-469); the response model has no provider field (backend/alan/api/schemas/alan_sessions.py:267-275). When Whisper heard the sentence the device check says only 'Recognised on this server' (Screens.tsx:525-528). Second effect, verified in code: while the recognizer has neither produced a result nor reported a fatal error and less than 2 s of voiced audio has accumulated, the turn waits for the hard end (answerCapture.ts:126-129,289-290), which is 8 s on the default 'patient' profile against 2.4 s (constants.py:52-57). Inferred part: that Chrome and Edge send the audio to an online service (how_to_run.md section 7.5 states it), and that on a LAN without internet the recognizer fails slowly rather than at once.

**Second reviewer.** The code does what is claimed, in both projects (answerCapture.ts and Screens.tsx are byte-identical; Alan_tech Room.tsx has the same two call sites at 226 and 344).

1. Recognizer always started. AnswerCapture.start() creates and starts SpeechRecognition/webkitSpeechRecognition whenever the constructor exists (answerCapture.ts:164-204). The constructor's opts take only mimeType, lang and noSpeechTimeoutMs (line 110), so no caller can turn it off. All three callers build it unconditionally: the answer capture (Room.tsx:191), the listener that runs while Alan thinks (Room.tsx:305) and the device-check speech test (Screens.tsx:323).

2. The browser is never told the provider. RealtimeTokenService.mint_token already returns "provider" (realtime_token_service.py:233) and the TypeScript type already declares it (frontend/src/api/types.ts:252). But PostAlanRealtimeTokenResponse has no such field (schemas/alan_sessions.py:267-275) and ResponseModel is extra="ignore" (schemas/_types.py:52), so respond() strips it. Room.tsx:464-469 reads only turnDetection and continuation.

3. Default configuration reaches it. ALAN_STT_PROVIDER defaults to auto (config.py:178, .env.example:46) and faster_whisper is installed in both .venvs, so the provider is whisper while the recognizer still runs.

4. Nothing discloses or guards it. how_to_run.md:39 says "In every mode the browser talks only to Alan"; lines 44-46 and 391-392 present Whisper as the reason audio stays local. The Health page shows "on this server (Whisper)" (HealthPage.tsx:163) and the device check shows "Recognised on this server" (Screens.tsx:525-528). No CSP or Permissions-Policy is set in the backend, and a page policy could not stop the browser's own recognition traffic anyway. Not in toDo.md.

5. That Chrome/Edge stream the microphone to a vendor service is browser behaviour (inferred), but the project's own doc (how_to_run.md:391) and the file header (answerCapture.ts:17) both state it. The code does not set processLocally.

Severity: high stands for the data-leaving part. It is on by default whenever the interview computer has an internet route (the normal office or home LAN), it breaks the explicit offline rule "nothing may silently send data", it contradicts the docs and both status screens, and the operator cannot detect it beforehand.

Corrections to the second (timing) effect, which on its own is medium:
- The mechanism is real: recognizerActive stays true until a fatal error, a result, or 2 s of counted voiced audio (answerCapture.ts:126-129), and evaluateEnd then waits for endTimeoutMs (289-290). That is 8 s on the default patient profile against 2.4 s (constants.py:52-57, config.py:194).
- It is somewhat wider than "very short answers". voicedMs only counts time after 150 ms of continuous above-threshold level and resets on every dip (lines 258-269), so ordinary answers of a few seconds can stay under 2 s.
- Whether it is reached offline depends on the recognizer failing slowly or silently (inferred). With no network interface, Chrome normally reports "network" at once, which sets recognizerBroken and removes the wait. A LAN with no upstream DNS, or Edge, may differ.
- The device-check speech test uses DEFAULT_TURN_DETECTION (balanced), so its hard end is 5.6 s, not 8 s.
- "Done answering" (Room.tsx:614) is a manual workaround.

**Fix (as corrected).** Apply in both projects, then rebuild frontend/dist.

1. Backend, one line: add `provider: Optional[JStr] = None` to PostAlanRealtimeTokenResponse (backend/alan/api/schemas/alan_sessions.py:267). The service already returns it and frontend/src/api/types.ts:252 already declares it.

2. AnswerCapture: add an opts flag such as `browserRecognition?: boolean` and wrap the block at answerCapture.ts:164-204 in it. With recognition null, recognizerActive is already false, so the end of answer runs on microphone level at eagerEndMs (2.4 s). No other logic changes.

3. Room.tsx: store `tok.provider` from realtime_token and pass `browserRecognition: provider !== 'whisper'` at both `new AnswerCapture` sites. Treat a failed token call as "do not start the recognizer" rather than the current default of starting it.

4. Device check: speech_check returns `provider` only after the test, so the check needs it beforehand. Either add the provider to a response the interview flow already loads before the device check, or run the test without the recognizer first and enable it only when the response says provider is not whisper.

5. Follow-on UI changes once the recognizer is off:
   - The "Live transcript" card and the candidate's lines in the history come only from the browser transcript (Room.tsx:294-295, 641-648). Fill the history from the utterance response's `transcript` and relabel or hide the live card.
   - Keep the recognizer when MediaRecorder is unavailable, because the transcript-only route at Room.tsx:271-275 depends on it.

6. Docs: correct how_to_run.md:39 and 44-46 to say when the browser recognizer is used. A docs-only change does not meet the offline rule by itself.

Trade-off to state: with the recognizer off, a Whisper failure or empty result no longer has an online browser transcript as a fallback (orchestrator_service.py:719-724). Offline that fallback never existed.

### UX-06: 'Alan is thinking' has no time limit, no change over time and no way out except Leave

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/Room.tsx:48,339-350,523-524,584-588; Alan/frontend/src/api/client.ts:145-156; Alan/backend/alan/services/alan/brain/brain_llm_client.py:108,123,141,148,190-193; Alan/frontend/src/pages/interview/InterviewFlow.tsx:500-503,546-548

**Scenario.** Default settings. The model server accepts the request but answers slowly (a model reload, GPU contention with another session's scoring; toDo section 6 records 30 to 42 s turns). The candidate sees an unchanged 'Alan is thinking' for up to 2 minutes, then a notice, and in the worst case about 6.5 minutes before 'Interviewer unavailable'. If the server is down outright, that screen appears after about 35 s, shorter than a model reload. From there the only path is to reload and redo consent and the device check, which in Alan runs into UX-02.

**Evidence.** The thinking state is a static tag and one line of text with no elapsed time (Room.tsx:523-524,584-588) and no button. fetch has no timeout or abort (client.ts:145-156). The server allows each live model call 15 s x ALAN_LLM_TIMEOUT_MULTIPLIER (4 in config.py:99 and .env.example:34) = 60 s, with one retry (brain_llm_client.py:190-193), so one answer can wait 120 s for the evaluator and another 120 s if a follow-up is written. Only after a 503 does the room say 'Alan is taking longer than usual', wait 5 s, retry, wait 30 s, retry (Room.tsx:48,339-350). Three such failures stay under the breaker threshold of 5 (config.py:101). The final screen stops the camera and offers no action: 'We're facing a technical issue on our side ... Please try again later' (Screens.tsx:40-41; InterviewFlow.tsx:500-503,546-548). toDo section 2 covers a spoken filler for slow replies, not the missing limit, the missing visual feedback or the dead-end screen.

**Second reviewer.** Code matches. Room.tsx:523-524,584-588 shows only a tag and one line while thinking (the orb does animate via index.css:88-90 and the session clock ticks, so 'no change over time' is slightly overstated, but nothing escalates and there is no button). client.ts:147-153 passes no timeout. brain_llm_client.py:107-108,574,190-193,652 gives each live call 15 s x ALAN_LLM_TIMEOUT_MULTIPLIER (default 4, config.py:99) with one retry, so about 120 s for the evaluator and another 120 s for dynamic_followup (dynamic_followup.py:102-141 re-raises). A 503 is retried after 5 s and 30 s (Room.tsx:48,339-350), then onUnavailable stops the streams and shows a MessageScreen with no 'extra' action (InterviewFlow.tsx:500-503,546-548; Screens.tsx:750-761). Server down outright: connection refused fails in under 1 s per try, so the dead-end appears after about 36 s. Reload from there keeps the session in_progress, and in Alan the device check then rolls it back to 'ready' (session_service.py:603-658), so there is no UI recovery. Narrowing: the 2-minute static wait needs a single model call over 60 s; the recorded slow turns (30-42 s, toDo section 6) finish inside the budget, and the spoken filler for that is already in toDo section 2. Not in toDo: the dead-end screen and missing visual escalation. Medium stands. Two parts of the proposed fix are unsafe: a 30 s budget would turn the recorded 30-42 s reload turns into failures, and a client abort at 75 s followed by a resend would trigger UX-07 because the server keeps processing the first request.

**Fix (as corrected).** Do not shorten the server budget or add a client abort until real timings exist and UX-07 is fixed. (1) In Room.tsx add elapsed notes during 'thinking' (for example after 8 s and 25 s). (2) When the 503 retries are exhausted, stay in the room: set retryPayload and show the existing error state with Retry ('Alan is not responding. Your answer is kept; press Retry or tell the operator') instead of calling onUnavailable; a 503 from _advance_turn means nothing was stored (orchestrator_service.py:1222-1232), so a resend is safe. (3) Optionally add a third retry delay of about 60 s.

### UX-07: Retry after a network error can record the answer against the next question, which the candidate never heard

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/Room.tsx:261-285,165-181,445-454; Alan/backend/alan/services/alan/orchestrator_service.py:1031-1034,1069; Alan/backend/alan/api/schemas/alan_sessions.py:338-347

**Scenario.** A candidate on Wi-Fi from another computer answers question 6. During the 10 s the model takes, the connection drops for a moment; the server finishes and stores question 7, the browser shows 'Something went wrong: Network error: Failed to fetch'. The candidate presses Retry. The answer to question 6 is stored a second time as the answer to question 7, the evaluator judges it against the wrong question, and Alan moves on to question 8. Nothing on screen or in the report marks it.

**Evidence.** The utterance body carries audio and timing but no id of the question being answered (Room.tsx:261-285; schema alan_sessions.py:338-347). The server always attaches a submission to the latest interviewer turn (orchestrator_service.py:1031-1034,1069). On a fetch failure the room keeps the payload and Retry sends it again unchanged (Room.tsx:177,445-450). If the first request was fully processed and only the response was lost, the latest interviewer turn is already the next question, so the same audio is evaluated as its answer and the reply to that is spoken. There is no per-session lock or duplicate check on this path.

**Second reviewer.** Confirmed by reading the path end to end. The utterance body has no id of the question answered (alan_sessions.py schema 338-347; Room.tsx:278-284 sends only audio, timing and an optional supersedes id). submit_utterance and _advance_turn attach to the latest interviewer turn (orchestrator_service.py:1022-1034, candidate_seq at 1069) and there is no lock, idempotency key or timing check (grep for lock/idempot in the route and service finds none). The route is a sync handler, so the server finishes the first request even when the browser connection drops. On any non-503 error the room stores the payload (Room.tsx:177) and Retry resends it unchanged (Room.tsx:445-450). After a lost response the latest interviewer turn is already the next question, so the same audio is stored and evaluated as its answer, the old question's TTS timing is written onto the wrong turn, and the candidate hears the question after that. Reachable by default only when the response is lost, so mainly a LAN/Wi-Fi candidate (not 127.0.0.1); rare but silent and it corrupts the scored transcript. If Retry is pressed while the first request is still running, both advance from the same turn; the second hits uq_turns_session_seq and returns an in-memory question that was never inserted (orchestrator_service.py:1179-1207, 1262-1263). Medium is right.

**Fix (as corrected).** Add an optional answersTurnId to the utterance and turn bodies and send p.answeredTurn.turnId. On the server, if that turn is not the latest interviewer turn and an answer plus a following interviewer turn already exist, return that stored next turn without transcribing or advancing. Add a per-session lock around submit so a concurrent resend waits and then takes the replay branch. A frontend-only partial alternative: before resending after a network error, GET current_turn and, if its turnId differs from the answered turn, present it instead of resending.

### UX-08: Offline, the candidate never sees what Alan heard: the 'Live transcript' card stays empty and the server's transcript is ignored

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/Room.tsx:294-296,641-652; Alan/backend/alan/api/alan_sessions.py:748-751

**Scenario.** Default offline setup. The candidate answers for 40 seconds. The card keeps saying 'Start speaking when you are ready' the whole time, nothing appears, and afterwards the Conversation panel shows only Alan's lines. The only sign of being heard is a thin level bar. A real person will assume the microphone is not working and repeat themselves or stop. With internet, the text shown is the browser's version, not the Whisper text the evaluation used.

**Evidence.** The live text and the 'You' lines in the Conversation panel come only from the browser recognizer (Room.tsx:195-198,294-296). The utterance response includes the transcript the server actually used (alan_sessions.py:748-751), but Room.tsx never reads res.transcript. The module's own comment says the browser recognizer produces nothing offline (answerCapture.ts:17-20). The card is titled 'Live transcript' and says 'Your answer will appear here as you speak' and then 'Start speaking when you are ready' (Room.tsx:641-652).

**Second reviewer.** Confirmed. finalText/interim are set only from AnswerCapture.onTranscript, which fires only from the browser recognizer's onresult (answerCapture.ts:170-181; Room.tsx:195-198,315-318). The 'You' history line uses p.result.transcript, the browser text (Room.tsx:294-296). The server returns the transcript it used (alan_sessions.py:748-751; orchestrator_service.py:822-826) but Room.tsx never reads res.transcript (only nextTurn and completeAvailable, lines 382-399). The project's own docs say Chrome's recognizer needs the internet (how_to_run.md:44-46, 391-392; answerCapture.ts:17-20), so in the default offline setup the card titled 'Live transcript' shows 'Start speaking when you are ready…' for the whole answer (Room.tsx:641-652) and the Conversation panel lists only Alan's lines. No answer is lost and the 'Listening…' tag, level bar and 'Done answering' button still work, so this is a misleading display on every offline turn, not a failure. The claim that candidates will assume a dead microphone is a behavioural guess. Not in toDo or how_to_run. Same code in Alan_tech.

**Fix (as corrected).** In Room.tsx: (1) when the reply arrives and res.transcript is non-empty, add it as the 'You' line (replace the browser line if one was added). (2) While listening with no recognizer text, show a state driven by the level meter, for example 'Listening. Your words will appear after you finish.' and switch to 'Hearing you…' once speech is detected; retitle the card 'Your answer'. No server change needed.

### UX-09: Reloading or closing the tab ends the interview for good, and the Back button leaves the room with no warning

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/InterviewFlow.tsx:166-182; Alan/backend/alan/services/alan/orchestrator_service.py:1377-1437; Alan/backend/alan/services/alan/session_service.py:273-283; Alan/frontend/src/pages/local/StartInterviewPage.tsx:27

**Scenario.** Twenty minutes in, the screen looks stuck (a long 'Alan is thinking', or a silent Alan) and the candidate presses reload and confirms the generic 'Reload site?' dialog. The session is abandoned; reopening the link starts a new interview from the first question after a new planning wait of 1.5 to 4.5 minutes, and the operator has two sessions for one candidate. Or the candidate swipes Back: the room disappears without a prompt, the camera light stays on, and coming back goes through the resume path (broken in Alan, UX-02).

**Evidence.** While the room is open, pagehide posts /leave (InterviewFlow.tsx:173-175), which moves an in_progress session to 'abandoned' (orchestrator_service.py:1397-1437). Abandoned is terminal, so the next visit creates a new session with a new plan (session_service.py:282-283 onward). The only warning is the browser's generic beforeunload dialog (InterviewFlow.tsx:169-172). The Back button is different: from the Start page the interview is opened by in-app navigation (StartInterviewPage.tsx:27), so Back unmounts the room with no dialog and no /leave, and the camera and screen streams are not stopped on unmount (InterviewFlow.tsx:136-142 stops only the screen snapshots).

**Second reviewer.** Confirmed. While step is 'room', pagehide posts /leave with keepalive (InterviewFlow.tsx:167-182; client.ts:301-302) and leave_interview moves in_progress to abandoned (orchestrator_service.py:1377-1437), which is terminal, so create_session makes a new session with a new plan (session_service.py:282-283 onward). The only warning is the generic beforeunload prompt (InterviewFlow.tsx:169-172). This is the ported hosted behaviour (VE-5042) and matches the Leave dialog text, but it makes the server-side 'reload mid-interview' resume support (session_service.py:419-430, 602-612; Alan_tech B20 branch) unreachable by an actual reload. Back: the interview is entered by in-app navigate (StartInterviewPage.tsx:27; App.tsx:42-45), so Back unmounts the flow with no prompt and no /leave; the only unmount cleanup stops screen snapshots (InterviewFlow.tsx:136-142). I also confirmed in code that the session recorder is never stopped on unmount (integrity.ts:270-276 cleanup does not touch uploaderRef), so the camera stays live and 15 s chunks keep uploading. The session stays in_progress; re-entry uses the resume path, which in Alan rolls the session back to 'ready' at the device check (session_service.py:654-658) and then refuses turns. Medium is right. The proposed fix is incomplete for Alan: removing the beacon without first fixing that rollback turns a reload into a different dead end.

**Fix (as corrected).** Order matters. (1) In Alan, make the device-check re-run keep an in_progress session in_progress (port the Alan_tech branch at session_service.py:660-679, unconditionally for local use). (2) Then stop abandoning on pagehide (or gate it on production fidelity mode); keep the Leave button as the only abandon and let the sweeper clear stale sessions. (3) Independently and safe now: on InterviewFlow unmount stop the camera/screen tracks and the recording uploader, and add a history guard in the room that shows the Leave confirmation on Back.

### UX-10: Any sound while Alan is thinking throws away the finished reply and runs the evaluation again

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/Room.tsx:304-328,357-375,436-443,626-630; Alan/backend/alan/services/alan/orchestrator_service.py:746-751,766

**Scenario.** The candidate finishes an answer and coughs, types or moves the chair during the 10 s the model is working. The screen flips back to Listening with 'Keep going, we'll add this to your previous answer'. The reply that was almost ready is dropped and the candidate waits for the silence timer plus a second evaluation, roughly 15 to 25 s more on the 7B baseline. In a room with intermittent noise this repeats on most turns.

**Evidence.** While the answer is being evaluated a second capture listens; its first onSpeechStart (150 ms above the loudness threshold, answerCapture.ts:258-265) sets 'resumed' and switches the screen to Listening with 'Keep going' (Room.tsx:309-314). When the reply arrives and 'resumed' is set, the reply is discarded, the room waits for that capture to end (2.4 to 8 s of quiet), and re-submits with supersedesAnswerToTurnId (Room.tsx:357-375). The server rolls back and evaluates again (orchestrator_service.py:746-751,766), a second full model call, and the new submission starts another listener, so it can repeat. In that state 'Repeat question' is enabled and replayQuestion checks only the phase (Room.tsx:436-443,626-630), so it can replay the old question while a submission is still in flight. The root cause, loudness-only detection, is in toDo section 2; this cost is not described there.

**Second reviewer.** Confirmed. The continuation capture started at submit (Room.tsx:304-328) sets resumed on the first onSpeechStart, which fires after 150 ms above max(0.015, floor x 3.4) (answerCapture.ts:257-265), and flips the screen to Listening with 'Keep going'. When the reply arrives with resumed set it is discarded, the room waits for that capture's auto-end (2.2 s if the recognizer reported an error, otherwise the 5.6 s hard end because voicedMs stays under 2 s; answerCapture.ts:126-129,289-290) and resubmits with supersedes (Room.tsx:357-375). The server transcribes, rolls back the first advance in a committed transaction and runs the brain again (orchestrator_service.py:746-751, 896-921, 766), a second evaluator call; the new submit starts another listener so it can repeat. answer_continuation.py:124-127 even notes a continuation can be 'a stray noise that transcribed to nothing', yet the rollback still runs. 'Repeat question' is rendered and accepted in that state (Room.tsx:436-443,626-630: phase is 'listening' and supersedeTarget is null), replays the old question during an in-flight submit and removes a history line. The noise must fall inside the thinking window; noiseSuppression is on (Screens.tsx:344), so how often typing or a chair triggers it is inferred; a cough or 'um' will. Root cause (loudness-only detection) is in toDo section 2 and the thrown-away evaluation is noted in section 6 for a different proposal; this specific cost is not described. Added consequence found while checking: if the re-evaluation then fails with a 503, the original answer has already been deleted, and the automatic resend is stored as a new turn containing only the continuation text.

**Fix (as corrected).** Smallest client change: do not set resumed (or flip the phase) until the continuation capture has accumulated sustained voice, for example 600 ms or more of voiced time (expose voicedMs from AnswerCapture); below that, keep 'thinking' and play the reply as normal. Server: in submit_utterance, when a continuation's transcript is empty, skip _supersede_previous_answer and return the stored generated question. Hide 'Repeat question' and 'I wasn't finished' while submitting or resumedRef is set. Tune the 600 ms with a real microphone.

### UX-11: If the microphone drops mid-interview the room carries on with empty answers and offers no way to reconnect

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/Room.tsx:126,271-276; Alan/frontend/src/pages/interview/integrity.ts:189-201; Alan/frontend/src/lib/answerCapture.ts:148-161

**Scenario.** A USB or Bluetooth headset disconnects during the interview. An info banner says the event was recorded. Every answer now reaches the server empty after the 90 s silence timer, Alan keeps saying he did not catch it and then skips topics, and the interview runs on to the end with no answers. Plugging the headset back in does not help because the old track is dead; the only recovery is a reload, which abandons the session (UX-09).

**Evidence.** The room takes the audio tracks once at mount (Room.tsx:126). getUserMedia is called only in the device check (Screens.tsx:342); nothing in the room re-acquires a device. A track that ends or mutes is only reported as a proctoring event with the banner 'Your microphone stopped, this was recorded' (integrity.ts:189-201; InterviewFlow.tsx:97-107). AnswerCapture swallows a recorder failure (answerCapture.ts:150-161); with no audio the room falls back to the text-only route using the browser transcript (Room.tsx:271-276), which is empty offline. Inferred part: that MediaRecorder yields no data for an ended track.

**Second reviewer.** Confirmed in code; the one inferred browser detail does not change the outcome. The room takes the audio tracks once (Room.tsx:126) and getUserMedia is called only in the device check (Screens.tsx:342); nothing in Room.tsx or integrity.ts re-acquires a device. An ended or muted audio track only produces a proctoring event and the info banner 'Your microphone stopped — this was recorded.' (integrity.ts:189-201; InterviewFlow.tsx:97-107), with no instruction and no pause. With a dead track the analyser reads silence, so no speech is detected and each turn is submitted by the 90 s no-speech timer (answerCapture.ts:280-286; Room.tsx:41,201). Whether MediaRecorder throws (caught at answerCapture.ts:159-161, giving the text-only route with an empty offline transcript, Room.tsx:271-276) or records silence, the server receives an empty answer; the brain re-asks and skips the stage after three (brain_orchestrator.py:253-272, 716-780). The only recovery is a reload, which abandons the session (UX-09). A temporary mute recovers on unmute. Trigger is an external hardware event (USB/Bluetooth headset drop), uncommon but plausible in a 30-minute interview, and the candidate is at least told the microphone stopped; medium stands, at its upper end because every later answer is lost.

**Fix (as corrected).** In Room.tsx watch the audio track for 'ended' (and a mute lasting more than a few seconds). When it happens cancel the current capture without submitting, show a blocking 'Microphone disconnected' state with a 'Reconnect microphone' button that calls getUserMedia({audio}), replaces micStream.current, replays the current question and listens again. Also refuse to start listening or submit while no audio track has readyState 'live'. Note the session video keeps the old audio track; acceptable.

### UX-12: The session video is saved as a separate file every 15 seconds and never linked to the review page

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/api/client.ts:344-351; Alan/frontend/src/pages/interview/integrity.ts:96-114; Alan/backend/alan/api/alan_sessions.py:988-1011; Alan/backend/alan/services/alan/media_service.py:156-166; Alan/backend/alan/services/alan/reviewer_service.py:752-758

**Scenario.** A 30-minute interview with default settings. The candidate is told the camera and microphone are recorded and sees 'Uploading your recording'. Afterwards data/media/<session>/recording/ holds about 120 small files, the reviewer's session page shows no video, and only the first 15 seconds play if a file is opened by hand. The operator finds out after the interview.

**Evidence.** The browser uploads a chunk every 15 s and sends 'append=true' after the first (integrity.ts:96-114), but never a 'filename' form field (client.ts:344-351). The route passes filename=None (alan_sessions.py:1008-1010) and upload_recording then invents a new name per call, so 'append' opens a new file (media_service.py:156-164). Reproduced with the real MediaService on a scratch data dir (ux_recording_repro.py): three chunks produced three files. Separately, the review page reads the URL from the vetting_video_recording row (reviewer_service.py:752-758), which the local code creates without a URL and never updates (alan_interview/_platform.py:557-562; no other assignment of recording_url exists), so the page shows no recording. The helper that falls back to the upload folder picks the newest file, which would be the last fragment (alan_session_media.py:230-231). Inferred part: that fragments after the first are not playable on their own because only the first carries the WebM header.

**Second reviewer.** Confirmed in both projects. integrity.ts:96-114 uploads a chunk every 15 s with append=true after the first; client.ts:344-351 (Alan_tech client.ts:360-367) never sends 'filename'. The route passes filename=None (alan_sessions.py:1008-1010) and upload_recording invents a new timestamp-uuid name whenever filename is missing, then appends to that new path (media_service.py:156-164), so every chunk becomes its own file. The only test that exercises this passes filename explicitly (tests/test_tier4_pipelines.py:858-859), which is why the suite is green. Review page: get_recording returns a URL only from vetting_video_recording.recording_url (reviewer_service.py:741-766); the local row is created without one (alan_interview/_platform.py:557-562) and no code assigns recording_url anywhere, so SessionDetail.tsx:939-957 shows no player. The fallback helper that does read the upload folder is used only by the Tier 4 media source and picks the newest file, i.e. the last fragment (alan_session_media.py:218-231). No recordings exist on disk yet to observe. Inferred: fragments after the first lack the WebM header and do not play alone; concatenating the files in name order (names start with a millisecond timestamp) should rebuild the video, so data is fragmented, not destroyed, and scoring does not depend on it. Not in toDo or how_to_run. Medium is right.

**Fix (as corrected).** Client: create one name per ChunkedRecordingUploader (for example rec-<startMs>.webm) and send it as the 'filename' form field on every chunk; the server already appends to a named file and basenames it. Server: in ReviewerService.get_recording, when the row has no URL fall back to media.list_recordings(session_id) (largest non-empty file) and sign it. Add an API test that posts three chunks without and with a filename and expects one file.

### UX-13: Background noise level is measured once in the first 0.4 s of each answer; speech during that window can stop the turn from ever ending by itself

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/lib/answerCapture.ts:244-257,280-287; Alan/frontend/src/pages/interview/Room.tsx:41,205-209

**Scenario.** Offline, the candidate starts answering the instant Alan stops, or overlaps his last word. Their voice is taken as the room's background level. They finish a 20-second answer and nothing happens: 'Listening' stays on and Alan reacts only when the 90-second timer runs out, unless they press 'Done answering'. If loud syllables cross the raised threshold now and then, the turn can instead end mid-sentence.

**Evidence.** onRms takes the median of the first 24 level samples as the noise floor and never updates it (answerCapture.ts:246-254). The voice threshold is max(0.015, floor x 3.4) (line 257). Offline there is no recognizer result to mark speech, so if speech is not detected by level, speechStartedAt stays null and the turn ends only when the 90 s no-speech timer fires (answerCapture.ts:280-287; Room.tsx:41,205-209). Capture starts the moment Alan's playback resolves (Room.tsx:256). The audio is still recorded and transcribed, so the answer is not lost. Inferred part: the acoustics, that a candidate who starts within about 0.2 s, or the tail of Alan's voice from the speakers, sets the floor to speech level so later speech stays under 3.4 times it. toDo section 2 lists the opposite failure of this detector (noise counted as speech).

**Second reviewer.** The mechanism is real: onRms takes the median of the first 24 level samples as a one-time floor (answerCapture.ts:246-254), the threshold is max(0.015, floor x (1 + 3 x startThreshold)) with no cap (line 257), and offline nothing else can set speechStartedAt, so the turn then ends only at the 90 s no-speech timer (answerCapture.ts:280-286; Room.tsx:41,205-209). Capture starts as soon as playback resolves (Room.tsx:248-256). The audio is still recorded and sent, so no answer is lost. Narrower than claimed: speech must fill more than half of the first ~0.4 s, i.e. the candidate is already talking within about 0.2 s of Alan stopping or overlapping his last words; the speaker-tail trigger is largely mitigated because the stream is opened with echoCancellation, noiseSuppression and autoGainControl on (Screens.tsx:344); and the first frames of a new AudioContext tend to read silence, which pulls the median down. All of that is acoustics I could not confirm from code. A prominent 'Done answering' button is on screen as a workaround (Room.tsx:604-616). Not in toDo (section 2 lists the opposite failure). Medium stands because when it does happen the stall can reach 90 s.

**Fix (as corrected).** Two small changes in answerCapture.ts: take a low percentile (about the 20th) of the calibration window instead of the median, and cap the voice threshold (for example at 0.05). Optionally keep lowering the floor whenever a quieter stretch is seen. Verify with a real microphone before choosing numbers (toDo section 1); the planned real voice detector would replace this.

### UX-14: Errors reach the candidate as raw exception text, and three error screens have no working way forward

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/main.py:237-246; Alan/frontend/src/pages/interview/Room.tsx:445-454,477-501,590-602; Alan/frontend/src/pages/interview/InterviewFlow.tsx:504-509,543-548; Alan/frontend/src/api/client.ts:154-156

**Scenario.** A candidate hits any server error mid-interview and reads '(sqlite3.OperationalError) database is locked [SQL: ...]' or 'Network error: Failed to fetch', with no hint whether the answer was kept (it was) or what to do. After a brief model outage they are left on 'Please try again later' with no button. On a resume where the first request fails, pressing Retry has no effect, and reloading abandons the session.

**Evidence.** The catch-all handler returns str(err) to the browser (main.py:237-246; Alan_tech main.py:227), and the room prints it under 'Something went wrong' (Room.tsx:590-602), so a database error shows SQL text and parameters. A failed request shows 'Network error: Failed to fetch' (client.ts:154-156). The 'ended' screen prints the server's internal message, for example 'Cannot submit a turn while session is ready' (InterviewFlow.tsx:504-509,544). Screens with no way forward: 'Interviewer unavailable ... Please try again later' has no button (InterviewFlow.tsx:546-548); 'This interview is no longer in progress' has none either; and when the room fails while loading the current question on a resume, Retry does nothing because there is no payload and no current turn (Room.tsx:445-454 with 484-487 and 499-500).

**Second reviewer.** Each code statement is true, but this is a bundle of polish plus dead ends already covered elsewhere. True: the catch-all returns str(err) (Alan main.py:237-246; Alan_tech main.py same handler), the room prints it (Room.tsx:590-602), a failed fetch reads 'Network error: Failed to fetch' (client.ts:154-156), the 'ended' and 'unavailable' screens have no action (InterviewFlow.tsx:543-548), and Retry is a no-op when the resume load fails because there is no payload and no current turn (Room.tsx:445-454, 484-487, 499-500). Narrowing: the in-room error state does have a working Retry that keeps and resends the answer, so it is not a dead end; no default-reachable source of unhandled 500s was shown, and the 'database is locked' example is unlikely with WAL and a 30 s busy timeout (db.py:34,42-43); raw text on a local single-operator system is wording, not a leak. The 'unavailable' dead end is UX-06; the 'no longer in progress' screen is correct when the session really ended and otherwise comes from Alan's device-check rollback and UX-09; the no-op Retry needs a failure on one request in a path only reached after a re-entry. One real interaction worth keeping: the network-error Retry is the trigger for UX-07.

**Fix (as corrected).** Frontend only, to avoid changing the error body the parity tests may compare: in the Room error alert show a plain line for status 0 and 5xx ('Connection problem. Your answer is kept; press Retry.') with the raw text in a collapsed details line, and make retry() re-run the boot sequence (current_turn) when there is neither a payload nor a current turn. The unavailable-screen action belongs to the UX-06 fix.

### UX-15: On-screen text that misleads the candidate: a countdown that reaches 'time is up' while the interview continues, and developer wording

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/Room.tsx:512-513,545-549,659-662; Alan/frontend/src/pages/interview/Screens.tsx:73,140-141,568-581

**Scenario.** A standard domain interview (17 questions plus follow-ups) on a slow local model runs past 25 minutes. A red 'time is up' tag appears while Alan keeps asking questions, and the candidate cannot tell whether the interview is over or whether they are being penalised. Earlier they spent the planning wait reading internal stage names.

**Evidence.** The room shows '<m:ss> left', red under one minute, then 'time is up' (Room.tsx:545-549), computed from the challenge duration (default 25 minutes, backend/alan/api/local.py:431) and the moment the room was mounted (Room.tsx:103,512-513). Nothing else reads it and no server limit was found, so the interview simply continues; after a resume the countdown restarts from the full duration. In Alan_tech technical sessions the value comes from the server instead. The Preparing screen shows 'M0 claim extraction + chronology' and 'M1 plan (status: queued)' (Screens.tsx:140-141). The transcript card shows 'End of turn after ~2.4s of silence (max 8.0s) · profile patient' (Room.tsx:659-662). The device check marks 'Network' pass or fail on whether the browser's connection estimate is '4g' (Screens.tsx:568-581), which says nothing about a local server.

**Proposed fix.** Show elapsed time only, or have the server decide and announce the end. Replace the stage names with plain text ('Reading your profile', 'Preparing questions'), move the turn-detection line to a debug flag, and drop or reword the Network row for local use.

### UX-16: Alan_tech coding layout hides the room's status notes and the 'I wasn't finished' button

- Verdict: not double-checked. Severity: low (reported as low). Projects: Alan_tech. Size: S.
- Where: Alan_tech/frontend/src/pages/interview/Room.tsx:728-797,813-819,861

**Scenario.** During a coding question the model server is briefly unavailable. The room waits 5 s and then 30 s between retries, but the candidate sees only a small 'Alan is thinking' tag for over half a minute with no explanation. When typing noise is taken as speech, the panel flips to Listening with no 'Keep going' note.

**Evidence.** The notes ('Alan is taking longer than usual. One moment, please.', 'Keep going, we'll add this to your previous answer', 'Continue your previous answer'), the 'Take your time' line, the 'Alan is thinking' line and the 'I wasn't finished' button are rendered only in the standard layout (Room.tsx:813-819,861). The editor layout used when a problem is on screen (Room.tsx:728-797) renders none of them; only the small status tag in the header changes.

**Proposed fix.** Render the note alert, the wait line and the 'I wasn't finished' button in the editor layout's Alan card as well, ideally by sharing one status component between the two layouts.

## Model calls on the candidate path

Area: local LLM calls on the candidate's path (both projects; Alan and .../Alan_tech share an identical brain_llm_client.py). Verdict: not airtight. I found no blocker in the default configuration, provided Ollama is running with the model pulled, but there are 4 high gaps. Nothing was changed; scratch files are only under the audit scratch folder.

Worst-case waits with the defaults (ALAN_LLM_TIMEOUT_MULTIPLIER=4), computed with the project's own functions:
- Live evaluator (m4_evaluator_fast, m4_domain) and dynamic_followup: 60 s per attempt, 2 attempts, 120 s per call. A turn that needs both can take 240 s.
- The browser has no timeout and re-sends the answer after 5 s and 30 s, so a stuck server means about 395 s of "Alan is thinking" before the interview ends.
- Before the interview: m0_claim_extractor 240 s x 4 attempts (16 min); m1_plan and m1_domain 960 s x 2 attempts (32 min).
- Alan_tech technical track: m4_tech 120 s, tech_hint 80 s, then a deterministic reply instead of a failure.

What the candidate sees:
- Server down or model missing: at the plan stage, "Interviewer unavailable" within seconds. Mid-interview, about 36 s of retries, then the same dead-end screen with no button; the answer is not saved.
- Evaluator reply empty or not valid JSON: the interview continues with the answer marked unclear (known item).
- Follow-up reply empty: treated as an outage, and the interview ends after the retries.
- Plan reply invalid: one in-call retry for unparseable JSON, none for a schema mismatch, then the dead-end screen.
- Context overflow: Ollama mode enlarges the window up to 32,768 and logs it; a generic OpenAI-compatible server has no guard; the AMD gateway is expected to reject (not verifiable here).

Other questions:
- Circuit breaker: opens after 5 consecutive failed calls, rejects instantly for 30 s, then closes with the count reset. It is sound, apart from the known shared breaker in default mode.
- Fallback model: none for a local model, and no hosted request is made without a key.
- Priority gate: it only measures time since the last live model call, so background calls are let through during long answers (LLM-4).
- Start-up check: AMD mode checks lanes and context but sends no completion; default mode checks nothing (LLM-1).
- Recorded data: 3 sessions on 29 Oct in Alan and 12 calls on 30 Oct in Alan_tech, all scripted, 0 errors. m0_claim_extractor, m1_domain and m4_domain have never run on a local model.

Seen in passing, outside my area and not analysed: Alan/run.sh runs a package install on every start (line 33) and binds only to 127.0.0.1 (line 55), while Alan_tech/run.sh takes HOST.

### Checked and found sound

- backend/alan/services/alan/brain/brain_llm_client.py call() (361-381) with brain_fallback_policy.py (43-49): for a local model and ALAN_BRAIN_FALLBACK_ENABLED off (the default) there is no second attempt on another provider; it raises BrainUnavailableError after the retries.
- brain_llm_client.py _invoke_anthropic / _invoke_openai_responses (928-957): both raise 401 before any network call when no key is set, so a default install cannot send prompts to a hosted API.
- data/alan.db in both projects (read-only): every system prompt row has model_id NULL and alan_ai_models holds only qwen2.5:7b-instruct, so every call resolves to ALAN_LLM_MODEL / ALAN_LLM_FAST_MODEL on ALAN_LLM_BASE_URL.
- Project .env files (names only): no hosted key or fallback switch is active, and the settings missing from Alan/.env (keep-alive, warm-up, context max, priority window) fall back to the same values as .env.example via backend/alan/config.py.
- brain_llm_client.py circuit breaker (383-396, 575-576, 633-637, 981-986), exercised with the real class: opens on the 5th consecutive failed call, counts only status 0/5xx/429, short-circuits without feeding itself, closes after 30 s with the count reset.
- backend/alan/services/alan/orchestrator_service.py _advance_turn (1104-1234): the brain works on in-memory state and one transaction runs only after it returns, so a failed model call on a normal (non-continuation) answer leaves no half-written turn or state and the same answer can be re-sent.
- backend/alan/services/alan/brain/response_evaluator.py (243-249, 277-288) with json_repair.py: an empty, truncated, fenced or schema-invalid evaluator reply never raises; it is repaired or degraded to 'unclear' and the interview continues.
- brain_llm_client.py context guard (estimate_prompt_tokens, fit_num_ctx, 299-321, 828-836), run on the shipped prompt files: evaluator and follow-up prompts fit both the 16,384 and 8,192 windows; an oversized call is given up to 32,768 and logged.
- brain_llm_client.py _invoke_ollama_native (865-879, 1009-1023): a 'does not support thinking' 400 is caught and the call repeated without thinking; keep_alive -1 is sent as a number.
- backend/alan/services/alan/brain/evaluator_warm_up.py and brain_llm_client.py warm_up / warm_up_sequence (405-498): daemon threads, never raise, not written to alan_llm_calls, evaluator prompt primed last; a server that is down only produces a log line.
- backend/alan/services/alan/llm_call_log_service.py (37-66): the call trace is written on its own thread inside try/except, so a database problem there cannot fail a turn.
- backend/alan/config.py (147-171) and brain_llm_client.py (500-503, 541-544, 976-979): AMD mode forces fallback off, ignores per-prompt model pins, uses one breaker per lane and skips the priority wait; backend/alan/main.py:161 refuses to start when the lane check fails.
- brain_llm_client.py _probe (753-777): an unreachable server is not cached, so Ollama started after Alan is detected on the next call; AMD mode skips the probe.
- Alan_tech backend/alan/tech/llm.py call_json (55-100) and tech/brain.py (923-929, 282-283): technical-track model calls never raise, the brain falls back to deterministic replies, and the heartbeat marks live activity, so a model outage does not end a technical interview.
- backend/alan/api/local.py health (702-734) with backend/scripts/seed.py (258-333): required prompt keys without an active row are listed as missingKeys, and start-up seeding recreates rows that are absent.

### LLM-1: Default (Ollama) mode never proves the model exists or answers before a candidate arrives

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/main.py:152-171; run.sh:47-51; backend/alan/api/local.py:570-609; backend/alan/api/alan_sessions.py:123-172; frontend/src/pages/local/HealthPage.tsx:99-108,147-154,386-395; backend/alan/amd_runtime.py:51-74

**Scenario.** The operator reboots the machine and runs ./run.sh with Ollama not started, or with a model tag that was never pulled or is mistyped. The server starts and says it is ready. The first candidate presses Start, sees 'preparing', the plan call fails at once (connection refused or HTTP 404), and the page shows 'Interviewer unavailable. Please try again later.' The operator learns about it from the candidate.

**Evidence.** lifespan() runs require_amd_ready (a no-op unless ALAN_LLM_RUNTIME=amd_dual_gpu) and nothing else about the model, then logs 'Alan API ready'. run.sh prints one warning line when GET /models fails and never checks the model name; the documented Windows start (how_to_run.md:103) bypasses run.sh. The Health page only lists model names (probe_llm sends no generation); a missing default model gets an alert, a missing fast model only an orange tag. The one real completion test is the manual 'Run' self-check on the Health page (a tiny 'classification' call on the fast model), which how_to_run.md never mentions. The AMD check sends only GET /api/status and GET /models and then sets defaultModelAvailable/fastModelAvailable to True, so the real request shape (dgpu:<lane> model name, JSON mode, max_tokens 24,000, thinking opt-out) is first exercised by a candidate's plan.

**Second reviewer.** The code facts are accurate, but the title and severity overstate them.

**What holds (both projects):**
- **Start-up:** `lifespan()` runs only `require_amd_ready`, which returns at once unless the runtime is `amd_dual_gpu`, then logs "Alan API ready". Alan_tech's lifespan is the same in this respect.
- **run.sh:** it prints one warning line if `GET /models` fails and never compares model names. The Windows start line bypasses it.
- **Health page:** `probe_llm` only lists models. The one real completion is the manual "Run" self-check, which how_to_run.md never mentions.
- **AMD:** `probe_amd` sets both model-available flags to True after `GET /api/status` and `GET /models` only.
- **Candidate outcome:** with the LLM down, the first plan call (`m0_claim_extractor`) fails fast, `mark_failed` sets the plan to FAILED, and the 2.5 s status poll moves the candidate to "Interviewer unavailable".

**What is overstated:**
1. "Never proves the model exists" is wrong. `probe_llm` compares the configured default and fast models with the server's list, and the Health page shows a red "unreachable" badge or a "default model is not in the server's model list" warning. Both faults in the scenario (Ollama not started, tag not pulled or mistyped) are therefore detectable beforehand, and run.sh also warns for the first. This is not "a setup the operator cannot detect"; it is a passive check that nothing pushes at the operator.
2. The "fast model only gets an orange tag" point is non-default. `.env.example` sets `ALAN_LLM_FAST_MODEL` equal to `ALAN_LLM_MODEL`, so the default-model warning covers both.
3. The candidate impact is mild. The failure appears within a few seconds of pressing Start on the launcher, before consent, device check or any answer. It is a clean message with no lost answer and no stall, and it is recoverable: re-entering returns the same non-terminal session and re-enqueues the plan.
4. The AMD part is weaker still. Start-up hard-fails unless the lanes are alive, dedicated, large enough in context and uncapped in reasoning budget, and how_to_run.md 5.5/5.6 documents `--check-amd` and an acceptance interview.

**Real residue:** in default mode nothing proactive tells the operator (no start-up log line, no Assignments banner, no Ollama-mode "check then start" step in how_to_run section 6). A model that is listed but cannot generate (fails to load, rejects JSON mode) is caught only by an undocumented button. That is a medium gap, not high.

**Fix (as corrected).** Do not block start-up on a production-shaped completion per tier. That would force a cold model load into boot, and a 24,000-token-shaped call is unnecessary to prove liveness. Blocking the Start button on a probe also risks false lock-outs.

Smaller fix that reuses what exists:
1. **Start-up log (default mode):** in `lifespan()`, run the existing `probe_llm()` once in a background thread. Log one unmistakable ERROR line if the server is unreachable or the default or fast model is missing, and an INFO line naming the models when all is well. This also covers the Windows start that bypasses run.sh.
2. **run.sh:** grep the `/models` response for the configured `ALAN_LLM_MODEL` and `ALAN_LLM_FAST_MODEL`, and warn "model X not pulled" when absent.
3. **Assignments page:** read the existing `/api/local/health` and show a red banner beside "Start interview as candidate" when the LLM is unreachable or a configured model is missing. Warn, do not block.
4. **Health page:** make the missing-model alert cover the fast model as well.
5. **how_to_run.md section 6:** add a "check then start" step: open `/admin/health`, confirm the LLM card is green, press Run on the self-check and expect `openai_chat` ok.
6. **Optional:** fire the existing tiny self-check completion once in the background after start-up and show its last result and latency on the Health page. On Ollama this may also preload the model (inferred from `keep_alive=-1`; not verified that this call path uses the same context size as the brain client, and a different size would trigger a reload).

### LLM-2: A model server that stops answering leaves the candidate in silence for 2 minutes per call and about 6.6 minutes in total

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:108,120-158,190-193,570-574,735-742; frontend/src/api/client.ts:145-153; frontend/src/pages/interview/Room.tsx:48,339-350; frontend/src/pages/interview/InterviewFlow.tsx:166-182; backend/alan/services/alan/session_service.py:273-283

**Scenario.** Mid-interview the model server hangs (model reload under memory pressure, a GPU stall, or a background call occupying it as in LLM-4). The candidate finishes an answer and watches 'Alan is thinking' with no sound for 2 minutes, then a small note, then about 4.5 more minutes, then 'Interviewer unavailable'. If they reload the page while waiting, the session is abandoned and the interview restarts from the first question with a new plan.

**Evidence.** Live call types have a 15 s base timeout multiplied by ALAN_LLM_TIMEOUT_MULTIPLIER=4, with one retry: 120.2 s per call (computed with retries_for and CALL_TIMEOUTS_MS). A turn that needs the evaluator and dynamic_followup can take 240 s. fetch() has no timeout, and Room re-sends the same answer after 5 s and 30 s on a 503: 120+5+120+30+120 = 395 s of 'Alan is thinking'. The 'taking longer than usual' note appears only after the first 120 s, and Alan has no spoken filler (known toDo item). While the room is open, pagehide calls api.leave, which marks the session abandoned; create_session then starts a new session instead of resuming. Before the interview: m0_claim_extractor 240 s x 4 attempts = 16 min; m1_plan and m1_domain 960 s x 2 = 32 min before the plan is marked failed. Not confirmed from code: what makes the server stall, and that the browser fires pagehide on reload (standard behaviour, not tested here).

**Second reviewer.** The arithmetic and the code paths are real, identically in both projects (brain_llm_client.py is byte-identical; Alan_tech's Room.tsx has the same retry ladder). But the claim is narrower and milder than stated, and the main proposed fix would do harm.

What holds:
- A live call gets 15 s x ALAN_LLM_TIMEOUT_MULTIPLIER (default 4, also set in .env.example) = 60 s per attempt, with one retry on a timeout: about 120.3 s before the 503.
- Room.tsx re-sends the same answer after 5 s and 30 s, so a server that accepts connections but never answers gives 120+5+120+30+120 = about 395 s before "Interviewer unavailable".
- fetch() has no client timeout, and the "taking longer than usual" note is only set after the first 503, i.e. after about 120 s.
- A reload in the room fires the pagehide beacon; leave_interview abandons an in_progress session; create_session treats abandoned as terminal and builds a new session.

Where it is overstated:
1. It needs a fault that the code does not cause by itself: the server must accept the connection and then not answer for over 60 s. A server that is down or returns 5xx fails in milliseconds, and the whole ladder then ends in about 35 s. The reviewer did not confirm any default trigger; the only one offered is LLM-4, a separate finding.
2. "240 s per turn" is not the hang case. If the evaluator hangs, the turn raises after about 120 s and dynamic_followup is never reached. 240 s needs both calls to time out once and then succeed.
3. It is not a blank screen. "Alan is thinking…" (tag, orb animation and text) is shown throughout, and the answer is kept in the browser and re-sent, so no answer is lost during the retries.
4. The reload consequence is the general behaviour of any mid-interview reload, not specific to this stall, and the browser's beforeunload "Leave site?" prompt stands in front of it. After the "Interviewer unavailable" screen the pagehide listener is removed and the session stays in_progress, so re-entry resumes.
5. In a true outage the interview cannot continue with or without the fix; the avoidable cost is about 5 minutes of unexplained waiting, not the interview.
6. The missing spoken filler is already in toDo.md section 2.
7. The pre-interview numbers are correct (m0_claim_extractor 240 s x 4 = 16 min; m1_plan and m1_domain 960 s x 2 = 32 min), but that is a preparing screen with a poll, not interview silence.

The proposed 20-25 s whole-turn deadline would break working interviews: toDo.md section 6 and how_to_run.md record warm turns at about 10.6 s and reload turns at 30-42 s on the documented 7B Ollama baseline.

Severity: medium. It would be high only if LLM-4, or a real run, shows live calls exceeding 60 s on a healthy default setup.

**Fix (as corrected).** Keep the 60 s live budget. Do not cut it to 20-25 s: recorded turns on the documented baseline run 10-42 s.

1. Room.tsx (both projects): start a timer when the phase becomes 'thinking'. At about 10 s show the existing "Alan is taking longer than usual. One moment, please." note and speak it once with the browser voice; this also covers the known toDo filler item. Add a second line at about 60 s. Clear the timer when the reply arrives.
2. Stop multiplying timeouts. Either:
   - in brain_llm_client._call_with_retry, do not retry a FAST_TIER call whose failure was a read timeout (status 0 from httpx.ReadTimeout), keeping the retry for connect errors, 5xx and 429, which fail fast; or
   - in Room.tsx, skip the re-send when the failed request itself took longer than about 45 s.
   Either one cuts the worst case from about 395 s to about 60-215 s. Both together give about 60 s and then the "Interviewer unavailable" screen, from which re-entry already resumes.
3. InterviewFlow.tsx onPageHide: do not send api.leave while a turn submission is pending (expose Room's submitting flag through a ref). Alternatively, let create_session resume a session abandoned with reason candidate_left in the last few minutes.

A client-side fetch timeout is unnecessary once the server bound is sane. The pre-interview m0/m1 budgets can stay; they are background calls behind a preparing screen.

### LLM-3: One failed live call ends the interview: no fallback question, the answer is not saved, and the end screen has no way back

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/brain/response_evaluator.py:209-241; brain/dynamic_followup.py:103-144; brain/brain_orchestrator.py:1063-1088; backend/alan/services/alan/orchestrator_service.py:766-799,1224-1234,1283-1335; frontend/src/pages/interview/Room.tsx:165-171; frontend/src/pages/interview/InterviewFlow.tsx:498-503,546-547

**Scenario.** Ollama crashes or is restarted during an interview. Each submission fails in under a second, so the candidate gets about 36 s of retries and then 'Interviewer unavailable. Please try again later.' The answer they just gave is in no turn; they must reload, go back through the pre-interview screens and answer the same question again. The same happens if the follow-up writer returns empty text on three tries.

**Evidence.** evaluate_fast and DynamicFollowup.generate re-raise every BrainUnavailableError; an empty follow-up text is turned into one (dynamic_followup.py:116-130). _advance_turn maps it to HTTP 503 and writes nothing. The answer's audio is uploaded only after _advance_turn returns (orchestrator_service.py:779-799), so a failed turn leaves no transcript or audio on a turn. A local model has no fallback (brain_fallback_policy.py:48-49). After the two client retries Room calls onUnavailable, which shows a MessageScreen with no button. When only the optional follow-up writer fails, the plan's next primary question is still not used. The operator gets nothing beyond server log lines and an is_error row.

**Second reviewer.** The code paths are as described, but the title overstates the trigger and the loss. It is not "one failed live call": a live call is tried twice on the server (retries_for gives 1 retry on hot-path calls), and the browser re-sends the same answer twice more after 5 s and 30 s, so the dead end needs three failed submissions (six model attempts) spread over at least 35 s. The interview is also not ended on the server: the session stays in_progress (the leave beacon is only bound while step is 'room', and the stale sweep is 24 h), every earlier turn is kept, and a page reload resumes at the same question through POST /sessions plus /current_turn.

What is real: once the retries are used up, Room calls onUnavailable, the room unmounts, and the one answer held in browser memory is gone. Nothing for that answer was written on the server (the audio upload starts only after _advance_turn returns). The candidate lands on a MessageScreen with no button, reading "Please try again later". Nothing on screen or in how_to_run.md says a reload resumes, and the reload path repeats Meet Alan, consent and the device check before the same question is asked again. It is also true that a failure of only the follow-up writer (including the EmptyOutput case) discards a successful evaluation, with no fall-through to the plan's next primary question.

Reachability under defaults: it needs the local LLM server to be unreachable or erroring for longer than about 35 s in the middle of an interview (server process down, or an AMD lane being redeployed), or the follow-up writer to return empty text on three consecutive submissions. The second is unlikely with defaults, since thinking is switched off for live calls and temperature is 0.2. A runner crash followed by an automatic model reload is normally absorbed by the existing retries (the third try has a 60 s budget per attempt). So this is a fault-triggered path with a manual workaround, not a default-path failure. That fits medium, not high.

The "operator gets nothing" part is slightly overstated: the admin Monitoring page shows the LLM error rate from alan_llm_calls, and a metrics counter is recorded. There is no explicit alert. The gap is not listed in toDo.md (only "no direct tests for the outage retry in the room" is). Alan_tech is identical in the relevant parts (same InterviewFlow.tsx, Screens.tsx, dynamic_followup.py and brain_llm_client.py; its Room.tsx has the same retry constants and onUnavailable path).

The proposed fix is larger than needed. Storing the candidate turn before the model call cuts against the deferred single-transaction and replay design in _advance_turn (unique turn sequence, duplicate-eval retry). "Record as unevaluated and advance" changes scoring inputs.

**Fix (as corrected).** Smallest change, frontend only, same in both projects: when the two automatic retries are exhausted in Room.tsx (the handleApiError call at about line 351), do not call onUnavailable. Keep the payload in retryPayload and show the existing error Alert with its Retry button (Room.tsx:445-455, 590-600), with wording such as "Alan is temporarily unavailable. Your answer is kept. Press Retry in a moment." Reset unavailableRetries to 0 on a manual retry and skip the history slice in retry() for this case, so the transcript line is not dropped. This keeps the answer in memory, keeps the room, camera and mic open, and removes the dead end without touching the server's write ordering.

For the 'unavailable' step reached from create/start/plan (InterviewFlow.tsx:546-547), add a "Try again" or reload button and a line saying progress is saved.

Optional second step, backend: in brain_orchestrator.py's dynamic branch (about lines 1063-1088), catch BrainUnavailableError from dynamic_followup.generate and fall through to the existing advance branch (next stage's primary question), logging it. This only helps when the evaluator succeeded and the follow-up writer alone failed.

Docs: add a troubleshooting row to how_to_run.md: candidate sees "Interviewer unavailable" mid-interview, so restart the LLM server and have the candidate reload the link; the session resumes at the same question.

Do not persist the candidate turn before the model call and do not advance on unevaluated answers as part of this fix. Both change the transaction and replay design and the scoring inputs.

### LLM-4: Background scoring and planning calls are released in the middle of a spoken answer and collide with the next live evaluation (Ollama mode)

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:398-403,521-568,581-588; backend/alan/services/alan/brain/evaluator_warm_up.py:58-98; Alan_tech/backend/alan/tech/brain.py:282-283

**Scenario.** Default Ollama mode, one machine, candidates back to back. Candidate A finishes; scoring (five recorded calls, about 4 minutes of model time) starts. Candidate B starts within a few minutes. Each time B's question-plus-answer cycle passes 60 s, the next scoring call is let through; B's answer then waits behind it and the evaluator prompt has to be re-read. B hears nothing for 30 s to over 2 minutes on those turns, and past 120 s the turn fails into the retry ladder of LLM-2. The same happens when a second station's plan is generated while B is interviewing.

**Evidence.** _wait_for_live_priority holds a background call only while a live model call is in flight or ended less than ALAN_LLM_LIVE_PRIORITY_WINDOW_S (60 s) ago. _last_live_at is set only by live model calls and by the warm-up; note_live_activity has no caller on the general or domain track, while Alan_tech's technical track does call it from its heartbeat when the candidate types or speaks. Run against the real client: 61 s after the last live call a background call waits 0.0 s. A released call is never pre-empted, and the gate postpones the previous candidate's scoring into the next interview instead of letting it finish first. Recorded durations on the 7B baseline (alan_llm_calls): m5_scorer 92-105 s, m5_scorer_summary 73-76 s, evidence_extractor 53-70 s, m1_plan 90-101 s, against a live timeout of 60 s per attempt. Inferred, not confirmed from code: that a spoken answer cycle regularly exceeds 60 s (the room allows 90 s of silence, Room.tsx:41; recorded sessions were scripted), and how Ollama queues the two requests and drops the evaluator's cached prompt (the project's notes give 22-31 s for a cold read).

**Second reviewer.** The code does what is claimed, in both projects (brain_llm_client.py is identical in Alan and Alan_tech).

1. Gate logic. `_live_busy` (brain_llm_client.py:531-535) is true only while a live call is in flight or `_last_live_at` is under `live_priority_window_s` old (config.py:139, default 60). `_last_live_at` is written only by `_begin_live`/`_end_live` (521-529, live model calls) and `note_live_activity` (398-403). `note_live_activity` is called only from `warm_up`/`warm_up_sequence` (423, 461: plan ready and interview start) and, in Alan_tech only, from the technical track's `tick` heartbeat (tech/brain.py:283-284). Nothing on the general or domain track marks activity while the candidate listens or speaks. So about 60 s after an evaluator call ends, a waiting background call is released (547-548), and nothing cancels it once sent.

2. Nothing else defers the work. Post-interview scoring is enqueued the moment a session completes (post_session_pipeline_service.py:174-183) on a 2-worker pool (queues.py:44), with no check for another session in progress. Planning starts when a candidate enters. The gate is the only protection.

3. Timings. The recorded baseline (data/alan.db, read-only) shows scoring as five sequential calls totalling 3.6 to 4.9 minutes per session: evidence_extractor 39-70 s, m5_scorer_lightweight 13-17 s, m5_scorer 72-105 s, m5_scorer_summary 70-76 s, cx_scorer 17-23 s; m1_plan 69-101 s. The reviewer's lower bounds (92, 53, 90) are slightly too high; this does not change the conclusion. Live budget: m4_evaluator_fast 15 s x multiplier 4 = 60 s per attempt, one retry (retries_for, 190-193), no fallback for local models, so 120 s and then a 503.

4. Reachability under defaults. Default runtime is "default" (Ollama, config.py:73) with one model for both tiers on one server; `ALAN_LLM_FAST_BASE_URL` is unset. No background call runs during a candidate's own interview, so a second session is needed: candidate B starting within roughly 5 minutes of candidate A finishing, a second LAN station entering (plan) during B's interview, or an operator pressing rescore. Back-to-back use is ordinary; how_to_run.md:254 even lists "Start a second interview while the first one is being scored. Live answers must stay fast" as an acceptance step, but only for AMD mode. B's first cycle (greeting plus first answer) will almost always exceed 60 s after the start warm-up, so a pending call is released during the first answer. After each collision the next sequential scoring call waits for the next 60 s gap, so up to five turns per overlapping session are touched, three of them by 70-105 s calls.

5. Existing handling. The candidate sees "Alan is thinking..." with no client timeout; on a 503 Room.tsx:339-349 re-sends the same answer after 5 s and 30 s, so no answer is lost and one 105 s scoring call cannot exhaust the ladder. That limits the damage to a stall; it does not prevent it. Neither how_to_run.md nor toDo.md tells an Ollama operator to wait for scoring before the next candidate. The nearest toDo item ("a live interview can hold another candidate's question planning for up to 15 minutes") describes the opposite effect and in fact overstates the hold, since planning is released at the first 60 s gap. Not already known.

6. Inferred, not confirmed from code: that spoken cycles regularly exceed 60 s (recorded sessions were scripted, with gaps near zero), and how Ollama handles the two requests. If it queues them (one slot), the live call waits out the remaining scoring call and then re-reads the evaluator prompt cold (22-31 s per the project's own measurements): roughly 30 s to 2.5 minutes. If it runs them in parallel slots, both share one GPU and the roughly 10 s warm turn at least doubles. Either way the stall passes 10 s, so "high" is right under the stated definitions.

AMD dual-GPU mode is unaffected: the gate is skipped by design (541-544) because the lanes are separate GPUs.

**Fix (as corrected).** Smallest change that works, server-side only (no frontend rebuild):

1. Mark activity from requests the room already sends. The interview page posts `network_telemetry` and a presence `liveness` check every 60 s (frontend/src/pages/interview/integrity.ts:260-266), plus recording chunks and `turn_timing`. In those candidate endpoints in backend/alan/api/alan_sessions.py (and at the top of `/utterance` and `/turns`), call `Container.get(BrainLlmClient).note_live_activity()` when the session is IN_PROGRESS. Apply the same in Alan_tech.

2. Raise the default `ALAN_LLM_LIVE_PRIORITY_WINDOW_S` from 60 to about 150, so one missed 60 s post does not open the gate. Without step 1 a larger window alone is only a blunt workaround (it also delays every plan and scoring start by that long after the last answer).

3. Decide the two side effects explicitly, because this fix changes them:
   - `ALAN_LLM_BACKGROUND_MAX_WAIT_S` (900) becomes the binding limit: a held call is still released 15 minutes into an interview. Raise it to cover a full interview for scoring calls, or accept one collision per 15 minutes.
   - It makes the existing toDo item real (a second candidate's plan held for the full max wait). Either exempt `m0_claim_extractor`/`m1_plan`/`m1_domain` from the longer hold or document that Ollama mode is one candidate at a time.

Avoid the "hold while any session is IN_PROGRESS" variant: an abandoned in-progress session would hold each of five scoring calls for the full max wait until the stale-session sweeper runs.

4. Docs: copy the Ollama server block (OLLAMA_NUM_PARALLEL=2 and related) from Alan_tech/.env.example into Alan/.env.example and how_to_run.md section 6, and add a line that in Ollama mode the next candidate should start after the previous report appears (about 4-5 minutes on the 7B baseline). The NUM_PARALLEL effect is unmeasured; say so.

### LLM-5: A failed plan is a dead end for the candidate even when the server recovers, and a badly formed plan is not retried

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/claim_extraction_service.py:117-126,395-425,573-592; backend/alan/services/alan/brain/plan_generator.py:255-305; backend/alan/queues.py:72-86; frontend/src/pages/interview/InterviewFlow.tsx:63,232-267,546-547

**Scenario.** A candidate with an uploaded résumé file (M0 path) or a domain interview (17 stages of JSON) waits 1.5 to 9 minutes. The 7B model returns JSON that fails the schema once. The page shows 'Interviewer unavailable. Please try again later.' with no button; the operator sees nothing unless they read the log or the Jobs list.

**Evidence.** When claim extraction (M0) fails, mark_failed sets the plan status to FAILED and the job is retried after 5 s and 10 s. The candidate page polls every 2.5 s, switches to 'unavailable' on the first planFailed, and stops polling, so a retry that succeeds seconds later is never seen. For the plan itself (M1), unparseable JSON gets one in-call retry and a schema mismatch gets none; _generate_brain_plan catches the error, marks FAILED and returns, so the job ends as completed and its 3 attempts never apply. Recovery exists only through a page reload, which re-enqueues the job. How often a local model fails here is unmeasured: 3 of 3 m1_plan calls succeeded on 29 Oct, and m0_claim_extractor and m1_domain have never run on a local model.

**Second reviewer.** Checked in Alan; the files involved are identical in Alan_tech (InterviewFlow.tsx has no diff).

1. Page dead end: InterviewFlow.tsx:233-262 polls only while step is preparing/consent/device/ready; on the first `planFailed` it sets step 'unavailable' (244-247), which is outside that list, so polling stops. The 'unavailable' screen (line 547) has no button. `planFailed` is simply plan_generation_status == FAILED (session_service.py:390-401).

2. M0 path: extract_claims calls mark_failed (claim_extraction_service.py:395-397) and re-raises; process_claim_extraction_job calls mark_failed again and re-raises (117-126); queues.py:72-86 then sleeps 5 s and 10 s between attempts with the status left at FAILED. A 2.5 s poll is certain to see it. The retry sets RUNNING again (line 188) and, if the regex fallback stored any claims, goes straight to M1 (195-222), so the server can recover while the page stays on 'unavailable'.

3. M1 path: plan_generator.py:255-292 retries once on unparseable JSON only; a schema mismatch raises at once (294-302). _generate_brain_plan catches it, marks FAILED and returns (claim_extraction_service.py:573-592), so the job ends 'completed' and the 3 queue attempts never apply. The m1 call passes no jsonSchema, so it gets plain JSON mode only.

Existing handling: only a browser reload, which re-posts the session and re-enqueues the job (alan_sessions.py:200-207). Nothing in how_to_run.md tells the candidate or operator to do that. The operator is not alerted; the M1 failure is visible only in the log, the audit entry and the reviewer SessionDetail page.

Severity medium holds: candidate-visible, but recoverable by reload, and the failure rate on a local model is unmeasured (3 of 3 recorded m1_plan calls succeeded).

**Fix (as corrected).** Smallest change that removes the dead end: in InterviewFlow.tsx keep polling while step is 'unavailable' and return to 'preparing' when planFailed clears, and add a Retry button that calls the existing session POST (it already re-enqueues). Then in _generate_brain_plan loop plan_generator.generate up to 2 more times when PlanGenerationError.reason is 'unparseable' or 'schema_mismatch', and mark FAILED only after the last attempt. Schema-constrained output for a 17-stage plan is optional and untested; do not make the fix depend on it.

### LLM-6: If the model call fails on a continued answer, the first half of the answer is deleted and not restored

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/orchestrator_service.py:746-755,897-923,1224-1234; backend/alan/services/alan/answer_continuation.py:177-185; frontend/src/pages/interview/Room.tsx:339-350,357-374

**Scenario.** The candidate pauses, Alan starts thinking, the candidate carries on speaking. The merged submission hits a timeout or a brief outage. Five seconds later the retry succeeds, but the model judges only the second half of the answer and the transcript shows only that half.

**Evidence.** submit_utterance runs _supersede_previous_answer before _advance_turn. That rollback commits its own transaction: it deletes the first-half candidate turn, its evaluation and the question generated from it, and restores the state. Only then is the model called. If that call fails, the request returns 503 with nothing re-inserted. Room re-sends the same payload, including supersedesAnswerToTurnId, after 5 s; plan_answer_supersede now finds no candidate turn ('no answer has been recorded') and the server submits only the second half. The first half survives only in the audit entry turn.answer_continued.

**Second reviewer.** Checked in Alan; this code is the same in Alan_tech (the answer_continuation.py diff only touches snapshot field lists).

1. Order of work: submit_utterance calls _supersede_previous_answer (orchestrator_service.py:746-755) before _advance_turn (769). The rollback runs in its own committed db_session (897-923): it deletes the evaluation, the snapshot, the generated question and the first-half candidate turn, and restores state.

2. Failure: _advance_turn then loads state and calls the model; on a brain failure it raises the 503 (1224-1234) with nothing re-inserted.

3. Retry: Room.tsx:339-350 re-sends the same payload, including `supersedes`, after 5 s and then 30 s. Its own comment says 'Nothing was stored for this answer', which is untrue for a continuation. On the retry plan_answer_supersede finds no candidate turn at interviewer seq+1 and returns 'no answer has been recorded' (answer_continuation.py:177-185); _supersede_previous_answer returns None, so only the second half is evaluated and stored.

4. What survives: the first half remains only in the audit entry turn.answer_continued (previousTranscript, orchestrator_service.py:936-947) and as an orphaned audio file.

Reachable at defaults: continuation is on by default (realtime_token_service) and the live call has a 60 s budget (15 s x multiplier 4) with one retry. It needs a model failure to coincide with a continued answer, so it is uncommon. The result is half of one answer missing from the evaluation and transcript, not a failed interview. Medium is right.

**Fix (as corrected).** Smallest: in _supersede_previous_answer, when plan_answer_supersede fails with 'no answer has been recorded', look up the latest turn.answer_continued audit entry for the same interviewerTurnId and, if found, return its previousTranscript (nothing to delete, state is already restored). The retry then merges both halves. More robust alternative: have _supersede_previous_answer return copies of the deleted rows and the post-advance state, and in submit_utterance re-insert them in one transaction if _advance_turn raises, so the retry rolls back again normally. Add a test: continuation, then a failing advance, then the retry.

### LLM-7: A local model whose name starts with gpt-, o1, o3, o4 or claude is sent to the hosted provider instead of the local server

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain/brain_fallback_policy.py:25-35; backend/alan/services/alan/brain/brain_llm_client.py:570-571,654-658,928-957; backend/alan/api/local.py:605-608

**Scenario.** The operator serves gpt-oss-20b (a model how_to_run.md section 7.2 recommends) from llama-server, vLLM or LM Studio and sets ALAN_LLM_MODEL=gpt-oss-20b. Health shows reachable and green. The first candidate's plan fails and they see 'Interviewer unavailable'.

**Evidence.** infer_provider decides by name alone; only a ':' keeps a gpt-style name local. Run with the project's code: infer_provider('gpt-oss-20b') = 'openai', 'gpt-oss:20b' = 'local', 'dgpu:9070xt' = 'local'. Hosted calls post to api.openai.com or api.anthropic.com. Without a key the call fails with 401 before any network use, so nothing leaks but every call fails, while the Health page shows the model green because it is in the server's model list. With OPENAI_ALAN_API_KEY set, the prompt (résumé text, answers) would be posted to the internet. Only appears with a non-default setting: ALAN_LLM_BASE_URL pointing at a non-Ollama server plus such a model name. Ollama tags and AMD mode are not affected.

**Second reviewer.** The mechanism is real. infer_provider (brain_fallback_policy.py:25-35) decides by name only. I ran it: 'gpt-oss-20b' -> openai, 'gpt-oss-20b-mxfp4.gguf' -> openai, 'o3-mini-local' -> openai, 'claude-distill-7b' -> anthropic. _call_with_retry (brain_llm_client.py:654-658) then calls the hosted function, which raises 401 before any network use when no key is set (928-931, 949-952). warm_up silently skips non-local models, and probe_llm (local.py:570-609) marks the model available by name, so Health is green.

It is narrower than claimed:
- 'gpt-oss:20b', 'openai/gpt-oss-20b', '/models/gpt-oss-20b.gguf' and 'ggml-org/gpt-oss-20b-GGUF' all resolve to local in the same run. Only a bare name or alias is affected (llama-server --alias or a relative file name, vLLM --served-model-name). The LM Studio part of the scenario is unconfirmed; its identifiers usually carry a publisher prefix (inferred).
- AMD mode forces dgpu:<lane> names (config.py:160-170) and Ollama tags contain ':'. The gpt-oss-20b mention in how_to_run.md 7.2 is the AMD table.
- Prompt rows are seeded with model_id NULL, so nothing pins a hosted name by default.
- Data leaves the machine only with a third non-default: OPENAI_ALAN_API_KEY or ALAN_ANTHROPIC_API_KEY set. Neither name is present in either project's .env.
- The failure shows on the first plan, so the trial interview that how_to_run.md section 9 asks for exposes it before a candidate. Nothing is lost.

Two stacked non-default conditions and a narrow name pattern: low.

**Fix (as corrected).** Route to a hosted provider only when that provider's key is configured: where the provider is resolved for a call (one helper used by _call_once, warm_up and resolve_fallback_model), treat the result as 'local' when the provider is openai and OPENAI_ALAN_API_KEY is empty, or anthropic and ALAN_ANTHROPIC_API_KEY is empty. That makes offline setups immune with no new setting. Optionally show the resolved provider per tier on the Health page.

### LLM-8: With a generic OpenAI-compatible server nothing sets or checks the context window

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:753-777,890-926 (compare 811-888); backend/alan/api/local.py:570-609; backend/alan/amd_runtime.py:38-39

**Scenario.** The operator points Alan at LM Studio or llama-server left at a 4,096-token context. Health shows everything green. Depending on the server, every evaluator call is rejected (the interview ends on the first answer) or the head of the evaluator prompt is cut off and the replies stop making sense.

**Evidence.** Only the Ollama-native branch sends num_ctx, think and keep_alive and runs the context guard. The generic branch posts the chat-completions body unchanged, and neither start-up nor the Health page reads the server's context size (AMD mode does). The evaluator prompt is 3,700 to 4,500 tokens (how_to_run.md section 7.1) and the plan call asks for max_tokens 24,000. Only appears with a non-default setting: ALAN_LLM_BASE_URL pointing at LM Studio, llama-server or vLLM. Inferred, not confirmed from code: whether a given server rejects an over-long prompt or silently cuts it.

**Second reviewer.** Confirmed from code.

- Only _invoke_ollama_native sets num_ctx, think and keep_alive and runs fit_num_ctx plus the 'filled the whole window' warning (brain_llm_client.py:811-888).
- The generic branch of _invoke_local posts the chat-completions body unchanged and never compares usage with any window (890-926).
- probe_llm for non-AMD only lists models (local.py:570-609). Only AMD start-up checks context_window (amd_runtime.py:38-39).
- how_to_run.md sends generic-server users to section 6, which lists ALAN_LLM_NUM_CTX=16384 and reads as if Alan sets the window. There is no minimum-context line for LM Studio, llama-server or vLLM anywhere in the file; the troubleshooting rows on context are AMD or Ollama only.

Non-default setting: ALAN_LLM_BASE_URL pointing at a non-Ollama server.

Inferred, not confirmable from code: how each server treats an over-long prompt (reject or truncate), and that vLLM-style servers reject prompt + max_tokens above the model limit, which the 24,000-token plan budget (plan_generator.py:73) would trigger.

One correction to the scenario: with a 4,096-token window the roughly 5,000-token m1_plan prompt runs first, so the likelier first symptom is a failed or garbled plan before the interview, not a failure on the first answer. An evaluator-only failure needs a window between about 4,500 and 5,000 tokens. Medium stands: a broken setup that Health shows green, on a non-default path.

**Fix (as corrected).** 1. Add to how_to_run.md section 6 for non-Ollama servers: load the model with at least 16,384 tokens of context (32,768 if the plan budget is rejected), and note that ALAN_LLM_NUM_CTX has no effect there. 2. In the generic branch of _invoke_local, compare usage.prompt_tokens with estimate_prompt_tokens(messages) and log a warning when the reported count is far below the estimate, mirroring the Ollama truncation warning. 3. Optional: have probe_llm read the context size where the server exposes it and flag values below ALAN_LLM_NUM_CTX on the Health page.

### LLM-9: The 'hold' flag is dropped on the voice path, so five minutes of silence after 'give me a moment' completes the interview (found in passing, not a model call)

- Verdict: confirmed. Severity: high (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/orchestrator_service.py:823-827 (compare 1249-1257), 1069; backend/alan/api/alan_sessions.py:747-754; frontend/src/pages/interview/Room.tsx:382-391; Alan_tech/backend/alan/services/alan/orchestrator_service.py:837-841,1084-1092

**Scenario.** The candidate answers and adds 'give me a minute'. Alan says to take their time. Nothing is said for 300 s. The room submits the silent clip, the server answers 'hold', and the room ends the interview and scoring starts.

**Evidence.** _advance_turn returns isWait=True with no next turn for a hold, but submit_utterance builds a new result without that key, so the API computes completeAvailable = True and Room calls finish(). Reproduced with stubbed services on a scratch database: result keys are nextTurn, supersededPreviousAnswer, transcript; completeAvailable is True. Only the text-only /turns route keeps the flag. On that route, in Alan only, the next answer would reuse the same sequence number (last interviewer turn + 1) and fail the unique constraint; Alan_tech numbers from the highest turn instead. toDo.md lists only the missing tests for pause handling, not this defect.

**Second reviewer.** Confirmed in both projects, and it is worse than rated.

1. The drop: _advance_turn returns {nextTurn: None, candidateTurnId, isWait: True} for a hold (Alan orchestrator_service.py:1249-1257). submit_utterance builds a new dict with only transcript, nextTurn and supersededPreviousAnswer (823-827; Alan_tech 837-841). The route computes completeAvailable = next_turn is None and not pick(result,'isWait'), which is True (alan_sessions.py:752-753). Room.tsx:382-391 treats only completeAvailable === false as a hold and otherwise calls finish(), which completes the session.

2. The trigger: brain_orchestrator.py:429-446 returns the hold for any EMPTY transcript while mode is waitingAfterAnsweredPause. That mode is set when the evaluator returns an answer plus a wait request (1232-1272).

3. Not only five minutes of silence: the room submits on onNoSpeech after 300 s (Room.tsx:44, 201, 205-209) and also on onAutoEnd after any sound that trips the loudness detector (answerCapture.ts:243-270, 286-293). A cough, chair or typing during the pause that Whisper transcribes to nothing (vad_filter=True, speech_to_text_service.py:257) ends the interview within seconds. Inferred: that Whisper returns empty text for such a clip.

4. The Room comment at lines 41-43 says a silent stretch never ends the interview, so this is a broken intent, not a design choice. toDo.md lists only missing tests for pause handling.

5. Fix dependency, Alan only: candidate_seq is last interviewer turn + 1 (line 1069). After a hold stores a candidate turn at that number, the resume turn reuses it and fails uq_turns_session_seq; the resume branch has no eval row, so the IntegrityError is re-raised as a 500 and Retry fails the same way. Alan_tech numbers from the highest turn when fidelity mode is 'improved', its default (1084-1092, 1473-1480).

Severity: the interview ends early and irreversibly, the queued question and all remaining stages are never asked, and scoring runs on a partial interview. It depends on the model flagging answer-plus-wait, which is unmeasured. Under the stated definitions this is high, not medium.

**Fix (as corrected).** Both projects: in submit_utterance add `"isWait": result.get("isWait")` to the returned dict (when truthy). Alan additionally: number the candidate turn from the session's highest sequence_num, as Alan_tech's _max_sequence_num does; without this the first spoken turn after a hold fails with a 500. Add one test that drives answer-plus-wait, a silent utterance, then a spoken resume through the /utterance route and asserts completeAvailable is false on the hold and the queued question is returned on the resume.

### LLM-10: Known item, worse than described: the 15-minute background wait applies to every model call, and waiting scoring jobs can occupy both job workers

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:537-568,586-587; backend/alan/services/alan/claim_extraction_service.py:322,560; backend/alan/services/alan/brain/plan_generator.py:233,266,346; backend/alan/queues.py:44; Alan_tech/backend/alan/queues.py:448-460

**Scenario.** Two stations share one Ollama GPU. Candidates A and B have finished and are being scored while C is interviewing; both job workers sit inside scoring jobs that advance one call per gap in C's interview. D arrives at the second station: D's plan job does not start until a scoring job completes, so 'preparing' can run well past 15 minutes, and then each of D's own calls can wait again.

**Evidence.** The 900 s cap sits inside every background call. A session with an uploaded résumé makes the claim-extraction call and then the plan call, plus a possible parse retry and coverage retry, and each can wait 900 s separately. Post-interview scoring makes five or more background calls under the same rule and runs on the same pool as plan jobs: ALAN_JOB_WORKERS=2 threads, first come first served, in both projects. toDo.md section 4 gives the figure as 'up to 15 minutes'.

**Second reviewer.** The mechanics are confirmed, but most of this is the item already in toDo.md section 4, and the written scenario is narrower than it reads.

Confirmed:
- _wait_for_live_priority runs inside every background _call_once (brain_llm_client.py:537-568, 586-587), so the 900 s cap (config.py background_max_wait_s) is per call, not per job. A plan job with M0 + M1, plus a parse or coverage retry, can wait 2 to 4 times 900 s. The toDo's 'up to 15 minutes' understates the worst case.
- Plan and scoring jobs share one pool. Alan: ThreadPoolExecutor(max_workers=job_workers), default 2, FIFO (queues.py:44). Alan_tech: start_workers with n = job_workers and claim_next ordered by next_run_at, created_at with no queue priority (queues.py:211-220, 448-460). Post-session scoring is one job of five or more background calls.

Narrower than claimed:
- The wait ends as soon as no live call has run for 60 s (live_priority_window_s), so the full 900 s per call needs an interview with no gap that long.
- The wait is skipped entirely in AMD mode (returns 0.0).
- A single station used one candidate at a time is unaffected.
- The four-candidate scenario needs two scoring jobs, a live interview and a new arrival all overlapping on one Ollama GPU.

What is new beyond the toDo: plan jobs queue behind scoring jobs. This also applies in AMD mode. Two candidates finishing together occupy both workers for the length of scoring (4 to 5 minutes measured on the Mac), and the next candidate's plan cannot start until one finishes. ALAN_JOB_WORKERS and ALAN_LLM_BACKGROUND_MAX_WAIT_S are manual workarounds; how_to_run.md gives no guidance on concurrent candidates.

Medium for multi-station use only. Treat as an extension of the known toDo item (already_in_todo=true), not a separate new gap.

**Fix (as corrected).** Smallest: stop plan jobs waiting behind scoring. Alan: give ALAN_CLAIM_EXTRACTION_JOB_QUEUE its own small executor (1 or 2 threads). Alan_tech: order claim_next so claim-extraction rows are taken before post-session rows, or reserve one worker for that queue. Then make the live-priority wait a per-job budget: pass a deadline through the job's calls so the total wait is capped at ALAN_LLM_BACKGROUND_MAX_WAIT_S, and use a much shorter cap for m0/m1 calls than for scoring, because a candidate is waiting on them. Update the toDo.md wording from 'up to 15 minutes' to per call.

### LLM-11: A missing or deactivated prompt row shows the candidate a raw internal error

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain/prompt_store.py:58-66; brain/response_evaluator.py:182-194; backend/alan/services/alan/orchestrator_service.py:1283-1291; backend/alan/main.py:237-246; backend/scripts/seed.py:282-308

**Scenario.** The operator deactivates m4_evaluator_fast or dynamic_followup while editing prompts. The next candidate sees the internal message on their first answer or first follow-up, and Retry keeps failing until the row is reactivated.

**Evidence.** get_system_prompt_with_model raises RuntimeError. That is not an 'interviewer unavailable' error, so _to_candidate_facing_error returns it unchanged and the catch-all handler sends HTTP 500 with the exception text ('[PromptStore] no active system_prompt for key=... run scripts/seed.py'). Room shows that text with a Retry button. The start-up seed creates a row only when none exists for the key, so a row switched off in AI Prompts stays missing; the Health page lists it but nothing blocks interviews. Only appears after an operator action.

**Proposed fix.** Map a prompt-load failure to the generic candidate message and raise an operator alert. Block 'Start interview as candidate' while the Health page reports missing prompt keys.

### LLM-12: Model requests to localhost follow the machine's HTTP proxy settings

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:341; backend/alan/api/local.py:587,598; backend/alan/amd_runtime.py:59

**Scenario.** The interview machine has HTTP_PROXY exported (an office set-up) and no internet. Every model call and the Health probe go to the unreachable proxy: Health says 'unreachable' although Ollama is running, and the first plan fails.

**Evidence.** The clients are created with httpx defaults (trust_env on). Checked locally with the project's own httpx 0.28.1 and no network: with HTTP_PROXY set and NO_PROXY unset, the transport chosen for http://localhost:11434 and http://127.0.0.1:8090 is HTTPProxy; with no proxy variables it is a direct connection. Only appears on a machine with a proxy configured.

**Proposed fix.** Create the model and gateway clients with trust_env=False (or an explicit no-proxy setting) so local addresses are always reached directly.

## Session lifecycle and recovery

Area: session lifecycle, background jobs and recovery. Alan audited first, then the differences in Alan_tech. Nothing in either project was changed.

Verdict: the uninterrupted path (create, plan, interview, complete, score) and restart recovery hold up in the code. The lifecycle is not airtight once anything interrupts or fails. I found 11 gaps: 5 high, 5 medium, 1 low. None is a blocker for an uninterrupted interview.

The high ones:
- LIFE-1 (both): reloading or closing the interview tab abandons the session for good. The candidate restarts at question 1 after a new plan wait.
- LIFE-2 (Alan only, reproduced): resuming an in-progress interview rolls it back to "ready", so the first answer after any resume is refused. Alan_tech already has the fix.
- LIFE-3 (both): an interview is scored only if the candidate's browser calls /complete. Any other ending leaves a transcript that nobody can score.
- LIFE-4 (both): a failed plan ends on a screen with no retry, no automatic retry and no signal to the operator.
- LIFE-5 (both): one failed claim extraction is never retried; the plan is then written from regex date ranges and shows as "ready".

Taken together, LIFE-1 and LIFE-2 mean no mid-interview interruption is recoverable in Alan: if the leave request lands the session is abandoned, and if it does not, the resume dead-ends.

The medium and low ones cover the plan wait running before consent and device check rather than alongside them, duplicate plan jobs on reload (Alan only), no priority between scoring and a waiting candidate's plan, scoring failures the operator must spot and fix by hand, no protection against a re-sent answer or a second tab, and a sweeper keyed on creation time.

Limits: no browser, model server or app server was run. LIFE-2's server side was reproduced with stand-in objects on each project's own .venv (script: /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit/repro_b20.py). The real databases were read with sqlite3 -readonly only. Findings marked "inferred" say which part rests on browser or LLM-server behaviour.

Alan_tech differences in this area: a durable job table with dedupe of plan jobs (so LIFE-7 does not apply), the resume fix (so LIFE-2 does not apply), and a deterministic plan for the technical track. Everything else applies to both.

### Checked and found sound

- Alan backend/alan/main.py:66-120 - start-up recovery re-enqueues sessions whose plan is queued/running and sessions in 'processing'; both jobs are safe to run again (existing-plan check at claim_extraction_service.py:493-502, per-step skips at post_session_pipeline_service.py:393-438).
- Alan_tech backend/alan/queues.py - jobs are rows in alan_local_jobs, claimed atomically, orphaned 'active' rows are reset at start-up, retries are scheduled by next_run_at instead of sleeping in a worker, and plan jobs are deduped by session id (claim_extraction_service.py:151-152).
- frontend/src/pages/interview/InterviewFlow.tsx:233-267 - the status poll keeps running through a server outage during planning (shows 'Status check failed' and carries on), so a restart mid-planning is not a dead end for the candidate.
- backend/alan/services/alan/orchestrator_service.py:1001-1234 - a turn's writes are deferred into one transaction, so a failed evaluator call stores nothing and the same answer can be re-sent; Room.tsx:339-349 re-sends it automatically after 5 s and 30 s.
- frontend/src/api/client.ts:129-181 - no client-side fetch timeout, so a slow model turn cannot make the browser abort and re-submit on its own.
- backend/alan/services/alan/orchestrator_service.py:413-483 - /start refuses while the plan is in flight or failed, and resolves the first question before any side effect; a second /start on an in_progress session resumes at the latest question (448-535).
- backend/alan/services/alan/orchestrator_service.py:1337-1375 and post_session_pipeline_service.py:72-108 - a duplicate /complete is a no-op transition and same-session scoring runs are serialised; the client treats the 422 as done (InterviewFlow.tsx:352-355).
- frontend/src/pages/interview/InterviewFlow.tsx:167-182, 339-341 - the leave beacon is armed only in the room step and is removed before /complete, and leave_interview ignores sessions that are not in_progress (orchestrator_service.py:1397-1402), so a normal finish is never turned into an abandon.
- backend/alan/services/alan/brain/brain_llm_client.py:107-158 with config.py:99 - per-call timeouts are multiplied by 4 (plan 16 min, scorer 8 min, evidence 4 min, evaluator 60 s). Recorded maxima in data/alan.db (plan 101 s, scorer 105 s, evidence 70 s, evaluator 42 s) are inside them.
- backend/alan/services/alan/abandon_stale_sessions_service.py and session_service.py:799-810 - the sweeper only touches in_progress sessions, uses a 24 h cutoff, and its conditional update cannot overwrite a session that completed in the meantime.
- backend/alan/services/alan/brain/evaluator_warm_up.py and brain_llm_client.py:405-498 - prompt warm-up runs on a daemon thread and never raises, so it cannot delay or fail /start or plan completion.
- backend/alan/services/alan/alan_mixpanel_service.py, audit_log_service.py, dyte_service.py - the helpers called on every lifecycle transition make no outbound network calls; recording state is in-process and is rebuilt on a miss after a restart.
- backend/alan/db.py:33-43 - SQLite runs in WAL mode with a 30 s busy timeout, so background job writes do not fail live-turn writes.
- Alan_tech backend/alan/services/alan/session_service.py:660-679 - a device-check re-run keeps an in_progress session in_progress (reproduced: status stays 'in_progress', no status writes).
- Alan_tech backend/alan/tech/plan.py:318-404 - the technical-track plan is built without a model call, so those candidates do not wait on plan generation; the optional polish runs in the background and is skipped once the interview has started.
- frontend/src/lib/tts.ts:115-118 - a watchdog ends speech playback if the browser never reports the end, so the closing turn cannot hang completion.
- frontend/dist in both projects was built (28 Nov 00:40) after the last change to InterviewFlow.tsx, Room.tsx and Screens.tsx (27 Nov), so the served UI matches the sources audited.

### LIFE-1: Reloading or closing the interview tab abandons the session for good; the candidate restarts from question 1 with a new plan

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/InterviewFlow.tsx:166-182; Alan/backend/alan/services/alan/orchestrator_service.py:1377-1437; .../services/alan/session_service.py:106-108, 273-283, 321; .../services/alan_interview/load_problem_usecase/__init__.py:35-46, 84-92 (identical in Alan_tech)

**Scenario.** Default settings. A candidate at question 9 watches 'Alan is thinking...' for 30 s (recorded turns averaged 21.6 s, max 42.4 s) and presses refresh, confirming the browser's generic 'Reload site?' prompt. The session becomes abandoned. After the reload they press Continue, wait for a whole new plan (90 s recorded; minutes for a domain plan), redo consent and the device check, and start again at question 1. The first eight answers stay in an abandoned session that is never scored (LIFE-3).

**Evidence.** While the step is 'room', a pagehide listener posts /leave with keepalive (InterviewFlow.tsx:173-175). leave_interview moves an in_progress session to 'abandoned' (orchestrator_service.py:1397-1424). 'abandoned' has no outgoing transitions (session_service.py:108) and create_session only reuses non-terminal sessions (282-283), so the next POST /sessions creates a new session with a queued plan (321). The resume path described at InterviewFlow.tsx:13-15 is reachable only when the leave request is not delivered. Inferred part: that Chrome/Edge fire pagehide and deliver the keepalive request on reload or close, which is what the code is written for. If the request is not delivered, Alan falls into LIFE-2 instead.

**Second reviewer.** The code does what is claimed, in both projects, under default settings.

- **Beacon:** while the step is `room`, a `pagehide` listener posts `/leave` with `keepalive` and the bearer token. The served bundles in `frontend/dist` contain it in both projects.
- **Abandon is terminal:** `leave_interview` moves an `in_progress` session to `abandoned`, which has no outgoing transitions.
- **Re-entry starts over:** after the reload the flow boots to the intro, and `create_session` only reuses a non-terminal session, so a new `created` session is inserted with its plan `queued`. The route then enqueues a fresh plan every time; `load_problem` also treats `abandoned` as a fresh launch and resets the step to 1.
- **Old answers are stranded:** scoring is only enqueued from `complete_interview`, and rescore only targets `completed`/`failed` sessions. The abandoned session's answers stay stored but cannot be scored.
- **Resume path is defeated:** consent, device check and `/current_turn` all support an `in_progress` session, so resume would work if the beacon did not fire first.

I could not refute it. The only inferred part is that Chrome/Edge fire `pagehide` and deliver a same-origin keepalive request on reload or close; that is standard behaviour and exactly what the code is written for.

Two nuances, neither of which changes the verdict:
- Deliberately closing the tab is arguably intended, since the Leave dialog says the interview cannot be resumed. The real gap is reload.
- The candidate is not locked out. They can restart at once, so it costs the whole interview so far plus a new plan wait, not the result.

Severity stays high: all answers so far are lost and the stall is far over 10 seconds, triggered by an ordinary reaction (refresh) to a 30-42 s silent wait that toDo.md itself records. It is not in toDo.md or how_to_run.md.

**Fix (as corrected).** **1. Both projects — stop abandoning on `pagehide`.** In `frontend/src/pages/interview/InterviewFlow.tsx:173-177`, remove the `pagehide` listener that calls `api.leave(sessionId, true)`. Keep the `beforeunload` prompt, and keep the explicit Leave button calling `/leave` (terminal). Rebuild `frontend/dist`. The session then stays `in_progress`, and the existing resume path picks it up: `create_session` returns it, consent and device check accept it, and the room restores the question from `/current_turn`. Sessions never returned to are still closed by the 24-hour sweeper. Lingering `in_progress` rows do not hold up other candidates' planning, because live priority is activity-based (`brain_llm_client.py:398-403`).

**2. Alan only — prerequisite.** Alan's device-check re-run unconditionally writes `device_check` then `ready` (`session_service.py:650-659`), so a resumed interview would have every turn refused with "Cannot submit a turn while session is ready" (`orchestrator_service.py:695`, `988`). Port the guard Alan_tech already has (`Alan_tech/backend/alan/services/alan/session_service.py:660-680`): when the status is `in_progress`, refresh the device metadata only and return ready. In Alan_tech that guard is active by default (`ALAN_FIDELITY_MODE` defaults to `improved`, `config.py:251-253`).

**3. Verify.** The reload-and-resume path through the room has no direct test (toDo.md section 4); add one covering reload at turn N → same session → same question.

**Smaller alternative (backend only):** let `create_session` revive a session abandoned with reason `candidate_left` within N minutes. This needs a new `abandoned → in_progress` transition and still needs step 2 in Alan, so option 1 is safer.

### LIFE-2: Alan only: resuming an in-progress interview rolls it back to 'ready', so the first answer after a resume is refused

- Verdict: confirmed. Severity: high (reported as high). Projects: Alan. Size: S.
- Where: Alan/backend/alan/services/alan/session_service.py:606-612, 650-659; .../orchestrator_service.py:694-695, 448-453, 546-554; Alan/frontend/src/pages/interview/InterviewFlow.tsx:297-301; .../Room.tsx:59-61, 172-176. Fix already present at Alan_tech/backend/alan/services/alan/session_service.py:660-679 (test: Alan_tech/backend/tests/test_gap_b20_resume.py)

**Scenario.** Default settings, Alan. A candidate's browser crashes at question 6, or the model server stops and they reload from the 'Interviewer unavailable' screen. They reopen the link, redo consent and the device check, and Alan repeats question 6. They answer it and get 'This interview is no longer in progress - Cannot submit a turn while session is ready', with no button. A second reload leads to the Ready screen, where Start shows a raw database error; only a second press of Start resumes. Opening the same interview in a second tab and passing its device check ends the first tab's interview the same way.

**Evidence.** record_device_check accepts an in_progress session as a re-run (606-610) and then writes status 'device_check' and 'ready' unconditionally (650-659). Reproduced with stand-in objects on Alan's .venv: status after the re-run is 'ready', status writes ['device_check', 'ready']; the same script on Alan_tech leaves 'in_progress' with no status writes. The resume flow goes from the device check straight to the room without calling /start (InterviewFlow.tsx:297-300). submit_utterance refuses any status other than in_progress with a 422 (orchestrator_service.py:694-695), and the room treats that as the end (Room.tsx:172-176). A later /start takes the 'fresh' path because the status is 'ready' (448-453), overwrites started_at (546-547) and then fails inserting turn 1 on uq_turns_session_seq (554).

**Second reviewer.** The code does what is claimed and the scenario is reachable with default settings in Alan; I found no guard, fallback or doc instruction that handles it.

**What the code does**
- Alan's `record_device_check` accepts an `in_progress` session as a re-run and then writes status `device_check` and `ready` with no check on the current status. The comment above it says "status doesn't roll back", but it does.
- I reproduced this independently with stand-in objects on Alan's .venv: final status `ready`, status writes `['device_check', 'ready']`. The same script on Alan_tech leaves `in_progress` with no status writes.
- Alan has no `fidelity_mode` gate here at all; `fidelity_mode` is only read in `config.py` and `brain_orchestrator.py`.

**Why the candidate hits a dead end**
- On a resume the frontend goes from the device check straight to the room without calling `/start`.
- The room recovers the question through `current_turn`, which has no status guard, so the question plays normally.
- The answer is then refused with a 422 by both submit paths, before anything is stored.
- The room treats that 422 as terminal and shows "This interview is no longer in progress" with the raw reason and no button.

**The follow-on failure on a second reload**
- Status is now `ready`, so `/start` resolves to the "fresh" mode, overwrites `started_at`, and inserts turn 1 again.
- That insert fails on `uq_turns_session_seq`; the generic handler returns the raw exception text as a 500.
- The status flip to `in_progress` was already committed, so a second press of Start resumes.

**One narrowing on reachability**
An ordinary reload or tab close while in the room is not a resume: the `pagehide` beacon calls `/leave`, which abandons the session. The resume path is reached when:
- the browser or machine crashes, or the LAN drops, so the beacon never arrives;
- the candidate reloads from the "Interviewer unavailable" screen, where the beacon listener is no longer attached; that screen has no button and says "Please try again later", so reloading is the natural move;
- the same link is opened in a second tab, which kills the first tab's interview at its next answer.

The unavailable-screen reload is the natural recovery path when the local model server hiccups, which is why this stays high.

**Docs**
`how_to_run.md` and `toDo.md` say nothing about this (searched for reload, resume, reopen).

Alan_tech still has the same rollback when `ALAN_FIDELITY_MODE=production`, which is non-default.

**Fix (as corrected).** Port the Alan_tech early-return branch into Alan's `record_device_check` (`Alan/backend/alan/services/alan/session_service.py`), placed after the missing-permissions return and before the `device_check` status write.

When `session.status` is `in_progress` the branch should:
- persist only `device_metadata`;
- append a `session.device_check_rerun` audit entry;
- call `prepare_dyte_meeting` inside a try/except to re-issue the recording token;
- return `{session, ready: True, missing: [], dyteAuthToken}` without touching the status.

`prepare_dyte_meeting` is identical in both projects and has no status guard, so the branch works unchanged.

The early return is safer than merely skipping the two status writes, because the existing failure path after `prepare_dyte_meeting` reverts the status to `consent_pending`, which would also break an in-progress session.

The gate can stay on `fidelity_mode == "improved"` (Alan's default) for parity with Alan_tech, or be unconditional.

Port `Alan_tech/backend/tests/test_gap_b20_resume.py` as well. It needs the `improved_mode` fixture from `Alan_tech/backend/tests/conftest.py:15-24`, which Alan's tests do not have.

No frontend change is needed. As optional hardening, `resolve_start_interview_mode` could treat a `ready` session that already has turns as a resume.

### LIFE-3: An interview is scored only if the candidate's browser calls /complete; any other ending leaves a transcript nobody can score

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/orchestrator_service.py:1337-1375; .../brain/brain_orchestrator.py:1121-1157; .../post_session_pipeline_service.py:232-236; .../session_service.py:99-108; .../abandon_stale_sessions_service.py:67-98; Alan/frontend/src/pages/interview/Room.tsx:248-255; .../InterviewFlow.tsx:339-362, 500-503

**Scenario.** (a) Alan says 'thanks, that's everything'; the candidate closes the tab while it is still speaking and confirms the browser prompt. The session is abandoned with every question answered. (b) The model server stops at question 14; the candidate sees 'Interviewer unavailable' and goes home. In both cases the operator finds the transcript and audio but no scores and no report, and the Rescore dialog reports 'enqueued for 0 session(s)'.

**Evidence.** The only route to 'processing' is complete_interview, called by the browser after Alan's closing sign-off has finished playing (Room.tsx:248-255, InterviewFlow.tsx:339-350). When the brain ends the interview it returns the sign-off with interviewComplete=True but the session stays in_progress (brain_orchestrator.py:1121-1157). During the sign-off the leave beacon is still armed. On an evaluator outage the room switches to the 'unavailable' screen without completing (InterviewFlow.tsx:500-503). The sweeper turns leftovers into 'abandoned' after 24 h without scoring them. Rescore accepts only completed or failed sessions (post_session_pipeline_service.py:232-236), and 'abandoned' has no outgoing transition (session_service.py:108).

**Second reviewer.** The code does what is claimed, in both projects, under default settings. I could not find any guard, fallback, UI action or doc instruction that scores a session which did not go through the browser's /complete call.

**What I confirmed**
- **One route into scoring.** `post_session.enqueue` for a first-time score is called only from `complete_interview`. The two other callers are start-up recovery (only sessions already `processing`) and rescore (only `completed`/`failed`).
- **The closing turn does not change status.** The brain returns the sign-off with `interviewComplete=True`; `submit_turn` only passes that into the turn view as `awaiting=interview_complete`. The session stays `in_progress`.
- **The leave beacon is armed during the sign-off.** The room calls `finish()` only after sign-off playback resolves, and only then does the flow leave step `room`. Until then `pagehide` sends `/leave` with keepalive, and `leave_interview` abandons any `in_progress` session.
- **`abandoned` is a dead end.** It has no outgoing transition, so `/complete` is refused. Rescore filters it out and the dialog reports "Rescore enqueued for 0 session(s)".
- **The sweeper abandons without scoring.** It runs at server start and then daily, keyed on `created_at` older than 24 h.
- **Not already known.** Neither `toDo.md` nor `how_to_run.md` mentions this.

**Scenario (a) is exactly as described.** The default sign-off is about 31 words, roughly 10 s of speech that tells the candidate the interview is over. Closing the tab in that window and confirming the browser prompt ends in `abandoned` with every question answered. That the candidate confirms the prompt is inferred browser behaviour; the rest is from code.

**Scenario (b) is real but somewhat milder than stated.**
- The room first re-sends the answer twice (after 5 s and 30 s) before showing "Interviewer unavailable".
- The session is then left `in_progress`, not abandoned, because the beacon is removed once the step leaves `room`.
- The candidate can therefore resume by re-entering: `create_session` returns the existing non-terminal session and the room recovers the current question. This holds until a sweep runs more than 24 h after the session was created, which can happen at the next server start.
- Nothing tells the candidate or operator this; the screen only says "Please try again later." If nobody returns, the operator has no action to score the 14 answered questions.

**Things the reviewer did not mention**
- The scoring pipeline already supports incomplete interviews (an INCOMPLETE verdict and a deterministic incomplete scorecard), so scoring a partial transcript is feasible.
- Resuming a session whose last turn was the sign-off does not complete it. `get_latest_interviewer_turn` sets `complete` only when status is already `completed`, so the room re-speaks the sign-off and starts listening again.
- A tab closed during the short "Wrapping up…" step, before `/complete` returns, leaves the session `in_progress` with no beacon. It ends the same way after 24 h.

**Severity stays high.** A fully answered interview can end with no scores and no report, and the UI offers no recovery. The transcript and audio are kept, which is why it is not a blocker.

**Fix (as corrected).** Three small changes, same in both projects; the first is the minimum.

1. **Let the existing Rescore action accept unscored sessions.** In `enqueue_rescore_for_targets` (`post_session_pipeline_service.py:232-236`), add `ABANDONED` to the accepted statuses, and optionally `IN_PROGRESS` sessions that have at least one candidate turn.
   - It sets status through `_update_session` with no transition check (`:240`, `:484-490`), so no state-machine change is needed.
   - `run()` is idempotent, and the scoring pipeline already produces an INCOMPLETE verdict for cut-off interviews.
   - A missing `duration_seconds` is tolerated (`brain_scoring_pipeline.py:2009`).
   - Update the docstring and the dialog text in `SessionDetail.tsx`.

2. **Stop abandoning a finished interview.** In `leave_interview` (`orchestrator_service.py:1398`) and in the sweeper, check whether the latest interviewer turn is the closing sign-off (stage id `closing`, or brain stage index past the plan end). If so, run the `complete_interview` body (`processing` plus enqueue) instead of abandoning.
   - This is safer than enqueueing at the moment the brain emits the closing turn. That would flip status while the browser is still playing the sign-off and uploading the last recording chunk.
   - If enqueue-at-closing is preferred anyway, the frontend already tolerates the resulting 422 from `/complete`.

3. **Make resume complete a finished session.** In `get_latest_interviewer_turn` (`orchestrator_service.py:639`), return `awaiting=interview_complete` when the latest turn is the closing sign-off and the session is still `in_progress`. The room then calls `/complete` on resume instead of listening again.

Optionally add a line to the troubleshooting table in `how_to_run.md`: after "Interviewer unavailable", the candidate can re-enter within 24 h to continue.

### LIFE-4: A failed plan ends on a screen with no retry; there is no automatic retry and the operator is not told

- Verdict: confirmed, narrowed. Severity: high (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/claim_extraction_service.py:573-592; .../brain/plan_generator.py:244-253, 289-305; .../brain/brain_llm_client.py:110-113, 122, 140, 574-576, 981-986; Alan/backend/alan/config.py:99; Alan/frontend/src/pages/interview/InterviewFlow.tsx:234, 242-245, 546-548; .../Screens.tsx:40-41

**Scenario.** Default settings. A candidate presses Continue on a domain interview. The local model returns a 17-stage plan with one enum misspelt beyond repair, or the model server is restarting. After minutes of spinner the candidate sees 'Interviewer unavailable ... Please try again later' and leaves. The operator hears about it from the candidate; the Health page shows the job as completed.

**Evidence.** A plan that is unparseable after one retry, fails schema validation (no retry at all), or hits an unreachable model raises PlanGenerationError (plan_generator.py:244-305). _generate_brain_plan catches it, marks the plan FAILED and returns normally (claim_extraction_service.py:573-592), so the queue records the job as completed and never retries. The poll moves the candidate to step 'unavailable' on planFailed (InterviewFlow.tsx:242-245); that step is outside the polling list (234) and renders a message with no button (546-548): 'We're facing a technical issue on our side and are working on a fix. Please try again later.' Regeneration happens only if the candidate reloads and presses Continue again. If the model server hangs instead of failing, the plan call may run 240 s x 4 = 16 minutes, twice (brain_llm_client.py:110-113, 122; config.py:99), with a spinner and no cap. While the circuit breaker is open (30 s after 5 failures of any call) a new plan fails at once (575-576, 981-986). How often a local model writes an invalid plan is unknown: data/alan.db holds 3 m1_plan calls and no m1_domain call.

**Second reviewer.** The core is real in both projects: a failed M1 plan is terminal for that page load, nothing retries it, and the candidate lands on a screen with no button and wording that sends them away. Four points are narrower than claimed.

1. "The operator is not told" is overstated. The Health page does show the job as completed (confirmed), but the failure is recorded: a logger.exception in the server log, an audit event session.plan_generation_failed, and the session review page shows "Plan Status: failed" plus the stored error text. Nothing pushes it to the operator, so they still have to go and look.

2. The trigger rate is unmeasured and the only recorded evidence is clean. Both databases hold 4 plan calls (3 m1_plan in Alan, 1 m1_tech in Alan_tech), all successful, and every session is "ready". No m1_domain plan has ever run. Several guards already sit in front of schema_mismatch: JSON mode on by default, parse-or-repair, key/enum normalisers, stage-type coercion, and one larger-budget retry on unparseable output. What is left unguarded is a schema_mismatch (zero retries) and a transient server failure.

3. The causes an operator can see beforehand are already surfaced. An unreachable server or a missing model shows on the Health page, and AMD mode refuses to start if its preflight fails. Section 5.6 of how_to_run.md tells the operator to run one background and one domain interview end to end, which would expose a model that systematically cannot write a plan. Only the sporadic per-candidate failure and a mid-session server reload are undetectable in advance.

4. The hang arithmetic is right but it is a separate, abnormal condition. 240 s x 4 = 960 s per attempt, 2 attempts per brain.call; the request is non-streaming with an httpx read timeout. It is partly covered by the how_to_run troubleshooting row for "Plan in progress for many minutes" and by toDo section 4. The preparing screen shows elapsed time and the plan status, so it is not a blind spinner.

In Alan_tech the technical track is not affected in practice: its plan is built deterministically from the problem bank and the m1_tech polish failure is swallowed (tech/plan.py:414-415). The gap applies to the general and domain tracks in both projects.

I keep severity at high for the core. A single bad model output or a model reload during preparation, both plausible on an untested local model, produces a candidate-visible dead end. The only recovery (reload, tick, Continue) is not hinted anywhere in the UI or in how_to_run.md. No answer is lost, since this happens before the interview starts.

One extra defect the reviewer missed affects their proposed fix: re-posting /sessions has a race (see corrected_fix).

**Fix (as corrected).** Minimal, in order of value:

1. Frontend (InterviewFlow.tsx:546-548): give the 'unavailable' step a "Try again" button, shown when a sessionId exists and the interview has not started, that calls createSession() again. Soften the text for this case, for example "Preparing your interview failed. Press Try again, or tell the person running the interview."

2. Backend, needed for (1) to be reliable: stamp plan_generation_status = QUEUED synchronously before POST /alan/sessions returns when the reused session's status is FAILED. The simplest place is SessionService.create_session, where the existing non-terminal session is returned at session_service.py:282. Today the QUEUED stamp happens on a separate daemon thread (alan_sessions.py:201-208 calling claim_extraction_service.py:145), while the frontend polls immediately on entering 'preparing' (InterviewFlow.tsx:260) and bails on planFailed (242-245). A retry can therefore read the stale FAILED and bounce straight back to 'unavailable'. The timing of that race is inferred, not observed.

3. Backend: in PlanGenerator.generate, on schema_mismatch make one more brain.call before raising PlanGenerationError, the same way the unparseable path already retries (plan_generator.py:258-287). This is one extra plan call only on failure.

4. Optional, small: show sessions with plan_generation_status = 'failed' (id, time, plan_generation_error) on the Health page, since the jobs table reports them as completed.

Not needed: "keep polling after planFailed". Nothing flips FAILED back by itself on the default path, so polling would wait for nothing; the button plus the synchronous QUEUED stamp covers it. An operator pre-flight that writes a test plan is already approximated by how_to_run.md section 5.6; a scripted version is a nice-to-have, not part of the minimal fix. The 32-minute hang ceiling is a separate item (timeout multiplier x retries) and should not be folded into this one.

### LIFE-5: One failed claim extraction is never retried: the retry plans from regex date ranges and shows the plan as ready

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/claim_extraction_service.py:117-126, 195-227, 318-333, 395-406, 427-453; .../brain/turing_resume_normalizer.py:84-96; .../brain/claim_normalizer.py:83-95; Alan/backend/alan/queues.py:80-86; Alan/frontend/src/pages/interview/InterviewFlow.tsx:234, 242-245

**Scenario.** Default settings, a candidate the operator added by pasting a résumé. The extraction call returns truncated JSON once. The candidate sees 'Interviewer unavailable' although the retry finishes seconds later. When they reload, the plan shows 'ready', but it was written from rows like '2019-2023' with no employer or role, so a background interview asks generic questions. The operator sees a ready plan; the only trace is an audit entry.

**Evidence.** A pasted or uploaded résumé has no structured entries, so the deterministic path returns None (turing_resume_normalizer.py:95-96) and the m0_claim_extractor call runs (claim_extraction_service.py:318-333). data/alan.db has no m0 row: this call has never run on a local model (the seeded candidate uses the deterministic path). On any failure the service marks the plan FAILED (397), stores regex date-range matches as claim rows (401, 427-450) and re-raises; the queue retries after 5 s (queues.py:86). The retry finds existing_claim_count > 0 (195-202) and skips extraction for good. Those rows hold only raw/start/end (442), so company, title and description are empty when the plan is written (claim_normalizer.py:83-95). Meanwhile the 2.5 s status poll sees planFailed during the 5 s backoff and moves the candidate to the dead-end screen, where polling stops (InterviewFlow.tsx:234, 242-245). The call's budget is 60 s x 4 = 240 s per attempt with a 4,096-token output cap; at the recorded 17 tokens/s a long résumé can approach that (arithmetic, not measured).

**Second reviewer.** The mechanism is real in both projects and I reproduced it on a scratch database with a scripted LLM. Two details of the reviewer's wording are wrong, but neither changes the conclusion.

What the code does (Alan; Alan_tech is the same for non-tech interviews):
- A pasted or uploaded résumé is stored as parsedResume = {resume_text, full_name, ...} with no experiences/education (api/local.py:189-215), so TuringResumeNormalizer.normalize returns None (turing_resume_normalizer.py:95-96) and the m0_claim_extractor call runs (claim_extraction_service.py:318-333).
- On any exception in that block, extract_claims marks the plan FAILED (397), writes regex date-range rows with source_origin='heuristic' and normalized={raw,start,end} (401, 427-450), and re-raises (406). process_claim_extraction_job marks FAILED a second time (125).
- The queue retries after 5 s (Alan queues.py:86; Alan_tech execute_job sets next_run_at = now + 5 s). The retry counts ALL claim rows (195-202), finds the heuristic ones, and takes the resume path (203-227), which never calls M0 again. Attempt 3 and every later re-entry do the same.
- ClaimNormalizer.load_claims reads company_name/title/start_date/end_date/description (claim_normalizer.py:83-95); the heuristic rows have none of those keys, so every employment entry is all-null. On the general track M1 receives only that claims dict (plan_generator.py:493-552); the résumé text is not passed.
- _generate_brain_plan then sets READY and clears plan_generation_error (619), so the admin session page (SessionDetail.tsx:3621) shows nothing.
- Frontend: the 2.5 s poll sees planFailed during the 5 s backoff, sets step 'unavailable' (InterviewFlow.tsx:242-245), and the effect stops polling because 'unavailable' is not in the polled steps (234). That screen has no retry control (546-547).

Corrections to the reviewer:
1. The example trigger "truncated JSON once" is usually NOT a failure. parse_or_repair_plan_json repairs truncation (json_repair.py:83-108); in my run a truncated response was repaired and the complete claims kept. Truncation only fails when the repair leaves a partial claim missing a NOT NULL column.
2. Triggers that do fail (each reproduced): unparseable output; valid JSON where one claim omits subtype, source_origin or importance (alan_claims has six NOT NULL columns, giving IntegrityError for the whole batch); any LLM call error.
3. "The retry finishes seconds later" is loose: the retry starts 5 s later and then runs M1, which takes as long as planning takes.

Narrowing that does apply: it needs a text-only résumé containing at least one "20XX-20XX" or "20XX - present" range (with no match, no rows are written and M0 is genuinely retried); in Alan_tech the tech track skips M0 entirely (claim_extraction_service.py:187-196 there), so only background interviews are affected. The transient-FAILED dead end, however, hits any first-attempt failure regardless of the regex.

Severity stays high: a candidate-visible dead end from a single recoverable failure, plus a plan the operator sees as "ready" that was built from empty employment entries. M0 has never run on a local model (no m0 row in alan_llm_calls), and strict NOT NULL persistence with a 7B model at temperature 0 makes a first-attempt failure plausible. It is not a blocker: a reload recovers and the interview runs.

**Fix (as corrected).** Three small changes, both projects.

1. claim_extraction_service.py:195-202 — count only real claims in the idempotency check: add `.where(AlanClaim.source_origin != "heuristic")`. Queue attempts 2 and 3 then re-run M0. No delete is needed; a later successful run just adds real rows.

2. Keep the degraded path as a last resort only. Many M0 failures are deterministic at temperature 0 (the same malformed claim each time), so fix 1 alone would turn today's "degraded but runs" into a permanent FAILED. Either:
   - make persistence tolerant: in _persist_claims skip non-dict items and items missing claim_id/category/claim_text, and default subtype, source_origin and importance, so one bad claim does not fail the batch; or
   - after the final attempt, plan from the fallback rows but leave a marker (keep plan_generation_error set to something like "planned from fallback claims: <reason>" instead of clearing it at line 619, plus an audit entry) so SessionDetail shows it.
   If the heuristic rows are kept, delete them or exclude them from ClaimNormalizer.load_claims once real claims exist, so M1 is not handed all-null employment entries.

3. Stop the transient FAILED from stranding the candidate. Smallest and safest is frontend-only: in InterviewFlow.tsx keep polling when 'unavailable' was reached via planFailed, and return to the flow when planFailed clears (add a flag so the step stays in the polled set at line 234). This avoids threading attempt numbers through the queue. The backend alternative (write FAILED only on the last attempt) needs the queue to pass attempt/max_attempts to the processor: Alan's in-process queue does not expose them; Alan_tech's ClaimedJob has them but does not pass them on.

### LIFE-6: The plan wait runs before consent and the device check, not alongside them as how_to_run.md says

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/InterviewFlow.tsx:247-255; .../Screens.tsx:103-157, 656-665; Alan/how_to_run.md:509-521

**Scenario.** Default settings. A candidate presses Continue and watches a progress bar for 90 s (recorded) or about 4 minutes (estimated for a domain plan) with a step list stuck on 'Session created'. Only then do consent, the device check and the speech test begin, adding a minute or two that could have overlapped the wait.

**Evidence.** The flow leaves the Preparing screen only when planReady is true (InterviewFlow.tsx:248-254), so consent, the device check and the speech test cannot start until the plan is written. The pieces to overlap them already exist: the poll runs on the consent, device and ready steps (234), the Ready screen disables Start and shows 'plan in progress' (Screens.tsx:660-665), and /start refuses while the plan is in flight. how_to_run.md describes the overlapped flow ('m1_* finishing before the candidate has completed the device checks'), which the code does not do. On the Preparing screen the step list never advances, because the session status stays 'created' throughout planning (Screens.tsx:115-116), and the candidate is shown internal labels ('M0 claim extraction + chronology', 'M1 plan (status: running)', the tag 'non_technical_authenticity_screen').

**Second reviewer.** Code does what is claimed, in both projects (InterviewFlow.tsx and Screens.tsx are byte-identical in Alan and Alan_tech per diff -rq). InterviewFlow.tsx:217-220 always goes to step 'preparing' after POST /sessions, and 247-255 leaves it only when s.planReady is true (or the session is already in_progress). planReady is false while plan_generation_status is queued/running (session_service.py:386-400). Nothing server-side requires this order: record_consent (session_service.py:410-466) and the device check (603-612) have no plan gate and CREATED -> CONSENT_PENDING is an allowed transition (session_service.py:70-72); only /start is gated (orchestrator_service.py:412-420). The overlap machinery is already there: the poll runs on consent/device/ready (InterviewFlow.tsx:234), planFailed on those steps routes to 'unavailable' (243-245), and ReadyScreen disables Start and shows 'plan in progress' (Screens.tsx:660-664). Stuck step list confirmed: no code ever sets SessionStatus.PREPARING (grep: only the transition table and enum reference it), so status stays 'created' and Screens.tsx:115-116 yields current=0 for the whole wait. Internal labels confirmed at Screens.tsx:140-141 ('M0 claim extraction + chronology', 'M1 plan (status: ...)') and 148-149 (tags 'created' and interviewType = 'non_technical_authenticity_screen', constants.py:9). Docs describe the overlapped flow: how_to_run.md:509-510 ('Pass the device check ... Wait for "plan ready", press Start') and 519-521. Recorded m1_plan avg 90.1 s / max 101.5 s in Alan/data/alan.db matches the scenario. The wait length itself is the known toDo item 'Plan before the candidate arrives'; what is new here is the missed overlap, the frozen step list, the internal labels and the doc mismatch. Medium is right (degraded experience, no failure). In Alan_tech the technical track is much less affected (m1_tech recorded 15 s, no M0).

**Fix (as corrected).** Frontend only, same file in both projects. (1) In createSession (InterviewFlow.tsx:218-220) go to 'consent' instead of 'preparing' unless the session is being resumed; keep the existing poll, which already handles planFailed and terminal statuses on consent/device/ready. (2) On ReadyScreen, while !planReady, show the elapsed time/progress bar that PreparingScreen has today, because 'plan in progress' with a disabled button and no movement is its own dead-looking screen. (3) If the Preparing screen is kept for any path, compute the step from planGenerationStatus alone (drop the status==='created' clause at Screens.tsx:116) and replace the two descriptions and the two tags with plain wording. (4) Until then, correct how_to_run.md:509-510 and 519-521 to say the plan wait comes first. Two things to check when doing (1), both inferred: the evaluator warm-up that fires when the plan becomes ready (claim_extraction_service.py:615-621) today overlaps consent/device and would instead overlap the first seconds after Start; and on a CPU-only model host the Whisper speech test would compete with the plan call for CPU.

### LIFE-7: Alan only: every re-entry starts another plan job, so a reload during planning runs a second full plan generation

- Verdict: confirmed. Severity: medium (reported as medium). Projects: Alan. Size: S.
- Where: Alan/backend/alan/api/alan_sessions.py:200-208; .../services/alan/claim_extraction_service.py:141-157, 493-502, 595-608; Alan/backend/alan/queues.py:44, 61-65 (Alan_tech passes job_id=session_id at claim_extraction_service.py:151-152)

**Scenario.** Default settings, Alan. A candidate has watched the Preparing spinner for two minutes, reloads and presses Continue again. A second plan generation starts next to the first. On a single model the wait grows, or the second call is still running, and has displaced the warmed evaluator prompt, when the candidate gives their first answers. Each further reload adds another job.

**Evidence.** POST /sessions enqueues claim extraction on every call, for new and reused sessions alike (alan_sessions.py:200-208). enqueue passes no job_id (claim_extraction_service.py:147-153), so the dedupe in queues.py:61-64 never applies, and the pool has two workers (queues.py:44). A second job started while the first is inside the plan call finds no plan row (493-497) and makes its own plan call. Whichever finishes second fails on uq_plan_session and is logged as 'brain plan generation failed'. This is the same root cause as the known item 'a plan that is already ready flips back to queued', with a different effect. Inferred part: how much the second call slows the first depends on how the model server handles two concurrent requests.

**Second reviewer.** Alan only, as claimed. POST /alan/sessions enqueues on every call (alan_sessions.py:200-208), including when create_session returns the existing non-terminal session (session_service.py:273-283). A reload does take that path: the flow boots to 'intro' (InterviewFlow.tsx:144-162) and Continue calls createSession -> POST /sessions (198-215). ClaimExtractionService.enqueue passes no job_id (Alan claim_extraction_service.py:147-153), so the dedupe in queues.py:61-64 (key is None) never applies; Alan_tech passes job_id=session_id (diff line 150a151,152). Pool is 2 workers (queues.py:44; ALAN_JOB_WORKERS is 2 in config.py:245, .env.example and the project .env). Second job: claims already exist -> resume path (182-228) -> _generate_brain_plan finds no plan row (493-497) -> a second full M1 call; both plan calls are background and the background semaphore is 2 (brain_llm_client.py:333-334), so both reach the model server together. The later finisher's INSERT violates uq_plan_session (alan_interview_plan.py:42; row is only looked up 'if existing', 596-599) and is swallowed as 'brain plan generation failed (resume path)' (222-227). Two things the reviewer did not mention, both from the code: (a) if the duplicate M1 call itself fails (for example a timeout under contention) it stamps the session FAILED (566 -> _mark_plan_status FAILED) even though the first job has already stored a good plan; the poll then shows planFailed and /start returns 503 (session_service.py:390-401, orchestrator_service.py:421-435) until the candidate re-enters. (b) the duplicate job skips the READY stamp and warm-up, so no harm there. Inferred part (unchanged): how long two simultaneous plan calls take on one model, and whether the tail of the second call delays the first live answers. Medium is right: needs a reload during the 90 s wait, which the frozen Preparing screen (LIFE-6) invites.

**Fix (as corrected).** In Alan's ClaimExtractionService.enqueue: first return early (no stamp, no job) when a non-scaffold AlanInterviewPlan row exists for the session; that also fixes the known 'ready plan flips back to queued' item. Otherwise call enqueue_job(..., job_id=session_id) and stamp QUEUED only when it returns True. Do not simply add job_id and keep stamping QUEUED first: if the live job has already written READY but its future is not yet done (it is still in warm_up_evaluator / metrics, claim_extraction_service.py:621-626), the re-entry stamps QUEUED, the enqueue is deduped, and nothing ever sets READY again, leaving the candidate on 'plan in progress'. Alan_tech has that same small window today (stamp at its line ~145, dedupe on a still-'active' row in queues.py enqueue_job) and should get the same reordering.

### LIFE-8: Scoring and plan jobs share two workers with no priority, and the live-priority gate reopens 60 s after the last live call

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/queues.py:44, 89 (Alan_tech queues.py claim_next orders by next_run_at, created_at only); Alan/backend/alan/services/alan/brain/brain_llm_client.py:333-334, 531-568, 585-588; Alan/backend/alan/config.py:100, 139-140, 245

**Scenario.** Back-to-back interviews on the Ollama default. A finishes and scoring starts. B presses Continue a minute later; B's plan call shares the model with A's scoring calls, so the 90 s wait grows to several minutes. If two sessions are being scored, or a Rescore by challenge id is running, both workers are taken and B's plan does not start until one finishes; a reload by B then leaves a ready plan showing 'queued' for minutes. Later, when B speaks for more than about a minute, a queued scoring call (15-105 s recorded) starts and B's next reply waits behind it.

**Evidence.** Both queues run on one pool of ALAN_JOB_WORKERS=2 in first-in order (queues.py:44, 89), and both use one background semaphore of ALAN_LLM_MAX_CONCURRENT=2 (brain_llm_client.py:333-334, 585-588). A plan job that a candidate is waiting on has no precedence over a scoring job nobody is waiting on. Recorded scoring is five calls totalling about 4.2 minutes per session (data/alan.db). In the default mode the gate lets a background call start once no live call has run for 60 s (531-552; config.py:139), whether or not an interview is still running, and a call in flight is not interrupted. toDo.md lists only the opposite direction (a live interview holding a plan for up to 15 minutes). In AMD mode the gate is off (541-544) and only the shared-pool part applies. Inferred parts: how the model server shares one model between two requests, and therefore the size of each delay.

**Second reviewer.** All code facts check out; the size of each delay stays inferred, as the reviewer said. One pool for both queues, FIFO: Alan queues.py:44 and 89 (single ThreadPoolExecutor of job_workers); Alan_tech claim_next orders only by next_run_at, created_at and workers call it with no queue filter. A scoring job holds its worker for the whole pipeline (post_session_pipeline_service.py:95-104 runs run() end to end; recorded per session: evidence 52.6 s + m5_scorer 92 s + summary 73 s + cx 20 s + lightweight 15 s). Rescore by challenge id enqueues one job per session of the challenge (enqueue_rescore_for_targets, 190-247), which can fill both workers. Background calls share one semaphore of 2 (brain_llm_client.py:333-334, 585-588) with no ordering between plan and scoring. Gate: _wait_for_live_priority (537-568) only looks at 'a live call in flight or ended < 60 s ago' (config.py:139). note_live_activity exists for exactly this ('the candidate is speaking', 398-403) but its only callers are the two warm-up paths (423, 461); nothing on the utterance or room path calls it. So an answer longer than roughly 45-50 s (60 s minus Alan's spoken question) opens the gate mid-interview, and after ALAN_LLM_BACKGROUND_MAX_WAIT_S=900 the held call proceeds regardless (550-559). A call in flight is never interrupted. AMD mode skips the gate (541-544), so only the shared-worker part applies there. Defaults confirmed unchanged in both .env files (workers 2, max concurrent 2). Not in toDo: it lists only the opposite direction, and its 'scoring speed ... Nobody is waiting on it' note is what this contradicts. Reachable without two operators: the seed gives one candidate two assignments (how_to_run.md:507-508), so finishing one and starting the other puts interview 2's plan and live turns next to interview 1's 4-5 minutes of scoring. Additional risk, inferred: the live evaluator budget is 15 s x 4 = 60 s (CALL_TIMEOUTS_MS, timeout multiplier 4) against a recorded 21.6 s average / 42.4 s max alone, so sharing the model with a scoring call could push live calls into timeout. Medium is right: it needs a second interview within minutes of the first, and the magnitude depends on the model server.

**Fix (as corrected).** Smallest effective change first. (1) Keep scoring out of a running interview: in _wait_for_live_priority treat 'any session with status in_progress that had a turn or request in the last few minutes' as live for scoring call types (evidence_extractor, m5_*, cx_scorer, interview_summary), and do not apply the 900 s give-up to those while such a session exists; cheapest hook is to call note_live_activity() from the candidate's in-room requests (utterance, current-turn, turn-timing) plus a 30 s keepalive from Room.tsx while listening, since no request is made during a long answer. (2) Plans before scoring: in Alan give ALAN_CLAIM_EXTRACTION_JOB_QUEUE its own single-thread executor; in Alan_tech have one worker claim only the claim-extraction queue (claim_next already accepts a queue list). (3) Make scoring calls yield while a plan call is waiting or running, same gate. No-code stopgap for operators: do not start the next interview, or a Rescore by challenge id, until the previous session shows 'completed'; add that to how_to_run.md section 9. Raising ALAN_LLM_LIVE_PRIORITY_WINDOW_S alone is not a fix: it also lengthens the known toDo item where a live interview holds another candidate's plan.

### LIFE-9: A scoring failure leaves the session 'failed' after two quick attempts; the operator must notice it and rescore by hand

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/post_session_pipeline_service.py:174-183, 393-394, 449-466; .../evidence_extraction_service.py:82-101; Alan/backend/alan/main.py:106, 113-116; .../api/local.py:702-734, 747-765; .../services/alan/reviewer_service.py:511-529; Alan/frontend/src/admin/AlanReviewer/SessionDetail.tsx:3913-3919

**Scenario.** The interview ends and the candidate is thanked. The model returns evidence JSON that cannot be repaired, twice, 10 s apart. The session shows 'failed'. Nothing alerts the operator; they find the red tag in Sessions, look up the submit id on the Assignments page, and type it into Rescore.

**Evidence.** Evidence extraction runs first and any model failure or unparseable JSON raises (evidence_extraction_service.py:82-101). run() then marks the session FAILED (post_session_pipeline_service.py:449-466). The queue allows 2 attempts 10 s apart (181-182). Start-up recovery re-enqueues only 'processing' sessions (main.py:106), and it runs before anything checks the model server in the default mode, so a restart ahead of Ollama fails a stranded scoring job within seconds. The Rescore dialog prefills the submit id from the session payload (SessionDetail.tsx:3913-3919), but that payload has no submitId (reviewer_service.py:511-529), so the operator types it in. The Health payload has no count of failed, stuck or plan-failed sessions (local.py:702-734). In Alan the job list is in memory, lost on restart, and its rows are named 'anon-<number>' with no session id (queues.py:65; local.py:752-764).

**Second reviewer.** The code facts are right, but the trigger is rarer and the failure more visible than described. Right: any evidence-extraction failure raises (evidence_extraction_service.py:82-101) and run() marks the session FAILED and re-raises (post_session_pipeline_service.py:449-466); the job gets 2 attempts with a 10 s backoff (174-183); start-up recovery picks up only 'processing' sessions (main.py:106, same in Alan_tech recover_stuck_sessions) and run.sh only prints a warning when the model server is down before starting the API, so a session stranded mid-scoring can be failed within seconds of a restart; the Rescore dialog's prefill never fires because GET /alan/review/sessions/{id} returns _list_item with no submitId or challengeId (reviewer_service.py:497-529, 677-708; schema alan_review.py:86-99; SessionDetail.tsx:3913-3919); /api/local/health has no session counts (local.py:701-734); Alan job ids are 'anon-<ns>' (queues.py:65). Also: how_to_run.md never mentions Rescore or what to do with a failed session (grep finds nothing). Overstated: (a) the named trigger is unlikely. JSON mode is on by default for this call, parse_or_repair_plan_json already repairs truncated output (json_repair.py:243-258), and the recorded data shows 0 errors in 15 scoring calls with 3 of 3 sessions completed (Alan/data/alan.db); realistic triggers are the model server being down or a restart during the 4-5 minute scoring window. (b) 'Nothing alerts the operator' is too strong: the Sessions list shows a red 'failed' tag and has a Failed filter (SessionList.tsx:42, 320), which is exactly where how_to_run.md:511 sends the operator for the report, and the Health page lists background jobs with a red 'failed' status and the error text (HealthPage.tsx:30, 322-331), though in Alan that list is lost on restart. (c) Nothing is lost and no candidate is affected: transcript and audio are stored and Rescore recomputes everything. Net: an uncommon failure with an undocumented, slightly awkward manual recovery. Medium holds only because the recovery is a manual, undocumented step; it is at the low end of medium.

**Fix (as corrected).** In order of value for effort: (1) add submitId (session.submit_id) to the ReviewerService._list_item payload and schema so the existing prefill works and Rescore is one click; (2) add a short 'A session shows failed' row to the how_to_run.md troubleshooting table: check the model server, then Session page -> Rescore; (3) give the post-session job a longer retry (for example attempts=4, backoff 30 s, i.e. 30/60/120 s) so a model server that is still starting or reloading does not fail the session in 10 s; (4) optionally add counts of sessions in 'failed' and plan 'failed' to /api/local/health and the Health page; (5) Alan only: pass job_id (for example f'post:{session_id}') so the jobs table names the session. Making evidence extraction non-fatal is not needed for this and changes what the report contains; leave it.

### LIFE-10: A re-sent answer or a second open tab is not recognised: the same answer can be stored against the next question

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/api/schemas/alan_sessions.py:338-347; .../services/alan/orchestrator_service.py:1024-1034, 1069, 1179-1208, 1263-1264; Alan/frontend/src/pages/interview/Room.tsx:165-181, 261-285, 445-454

**Scenario.** (a) A LAN candidate's Wi-Fi drops while the server evaluates answer 6. The server stores the answer and question 7; the browser shows 'Network error' and Retry. Retry stores answer 6 again as the answer to question 7, which the candidate never heard, and the interview moves to question 8. (b) The interview link is open in two tabs: both hear the same microphone and submit each answer twice at once, and the two tabs can show different next questions.

**Evidence.** The utterance body carries no reference to the question being answered (schemas/alan_sessions.py:338-347; Room.tsx:278-284). The server attaches each answer to whichever interviewer turn is latest (orchestrator_service.py:1024-1034, 1069). After a network error the room offers Retry, which re-sends the same audio (Room.tsx:177-179, 445-450). There is no per-session lock: two concurrent submits both evaluate; the loser hits uq_turns_session_seq, overwrites the brain state, and returns a next question that was never stored (1179-1208, 1263-1264). Nothing stops two tabs being in the room for one session. Alan_tech numbers turns from the highest sequence, which does not change this.

**Second reviewer.** Confirmed in both projects. The utterance body has no reference to the question being answered except the continuation-only supersedesAnswerToTurnId (schemas/alan_sessions.py:336-345; Room.tsx:278-284), and the endpoint has no idempotency check (alan_sessions.py:710-745). _advance_turn attaches the answer to whichever interviewer turn is latest (orchestrator_service.py:1022-1034, 1069; Alan_tech numbers from the max sequence, which changes nothing here). Scenario (a) follows directly: a sync FastAPI handler keeps running after the client disconnects, so the answer and the next question are stored; fetch failure becomes ApiError 'Network error' (client.ts:154-155), handleApiError keeps the payload and shows Retry (Room.tsx:165-181, 590-600), and retry() re-sends the same audio (445-450), which is then stored and evaluated as the answer to the question the candidate never heard, and the interview moves on one more. The client has no request timeout, so this needs a real connection drop during the model's thinking time (recorded 21.6 s average, up to 42 s per turn, so the window is wide); it applies to a LAN candidate, not to one on 127.0.0.1. Inferred part: that the browser reports the drop as a failed fetch rather than stalling. Concurrency also confirmed: there is no per-session lock; two concurrent advances compute the same candidate_seq, the loser hits uq_turns_session_seq and, when it has an eval row, re-runs the transaction writing only its state over the winner's (1179-1208) and then returns its in-memory next question that was never inserted (1263-1264, 1283). That path is reached by two tabs, and also, more plausibly, by pressing Retry after a brief drop while the first request is still being evaluated. Scenario (b) by itself (two tabs both in the room) is unlikely and would be low; scenario (a) justifies medium: one answer scored against the wrong question and one question skipped, in an uncommon but ordinary situation.

**Fix (as corrected).** Server side, small: add an optional answersTurnId to SubmitAlanUtteranceBody (and the /turns body); Room.tsx already holds it as p.answeredTurn.turnId. In submit_utterance, before transcription, when answersTurnId is present, there is no supersedesAnswerToTurnId, and it is not the latest interviewer turn, do not advance: return the stored latest interviewer turn as nextTurn (the same view current-turn returns). Keep the continuation path exempt, because a continuation whose rollback is not possible deliberately falls through to a normal submit against the latest question (orchestrator_service.py:746-756, 839-843). Then serialise submit_utterance/_advance_turn per session with a keyed threading.Lock, the same pattern as _lock_for in post_session_pipeline_service.py:103, so a retry sent while the first request is still running waits and then takes the 'already answered' branch. A frontend-only stopgap that covers scenario (a) without a schema change: in retry(), call api.currentTurn first and, if its turnId differs from p.answeredTurn.turnId, present that turn instead of re-sending.

### LIFE-11: The stale-session sweeper measures 24 hours from session creation, not from the start of the interview

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/abandon_stale_sessions_service.py:30, 67-74; Alan/backend/alan/main.py:45-63, 167-169; .../services/alan/session_service.py:273-283

**Scenario.** A candidate opens the link on Monday to try the device check and takes the interview on Tuesday. If the daily sweep, or a server restart, falls inside the interview, the session is abandoned mid-conversation and the next answer returns 'This interview is no longer in progress'.

**Evidence.** The sweep abandons in_progress sessions whose created_at is older than 24 h (abandon_stale_sessions_service.py:67-74). It runs at every server start and every 24 h after (main.py:51-63). Locally a non-terminal session is reused indefinitely on re-entry (session_service.py:282-283), so a session can be created one day and interviewed the next.

**Proposed fix.** Use started_at, or the time of the latest turn, for the cutoff.

## Setup, start-up and checks

OPS audit: installing, starting and checking for offline use. Read-only; nothing was changed, no network was used, no server was started. Paths inside "evidence" are relative to the project root named in "where".

Short answer to the area's question: today an operator cannot prove, offline, that the machine is ready. There is no preflight command. The Health page shows that parts exist (LLM reachable, model name in the list, Whisper loaded, prompts seeded) but never runs the path an interview uses, and nothing makes the operator open it: a candidate can start whatever Health says.

14 findings: 1 blocker, 5 high, 5 medium, 3 low.
- Blocker: run.sh calls the package installer on every start. On the pip path that needs the package index, so the documented start command can fail with no internet (OPS-1). I could not run an installer here, so the installer's behaviour is inferred; the launcher code is confirmed.
- High: no functional preflight (OPS-2); a missing Whisper model does not stop start-up and the speech test can be skipped (OPS-3); a candidate on a LAN computer gets no microphone because nothing serves HTTPS, and Alan cannot bind to the LAN at all (OPS-4); the browser's online recogniser is started on every answer even when Whisper is used, so audio leaves the machine whenever a network exists (OPS-5); Alan_tech's Docker code runner is never checked and its failures are scored as the candidate's failures (OPS-6).
- Medium: Python dependencies are unpinned with no lock file (OPS-7); the Windows instructions are wrong about Git Bash and incomplete (OPS-8); three doc statements contradict the code, one of which switches recognition to the online service (OPS-9); camera and whole-screen share are hard requirements missing from the prerequisites (OPS-10); Alan_tech leaves timed-out Docker containers running (OPS-11).
- Low: the speech speed check has no test clip off macOS (OPS-12); nothing ties the served UI to the source (OPS-13); the default LLM address uses the name "localhost", which may cost time per call on Windows (OPS-14).

What is sound: start-up itself makes no internet request when the Whisper model is cached; the backend sends nothing outside the configured LLM server under default settings; the built UI has no external references; frontend versions are locked; seeding, schema upgrade and the AMD start-up refusal behave as documented; 22 setting names and defaults checked in the docs match config.py.

Alan_tech differences that matter here: run.sh has a HOST option guarded by auth (Alan has none), jobs are durable, and the coding track adds the Docker dependency (OPS-6, OPS-11). Everything else in this area is the same code in both projects.

### Checked and found sound

- Start-up does not touch the internet in default mode when the Whisper model is cached: backend/alan/main.py lifespan (152-173) only runs init_db, seed, recovery, sweeper and the preload; backend/alan/services/alan/speech_to_text_service.py:140-143 loads with local_files_only=True before any hub call
- Whisper preload runs on a background thread and cannot block or crash start-up (main.py:134-149; speech_to_text_service.py:172-201)
- Whisper base.en is fully cached on this Mac: ~/.cache/huggingface/hub/models--Systran--faster-whisper-base.en has model.bin (145 MB), config.json, tokenizer.json, vocabulary.txt
- Backend sends nothing outside the configured LLM server under default settings: hosted Anthropic/OpenAI need both an API key and a claude-/gpt- model pin (brain_llm_client.py:928-931, brain_fallback_policy.py:28-35), fallback is off by default (config.py:107), Reality Defender needs an API key (config.py:204), alan_mixpanel_service.py only records local metrics; the project .env files contain no hosted-provider key names
- Built UI has no external references: frontend/dist/index.html in both projects loads only /assets files and no CDN or font URLs appear in the bundles; Alan_tech serves its face model and wasm from /models (frontend/src/lib/faceTracker.ts:28-29, frontend/dist/models)
- UI bundles are currently in step with the source in both projects: dist built 28 Nov 00:40:39 (Alan) and 00:40:44 (Alan_tech), newest source file 00:40:33
- Frontend dependencies are reproducible: exact versions in frontend/package.json and a package-lock.json in both projects
- Seeding is safe to run on every start: reads prompt files as UTF-8, leaves model_id empty so prompts follow the configured model, refreshes only defaults nobody edited (backend/scripts/seed.py:179, 268-324); a seed failure is logged without stopping the API (main.py:123-131) and Health lists missing prompt keys (api/local.py:722)
- Real database Alan/data/alan.db (read-only): 15 seeded prompts, all created by the seed and unedited, none pinned to a model; one model row; 3 completed sessions and none stranded in planning or scoring
- An older database is upgraded on start: init_db adds missing nullable columns (backend/alan/db.py:71-103); SQLite runs in WAL mode with a 30 s busy timeout (db.py:34-44)
- AMD mode refuses to start, with a specific message, when the gateway is unreachable, the deployment is not two models, a lane is missing or shared, the context is too small or reasoning is capped (backend/alan/amd_runtime.py:16-48, 77-82; main.py:161), and it does so before seeding or jobs
- .env handling is consistent: last assignment wins and the real environment wins, in both config.py:31-46 and run.sh:21-27; .env.example and .env.amd.example decode under the Windows default code page (non-ASCII only in comments)
- Docs versus backend/alan/config.py, names and defaults all match for: ALAN_LLM_BASE_URL, ALAN_LLM_MODEL, ALAN_LLM_FAST_MODEL, ALAN_LLM_NUM_CTX, ALAN_LLM_NUM_CTX_MAX, ALAN_LLM_NUM_CTX_FAST, ALAN_LLM_KEEP_ALIVE, ALAN_LLM_WARM_UP, ALAN_LLM_TIMEOUT_MULTIPLIER, ALAN_LLM_MAX_CONCURRENT, ALAN_STT_PROVIDER, ALAN_WHISPER_MODEL, ALAN_WHISPER_PRELOAD, ALAN_WHISPER_DEVICE, ALAN_WHISPER_CPU_THREADS, ALAN_WHISPER_VOCABULARY, ALAN_TTS_PROVIDER, ALAN_TURN_PROFILE, ALAN_AMD_GATEWAY_URL, ALAN_AMD_FAST_LANE, ALAN_AMD_BACKGROUND_LANE, ALAN_AMD_SUPPRESS_THINKING
- The Windows PowerShell start command in how_to_run.md:103 starts uvicorn directly with no installer call, so that path does not have the OPS-1 problem
- run.sh --help exits before any install or build (run.sh:11-14)
- Alan_tech refuses a non-loopback bind while auth is disabled, in run.sh:34-50 and again at start-up (backend/alan/main.py check_bind_safety, backend/alan/security.py:46-60)
- Health reports a Whisper load failure with the error text (speech_to_text_service.py:203-217; frontend/src/pages/local/HealthPage.tsx:180-187)
- The device-check speech test uses the same recognition rule as the interview and reports which side recognised the sentence and how long it took (backend/alan/api/alan_sessions.py:783-855)
- Media file names contain no characters Windows rejects (orchestrator_service.py:785, media_service.py:159)

### OPS-1: run.sh calls the package installer on every start, so the documented start can fail with no internet

- Verdict: confirmed, narrowed. Severity: high (reported as blocker). Projects: both. Size: S.
- Where: Alan/run.sh:3,33,35-38,55; Alan_tech/run.sh:3,57,79; Alan/pyproject.toml:27-29

**Scenario.** A Linux or macOS machine is prepared with the documented manual steps (how_to_run.md:57-61: python3 -m venv, pip install), so there is no uv. On interview day, with no internet, the operator runs `./run.sh`. pip prints retry warnings for several seconds up to a minute or more, then reports no matching distribution for setuptools, the script exits and no server starts. `./run.sh --check-amd` fails the same way. The direct uvicorn command that would work is only written in the Windows section (how_to_run.md:103).

**Evidence.** run.sh runs under `set -euo pipefail` (line 3). Line 33 runs `uv pip install -q --python .venv/bin/python -e ".[dev,whisper]"`, or `.venv/bin/pip install -q -e ".[dev,whisper]"` when uv is absent, unconditionally on every start, before the AMD check (35-38) and before uvicorn (55). pyproject.toml:27-29 declares `[build-system] requires = ["setuptools>=68"]`, so the editable install has to build the project. No offline flag is passed (uv has `--offline` / UV_OFFLINE; pip has `--no-index`, `--no-build-isolation`). Alan/.venv/lib/python3.13/site-packages has no alan_local dist-info and no __editable__ .pth (Alan_tech's has both), so in Alan the next run has a real build to do. INFERRED, not run here (installs were not allowed): pip builds an editable install in an isolated environment and fetches setuptools from the package index each time, failing after its retries when there is no network; uv does the same when the editable is missing or pyproject.toml changed, and only audits without network when nothing changed.

**Second reviewer.** The code claim is real in both projects, but the severity is high rather than blocker, and the reach is slightly different from what was described.

**What the code does (confirmed).** `set -euo pipefail` is on line 3. The install line (Alan/run.sh:33, Alan_tech/run.sh:57) runs unconditionally on every start, before the `--check-amd` branch (Alan 35-38, Alan_tech 59-62) and before uvicorn (Alan 55, Alan_tech 79). No offline flag is passed and there is no `|| true`, so a non-zero installer exit stops the script with no server.

**pip path (no uv on the machine): fails on every offline start.** how_to_run.md never mentions uv, so a host set up from it (Alan/how_to_run.md:57-61) takes this path. I read the installed pip 25.1 source: index pages are always requested with `Cache-Control: max-age=0`, and a PEP 517 project gets its build requirements installed into a fresh isolated environment. Because pyproject.toml:27-29 requires `setuptools>=68`, every `pip install -e .` needs the package index. The exact failure text and timing are inferred, not run.

**uv path: wider than the reviewer said on this Mac.** Neither `.venv` contains pip or setuptools (both were created by uv 0.9.16).
- **Alan:** there is no `alan_local` dist-info or editable `.pth`, so the next `./run.sh` must build the project.
- **Alan_tech:** the editable install is stale. Its `uv_cache.json` timestamp is 30 Oct 2026 20:03, while pyproject.toml was modified 27 Nov 2026 14:28, so uv will rebuild there too.
- **Inferred (uv is a binary, not run):** a rebuild resolves setuptools against the index and errors when offline without `--offline`, even though setuptools wheels are in `~/.cache/uv`. After one online `./run.sh` with pyproject.toml untouched, uv only audits and needs no network.

**Why it is narrower or milder than claimed.**
- The failure is loud and happens when the operator starts the server, before any candidate sits down.
- A one-line workaround exists: start uvicorn directly, as the Windows section already does (how_to_run.md:103).
- The Windows hand-steps never call run.sh, so they are unaffected.
- With uv present and an up-to-date editable install, offline starts work.

It is not in toDo.md or the "verified" section of how_to_run.md.

**Fix (as corrected).** Guard the install line in both run.sh files (Alan:33, Alan_tech:57) so it runs only when needed:

1. Set `NEED_INSTALL=1` inside the existing `if [ ! -d .venv ]` block.
2. Run the installer only if `NEED_INSTALL=1`, or `INSTALL=1` / `--install` was given, or a quick import probe fails: `.venv/bin/python -c "import fastapi, uvicorn, sqlalchemy, httpx, multipart, jwt, pypdf"`.
3. Otherwise go straight on to the AMD check or uvicorn.

The probe needs no network and takes well under a second. The editable install is not needed to start: run.sh does `cd backend` before `uvicorn alan.main:app` and before `python -m alan.amd_runtime`, and Alan's `.venv` has no `alan_local` install at all today.

Also add the direct start command to the Linux/macOS section of how_to_run.md (`cd backend && ../.venv/bin/python -m uvicorn alan.main:app --host 127.0.0.1 --port 8000`, 8100 for Alan_tech), with a note that `./run.sh --install` needs internet.

A lock file and dropping `-e` are optional and belong to the separate OPS-7 item. Verify once by starting with networking off.

### OPS-2: No preflight proves the system works: Health shows that parts exist, and nothing makes the operator look

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/api/local.py:570-609,702-734; Alan/backend/alan/amd_runtime.py:58-71; Alan/backend/alan/api/alan_sessions.py:123-172; Alan/frontend/src/pages/local/HealthPage.tsx:139-154,380-421

**Scenario.** AMD mode: both lanes are loaded, `--check-amd` passes and Health is green. The background model returns a plan the parser rejects, or empty content because it spent its budget on reasoning. The first candidate completes the device check and waits on "Alan is preparing your interview" until planning fails. The operator hears about it from the candidate. The same exposure returns after every model reload or reboot, because the only functional test is a full practice interview by voice.

**Evidence.** There is no preflight command: backend/scripts holds only seed, import_prompts, check_speech and alan_face_smoke. Health's LLM check is GET /models (plus /api/tags) and a name comparison (api/local.py:587-608). The AMD check is GET /api/status and GET /models per route (amd_runtime.py:60-69); docs/amd-dual-gpu.md:117-118 states it does not test generated answers. The only probe that generates text is `_self-check`, inside a collapsed panel with a manual Run button (HealthPage.tsx:380-396). It sends a two-line prompt as call type `classification` (services/alan/llm_service.py:61), a live-tier type (brain/brain_llm_client.py:162-171), so the background route that writes the interview plan is never exercised; and the answer is not checked: empty text becomes "{}" (llm_service.py:51) and the probe reports ok. Not checked anywhere: the context window on non-Ollama servers in default mode (brain_llm_client.py:890-926 sends a plain chat request; how_to_run.md:37 lists LM Studio and llama.cpp as supported), a real recording through Whisper, free disk space or a write test in data/ (no disk_usage or os.access call in the backend), whether the UI bundle matches the source, a local voice on the candidate's computer (Screens.tsx:485-490 is a text line; the speaker check is not part of the Continue condition at 594). Only the Health page calls the health endpoint (frontend/src/api/client.ts:226); Assignments and the candidate flow neither show nor depend on it. Start-up logs "[startup] Alan API ready" (main.py:171) whatever the state; in default mode an unreachable LLM is one warning line from run.sh:49-51, and nothing on the Windows path. For default mode the Health page shows no error text for the LLM (the alert at HealthPage.tsx:139 is AMD-only) and how_to_run section 10 has no row for "LLM unreachable" or "missing prompt keys".

**Second reviewer.** The core fact is real in both projects: there is no functional preflight. Several of the supporting claims are wrong or overstated, and the scenario needs a non-default setting, so it is medium, not high.

**What holds up**
- `backend/scripts` has no preflight (Alan: seed, import_prompts, check_speech, alan_face_smoke; Alan_tech adds only backup and create_admin).
- Health only lists models: `probe_llm` does GET `/models` then `/api/tags` and compares names; `probe_amd` does GET `/api/status` and GET `/models` per route.
- The only probe that generates text is `_self-check`, behind a manual Run button in a collapsed panel. It calls `realtime_completion`, whose call type is `classification`, a live-tier type, so the background route is never exercised.
- That probe passes on empty output: empty text becomes `"{}"` and the parsed value is never checked.
- Only HealthPage calls the health endpoint; start-up logs "Alan API ready" regardless of LLM state in default mode.
- No disk-space or write test exists in the backend.

**What is wrong or overstated**
- "A real recording through Whisper is not checked anywhere" is false. The device check has a Speech test (microphone to server Whisper) and Continue stays disabled until it passes. Health also shows the Whisper model as loaded or failed, and `scripts.check_speech` exists.
- "Health shows no error for the LLM in default mode" is overstated. It shows a red "unreachable" badge, orange model tags and a warning when the default model is not listed; only the raw error string is missing.
- "The operator cannot detect it beforehand" is not accurate. `how_to_run.md` section 9 and section 5.6 tell the operator to run an interview as candidate from Assignments. Doing that as far as "plan ready" plus one answer exercises the planner, Whisper and the evaluator in a few minutes. It is manual, and 5.6 says "once", not after every reload.
- The failure is not a silent hang or a lost answer. A failed plan sets `planFailed`, the candidate gets the "Interviewer unavailable" screen before the interview starts, and `/start` returns 503.

**Reachability**
- The scenario as written needs `ALAN_LLM_RUNTIME=amd_dual_gpu`, which is not the default and is not set in either `.env`.
- In default mode both tiers resolve to the same model on the same server (both `.env` files set the two names equal), so the existing self-check does make the planning model generate text.
- "The model returns a plan the parser rejects" is model behaviour, not confirmable from code.

**Fix assessment**
The proposed fix would work but is larger than needed (new script, bundled clip, build stamp, Assignments banner). Extending the existing self-check covers the confirmed holes.

**Fix (as corrected).** Extend the existing `_self-check` instead of building a separate preflight system.

1. **Check the answer.** In `alan_sessions.py`, make the chat probe fail unless the parsed result has `ok` true. Today empty text becomes `"{}"` and passes.
2. **Probe the background route.** Add a second probe that calls `LlmService.batch_completion` (call type `m5_scorer`, background tier and in the think list) with the same check, so the planning lane or model must generate.
3. **Add two cheap local probes.** `SpeechToTextService.status()` must show the model loaded with no error, and a write-then-delete of a temp file under the data directory must succeed.
4. **Add a command.** Move the probe function into a shared module and add `python -m scripts.preflight`, which prints one PASS or FAIL line per probe and exits non-zero on failure.
5. **Make the operator look.** Un-collapse the panel on Health and run it on page load. Add one line to `how_to_run.md` sections 5.5 and 9: run it after every restart or model reload.

Optional: a `--plan` flag that runs the real seeded planner prompt through the real parser. It takes over a minute, so it should not be in the default run.

The bundled audio clip, UI build stamp and Assignments banner are not needed for this gap; the mandatory Speech test already covers real audio.

### OPS-3: A missing Whisper model does not stop start-up; the fallback is the browser's online recogniser and the speech test can be skipped

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/speech_to_text_service.py:127-170; Alan/backend/alan/main.py:134-149; Alan/frontend/src/pages/interview/Screens.tsx:418-420,543-549,594; Alan/how_to_run.md:106-107,533-534

**Scenario.** The operator follows section 3 ("Install without starting the server"), runs the tests, pulls the LLM model and disconnects. The first `./run.sh` therefore happens offline. The server reports ready. The candidate fails the speech test twice with "Alan could not make out any words" and advice about the microphone, then sees a warning and an enabled Continue. In the interview no answer is transcribed. If the machine is online instead, the test passes through the browser's online recogniser and the whole interview is recognised by an outside service.

**Evidence.** The model arrives only as a side effect of the first server start (how_to_run.md:106-107). `_build_model` tries the local cache, then the hub (speech_to_text_service.py:140-143). The cache is the operating-system user's ~/.cache/huggingface, not the project folder. When the model is absent and there is no network, the error is stored, one warning is logged (162-167) and every later transcription returns None, which means the browser's transcript is used; start-up carries on (main.py:146-149, 171). Health keeps the green "on this server (Whisper)" tag because it reads the provider (HealthPage.tsx:162-166), with a red "failed to load" beside it (180-181). In the device check the failure message tells the candidate to check the microphone, because the provider is still "whisper" (Screens.tsx:546-548), and after two failed attempts Continue becomes available (418-420, 594). how_to_run.md:533-534 says "Continue stays disabled until the sentence is understood". The test suite cannot show any of this: tests/conftest.py:21-22 sets ALAN_STT_PROVIDER=client with preload off, and tests/test_local_audio.py:169-185 replaces WhisperModel with a fake. Off macOS, scripts/check_speech.py returns at 106-110 before loading the model unless a clip is given, so no command fetches the model ahead of time.

**Second reviewer.** The code facts are right in both projects (the four code files are byte-identical in Alan_tech; main.py has the same preload at 116-149). A Whisper model that cannot be loaded never stops start-up: _build_model tries the cache then the hub (speech_to_text_service.py:140-143), _get_model stores the error once and logs a single WARNING (162-167), transcribe() returns None from then on (231-233), and lifespan logs "Alan API ready" regardless (main.py:146-149, 171). The sticky _load_error means only a restart retries. In the device check the failure text is the microphone advice because provider is still "whisper" (Screens.tsx:546-548), and after two failures Continue is enabled (420, 594) with only a generic warning (620-626). The backend actually has a "local_recognition_failed" problem code but it is shadowed by "nothing_recognized" when nothing was heard (alan_sessions.py:823-829) and the frontend never reads it (only in types.ts:164). how_to_run.md:533-534 ("Continue stays disabled until the sentence is understood") is stale. check_speech.py:106-110 returns before warm_up when no clip is given off macOS, so on the AMD target there is no clip-free command that fetches or verifies the model.

Narrower than claimed in three ways. (1) It is not undetectable beforehand: the Health page shows a red "failed to load" tag plus the error text in red (HealthPage.tsx:180-187); how_to_run.md 9.1 step 1 (529-530) tells the operator to confirm the model is shown as "loaded"; the troubleshooting row at 573 names exactly this cause and remedy; line 106-107 and 399 say the model downloads on the first server start. An operator who does the documented first start online, or looks at Health, or runs the documented trial interview (section 9, toDo section 1) finds it before a candidate. Detection is passive (nothing forces the look, run.sh warns about the LLM at 49-51 but not Whisper), which is the real gap. (2) Reaching it needs the first server start on that machine/OS user to happen offline (or the download interrupted, or the HF cache lost) - a deviation from the documented order, plausible but not the default path. (3) The "if the machine is online instead" branch is wrong for a missing model: with the server online the second WhisperModel() call simply downloads it and Whisper works. Browser recognition being used when online is not specific to this gap - answerCapture.ts:164 starts SpeechRecognition on every answer regardless of Whisper state - and when it is what passed the test the device check says so ("Recognised by your browser's online service", Screens.tsx:529). That branch applies only to a server with no internet plus a LAN candidate browser that has internet, or a load failure for another reason (wrong model name).

Severity: when it does happen the outcome is bad (misleading mic advice, skip allowed, an interview where nothing is transcribed), but it is detectable beforehand by documented means and requires skipping them, so it does not meet "operator cannot detect beforehand"; medium. Inferred part: that the hub attempt fails promptly (rather than hanging) with no network - it runs in the background warm-up thread so start-up is not blocked either way.

**Fix (as corrected).** Smaller than the proposal; no new ALAN_OFFLINE flag or download_root move needed.
1) backend/scripts/check_speech.py: move the warm_up(background=False) + status["modelError"] check (lines 114-120) above the "no clip" return (106-110), so `python -m scripts.check_speech` with no arguments loads (and, when online, fetches) the model on every OS and exits 1 with the error if it cannot; print "model ready" before the "pass an audio file" message. Add that command to how_to_run.md section 3 as an install step to run while still online, and reword 106-107 accordingly.
2) backend/alan/services/alan/speech_to_text_service.py:164: log the load failure at ERROR with the remedy (run the command above once with a network, then restart). Optionally, only when ALAN_STT_PROVIDER is explicitly "whisper", make the preload synchronous and raise so start-up stops; leave "auto" as is.
3) backend/alan/api/alan_sessions.py:821-829: when status["provider"] == "whisper" and server is None, report problem "local_recognition_failed" even when nothing was heard (currently shadowed by "nothing_recognized"). frontend/src/pages/interview/Screens.tsx:539-549: for that problem show "Speech recognition on the interview computer is not working - please tell the interviewer" instead of microphone advice, and exclude it from speechSkippable (line 420) so the skip is only offered for genuine mishearing.
4) frontend/src/pages/local/HealthPage.tsx:162-166: when h.stt.modelError is set, show the "Speech recognition" tag red ("not working - model failed to load") instead of green.
5) how_to_run.md:533-534 (Alan_tech: 544-545): correct to "Continue stays disabled until the sentence is understood or two attempts have failed".
Apply identically in Alan_tech.

### OPS-4: A candidate on another computer on the LAN cannot do the interview: Alan cannot bind to the LAN, and neither project serves HTTPS, so the browser offers no microphone

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/run.sh:55; Alan_tech/run.sh:34-50,79; Alan/frontend/src/pages/interview/Screens.tsx:339-352,594; Alan/backend/alan/api/local.py:220-247; Alan/docs/amd-dual-gpu.md:109-111

**Scenario.** Alan_tech: the operator turns auth on, sets ALAN_ALLOW_REMOTE=true and HOST=0.0.0.0, and gives the candidate http://192.168.1.20:8100. The candidate signs in, reaches the device check and sees "Camera / microphone unavailable: Cannot read properties of undefined (reading 'getUserMedia')" with a Retry button that cannot succeed. In Alan the page does not load from another computer at all.

**Evidence.** Alan/run.sh:55 hard-codes `--host 127.0.0.1`; there is no HOST variable. Alan's login endpoint issues an admin token to any caller (api/local.py:246), so Alan has no authentication that would make a LAN bind safe. Alan_tech/run.sh:34-50 accepts a LAN address only with ALAN_AUTH_DISABLED=false and ALAN_ALLOW_REMOTE=true, but neither launcher passes certificate options to uvicorn (Alan_tech/run.sh:79), so the page is plain http://<lan-ip>:8100. The device check calls `navigator.mediaDevices.getUserMedia` directly (Screens.tsx:342), turns any error into "Camera / microphone unavailable" (349-351), and Continue needs a stream (594). docs/amd-dual-gpu.md:109-111 says a remote browser "needs a suitable secure origin" and gives no steps; how_to_run.md has no LAN section. INFERRED: Chrome and Edge expose navigator.mediaDevices and screen sharing only on HTTPS or localhost, so on http://<lan-ip> the call throws.

**Second reviewer.** Every code claim checks out, but the scenario needs non-default settings and fails before the interview starts, so it is medium, not high.

What I confirmed by reading the code:
- Alan's launcher hard-codes the bind to 127.0.0.1 and has no HOST variable; Alan has no bind-safety check and its login endpoint hands an admin token to any caller, so there is no safe way to expose it.
- Alan_tech accepts a non-loopback HOST only with ALAN_AUTH_DISABLED=false and ALAN_ALLOW_REMOTE=true, and then starts uvicorn with no certificate options, so the page is plain http://<lan-ip>:8100.
- The device check calls navigator.mediaDevices.getUserMedia with no secure-context guard. Any exception becomes "Camera / microphone unavailable" with a Retry button that repeats the same call, and Continue stays disabled without a stream.
- There is no isSecureContext or location.protocol check anywhere in either frontend.
- Neither how_to_run.md nor toDo.md covers LAN use. The only mention is one sentence in docs/amd-dual-gpu.md saying a remote browser "needs a suitable secure origin", with no steps.

The inferred part is that Chrome and Edge leave navigator.mediaDevices undefined on http://<non-localhost>. That is standard secure-context behaviour and I agree with it; the resulting message would be the cryptic "Cannot read properties of undefined (reading 'getUserMedia')".

Why it is milder than claimed:
- **Not the default.** Both projects bind 127.0.0.1 by default, and both how_to_run.md files tell the operator to open http://127.0.0.1:PORT. Reaching the failure in Alan_tech takes three deliberate changes (HOST, ALAN_ALLOW_REMOTE, ALAN_AUTH_DISABLED=false plus JWT_SECRET and create_admin).
- **Alan is unsupported, not broken.** Through run.sh the page simply does not load from another computer, which is obvious at once; nothing in Alan's docs promises LAN use.
- **It fails early.** The candidate is stopped at the device check, so there is no lost answer and no mid-interview stall. Any operator who opens the LAN URL once sees it.
- **Offline workarounds exist without code changes** (browser behaviour, inferred): an SSH local port-forward from the candidate's computer so the origin is http://localhost:PORT, or the Chrome/Edge "Insecure origins treated as secure" flag for Alan_tech.

What remains real: Alan_tech's launcher offers a remote mode in which an interview cannot be completed, nothing warns the operator (launcher, Health page, how_to_run.md), and the candidate gets an unhelpful message with a Retry that cannot work. An operator who only tests on the server machine would find out when the candidate sits down.

**Fix (as corrected).** The smallest fix is to make the limit visible rather than to build TLS support.

1. **Device check message (both projects, Screens.tsx requestMedia).** Before calling getUserMedia, test `window.isSecureContext` and `navigator.mediaDevices`. If either is missing, show a plain message and hide Retry, for example: "The microphone is only available when this page is opened on the interview computer itself (http://127.0.0.1:PORT) or over HTTPS. Ask the operator." Apply the same guard to the getDisplayMedia call at line 388.
2. **Launcher warning (Alan_tech run.sh).** When HOST is non-loopback, print that browsers on other computers will not offer a microphone over plain http.
3. **how_to_run.md (both projects).** Add a short section saying candidates use Chrome or Edge on the server machine. For a second computer, document two routes that need no internet:
   - An SSH local forward run on the candidate's computer (`ssh -N -L PORT:127.0.0.1:PORT user@server`, then open http://localhost:PORT). This needs no bind change, but in Alan with auth off it gives that computer admin access.
   - For Alan_tech only, pass `--ssl-keyfile` and `--ssl-certfile` to uvicorn with a self-signed certificate made with openssl, and trust it on the candidate's computer.
4. **Optional, larger.** Add ALAN_TLS_CERT and ALAN_TLS_KEY pass-through in Alan_tech's run.sh. Porting auth and LAN bind to Alan is a separate feature and is not needed to close this gap.

### OPS-5: The browser's online speech recogniser is started on every answer, even when Whisper does the recognition

- Verdict: confirmed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/frontend/src/lib/answerCapture.ts:163-204; Alan/frontend/src/pages/interview/Room.tsx:191,305; Alan/frontend/src/pages/interview/Screens.tsx:323-336; Alan/how_to_run.md:391-392

**Scenario.** Default settings. The server machine, or a candidate's LAN computer, still has Wi-Fi or a cable connected during an interview. Each answer's audio goes to the browser vendor's recognition service alongside local Whisper, and nothing on screen says so. With no network at all, no audio leaves, and each turn starts a recogniser that fails with a network error.

**Evidence.** `AnswerCapture.start()` creates and starts SpeechRecognition whenever the browser has it (`if (SR) { ... rec.start() }`, answerCapture.ts:164-204). No option and no server setting is consulted. The interview room (Room.tsx:191, 305) and the device-check speech test (Screens.tsx:323) all go through it. The file's own header says the recogniser "needs an online service in Chrome" (line 17), and how_to_run.md:391-392 gives that as the reason Whisper is the default. No setting turns it off: ALAN_STT_PROVIDER only decides which transcript the server prefers. Health shows green "on this server (Whisper)". The consent text (Screens.tsx:76-80) does not mention an outside service. INFERRED: that Chrome and Edge send the microphone audio to their vendor's service for this interface.

**Second reviewer.** The code does what is claimed, in both projects (answerCapture.ts is byte-identical; Alan_tech's Room.tsx uses it the same way at lines 226 and 344, and both built dist bundles contain webkitSpeechRecognition).

1. Code: AnswerCapture.start() creates and starts the browser recogniser whenever the constructor exists (answerCapture.ts:164-204). Its options are only mimeType, lang and noSpeechTimeoutMs (line 110); nothing about the server's provider is consulted. All three capture sites use it: the answer capture (Room.tsx:191), the keep-listening capture that runs while Alan thinks (Room.tsx:305), and the device-check speech test (Screens.tsx:323).

2. Reachable by default: yes. ALAN_STT_PROVIDER defaults to auto (config.py:178), which resolves to Whisper on the server, and the browser recogniser still runs alongside it. This is deliberate: the server keeps the browser transcript as a fallback when Whisper raises or returns empty text (orchestrator_service.py:705-726), and the room shows it as the live transcript (Room.tsx:194-197, 643-647).

3. No guard or warning exists. The docs say the opposite: how_to_run.md:39 "the browser talks only to Alan", how_to_run.md:44-46 says recognition runs on this server so it does not need the internet and Chrome's own recognition is used only "if Whisper is not installed", and .env.example:45 ties the online service to the "client" setting only. Health shows green "on this server (Whisper)" plus a green "SpeechRecognition" tag (HealthPage.tsx:161-166, 204-214). The speech test says "Recognised on this server" whenever Whisper returned text (Screens.tsx:525-529). The consent list (Screens.tsx:76-79) names no outside service. toDo.md has no entry for it.

4. Severity: high stands, but only on the "nothing may silently send data" clause plus the operator being unable to detect it. It is not a functional failure. With no internet at all nothing leaves, and the failing recogniser is already handled: fatal errors stop the restarts (answerCapture.ts:68, 186, 190) and after 2 s of audible speech with no result the end-of-answer runs on the microphone level alone (lines 126-129, 289). The reviewer's "fails with a network error each turn" is therefore harmless. The leak needs the candidate's computer (server or LAN client) to have a live internet route, which is true of the development Mac and most LANs, and no doc tells the operator to disconnect.

Still inferred (not provable from this code): that Chrome and Edge send the microphone audio to their vendor's service for this interface. The project's own text asserts it (answerCapture.ts:17, how_to_run.md:391-392, .env.example:45).

5. The proposed fix works but is larger than needed: the room already receives the effective provider and ignores it.

**Fix (as corrected).** Smaller than proposed, because the provider already reaches the room.

1. answerCapture.ts: add an option (for example browserRecognizer?: boolean, default true) and wrap the recogniser block at lines 164-204 in it. With it false, recognition stays null, recognizerActive is false, and the existing microphone-level end-of-answer path runs unchanged.

2. Room.tsx: the realtime_token response already carries provider ("whisper" or "browser") (realtime_token_service.py:233, types.ts:252). The boot effect at Room.tsx:464-468 reads tok but ignores it. Store tok.provider in a ref and pass browserRecognizer: provider !== 'whisper' at both capture sites (Room.tsx:191 and 305; Alan_tech 226 and 344).

3. Screens.tsx:323 (speech test): this runs before the room and realtime_token must not be called there, since it marks "room entered". Add one field with the effective provider to a response the device check already has (the session/test status), and pass the same option.

4. Rebuild frontend/dist in both projects; the backend serves dist.

5. Docs and UI: on Health, replace the green "SpeechRecognition" tag with "browser recogniser: not used" when the provider is whisper. Correct how_to_run.md:39 and 44-46 only after the fix is in.

Trade-off to state: this drops the browser-transcript fallback used when Whisper raises or returns empty (orchestrator_service.py:719-726). That fallback never exists offline anyway, and the device-check speech test already blocks Continue when local recognition does not work. If the operator wants the fallback on an internet-connected setup, ALAN_STT_PROVIDER=client keeps the old behaviour.

Interim step if the code change waits: document that the candidate's computer must have no internet route during interviews.

### OPS-6: Alan_tech: the Docker code runner is never checked, and when it is not working the candidate's code is recorded as failing

- Verdict: confirmed. Severity: high (reported as high). Projects: Alan_tech. Size: M.
- Where: Alan_tech/backend/alan/tech/config.py:33-36; Alan_tech/backend/alan/tech/sandbox.py:292-332; Alan_tech/backend/alan/tech/scoring.py:362-384; Alan_tech/backend/alan/tech/workspace.py:123-159

**Scenario.** Technical interview on the AMD machine with no internet. Docker was not started after a reboot, or the two runner images were never pulled. The candidate presses Run on correct code and gets a runtime error or "Time limit exceeded (6s)". Alan's hint logic treats the run as failing. After the interview every hidden test is "Not run" and correctness is 0. Nothing told the operator beforehand.

**Evidence.** In the AMD profile the runner defaults to docker (tech/config.py:34). `_execute` runs `docker run ... <image>` with no `--pull never` (sandbox.py:295-299). Only a missing docker program is reported as sandbox_error (315-316). Any other docker failure that writes to stderr with nothing on stdout becomes the candidate's "runtime_error" (329-331), and an image pull attempt or slow start that outlasts the 6 s or 12 s limit becomes "Time limit exceeded" (313-325). `_run_hidden` (scoring.py:362-384) turns the runs into the hidden-test pass rate without looking at error_kind, so an unusable runner gives 0. A search of Alan_tech's main.py, amd_runtime.py, api/local.py, HealthPage.tsx and run.sh finds no reference to docker or the sandbox. The only way to see a broken runner beforehand is the per-problem Verify action (api/alan_tech.py:180-199). INFERRED: the exact wording and timing of docker's own errors.

**Second reviewer.** The code does what the reviewer says. With the docker runner, any Docker-side failure is recorded as the candidate's own runtime error or timeout, the hidden-test score becomes 0, and nothing in start-up, `--check-amd`, the Health page or `run.sh` checks the runner.

**What the code does**
- **Runner choice:** `tech/config.py:33-36` picks docker whenever `ALAN_LLM_RUNTIME=amd_dual_gpu`, which `run.sh:8-9` exports for `--amd-dual-gpu`.
- **Misclassification:** `sandbox.py:295-299` runs `docker run` with no `--pull never` and never reads `proc.returncode`. Only a missing docker binary gives `sandbox_error` (315-316). Stderr with no JSON on stdout becomes `runtime_error` (329-331), and overrunning the 6 s or 12 s limit becomes `timeout` (313, 324-325).
- **Live effect:** `workspace.py:140-159` stores the run and returns it. `TechWorkspace.tsx:250-257` shows it to the candidate as "runtime error" with the stderr text.
- **Alan's reaction:** `brain.py:1116-1120` counts any `error_kind` toward the failing-run streak. `brain.py:870-874` with `policy.py:55` can have Alan say "It looks like the code stops with <docker's stderr line>".
- **Scoring:** `scoring.py:362-384` ignores `error_kind`, so every hidden case is "Not run", the rate is 0.0, and `scoring.py:83-89` caps coding at 1.0 (`hidden_tests_none_pass`).

**Two things the reviewer understated**
- Even the one `sandbox_error` path (docker binary missing) is treated the same way by the streak logic and by scoring.
- `how_to_run.md` section 5.6 (the AMD acceptance test) asks only for a background and a domain interview. Following it never exercises the runner.

**Scope**
- It needs `ALAN_LLM_RUNTIME=amd_dual_gpu` or `ALAN_TECH_SANDBOX=docker`, and a technical interview with a coding section. On the Mac's own `.env` the runner is local.
- I kept high because the AMD gateway is one of the two named offline modes and docker is the default there. Docker Desktop not running after a reboot, or images never pulled, is plausible. The live damage to the candidate cannot be undone.
- The scoring half is recoverable: `scoring.py:541` deletes hidden runs on rescore and `alan_review.py:46` exposes rescore, so fixing Docker and rescoring restores the hidden-test result.

Not in `toDo.md`. `docs/optimization-review.md:85` already lists the scoring half as High.

**Fix (as corrected).** Smallest safe set, in order of value:

1. **Classify runner failures in `sandbox.py` `_execute` (docker branch).** Add `--pull never` to the `docker run` arguments so a missing image fails at once instead of attempting a pull offline. After the run, if no JSON lines were produced and `proc.returncode` is 125, 126 or 127, return `sandbox_error` with a fixed operator-facing message, and log the stderr rather than returning it. Requiring "no JSON lines" stops candidate code that exits with 125 from being misread.

2. **Keep `sandbox_error` out of the candidate's record.**
   - `workspace.py` `run_visible`: return a neutral "The code runner is unavailable; your code was saved" and do not store a failing run row, or store it with a kind that `brain.py:1107` does not select.
   - `brain.py:1118`: do not count `sandbox_error` toward the streak or `point_to_failure`.
   - `scoring.py` `_run_hidden`: if any run has `error_kind == "sandbox_error"`, return `(None, False)` so no hidden-test cap applies, and add a visible flag on the section saying hidden tests were not run and a rescore is needed.

3. **One pre-flight check.** When `tech_config().sandbox == "docker"`, run a trivial reference function once per language through `Sandbox.run` with a generous timeout. Do it in the start-up warm path and in the Health payload; `--check-amd` can call the same function. Show "Code runner: OK / unavailable (reason)" on the Health page. Refusing technical sessions is optional; the visible Health status is the minimum.

4. **Docs.** Add "run Verify on one coding problem" to `how_to_run.md` section 5.6.

A cold container start counted against the 6 s visible limit is a separate, smaller risk. The pre-flight run also warms that.

### OPS-7: Python dependency versions are not pinned and there is no lock file

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/pyproject.toml:6-21; Alan/run.sh:30,33; Alan/backend/alan/services/alan/speech_to_text_service.py:94-117; Alan/backend/tests/conftest.py:21-22

**Scenario.** The AMD machine is installed days or weeks after the Mac. pip picks newer faster-whisper, PyAV, ctranslate2 or numpy, or finds no ctranslate2 build for that Python. The tests pass. Health shows a gold "browser, needs internet" tag or "failed to load", and offline there is no transcript. Nobody can say which versions were the tested ones.

**Evidence.** Every requirement in pyproject.toml is a lower bound (`fastapi>=0.115`, `faster-whisper>=1.0`, and so on) and neither project has a uv.lock or requirements file. The set the tests passed on exists only inside the Mac's .venv: Python 3.13.9, fastapi 0.162.0, starlette 1.10.0, pydantic 2.14.2, sqlalchemy 2.1.6, faster-whisper 1.2.1, av 19.0.2, ctranslate2 4.9.1, onnxruntime 1.32.0, numpy 2.5.5, huggingface-hub 2.5.0. how_to_run.md:401-403 records that faster-whisper 1.2.1 with PyAV 19 already broke one code path. run.sh:30 asks for Python 3.13 when uv is present and takes whatever `python3` is otherwise. A failed `import faster_whisper` is swallowed and silently turns the `auto` setting into browser recognition (speech_to_text_service.py:94-101, 114-117). The suite runs with recognition set to client and a fake WhisperModel (conftest.py:21-22, test_local_audio.py:169-185), so it passes whether or not the real speech stack works. The frontend is fine: exact versions and a lock file.

**Second reviewer.** The facts hold in both projects. pyproject.toml:6-21 has only lower bounds (the two pyproject files are identical), there is no lock, requirements or constraints file in either project, and run.sh:30,33 (Alan_tech run.sh:54,57) installs whatever resolves on the day. The versions the reviewer lists match the Mac .venv (Python 3.13.9, faster-whisper 1.2.1, av 19.0.2, ctranslate2 4.9.1, numpy 2.5.5). speech_to_text_service.py:96-99 swallows any import error without logging it, and :114-117 then silently selects the browser recogniser. conftest.py:21-22 forces client recognition and test_local_audio.py:169-185 fakes WhisperModel, so no test loads the real model.

Three parts are overstated:
- The suite is not blind to the whole speech stack. test_local_audio.py:100-125 runs the real PyAV and numpy decode path, and the rest of the suite exercises the real fastapi, pydantic and sqlalchemy. Only ctranslate2 and the real Whisper model are untested.
- A missing ctranslate2 wheel is not silent: pip fails at run.sh:33 under set -e.
- The "silent" outcome is visible in three places before a candidate sits down. HealthPage.tsx:165-187 shows "faster-whisper installed: no", a gold "browser — needs internet in Chrome" tag or a red "failed to load" with the error. The device-check speech test names who recognised the words (Screens.tsx:529). how_to_run.md:572-573 has troubleshooting rows, and toDo.md section 1 tells the operator to run scripts.check_speech on the target.

What remains real: the tested version set is recorded nowhere in the project, only in the Mac .venv. When faster-whisper is installed but fails to import, the operator sees "not installed" with no reason, and the documented remedy (pip install again) does not help. This is a setup-time reproducibility risk with a manual workaround, not a candidate-visible failure. No newer version has been shown to break anything; the faster-whisper 1.2.1 / PyAV 19 breakage (how_to_run.md:401-403) shows such drift has happened once.

**Fix (as corrected).** 1. From each project's Mac venv run `.venv/bin/python -m pip freeze --exclude-editable > constraints.txt`. Add `-c constraints.txt` to the install at run.sh:33 and to the install lines in how_to_run.md section 3. State Python 3.13 as the tested version in Prerequisites.
2. Use plain version constraints, not hashes: a hash lock made on macOS arm64 will not match the Linux or Windows wheels.
3. In is_whisper_installed (speech_to_text_service.py:96-99), log the exception and keep its text; return it in status() so the Health page shows why Whisper is unavailable.
4. No new real-model test is needed: scripts/check_speech.py already loads the real model through the same service. It only needs a bundled clip so it runs off macOS (OPS-12).
5. A wheel folder for offline rebuilds is optional.

### OPS-8: Windows: run.sh cannot work from Git Bash as the guide says, the two guides disagree, and the manual path is incomplete

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: M.
- Where: Alan/how_to_run.md:80-104; Alan/run.sh:30,33,37,55; Alan/docs/amd-dual-gpu.md:60-62; Alan_tech/backend/alan/tech/sandbox.py:305-310

**Scenario.** On the Windows AMD machine the operator follows the guide, opens Git Bash and runs `./run.sh --check-amd`. It stops with a missing python3 or a missing .venv/bin/pip. They switch to the PowerShell steps and later find they cannot run the speech check or the timing queries as written. This is found during setup, not in front of a candidate.

**Evidence.** how_to_run.md:82 says "On Windows either run it from Git Bash or WSL". run.sh calls `python3 -m venv`, `.venv/bin/pip`, `.venv/bin/python` and `.venv/bin/uvicorn` (30, 33, 37, 55). docs/amd-dual-gpu.md:60-62 says "Native Windows Alan launching was not implemented". The PowerShell steps (how_to_run.md:84-104 and 231) cover install, start and the AMD check, but not a UI rebuild, the LLM reachability warning, the speech check (bash paths only, and no test clip off macOS: OPS-12) or the sqlite3 one-liners of section 9. In Alan_tech the local code runner passes `preexec_fn` (sandbox.py:305-310), which Python does not support on Windows, so Docker Desktop is mandatory there (stated at Alan_tech/how_to_run.md:114). INFERRED: a Windows virtual environment has a Scripts folder and no bin folder, so the launcher's paths do not exist under Git Bash; under WSL2's default networking a gateway bound to the Windows side's 127.0.0.1:8090 is not reachable; the sqlite3 command is not part of Windows; and on Windows machines where the registry maps .js to text/plain, the UI's module script served through FileResponse (main.py:273) is refused by the browser, giving a blank page.

**Second reviewer.** Two parts are confirmed in both projects.
- how_to_run.md:82 (Alan_tech :84) offers Git Bash, but run.sh hard-codes python3, .venv/bin/pip, .venv/bin/python and .venv/bin/uvicorn (Alan run.sh:30,33,37,55; Alan_tech :54,57,61,79). A standard Windows venv has Scripts\ and no bin\, so the script stops at the install line. This is inferred from the Windows venv layout, but that layout is well established.
- docs/amd-dual-gpu.md:60-62 (Alan_tech :69-71) says native Windows launching was not implemented, while how_to_run.md:80-104 gives a native PowerShell path. The guides do disagree.

"The manual path is incomplete" is overstated:
- UI rebuild is `npm run build`, which is in the PowerShell block and in the troubleshooting row at how_to_run.md:568.
- The LLM reachability warning is a convenience echo; the Health page reports the same thing.
- AMD mode starts from the PowerShell uvicorn line once .env.amd.example is appended (section 5.4), and the PowerShell AMD check is given at :231.
- The speech check needs only the interpreter path swapped. The missing clip is OPS-12.
- The sqlite3 timing query has a UI equivalent described at how_to_run.md:535 (Debug → Latency & Metrics).
- The Alan_tech preexec_fn limit (sandbox.py:305-310) is real, but how_to_run.md:114 already says Windows must use Docker.

Two inferred points are conditional. The WSL2 loopback problem applies only with default NAT networking and the gateway on the Windows side. The .js MIME problem is plausible: main.py:273 calls FileResponse with no media_type, Starlette uses mimetypes.guess_type, Python lets the Windows registry override built-ins, and dist/index.html loads a module script. It needs a machine whose registry maps .js to text/plain, and I could not confirm that from code.

Everything here shows at the first setup step with a clear error, and the working PowerShell steps sit directly below the wrong sentence. That is a documentation error with a documented alternative, not a candidate-facing fault. It applies only if the AMD host runs Windows.

**Fix (as corrected).** 1. Change how_to_run.md:82 (Alan_tech :84) to "run it from WSL, or do the same steps by hand". Alternatively make run.sh work in Git Bash: set a BIN variable to .venv/Scripts when that folder exists, fall back from python3 to python, and start with `$BIN/python -m uvicorn`.
2. Rewrite docs/amd-dual-gpu.md:60-62 in both projects to say Windows uses the manual PowerShell steps in how_to_run.md section 3.
3. Add the PowerShell form of the speech check: `cd backend; ..\.venv\Scripts\python -m scripts.check_speech <clip>`.
4. Next to the two sqlite3 one-liners, say the same numbers are on the session's Debug page, since sqlite3 is not on Windows by default.
5. Add `mimetypes.add_type("text/javascript", ".js")` (and "text/css" for ".css") before the SPA route in main.py as a cheap guard.
6. A run.ps1 or launcher module is optional.

### OPS-9: Three statements in the docs contradict the code; one of them switches speech recognition to the online service

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/docs/amd-dual-gpu.md:148-150; Alan_tech/docs/amd-dual-gpu.md:158-160; Alan/.env.amd.example:2; Alan/README.md:57; Alan_tech/.env.example:119-121

**Scenario.** The operator runs the AMD acceptance test from docs/amd-dual-gpu.md and sets ALAN_STT_PROVIDER=client as it says. Recognition moves to the browser's online service: with internet the candidate's audio leaves the machine, and without it there is no transcript at all. Health shows a gold tag, not a red one, and the setting stays in .env for real interviews.

**Evidence.** 1) The AMD acceptance checklist says "Configure `ALAN_STT_PROVIDER=client` and `ALAN_TTS_PROVIDER=browser`" (Alan docs/amd-dual-gpu.md:149; Alan_tech :159). .env.amd.example:26 sets `auto`, and how_to_run.md:384 explains that `client` means browser-only recognition. 2) .env.amd.example:2 offers "Alternatively enable just the profile with ./run.sh --amd-dual-gpu". With that alone ALAN_LLM_NUM_CTX stays at the 16384 from .env.example:14, so the start-up check (amd_runtime.py:26, 38) accepts a 16,384-token background lane although how_to_run.md:179 calls 32,768 a requirement of the check. 3) README.md:57 says the interview "uses the browser's speech recognition and voice", which is no longer the default. Alan_tech only: .env.example:119-121 lists HOST and PORT as read by run.sh from that file, with `# PORT=8000`; run.sh:34 and :79 read them only from the shell environment and the default port is 8100. Alan_tech how_to_run.md:589 says to keep ALAN_TECH_SANDBOX=docker, but in AMD mode only ALAN_AMD_SANDBOX is read (tech/config.py:34). The "Continue stays disabled" sentence is covered in OPS-3 and the Git Bash sentence in OPS-8.

**Second reviewer.** Each statement is in the files as claimed.

1. The recognition line is the one that matters. docs/amd-dual-gpu.md:149 (Alan_tech :159) tells the operator to set ALAN_STT_PROVIDER=client for the acceptance run. That contradicts .env.amd.example:26 (auto) and how_to_run.md:384 and 391-392, which say client means the browser's online service and no transcript offline. In code, effective_provider (speech_to_text_service.py:114-117) returns client for that value even with Whisper installed. how_to_run.md:136 points readers to that guide as the full background, so following it is plausible.
   It is not silent: HealthPage.tsx:165 shows the gold tag, Screens.tsx:529 says the browser's online service recognised the words, and how_to_run.md:572 has a troubleshooting row. But the speech test can be skipped after two failures (Screens.tsx:418-420), so an offline interview can still proceed with no transcript. Medium is right.

2. .env.amd.example:2 offers `./run.sh --amd-dual-gpu` alone. Then ALAN_LLM_NUM_CTX stays at 16384 (.env.example:14; config.py:103), and amd_runtime.py:26,38 accepts a 16,384 background lane, although how_to_run.md:174-179 presents 32,768 as a requirement of the check. This is low on its own: section 5.4 tells the operator to append the file, and the table in docs/amd-dual-gpu.md states the 16384 default correctly.

3. README.md:57 still says the interview uses the browser's speech recognition. Stale, low.

4. Alan_tech .env.example:119-121 lists HOST and PORT as read by run.sh, with `# PORT=8000`. run.sh:34 and :79 read them only from the shell, and the default port is 8100. An operator who sets HOST in .env for LAN access stays on loopback with no message, so this is the second most useful item to fix.

5. Alan_tech how_to_run.md:589 against tech/config.py:34 is a nit. In AMD mode the default is already docker, and how_to_run.md:114 names ALAN_AMD_SANDBOX correctly.

**Fix (as corrected).** Documentation edits only, plus one optional script change.
1. In docs/amd-dual-gpu.md (Alan :149, Alan_tech :159) replace the sentence with "Leave ALAN_STT_PROVIDER=auto (local Whisper on the CPU) and ALAN_TTS_PROVIDER=browser; the Health page must show recognition on this server."
2. Change .env.amd.example:2 to say the flag alone keeps the 16384 background minimum from .env, and the lines below are needed for the 32768 check.
3. Update README.md:57 to say recognition is local Whisper by default.
4. In Alan_tech .env.example:119-121, either say HOST and PORT are shell variables (`HOST=... PORT=... ./run.sh`) with port 8100, or have run.sh take them through its existing env_value helper.
5. In Alan_tech how_to_run.md:589 write "ALAN_TECH_SANDBOX=docker (ALAN_AMD_SANDBOX in AMD mode)".

The proposed test that every ALAN_ name in the docs exists in code would not have caught item 1, because the name is valid and only the value is wrong. It is optional.

### OPS-10: A camera and whole-screen sharing are hard requirements, and the prerequisites do not mention them

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/session_service.py:614-620; Alan/frontend/src/pages/interview/Screens.tsx:339-352,594; Alan/how_to_run.md:41-48

**Scenario.** The AMD tower has no webcam and is used as the candidate's computer at http://127.0.0.1. The device check shows "Camera / microphone unavailable" and Continue never enables. No interview can start on that machine until a camera is attached. If the first attempt is with a candidate, that is where it is discovered.

**Evidence.** The server marks the device check not ready unless camera, microphone and screen share are all reported available (session_service.py:614-620) and the session does not advance. The browser asks for camera and microphone in one request with no audio-only retry (Screens.tsx:342-345), and Continue is disabled without that stream (594). The prerequisites in how_to_run.md:41-48 list Python, Node, a Chromium browser and the model server only. INFERRED: the browser rejects the combined request when no camera is attached.

**Second reviewer.** The code does what is claimed, in both projects.
- session_service.py:614-620 (Alan_tech :625-629) reports the device check not ready unless camera, microphone and screen share are all true.
- Screens.tsx:342-345 makes one combined video and audio request with no audio-only retry, and it is the only getUserMedia call in the frontend.
- Continue is disabled without that stream (Screens.tsx:594).
- Screens.tsx:393 rejects anything but a whole-monitor share.
- No setting relaxes any of this; there is nothing about cameras in config.py or .env.example.
- how_to_run.md:41-48 does not list a camera, speakers or screen sharing.

That the browser rejects the combined request when no camera exists is inferred, but it is standard behaviour.

It is milder than claimed:
- It only bites when the candidate's computer has no camera, such as a bare tower used at 127.0.0.1. A laptop is unaffected.
- A camera and a shared screen are part of what this product is: a recorded, proctored interview.
- The screen states the requirement. The card is titled "Check your camera, microphone, speakers and screen", and the failure shows "Camera / microphone unavailable" with a Retry button (Screens.tsx:425-437).
- The docs require a trial interview before any candidate (how_to_run.md section 5.6 and section 9; toDo.md section 1), and that trial hits this at the device check. It is not something the operator cannot detect beforehand.

What remains is one missing prerequisite line and an error message that does not say which device is missing.

**Fix (as corrected).** 1. Add one Prerequisites line to how_to_run.md in both projects: the candidate's computer needs a working camera, microphone and speakers, and the candidate must share the entire screen (not a window or tab).
2. Optionally, in requestMedia's catch block (Screens.tsx:349-351), turn a NotFoundError into "No camera or no microphone was found on this computer".
3. Do not add a camera-optional setting as part of this fix. The camera stream also feeds recording and the proctoring checks, so making it optional is a product decision with wider effects than the device check.

### OPS-11: Alan_tech: a code run that times out under Docker leaves its container running

- Verdict: confirmed. Severity: medium (reported as medium). Projects: Alan_tech. Size: S.
- Where: Alan_tech/backend/alan/tech/sandbox.py:292-314

**Scenario.** A candidate writes a loop that never finishes and presses Run three times while debugging. Three containers each hold a core for the rest of the session, on the processor that also runs Whisper. Speech recognition slows and the silence before Alan's replies grows.

**Evidence.** In docker mode the command is `docker run --rm -i ... --cpus 1 ...` with no container name and no time limit inside the container, and `preexec` is None, so the CPU limit used by the local runner is not applied (sandbox.py:292-300). On timeout, `subprocess.run` ends only the docker client process (307-314); there is no `docker kill`. INFERRED: ending the client does not stop the container, so a loop that never ends keeps one processor core busy until Docker is restarted.

**Second reviewer.** sandbox.py:292-300 builds `docker run --rm -i ...` with no --name, no in-container time limit and preexec=None. On timeout, subprocess.run (:307-314) kills only the docker client process and the code returns "Time limit exceeded". There is no `docker kill`, `docker rm` or `docker stop` anywhere in backend/alan; I searched every docker reference. There is no start-up cleanup either, and --rm only removes a container that exits.

The inferred step is that killing the client leaves the container running. I could not confirm that from code, but it is how Docker works: the daemon owns the container, and a SIGKILL to the client cannot be forwarded. The Python harness has no per-case timer (sandbox.py:82-95), so `while True: pass` never ends.

It is reachable by default on the target. In AMD mode the runner defaults to docker (tech/config.py:34; Alan_tech .env.amd.example:23), and Alan_tech how_to_run.md:49 and :114 make Docker mandatory on Linux and Windows.

It is somewhat wider than the scenario. The same path is used with the 12-second hidden-test timeout at submit (api/alan_tech.py:197) and at scoring (tech/scoring.py:372). A never-ending final submission therefore leaks containers without the candidate pressing Run repeatedly, and leaks accumulate across candidates until Docker is restarted.

Each leak is capped at one core and 256 MB. The effect is gradual CPU loss on the machine that also runs Whisper, not an immediate stall, so medium is right. Neither toDo.md nor how_to_run.md mentions it.

**Fix (as corrected).** 1. In the docker branch add `--name alan-run-<uuid4 hex>`.
2. In the `except subprocess.TimeoutExpired` branch call `subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)`, ignoring errors.
3. As a second guard that still works if the Alan process dies mid-run, prefix the in-container command with `timeout -s KILL <ceil(timeout_s)+2>`. Busybox in the two alpine runner images provides it. The outer timeout still fires first and reports the result.
4. Optionally, at start-up remove leftovers: `docker ps -aq --filter name=alan-run-` piped to `docker rm -f`.

### OPS-12: The speech speed check cannot run on the target machine as written: it has a test clip only on macOS

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/scripts/check_speech.py:48-54,105-111; Alan/toDo.md:11

**Scenario.** On the AMD machine the operator runs the command from toDo section 1 and gets "Pass one or more audio files". They have no recording until an interview has been held, so Whisper's speed on that processor is first measured with a person waiting.

**Evidence.** `_say_clip` returns None unless the platform is macOS with the `say` command (check_speech.py:48-54). With no clip the script prints "Pass one or more audio files" and exits 2 before loading the model (105-111). Neither project contains an audio file outside data/ (searched for wav, webm, ogg, mp3, m4a, aiff). toDo.md:11 lists running this command on the target machine as a first step, and how_to_run.md:408 gives it in bash form only.

**Proposed fix.** Record one 15 to 20 second answer in Chrome (webm/opus, the format the interview produces), keep it under backend/scripts/samples, and use it by default on every operating system, printing the expected text beside the heard text. Add the PowerShell form to how_to_run.

### OPS-13: Nothing ties the served UI bundle to the source it was built from

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/run.sh:40-42; Alan_tech/run.sh:64; Alan/backend/alan/main.py:263-274

**Scenario.** Updated source is copied onto the AMD machine over an older folder, and the old dist comes with it because the code travels as files. run.sh skips the build. The server is new and the UI is old, for example without the current speech test, and nothing on screen shows the mismatch.

**Evidence.** run.sh builds the UI only when frontend/dist does not exist or REBUILD_UI=1 is given (run.sh:40-42). The server serves whatever is in dist (main.py:263-274). There is no build stamp and Health shows nothing about it. how_to_run.md:568 lists the symptom and the manual remedy. At the moment both bundles are in step with their source (see checked_ok).

**Proposed fix.** At build time write a stamp into dist (a hash of frontend/src and package-lock.json). In run.sh rebuild when the hash differs. Show "UI build matches source: yes or no" on Health and in the preflight.

### OPS-14: The default LLM address uses the name "localhost"; on Windows each new connection may first wait on an address the server is not listening on

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/config.py:85; Alan/.env.example:3; Alan/run.sh:48; Alan/backend/alan/services/alan/brain/brain_llm_client.py:341

**Scenario.** Windows machine in Ollama mode with the default address. Every reply from Alan would carry about one to two extra seconds of silence before the model is even reached. It applies only to that combination and needs measuring once.

**Evidence.** The default is `http://localhost:11434/v1` in config.py:85, .env.example:3 and run.sh:48 (the AMD profile uses 127.0.0.1 and is not affected). The client is a plain `httpx.Client()` (brain_llm_client.py:341); the installed httpx closes idle connections after 5 seconds (site-packages/httpx/_config.py:178) and connects by trying each resolved address in order (httpcore/_backends/sync.py:208). A candidate's answer takes longer than 5 seconds, so each live call opens a new connection. INFERRED, not measured: Windows resolves localhost to the IPv6 address first, Ollama listens on 127.0.0.1 only by default, and Windows takes about one to two seconds to give up on the refused address before trying the next.

**Proposed fix.** Use http://127.0.0.1:11434/v1 as the default in config.py, .env.example and run.sh. Give the client a longer idle lifetime, for example `httpx.Limits(keepalive_expiry=300)`. Record connection time in the per-reply timing so it is visible.

## Recordings, proctoring and storage

Area: recordings, stored audio, proctoring, identity checks, disk. Both projects read; Alan first, then the diff (the media/identity files differ: Alan_tech has a MediaPipe face tracker, signed media URLs and a bind check; the recording upload, reviewer playback, device check and snapshot code are identical).

What an interview records and uploads (default settings): one audio file per answer (sent with the answer itself); a webcam+mic video in 15-second chunks; one camera JPEG plus a presence result per minute; 12 screen JPEGs in the first two minutes of screen sharing; a network reading per minute; proctoring events. All of these side uploads are fire-and-forget and cannot block the turn loop; the answer audio is written to disk after Alan's reply, in a background thread.

13 gaps found, none of them in toDo.md or the "verified" section of how_to_run.md:
- 1 blocker (Alan only): in Chrome/Edge the presence check sends no result, which the scorer reads as "no face", and a hard rule turns that into verdict FAKE for any background-interview candidate who ticked the optional biometric box. I ran the real scoring functions to confirm the server side. It is in docs/local-alan-roadmap.md as B1 (Open) and is fixed in Alan_tech but not in Alan.
- 1 high: over plain http://<lan-ip> the browser gives the page no camera, microphone or screen share, and neither project can serve HTTPS, so the LAN way of using it cannot pass the device check.
- 8 medium: the session video is stored as one file per chunk and never reaches the reviewer page (reproduced through the route); the reviewer's "Play audio" button does nothing (reproduced); camera and entire-screen share are mandatory with no audio-only path; no disk check or cleanup; enabling the vision model without the face-model files lets the vision model alone produce FAKE; Alan_tech's provisional face heuristics can still force FAKE; an answer that hits a model outage is saved nowhere; the browser's online speech recognition runs even when Whisper is in use.
- 3 low: the report is silent about checks that did not run; a second monitor forces UNCERTAIN without warning; camera frames are stored even when biometric consent is declined.

Direct answers to the area questions: a failed or slow side upload cannot disturb the conversation. Video recording does not compete with the answer upload; it does add continuous video encoding on the candidate's computer, which is the Whisper machine when the candidate sits at the server (not measured). A reviewer cannot replay answers or video from the UI today; the per-answer files are on disk. The only hosted services in these features are opt-in (Reality Defender voice analysis, needs an API key) or plain links in the reviewer UI (app.dyte.io, matching.turing.com).

Not checked: anything needing a real camera, browser or model (none was started); browser behaviour is marked "inferred" in each finding where it carries the argument. Scratch scripts are in /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit/media_area/ ; nothing under either project was changed.

### Checked and found sound

- backend/alan/services/alan/media_service.py resolve_path: refuses '..', absolute paths and symlink escapes (parents check, not string prefix); used by the media route and every write; recording filename is basename'd; session ids are UUID-validated on the routes (api/alan_sessions.py SessionId)
- backend/alan/services/alan/media_service.py upload_stream: writes to a temp file then os.replace, removes the .part file on failure
- backend/alan/api/alan_sessions.py face_snapshot / screen_snapshot routes: 2 MB decoded cap, mime allowlist, per-session ceilings of 120 face and 20 screen frames (face_snapshot_service.py)
- frontend/src/pages/interview/integrity.ts and screenSnapshots.ts: proctoring events, liveness, snapshots and telemetry are all fire-and-forget with catches; recording chunks go through their own serialized promise chain, separate from the answer upload
- backend/alan/services/alan/orchestrator_service.py submit_utterance: the answer audio is stored in a background thread after the reply is computed and wrapped in _safe, so a slow or failed disk write cannot delay Alan's reply
- Default configuration: ALAN_LLM_VISION_MODEL is absent from .env (name check only) and commented in .env.example; the three image-check prompts are then seeded inactive (backend/scripts/seed.py), Tier 4 does not run, and no REAL/passed verdict is written for it (brain_scoring_pipeline.py adds no tier4 block)
- backend/alan/api/local.py fraud_stack_status + frontend/src/pages/local/HealthPage.tsx: the Health page shows which image/voice checks are on, whether face model files are present and whether ffmpeg exists
- backend/alan/services/alan/brain/tier4/audio_pipeline.py + config.py RealityDefenderConfig: voice analysis makes no network call without ALAN_REALITY_DEFENDER_API_KEY (absent from .env by name); it reports NOT_CHECKED
- backend/alan/services/alan/brain/tier4/media_source.py: Tier 4 reads session media straight from disk; HTTP is used only for an avatar stored as an external http(s) URL
- backend/alan/services/alan/alan_mixpanel_service.py: analytics is a local no-op (debug log + counter); session_service.py _resolve_ip_location does no geo-IP lookup; network probes hit the app's own /api/alan/_ping
- backend/alan/services/alan/reviewer_service.py get_face_snapshots: face frames are returned as /api/alan/media URLs via MediaService.signed, so the reviewer's snapshot grid works offline
- backend/alan/db.py: SQLite runs in WAL mode with a 30 s busy timeout, so the per-minute snapshot/telemetry writes wait rather than fail next to a turn write
- Alan_tech frontend/src/lib/faceTracker.ts: the MediaPipe model and WASM are loaded from /models/ (files present in frontend/public/models and frontend/dist/models, about 3.7 MB + 19 MB), the library is bundled by Vite; no CDN is referenced; a load failure shows a banner in Room.tsx
- Alan_tech backend/alan/security.py + api/media.py + api/local.py: media URLs (snapshots, recordings, avatars, resume links) are HMAC-signed and checked when auth is on; non-loopback binds are refused without ALAN_ALLOW_REMOTE and auth
- frontend/src (both projects): no external script, font or model URLs; the only outside addresses are two reviewer links (app.dyte.io in SessionDetail.tsx:880, matching.turing.com in SessionList.tsx:188), opened only on click
- data/media in Alan (listed read-only): 4 session folders holding only utterances (8-14 small files each, 164 KB in total); no recording or face_snapshots folder exists, consistent with no camera-based interview ever having been run

### MEDIA-1: Alan: the face presence check sends no result in Chrome/Edge, so a consenting candidate's background interview is auto-marked FAKE

- Verdict: confirmed, narrowed. Severity: high (reported as blocker). Projects: Alan. Size: M.
- Where: Alan/frontend/src/lib/media.ts:167-197; Alan/frontend/src/pages/interview/integrity.ts:36-41; Alan/backend/alan/services/alan/liveness_service.py:42-47; Alan/backend/alan/services/alan/brain_scoring_pipeline.py:2709-2729; Alan/backend/alan/services/alan/brain/scoring/identity_consistency_scorer.py:47-92; Alan/backend/alan/services/alan/brain/scoring/m5_tiered_rules.py:272-278

**Scenario.** Default settings, Alan, background-screen assignment, Chrome. The candidate ticks the optional box 'I consent to face snapshots being used for identity verification' and gives honest answers for 20 minutes. The report says verdict FAKE, trigger 'identity_lock (identity=1, threshold <=2)', 'Face visible 0% of frames'. A candidate who leaves the box unticked gets a normal verdict, so the result depends on a checkbox. Domain interviews are not affected (their scoring does not use identity).

**Evidence.** computeLiveness only detects a face through window.FaceDetector; without it it returns {} unless the frame is almost black. integrity.ts then leaves clientResult out of the liveness POST. The server stores a missing result as outcome 'not_detected'; build_identity_signals counts such rows as 'face not visible'; with biometric consent and 3 or more checks the identity score becomes 1 (highRisk); Tier-1 rule D2 (identity <= 2) returns FAKE and combine_tiers takes the most severe tier. I ran the real functions with 31 result-less checks (1 entry check + 30 minutes): identity 1/highRisk, evidence 'Face visible 0% of frames', tier1 = FAKE, rule D2; with consent off: 3/unclear and no rule. The served bundle (frontend/dist) contains this FaceDetector path. Biometric consent is optional (api/alan_sessions.py:218, Screens.tsx:185-188). The cause is described as B1 (Critical, Open) in docs/local-alan-roadmap.md:55 and 74-80, but it is not in toDo.md or how_to_run.md, and the roadmap does not mention the FAKE verdict. Alan_tech has the fix (frontend/src/lib/faceTracker.ts); Alan does not. INFERRED: that Chrome and Edge do not expose FaceDetector by default (it sits behind the experimental web platform flag).

**Second reviewer.** The code path is real and I reproduced it; only the severity and one inferred link are off.

**What the code does (all confirmed in Alan):**
- `computeLiveness` only finds a face through `window.FaceDetector`; without it, any frame that is not near-black returns `{}` (`frontend/src/lib/media.ts:167-197`).
- `submitLivenessWithSnapshot` then omits `clientResult` from the POST (`frontend/src/pages/interview/integrity.ts:37-41`).
- The route accepts a body with no `clientResult`, and `record_challenge` stores it as outcome `not_detected`, confidence NULL, `raw_signal {"clientResult": null}` (`backend/alan/services/alan/liveness_service.py:42-58`).
- `build_identity_signals` sends that row down the fallback branch, never counts it visible, but still counts it in `numChecks = len(samples)` (`backend/alan/services/alan/brain_scoring_pipeline.py:2656-2734`).
- With consent and 3 or more rows, the scorer gives base 1 / highRisk (`identity_consistency_scorer.py:47-93`).
- Tier-1 D2 returns FAKE for identity <= 2 (`m5_tiered_rules.py:272-278`), and `combine_tiers` takes the most severe tier (`:159-173`).

**Reachable by default:** yes.
- The tiered scoring path is on: the real `data/alan.db` has an active `m5_scorer_lightweight` row with no challenge id.
- The non-tiered path would do the same, because `counter_rules.py:190` also turns identity <= 2 into FAKE.
- One entry check (`InterviewFlow.tsx:296`) plus one per minute in the room (`integrity.ts:264-266`) gives 3 rows after two minutes.
- Nothing after `combine_tiers` can lower a FAKE; the counter rules and the fraud stack only move the verdict up.

**No existing mitigation:** `toDo.md` and `how_to_run.md` do not mention it. It is only in `docs/local-alan-roadmap.md` as B1 (Critical, Open), which stops at "identity 1 / highRisk" and does not mention the FAKE verdict.

**Why "partly" rather than "confirmed":**
1. **Severity is high, not blocker.** The biometric checkbox is optional and starts unticked (`Screens.tsx:168`, `useState(false)`). A candidate who leaves it alone gets a normal verdict, so an offline interview can run and give a usable result. For a candidate who ticks it, the interview still runs and the transcript, claim assessments, recording and snapshots are kept. The headline verdict and routing are wrong, but the report states the trigger (`identity_lock`, "Face visible 0% of frames"), so a reviewer can see why.
2. **One link is inferred, not provable from code:** that default Chrome/Edge do not expose `FaceDetector`. The project's own roadmap makes the same assumption. With the experimental web platform flag on, the bug would not occur.
3. **The title is slightly loose.** A near-black frame does send a result (`detected: false`), with the same outcome.

**Two things make it worse than the reviewer said:**
- The consent screen tells the candidate the snapshots "never fail an interview automatically" (`Screens.tsx:177-181`), yet ticking the box is exactly what produces the automatic FAKE.
- Alan_tech's frontend fix is not a complete cure. Its tracker-unavailable fallback sends `{detected: false, confidence: 0.1}` (`faceTracker.ts:101-105`), which the unchanged shared scorer also turns into identity 1 and FAKE if MediaPipe fails to load.

**Fix (as corrected).** **Smallest safe fix: one server-side change in `build_identity_signals`, in both projects** (`backend/alan/services/alan/brain_scoring_pipeline.py`; the function is the same in Alan and Alan_tech).

- Gate it on `get_properties().improved`, which exists in both configs and is the default (`ALAN_FIDELITY_MODE=improved`), so the production-parity tests stay untouched.
- Treat a liveness row as "no data" and skip it when either:
  - `raw_signal.clientResult` is None or has no `detected` key, or
  - `challenge_type == 'tracker_unavailable'`.
- Set `numChecks` to the number of rows that carried data, not `len(samples)`.
- The scorer's existing `numChecks < 3` gate then returns 3 / unclear ("Only 0 liveness checks recorded"), D2 does not fire, and `avFailureCount` becomes 0.
- This also covers Alan_tech's case where MediaPipe fails to load.

**Test:** post 3 or more result-less liveness checks through the route with `biometricConsent=true` and assert identity is 3 / unclear and the final verdict is not FAKE. Add the same test for `tracker_unavailable` rows.

**Follow-up, not required to stop the false FAKE:** port Alan_tech's tracker into Alan so identity produces a real signal. That means `frontend/src/lib/faceTracker.ts`, the `media.ts` and `integrity.ts` changes, `@mediapipe/tasks-vision` 0.10.18, and `frontend/public/models` (`face_landmarker.task` plus the wasm folder). The model files are already on disk under Alan_tech, but the npm package must be confirmed present in a local `node_modules` or cache before assuming no download is needed, and `frontend/dist` must be rebuilt.

**Interim, until the code change lands:** add a line to `how_to_run.md` telling the operator to have candidates leave the optional biometric box unticked in Alan.

### MEDIA-2: From another computer on the LAN (http://<lan-ip>) the browser gives the page no camera, microphone or screen share, so the device check cannot be passed

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/Screens.tsx:342 and :388 (same lines in Alan_tech); Alan/run.sh:55; Alan_tech/run.sh:34-50 and :79; Alan_tech/backend/alan/security.py:46-60

**Scenario.** The operator makes the server reachable on the LAN (Alan: uvicorn started by hand with --host 0.0.0.0; Alan_tech: HOST=<lan-ip>, ALAN_ALLOW_REMOTE=true, auth enabled). A candidate opens http://<lan-ip>:8000 in Chrome on another PC. The device check shows 'Camera / microphone unavailable - Cannot read properties of undefined (reading getUserMedia)'; Retry repeats it; the speech test and Continue stay disabled. No interview can start. Nothing on the server or the Health page shows this; it is only visible on the candidate's computer.

**Evidence.** The device check calls navigator.mediaDevices.getUserMedia and getDisplayMedia directly; there is no isSecureContext check anywhere in frontend/src of either project. Neither project can serve HTTPS: uvicorn is started without TLS options and how_to_run.md has no section on LAN use or certificates. Alan's run.sh always binds 127.0.0.1; Alan_tech allows another HOST only with ALAN_ALLOW_REMOTE=true and auth on. INFERRED: browsers expose navigator.mediaDevices only on HTTPS or on localhost/127.0.0.1, so on http://192.168.x.x it is undefined and the call throws.

**Second reviewer.** The code does what is claimed, but the scenario is not reachable with default settings and the limitation is already written down in one project doc, so it is medium, not high.

1. Code behaviour: confirmed. Screens.tsx requestMedia() (line 339-351) calls navigator.mediaDevices.getUserMedia with no guard; shareScreen() (385-403) does the same for getDisplayMedia. Both are inside try/catch, so a missing navigator.mediaDevices becomes the red "Camera / microphone unavailable" alert with the raw TypeError text and a Retry button that repeats it. The Continue button is disabled={!stream || ...} (line 594) and the speech-test button is disabled={!micOk || ...} (line 504), so there is no way past the device check. No isSecureContext check exists in frontend/src of either project, and neither run.sh nor main.py has any TLS option. Screens.tsx is the same at these lines in both projects.

2. Reachability by default: no. Alan/run.sh line 55 hard-codes --host 127.0.0.1 with no HOST variable, and how_to_run.md only ever gives 127.0.0.1 (lines 8, 103). To hit this in Alan the operator must bypass run.sh and start uvicorn by hand with a non-loopback --host, which is undocumented and also exposes the whole admin API with auth off (ALAN_AUTH_DISABLED defaults to true, config.py:243; Alan has no bind check). In Alan_tech it needs three non-default settings together: HOST=<non-loopback>, ALAN_ALLOW_REMOTE=true and ALAN_AUTH_DISABLED=false (run.sh 34-50, security.py 46-60, main.py 86-95). A default install serves only the server machine's own browser, where http://127.0.0.1 is a secure context and the device check works.

3. Existing mitigation: partial. docs/amd-dual-gpu.md says so explicitly (Alan line 109-111, Alan_tech line 119-121): a candidate browser on a remote Alan host "needs a suitable secure origin for microphone access", and that localhost avoids it. But it is one sentence in the AMD doc with no how-to; how_to_run.md, toDo.md, the Health page and the candidate UI say nothing, and the UI message is a raw JavaScript error.

4. Severity: when the operator does enable LAN serving, the result is a total block for every remote candidate, and nothing on the server shows it. But it needs deliberate non-default configuration, fails on the very first attempt from a second computer (so one trial run reveals it), and loses no data. Under the stated rule that non-default-only problems rank lower, this is medium. It matters mainly because the audit's own definition of offline mode includes LAN candidates, which the code as shipped does not support at all.

5. Inferred part (browser behaviour, not confirmable from code): Chrome and Edge leave navigator.mediaDevices undefined on plain-http non-loopback origins. This is long-standing documented behaviour and I consider it reliable. Additional supporting detail found: frontend/src/lib/media.ts lines 73 and 99-103 use crypto.subtle, which is also secure-context-only, so LAN-over-http would break in a second place as well; the same HTTPS fix covers it.

6. Proposed fix: would work, but is larger than needed as a first step, and self-signed certificates must be trusted or clicked through on every candidate PC.

**Fix (as corrected).** Smallest safe step (no TLS work): (a) in Screens.tsx requestMedia(), before calling getUserMedia, check window.isSecureContext and navigator.mediaDevices; if missing, set a plain message such as "This browser blocks the camera and microphone on this address. Open the interview on the interview computer itself, or ask the organiser for the secure (https) address." and do the same in shareScreen(); (b) add a short "Candidates on another computer" section to how_to_run.md in both projects stating that only http://127.0.0.1:PORT on the server machine is supported as shipped, and repeating the sentence already in docs/amd-dual-gpu.md.

If LAN candidates are actually wanted, then add the reviewer's HTTPS path as a second step: locally generated self-signed certificate (openssl, no internet), uvicorn --ssl-keyfile/--ssl-certfile when HOST is not loopback, documented trust or click-through per candidate PC, and one acceptance interview from a second computer. Alan would also need Alan_tech's HOST handling and bind/auth check ported first, since Alan's run.sh cannot bind a LAN address and its auth is off by default. No-code stopgaps for a trial: the Chrome/Edge flag "Insecure origins treated as secure" with http://<lan-ip>:PORT on the candidate PC, or an SSH port-forward from the candidate PC so it browses http://127.0.0.1:PORT (works with the default loopback bind).

### MEDIA-3: The full-session video is saved as one file per 15-second chunk and the reviewer page never shows it

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/api/client.ts:344-351 (Alan_tech :360-367); Alan/backend/alan/api/alan_sessions.py:988-1011; Alan/backend/alan/services/alan/media_service.py:156-164; Alan/frontend/src/pages/interview/integrity.ts:86-115; Alan/backend/alan/services/alan/reviewer_service.py:741-766; Alan/frontend/src/admin/AlanReviewer/SessionDetail.tsx:939-961

**Scenario.** Default settings. After a 30-minute interview, data/media/<session>/recording/ holds about 120 .webm files (roughly 150 MB). The reviewer opens the session's Transcript tab and is told the video is not available yet; it never becomes available. When the candidate sits at the server machine, the browser encodes 720p video for the whole interview on the same CPU as Whisper, for a recording nobody can open from the app.

**Evidence.** The client sends 'file' and 'append=true' but never the 'filename' form field. The route passes filename=None, and upload_recording then makes up a new random name on every call, so each 'append' goes into a brand-new file. Reproduced through the real route with the client's exact form fields: 4 chunks produced 4 files. The reviewer's get_recording returns a URL only from vetting_video_recording.recording_url, which no local code ever sets (the row is created with a meeting id only, services/alan_interview/_platform.py:557-562). The page therefore shows 'Video not yet available ... Dyte uploads asynchronously - check back shortly' and an 'Open in Dyte' link to app.dyte.io. The one fallback that looks at the files (alan_session_media.py:230-231) picks the newest, which is the last chunk. No test posts chunks through the route. The Ready screen's 'recording ready' tag is a server-side flag, not the browser recorder; if MediaRecorder cannot start, integrity.ts:92-95 records nothing and reports nothing. INFERRED: chunks after the first cannot be played on their own (only the first carries the WebM header), and the browser encodes this video in software for the whole interview.

**Second reviewer.** Code does what is claimed, in both projects. Client sends only 'file' and 'append' (Alan/frontend/src/api/client.ts:344-351; Alan_tech :360-367). The route passes filename=None (backend/alan/api/alan_sessions.py:988-1011) and upload_recording invents a new '<ms>-<uuid>.webm' whenever filename is empty, then 'appends' to that brand-new path (services/alan/media_service.py:156-168). integrity.ts:96-114 uploads one chunk per 15 s, so every chunk becomes its own file. Reviewer get_recording (reviewer_service.py:741-766) reads only vetting_video_recording.recording_url; a grep finds no local code that assigns recording_url, so SessionDetail.tsx:939-961 always shows 'Video not yet available ... Dyte uploads asynchronously' plus an 'Open in Dyte' link to app.dyte.io (:880). The only file-based fallback (alan_session_media.py:230-231) takes the newest file, i.e. the last chunk, and is used only by the non-default Tier 4 path. The only tests call upload_recording directly WITH a filename (tests/test_tier4_pipelines.py:858-859); none posts chunks through the route. No session in either data/media has a recording folder, so this has never been exercised. Default settings, every interview. Not in toDo.md. Severity medium is right: nothing candidate-facing breaks and transcript/scores are unaffected, but a documented feature yields nothing a reviewer can open. A manual workaround exists (the names start with an epoch-ms stamp, so concatenating the files in name order rebuilds one stream). Inferred, not confirmed from code: that later chunks are unplayable alone, and the CPU cost of encoding.

**Fix (as corrected).** Smallest fix is server-side only: in MediaService.upload_recording, when append is true and no filename is given, append to the newest existing file in <session>/recording/ (create one only if none exists). The client already sends append=false for the first chunk of each recorder, so a reload still starts a new file. Do not reject append-without-filename (that would drop every chunk from an already-loaded page). Then make ReviewerService.get_recording fall back to media.list_recordings(session_id)[-1]['url'] when the row has no recording_url, and replace the Dyte wording/link in SessionDetail.tsx. Add one route-level test that posts three chunks with the client's exact form fields and asserts one growing file. Caveat (inferred): a WebM built from MediaRecorder chunks has no seek index, so the per-question 'jump to' links may seek poorly. A switch to turn the session video off is optional.

### MEDIA-4: A reviewer cannot replay a candidate's answers: the Play audio button is given a file key instead of a URL

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/reviewer_service.py:923-927 (Alan_tech :928); Alan/frontend/src/admin/AlanReviewer/SessionDetail.tsx:843-856 and :1046-1063; Alan/backend/alan/main.py:259-274

**Scenario.** Whisper base.en is known to mishear technical terms, so a reviewer clicks 'Play audio' next to an answer to hear what was really said. The button switches to 'Pause audio' and nothing plays. The files do exist under data/media/<session>/utterances/, but they are named by time, not by question, so finding the right one means looking up audio_gcs_path in the database.

**Evidence.** get_transcript returns audioPlaybackUrl = the turn's stored key, for example '<session>/utterances/<ms>-<uuid>.webm' (the rows in data/alan.db have exactly this form, and tests/test_reviewer_admin_services.py:434 asserts the bare key). The page assigns it to <audio>.src. On /admin/alan/sessions/<id> that resolves to /admin/alan/sessions/<key>, which the app answers with index.html: I requested that URL through the app object and got 200 text/html. The failed play() is swallowed (.catch(() => {})), so there is no error. The page's own Debug list of missing things says the same (SessionDetail.tsx:3129-3131). In Alan_tech with auth on, the media route would also require a signature.

**Second reviewer.** get_transcript returns the raw stored key as audioPlaybackUrl (Alan reviewer_service.py:923-927, Alan_tech :928-930); the comment there says signing was deferred. Real rows have the form '<session>/utterances/<ms>-<uuid>.webm' (30 candidate turns in Alan's data/alan.db, read-only query). SessionDetail.tsx:843-856 assigns it straight to audio.src and swallows the play() rejection; nothing in the frontend rewrites the value (audioPlaybackUrl is referenced only at :1046-1060). A relative key on /admin/alan/sessions/<id> resolves under /admin/alan/sessions/, which the SPA catch-all answers with index.html (main.py:259-274). The page's own Debug list admits it (:3129-3131) and the test pins the bare key (tests/test_reviewer_admin_services.py:434). Default settings, every session, both projects. The media route itself works (api/media.py), so only the URL is wrong. Not in toDo.md. Medium is right: reviewer-only, no data lost (files are on disk), but the one in-app way to check a Whisper mishearing silently does nothing, and base.en mishearing is a documented expectation.

**Fix (as corrected).** In get_transcript return self.media.signed(key) when a key is present (None otherwise) for both the candidate audio and the TTS key; this yields /api/alan/media/... in Alan and a signed URL in Alan_tech, and hides the button when the file is missing. Update the assertion at tests/test_reviewer_admin_services.py:434. Optionally replace the empty .catch in toggleAudio with a message and reset of the playing state. No client URL logic is needed.

### MEDIA-5: No working camera, or a refused camera or screen permission, stops a voice interview at the device check

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: M.
- Where: Alan/frontend/src/pages/interview/Screens.tsx:339-352 and :594; Alan/backend/alan/services/alan/session_service.py:614-620; Alan/frontend/src/pages/interview/InterviewFlow.tsx:489-490; Alan/frontend/src/pages/interview/Room.tsx:126

**Scenario.** The candidate sits at the server tower, which has a headset but no webcam (or the webcam is in use by another program, or on a Mac Chrome has not been given Screen Recording permission). The device check shows 'Camera / microphone unavailable' with only a Retry button; the speech test cannot be started and the interview cannot begin. The operator learns this with the candidate present, unless a full dry run was done on that exact machine.

**Evidence.** One getUserMedia call asks for video and audio together, and Continue is disabled without that stream. The server refuses to move to 'ready' unless camera, microphone and entire-screen share are all reported present. The room renders only when a camera stream exists and takes its microphone from that stream. No setting relaxes any of this. By default nothing analyses the camera or screen frames (no vision model), and the screen frames are not shown anywhere in the reviewer UI (no reference in frontend/src/admin or reviewer_service.py). how_to_run.md section 2 lists Python, Node and a browser, not a webcam or the macOS Screen Recording permission, and the Health page does not mention them. Browser-dependent detail: the exact error text, and that a joint request fails completely when the camera is missing.

**Second reviewer.** The code is as described: one getUserMedia call for video+audio (Screens.tsx:339-352), Continue disabled without that stream (:594), the server refuses READY unless camera, microphone and screen share are all reported (session_service.py:614-620), the room renders only with a camera stream and takes the mic from it (InterviewFlow.tsx:490, Room.tsx:126), and no setting relaxes this. how_to_run.md section 2 lists no webcam or OS screen-recording permission. But it is narrower than 'cannot detect beforehand': the stop is a deliberate proctoring requirement carried over from the hosted product, it happens at the device check before any answer is given, with an on-screen error and Retry, and the documented dry run (how_to_run.md section 9 step 2, toDo.md section 1) hits it on the same machine. The remedy is plugging in a webcam or granting a permission. So the real gap is a missing prerequisite line, not a runtime failure. The proposed 'audio-only' settings are not safe as written: identity scoring counts liveness checks from camera frames (brain_scoring_pipeline.py build_identity_signals, identity_consistency_scorer.py), so running without a camera would need scoring changes too. Inferred: that a joint request fails entirely when no camera exists, and the exact browser error text.

**Fix (as corrected).** Documentation and pre-flight only: add to how_to_run.md section 2 that the candidate's computer needs a working webcam, microphone and speakers, and that the browser needs OS permission for camera, microphone and screen recording (macOS: System Settings > Privacy & Security > Screen Recording); add the same reminder to the Health page and tell the operator to run the device check on the exact candidate machine. Do not add require-camera / require-screen-share switches unless identity and liveness scoring are changed to treat 'no camera' as no data.

### MEDIA-6: Nothing limits, cleans up or reports disk use; a full disk would show up as errors in the middle of an interview

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/integrity.ts:90 and :114; Alan/backend/alan/services/alan/media_service.py (no delete path); Alan/backend/alan/api/local.py:702-734; Alan/backend/alan/services/alan/orchestrator_service.py:784-799 and :1164-1167

**Scenario.** The machine also holds tens of GB of model files. After many interviews, or when little space was left to begin with, recordings and answer audio stop being saved with only log lines, and then a candidate's answer returns an error mid-interview. The operator had no warning beforehand.

**Evidence.** Stored per interview: the session video at 600 kbit/s plus audio; one camera JPEG a minute (up to 1920 px wide, quality 0.92, cap 120); 12 screen JPEGs; one audio file per answer; uploaded resumes and avatars. My estimate is 150 to 200 MB per 30 minutes, most of it the video. This is an estimate: no recording has ever been made here. No code deletes media (only temporary files are unlinked) and there is no free-space check in the backend or on the Health page (no disk_usage or statvfs call exists). Side uploads fail softly, but each turn is one SQLite write. INFERRED: on a full disk that write fails and the candidate gets 'Something went wrong' with a Retry that keeps failing. Alan_tech's optional scripts/backup.py tars the whole media folder on every run and keeps 14 days of copies.

**Second reviewer.** The facts hold: no disk_usage/statvfs call exists in either backend or frontend, and no code deletes stored media (only temp files and .part files are unlinked). But the scenario is not reachable in ordinary use at the default settings: at the reviewer's own estimate of 150-200 MB per interview, filling a disk takes hundreds of interviews or a disk that was nearly full before the first one. The claimed candidate-facing failure (the per-turn SQLite write failing on a full disk) is inferred, not shown in code, and the per-interview size is an estimate because no recording has ever been made here. This is ordinary capacity housekeeping without a pre-flight indicator, which is polish under the severity definitions, not a degraded interview.

**Fix (as corrected).** One addition: have the Health endpoint report shutil.disk_usage(data_dir) free space and the size of data/media, shown red below a fixed threshold (for example 5 GB), and add one line to how_to_run.md saying roughly how much each interview stores and that data/media/<session>/recording can be deleted after review. A retention command is optional and can wait until real sizes are measured.

### MEDIA-7: Switching on the image checks without the face-matching model files lets the vision model alone mark a candidate FAKE

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/scripts/seed.py:262-272; Alan/backend/alan/services/alan/brain/tier4/tier4_runner.py:153-162; Alan/backend/alan/services/alan/brain/tier4/identity_pipeline.py:85-118; Alan/backend/alan/services/alan/brain/tier4/vision_verdict.py:245-250; Alan/backend/alan/services/alan/brain/scoring/fraud_stack_rules.py:178-181; Alan/how_to_run.md:365-373

**Scenario.** The operator follows section 7.4: pulls a small local vision model and sets ALAN_LLM_VISION_MODEL. A candidate has a profile picture that is a few years old. After the interview the vision model answers DIFFERENT_PERSON for the webcam frame against that picture, and the report's verdict becomes FAKE.

**Evidence.** Non-default: needs ALAN_LLM_VISION_MODEL. Setting it activates all three image prompts, including face verification, whether or not the two ONNX face models exist; data/models/face exists in neither project. Without them the face check has no similarity score, so the vision model's answer decides alone: DIFFERENT_PERSON becomes FRAUD_IMPERSONATION, Tier 4 becomes FRAUD, and rule R13 raises the verdict to FAKE. The pipeline's own header says the design was against the vision model alone driving a FAKE (identity_pipeline.py:17-19). how_to_run.md section 7.4 tells the operator to set the vision model and restart and does not mention the face model files (only README.md:81 and .env.example do). The Health page shows 'model files not found' but does not connect it to the verdict. How often a local vision model answers wrongly is unknown; no vision model has ever been run here.

**Second reviewer.** The chain is real: seed.py:262-272 activates every 'requires: vision' prompt, including m5_tier4_face, as soon as ALAN_LLM_VISION_MODEL resolves, with no check for the face models; tier4_runner.py:141-162 then runs 'GPT-only'; identity_pipeline.py:85-118 lets the vision reply decide when there is no similarity; vision_verdict.py:245-250 maps DIFFERENT_PERSON to FRAUD_IMPERSONATION; fraud_stack_rules.py:178 (R13) raises Tier 4 FRAUD to FAKE. identity_pipeline.py:16-19 itself says to activate that prompt only with the models in place, and how_to_run.md section 7.4 does not mention the model files. It is narrower than claimed, though: (1) it needs the non-default ALAN_LLM_VISION_MODEL; (2) it also needs a profile picture uploaded for the candidate (POST /candidates/{id}/avatar) - without one the pipeline returns NO_REFERENCE, a review verdict (identity_pipeline.py:81-83) - and the reviewer did not state this; (3) it needs the vision model to answer wrongly, whose rate is unknown. toDo.md section 5 already records that the image checks have never run with a real vision model. Three opt-in or unknown conditions make this low under the non-default rule.

**Fix (as corrected).** In seed_prompts, keep m5_tier4_face inactive unless the vision model is set AND the two face model files are present (reuse face_verify_config.is_face_verify_configured); the background and screen prompts can stay tied to the vision model alone. Add one sentence to how_to_run.md section 7.4: without det_10g.onnx and adaface_ir_101.onnx in data/models/face the face comparison stays off. This is smaller and safer than changing the verdict mapping, which is pinned by parity tests.

### MEDIA-8: Alan_tech: untested face-tracking thresholds, or a tracker that fails to load, can still lock a background interview to FAKE

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: Alan_tech. Size: S.
- Where: Alan_tech/frontend/src/lib/faceTracker.ts:19-21, :57-58, :100-105, :457-458; Alan_tech/frontend/src/pages/interview/integrity.ts:60-66; Alan_tech/backend/alan/services/alan/liveness_service.py:60-70 and :86-87; Alan_tech/backend/alan/services/alan/brain/scoring/identity_consistency_scorer.py:111-134

**Scenario.** Background-screen interview in Alan_tech with the biometric box ticked. A family member walks behind the candidate in four different minutes. The verdict becomes FAKE with trigger 'identity_lock'. Technical interviews are not affected (their scoring does not use identity).

**Evidence.** The tracker's thresholds are marked PROVISIONAL in its own header and have never met a real camera. A one-minute window is flagged 'multiple faces' when two or more faces appear in 2 of about 180 frames. In the default 'improved' mode the server stores that flag; 2 or 3 flagged windows take 2 points off the identity score and 4 cap it at 2, which is the FAKE threshold of rule D2. If MediaPipe cannot load, every check is sent as an explicit 'not detected' (integrity.ts:64-66), which scores exactly like an absent face: ratio 0, identity 1, FAKE. The backend has no handling for challengeType tracker_unavailable (no reference in backend/alan). The candidate does see a banner. The consent screen says the snapshots 'never fail an interview automatically' (Screens.tsx:178-181). INFERRED: how often MediaPipe reports a second face (a person passing, a poster) or fails to load.

**Second reviewer.** Confirmed in code for Alan_tech: thresholds are marked PROVISIONAL (faceTracker.ts:19-21); a window is flagged multipleFaces when 2+ faces appear in 2 frames (:57-58, summariseFrames); in the default 'improved' mode (config.py:251, .env.example:89) liveness_service.py:60-70 stores the flag; identity_consistency_scorer.py:111-134 takes 2 points off for 2-3 flagged windows and caps at 2 for 4 or more; m5_tiered_rules.py:198 and :272-277 lock identity <= 2 to FAKE (D2). Note 2-3 flagged windows also reach FAKE when the base score is 4. tracker_unavailable has no backend handling (grep finds it only in the frontend), so such rows parse as detected=false and count against the face-visible ratio (brain_scoring_pipeline.py build_identity_signals). The consent text 'never fail an interview automatically' (Screens.tsx:178-181) contradicts D2. Narrower than claimed in two ways: the tracker-fails-to-load path is unlikely, because the model and WASM are bundled and served locally (frontend/dist/models/face_landmarker.task and wasm/, with GPU then CPU fallback) and the candidate sees a banner (Room.tsx:713); and the stated scenario (a second person visible in four separate minutes) is exactly what the rule is meant to catch, so the open question is only the false-positive rate of an untuned 2-frame threshold, which is inferred. It also needs biometric consent and at least 3 checks. Medium stands because the outcome is a wrong automatic FAKE on a completed interview. Related, outside this ID: plain Alan still has the older form listed as B1 Critical/Open in docs/local-alan-roadmap.md:54 and not in toDo.md.

**Fix (as corrected).** Two small backend changes in Alan_tech: (1) in build_identity_signals skip rows whose challenge_type is 'tracker_unavailable' so they count as no data (fewer than 3 real checks then gives 3/unclear instead of FAKE); (2) put the storing of multiple_faces_seen / virtual_background_active in liveness_service.record_challenge behind a setting that is off until real sessions have been compared (the raw flags stay in raw_signal for the reviewer). Add to toDo.md section 1: after the first real interview read raw_signal in alan_liveness_results. Reword the consent sentence or leave D2 as a review flag locally.

### MEDIA-9: An answer that hits a model outage is kept nowhere: audio and transcript are saved only after the model replies

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: M.
- Where: Alan/backend/alan/services/alan/orchestrator_service.py:712-717, :766-799, :1078-1123; Alan/frontend/src/pages/interview/Room.tsx:45-48, :165-171, :339-352

**Scenario.** The LLM server restarts or stalls for longer than the two retries while a candidate finishes a two-minute answer. The screen says 'Interviewer unavailable'. That answer, already transcribed, is not in the transcript and not on disk; after reopening the link the candidate has to give it again.

**Evidence.** submit_utterance transcribes with Whisper first and then calls _advance_turn. The candidate turn is built in memory and inserted only in the transaction that follows brain.advance, and the audio file is written by a background thread started after _advance_turn returns. When the model is unavailable the route raises 503 before either happens. The room re-sends the same answer after 5 s and after 30 s, then leaves the room (onUnavailable), which drops the audio held in the browser.

**Second reviewer.** submit_utterance transcribes first, then calls _advance_turn (orchestrator_service.py:712-775). The candidate turn is built in memory and inserted only in the transaction after brain.advance returns (:1078-1090, :1165-1178); the audio is written by a thread started after _advance_turn returns (:777-799). On a brain failure the except branch raises the generic 503 with nothing stored (:1224-1234, comment says so). The room re-sends the same payload after 5 s and 30 s (Room.tsx:48, :339-349); on the third failure handleApiError calls stopAll and onUnavailable without keeping the payload (:165-171), and InterviewFlow.tsx:500-503 stops the streams and shows 'Interviewer unavailable', a screen with no retry. The frontend comment at Room.tsx:45-47 acknowledges that nothing is stored. Reachable at defaults by any model-server stall that outlasts roughly 35 s plus call timeouts; how often that happens on the target machine is unknown. Medium is right: the loss is one answer, the interview has already stopped for a bigger reason, and the session can be reopened. Not in toDo.md (only the missing test for the outage retry is).

**Fix (as corrected).** Smallest two-part fix. Server: in submit_utterance, when _advance_turn raises the interviewer-unavailable error, write the audio buffer to <session>/utterances/ and record the transcript and that path in the audit log before re-raising, so the reviewer keeps what was said (no schema change, no pending-turn state machine). Client: after the last automatic retry, stay in the room's existing 'error' phase with the payload kept in retryPayload and its Retry button, plus a Leave option, instead of calling onUnavailable immediately; the answer is then re-sent when the model is back rather than spoken again. The full 'pending turn evaluated on resume' design is larger and can wait.

### MEDIA-10: With Whisper in use the browser's own speech recognition is still started, which sends the microphone to an online service whenever the candidate's computer has internet

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/lib/answerCapture.ts:163-204; Alan/frontend/src/pages/interview/Room.tsx:191-213 and :463-469; Alan/frontend/src/pages/interview/Screens.tsx:323-336

**Scenario.** A deployment meant to be offline where the candidate's PC still has Wi-Fi internet. Every answer's audio also goes to the browser vendor's speech service. The device check reports 'Recognised on this server', so nothing tells the operator or the candidate.

**Evidence.** AnswerCapture.start() creates a SpeechRecognition object whenever the browser has one; nothing from the server switches it off (the room reads only turnDetection and continuation from realtime_token). It runs for every answer, for the 'keep listening' capture and for the device-check speech test. how_to_run.md sections 2 and 7.5 describe Chrome's recognition as what is used when Whisper is not installed; in the code it runs alongside Whisper. Listed as B11 (Open) in docs/local-alan-roadmap.md:64, not in toDo.md. INFERRED: Chrome and Edge implement SpeechRecognition by sending the audio to the vendor's service.

**Second reviewer.** AnswerCapture.start() creates and starts a SpeechRecognition object whenever the browser exposes one (answerCapture.ts:163-204); no option or server value gates it. The room builds the capture from turn detection only (Room.tsx:191-213) and the device-check speech test uses the same class (Screens.tsx:323-336). The server already knows and returns the provider (realtime_token_service.py:178-233) but the client does not use it for this. So with the default ALAN_STT_PROVIDER=auto and Whisper installed, the browser recogniser still runs for every answer. how_to_run.md sections 2 and 7.5 present browser recognition as the no-Whisper fallback and say Whisper is the default because Chrome's recognition sends audio online, which reads as if that no longer happens. Listed as B11 Open only in docs/local-alan-roadmap.md:64, not in toDo.md, and the roadmap's own fix keeps the recogniser for captions. Inferred, not confirmable from code: that Chrome and Edge send the audio to the vendor's service; this only occurs when the candidate's computer has internet (with none, the recogniser errors with 'network' and is marked broken). One thing the reviewer did not mention: the server uses the browser transcript as a fallback when Whisper returns empty text (orchestrator_service.py:722-726), so switching the recogniser off removes that safety net and the live caption. Medium is right: no interview failure, but it breaks the stated rule that nothing is silently sent out.

**Fix (as corrected).** Add an AnswerCapture option (for example useBrowserRecognition) and pass false when the realtime token's provider is 'whisper'; for the device-check speech test take the provider from the same token or a field on the session view. With it off the capture behaves as it already does offline (level-based end of turn only), so no new code path is introduced. Keep the recogniser for ALAN_STT_PROVIDER=client or when Whisper is not available. Correct how_to_run.md sections 2 and 7.5 to say what is sent when, and note the lost fallback: an empty Whisper result will then reach the evaluator as silence. Optionally expose a setting to re-enable live captions for machines that are known to be offline.

### MEDIA-11: The report does not say that the face, background, screen and voice checks were not run

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain_scoring_pipeline.py:677-694; Alan/frontend/src/admin/AlanReviewer/SessionDetail.tsx:1246-1263 and :1445-1488; Alan/backend/alan/services/alan/brain/tier4/tier4_compact.py:31-45; Alan/how_to_run.md:569

**Scenario.** A reviewer reads a default-configuration report. It has an identity card and a fraud assessment and nothing saying that no image or voice check ran, while the candidate was told frames are captured 'to confirm that the same person takes the whole interview'.

**Evidence.** With the default settings no image check is switched on, Tier 4 is not started and no tier4 block is written, so the Scorecard tab simply has no 'Deep-media checks' card (the card is drawn only when the block exists). how_to_run.md's troubleshooting row says the image checks 'show not checked'; that text appears only when at least one image check is on. With some checks on and others off (for example a vision model set but no voice-analysis key), combine_tier4 labels the result 'REAL - all pipelines passed' although one pipeline is NOT_CHECKED. The Health page does show the status, so the operator can know; the reviewer cannot tell from the report.

**Proposed fix.** Always write a short 'checks not run' block into the report with the reason for each (no vision model, no API key) and show it in the Scorecard tab. In combine_tier4 count only the pipelines that ran. Correct the how_to_run.md row.

### MEDIA-12: A second monitor on the interview computer turns every background-interview verdict into UNCERTAIN, and the device check does not warn

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/integrity.ts:173-182; Alan/backend/alan/services/alan/session_service.py:524-531; Alan/backend/alan/services/alan/brain/scoring/location_signals.py:423-428; Alan/backend/alan/services/alan/brain/scoring/m5_tiered_rules.py:296-302

**Scenario.** Interviews are held on the dual-GPU workstation, which drives two monitors. Every background-screen report ends at best UNCERTAIN with trigger 'browser_activity (tab=0 fs=0 ext=1)'. The operator notices only when reading reports.

**Evidence.** When the room opens, integrity.ts reports an 'external_screen' event if screen.isExtended is true. The server increments externalScreenCount; one such event sets suspiciousActivity, and Tier-1 rule D5 then returns UNCERTAIN (when nothing more severe fires). It also costs a point on the liveness score. This is the hosted policy carried over, but locally the operator owns the hardware and the device check says nothing about it. INFERRED: that Chrome reports isExtended = true for any second display without asking permission, and that the target workstation has two monitors.

**Proposed fix.** On the device check, show a clear warning (or block) while screen.isExtended is true, and mention it in how_to_run.md section 9.

### MEDIA-13: Camera frames are captured and stored every minute even when the candidate declines the optional face-snapshot consent

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/InterviewFlow.tsx:296; Alan/frontend/src/pages/interview/integrity.ts:264-266; Alan/backend/alan/api/alan_sessions.py:407-451; Alan/backend/alan/services/alan/face_snapshot_service.py:100-114

**Scenario.** A candidate leaves the biometric box unticked. data/media/<session>/face_snapshots/ still fills with one frame a minute and the reviewer page shows them in the face snapshot grid.

**Evidence.** The entry check and the per-minute presence check call submitLivenessWithSnapshot unconditionally. The face_snapshot route and FaceSnapshotService never read the session's biometric_consent. Only the identity score honours the consent (identity_consistency_scorer.py:47-59). The consent box is labelled optional (Screens.tsx:185-188).

**Proposed fix.** Pass the consent answer to the room and skip the snapshot upload when it was declined; have the face_snapshot route refuse sessions without biometric consent. Or change the consent wording so the box is not presented as a choice.

## Technical track (Alan_tech)

Alan_tech technical track, read-only audit. The interview logic itself is robust offline: the plan is built from the local problem bank with no model call, every model call has a deterministic fallback, the editor is bundled, and the macOS runner enforces its time limit, network block and write block (reproduced). The gaps are in three places.

1. Code runner. In Docker mode (the AMD default) a timed-out run kills only the docker client, so an infinite loop keeps a container spinning (inferred from Docker behaviour, not run). Any runner failure is stored and scored as the candidate's failure: with the Docker daemon stopped on this Mac, a correct solution came back as "runtime error", 0 tests passed, and the scoring rules turned a strong_hire into lean_hire with no review flag. Nothing checks the runner before an interview. Outside AMD mode the default on Linux is an unjailed subprocess; on macOS candidate code can read any server file and print it back.

2. Voice while coding. After Alan asks "how would you test this?" the spoken answer is met with silence by design of the quiet-phase rule. The only hand-back is a fixed phrase list ("Done." is not on it) and the Done button is hidden. Listening restarts instantly after a silent reply, which can leave the room deaf (inferred).

3. Code saving. There is no final save: typing since the last 3-second pause is lost at a section's time limit, and in the warm-up format the old code can be posted into the next problem.

Not run: Docker with a live daemon, any browser, any LLM, Linux or Windows. All findings are Alan_tech only and none is in toDo.md.

### Checked and found sound

- frontend/dist: CodeMirror is bundled in assets/InterviewFlow-*.js; index.html loads only /assets; no CDN or font URLs in the build (only namespace and doc-link strings). The build is newer than every file under frontend/src.
- backend/alan/tech/plan.py: the plan is built from the local problem bank with no model call (ready in about a second); the m1_tech polish is off by default, runs in the background and is validated field by field.
- backend/alan/tech/llm.py + brain.py: call_json never raises; every caller has a code fallback (_coding_fallback, human-written probes, FAQ fallback), so a dead or slow model does not stop a technical interview.
- backend/alan/services/alan/brain/brain_llm_client.py: m4_tech and tech_hint are in FAST_TIER_CALL_TYPES (live lane, 15 s base timeout, 1 retry); tech_observer, m1_tech and m5_tech are background.
- backend/alan/tech/sandbox.py local mode on this Mac (reproduced): Python and JavaScript runs pass in 25-80 ms; an infinite loop returns 'Time limit exceeded' at exactly the limit; network connect and writes outside the temp dir are refused; the child sees only HOME, LANG, PATH, PYTHONHASHSEED; expected outputs are never sent to the harness.
- backend/alan/tech/sandbox.py: a run cannot hang the request beyond its timeout (subprocess.run kill + wait); visible runs are rate-limited to one per 1.5 s per session (workspace.py:130-136).
- backend/alan/tech/scoring.py: a section never reached is skipped; a section reached but not attempted is left out and routes to recruiter_review; missing model ratings fall back to rule scores capped at 3 and route to recruiter_review; no visible run and no edge case raised caps verification at 2.
- backend/alan/services/alan/post_session_pipeline_service.py: an exception in tech scoring marks the session FAILED with an audit entry, so it is visible to the operator.
- backend/alan/services/alan/orchestrator_service.py: a silent brain reply returns the same interviewer turn flagged silent; technical sessions number turns from the session maximum, so policy turns do not collide in the normal flow; techState is in the answer-continuation snapshot fields.
- backend/alan/tech/brain.py:364-367 + frontend Room.tsx:240-246: in coding and testing phases there is no no-speech timeout and an empty utterance returns silent, so silence while typing is not treated as a missing answer and never ends the interview.
- backend/alan/services/alan/speech_to_text_service.py (measured here, cached base.en, offline): a 25-minute quiet recording with key clicks followed by one sentence was recognised correctly in 2.7 s; 10 minutes in 1.3 s.
- backend/alan/tech/bank/coding.py + real DB (read-only): 11 approved coding problems, each with 3 visible tests, a 4-level hint ladder and Python and JavaScript starter code; starter code needs only Python 3.9 or newer; 2 design, 4 behavioural, 5 discussion problems approved.
- backend/alan/tech/brain.py _give_hint: with the default ALAN_TECH_HINT_LLM=false hints are the human-written ladder text, so a hint never waits for a model.
- backend/alan/api/alan_tech.py: candidate routes check session ownership and track; public_problem omits hints, reference solutions and hidden tests.
- frontend/src/lib/tts.ts:107: a real reply cancels a filler that is still playing, so the filler never delays Alan's answer.

### TECH-1: Docker runner: a timed-out run leaves its container running forever

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: Alan_tech. Size: S.
- Where: backend/alan/tech/sandbox.py:292-314; backend/alan/tech/config.py:33-36

**Scenario.** On the AMD machine a candidate presses Run on a loop that never ends (a while loop missing its increment). They see 'Time limit exceeded (6s)' as expected, but the container keeps one CPU core at 100% until someone runs docker kill or reboots. Each further timed-out run, and the two hidden-test runs at scoring, add another. Whisper runs on that same CPU, so recognition slows for every later candidate, and nothing tells the operator.

**Evidence.** The Docker command (sandbox.py:295-299) has no --name, no in-container time limit and no stop step. On timeout the code only catches TimeoutExpired (313-314); subprocess.run has by then killed the docker client process, not the container. The CPU rlimit is skipped in Docker mode (preexec = None, line 300). Docker is the default whenever ALAN_LLM_RUNTIME=amd_dual_gpu (config.py:34). Inferred, not run (no daemon here): that a container started by 'docker run --rm -i' keeps running after its client is killed.

**Second reviewer.** The mechanism is real, but it is narrower and milder than claimed, and it does not occur with the base defaults.

**What the code does (confirmed).** In Docker mode `_execute` builds `docker run --rm -i ...` with no `--name`, no `--cidfile`, no `--ulimit` and no `--init` (sandbox.py:295-299), and sets `preexec = None` (line 300), so the CPU rlimit that backstops the local runner is skipped. The only time bound is `subprocess.run(..., timeout=timeout_s)` (308-311). On expiry Python SIGKILLs the docker client, and the `except TimeoutExpired` branch (313-314) only collects output. No code in `backend/alan` stops, kills or sweeps containers; the only docker references are in sandbox.py and tech/config.py.

**What is inferred.** No Docker daemon is running on this Mac, so I could not run it. That a container keeps running after its `docker run` client is SIGKILLed is standard Docker behaviour: the client cannot proxy SIGKILL, and `--rm` only acts when the container exits.

**Where the claim is overstated:**
- **Not the base default.** `sandbox` defaults to `local` (tech/config.py:35), `.env.example` sets `ALAN_TECH_SANDBOX=local`, and this project's `.env` has no `ALAN_LLM_RUNTIME`. Docker mode needs `ALAN_LLM_RUNTIME=amd_dual_gpu` (then `ALAN_AMD_SANDBOX` defaults to docker, config.py:34) or `ALAN_TECH_SANDBOX=docker`. That is the documented setup for the AMD/Linux/Windows target (how_to_run.md:49-50 and 114, docs/amd-dual-gpu.md:50-60), so on that machine it applies without further configuration.
- **Only a pure spin loop lives forever.** Both harnesses buffer candidate output in memory (`redirect_stdout` at sandbox.py:86, the `logs` array at 106), so loops that print or allocate hit `--memory 256m` or node's 256 MB heap and the container exits. A slow but finite solution, such as a brute force that times out on the `large` hidden cases, leaves a container that exits by itself after some minutes.
- **Impact per orphan is capped.** Each is limited to one core (`--cpus 1`) and 256 MB. Whisper only slows once several have accumulated relative to the core count; one orphan does not slow "every later candidate". Orphans clear on Docker restart or reboot.

**What holds as claimed.** The count per incident is right: one per timed-out Run (workspace.py:140, 6 s) and up to two at scoring (scoring.py:368-372, 12 s each). Nothing tells the operator, and neither toDo.md nor how_to_run.md mentions it.

**Severity.** Medium: a silent, cumulative CPU leak on the AMD target with a manual workaround, no lost answer and no direct candidate-visible failure. It would reach high only on a low-core host after several looping candidates between restarts.

**Fix (as corrected).** All changes are in the Docker branch of `Sandbox._execute` (backend/alan/tech/sandbox.py:292-314).

1. **Name and remove on timeout.** Add `"--name", name` with `name = f"alan-run-{uuid4().hex}"`, plus `"--label", "alan.run=1"`. In the `except subprocess.TimeoutExpired` branch, when `cfg.sandbox == "docker"`, call `subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)` and ignore every error. Use `rm -f` rather than `kill`: it also removes a container that was created but not yet started when the client died, and it tolerates "no such container" and "removal already in progress".

2. **Add a kernel-level backstop.** Add `"--ulimit", f"cpu={n}:{n+1}"` with `n = ceil(timeout_s) + 1`, the same value the local runner uses at line 305. A spinning container then dies by itself even if step 1 fails or the Alan process is stopped mid-run. This restores the limit that `preexec = None` drops.

3. **Do not use the reviewer's alternative as written.** Wrapping the command in the image's `timeout -s KILL` is unreliable on the alpine images. Busybox `timeout` execs the program in the original process, so it stays PID 1, and SIGKILL sent to PID 1 from inside its own PID namespace is ignored. It would need `--init` added to work. This point is inferred, not run.

4. **Optional start-up sweep.** `docker ps -aq --filter label=alan.run=1` followed by `docker rm -f` on the result. With steps 1 and 2 in place it only matters after a crash.

None of this could be exercised here because no Docker daemon is running; it belongs with the existing AMD-host acceptance check at docs/amd-dual-gpu.md:161.

### TECH-2: A broken code runner is recorded and scored as the candidate's failure, and nothing checks it beforehand

- Verdict: confirmed, narrowed. Severity: high (reported as high). Projects: Alan_tech. Size: M.
- Where: backend/alan/tech/sandbox.py:306,315-331; backend/alan/tech/workspace.py:140-149; backend/alan/tech/scoring.py:85-91,362-384; backend/alan/tech/brain.py:869-874; backend/alan/api/local.py (health has no runner check)

**Scenario.** AMD machine, default Docker runner; the daemon is not running after a reboot, or an image was never pulled and there is no internet, or Docker is reachable only through the operator's docker context. The operator's Health page is green. The candidate's first Run shows 'runtime error' with a Docker message; after two runs Alan tells them their code stops with that message. After the interview the hidden tests score 0% and the report says lean hire or worse for working code, with nothing marking it as a server fault.

**Evidence.** Reproduced here with ALAN_TECH_SANDBOX=docker and the Docker daemon stopped: a correct solution returned error_kind='runtime_error', 0/2 passed, error 'Cannot connect to the Docker daemon...'. Feeding that pass rate to adjust_section and decide_hire_level turned an all-5 coding section from strong_hire into lean_hire (rules hidden_tests_none_pass, core_dimension_below_bar) with no review flag; only missing model ratings set recruiter_review (scoring.py:233-244). The policy line built from that run reads 'It looks like the code stops with Cannot connect to the Docker daemon... Want to take a look at that line?'. Non-JSON stderr is always classed runtime_error (sandbox.py:329-331); only a missing binary gives sandbox_error, and that too is stored as a failed run and graded 0. No start-up or Health check touches docker, python3 or node; Sandbox.available_languages() is never called. The docker command has no '--pull never', and the child env replaces HOME and drops DOCKER_HOST (line 306): under it the CLI here targeted /var/run/docker.sock instead of the user's context socket. Inferred: that a missing image makes docker try the registry.

**Second reviewer.** The core is real and I reproduced it, but three parts of the claim are narrower than stated.

**What holds (Alan_tech only):**
- **Misclassification:** in `backend/alan/tech/sandbox.py:329-331`, any run with no JSON output and some stderr becomes `runtime_error`. Only a missing binary gives `sandbox_error` (315-316).
- **Stored as a candidate run:** `workspace.py:141-149` stores every result as a `kind="visible"` run. `brain.py:1104-1141` then counts it in the failing streak, and `policy.py:245-248` plus `brain.py:869-874` make Alan say the code stops with that error. The streak also brings policy hints forward (`policy.py:94`), which carry penalties.
- **Scored as zero:** `scoring.py:362-384` returns 0.0 for a failed hidden run whatever the `error_kind`, and `adjust_section` (85-91) caps coding at 1.0.
- **No check beforehand:** `/api/local/health` (`api/local.py:768-803`) has no runner entry, `Sandbox.available_languages()` has no caller, and there is no `--pull never`.

**Where it is narrower:**
- **Docker mode only.** The config default is `local` (`tech/config.py:33-36`, `.env.example:131`). Docker is the default only under `ALAN_LLM_RUNTIME=amd_dual_gpu` (via `ALAN_AMD_SANDBOX`) or with `ALAN_TECH_SANDBOX=docker`. This project's `.env` does not set `ALAN_LLM_RUNTIME`, so the Mac default is not affected in practice. The AMD profile is the documented target, so the scenario is still reachable there.
- **"No review flag" is wrong in effect.** Coding below 3 always downgrades to at most `lean_hire` (`scoring.py:150-151`), and `HIRE_LEVEL_ACTION` (`constants.py:338-344`) maps `lean_hire` and below to `recruiter_review`. The reviewer's Test runs table also shows the hidden run's error text in red (`TechReviewTab.tsx:278`). A human does look, but the report itself says "hidden tests none pass" and "Lean hire" with nothing naming a server fault, and the feedback writer is given a hidden pass rate of 0.
- **The `HOME`/`DOCKER_HOST` point is a side issue.** A standard Docker Engine socket still works with `HOME` replaced. Only rootless Docker, Docker Desktop for Linux or a custom context break. The target is Windows 11, where the default named pipe probably works (inferred, not verifiable here).

**Also:** this is already listed as a High design finding in `docs/optimization-review.md:85`, though not in `toDo.md`.

Severity stays high for the AMD/Docker profile: the candidate sees every Run fail and is told their code crashes, and the Health page gives the operator no warning. It would be medium at most for the macOS local default.

**Fix (as corrected).** A smaller and safer fix than classifying Docker exit codes:

1. **Start sentinel in `sandbox.py`.** Have both harnesses print a first line such as `{"started": true}` before loading the candidate's code. In `_execute`, if that line is absent, return `sandbox_error` with the stderr tail (not just the last line), whether or not the run timed out. Candidate code cannot suppress the sentinel, and it also covers a stopped daemon, a missing image, a hung pull, a `sandbox-exec` exec failure and a missing interpreter. Skip the sentinel line in `_grade`.
2. **Docker command.** Add `--pull never`. In Docker mode pass the server's own environment to the docker CLI (`env=None`) instead of the scrubbed dict; the container does not inherit it. This keeps `HOME`, `DOCKER_HOST`, `DOCKER_CONTEXT` and, on Windows, `USERPROFILE` and `SystemRoot`. Keep the scrubbed env for the local runner.
3. **`workspace.run_visible`.** On `sandbox_error`, do not store a `kind="visible"` run (store it as `kind="infra"` or not at all). `brain.load_activity` then ignores it, so there is no failing streak, no "your code stops with…" line and no earlier hints. Return a message such as "The code runner is unavailable; this is not a problem with your code."
4. **`scoring._run_hidden`.** If any run has `error_kind == "sandbox_error"`, return `(None, False)`, add a rule `{"rule": "code_runner_unavailable", "routing": "recruiter_review"}` and force the action to `recruiter_review`, as is already done for `model_ratings_missing`.
5. **Health and start-up.** Add a `codeRunner` entry to `/api/local/health` and a card on the Health page: run one trivial solution per language through `Sandbox.run`, cached for about a minute, and log a warning at start-up when it fails. Add a coding-run step to `how_to_run.md` section 5.6.

### TECH-3: Alan asks a question during coding, then meets the spoken answer with silence

- Verdict: confirmed. Severity: high (reported as high). Projects: Alan_tech. Size: S.
- Where: backend/alan/tech/brain.py:431-440,546-552; backend/alan/tech/policy.py:212-215; backend/alan/tech/constants.py:128

**Scenario.** A candidate finishes without pressing Run and says 'I'm done'. Alan asks how they would test it. They walk through an example out loud, as invited. Alan says nothing (at most the filler 'Okay.'). The room shows Listening and stays silent until they happen to say a done phrase again, the one-time idle check fires after 3 minutes without typing or speech, or the section clock runs out.

**Evidence.** _after_done (brain.py:549-552) sets the phase to TEST and says 'Before we move on, how would you test this? Feel free to run the tests or walk through an example.' TEST is a quiet phase (constants.py:128), and any utterance in a quiet phase that is not a question, hint request or done phrase returns stay_silent before the model is consulted (brain.py:431-440). Second case: the tick asks 'could you talk me through your approach?' and marks it asked (policy.py:215); the next tick, 5 s later, sees 'approach' in asked and switches to CODE (policy.py:213-214) unless the candidate is already speaking, so the answer lands in a quiet phase, gets silence, and approachStated is never recorded (brain.py:438-439 stores only complexity and edge cases).

**Second reviewer.** The main scenario is real as described, on default settings, and does not depend on the LLM. The second case (ask_approach) is also real but milder, and its mechanism is described incompletely.

Case 1, suggest_test (the reported scenario):
- `_after_done` (backend/alan/tech/brain.py:546-552) sets PHASE_TEST and speaks "Okay. Before we move on, how would you test this? Feel free to run the tests or walk through an example." when the section has no visible run.
- PHASE_TEST is in QUIET_PHASES (constants.py:128). In `_on_coding`, any utterance in a quiet phase whose intent is not hint/question/done returns `stay_silent` before `_m4` is called (brain.py:431-440).
- I ran `detect_intent` on plausible replies. "Let me walk through an example...", "I would test it with an empty list, a single element...", "...so I think that works" and "Okay I ran the tests and they pass" all return None, so all get silence.
- The frontend treats a silent reply as "keep listening" (frontend/src/pages/interview/Room.tsx:456-461) and shows the "Listening…" tag (Room.tsx:656-657). In a quiet phase there is no no-speech timeout (Room.tsx:240-244) and the "Done answering" button is hidden (Room.tsx:747).
- The other invited option also dead-ends. `policy.tick` has no rule that leaves PHASE_TEST after a passing run; the pass rule only covers CODE to TEST (policy.py:222-224). A candidate who presses Run, passes, and says "they pass" also gets silence.
- Entry is plausible. `_DONE` (clarify.py:33-39) matches think-aloud phrases such as "I think this works" and "this should work", so a candidate can trigger the question without meaning to announce completion.
- Nothing tells the candidate that a done phrase is the way forward; I found no such wording in the templates (policy.py:46-69) or the room UI. Bare "Done." does not match `_DONE` either.

Case 2, ask_approach (narrower than claimed):
- The silence does not depend on the 5-second tick race. Even if no tick flips the phase, `_on_coding` itself moves APPROACH to CODE when codeChars >= 40 (brain.py:418-421) and then falls into the quiet-phase return, so the answer is always met with silence.
- "approachStated is never recorded" is overstated. On the no-race path, line 419 absorbs the heuristic approach (12+ words and two approach words; confirmed with a sample sentence). It is lost only when a tick lands between Alan finishing and the candidate's first sound (policy.py:213-214), or when the heuristic misses.
- This is not a stall: the candidate hears at most the filler and carries on coding. On its own it would be low to medium.

Severity stays high because case 1 is a candidate-visible stall of well over 10 seconds after a direct question from Alan. The answer itself is not lost; the turn is still stored.

**Fix (as corrected).** Alan_tech only; three small changes, none needing the model.

1. **Mark the pending question.** Where "test" is appended to `ss["asked"]` (backend/alan/tech/brain.py:549-551 and 472-474), also set a one-shot flag such as `ss["awaiting"] = "test"`. A flag is safer than matching `lastAlanText`, because the model path may reword the line.

2. **Answer the walk-through.** In the quiet-phase early return (brain.py:431-440), if phase is PHASE_TEST, the flag is set and the utterance is a real answer (about 8+ words, so "sure, one sec" stays quiet), clear the flag and return `self._after_done(...)`. Because "test" is already in asked, that asks for complexity or goes to the follow-ups, and it respects an already stated complexity. This is better than forcing PHASE_COMPLEXITY as proposed. The existing "I wasn't finished" continuation covers a walk-through split across pauses.

3. **Answer the Run-tests branch.** In `policy.tick`, add a rule: phase is PHASE_TEST, "test" is in asked, the last visible run is newer than `phaseStartedAt` and passed == total, and "complexity_final" is not in asked. Return `{"action": "ask_complexity", "template": "ask_complexity", "markAsked": "complexity_final", "phase": PHASE_COMPLEXITY}`. `_apply_tick` already handles markAsked, phase and template generically (brain.py:851-880).

4. **ask_approach.** Changing only policy.py:213 as proposed is not enough, because brain.py:418-421 also flips to CODE. In that block, when "approach" is in `ss["asked"]` and approachStated is empty, store the approach (the heuristic value, or the cleaned text if 12+ words), set PHASE_CODE and return a spoken acknowledgement such as `TEMPLATES["ack"]` instead of falling through to silence. In the quiet block, also store `heur["statedApproach"]` when "approach" is in asked and approachStated is empty, which covers the tick-race path.

Optional one-line hardening: end the suggest_test template with "...and tell me when you're done", so the candidate knows the exit phrase.

### TECH-4: Local runner is the default on Linux and Windows outside AMD mode: no jail on Linux, an error on Windows

- Verdict: confirmed, narrowed. Severity: medium (reported as high). Projects: Alan_tech. Size: S.
- Where: backend/alan/tech/config.py:33-36; .env.example:131; backend/alan/tech/sandbox.py:213-227,243,302-311; how_to_run.md:49-50,114,589

**Scenario.** An operator sets up Ollama mode on a Linux box by following section 6 and copying .env.example. Candidate code then runs as the server user with full network access and can read or change the project's .env and database. On Windows with the same file every Run returns a server error and the scoring job fails; that case is documented at how_to_run.md:114 but nothing enforces it.

**Evidence.** With ALAN_LLM_RUNTIME=default the runner is ALAN_TECH_SANDBOX, default 'local', and .env.example sets it to local. sandbox-exec is used only on Darwin (sandbox.py:243), so on Linux the command is the bare interpreter with rlimits (302-305): no network or filesystem restriction. how_to_run says Docker is needed on Linux and to 'keep ALAN_TECH_SANDBOX=docker', but no step sets it for Linux and no code or Health field shows which runner is active. On Windows the local path passes preexec_fn to subprocess.run (310); the error is not caught. Inferred, not run: that Python raises ValueError for preexec_fn on Windows, and that RLIMIT_AS of 512 MB on Linux also stops node from starting.

**Second reviewer.** Every code claim holds, but the reach and severity are narrower than stated.

**What is real (Linux, non-AMD mode)**
- With `ALAN_LLM_RUNTIME=default` the runner is `ALAN_TECH_SANDBOX`, default `local`, and `.env.example` sets it to `local` explicitly.
- `sandbox-exec` is resolved only on Darwin, so on Linux the command is the bare interpreter with rlimits, a scrubbed environment and a temp working directory. There is no network or filesystem restriction.
- Candidate Python therefore runs as the server user: it can read `.env`, `data/alan.db` and the problem bank (hidden tests, reference solutions), and can delete or truncate files.
- No doc step sets docker for Linux. Prerequisites say Docker is needed on Linux, but the only "set `ALAN_TECH_SANDBOX=docker`" instruction is addressed to Windows, and the troubleshooting row says "keep" docker as if it were already set.
- Nothing shows the active runner: `/api/local/health` has no tech or runner field, the frontend has none, and `Sandbox.available_languages()` is never called.
- The only isolation test is skipped off macOS, so the section 4 test run passes on an unjailed Linux box.
- Not in `toDo.md` or the verified/not-verified notes.

**Why it is narrower than claimed**
- **Not the two machines that matter by default.** The development Mac gets the `sandbox-exec` jail. The AMD target runs `amd_dual_gpu`, where the runner is `ALAN_AMD_SANDBOX`, default `docker`. The gap needs Linux plus Ollama or another OpenAI-compatible server, or `./run.sh --default` on a Linux AMD box.
- **Harm needs a hostile candidate.** An honest Python candidate gets a normal interview; nothing stalls or is lost. This is an isolation and integrity gap, not a candidate-visible failure.
- **The Windows half is already handled.** `how_to_run.md` tells Windows operators to set docker. If they skip it, `test_sandbox_grades_python` has no skip marker and would fail in the section 4 test run, before any candidate. The uncaught `ValueError` is real, but it is loud and found beforehand.
- **The node claim is inferred and self-revealing.** I could not confirm on macOS that `RLIMIT_AS` of 512 MB stops node on Linux. If it does, `test_sandbox_grades_javascript_and_has_no_require` would fail in section 4, since node is a prerequisite.

That makes it medium: a silently unisolated runner in a secondary configuration, with a doc that implies otherwise.

**Fix (as corrected).** Smallest safe change, in four parts:

1. **Refuse an unjailed local run.** In `backend/alan/tech/sandbox.py` `_execute`, when `cfg.sandbox == "local"` and `self._sandbox_exec` is None (Linux, Windows, or a Mac without `sandbox-exec`), return `([], "sandbox_error", "Code runner is not isolated on this platform: set ALAN_TECH_SANDBOX=docker")` unless an explicit override such as `ALAN_TECH_ALLOW_UNJAILED=true` is set. Returning before `subprocess.run` also removes the Windows `preexec_fn` `ValueError`.
2. **Make the default follow the platform.** In `backend/alan/tech/config.py:35` use `"local"` on Darwin and `"docker"` elsewhere, and comment out `ALAN_TECH_SANDBOX=local` at `.env.example:131`. Otherwise copying the example file pins `local` on every platform.
3. **Show the runner.** Add one field to `/api/local/health` (`backend/alan/api/local.py`) and the Health page: runner (`local+sandbox-exec`, `docker`, or `local-unjailed`) and, for docker, whether `docker` is on PATH.
4. **Fix the docs.** Change `how_to_run.md:114` to "On Linux and Windows ...", and reword the troubleshooting row at `:589` from "keep" to "set".

Refusing to start the whole server is not needed; refusing code runs with a clear message is enough and does not block non-coding interviews.

### TECH-5: No reliable way to tell Alan you are finished while coding

- Verdict: confirmed. Severity: medium (reported as medium). Projects: Alan_tech. Size: S.
- Where: backend/alan/tech/clarify.py:33-39; backend/alan/tech/brain.py:410-411,431-440; frontend/src/pages/interview/Room.tsx:747

**Scenario.** A candidate finishes early and says 'Okay, done.' Nothing happens and there is no button to press. They must guess a listed phrase such as 'I'm done', or wait for the idle check (3 minutes, once) or the section limit (up to 32 minutes in the default coding format). A Whisper mishearing of the phrase has the same effect.

**Evidence.** In CODE/TEST the 'Done answering' button is hidden (Room.tsx:747) and the only hand-back is the _DONE phrase list. Statements that miss it return silent without a model call (brain.py:431-440); the model's doneWithSection signal is only reachable for questions. Reproduced with detect_intent: 'Done.', 'Okay, done.', 'It's done.', 'I've completed it.', 'I think that's everything.', 'ok I think the code is complete', 'I'm ready to move on.', 'Let's move on.' all return None; 'I'm good with this solution' returns no_more, which is ignored in CODE.

**Second reviewer.** Read Alan_tech/backend/alan/tech/clarify.py:33-39,100-116 and brain.py:410-440, and ran detect_intent in scratch. 'Done.', 'Okay, done.', 'It's done.', 'I've completed it.', 'ok I think the code is complete', 'Let's move on.', 'I think we're done here', 'All tests pass' all return None; 'I'm good with this solution' returns no_more, which brain.py:412 honours only in complexity/followup/wrap. In CODE/TEST a non-question statement returns stay_silent at brain.py:431-440 before any model call, so doneWithSection (brain.py:476) is reachable only for questions ('Can we move on?' -> question -> model). Room.tsx:747 hides 'Done answering' when tech.current.quiet, and that button only submits audio anyway; alan_tech.py has no done endpoint (state, tick, snapshot, run, hint only). Nothing tells the candidate what to say: Room.tsx:725 says 'just talk when you want to' and the go_code template (policy.py:59) gives no hand-back phrase. Other exits are as claimed: all visible tests passing only moves CODE->TEST silently (policy.py:225-226); idle check fires once after 3 min with no typing and no speech (policy.py:258) and asks 'How's it going?', to which a non-listed reply is again dropped; otherwise the section clock (policy.py:194). Not in toDo.md. Mitigation that keeps it at medium: the most natural phrases do work ('I'm done', 'I'm finished', 'I have finished', 'That's it', 'that's done', 'I think I am done'), so a retry in other words usually succeeds.

**Fix (as corrected).** Add POST /tech/done modelled on request_hint (brain.py:322-352): under the session lock, if phase is CODE/TEST/APPROACH call _after_done and emit the interviewer turn; show an 'I'm finished' button next to 'Ask for a hint' in TechEditor while tech.current.quiet. Widen the phrase match only for short utterances (about 6 words or fewer) containing done / completed / complete / move on, not in the general _DONE regex, because think-aloud lines like 'once this loop is done' would otherwise end coding early. Also append the phrase to the go_code template ('...tell me "I'm done" when you want me to look').

### TECH-6: After a silent reply the room listens again at once and can calibrate itself deaf

- Verdict: confirmed. Severity: medium (reported as medium). Projects: Alan_tech. Size: S.
- Where: frontend/src/pages/interview/Room.tsx:370-387,456-461,240-246,747; frontend/src/lib/answerCapture.ts:247-257

**Scenario.** A candidate thinks aloud while coding on laptop speakers. A reply takes about 1 s, Alan says 'Okay.', the silent reply arrives and listening restarts while 'Okay.' is still sounding (or while the candidate has resumed talking). From then on speech is not detected: 'I'm done' and hint requests are not heard. It lasts until Alan next speaks by himself (time check, idle check) or the candidate presses Repeat.

**Evidence.** Every new capture takes the median of its first 24 level samples (about 400 ms) as the noise floor and needs 3.4 times that to count as voice (answerCapture.ts:247-257). On a silent reply the room starts a new capture immediately (Room.tsx:456-461) with no Alan speech in between, and without waiting for the filler: the filler is spoken at 0.9 s (376-386) and only the 'wasn't finished' listener is paused for it. In quiet phases there is no no-speech timeout (240-246) and no Done button (747). Inferred, no browser run: that the microphone hears the filler through speakers (the comment at Room.tsx:370-373 assumes it does) or the candidate's continuing speech during those 400 ms, and that the raised threshold then blocks normal speech.

**Second reviewer.** Code facts all hold. answerCapture.ts:244-257: each new AnswerCapture sets noiseFloor to the median of its first 24 level samples and requires rms > max(0.015, floor*3.4) for 150 ms; nothing is carried between captures. Room.tsx:456-461: a silent reply calls refreshTech then startListening at once; the filler handle (Room.tsx:382) is not awaited or stopped, and clearing fillerTimer at 416 does not stop a filler already speaking. Filler is on by default (tech/config.py:57, FILLER_AFTER_MS=900 at Room.tsx:61). In quiet phases noSpeechTimeoutMs is undefined (Room.tsx:240-246) so a capture that never detects speech never ends by itself, and there is no Done button (747). Recovery only when Alan next speaks via tick/hint button or the candidate presses Repeat; audio recorded meanwhile is discarded on cancel (Room.tsx:530). One part needs no browser inference: if the candidate resumes speaking within roughly the first 200-400 ms of the restarted capture, the floor becomes their own voice level and the threshold 3.4x that, by the code alone. The continuation listener does not cover this gap: it needs its own 400 ms calibration plus 150 ms onset, and it is cancelled during the filler (Room.tsx:379-381). Still inferred (no browser run): that the microphone hears the filler through speakers. The mic is opened with echoCancellation:true (Screens.tsx:344); whether Chrome/Edge cancels OS speech-synthesis output is not established, and the project's own comment at Room.tsx:370-373 assumes it does not. The filler variant also needs the reply to land in the ~0.5 s the filler sounds (0.9-1.4 s after submit), plausible for code-path silent replies whose cost is Whisper only. Not in toDo.md (the listed loudness-detector item is about typing/TV counting as speech, the opposite failure). Medium is right: intermittent, bounded by Alan's next line, but 'I'm done' and questions go unheard meanwhile.

**Fix (as corrected).** Give AnswerCapture an optional initialNoiseFloor and, for the restart after a silent reply and for the continuation listener, pass the floor measured by the last capture that started right after Alan finished speaking (skip recalibration, or clamp the new floor to at most ~1.5x the previous one). In the silent branch (Room.tsx:456-461) await the filler's done promise before startListening (keep the handle in a ref). Skipping the filler in quiet phases is optional and loses cover for slow model replies to questions, so prefer the two changes above.

### TECH-7: No final code save: typing since the last 3-second pause is lost at the section limit, and can land in the next problem

- Verdict: confirmed. Severity: medium (reported as medium). Projects: Alan_tech. Size: S.
- Where: frontend/src/pages/interview/TechWorkspace.tsx:23,97-108,110-155; backend/alan/tech/policy.py:194-195; backend/alan/tech/brain.py:812-819; backend/alan/tech/scoring.py:284-287

**Scenario.** A candidate is typing the last lines when the section clock reaches zero. Everything typed since their last 3-second pause is dropped and hidden tests run on the earlier version. In the warm-up format the warm-up code is then stored as snapshot 1 of the main problem, so the next tick sees 40+ characters and Alan says 'Before you go further, could you talk me through your approach?' before the candidate has typed anything.

**Evidence.** Code is saved only by a trailing 3 s debounce that restarts on every keystroke (TechWorkspace.tsx:145-155) or by Run. flush('final') is never called anywhere. The server ends a section on the clock even while the candidate types (policy.py:194-195; typing does not block the tick, brain.py:283-289) and takes final code from the latest snapshot (brain.py:812-819), which hidden tests then use (scoring.py:284-287). The section-change effect (97-108) does not clear the pending timer, and flush reads sectionRef.current when it fires (line 120), so the old code is posted under the new section id; the server accepts it when the new section also has an editor (coding_with_warmup: warm-up then coding).

**Second reviewer.** Both halves verified. Save path: TechWorkspace.tsx:145-155 is a trailing 3 s debounce reset on every keystroke; flush is called only from that timer, language switch (159,166) and Run (175); grep finds no call with 'final'; unmount (138-143) clears the timer without saving. Server: brain.py:283-289 returns early only for speaking/alanSpeaking/recent advance, not typing, so policy.py:194-195 move_on fires while typing; _advance_section (brain.py:718-723) copies the latest stored snapshot into final_code (brain.py:812-819) and scoring.py:284-287 runs hidden tests on snaps[-1]. Cross-section write: the section-change effect (TechWorkspace.tsx:97-108) sets sectionRef and lastSent but does not clear pending; the old timer then calls flush('debounce', oldValue), which posts sectionId: sectionRef.current (line 120) = the new section; workspace.py:66-69 only rejects when the id differs from the current section or it has no editor, so warm-up code is stored as seq 1 of the main problem. policy.py:212-215 then yields ask_approach on the next listening tick (codeChars>=40 and a meaningful change), and after that brain.py:418-421 / policy.py:213-214 push the section to CODE, so the clarify/approach conversation (complexity, 'can we do better') for the main problem is skipped. Reachability is better than 'non-default': the challenge form preselects format 'coding_with_warmup' (frontend/src/pages/local/ChallengesPage.tsx:228), and an 8-minute warm-up ending on the clock while the candidate types is likely. Limits: the stray write happens only if the candidate types nothing after the editor swaps (a later keystroke clears the old timer at line 151); the lost text is one typing burst since the last 3 s pause. Not in toDo.md. One part of the proposed fix cannot work: a client-side 'flush before a section change' is too late, because the client learns of the change from the tick response after the server has already ended the section and would reject the old section id.

**Fix (as corrected).** (1) In the section-change effect clear pending.current, and bind each scheduled save to the section id captured at keystroke time (drop it if it no longer equals sectionRef.current). (2) Make the server see the latest code before it can move on: send unsaved editor content with each 5 s tick (sectionId, language, code) and have TechBrain.tick store it as a snapshot before policy.tick runs; or, minimally, flush from the tick loop whenever the editor is dirty and have tick defer move_on by one tick when heartbeat.typing is true. (3) On unmount send a last save for the still-current section.

### TECH-8: macOS runner: candidate code can read any server file and leave processes behind

- Verdict: confirmed. Severity: medium (reported as medium). Projects: Alan_tech. Size: M.
- Where: backend/alan/tech/sandbox.py:213-237,308-317

**Scenario.** Default set-up on a Mac with the candidate on another LAN computer. A candidate who wants to cheat prints the reference solution or hidden tests from data/alan.db, or the secrets in .env, into the test output panel. A less careful one starts background processes that outlive every run. The code is in the snapshots, but nothing flags it.

**Evidence.** The sandbox-exec profile is '(allow default)(deny network*)(deny file-write*)' plus the temp dir (230-237): reads and process creation are allowed. Reproduced here: candidate code read a file outside its temp dir and the text came back in the visible test's printed output; a child '/bin/sleep 47' was still alive (parent pid 1) after the run timed out; the JavaScript vm context was escaped with this.constructor.constructor('return process')(). There is no process-count limit and no memory limit on macOS (RLIMIT_AS is Linux only, 223-224). Output is read fully into server memory and cut to 16 MB afterwards (308-317), so top-level printing in a loop grows the server process for the whole timeout.

**Second reviewer.** sandbox.py:230-237 is '(allow default)(deny network*)(deny file-write*)' plus writes to the temp dir; reads and process creation stay allowed. Reproduced in scratch with ALAN_TECH_SANDBOX=local on this Mac: candidate Python read a file outside its temp dir and the text came back in the visible case's stdout; a Popen'd /bin/sleep was still alive after the run returned (subprocess.run's timeout kills only the direct child, sandbox.py:308-314; os.setsid at 225 is never used for a group kill) and, because it inherited the stdout pipe, it also held the run for the full 6 s timeout; the JS vm context was escaped with this.constructor.constructor('return process')() (harness at sandbox.py:106-110). RLIMIT_AS is Linux-only (223-224); output is collected by capture_output and truncated only afterwards (317). Exfiltration path is real: 2,000 chars of stdout per visible case (lines 88-95) and the unbounded 'actual' return value are sent to the candidate (workspace.py _case_view). The server's .env holds a JWT_SECRET setting (name only checked), so a read of .env gives more than test answers. Default reach: ALAN_TECH_SANDBOX defaults to 'local' (tech/config.py:33-36) and how_to_run.md:50 says macOS uses the built-in sandbox; the AMD profile defaults to Docker (ALAN_AMD_SANDBOX) and Linux/Windows are told to use Docker (how_to_run.md:49,114-115), so this is the Mac deployment only. The module docstring (sandbox.py:13-14) says 'use docker when the server is shared' but how_to_run.md does not warn that reads are open. Requires a deliberately dishonest candidate, hence medium, not higher. Not in toDo.md.

**Fix (as corrected).** In _macos_profile add, after the allow-default line, (deny file-read* ...) for the data directory, the project .env files and the user's home secrets (not the whole project root if python3 resolves to the project .venv), and (deny process-fork); test both harnesses still start. In _execute use Popen with start_new_session=True and os.killpg on timeout and on normal exit, and read stdout/stderr through a reader capped at max_output_bytes. State in how_to_run.md that on a Mac with candidates on other machines ALAN_TECH_SANDBOX=docker is the safe setting.

### TECH-9: One failed state request at room start gives a coding interview with no editor

- Verdict: confirmed. Severity: medium (reported as medium). Projects: Alan_tech. Size: S.
- Where: frontend/src/pages/interview/Room.tsx:206-215,553-554,596-602,648

**Scenario.** The state request fails once when the candidate enters the room (server busy, a brief network drop on the LAN). The interview proceeds by voice; Alan says the problem is on the screen and to code it up, but there is no problem panel, no editor, no hint button, and no tick, so sections never move on by the clock. The candidate would have to reload the page to recover.

**Evidence.** The room decides whether the session is technical from a single GET /tech/state at boot; any error is swallowed as 'not a technical interview' (596-602). With tech null, refreshTech returns at once (207), the tick loop never starts (554) and the editor layout is not rendered (648). The request helper has no retry (api/client.ts request).

**Second reviewer.** Room.tsx:596-602 treats any failure of the single GET /tech/state at boot as 'not a technical interview'; request() in frontend/src/api/client.ts:144-197 has no retry and throws ApiError(0) on a network error. With tech null: refreshTech returns at once (Room.tsx:207) so later turns cannot repair it, the tick effect returns (554) so no time checks and no section move-on by the clock, and the editor layout is skipped (648, 728), leaving no problem panel, editor, Run or hint button. The interview still proceeds because firstTurn is a prop (603-605) and the server keeps running the technical brain. The server distinguishes the real negative case with a 400 (alan_tech.py:85-86), so the client could tell the two apart but does not. No message tells the candidate to reload. Likelihood is low (one request must fail: a Wi-Fi blip from a LAN machine, or a 5xx such as a SQLite lock), which is why medium and not high, but the result for that candidate is an unusable coding interview. Not in toDo.md.

**Fix (as corrected).** At boot treat only ApiError status 400 as non-technical; for any other failure retry 3-4 times about 1 s apart and, if it still fails, show the room's error state with Retry instead of presenting the first turn. Remove the 'if (!techRef.current) return' guard in refreshTech unless the session is known non-technical, so the check after each Alan turn self-heals. Simplest alternative: pass interviewType from the status object the parent already has (Screens.tsx:149) and use it to decide the track.

### TECH-10: Ollama mode: the background code observer can sit in front of a live answer

- Verdict: confirmed, narrowed. Severity: medium (reported as medium). Projects: Alan_tech. Size: S.
- Where: backend/alan/tech/config.py:50-51; backend/alan/tech/workspace.py:117-119,178-202; backend/alan/services/alan/brain/brain_llm_client.py:155,537-594

**Scenario.** Default Ollama set-up. The candidate stops typing for a minute to think, so the gate lets the observer call go. They then ask a clarifying question the table cannot answer. The live call waits for the observer to finish and then re-reads its prompt: on the recorded 7B Mac speeds that is roughly 10 to 25 s more before Alan answers, covered only by one 'Okay.'.

**Evidence.** The observer is on by default and runs on every third stored snapshot (workspace.py:117-119) as a background call with up to 200 output tokens and a 30 s x 4 timeout. The priority gate only delays a background call before it starts (brain_llm_client.py:586-588); once sent it is not cancelled, and live and background calls use separate semaphores, so a live m4_tech call is sent while it runs. In Ollama mode both use the same model. Inferred: that the server queues the live call behind the running one and that the observer's different prompt evicts the m4_tech prompt cache. AMD mode is not affected (separate lanes).

**Second reviewer.** Code facts confirmed: observer on by default (tech/config.py:50; .env.example:144), triggered on every third stored snapshot with a change (workspace.py:117-119), one at a time per session (161-176), up to 200 output tokens, timeout 30 s x multiplier 4 (brain_llm_client.py:155; config.py:99). The gate (brain_llm_client.py:537-568, 586-588) only delays the start; nothing cancels an in-flight background call, and live and background use separate semaphores (333-334), so a live m4_tech call is sent alongside. In default mode both resolve to the same server and model (config.py:89-90) and the same num_ctx (brain_llm_client.py:779-789), so there is no reload thrash. AMD mode is unaffected (541-544). Narrower than it reads: the observer starts only after 60 s with no typing, speech or turn (ALAN_LLM_LIVE_PRIORITY_WINDOW_S=60, config.py:139; _note_live at brain.py:283-284), so the collision needs the candidate to go quiet for a minute and then have a model-bound call begin within the observer's roughly 15-25 s run. Only questions the clarification table misses reach the model in coding phases; hint requests, 'I'm done', statements and tabled questions are code paths (brain.py:398-440). The 10-25 s delay rests on server behaviour not established in code: that the server queues the live call and that the observer's prompt evicts the m4_tech prefix. If the server keeps a single prompt cache, the eviction would hit the next live call after every observer run, overlap or not; that is likewise unverified. The benefit at stake is small: the observer only adds a 1-minute bonus to the stuck estimate (policy.py:95-96) and reviewer notes. Not in toDo.md (section 4 lists the reverse case, live holding background); docs/optimization-review.md:86 mentions shared-GPU contention in general.

**Fix (as corrected).** Default observer_llm to false unless ALAN_LLM_RUNTIME is amd_dual_gpu or ALAN_LLM_FAST_BASE_URL is set (tech/config.py:50), and change .env.example:144 and the project's own .env, which sets ALAN_TECH_OBSERVER_LLM explicitly and would override the new default. Aborting an in-flight observer request is a larger change and not needed for this. On the first real Ollama interview, read prompt_eval_cached_count on the m4_tech call that follows a tech_observer call before deciding whether to re-enable it.

### TECH-11: A hint or policy line can be stored and penalised but never spoken

- Verdict: not double-checked. Severity: low (reported as low). Projects: Alan_tech. Size: S.
- Where: frontend/src/pages/interview/Room.tsx:527-535,544,570; backend/alan/tech/brain.py:314-318,345-348,844-846

**Scenario.** The candidate presses 'Ask for a hint' just as a spoken sentence of theirs reaches end-of-turn. The hint counter goes up and the score penalty applies, but Alan never says the hint. The same race on a section move-on means the next problem's introduction is not spoken. The window is the request round trip, so it is rare with the default verbatim hints and wider with ALAN_TECH_HINT_LLM=true.

**Evidence.** The server writes the interviewer turn, the state change and (for hints) the AlanTechHint row with its penalty before it replies. The client drops the returned turn if an answer started submitting or speech began while the request was in flight (interjectTurn returns on submitting, 529; tick result ignored when hasSpeech, 570). The text is shown nowhere else.

**Proposed fix.** Queue a server-initiated turn and speak it after the in-flight answer returns instead of dropping it.

### TECH-12: Reading the problem in silence gets 'Sorry, I didn't catch that' and the introduction again

- Verdict: not double-checked. Severity: low (reported as low). Projects: Alan_tech. Size: S.
- Where: frontend/src/pages/interview/Room.tsx:51,240-246; backend/alan/tech/brain.py:364-367; backend/alan/tech/plan.py:126-129

**Scenario.** A candidate reads a harder problem silently for two or three minutes. Every 90 s Alan says he did not catch that and re-reads the introduction, until the candidate speaks or has typed 40 characters.

**Evidence.** The clarify phase is not a quiet phase, so the 90 s no-speech timeout applies and submits an empty answer; the brain replies 'Sorry, I didn't catch that.' plus the whole last line (brain.py:367). The introduction it repeats tells the candidate to 'Take a moment to read it'.

**Proposed fix.** Treat silence in the clarify phase like the quiet phases (stay silent), and leave the nudge to the existing clarify-overrun tick.

### TECH-13: During coding one recording stays open until the candidate speaks

- Verdict: not double-checked. Severity: low (reported as low). Projects: Alan_tech. Size: S.
- Where: frontend/src/lib/answerCapture.ts:158,281-286; frontend/src/pages/interview/Room.tsx:240-246,316-323

**Scenario.** A candidate codes silently for 25 minutes, then says 'I'm done'. The reply is a few seconds slower than usual on this Mac, more on a slower CPU or over Wi-Fi, because the whole recording is uploaded and decoded first.

**Evidence.** In quiet phases the capture has no time limit and the recorder runs from the moment listening starts, so all silence before the first word is uploaded as one base64 body (the utterance route has no size limit). Measured here with the cached base.en model: 25 minutes of quiet with key clicks plus one sentence took 2.7 s to recognise (10 minutes: 1.3 s; the sentence alone: 0.4 s) and the text was correct. Upload size was not measured (no browser).

**Proposed fix.** In quiet phases restart the recorder every minute or so while no speech has been detected, keeping only the last few seconds.

### TECH-14: Section clocks keep running through a reload or an outage

- Verdict: not double-checked. Severity: low (reported as low). Projects: Alan_tech. Size: S.
- Where: backend/alan/tech/state.py:48-62; backend/alan/tech/policy.py:73-78,194-195; backend/alan/tech/brain.py:726

**Scenario.** The browser crashes or the server is restarted during the coding section and the candidate is back ten minutes later. Those ten minutes are gone from the problem; if the limit has passed, the first tick says 'Let's pause this one here' and moves on.

**Evidence.** Section and interview time are wall-clock differences from stored start times; nothing pauses or extends them, and the technical track has no pause handling. The first tick after the limit moves on, and sections are skipped when under 4 interview minutes remain (brain.py:726).

**Proposed fix.** Record the time of the last tick or turn and, when a gap of more than about 30 s is seen, shift sectionStartedAt and interviewStartedAt forward by the gap (with a cap).

## Performance

PERF audit of Alan and Alan_tech, read-only. Seven findings: one high, three medium, three low. Nothing here blocks a single offline interview; the high and medium items all appear when interviews run back to back or overlap in the default Ollama mode (one model server), or concern the session recording.

Most important:
- PERF-1 (high, inferred): the gate that keeps background model calls away from a live interview only looks at the last 60 s of model calls. A candidate answer longer than about 45 s opens it, so the previous candidate's scoring or the next candidate's planning starts mid-answer and the live turn then waits behind it.
- PERF-3 (medium, reproduced): the 15-second recording chunks are each written to a new file because the browser never sends a file name. A 25-minute interview leaves about 100 fragments, only the first playable, and the reviewer page shows no recording at all.
- PERF-2 (medium): planning jobs (a candidate is waiting) and scoring jobs (nobody is waiting) share two workers with no priority.
- PERF-4 (medium): the "rare" context-window bump triggers at about 36,300 prompt characters for the scorer, roughly half the size at which it is actually needed, so scoring a full-length interview reloads the model twice.

The admin pages, database growth, prompt size per turn, payload encoding, polling and thread-pool sizing were checked and are sound; details are in checked_ok.

Alan_tech has the same gaps (the shared files are identical). Its background code observer, on by default, makes PERF-1 routine during coding sections, and its optional nightly backup script multiplies the disk growth in PERF-5.

One thing to know about the shared scratch folder: while cleaning up my own files I deleted `x.db` and the `media/` folder in /private/tmp/claude-501/-Users-aman-mac--claude-spares-spare-VNtz2I/42f77a25-5a7f-4fce-bce5-34591a696f17/scratchpad/audit, which other audit steps also use. Nothing under either project folder was touched, but a sibling step that relied on those scratch files may need to recreate them.

### Checked and found sound

- Alan/backend/alan/api/alan_sessions.py: every candidate route is a sync handler on the server thread pool (40 threads by default, the pool size is the library default and was not measured); one waiting answer holds one thread, so a handful of simultaneous candidates cannot exhaust it.
- Alan/backend/alan/api/alan_sessions.py (_decode_base64, submit_alan_utterance): base64-in-JSON answer audio costs 6 ms to parse and decode at 1 MB and 65 ms at 10 MB (measured on synthetic data); encoding overhead is not a factor on a LAN.
- Alan/backend/alan/services/alan/orchestrator_service.py (submit_utterance, _advance_turn): nothing avoidable on the request path; audio storage and timing rows are written on background threads after the reply, and all turn writes go in one transaction.
- Alan/backend/alan (AST scan of every `with db_session()` block): no database session is held open across a model call, transcription or sleep, so a slow model cannot hold the SQLite write lock.
- Alan/backend/alan/db.py: WAL mode with a 30 s busy timeout; short per-call sessions.
- Alan/backend/alan/services/alan/brain/brain_orchestrator.py (_build_conversation_tail, _conversation_tail_entries, _build_compact_context): the evaluator prompt carries at most 4 recent turns, so it does not grow with the number of turns. Recorded session de42: 3,712 to 3,992 input tokens across 14 turns, about 3,482 of them served from the prompt cache. Individual answers are not length-capped, so a very long answer does enlarge the uncached part.
- Alan/backend/alan/services/alan/brain/m4_v13_ack_planner.py: acknowledgement history is capped at 256 entries; process_log at 256 and concerns at 50 in brain_orchestrator.py.
- Alan/backend/alan/services/alan/reviewer_service.py (list_sessions, _get_session_total_costs, get_debug): the session list is paginated (max 100), reads only token columns from alan_llm_calls by session index, and never loads stored prompts; 2 to 3 ms for a 20-session page on a synthetic 620 MB table.
- Alan/backend/alan/services/admin/alan_monitoring_service/__init__.py: one dashboard load scans alan_llm_calls 8 times with no created_at index, but each scan measured 30 ms at 9,000 rows (300 interviews, 186 MB) and 101 ms at 30,000 rows (1,000 interviews, 621 MB) on a synthetic copy of the schema; not worth changing.
- Alan/data/alan.db (read with sqlite3 -readonly): alan_llm_calls averages 16.9 KB of request per call and about 0.3 MB per recorded session; alan_turn_state_snapshots 0.65 to 2.1 KB per turn. Database growth is roughly 0.6 MB per full interview, not a concern for hundreds of interviews.
- Alan/backend/alan/services/alan/llm_call_log_service.py and audit_log_service.py: the call log is written on a separate thread; audit rows are single small inserts.
- Alan/backend/alan/services/alan/session_service.py (get_status): the 2.5 s status poll is one primary-key read and stops when the candidate enters the room (frontend/src/pages/interview/InterviewFlow.tsx:234).
- Alan/frontend/src/pages/interview/Room.tsx and integrity.ts: no server polling during the interview beyond a 15 s recording chunk, a per-minute telemetry post (4 pings) and a per-minute face snapshot; Alan_tech adds a 5 s code-loop tick that makes no model call.
- Alan/backend/alan/services/alan/speech_to_text_service.py: decoded audio for a 5-minute answer is about 40 MB transient (computed from the code, not run); the model is loaded once and preloaded at start. Utterance audio has no size cap in api/schemas/alan_sessions.py, which only matters for a turn held open by noise (already in toDo section 2).
- Alan/backend/alan/metrics.py, api/common.py (RateLimiterMemory), services/alan/brain/prompt_store.py: in-memory buffers and caches are bounded.
- Alan/backend/alan/main.py: no log file is written by the app (stdout only), so there is no log growth to manage unless the operator redirects output.
- Alan/backend/alan/services/alan/orchestrator_service.py (_to_turn_view, _local_tts_audio_url): with the default browser voice no audio URL is issued, so there is no extra round trip before Alan speaks.
- Alan/backend/alan/services/alan/brain/brain_llm_client.py (_num_ctx_for): with the default single model, live and background calls use the same 16,384 window, so the two tiers do not thrash the model by themselves (the exception is PERF-4).
- Alan_tech/backend/alan/queues.py: the durable job table adds one small query per idle worker per second; no measurable cost.
- Alan_tech/frontend/src/lib/faceTracker.ts: the face model (3.8 MB) and its runtime (9.5 MB) are served locally and loaded lazily, outside the admin bundle.

### PERF-1: A background model call can start in the middle of a long answer and stall the live turn (default Ollama mode)

- Verdict: confirmed, narrowed. Severity: high (reported as high). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:531-557 (gate), :398-403 and :422-423 (only caller of note_live_activity), :581-588; Alan/backend/alan/config.py:139-140; Alan_tech: Alan_tech/backend/alan/tech/workspace.py:119,194 and tech/config.py:50-51

**Scenario.** Default settings, one Ollama server, interviews back to back. Candidate A finishes; scoring A (5 model calls) is queued. Candidate B starts and gives a 60-second answer. Scoring A's next call starts during that answer. B stops talking and sees 'Alan is thinking…' until that call finishes: up to 70 to 105 s at the Mac's recorded speeds, then a cold prompt re-read (22 s recorded). If it passes 60 s the first attempt times out and counts toward the shared circuit breaker. This can repeat once per background call. Alan_tech: the code observer is on by default and runs after every third code snapshot, and coding sections are exactly the long silent stretches where the gate is open, so a spoken question during coding regularly lands behind an observer call. The AMD dual-GPU mode is not affected (separate lanes, gate skipped).

**Evidence.** Verified in code: `_live_busy` is true only while a live call is in flight or one ended within ALAN_LLM_LIVE_PRIORITY_WINDOW_S (60 s). Nothing marks an interview as live between model calls: `note_live_activity` says it covers 'the candidate is speaking' but is called only from the warm-up. The live call starts only after the answer has been uploaded and transcribed (orchestrator_service.py:712-717, then _advance_turn). So the gap between two live calls is Alan's spoken reply + the answer + the 2.4 s end wait + recognition; any answer over about 45 s exceeds 60 s and the gate opens. A background call that has started cannot be interrupted. Recorded background call lengths on the Mac (data/alan.db): m5_scorer 72 to 105 s, m5_scorer_summary 70 to 76 s, m1_plan 69 to 101 s, evidence_extractor 39 to 70 s. The live evaluator's budget is 15 s x 4 = 60 s with one retry (brain_llm_client.py:120, 190-193), so about 120 s before a 503. The plan-ready warm-up for another candidate (evaluator_warm_up.py) bypasses both the gate and the semaphores. Inferred, not confirmed: that one Ollama model serves requests one at a time (or shares the GPU and evicts the cached evaluator prompt), so the live call queues behind the background call.

**Second reviewer.** The core mechanism is real in Alan and in Alan_tech's non-technical tracks, but three parts of the report are wrong or overstated.

**What holds**
- The gate in `brain_llm_client.py:531-557` is purely time-based: a background call waits only while a live call is in flight or one started or ended within 60 s (`config.py:139`).
- In Alan, `note_live_activity` has no caller except the two warm-up paths (`brain_llm_client.py:423`, `:461`).
- The live call starts only after upload and Whisper (`orchestrator_service.py:708-716`), so the gap between live calls is Alan's speech + the answer + the end wait + recognition. Any answer over roughly 45 s opens the gate.
- A background call that was waiting is released exactly 60 s after the last live call, which is mid-answer, so it reliably overlaps the end of that answer. This repeats for each remaining background call.
- Nothing defers scoring or planning while a session is in progress (`queues.py`, `post_session_pipeline_service.py`), and `how_to_run.md` gives no instruction to space interviews out.

**What is wrong or narrower**
- **Alan_tech technical track is already handled.** `tech/brain.py:197-202` marks live activity from `start()` (:220), `advance()` (:235) and the 5 s tick whenever the candidate is typing or has spoken (:283-284, fed by `Room.tsx:555-574`). The observer is triggered by typing, so it waits until 60 s after typing and speech stop. It is also a small call (200 output tokens, `workspace.py:193-201`). The claim that a spoken question "regularly lands behind an observer call" does not hold.
- **The circuit-breaker detail is wrong.** A failure is recorded only after the retries are exhausted (`brain_llm_client.py:633-637`), and a success resets the count (:617). A first-attempt timeout followed by a successful retry records nothing.
- **It needs overlapping sessions.** A lone candidate never hits it: no background call type runs during a session's own interview. It needs another session's scoring, planning or restart recovery (`main.py:108-115`) pending on the same Ollama server.
- **No answer is lost.** On a 503 the room resubmits the same answer after 5 s and 30 s (`Room.tsx:48`, `:336-349`).

**Still inferred**
- That Ollama makes the live call wait behind, or share the GPU with, the background call. Fast and background calls use the same model and the same context size by default (`_num_ctx_for`, :779-789), so there is no reload; the stall depends on Ollama's parallel setting.
- The 70-105 s figures are from the development Mac; a faster GPU shortens the stall proportionally.

Not in `toDo.md`: section 4 lists only the reverse effect (a live interview holding another candidate's planning), and section 6 says of scoring that "Nobody is waiting on it".

**Fix (as corrected).** Backend-only, so no frontend rebuild is needed.

1. **Mark live activity from requests an in-progress session already makes.** Call `Container.get(BrainLlmClient).note_live_activity()` when the session is `in_progress`:
   - at the top of `OrchestratorService.submit_utterance`, before Whisper (covers recognition time);
   - in the recording-chunk route `POST /alan/sessions/{id}/recording` (`api/alan_sessions.py:988`; the browser sends a chunk every 15 s, `integrity.ts:114`, but only when a camera stream exists);
   - in the once-a-minute liveness/telemetry routes (`integrity.ts:259-266`), as the camera-off fallback.
2. **Raise the `ALAN_LLM_LIVE_PRIORITY_WINDOW_S` default from 60 to about 150.** A 60 s heartbeat cannot reliably hold a 60 s window. This also covers Alan's own speech, when the room sends nothing on a camera-less session.
3. **Plan-ready warm-up:** skip it when `_live_busy()` is true, in `warm_up` / `warm_up_sequence` for the plan-ready caller (`claim_extraction_service.py:624`). That is simpler than routing it through the gate. Keep the interview-start warm-up as it is.
4. **Alan_tech technical track:** no change; the tick already does this.

Two limits to state alongside the fix:
- `ALAN_LLM_BACKGROUND_MAX_WAIT_S=900` still lets a held background call through after 15 minutes, so one stall per long interview remains possible unless that is raised too.
- The fix lengthens the known toDo section 4 item (a live interview holding another candidate's planning). Pair it with planning before arrival (toDo section 6) or a second server via `ALAN_LLM_FAST_BASE_URL`.

Until the code changes, add an operator note to `how_to_run.md` section 6: on a single Ollama server, do not start the next candidate until the previous session shows as scored. Setting `ALAN_LLM_LIVE_PRIORITY_WINDOW_S=180` in `.env` is a partial stopgap, since the existing setting only measures from the last model call and answers longer than that still open the gate.

### PERF-2: Planning jobs wait behind scoring jobs: one shared pool of two workers, no priority

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/queues.py:44; Alan/backend/alan/config.py:245; Alan/backend/alan/services/alan/claim_extraction_service.py:147-153 and post_session_pipeline_service.py:176-183; Alan_tech: Alan_tech/backend/alan/queues.py:220,434-457

**Scenario.** Interview day, default settings. Candidates A and B have finished within a few minutes of each other (or a restart re-enqueued two sessions in 'processing'). Both workers are running scoring. Candidate C opens the link: the planning job is queued and does not start until one scoring job ends. C sits on 'Preparing' for the remaining scoring time (minutes at the recorded speeds; much longer if another interview is live and the scoring calls are parked in the gate) plus the 70 to 240 s plan itself.

**Evidence.** Verified in code: both job kinds run on one executor sized by ALAN_JOB_WORKERS (default 2, same value in .env.example and the project's .env). Alan_tech's durable queue claims the oldest due row from any queue (`order_by(J.next_run_at, J.created_at)`), so it has the same first-in-first-out behaviour with two workers. A scoring job makes about five model calls, and in Ollama mode each call can sit in the live-priority gate for up to ALAN_LLM_BACKGROUND_MAX_WAIT_S (900 s) while holding its worker thread (brain_llm_client.py:537-568). Recorded scoring time with no waiting at all was 3.5 to 5.5 minutes per session on the Mac. Related to toDo section 4 item 1 ('a live interview can hold another candidate's planning for up to 15 minutes') but a different mechanism: here the planning job does not get a worker at all, the wait is not bounded by 15 minutes, and it also happens in AMD mode where the gate is off.

**Second reviewer.** Code matches the claim. Alan: one ThreadPoolExecutor sized by ALAN_JOB_WORKERS (default 2 in config.py:245, .env.example:70, and set in .env) serves both queues, first in first out (Alan/backend/alan/queues.py:44,91). Alan_tech: every worker calls claim_next() with no queue filter and the claim orders by next_run_at, created_at (Alan_tech/backend/alan/queues.py:211-221,434-437). Planning is enqueued at session creation (alan_sessions.py:204), and the candidate's Preparing screen polls with no timeout or fallback (frontend/src/pages/interview/InterviewFlow.tsx:233-266, Screens.tsx:103-155), so a queued plan is simply a longer wait. No guard, priority or doc instruction covers it; toDo section 6 even says of scoring speed 'Nobody is waiting on it', which this scenario contradicts. Reachability: both workers must be running scoring at once. That needs two interviews ending close together, a bulk rescore from the reviewer (post_session_pipeline_service.py:190-241 enqueues one scoring job per session, so planning waits behind all of them), or a restart that re-enqueues 'processing' sessions (main.py:113-115). It can also arise in default Ollama mode with back-to-back single interviews: A's scoring calls are parked by the live gate during B's interview (brain_llm_client.py:537-568), B then finishes and takes the second worker, and C's plan waits; this path is timing-dependent. With strictly one candidate at a time and scoring finished before the next arrives it does not occur. The wait is on the pre-interview screen that already warns of minutes, so medium, not high. Inferred, not confirmed from code: how much a dedicated worker helps on a single GPU, since the plan's model calls still share the background semaphore (ALAN_LLM_MAX_CONCURRENT=2, brain_llm_client.py:334) and the one model server with the scoring calls.

**Fix (as corrected).** Reserve one worker for planning rather than re-ordering. Alan: in queues.py add a second single-thread executor and submit ALAN_CLAIM_EXTRACTION_JOB_QUEUE jobs to it. Alan_tech: let _worker_loop take an optional queue list and start one extra thread with claim_next([ALAN_CLAIM_EXTRACTION_JOB_QUEUE]) alongside the general workers. An ordering term in claim_next alone is not enough: it only helps jobs still waiting and does nothing when both workers are already inside a scoring job. Until fixed, operators should avoid bulk rescoring while candidates are arriving.

### PERF-3: Session recording is stored as about 100 separate fragments and is never shown to the reviewer

- Verdict: confirmed. Severity: medium (reported as medium). Projects: both. Size: S.
- Where: Alan/frontend/src/api/client.ts:344-351; Alan/frontend/src/pages/interview/integrity.ts:90,103,114; Alan/backend/alan/api/alan_sessions.py:989-1011; Alan/backend/alan/services/alan/media_service.py:144-168; Alan/backend/alan/services/alan/reviewer_service.py:741-765; Alan/backend/alan/services/alan/alan_session_media.py:230-231. Same code in Alan_tech (client.ts:360-367, integrity.ts:134-158, media_service.py:157-181).

**Scenario.** Any interview with default settings. For 25 minutes the candidate's browser encodes video and uploads about 1.1 MB every 15 s; the server writes about 100 files totalling at least 112 MB under data/media/<session>/recording/. Afterwards the operator opens the session and there is no recording to watch; the files on disk are 15 s pieces of which only the first plays. The cost is paid on every interview (candidate CPU, upload, disk) for nothing usable.

**Evidence.** The browser records camera and microphone at 600 kbit/s video and uploads a chunk every 15 s with `append=true` but no `filename` field. The route passes `filename=None`, and `upload_recording` then invents a new name for every call before opening it in append mode. Reproduced by calling `MediaService.upload_recording` three times the way the route does, in a scratch data folder: three files, not one. Only the first chunk of a MediaRecorder stream carries the WebM header, so the later files cannot be played on their own. Separately, the reviewer page reads `vetting_video_recording.recording_url`, which no local code ever sets (grep finds only reads), so SessionDetail.tsx shows its 'no recording' warning; the other consumer returns `recordings[-1]`, the last fragment.

**Second reviewer.** Both halves hold in both projects. (1) Fragments: uploadRecording sends 'file' and optionally 'append' but never 'filename' (Alan client.ts:344-351, Alan_tech client.ts:360-367); the route passes filename=None (alan_sessions.py:1004-1009); upload_recording then generates a fresh '<epoch-ms>-<uuid>.webm' on every call before opening in append mode (media_service.py:157-166), so each 15 s chunk (integrity.ts recorder.start(15_000)) becomes its own file. The recorder starts whenever the room has a camera stream, with no setting to turn it off (integrity.ts:269-274). (2) Reviewer: get_recording returns only vetting_video_recording.recording_url (reviewer_service.py:741-765); a grep of the backend finds no writer of that column, and the real database has zero rows in that table, so SessionDetail.tsx:939-960 shows the 'Video not yet available' warning. The other consumer returns recordings[-1], the last fragment (alan_session_media.py:230-231). No doc mentions this; no recording folder exists yet under data/media, so it has never been exercised. Two qualifications: the data is not destroyed, because the fragments are consecutive pieces of one stream with time-ordered names, so concatenating them in name order should give a playable file (inferred browser/WebM behaviour, as is 'only the first fragment plays alone'); and the interview and scoring do not depend on the recording. Medium stands: the consent screen tells candidates the recording is reviewed, and the operator only discovers afterwards that there is nothing to watch.

**Fix (as corrected).** Do not use one fixed name such as 'session.webm' with the current first-chunk append=false: after a page reload a new recorder's first chunk would overwrite the earlier recording (upload_stream replaces the file), and a server-side fixed default would mix two streams in one file. Instead have ChunkedRecordingUploader pick one name per recorder at start() (for example rec-<timestamp>.webm), send it as 'filename' with every chunk, and always send append=true (the server's append mode creates the file). Each recorder run then yields one playable file, which is what the existing 'newest non-empty file' logic expects. In reviewer_service.get_recording fall back to MediaService.list_recordings (newest non-empty) when the platform row has no URL; in Alan_tech this already returns signed URLs. Workaround for recordings made before the fix: concatenate the fragments in filename order into one .webm.

### PERF-4: Scoring a full-length interview triggers the 'rare' context-window bump, reloading the model twice

- Verdict: confirmed, narrowed. Severity: low (reported as medium). Projects: both. Size: S.
- Where: Alan/backend/alan/services/alan/brain/brain_llm_client.py:292,296,311-321,828-836; Alan/backend/alan/config.py:103,119

**Scenario.** Default Ollama mode, real-length interview. The scorer call for candidate A is sent with a 32,768 window: the model reloads, runs, and reloads again at 16,384 on the next call, emptying the prompt cache each time. If candidate B is being interviewed at that moment, B's next turn pays a reload plus a full prompt re-read (the recorded reload turns took 30 to 42 s instead of about 10 s). With nobody live it only slows scoring.

**Evidence.** `fit_num_ctx` doubles the window when estimated prompt tokens (characters / 3.5) plus an output reserve of min(max_tokens, 6,000) exceed ALAN_LLM_NUM_CTX (16,384). Computed with the project's own functions: for m5_scorer (system prompt 12,842 characters, max_tokens 12,288 as recorded) the switch to 32,768 happens at a 23,500-character user message, about 36,300 characters in total. At that size the real need is about 7,800 prompt tokens (recorded ratio 4.64 characters per token: 20,624 characters = 4,440 tokens) plus an output of 734 to 1,038 tokens, roughly 9,000 of the 16,384 available. So the bump fires at about half the size where it is needed. The recorded session with only 8 answers of about 35 s each (4,467 characters of candidate speech) already produced a 25,698-character scorer request, 71% of the threshold; a 25-minute interview with 12 to 15 minutes of candidate speech is at or over it. The code comment and how_to_run section 6 both state that Ollama reloads the model when the window changes. Inferred: the cost of that reload on the target machine, and whether a 32,768 window still fits fully on the GPU for larger models.

**Second reviewer.** The arithmetic is right: with the project's own functions a 12,842-character system prompt and max_tokens 12,288 switch from 16,384 to 32,768 at about 36,300 total characters (brain_llm_client.py:292-321,828-836), and the three recorded m5_scorer calls ran 4.35 to 4.5 characters per token with 734 to 1,038 output tokens. But the finding is milder than claimed. (a) Already documented: how_to_run.md:567 lists this log line as 'Expected for long interviews. If it happens on every call, raise ALAN_LLM_NUM_CTX', and lines 296-297 explain the reload. (b) Reaching the threshold is an extrapolation: the recorded sessions had 8 to 14 answers and 3 to 5.5 minutes; fitting them gives roughly 10,800 characters of candidate speech (about 12 minutes of talking) before the bump, which no recorded session approaches, and nothing in code shows a default interview lasts 25 minutes. (c) Cost with nobody live is two model loads (recorded load_duration 2.4 to 3.9 s on the 7B model) inside a 4 to 5 minute background job. (d) The live-candidate cost is overstated: in Ollama mode background calls are held while a live call ran in the last 60 s, for up to 900 s (brain_llm_client.py:537-568), and when one does get through on a shared model it disturbs the live prompt cache whether or not the window changed, so the bump adds only the load time; the 30 to 42 s turns in toDo section 6 are of unknown cause. Reload cost and memory fit on larger models are inferred. (e) AMD gateway mode is unaffected (Ollama native path only). (f) The proposed fix is unsafe: m5_scorer is a default thinking call type (config.py:122-128) and thinking tokens count against the window (brain_llm_client.py:841-846), so a 2,048 reserve sized from a non-thinking 7B model could overflow with a thinking model, which is the silent truncation this guard exists to prevent.

**Fix (as corrected).** No urgent code change. If the warning shows on most scoring runs after the first real interviews, use the documented remedy: set ALAN_LLM_NUM_CTX equal to ALAN_LLM_NUM_CTX_MAX (32,768) when memory allows, so the window never changes. If a code change is wanted, keep the 6,000 reserve for call types that think and only raise CTX_CHARS_PER_TOKEN from 3.5 to 4.0 (still below the recorded 4.35 to 4.5); lower the reserve only for calls sent with think=false. Measure load_duration on the target machine first, as toDo section 6 already asks.

### PERF-5: Media folder grows by roughly 120 MB or more per interview with no clean-up and no free-space check

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/integrity.ts:90,114,264; Alan/backend/alan/services/alan/media_service.py; Alan/backend/alan/api/local.py:702-734 (health); Alan_tech: Alan_tech/backend/scripts/backup.py:71-78

**Scenario.** After about 100 interviews the data folder holds roughly 12 to 14 GB, after 300 about 40 GB, next to tens of GB of model files. Nothing tells the operator. When the disk fills, recording uploads fail silently first, then SQLite writes fail and a candidate's turn returns an error mid-interview.

**Evidence.** Verified in code: the recording is 600 kbit/s video plus audio, which is at least 112 MB for 25 minutes; a 1280x720 face snapshot is stored every minute (cap 120 per session) and 12 screen snapshots up to 1920 px wide; each answer's audio is stored a second time under utterances/. Nothing deletes media (the only unlink calls are temp files), `retention_expires_at` exists on the model but is not acted on, and no code reads free disk space (no disk_usage or statvfs anywhere), so the health page cannot warn. The database is not the issue (about 0.6 MB per interview). Snapshot sizes are estimates; the recording figure is arithmetic from the configured bitrate. Alan_tech only, and only if the operator sets up the suggested nightly cron: backup.py writes a full tar of the media tree each run and keeps 14 days of them on the same disk.

**Proposed fix.** Show free space for the data folder on the health page and warn below a threshold (for example 5 GB). Add a small script that deletes recording/ and snapshot folders of sessions older than N days. Fixing or disabling the recording (PERF-3) removes about 90% of the growth. In Alan_tech's backup script, make media backups incremental or exclude recording/ by default.

### PERF-6: The interview room re-renders on every animation frame while listening or thinking

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/frontend/src/pages/interview/Room.tsx:199,319 (`onLevel: setLevel`), 653-658, 669-681; Alan/frontend/src/lib/answerCapture.ts:215-230. Alan_tech Room.tsx:234,358.

**Scenario.** A candidate on a modest laptop, or on the server machine itself where Whisper and the browser share the CPU. For the full interview the tab is also encoding 600 kbit/s video and, in Alan_tech, running the face tracker at 3 frames a second. The constant re-render adds avoidable main-thread load; by turn 30 the list being re-rendered has about 60 rows.

**Evidence.** Verified in code: `AnswerCapture` samples the microphone level in a requestAnimationFrame loop and calls `onLevel` each frame; the room passes React's `setLevel` directly, so the whole InterviewRoom component (cards, buttons, and the conversation list, which grows by two rows per turn) re-renders 60 times a second, or 120 on a high-refresh display, for the whole listening phase and, through the continuation capture, the whole thinking phase. Inferred: the CPU cost, which was not measured in a browser.

**Proposed fix.** Throttle the level callback to about 10 updates a second, or move the level bar into its own small component (or write the value to a ref and a CSS variable) so the rest of the room does not re-render.

### PERF-7: Recorded model reloads followed idle gaps of 10 to 27 s, not 50 s; the pattern fits a keep-alive of a few seconds

- Verdict: not double-checked. Severity: low (reported as low). Projects: both. Size: S.
- Where: Alan/toDo.md:84-89; Alan/how_to_run.md section 6; Alan/backend/alan/services/alan/brain/brain_llm_client.py:852-854,1009-1023; data: Alan/data/alan.db (alan_llm_calls)

**Scenario.** First real interview on an Ollama machine. If the server still unloads after a few idle seconds (for example OLLAMA_KEEP_ALIVE set short in its environment, which a per-request value should override but has never been tried), every turn after a spoken answer takes 30 to 40 s instead of about 10 s, exactly as recorded.

**Evidence.** Refinement of the open toDo item, from the recorded rows (read-only). `created_at` is written when a call ends, so the 'about 50 s' in toDo is end-to-end. Subtracting each call's latency gives the real idle time before it. In sessions 7272 and 5384 every call that started 10 to 27 s after the previous one ended reloaded the model (load_duration 0.85 to 3.5 s, prompt_eval_cached_count 0, 30 to 42 s latency): 13 of 13, including an evidence_extractor call. Every call that started within about 1 s of the previous one did not (cached 3,600 or more, 11 to 15 s). Session de42 ran with no idle gaps and never reloaded. So the model was being unloaded somewhere between 1 and 10 s of idleness. Inferred: that this was a short keep-alive on that Ollama server or in the request at the time (a bare number is read as seconds), rather than something `ALAN_LLM_KEEP_ALIVE=-1` would not fix. The stored requests do not include the Ollama options, so the value sent then cannot be read back.

**Proposed fix.** On the first run, check `ollama ps` between answers: the UNTIL column should say 'Forever'. If it does not, the keep-alive is not reaching the server. Correct the toDo wording (idle gaps were 10 to 27 s). Optionally store the Ollama options in the call log so this can be read back next time.
