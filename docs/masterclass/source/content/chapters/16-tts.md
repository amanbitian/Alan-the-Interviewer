---
id: tts
num: 16
part: "Real-time speech"
title: "Speech synthesis, voice cloning and streamed playback"
labels: "{impl} TTS provider abstraction (browser, say, OpenAI, Cartesia, clone), voice profiles with consent checks, separate Chatterbox voice server on ROCm, sentence-first streaming, WAV with unknown length, Web Audio scheduling, pre-made fillers, signed audio URLs. {theory} Speaker embeddings, flow-matching decoders. {alt} Hosted TTS."
summary: "Alan speaks through a provider interface; a recorded and consented voice makes the clone provider active. A separate voice server (Chatterbox, ROCm PyTorch on the R9700) generates the first sentence alone and streams PCM; Alan forwards a WAV stream to the browser while keeping a complete copy, and the room plays chunks gaplessly with Web Audio. First sound for a long greeting fell from 11.1 s to about 2.2 s."
---

## A. Learning objectives

::: objectives
- Explain how a zero-shot voice-cloning TTS system conditions on a reference recording.
- Describe Alan's voice-profile workflow and every check that guards it (consent, length, loudness, clipping, guide match).
- Explain sentence-first streaming and why the first piece is generated alone.
- Explain why `<audio>` waited and Web Audio did not, and how chunks are scheduled gaplessly.
- Reason about real-time factor (RTF) and time to first audio.
:::

## B. Prerequisite knowledge

[[ch:audio]] (PCM, WAV, sample rates), [[ch:llm-theory]] (autoregressive generation), [[ch:backend]] (streaming HTTP responses).

## C. First-principles explanation

**TTS pipeline** {theory}. Modern neural TTS turns text into speech in stages: text → tokens → an acoustic representation (often discrete speech tokens or a mel spectrogram) → a waveform. Zero-shot cloning conditions the acoustic stage on a *speaker embedding* or prompt computed from a few seconds of reference audio, so the model imitates timbre and prosody without training on that speaker. Chatterbox (Resemble AI, MIT licence) follows this design; its final audio stage is a flow-matching decoder whose number of refinement steps trades quality for speed. It embeds an inaudible watermark (Perth) in every clip.

**Why a separate voice server.** The voice model needs PyTorch with GPU support (ROCm for the R9700). Installing that into Alan's environment would couple Alan's dependencies to a heavyweight, fast-moving stack. A separate process (`voice/server.py` on 127.0.0.1:18095, its own virtual environment) isolates it: Alan talks HTTP, and if the voice server is down, the room falls back to the browser's voice. This is the same pattern as the GPU gateway.

**Consent and quality gates.** A cloned voice is biometric data. The Voice page requires a ~30 s guide reading that ends with a spoken consent sentence plus a ticked consent box; the server checks length (10–120 s), loudness and clipping, and that Whisper hears at least 60 % of the guide (`MIN_GUIDE_MATCH`), so the voice really belongs to someone who read the consent. Without consent the API returns 422 (Round 10 live check).

**Latency anatomy.** Without streaming, the candidate waits for the *whole* utterance to be generated: an opening greeting of 58 words took 11.1 s before any sound {M}. Streaming sends audio as it is produced, so the wait becomes the time to generate the *first piece*. Hence sentence-first: the server makes the first sentence alone (cut at a comma if it is long), so it is short and ready quickly; later pieces are generated while earlier ones play. As long as generation is faster than real time (RTF < 1), playback never starves.

**Unknown-length WAV.** A WAV header states the data size, which is unknown while streaming. Alan writes a header with an unknown length followed by PCM as it arrives; the browser parses the `fmt ` chunk for channels and rate and treats everything after the `data` chunk id as samples. When the stream ends, Alan stores a complete file with a correct header for reviewer replay.

**Why Web Audio.** An `<audio>` element buffers an open-ended stream conservatively: in tests the first bytes reached the client at 2.3 s but sound started at 8.9 s {M}. Web Audio gives direct control: decode Int16 → Float32 into `AudioBuffer`s and schedule each to start exactly when the previous one ends on the audio clock ([[fig:webaudio_sched]]).

**Never store a broken clip.** If generation fails mid-stream, the response is aborted (Round 13), so the client sees an error and Alan does not store a cut-off file; the next request regenerates it. A failure before any audio returns 204 and the room uses the browser voice.

## D. Visual explanation

::: fig voice_stream

::: fig webaudio_sched

::: fig chart_voice

## E. Mathematical foundations

::: eq rtf
RTF = generation time / audio duration;   time to first audio ≈ RTF · d<sub>1</sub> + overhead
:::

d<sub>1</sub> is the duration of the first piece.

::: example Worked example: why sentence-first helps
Greeting = 17 s of speech in 4 sentences; first sentence ≈ 3 s. Measured RTF on the R9700 with 6 steps: 0.53–0.64 {M}.
Unstreamed: wait ≈ 0.6 × 17 ≈ 10 s (measured 11.1 s for a 58-word greeting {M}).
Streamed, first sentence alone: wait ≈ 0.6 × 3 + overhead ≈ 1.8 s + overhead → measured 2.2–2.9 s {M}.
Starvation check: while sentence 1 (3 s) plays, sentence 2 (say 5 s) needs 0.6 × 5 = 3 s → ready just in time; with RTF > 1 playback would stall between sentences. Hence the importance of the MIOpen fix below.
:::

**Decoder steps.** From the voice server's comment {M}: 10 steps → 1.75× real time, 6 → 0.68×, 4 → 0.61×, with speaker similarity 0.94 and Whisper hearing every word across 3–10 steps; 6 is the default.

**Kernel tuning.** MIOpen (AMD's deep-learning kernel library) by default searches for the fastest kernel whenever an input shape changes — which is every new sentence length. `MIOPEN_FIND_MODE=FAST` skips the exhaustive search: 7.4 s of speech took 10.8 s by default and 3.7 s in FAST mode {M}.

## F. Algorithms and data structures

**Splitting** (`split_text`, `stream_pieces`): sentences by `(?<=[.!?])\s+`; any sentence longer than 280 characters is cut at a comma or space; the first piece is the first sentence alone (cut at a comma when long). 0.12 s of silence is inserted between pieces; trailing silence is trimmed per piece (`_trim_tail`).

**Generation thread.** PyTorch inference mode and the model lock must stay on one thread, while the HTTP response is produced by an iterator; the server runs generation in its own thread and passes chunks through a queue — a producer–consumer pair inside one request.

**Gapless scheduling** (`playPcm`): `at = max(ctx.currentTime + 0.03, nextTime); src.start(at); nextTime = at + buffer.duration`. Early chunks queue on the clock; a late chunk starts 30 ms after arrival. O(1) per chunk.

**Fillers.** "Okay.", "Mm-hm.", "Right." are pre-made in the active voice and sent with the room token, so the instant acknowledgement and the thinking filler sound like the same speaker without generation delay.

## G. Actual repository implementation

::: excerpt voice/server.py | 44-51 | DECODER_STEPS

| Concern | Symbol |
|---|---|
| Voice server | [[src:voice/server.py#synthesize_stream]], `split_text`, `stream_pieces`, `model_lock`, `_raise_priority` |
| Voice profiles | [[src:backend/alan/services/alan/voice_clone.py#check_recording]], `guide_match`, `MIN_GUIDE_MATCH`, `active_profile` |
| Voice API | [[src:backend/alan/api/voice_clone.py]] (admin only: profiles, preview, activate, delete) |
| Providers | [[src:backend/alan/services/alan/tts/text_to_speech_service.py]], `tts/impl/clone_text_to_speech_service.py`, `say_…`, `open_ai_…`, `cartesia_…`, `browser_…` |
| Stream route | `GET /api/alan/sessions/{id}/turns/{turnId}/tts` in [[src:backend/alan/api/alan_sessions.py]] |
| Browser playback | [[src:frontend/src/lib/tts.ts#playPcmStream]], `playTurn`, `speakWithBrowser` |
| Voice page | [[src:frontend/src/pages/local/VoicePage.tsx]] |
| Start script | [[src:voice/start_voice.ps1]] |

Table `alan_voice_profiles` stores the profile, consent text and time; the audio lives in the media store as `voices/<id>.wav` (24 kHz mono). Audio URLs given to the browser are HMAC-signed with expiry and carry no login token ([[ch:security]]).

## H. End-to-end worked example

1. An admin records the guide; checks pass (e.g. 31 s, no clipping, guide match 1.0 — the Round 10 live check used a Windows voice and reached 100 %). They tick consent, save, preview a sentence, click "Use for Alan".
2. A candidate's interview starts; the first turn is the 58-word greeting. The room requests `/tts`.
3. Alan opens `/synthesize_stream`; the voice server splits the text; sentence 1 is generated (≈ 1.5–2 s); Alan forwards the WAV header and the first PCM chunk; the room schedules it → first sound ≈ 2.2 s.
4. Sentences 2–4 arrive while 1 plays. Stream ends; Alan stores the full WAV (17.8 s, replayable at once) and patches the turn row.
5. Later turns use the same path; "Mm-hm." comes from the pre-made filler set.

## I. Architecture and design rationale

::: tcap tts_alts | TTS options
| Option | Quality / identity | Latency | Privacy | Ops | Alan |
|---|---|---|---|---|---|
| Browser speechSynthesis {impl} | generic, varies by OS | instant | local | none | default fallback |
| macOS `say` {impl} | generic | fast | local | macOS only | provider option |
| Hosted TTS (OpenAI, Cartesia) {impl} | high | streaming | audio leaves machine | API key | needs keys `.env` does not set |
| Local cloned voice {impl} | chosen speaker | ~2.2 s first sound streamed | local | GPU + voice server | optional |

## J. Failure scenarios and edge cases

| Failure | Behaviour |
|---|---|
| Voice server down | 204 → browser voice; Health shows engine health |
| Generation error mid-stream | response aborted; no stored clip; regenerated next time |
| Client disconnects mid-stream | partial stream discarded; full file not stored; next request regenerates |
| GPU busy with background inference (same R9700) | slower generation; observed 6.5–7.3 s first sound in 3 room runs, attributed (inference) to CPU load from the test browser {INF} |
| Recording without consent sentence | guide match < 60 % → rejected |

## K. Performance analysis

Measured on the R9700: RTF {{fact:voice_rtf}}; MIOpen fix {{fact:voice_miopen}}; first sound {{fact:voice_first_audio}}, with {{fact:voice_slow_runs}}; CPU-only fallback 2.3–3.6× slower than real time (Round 10) {M} — too slow for streaming without starvation. Raising the voice server's process priority on Windows brought no measured change (Round 12).

## L. Testing and verification

`test_voice_clone.py` (12 tests in Round 10, +4 in Round 12: consent enforcement, checks, activation, streaming route, abort on failure). The voice server itself was verified live against a real server in Rounds 12–13.

## M. Improvements and production considerations

{PROP} Pre-generate the opening greeting when the plan is ready (it is known in advance). {PROP} Schedule voice generation and background inference on different GPUs, or give voice priority. {PROP} Voice deletion should also purge stored turn clips made with that voice if policy requires.

## N. Common misconceptions

::: myth
**"Streaming only helps long texts."** It helps whenever the first piece is shorter than the whole; for one-sentence questions the gain is small.
:::

::: myth
**"An `<audio>` element plays a stream as soon as bytes arrive."** Browsers buffer open-ended streams; Web Audio gives explicit control.
:::

## O. Key takeaways

::: takeaway
1. Voice cloning conditions TTS on a reference recording; consent and quality gates are enforced in code.
2. Separate voice server process; any failure falls back to the browser voice.
3. First sentence generated alone; RTF < 1 keeps playback fed.
4. WAV header with unknown length + PCM; complete file stored only at the end.
5. Web Audio scheduling at max(now + 30 ms, nextTime) gives gapless playback.
6. Measured: 11.1 s → ~2.2 s first sound; 6 decoder steps; MIOpen FAST mode.
:::

## P. Interview preparation

::: interview
**Q. Design low-latency TTS streaming for a voice agent.** [[q:Q37]].
:::

## Q. Practical laboratory

::: lab Lab 16 — measure time to first audio
1. Start the voice server (`voice\start_voice.ps1`) and check `GET http://127.0.0.1:18095/health` (model loaded, sample rate).
2. Time `curl -N -X POST http://127.0.0.1:18095/synthesize_stream -H "Content-Type: application/json" -d '{"text":"Hello. This is a longer second sentence to generate.","voiceId":"<id>"}' -o out.pcm -w "%{time_starttransfer}\n"`.
3. Expected: time to first byte ≈ the first sentence's generation time (< 2 s on the R9700); `X-Sample-Rate` and `X-Pieces` headers present.
4. Troubleshooting: 404 for the voice id → list voices on the Voice page; slow first run → model warm-up or MIOpen search (check `MIOPEN_FIND_MODE`).
:::
