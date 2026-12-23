# Offline hardening plan

Written 28 Nov 2026. Applies to `Buddy/` and `Alan_tech/` unless a row says otherwise.
Nothing in this plan has been implemented yet.

## Where this comes from

An audit of both projects on 28 Nov 2026: ten read-only reviewers, one per area, and a second
reviewer per finding who re-read the code and tried to refute it. An independent reviewer then
attacked the first draft of this plan; twelve corrections from that review are folded in.

- 117 raw findings. None was refuted. 51 were confirmed as stated, 44 were confirmed but narrowed
  (rarer, milder, or a smaller fix), and 22 low-severity ones were not double-checked.
- Many are the same gap seen from different areas. The phases below schedule them as 45 changes;
  11 minor findings are left unscheduled and listed near the end.
- Every finding, with its evidence, the second reviewer's verdict and the corrected fix, is in
  `docs/offline-audit-findings.md`. The IDs below (NET-1, LLM-3 and so on) refer to it. **Read the
  "Fix (as corrected)" text there before implementing a row.** The rows here are summaries.
- Limits of the audit: it read code and ran small read-only checks. Nothing ran on the AMD machine,
  with a real model, or with a real voice. Browser behaviour (microphone rules, voices) is stated
  from how browsers are known to behave, not from a test.

"Offline" here means: no internet after first-time setup; a local model server; Whisper on this
machine; a voice installed on the computer; the candidate in Chrome or Edge.

## Decisions needed first

| # | Decision | Why it matters |
|---|---|---|
| D1 | Do candidates sit at the server machine, or at another computer on the same network? | Another computer needs a secure address (HTTPS, or an SSH port-forward to the server), and neither project provides one. That is phase 6; skip it if the answer is "at the server machine". |
| D2 | Must a voice interview require a camera and whole-screen sharing? | Today both are hard requirements at the device check (MEDIA-5, OPS-10). |
| D3 | Alan_tech: will the target machine have Docker for running candidate code? | Without it, code runs unjailed on Linux and fails on Windows (TECH-4). |
| D4 | In Ollama mode (one model server), is one candidate at a time acceptable? | If yes, row 4.2 gets simpler: the guide just says to start the next candidate after the previous report appears. |

## Phase 1: stop interviews from breaking

Bugs a candidate or reviewer can hit today. The backend parts are testable without a model.

| # | Change | Findings | Projects | Size |
|---|---|---|---|---|
| 1.1 | Keep the "hold" flag on the voice path, so silence after "give me a moment" no longer ends the interview. In Buddy, also number the candidate turn from the session's highest turn, which removes the database error on the next answer. Both parts are needed. | LLM-9, STT-1, UX-03 | Both (numbering: Buddy) | S |
| 1.2 | Resuming an in-progress interview must not reset it to "ready". Port the branch Alan_tech already has. | LIFE-2, UX-02 | Buddy | S |
| 1.3 | Reloading or closing the tab must not abandon the session: remove the leave-on-page-hide call and keep the Leave button as the only terminal exit. This makes the stale-session sweeper the only clean-up, so the sweeper must measure from the last activity, not from session creation. Ship together with 1.5, because a reload during evaluation can otherwise answer one question twice. Warn on the Back button. In Alan_tech, section clocks must not run through a reload. | LIFE-1, WEB-04, UX-09, LIFE-11, TECH-14 | Both | M |
| 1.4 | When the model is unavailable, keep the answer and show Retry in the room instead of ending on a screen with no way back. | LLM-3 | Both | S |
| 1.5 | Send the question's id with every answer. If that question is already answered, return the stored next question instead of advancing again. Needs a per-session lock, and must leave the "kept talking" continuation path alone. | LIFE-10, WEB-09, UX-07 | Both | M |
| 1.6 | When the model call fails, write the answer's audio and transcript to disk and the audit log before reporting the error, and restore the first half of a continued answer. Do not store the candidate turn before the model call. | MEDIA-9, LLM-6, STT-6 | Both | M |
| 1.7 | Speech detection: let the noise floor fall after calibration and carry it between answers, so a candidate who starts speaking early is still heard. | STT-8, UX-13, TECH-6 | Both | S |
| 1.8 | Microphone lost mid-interview: detect it, pause, and let the candidate reconnect without reloading. | STT-5, UX-11 | Both | M |
| 1.9 | Score interviews the browser never "completed". When the last thing Buddy said is the sign-off, then leaving, the sweeper and resuming all complete the session instead of abandoning it. Rescore also accepts abandoned sessions, and stale in-progress ones, that have answers. Do not complete at the moment the sign-off is issued: a candidate still finishing their last answer would be cut off. | LIFE-3, LIFE-9 | Both | M |
| 1.10 | Identity scoring: treat a face check with no result as "no data", not "face not visible". Today a consenting candidate's background interview can be marked FAKE. In Alan_tech, also keep the untested face-tracking flags out of the score until real sessions have been compared. Fix the prompt seeding so image checks cannot be switched on without the face-matching files. | MEDIA-1, MEDIA-8, MEDIA-7 | Both | M |
| 1.11 | Planning failures. A "Try again" button, which only works if "queued" is recorded before the request returns, and only after the job was actually queued. A real retry of claim extraction, with the current degraded plan kept as the last resort so a repeatable failure does not become a permanent one. No second plan job on re-entry. | LIFE-4, LLM-5, LIFE-5, LIFE-7 | Both | M |
| 1.12 | Admin pages stop returning 401 after 24 hours when login is switched off. | WEB-03 | Both | S |
| 1.13 | Sound while Buddy is thinking should not throw away the finished reply; require real speech, not 150 ms of noise. | STT-7, UX-10 | Both | S |
| 1.14 | Error screens in plain words, each with a way forward. Today some show raw database or exception text and have no button. | UX-14, LLM-11 | Both | S |
| 1.15 | "Play audio" on an answer must play it. Today it is given a file name, not an address. Needed to judge transcripts in phase 8. | MEDIA-4 | Both | S |

## Phase 2: nothing needs, waits on, or sends to the internet

Rows 2.3, 2.4 and 2.5 must ship together: each is unsafe without the others.

| # | Change | Findings | Projects | Size |
|---|---|---|---|---|
| 2.1 | `run.sh` installs packages only when one is missing or when asked, so the normal start works offline. | NET-2, OPS-1 | Both | S |
| 2.2 | Pin dependency versions in a constraints file made from the working install, and log why Whisper could not be imported instead of silently switching to the browser. | OPS-7 | Both | S |
| 2.3 | The browser's own speech recognition is not started when Whisper is loaded on the server, so no audio goes to the browser vendor. "Loaded" means the model is in memory, not just installed. Keep the browser recogniser for the one case that has nothing else: a browser that cannot record audio. | NET-3, WEB-02, STT-4, UX-05, OPS-5, MEDIA-10 | Both | M |
| 2.4 | Show the candidate the server's transcript of their answer. Today the transcript panel stays empty offline. | WEB-08, STT-9, UX-08 | Both | S |
| 2.5 | Whisper missing or failed to load: say so truthfully on Health and in the speech test ("not your microphone, tell the organiser"), and do not let the speech test be skipped in that case. | NET-1, STT-2, OPS-3 | Both | M |
| 2.6 | Make downloading the speech model an explicit setup step (`scripts.check_speech`), and force Hugging Face offline after it, so a start never waits on the network. | NET-1 | Both | S |
| 2.7 | Local model calls always ignore system proxy settings and default to `127.0.0.1`. A model whose name looks hosted (`gpt-…`, `claude-…`) stays local when no key for that provider is set. No new setting. | LLM-7, NET-6, NET-7, LLM-12, OPS-14 | Both | S |
| 2.8 | Buddy's voice: a start watchdog, a speaker test the candidate confirms, a clear failure message for a network-only voice when offline, and a "continue without voice, read the questions" way out. | WEB-05, UX-04 | Both | M |
| 2.9 | Before creating a session, check that this address can use the microphone, and say what to do if not. | WEB-01, STT-3, UX-01 | Both | S |
| 2.10 | Remove the admin links from candidate-facing screens, and state in the guide that with default settings the candidate's browser can open the admin pages. Real protection needs login on (row 6.3). | WEB-10 | Both | S |
| 2.11 | Correct the docs: the AMD guide's "set recognition to the browser" line, the Windows start path, the camera and screen-share prerequisites, the minimum context size for non-Ollama servers. | NET-4, OPS-9, OPS-8, OPS-10, LLM-8 | Both | S |

## Phase 3: the operator knows before the candidate does

| # | Change | Findings | Projects | Size |
|---|---|---|---|---|
| 3.1 | One preflight command, and the same result as a "Ready for interviews" verdict on the Health page. It checks: model server reachable, each configured model listed, Whisper loaded and transcribing a bundled clip (on any operating system), prompts present, data folder writable, free disk space, and that the built UI is current with its source. The one real model request is run on demand, never on page load and never while an interview is in progress, because it can collide with a live answer. | OPS-2, LLM-1, STT-10, OPS-12, MEDIA-6, OPS-13 | Both | M |
| 3.2 | At start-up, a background check that the model server answers and the models are listed, logged plainly. It never blocks the start, since the model server may come up later. | LLM-1 | Both | S |
| 3.3 | An operator page that tests this browser: microphone, speaker, an installed voice, and whether the address allows the microphone. | WEB-07 | Both | M |
| 3.4 | Failed plans and failed scoring listed where the operator will see them, with a retry. | LIFE-4, LIFE-9 | Both | S |
| 3.5 | Alan_tech: the code runner proves it started before running candidate code, so a broken runner is reported as a runner fault and not as the candidate's failure. Include it in the preflight. | TECH-2, OPS-6, NET-5 | Alan_tech | M |

## Phase 4: no avoidable silence

| # | Change | Findings | Projects | Size |
|---|---|---|---|---|
| 4.1 | While Buddy thinks: a spoken "one moment" and an on-screen note after about 10 seconds, and a second note at about 60. The microphone listener must be paused while that line plays, or Buddy's own voice restarts the evaluation. Stop retrying a live call that timed out, which is what cuts the worst case from about 6.6 minutes to between 1 and 3.5. Keep the 60-second budget per call until real timings exist. Record the filler time, since it changes what the silence table measures. | LLM-2, UX-06 | Both | M |
| 4.2 | Ollama mode only (AMD mode has separate lanes and no gate). Background model calls must not start in the middle of an interview. Mark the interview as active from requests the room already sends every 15 to 60 seconds, and widen the quiet window from 60 to about 150 seconds. Do not hold on "a session is in progress": a closed tab would then block all scoring. Reserve one job worker for planning so a plan never waits behind scoring. Decide the 15-minute cap explicitly (see D4). In Alan_tech, switch the background code observer off by default. | LLM-4, PERF-1, LIFE-8, PERF-2, LLM-10, TECH-10 | Both | M |
| 4.3 | Start the plan wait alongside consent and the device check, as the guide already claims. | LIFE-6 | Both | S |
| 4.4 | On the first real run, confirm the model stays loaded between answers (`ollama ps` should show it loaded "Forever"). The recorded reloads followed idle gaps of only 10 to 27 seconds. | PERF-7 | Both | check |
| 4.5 | The open speed items in `toDo.md` sections 2 and 6 (shorter end-of-answer wait, trimmed evaluator output, vocabulary hint). Tune only after measuring. | | Both | later |

## Phase 5: the technical track (Alan_tech)

| # | Change | Findings | Size |
|---|---|---|---|
| 5.1 | When Buddy asks "how would you test this?", it must respond to the spoken answer instead of staying silent. | TECH-3 | S |
| 5.2 | Refuse to run candidate code without isolation unless explicitly allowed; make Docker the documented runner on Linux and Windows. | TECH-4, TECH-8 | S |
| 5.3 | Stop the container when a run times out. | TECH-1, OPS-11 | S |
| 5.4 | Save the code at the section limit, give a clear "I'm finished" control while coding, and retry the state request that otherwise leaves a coding interview with no editor. | TECH-7, TECH-5, TECH-9 | S |

## Phase 6: candidates on another computer (only if D1 says so)

| # | Change | Findings | Projects | Size |
|---|---|---|---|---|
| 6.1 | A secure address: an HTTPS option in `run.sh` with a certificate created locally, or a documented SSH port-forward. A network bind option for Buddy with the guard Alan_tech already has. | WEB-01, OPS-4, MEDIA-2 | Both | M |
| 6.2 | With login switched on, a candidate must be able to start an interview. Today none can. | WEB-06 | Alan_tech | M |
| 6.3 | Keep the admin console away from candidates: the candidate's browser holds no admin token. Buddy needs Alan_tech's login code for this. | WEB-10 | Both | M |
| 6.4 | Stop comparing the candidate computer's clock with the server's. | WEB-12 | Both | S |

## Phase 7: the reviewer's side

| # | Change | Findings | Size |
|---|---|---|---|
| 7.1 | Link the session recording to the review page. It is stored as about 100 fragments and shown nowhere. | MEDIA-3, UX-12, PERF-3 | S |
| 7.2 | The report states which checks did not run (face, background, screen, voice) instead of leaving them out. | MEDIA-11 | S |
| 7.3 | Disk use: report it, warn when low, and document clean-up. About 120 MB per interview. | MEDIA-6, PERF-5 | S |

## Phase 8: prove it

This is the only step that can show the result is good for a candidate. Do it on the target machine
after phases 1 to 4, **once for Buddy and once for Alan_tech** (rows 1.1 and 1.2 differ between them).

1. Prepare the machine online once: install, build the UI, pull the model, run the speech-model
   download step (2.6). Run the preflight; it must pass.
2. Still online, start an interview and confirm in the browser's network panel that no request
   leaves the machine while answering (2.3 cannot be seen once the network is unplugged).
3. Disconnect the network. Restart through `./run.sh` (this is what tests 2.1). Run the preflight
   again; it must still pass.
4. Make the preflight fail on purpose, one at a time: stop the model server; move the speech model
   out of its cache. Each must be reported clearly, and the speech test must refuse to be skipped.
5. Run one full interview by voice, start to finish, in Chrome or Edge.
6. During it, try each of these once: reload the page; close the tab and reopen the link; say "give
   me a moment" and stay quiet; start answering before Buddy finishes; unplug and replug the
   microphone; stop the model server for a minute, start it again and press Retry.
7. Close the tab while Buddy is giving the sign-off. The session must still be scored.
8. Read "Silence before Buddy replies" on the session page. Target: median under 3 s on the GPU
   machine. The spoken "one moment" counts as silence here unless 4.1 records it.
9. Check the report: every answer has a transcript, audio that plays, and a score, and no question
   was answered twice.
10. Ollama mode only: run a second interview while the first is being scored, and compare the
    silence numbers.

## Order and size

- Phases 1 to 4 are what "airtight offline" needs for a candidate at the server machine: 34 changes,
  19 small and 15 medium, plus one check on the first real run (4.4) and later tuning (4.5).
- Phase 5 applies only to Alan_tech's technical interviews.
- Phase 6 only if candidates use another computer.
- Phase 7 is for reviewers and can follow.
- Testing. Every backend change gets a test that fails before it and passes after, and both full
  suites must pass after each phase. The UIs have no test runner (only type-check and build), and
  about half of these rows are UI changes: those are checked by type-check, build and a run in a
  browser, and finally by phase 8. Adding a UI test runner would need a package install; decide
  that before phase 1.
- Every UI change needs `frontend/dist` rebuilt in both projects, since the built files are what
  the server sends.

## Low-severity findings not scheduled above

Real but minor; pick up when the file is already being changed.

- Double-checked: PERF-4 (scoring a long interview reloads the model twice for a larger window),
  WEB-11 (JavaScript file type taken from the operating system, which could blank the page on a
  misconfigured Windows machine).
- Not double-checked: MEDIA-12, MEDIA-13, PERF-6, STT-11, TECH-11, TECH-12, TECH-13, UX-15, UX-16.

## What already held up

173 specific checks came back sound. The ones that matter most for offline use:

- With default settings the backend contacts only the local model server, plus huggingface.co once
  if the Whisper model is not yet cached (row 2.6 removes that).
- A failed local model call never falls back to a hosted model.
- No installed package phones home at import or first use.
- The built UI loads no script, font or file from the internet.
- With the model cached, Whisper loads with the network forced off.
- Default-off features (voice-clone check, hosted voices, image checks) fail before any network call
  when they have no key or model.
