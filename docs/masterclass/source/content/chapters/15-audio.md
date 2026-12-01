---
id: audio
num: 15
part: "Real-time speech"
part_blurb: "Capturing a candidate's voice, deciding when an answer ends, transcribing it, and answering in a cloned voice without long silences."
title: "Audio capture, voice activity, end-of-turn detection and speech recognition"
labels: "{impl} Browser RMS voice-activity detection with calibrated noise floor, adaptive end-of-turn rule, resume hold, instant acknowledgement, server-side faster-whisper with vocabulary hints, STT outage reporting. {theory} Sampling, PCM, spectrograms, Whisper. {alt} Neural VAD, streaming ASR."
summary: "The browser records WebM/Opus and measures RMS level against a noise floor calibrated in the first ~0.4 s; voice must persist 150 ms. An answer ends after 0.9 s of quiet when the transcript ends a sentence, 2.2 s when it trails off, 1.7 s with server transcription, unless a short burst in the last 300 ms holds it. A neutral acknowledgement plays 150 ms later. Whisper (base.en, int8, beam 1, VAD filter, hotwords from the plan) transcribes on the server."
---

## A. Learning objectives

::: objectives
- Compute audio data rates from sample rate, bit depth and channels; explain PCM, WAV and Opus.
- Explain spectrograms and why recognisers use them.
- Describe energy-based voice activity detection with a calibrated noise floor and an onset requirement.
- State Alan's end-of-turn rule exactly and explain the trade-off it makes, with measured numbers.
- Explain Whisper's architecture and each decoding option Alan sets, and how vocabulary hints help.
:::

## B. Prerequisite knowledge

Sine waves and frequency; [[ch:llm-theory]] for encoder–decoder transformers; [[ch:state]] for answer continuation, which is the safety net for end-of-turn mistakes.

## C. First-principles explanation

**Sampling and PCM.** A microphone produces a continuous pressure signal. An analogue-to-digital converter samples it f<sub>s</sub> times per second and quantises each sample to b bits: *pulse-code modulation* (PCM). The Nyquist theorem says f<sub>s</sub> must exceed twice the highest frequency to represent it; speech intelligibility lives below ~4–8 kHz, so 16 kHz is enough for recognition (Whisper's rate) and 24 kHz for natural synthesis (Chatterbox's output rate in Alan's voice server). WAV is a container: a RIFF header (format, channels, sample rate, bits) then raw PCM. Browsers record compressed Opus in a WebM container to save bandwidth.

**Spectrograms.** Speech sounds are patterns of energy across frequencies over time. A short-time Fourier transform (25 ms windows, 10 ms hop) turns the waveform into a time–frequency image; vowels show harmonic stripes at multiples of the voice's fundamental frequency, fricatives broadband noise ([[fig:chart_spectrogram]]). A Mel scale spaces bands like human hearing.

**Voice activity detection (VAD).** The browser must decide, continuously, "is the candidate speaking?". Alan uses energy: the root-mean-square (RMS) amplitude of each analyser frame (`fftSize` 1,024 samples). Rooms differ, so the first 24 frames (~0.4 s at animation-frame rate) calibrate a *noise floor* as their median (at least 0.004). Voice means RMS above max(0.015, floor·(1 + 3·startThreshold)) — about 3.4× the floor at the default 0.8 — for at least 150 ms (the onset requirement rejects clicks). Neural VADs {alt} are more robust to noise but need a model in the browser.

**End of turn is a prediction problem.** Silence is ambiguous: a candidate may have finished, or may be thinking. Ending early interrupts; ending late wastes time on every turn. The original rule used one wait for all cases (1.5 s with a settled transcript, 1.7 s microphone-only, else ~2.2 s). The adaptive rule uses the *words*: a transcript that ends like a finished sentence gets 0.9 s; one that trails off on a connector or filler ("and", "because", "um", "the") gets 2.2 s. Without a browser transcript (server transcription, the local-only default), words are not available live, so the measured trade-off kept 1.7 s: a 1.2 s wait cut 221 of 412 thinking pauses in the benchmark, 1.7 s cut 41 {S}.

**Resume hold.** Live testing found soft restarts ("then compare…") reach the threshold in short bursts and take ≥ 400 ms to pass the 150 ms onset, so the turn ended while the candidate talked. Fix: any sound above the threshold in the last 300 ms *after* the last confirmed voice holds the end. Measured: 12 of 41 tries cut before, 0 of 10 after {M}.

**Instant acknowledgement.** Humans acknowledge within a few hundred milliseconds. After a clearly finished answer, the browser plays a neutral "Mm-hm."/"Okay." 150 ms after the end, sends `clientAcknowledged`, and the server drops its own spoken acknowledgement for that turn. It never plays after a trailing answer, a timeout, a continuation or on the technical track — places where an acknowledgement could be wrong or interrupt.

**Server-side recognition.** Alan transcribes with faster-whisper in its own process, so audio never leaves the machine. Chrome's built-in recogniser sends audio to an online service, so it is off by default when server Whisper is available (`ALAN_BROWSER_SPEECH_RECOGNITION=auto`, Round 1). Whisper is an encoder–decoder transformer over log-Mel spectrograms ([[fig:whisper_arch]]). Alan's options: `language="en"`, `beam_size=1` (greedy: fastest), `vad_filter=True` (skip non-speech), `condition_on_previous_text=False` (each 30-second window decoded alone so one misheard phrase cannot snowball), and `hotwords` = tool names from the plan (applied to every window, unlike `initial_prompt`).

## D. Visual explanation

::: fig chart_vad

::: fig chart_spectrogram

::: fig eot_tree

::: fig ack_timeline

::: fig whisper_arch

::: fig chart_eot

## E. Mathematical foundations

::: eq pcmrate
bit rate = f<sub>s</sub> · b · channels;   RMS = √( (1/N) Σ x<sub>i</sub>² )
:::

::: example Worked example: data rates and VAD threshold
Whisper input: 16,000 Hz × 16 bit × 1 channel = 256 kbit/s = 32 kB/s of PCM; a 60-second answer = 1.92 MB as PCM. As Opus speech (~24–32 kbit/s typical, an assumption {E}) the same answer is ~180–240 kB — about 8–10× smaller, which is why the browser uploads Opus and the server decodes it. The DTO cap of 16 M base64 characters (12 MB) therefore allows roughly 50–65 minutes of Opus {E}.
VAD threshold with a measured floor of 0.006 and startThreshold 0.8: max(0.015, 0.006 × 3.4) = max(0.015, 0.0204) = 0.0204. A very quiet room at the minimum floor of 0.004 gives 0.004 × 3.4 = 0.0136, so the 0.015 minimum applies instead.
:::

**End-of-turn trade-off.** Let W be the wait. Each answer pays W in latency; each thinking pause longer than W is cut (and must be recovered by continuation). Measured on 412 thinking pauses: W = 1.2 s cuts 221, W = 1.7 s cuts 41 {S}; for finished sentences W = 0.9/1.1/1.3 s cuts 14 %/8 %/3 % of thinking pauses (`sweep_complete.mjs`) {S}.

## F. Algorithms and data structures

The capture loop (per animation frame, plus a timer fallback when the tab is hidden):

```text
rms = sqrt(mean(x²)) over 1,024 samples
if calibrating (first 24 frames): collect; floor = max(0.004, median)
elif rms > threshold(floor): lastAbove = now; if above for > 150 ms: lastVoice = now, voicedMs += dt, start speech
else: aboveSince = 0
every tick: quiet = now − lastVoice
    decision = adaptiveQuietNeeded(state)               # 0.9 / 2.2 / 1.7 / original
    onsetPending = lastAbove > lastVoice and now − lastAbove < 300 ms
    end if (settled and quiet ≥ decision.wait and not onsetPending) or quiet ≥ endTimeoutMs
```

`trailsOff(transcript)`: lower-case, strip final punctuation, allow final phrases ("as well", "that's it", "and so on"), then test whether the last word is in a fixed set of ~50 connectors, articles, modals, pronoun contractions and fillers — O(1) set lookup. Words that *often* end real answers ("it", "that", "on") are deliberately excluded.

The hidden-tab detail matters: animation frames stop in a background tab, so without the timer-based sampling a candidate's voice would look like silence and the turn would end mid-sentence.

## G. Actual repository implementation

::: excerpt frontend/src/lib/endOfTurn.ts | 87-106 | adaptiveQuietNeeded

| Concern | Symbol |
|---|---|
| Capture + VAD | [[src:frontend/src/lib/answerCapture.ts#AnswerCapture]] `onRms`, `evaluateEnd`, `RESUME_HOLD_MS` |
| End-of-turn rule | [[src:frontend/src/lib/endOfTurn.ts#adaptiveQuietNeeded]], `trailsOff`, `DEFAULT_ADAPTIVE_END` |
| Turn-detection thresholds | [[src:backend/alan/services/alan/turn_detection.py]] (validated flag/env values; failure mode "your flag did nothing") |
| Token + config to browser | [[src:backend/alan/services/alan/realtime_token_service.py]] |
| Server STT | [[src:backend/alan/services/alan/speech_to_text_service.py#SpeechToTextService]] `transcribe`, `decode_audio` |
| Vocabulary hint | [[src:backend/alan/services/alan/speech_vocabulary.py]] |
| Outage reporting | [[src:backend/alan/services/alan/stt_outage.py]] (closed sets of stages and reasons) |
| Per-reply timing | [[src:backend/alan/services/alan/local_turn_timing_service.py]], [[src:frontend/src/admin/AlanReviewer/AudioTimingCard.tsx]] |
| Benchmarks | [[src:evaluation/latency/live_endpointing.py]], `evaluation/latency/bench-result.json` |
| Check script | [[src:backend/scripts/check_speech.py]] (measures local recognition without GPU or browser) |

Settings: `ALAN_ADAPTIVE_ENDPOINTING`, `ALAN_END_COMPLETE_MS`, `ALAN_END_TRAILING_MS`, `ALAN_END_MIC_ONLY_MS`, `ALAN_INSTANT_ACK`, `ALAN_WHISPER_MODEL` (default `base.en`), `ALAN_WHISPER_COMPUTE_TYPE` (`int8`), `ALAN_WHISPER_VOCABULARY` (on in improved mode).

## H. End-to-end worked example

A candidate answers with the browser recogniser *on* (not the local default):

1. 0–2.0 s speech; the recogniser's final result arrives at 2.4 s: "…then I'd compare it with the replica." Ends like a sentence → `complete`, wait 0.9 s.
2. At 3.3 s, quiet ≥ 0.9 s and no onset pending → end fires. 150 ms later "Mm-hm." plays (first sound at ≈ 1.45 s after speech ended in this composition; the benchmark's p50 was 1.6 s {S}).
3. Audio (Opus) uploads; Whisper transcribes with hotwords "PostgreSQL, Kafka"; the brain runs; the server skips its own acknowledgement (`ackDroppedClientAcknowledged`).
4. Variant: the transcript ends "…and then I'd" → `trailing`, wait 2.2 s; no instant acknowledgement.
5. Variant: the candidate resumes softly at 3.2 s: a burst above threshold within 300 ms → the end is held.

## I. Architecture and design rationale

::: tcap stt_alts | Speech recognition placements
| Option | Privacy | Latency | Words available live? | Alan |
|---|---|---|---|---|
| Browser online recogniser {alt} | audio sent to a cloud service | streaming | yes | off by default (auto) |
| Server Whisper per answer {impl} | stays local | after the answer | no (only after) | default |
| Streaming local ASR {alt} | local | streaming | yes | not implemented |

{INF} The local-only goal makes server Whisper the default; that removes live words, which is why the micOnly branch keeps the measured-safe 1.7 s.

## J. Failure scenarios and edge cases

- **Noisy room**: a high floor raises the threshold; quiet speakers may not register — the device check shows the level meter first.
- **Hidden tab**: timer-based sampling prevents false silence.
- **Recogniser outage** (when used): the browser reports an `stt_outage` proctoring event with a closed-set stage and reason; metrics count it.
- **Whisper missing**: `is_whisper_installed` false → no server transcript; the client transcript (if any) is used.
- **Old faster-whisper without `hotwords`**: transcribes without the hint (TypeError caught).
- **Mid-sentence cut**: answer continuation merges the rest ([[ch:state]]).

## K. Performance analysis

Simulated (1,215 answers, measured server times): browser transcript — wait 1,900 → 1,300 ms, first sound 3,441 → 1,600 ms, question 3,441 → 2,841 ms, thinking pauses cut 0 → 57 of 412; server transcription — wait 1,700 ms unchanged, first sound 3,241 → 2,000 ms {S}. Live room test (Chromium, Windows speech as microphone): acknowledgement {{fact:eot_live_ack}} {M}. Round 3: the vocabulary hint on 15 recorded answers fixed "PowerBuy" → "Power BI" and "scikit learn" → "scikit-learn" and never added a word {M}.

## L. Testing and verification

`test_cartesia_turn_profile.py` (threshold validation), `test_speech_vocabulary.py`, `test_stt_outage.py`, `test_stt_metrics.py`, `test_stt_token_mint.py`, `test_stt_token_retry.py`, `test_local_audio.py`, `test_live_room_fixes.py`; frontend `tsc` and build; the live endpointing harness with a test hook `window.__alanCaptureDebug`. Missing: real microphones and real candidates (log.md Known limits).

## M. Improvements and production considerations

{PROP} A small neural VAD in the browser; streaming local ASR to bring live words to the local-only mode; per-candidate adaptive waits learned within an interview.

## N. Common misconceptions

::: myth
**"A longer pause threshold is always safer."** It adds the same delay to every turn; continuation recovers rare early cuts more cheaply.
:::

::: myth
**"Beam search is always better."** Beam 1 is chosen for latency; with a VAD filter and hotwords, accuracy on short answers was adequate in the logged checks.
:::

## O. Key takeaways

::: takeaway
1. PCM rate = f<sub>s</sub>·b·channels; 16 kHz mono 16-bit = 32 kB/s; Opus is ~8–10× smaller.
2. VAD = RMS above 3.4 × calibrated floor (min 0.015) for 150 ms.
3. End of turn: 0.9 s complete, 2.2 s trailing, 1.7 s mic-only; 300 ms resume hold.
4. Instant "Mm-hm." 150 ms after a finished answer; server drops its own acknowledgement.
5. Whisper base.en, int8, beam 1, VAD filter, no previous-text conditioning, hotwords from the plan.
:::

## P. Interview preparation

::: interview
**Q. Design end-of-turn detection for a voice interviewer.** [[q:Q35]].

**Q. Estimate audio bandwidth and storage for 1,000 interviews.** [[q:Q36]].
:::

## Q. Practical laboratory

::: lab Lab 15 — measure your room
1. Open the hands-on Alan's device check and watch the level meter while silent, then speaking.
2. Note the steady silent level (≈ floor) and compute the threshold max(0.015, floor × 3.4).
3. Run `python -m scripts.check_speech` from `backend` to measure local Whisper speed on this machine.
4. Expected: speaking peaks well above the threshold; silence below it. Whisper base.en on CPU transcribes short answers in a fraction of their length (machine-dependent; not recorded in the logs).
5. Troubleshooting: if the meter barely moves, check the OS input device and gain.
:::
