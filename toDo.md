# To do

Things deliberately left for later. Each item says what to do, why it was deferred, and where the
code is. Written 27 Nov 2026. The same list applies to `Buddy/` and `Alan_tech/`.

**Offline hardening has its own plan: `offline_plan.md` (28 Nov 2026).** It comes from an audit that
schedules 45 changes; several items below are covered there in more detail.

## 1. Measure first (needs the stronger machine and a real microphone)

Nothing below in sections 2 and 3 should be tuned before these numbers exist.

- [ ] Run the test suite on the target machine (`how_to_run.md` section 4).
- [ ] Run `cd backend && ../.venv/bin/python -m scripts.check_speech` and note the recognition speed.
- [ ] Run one real interview by voice in Chrome or Edge, start to finish.
- [ ] Confirm the device check's **Speech test** works with a real microphone. It has only been
      type-checked and built, never spoken into.
- [ ] Read the result: session page → Debug → Latency & Metrics → **Silence before Buddy replies**
      (`how_to_run.md` section 9.1). Note the median total and which part is largest.
- [ ] AMD dual-GPU acceptance test (`how_to_run.md` section 5.6). Nothing has run on that hardware.

## 2. Audio fine-tuning

- [ ] **Shorten the wait after an answer.** Buddy waits about 2.4 s of silence before treating an
      answer as finished, on all three profiles (`max(1200, endTimeoutMs × eagerEndThreshold)`).
      Try about 1.5 s, as a setting. Risk: cutting off a candidate who pauses to think; the
      "keep listening while Buddy thinks" feature covers part of that. Decide from the measured
      "Waiting for the answer to end" column.
      Code: `frontend/src/lib/answerCapture.ts` (`eagerEndMs`),
      `backend/buddy/services/buddy/constants.py` (`BUDDY_CARTESIA_TURN_PROFILES`), `BUDDY_TURN_PROFILE`.
- [ ] **Give the three pace profiles different waits.** Today patient, balanced and responsive all
      land between 2.2 and 2.4 s, so the setting changes almost nothing.
- [ ] **Wait longer after a trailing "so", "because", "um".** The candidate is clearly not done.
- [ ] **Try the `small.en` Whisper model.** `base.en` heard "idempotency key" as "item potency key".
      `small.en` is a 480 MB download; ask before downloading. Set `BUDDY_WHISPER_MODEL=small.en`,
      then re-run `scripts.check_speech` to see the speed cost.
- [ ] **Replace loudness-based voice detection with a real voice detector.** Typing, a TV or a
      second voice currently counts as speech and can hold a turn open; a second voice is also
      transcribed as the candidate. Larger piece of work.
      Code: `frontend/src/lib/answerCapture.ts` (`onRms`).
- [ ] **Fill the silence while Buddy thinks.** A short spoken "Okay." or "One moment." when the reply
      is slow. `Alan_tech` already does this for technical interviews only (`FILLERS` in
      `frontend/src/pages/interview/Room.tsx`); extend it to every track and to `Buddy`.
      Note: the timing table would then overstate the silence, so record the filler time too.
- [ ] **Set the timing thresholds from real data.** "Good" is under 3 s and "too slow" is over 6 s;
      both are my estimates. Code: `backend/buddy/services/buddy/local_turn_timing_service.py`.

## 3. Making the conversation feel more human

Roughly in order of value for effort. Items marked done were built on 29 Nov 2026 in improved
fidelity mode (`backend/buddy/services/buddy/brain/conversation_guard.py`,
`backend/tests/test_interview_quality.py`); none has run against a real model or a real voice yet.

- [x] Acknowledge only an answer that cleared the bar; no stock "That helps." after a weak one.
- [x] Remember the interview: a recycled answer is named once and the question re-asked, then the
      interview moves on; a question already asked, or a duration already given, is not asked again.
- [x] Answer the candidate's questions honestly (and keep them last in the domain script), on the
      general and domain tracks.
- [ ] Smoother transitions between stages. (Done: an intro that says what the interview will cover.)
- [ ] Clean up text before it is spoken (abbreviations, symbols, version numbers).
- [ ] Let the evaluator write the follow-up question itself. Biggest gain, biggest risk; do last.

## 4. Known gaps, reported but not fixed

- [ ] Ollama mode: a live interview can hold another candidate's question planning for up to 15 minutes.
- [ ] A plan that is already ready flips back to "queued" when the candidate re-enters.
- [ ] If the evaluator's output cannot be parsed, the interview runs to the end without follow-ups.
- [x] Résumé upload has no size limit. Done 27 Nov 2026: 10 MB, same for job description files.
- [ ] Scanned PDFs (pictures of pages) cannot be read; that needs text recognition (OCR), a new download.
- [ ] Old Word `.doc` files are refused. Reading them needs an extra tool (LibreOffice or `antiword`).
- [ ] `.docx` reading takes the body only: headers, footers and footnotes are skipped. A name or
      contact line that sits in a Word header is therefore missing from the text.
- [ ] Default (non-AMD) mode shares one circuit breaker between live and background calls.
- [ ] No direct tests for: pause handling through the room, the outage retry in the room, and
      `Buddy`'s start-up recovery of stranded sessions.

## 5. Not possible to check on the development Mac

- A live interview (no model server installed there).
- The image checks (face, background, screen) with a real vision model.
- Anything on the AMD machine.

## 6. Speed options from the recorded sessions (second pass, 27 Nov 2026)

Numbers come from the three sessions recorded on the Mac on 29 Oct (`alan_llm_calls`, 7B model).
A warm turn was about 10.6 s of model time: 3.4 s reading about 430 new prompt tokens and 7.2 s
writing about 125 tokens. Code outside the model call was about 10 ms per turn, so there is
nothing to gain there. Re-measure on the target machine before doing any of these.

- [ ] **Check first: why the model was reloaded mid-interview.** In two of the three sessions
      most turns reloaded the model (2-3 s load, prompt cache empty, 30-42 s per turn) after gaps
      of only about 50 s, which is shorter than Ollama's default 5-minute unload. So an expired
      keep-alive may not have been the cause. `BUDDY_LLM_KEEP_ALIVE=-1` was added since but has
      never run. On the first real interview read `load_duration` and
      `prompt_eval_cached_count` in `alan_llm_calls.response`.
- [x] **Pre-warm the follow-up prompt.** Done 28 Nov 2026: when a plan becomes ready the
      `dynamic_followup` prompt is primed first and the evaluator's last
      (`backend/buddy/services/buddy/brain/evaluator_warm_up.py`). The one recorded follow-up
      had re-read 1,495 of its 1,500 prompt tokens: 9.7 s of a 10.5 s call.
- [ ] **Measure the follow-up warm-up, then decide about interview start.** Not run against a
      model. At interview start only the evaluator is warmed, on purpose: on a server that keeps
      one prompt per model, priming the follow-up prompt there would cost the first answer a
      full prompt re-read. If `prompt_eval_cached_count` stays high on the evaluator call right
      after a follow-up turn, the server keeps both and the follow-up prompt can be primed at
      interview start too. If it drops to near zero, every follow-up turn is evicting the
      evaluator's prompt and the next turn pays for it; that would be worth fixing first.
- [ ] **Start work during the end-of-answer wait.** Submit after about 1 s of silence but hold
      Buddy's reply until the full wait has passed; if the candidate resumes, the existing
      continuation rollback discards it. Silence becomes the larger of (wait) and
      (recognition + model) instead of their sum. Only worth it when the model is fast: every
      mid-answer pause costs a thrown-away evaluation.
      Code: `frontend/src/lib/answerCapture.ts` (`eagerEndMs`), `frontend/src/pages/interview/Room.tsx`.
- [ ] **Trim what the evaluator writes.** Of about 125 output tokens per turn, about 6 are the
      spoken acknowledgement, 29 are two explanation sentences (`ackReasoning` is only logged;
      `reasoning` feeds off-topic detection), 12 are line breaks and indentation, and 43 are key
      names. This changes a prompt contract (`m4_evaluator_fast.md`, `m4_domain.md`), so it
      needs testing with a real model.
- [x] **Give Whisper the job's vocabulary.** Built 28 Nov 2026 as `BUDDY_WHISPER_VOCABULARY`,
      **off by default**: the names in the session's interview plan are passed to Whisper as
      `hotwords` (`backend/buddy/services/buddy/speech_vocabulary.py`). On synthetic clips plain
      `base.en` heard "Kubernetes" as "Cuban eats" and the hint fixed it at the same speed; it
      did not add a listed name to sound-alike sentences, one-word answers, noise or silence.
- [ ] **Try the vocabulary hint with real voices, then switch it on.** After a real interview:
      `cd backend && ../.venv/bin/python -m scripts.check_speech --session <id> ../data/media/<id>/utterances/*`
      prints each answer with and without the hint. Switch on if names improve and nothing is
      invented. The name list is a text heuristic over the plan and lets some ordinary
      capitalised words through (seen: "National", "Computer", "Payments"); the technical
      track's plan gives little beyond its languages. Still an alternative to `small.en`.
- [ ] **Plan before the candidate arrives.** Planning starts when the candidate enters (70-100 s
      recorded; the domain plan is estimated at 3.5-4.5 minutes). Needs a decision: plan at
      assignment, or reuse a plan for an identical résumé and job. Session 2's plan prompt was
      identical to session 1's and was regenerated in 69 s.
- [ ] `Buddy` only: the UI ships as one 1.86 MB file; `Alan_tech` already splits it. Neither is
      sent compressed. This only matters over a network.

Checked and not worth doing:

- Whisper thread count. The default (4) was fastest on the Mac: 600 ms for 24 s of audio,
  against 825 ms at 2 threads and 694 ms at 8.
- Post-interview scoring speed (4-5 minutes per session). Nobody is waiting on it.
