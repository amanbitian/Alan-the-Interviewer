"""Diagrams for speech capture, speech recognition, voice synthesis and the Resume Scorer."""
from __future__ import annotations

from figures import fig
from lib.svg import D, sequence, timeline


@fig("eot_tree", "End-of-turn rule: how long must the candidate be quiet?",
     "adaptiveQuietNeeded (improved mode, ALAN_ADAPTIVE_ENDPOINTING). With a settled browser transcript of at least 3 words "
     "the last word decides: a finished sentence waits 0.9 s, a trailing connector or filler 2.2 s. With server transcription "
     "(no words in the browser) and at least 1.5 s of voice, the original 1.7 s stays. Otherwise the original rule applies. "
     "A sound above the threshold in the last 300 ms after the last confirmed voice holds the end (resume hold).",
     "frontend/src/lib/endOfTurn.ts DEFAULT_ADAPTIVE_END, trailsOff; answerCapture.ts RESUME_HOLD_MS")
def _eot():
    d = D(780, 320)
    q1 = d.box(250, 10, 280, 46, "browser recognizer active, settled,\nat least 3 words?", "note", size=10)
    q2 = d.box(40, 100, 260, 46, "last word trails off?\n(and, because, um, the ...)", "note", size=10)
    q3 = d.box(480, 100, 260, 46, "recognizer off and voice >= 1.5 s?\n(server transcribes)", "note", size=10)
    t = d.box(20, 200, 130, 50, "trailing", "warn", sub="wait 2.2 s", size=11)
    c = d.box(170, 200, 130, 50, "complete", "ok", sub="wait 0.9 s", size=11)
    m = d.box(480, 200, 120, 50, "micOnly", "browser", sub="wait 1.7 s", size=11)
    u = d.box(620, 200, 140, 50, "unsure", "ext", sub="original rule\n(eagerEnd about 2.2 s)", size=10)
    d.arrow(q1.at("s", 0.2), q2.n, "yes")
    d.arrow(q1.at("s", 0.8), q3.n, "no")
    d.arrow(q2.at("s", 0.2), t.n, "yes")
    d.arrow(q2.at("s", 0.8), c.n, "no")
    d.arrow(q3.at("s", 0.2), m.n, "yes")
    d.arrow(q3.at("s", 0.85), u.n, "no")
    d.box(120, 270, 540, 40, "end only if quiet >= wait and no onset pending in the last 300 ms (or the hard endTimeoutMs)", "dark", size=10)
    return d.svg()


@fig("ack_timeline", "Instant acknowledgement hides server time",
     "Illustrative timeline composed from measured parts (browser-transcript case): after a finished sentence the end fires "
     "0.9 s after the final recognizer result; 150 ms later the browser plays a neutral 'Mm-hm.' while the server works "
     "(p50 about 1.4 s in the benchmark's 24 live samples). The server drops its own acknowledgement for that turn. Never "
     "after a trailing answer, a timeout, a continuation, or on the technical track.",
     "evaluation/latency/bench-result.json (serverP50 1,391 ms); log.md Round 8; Room.tsx instantAfterMs 150")
def _ack():
    return timeline(["candidate", "browser", "server", "audio heard"], [
        (0, 0, 2.0, "speaking", "browser"), (0, 2.0, 2.4, "final result", "ext"),
        (1, 2.4, 3.3, "quiet wait 0.9 s", "note"), (1, 3.3, 3.45, "", "warn"),
        (2, 3.3, 4.7, "STT + brain ~1.4 s", "model"),
        (3, 3.45, 3.95, "Mm-hm.", "ok"), (3, 4.7, 7.0, "next question (TTS)", "accent")],
        7.2, unit="seconds (illustrative composition of measured parts)", ticks=0.5,
        marks=[(2.0, "speech ends"), (3.45, "first sound")])


@fig("whisper_arch", "Whisper: an encoder-decoder transformer over a log-Mel spectrogram",
     "Audio is resampled to 16 kHz, cut into 30-second windows and turned into an 80-band log-Mel spectrogram; a convolutional "
     "stem and transformer encoder produce audio features; an autoregressive decoder emits text tokens, conditioned on special "
     "tokens (language, task) and optionally a prompt or hotwords. Alan runs faster-whisper (CTranslate2) in-process: base.en "
     "by default, int8, beam 1, VAD filter on, no conditioning on previous text.",
     "Supporting theory (Radford et al. 2022); settings from config.py and speech_to_text_service.transcribe")
def _wh():
    d = D(780, 250)
    a = d.box(10, 90, 110, 56, "audio", "browser", sub="WebM/Opus", size=10.5)
    r = d.box(140, 90, 110, 56, "PyAV decode", "default", sub="16 kHz mono f32", size=10)
    m = d.box(270, 90, 120, 56, "log-Mel", "note", sub="80 bands x frames", size=10.5)
    e = d.box(410, 60, 140, 60, "encoder", "model", sub="conv stem +\ntransformer", size=10.5)
    dd = d.box(410, 150, 140, 60, "decoder", "model", sub="autoregressive", size=10.5)
    t = d.box(600, 150, 160, 60, "text", "ok", sub="segments joined", size=10.5)
    h = d.box(600, 40, 160, 70, "hotwords", "warn", sub="tool names from the plan\n(speech_vocabulary)", size=9.5)
    d.arrow(a.e, r.w_)
    d.arrow(r.e, m.w_)
    d.arrow(m.e, e.w_)
    d.arrow(e.s, dd.n, "cross-attention", at=(480, 135))
    d.arrow(dd.e, t.w_)
    d.arrow(h.s, (550, 180), via=[(680, 130), (575, 130), (575, 180)], color="#b45309")
    d.text(390, 235, "vad_filter=True skips non-speech; condition_on_previous_text=False stops error snowballing", 10, color="#475569")
    return d.svg()


@fig("voice_stream", "Cloned voice, streamed sentence by sentence",
     "The room asks Alan for the turn's audio; Alan opens a stream to the voice server, which generates the first sentence "
     "on its own (cut at a comma if long) so it is ready first. Alan forwards a WAV header with unknown length, then PCM as it "
     "arrives, and stores the complete file (with a correct header) only when the stream ends. A failure before any audio "
     "gives 204 and the browser voice; a failure mid-stream aborts, so a cut clip is never stored.",
     "voice/server.py synthesize_stream, stream_pieces; api/alan_sessions.py /tts; frontend/src/lib/tts.ts playPcmStream; log.md Rounds 12-13")
def _vs():
    return sequence([("Room (Web Audio)", "browser"), ("Alan /tts", "api"), ("Voice server :18095", "model"), ("GPU R9700", "risk")], [
        (0, 1, "GET .../turns/{id}/tts (signed URL)"),
        (1, 2, "POST /synthesize_stream {voiceId, text}"),
        (2, 3, "sentence 1 (inference under model lock)"),
        (2, 1, "PCM chunk 1", "dash"),
        (1, 0, "WAV header (size unknown) + PCM", "dash"),
        ("note", 0, 0, "Int16 -> Float32, schedule at nextTime"),
        (2, 3, "sentence 2 ..."),
        (2, 1, "PCM chunk 2 ... end", "dash"),
        (1, 0, "PCM ... end", "dash"),
        (1, 1, "store full WAV, patch the turn row", "self"),
    ], width=780)


@fig("webaudio_sched", "Gapless playback: scheduling PCM chunks on the audio clock",
     "Each decoded chunk becomes an AudioBuffer started at max(now + 30 ms, nextTime); nextTime then advances by the buffer's "
     "duration. Chunks that arrive early queue up (whatever is already scheduled acts as a jitter buffer); a chunk that "
     "arrives late starts 30 ms after it arrives, leaving an audible gap rather than overlapping.",
     "frontend/src/lib/tts.ts playPcm (illustrative timings)")
def _wa():
    return timeline(["network arrivals", "audio clock"], [
        (0, 0.0, 0.1, "c1", "browser"), (0, 1.2, 1.3, "c2", "browser"), (0, 3.9, 4.0, "c3 late", "warn"),
        (1, 0.13, 2.6, "c1 plays (2.47 s)", "ok"), (1, 2.6, 3.8, "c2 plays", "ok"), (1, 4.03, 5.5, "c3 plays", "ok")],
        6.0, unit="seconds (illustrative)", ticks=0.5, marks=[(3.8, "gap")])


@fig("resume_pipeline", "Resume Scorer: from upload to report",
     "Extraction is bounded (8 MB, 16 pages, 48,000 characters; OCR on at most 4 pages). Deterministic checks always run; "
     "model judgements run only with a local model on loopback, in batches, with evidence ids assigned and checked in code "
     "and results cached by content digest. A report whose model checks failed is marked partial and redone on the next request.",
     "services/resume/documents.py, assessment.py, semantic.py, workspace.py; log.md Round 13")
def _rp():
    d = D(780, 330)
    up = d.box(10, 20, 130, 54, "upload", "browser", sub="PDF, DOCX, TXT, MD", size=10)
    ex = d.box(170, 20, 150, 54, "extract", "default", sub="native text, OCR <= 4 pages", size=10)
    sp = d.box(350, 20, 150, 54, "spans + sections", "default", sub="heading_section()", size=10)
    v = d.box(530, 20, 240, 54, "version row (revision n)", "store", sub="content hash, line provenance", size=10)
    d.arrow(up.e, ex.w_)
    d.arrow(ex.e, sp.w_)
    d.arrow(sp.e, v.w_)
    det = d.box(30, 120, 220, 70, "deterministic checks", "service", sub="rubric, ATS, skills, dates\nalways run, CPU only", size=10)
    sem = d.box(280, 120, 220, 70, "model judgements", "model", sub="batches of 18, evidence ids\nloopback only, cached", size=10)
    mat = d.box(530, 120, 240, 70, "job matching", "service", sub="terms, stems, negation, any-of\nmodel reviews <= 24 unclear", size=10)
    for b in (det, sem, mat):
        d.arrow((v.cx, 74), b.n, color="#94a3b8")
    rep = d.box(180, 230, 420, 60, "report", "ok", sub="score withheld if coverage is too low or critical checks are missing;\npartial -> redo next time", size=10)
    for b in (det, sem, mat):
        d.arrow(b.s, rep.toward(b.cx, b.cy), color="#64748b")
    d.box(620, 236, 150, 54, "export", "warn", sub="PDF/DOCX + extraction\nround-trip check", size=9.5)
    return d.svg()


@fig("match_flow", "Matching one job requirement against résumé lines",
     "For each requirement: extract catalogue skills (ignoring denied ones), terms and stems; select lines that share a skill, "
     "at least 2 terms or at least 2 stems; prefer work-section lines; assign a status. 'Docker or Kubernetes' needs one of the "
     "alternatives. Unclear rows go to the model in batches of 12 (at most 24 rows). Each status maps to a factor.",
     "services/resume/assessment.py match_job, positive_skills, skills_any_of, stems; semantic.py adjudicate")
def _mf():
    d = D(780, 280)
    r = d.box(10, 110, 150, 60, "requirement", "browser", sub="\"3+ years Python or Go\"", size=10)
    f = d.box(190, 20, 190, 56, "skills (any-of?)", "default", sub="catalogue regexes", size=10)
    t = d.box(190, 110, 190, 56, "terms", "default", sub="words minus stop words", size=10)
    s = d.box(190, 200, 190, 56, "stems", "default", sub="suffix stripping, stem >= 4", size=10)
    ln = d.box(410, 90, 170, 96, "candidate lines", "note", sub="share a skill, >= 2 terms\nor >= 2 stems; denied\nskills removed", size=10)
    st = d.box(610, 20, 160, 236, "status -> factor", "ok",
               sub="supported 1.0\npartial 0.6\nmentioned 0.3\nnot evidenced 0\nbelow requirement 0\n\nunclear -> model\n(<= 24, batches of 12)", size=10)
    for b in (f, t, s):
        d.arrow(r.e, b.w_, color="#94a3b8")
        d.arrow(b.e, ln.toward(b.cx, b.cy), color="#64748b")
    d.arrow(ln.e, (610, 138))
    return d.svg()
