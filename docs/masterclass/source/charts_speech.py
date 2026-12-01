"""Charts for the speech, voice and performance chapters."""
from __future__ import annotations

import math

from charts import C, _bars, _svg, plt
from figures import fig


@fig("chart_vad", "Microphone level, noise floor and the voice threshold",
     "A synthetic 6-second level trace (not a recording). The first 24 frames calibrate the noise floor (median, at least "
     "0.004); the voice threshold is max(0.015, floor x (1 + 3 x startThreshold)), 3.4 x floor at the default 0.8. Level must "
     "stay above it for 150 ms to count as voice. The turn ends after the required quiet unless a short burst in the last "
     "300 ms holds it.",
     "ILLUSTRATIVE signal; formulas from frontend/src/lib/answerCapture.ts onRms, evaluateEnd")
def _vad():
    import random
    random.seed(7)
    t = [i * 0.02 for i in range(300)]
    floor = 0.006
    lvl = []
    for x in t:
        base = floor * (0.7 + 0.6 * random.random())
        speech = 0.0
        if 0.8 < x < 2.6 or 3.1 < x < 4.2:
            speech = 0.05 * (0.6 + 0.8 * abs(math.sin(x * 11))) * (0.7 + 0.6 * random.random())
        if 4.9 < x < 5.0:
            speech = 0.03
        lvl.append(base + speech)
    thr = max(0.015, floor * (1 + 3 * 0.8))
    f, ax = plt.subplots(figsize=(7.6, 2.6))
    ax.plot(t, lvl, color=C[0], lw=0.9, label="RMS level")
    ax.axhline(floor, color=C[5], ls="--", lw=1, label="noise floor (calibrated)")
    ax.axhline(thr, color=C[4], ls="-", lw=1, label="voice threshold")
    ax.axvspan(0, 0.48, color="#e2e8f0", alpha=0.6)
    ax.text(0.02, 0.068, "calibrate", fontsize=8)
    ax.axvspan(2.6, 3.1, color="#fef3c7", alpha=0.8)
    ax.text(2.62, 0.068, "pause 0.5 s", fontsize=8)
    ax.axvspan(4.2, 5.9, color="#dcfce7", alpha=0.8)
    ax.text(4.25, 0.068, "quiet: end after 1.7 s", fontsize=8)
    ax.annotate("short burst: not voice\n(< 150 ms)", (4.95, 0.036), xytext=(5.15, 0.048), fontsize=8,
                arrowprops=dict(arrowstyle="->", lw=0.8))
    ax.set_xlabel("time (s)")
    ax.set_ylabel("RMS (0-1)")
    ax.set_ylim(0, 0.075)
    ax.legend(loc="upper center", fontsize=7.5, ncol=3, bbox_to_anchor=(0.5, -0.22))
    return _svg(f)


@fig("chart_spectrogram", "From waveform to spectrogram",
     "Top: a synthetic vowel-like signal (fundamental 140 Hz with harmonics), then a fricative-like noise burst, at 16 kHz. "
     "Bottom: its short-time Fourier transform (25 ms windows, 10 ms hop). Speech recognisers read this time-frequency "
     "picture (Whisper uses 80 Mel-scaled bands), not raw samples.",
     "ILLUSTRATIVE synthetic signal; standard STFT")
def _spec():
    import numpy as np
    sr = 16000
    tt = np.arange(0, 1.2, 1 / sr)
    sig = np.zeros_like(tt)
    v = tt < 0.7
    for h, a in ((1, 1.0), (2, 0.6), (3, 0.4), (4, 0.25), (6, 0.15)):
        sig[v] += a * np.sin(2 * np.pi * 140 * h * tt[v] * (1 + 0.05 * tt[v]))
    rng = np.random.default_rng(1)
    n = (tt > 0.8) & (tt < 1.1)
    sig[n] += 0.4 * rng.standard_normal(n.sum())
    sig += 1e-4 * rng.standard_normal(len(tt))
    f, (a, b) = plt.subplots(2, 1, figsize=(7.6, 3.2), sharex=True, gridspec_kw={"height_ratios": [1, 2]})
    a.plot(tt, sig, color=C[0], lw=0.4)
    a.set_ylabel("amplitude")
    a.grid(False)
    b.specgram(sig, NFFT=400, Fs=sr, noverlap=240, cmap="magma")
    b.set_ylim(0, 4000)
    b.set_ylabel("Hz")
    b.set_xlabel("time (s)")
    b.grid(False)
    return _svg(f)


@fig("chart_eot", "Endpointing benchmark: original vs adaptive rule",
     "1,215 simulated answers through the real end-of-turn code, with server times from 24 live turns. Browser-transcript "
     "case: wait and first sound drop sharply; 57 of 412 thinking pauses are cut (all shorter than 1.8 s, so answer "
     "continuation merges them). Server-transcription case: the wait stays 1.7 s; first sound improves through the instant "
     "acknowledgement.",
     "evaluation/latency/bench-result.json - SIMULATED (replayed answers, measured server times)")
def _eotc():
    f, (a, b) = plt.subplots(1, 2, figsize=(7.6, 2.6))
    labels = ["end wait", "first sound", "question"]
    _bars(a, labels, [[1900, 3441, 3441], [1300, 1600, 2841]], ["original", "adaptive"], fmt="{:g}")
    a.set_title("Browser transcript (p50, ms)")
    a.legend(fontsize=7.5)
    a.set_ylim(0, 4200)
    _bars(b, labels, [[1700, 3241, 3241], [1700, 2000, 3241]], ["original", "adaptive"], fmt="{:g}")
    b.set_title("Server transcribes (p50, ms)")
    b.legend(fontsize=7.5)
    b.set_ylim(0, 4200)
    return _svg(f)


@fig("chart_voice", "Cloned-voice latency on the R9700 (measured)",
     "Left: time to first audible sound for a 58-word greeting. Not streamed: 11.1 s. Streamed from the voice server directly: "
     "2.2-2.9 s (4 runs). Streamed in the real interview room: 2.1-2.2 s in 2 runs and 6.5-7.3 s in 3 runs (most likely CPU "
     "load from the test browser recording camera and screen). Right: generation time as a fraction of spoken length by "
     "decoder refinement steps.",
     "log.md Rounds 10 and 12; voice/server.py DECODER_STEPS comment - MEASURED")
def _voice():
    f, (a, b) = plt.subplots(1, 2, figsize=(7.6, 2.6), gridspec_kw={"width_ratios": [1.6, 1]})
    names = ["not streamed", "streamed,\nserver direct", "streamed,\nroom (fast)", "streamed,\nroom (slow)"]
    lo = [11.1, 2.2, 2.1, 6.5]
    hi = [11.1, 2.9, 2.2, 7.3]
    a.bar(range(4), hi, color=["#94a3b8", C[1], C[0], C[2]])
    for i, (l, h) in enumerate(zip(lo, hi)):
        a.text(i, h + 0.2, f"{l:g}" if l == h else f"{l:g}-{h:g}", ha="center", fontsize=8)
    a.set_xticks(range(4))
    a.set_xticklabels(names, fontsize=7.5)
    a.set_ylabel("first sound (s)")
    a.set_ylim(0, 13)
    _bars(b, ["10", "6", "4"], [[1.75, 0.68, 0.61]], ["x real time"], fmt="{:g}")
    b.set_xlabel("refinement steps")
    b.set_title("RTF (lower is faster)")
    b.axhline(1.0, color=C[4], ls="--", lw=0.8)
    return _svg(f)


@fig("chart_latency_budget", "Where a measured turn's time goes (after speculative decoding)",
     "Stacked p50 components for one domain turn with server transcription, from separate measurements: end-of-turn wait "
     "1.7 s (code constant), server time per turn p50 1.49 s (log.md 6e, includes STT and the judge), cloned-voice first "
     "audio about 2.2 s when streamed (log.md 12) versus near zero with the browser voice. Medians of parts do not add up to "
     "the median of the sum; read this as a budget, not a measurement of one turn.",
     "Composite of MEASURED medians from different runs - treat as an ESTIMATE")
def _budget():
    f, ax = plt.subplots(figsize=(7.6, 1.9))
    parts = [("end-of-turn wait", 1.7, "#cbd5e1"), ("server (STT + judge + write)", 1.49, C[0]), ("TTS first audio (cloned, streamed)", 2.2, C[2])]
    for row, include_tts in ((1, True), (0, False)):
        left = 0
        for name, v, c in parts:
            if not include_tts and name.startswith("TTS"):
                continue
            ax.barh(row, v, left=left, color=c, edgecolor="white")
            ax.text(left + v / 2, row, f"{name}\n{v:g} s", ha="center", va="center", fontsize=7.5)
            left += v
        ax.text(left + 0.05, row, f"{left:.2f} s", va="center", fontsize=8.5, weight="bold")
    ax.set_yticks([0, 1])
    ax.set_yticklabels(["browser voice", "cloned voice"])
    ax.set_xlim(0, 6.2)
    ax.set_xlabel("seconds after the candidate stops speaking")
    ax.grid(axis="y", visible=False)
    return _svg(f)


@fig("chart_littles", "Live-lane load: utilisation and waiting time (M/M/1 model)",
     "Estimated mean time a live judgement spends waiting in front of one live GPU lane, using an M/M/1 queue with service "
     "time S = 1.4 s (measured judge time) and one judgement per interview every 30 s. Waiting grows without bound as "
     "utilisation approaches 1; at about 15 concurrent interviews the queue dominates. A model, not a measurement.",
     "ESTIMATE: queueing theory with measured service time (log.md 6e)")
def _ll():
    S = 1.4
    xs = list(range(1, 21))
    rho = [n * (1 / 30) * S for n in xs]
    wq = [(r / (1 - r)) * S if r < 1 else float("nan") for r in rho]
    f, ax = plt.subplots(figsize=(7.6, 2.5))
    ax.plot(xs, [w for w in wq], "o-", color=C[0], ms=3, label="mean wait in queue (s)")
    ax.set_xlabel("concurrent interviews on one live lane")
    ax.set_ylabel("wait (s)")
    ax.set_ylim(0, 30)
    ax2 = ax.twinx()
    ax2.plot(xs, rho, color=C[2], ls="--", label="utilisation")
    ax2.set_ylabel("utilisation", color=C[2])
    ax2.set_ylim(0, 1.05)
    ax2.grid(False)
    ax.axvline(15, color="#94a3b8", ls=":")
    ax.legend(loc="upper left")
    return _svg(f)


@fig("chart_vram", "VRAM budget of the live card (RX 9070 XT, 16 GB)",
     "Desktop use (about 7.4 GB) is the figure quoted in log.md's model benchmark; weights are the Q4_K_M estimate for 8.2 B "
     "parameters; the KV cache is 144 KiB/token x 8,192 tokens (FP16, GQA with 8 KV heads). The remainder covers compute "
     "buffers and headroom. This is why a 12B model was slow on this card while desktop applications ran (8.6 s vs 3.3 s on an "
     "empty card).",
     "ESTIMATE from public model-card values and log.md (desktop use, Gemma timings)")
def _vram():
    parts = [("desktop / other apps", 7.4, "#cbd5e1"), ("weights (Q4_K_M)", 4.97, C[0]), ("KV cache 8k ctx", 1.21, C[3]),
             ("buffers + headroom", 16 - 7.4 - 4.97 - 1.21, "#e2e8f0")]
    f, ax = plt.subplots(figsize=(7.6, 1.5))
    left = 0
    for name, v, c in parts:
        ax.barh(0, v, left=left, color=c, edgecolor="white", label=f"{name}: {v:.1f} GB")
        if v >= 3:
            ax.text(left + v / 2, 0, f"{v:.1f} GB", ha="center", va="center", fontsize=8)
        left += v
    ax.set_xlim(0, 16)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.45), ncol=4, fontsize=7.5)
    ax.set_yticks([])
    ax.set_xlabel("GB of 16 GB")
    ax.grid(axis="y", visible=False)
    return _svg(f)
