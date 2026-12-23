"""Buddy voice server: speaks text in an enrolled (cloned) voice.

Runs in its own environment (voice/.venv: PyTorch + Chatterbox, MIT licence) so
Buddy's packages are untouched, and only on 127.0.0.1:

  voice/.venv/Scripts/python.exe voice/server.py            (port 18095)

  GET    /health                 model state, device, voices held
  PUT    /voices/{voice_id}      body = a WAV recording of the voice (enrol / replace)
  DELETE /voices/{voice_id}
  POST   /synthesize             {"voiceId", "text", "exaggeration"?, "cfgWeight"?} → audio/wav

Buddy (backend/buddy/services/buddy/voice_clone.py) owns the recordings and the
consent record; this server keeps a copy of each enrolled recording in
voice/voices/ and its computed speaker conditioning in memory. Chatterbox adds
an imperceptible watermark (Resemble AI's Perth) to everything it generates.
"""
from __future__ import annotations

import io
import logging
import os
import re
import queue
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

# AMD GPUs: MIOpen otherwise searches for the fastest kernel every time the input
# length changes, which is every sentence (measured on the R9700: a 7.4 s sentence
# took 10.8 s by default, 3.7 s in FAST mode). Must be set before torch loads.
os.environ.setdefault("MIOPEN_FIND_MODE", "FAST")
import torch  # noqa: E402
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from stream_producer import FairLock, produce  # voice/stream_producer.py: next to this file, which is run as a script

HERE = Path(__file__).resolve().parent
# Settings from before the rename: ALAN_X counts as BUDDY_X.
for _name, _value in list(os.environ.items()):
    if _name.startswith("ALAN_"):
        os.environ.setdefault("BUDDY_" + _name[5:], _value)
VOICE_DIR = Path(os.environ.get("BUDDY_VOICE_DIR") or HERE / "voices")
PORT = int(os.environ.get("BUDDY_VOICE_PORT") or 18095)
# GPU when this environment has a GPU PyTorch (voice/.venv-rocm: AMD ROCm build; device 0 = R9700).
DEVICE = os.environ.get("BUDDY_VOICE_DEVICE") or ("cuda:0" if torch.cuda.is_available() else "cpu")
# Refinement steps of the final audio stage (Chatterbox default 10). Fewer steps
# sound buzzy/robotic. With MIOpen FAST mode on the R9700, 10 steps cost ~0.3 s
# more per sentence than 6 (5 s of audio in 3.5 s vs 3.2 s), so 10 is the default.
DECODER_STEPS = int(os.environ.get("BUDDY_VOICE_STEPS") or 10)
# Chatterbox loses quality on long inputs; speak sentence-sized pieces.
MAX_PIECE_CHARS = 280
PAUSE_BETWEEN_PIECES_S = 0.12
VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("buddy.voice")
app = FastAPI(title="Buddy voice server")

state: dict = {"model": None, "loading": False, "error": None, "loadMs": None}
model_lock = FairLock()            # one generation at a time, in the order requested
conds: dict[str, object] = {}      # voice id → prepared Chatterbox conditionals


# Chatterbox lets every piece run to 1,000 speech tokens (~40 s) and relies on the
# model to stop. On very short text it sometimes does not: "Today is Monday."
# came back as 13 s of audio. Each piece is capped at about twice its expected
# length (25 speech tokens per second; ~14 characters per spoken second).
SPEECH_TOKENS_PER_CHAR = 3.5   # = 2 × 25 tokens/s ÷ ~14 chars/s
MIN_SPEECH_TOKENS = 40         # 1.6 s, so a short word is never cut
# Per-generation options, set under model_lock just before model.generate().
_GEN: dict[str, int | None] = {"maxTokens": None, "steps": None}


def token_cap(text: str) -> int:
    return max(MIN_SPEECH_TOKENS, int(len(text) * SPEECH_TOKENS_PER_CHAR) + 25)


def _capped(inference):
    def run(*args, **kwargs):
        cap = _GEN["maxTokens"]
        if cap:
            kwargs["max_new_tokens"] = min(int(kwargs.get("max_new_tokens") or 1000), cap)
        return inference(*args, **kwargs)
    return run


def _stepped(inference):
    def run(*args, **kwargs):
        kwargs["n_cfm_timesteps"] = _GEN["steps"] or DECODER_STEPS
        return inference(*args, **kwargs)
    return run


def _generate(model, piece: str, body: "SynthBody"):
    """model.generate for one piece, with its length cap and this request's options.
    Call only while holding model_lock."""
    _GEN.update(maxTokens=token_cap(piece), steps=body.steps)
    try:
        return model.generate(piece, exaggeration=body.exaggeration, cfg_weight=body.cfgWeight,
                              temperature=body.temperature)
    finally:
        _GEN.update(maxTokens=None, steps=None)


def _warm_up(model) -> None:
    """The first generation after start takes ~10 s (GPU kernels are chosen on
    first use), and preparing a voice takes a moment too: do both now, not on
    the candidate's first question."""
    t0 = time.time()
    try:
        for p in sorted(VOICE_DIR.glob("*.wav")):
            _conditionals(p.stem, 0.5, "clean")
        with model_lock, torch.inference_mode():
            _GEN.update(maxTokens=60)
            model.generate("Hello, and welcome.")
        log.info("warm-up done in %.1f s", time.time() - t0)
    except Exception:  # noqa: BLE001
        log.exception("warm-up failed (the first request will be slower)")
    finally:
        _GEN.update(maxTokens=None, steps=None)


def _load_model() -> None:
    state["loading"] = True
    t0 = time.time()
    try:
        if DEVICE == "cpu":
            torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
        from chatterbox.tts import ChatterboxTTS

        model = ChatterboxTTS.from_pretrained(device=DEVICE)
        model.t3.inference = _capped(model.t3.inference)
        model.s3gen.inference = _stepped(model.s3gen.inference)
        state["model"] = model
        _warm_up(model)
        state["loadMs"] = int((time.time() - t0) * 1000)
        log.info("Chatterbox ready on %s in %.1f s", DEVICE, time.time() - t0)
    except Exception as err:  # noqa: BLE001
        state["error"] = f"{type(err).__name__}: {err}"
        log.exception("Chatterbox failed to load")
    finally:
        state["loading"] = False


def _raise_priority() -> None:
    """Windows: run above normal priority. The token loop is driven from Python,
    so a busy CPU (the browser recording camera and screen on the same machine)
    slows each sentence; measured 2.1 s vs 6.5 s for the same sentence."""
    if os.name != "nt" or os.environ.get("BUDDY_VOICE_PRIORITY", "high").lower() in ("normal", "off"):
        return
    try:
        import ctypes

        ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), ABOVE_NORMAL_PRIORITY_CLASS)
        log.info("process priority: above normal")
    except Exception as err:  # noqa: BLE001
        log.warning("could not raise process priority: %s", err)


@app.on_event("startup")
def _startup() -> None:
    _raise_priority()
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_load_model, daemon=True).start()


def _model():
    if state["model"] is None:
        raise HTTPException(503, detail=state["error"] or "the voice model is still loading")
    return state["model"]


def _voice_path(voice_id: str) -> Path:
    if not VOICE_ID_RE.match(voice_id):
        raise HTTPException(400, detail="bad voice id")
    return VOICE_DIR / f"{voice_id}.wav"


def clean_reference(samples: np.ndarray, rate: int) -> np.ndarray:
    """The recording as the clone should hear it. Chatterbox learns the voice from
    only the first 10 s (6 s for its rhythm model), so pauses longer than 0.25 s
    are shortened to 0.2 s to fit more speech into that window; DC offset is
    removed and the level set to about -20 dBFS."""
    x = samples.astype(np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1)
    x = x - float(np.mean(x))
    frame = max(1, rate // 50)                                   # 20 ms
    n = len(x) // frame
    if n == 0:
        return x
    frames = x[: n * frame].reshape(n, frame)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    speech_level = float(np.percentile(rms, 90))
    quiet = rms < max(0.004, speech_level * 0.06)
    keep: list[np.ndarray] = []
    run = 0
    for i in range(n):
        run = run + 1 if quiet[i] else 0
        if run <= 10:                                             # keep the first 0.2 s of every pause
            keep.append(frames[i])
    out = np.concatenate(keep + [x[n * frame:]])
    voiced = np.sqrt(np.mean(out[: (len(out) // frame) * frame].reshape(-1, frame) ** 2, axis=1))
    level = float(np.sqrt(np.mean(voiced[voiced > speech_level * 0.06] ** 2))) if voiced.size else 0.0
    if level > 0:
        out = out * (0.1 / level)                                 # -20 dBFS speech
    peak = float(np.abs(out).max()) if out.size else 0.0
    if peak > 0.95:
        out = out * (0.95 / peak)
    return out.astype(np.float32)


def _reference_path(voice_id: str, reference: str) -> Path:
    path = _voice_path(voice_id)
    if not path.is_file():
        raise HTTPException(404, detail="unknown_voice")
    if reference != "clean":
        return path
    prepared = VOICE_DIR / "prepared" / f"{voice_id}.wav"
    if not prepared.is_file() or prepared.stat().st_mtime < path.stat().st_mtime:
        samples, rate = sf.read(str(path), dtype="float32", always_2d=False)
        prepared.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(prepared), clean_reference(samples, rate), rate, subtype="PCM_16")
    return prepared


def _forget(voice_id: str) -> None:
    for key in [k for k in conds if k.split(":", 1)[0] == voice_id]:
        conds.pop(key, None)
    (VOICE_DIR / "prepared" / f"{voice_id}.wav").unlink(missing_ok=True)


def _conditionals(voice_id: str, exaggeration: float, reference: str = "raw"):
    """Speaker conditioning for a voice, computed once per reference version."""
    key = f"{voice_id}:{reference}"
    if key not in conds:
        path = _reference_path(voice_id, reference)
        model = _model()
        with model_lock, torch.inference_mode():
            # prepare_conditionals builds a new Conditionals object each time, so a
            # reference is enough (its tensors cannot be deep-copied).
            model.prepare_conditionals(str(path), exaggeration=exaggeration)
            conds[key] = model.conds
    return conds[key]


def split_text(text: str) -> list[str]:
    """Sentences, packed into pieces of at most MAX_PIECE_CHARS."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if s.strip()]
    pieces: list[str] = []
    for s in sentences:
        while len(s) > MAX_PIECE_CHARS:                      # a very long sentence: cut at a comma or space
            cut = max(s.rfind(", ", 0, MAX_PIECE_CHARS), s.rfind(" ", 0, MAX_PIECE_CHARS))
            cut = cut if cut > 40 else MAX_PIECE_CHARS
            pieces.append(s[:cut + 1].strip())
            s = s[cut + 1:].strip()
        if pieces and len(pieces[-1]) + 1 + len(s) <= MAX_PIECE_CHARS:
            pieces[-1] = f"{pieces[-1]} {s}"
        elif s:
            pieces.append(s)
    return pieces


def _trim_tail(samples: np.ndarray, rate: int, threshold: float = 0.01) -> np.ndarray:
    """Drop trailing near-silence and noise after the last word (keeps 0.15 s)."""
    frame = max(1, rate // 50)
    n = len(samples) // frame
    if n == 0:
        return samples
    rms = np.sqrt(np.mean(samples[: n * frame].reshape(n, frame) ** 2, axis=1))
    loud = np.where(rms > threshold)[0]
    if len(loud) == 0:
        return samples
    return samples[: min(len(samples), (loud[-1] + 1) * frame + int(0.15 * rate))]


FIRST_PIECE_CHARS = 120


def stream_pieces(text: str) -> list[str]:
    """Pieces for streaming: the FIRST sentence on its own (cut at a comma when it
    is long), so the listener hears something after one short generation; the
    rest packed as usual."""
    pieces = split_text(text)
    if not pieces:
        return pieces
    head = re.split(r"(?<=[.!?])\s+", pieces[0], maxsplit=1)
    first, rest = head[0], (head[1] if len(head) > 1 else "")
    if len(first) > FIRST_PIECE_CHARS:
        cut = first.find(", ", 30)
        if 0 < cut < FIRST_PIECE_CHARS:
            first, rest = first[:cut + 1], (first[cut + 2:] + (" " + rest if rest else "")).strip()
    out = [first]
    if rest:
        out.append(rest)
    return out + pieces[1:]


def _pcm16(samples: np.ndarray) -> bytes:
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def _wav_bytes(samples: np.ndarray, rate: int) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, samples, rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


@app.get("/health")
def health() -> dict:
    model = state["model"]
    return {
        "ready": model is not None,
        "loading": state["loading"],
        "error": state["error"],
        "device": DEVICE,
        "engine": "chatterbox",
        "sampleRate": getattr(model, "sr", None),
        "loadMs": state["loadMs"],
        "decoderSteps": DECODER_STEPS,
        "voices": sorted(p.stem for p in VOICE_DIR.glob("*.wav")),
    }


@app.put("/voices/{voice_id}")
async def put_voice(voice_id: str, request: Request) -> dict:
    path = _voice_path(voice_id)
    body = await request.body()
    try:
        samples, rate = sf.read(io.BytesIO(body), dtype="float32", always_2d=False)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(400, detail=f"not a readable WAV: {err}") from err
    seconds = len(samples) / rate if rate else 0
    if seconds < 3:
        raise HTTPException(400, detail="the recording is shorter than 3 seconds")
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    _forget(voice_id)
    if state["model"] is not None:
        _conditionals(voice_id, 0.5, "clean")   # fail now, not on the first question
    return {"ok": True, "seconds": round(seconds, 2)}


@app.delete("/voices/{voice_id}")
def delete_voice(voice_id: str) -> dict:
    path = _voice_path(voice_id)
    _forget(voice_id)
    if path.exists():
        path.unlink()
    return {"ok": True}


class SynthBody(BaseModel):
    voiceId: str
    text: str = Field(min_length=1, max_length=4000)
    exaggeration: float = Field(default=0.5, ge=0.25, le=1.5)
    cfgWeight: float = Field(default=0.5, ge=0.0, le=1.0)
    temperature: float = Field(default=0.8, ge=0.3, le=1.2)
    steps: int | None = Field(default=None, ge=2, le=12)    # None → DECODER_STEPS
    reference: str = Field(default="clean", pattern="^(raw|clean)$")


@app.post("/synthesize_stream")
def synthesize_stream(body: SynthBody) -> StreamingResponse:
    """Raw 16-bit mono PCM at `X-Sample-Rate`, sent piece by piece as each is
    made (first sentence first). Generation runs in its own thread: PyTorch's
    inference mode and the model lock must stay on one thread, while the
    response is read from another."""
    model = _model()
    tc = time.time()
    prepared = _conditionals(body.voiceId, body.exaggeration, body.reference)
    if time.time() - tc > 0.2:
        log.info("stream: voice preparation took %d ms", int((time.time() - tc) * 1000))
    pieces = stream_pieces(body.text)
    if not pieces:
        raise HTTPException(400, detail="nothing to say")
    chunks: "queue.Queue[object]" = queue.Queue(maxsize=16)
    gap = _pcm16(np.zeros(int(model.sr * PAUSE_BETWEEN_PIECES_S), dtype=np.float32))

    t_request = time.time()
    cancelled = threading.Event()  # set when the reader goes away: stop generating

    def generate_piece(i: int, piece: str) -> bytes:
        # The model lock is taken per piece, so the voice conditioning is set again
        # each time: another request may have used the model in between.
        model.conds = prepared
        tp = time.time()
        with torch.inference_mode():
            wav = _generate(model, piece, body)
        log.info("stream: piece %d (%d chars) generated in %d ms", i, len(piece), int((time.time() - tp) * 1000))
        audio = _trim_tail(wav.squeeze(0).detach().cpu().numpy().astype(np.float32), model.sr)
        if i == 0:
            log.info("stream: first piece (%d chars) ready in %d ms", len(piece), int((time.time() - t_request) * 1000))
        return _pcm16(audio)

    def on_wait(i: int, waited: float) -> None:
        if waited > 0.2:
            log.info("stream: piece %d waited %d ms for the model (another request was speaking)", i, int(waited * 1000))

    def work() -> None:
        try:
            produce(pieces, generate_piece, chunks, cancelled, model_lock, gap=gap, on_wait=on_wait)
            log.info("stream: %d pieces, %d chars in %d ms%s", len(pieces), len(body.text),
                     int((time.time() - t_request) * 1000), " (reader left; stopped early)" if cancelled.is_set() else "")
        except Exception:  # noqa: BLE001 - produce() queues its own errors; this is only the log line
            log.exception("stream generation failed")

    threading.Thread(target=work, daemon=True).start()

    def read():
        try:
            while True:
                item = chunks.get()
                if item is None:
                    return
                if isinstance(item, Exception):
                    # Abort the response instead of ending it: a normal end would tell
                    # Buddy the clip is complete and it would be stored cut short.
                    log.error("stream generation failed: %r", item)
                    raise RuntimeError("voice generation failed mid-stream") from item
                yield item
        finally:
            # Also runs when the listener disconnects (the generator is closed):
            # the producer stops after the piece it is on instead of filling the queue.
            cancelled.set()

    return StreamingResponse(read(), media_type="application/octet-stream",
                             headers={"X-Sample-Rate": str(model.sr), "X-Pieces": str(len(pieces)), "Cache-Control": "no-store"})


@app.post("/synthesize")
def synthesize(body: SynthBody) -> Response:
    model = _model()
    prepared = _conditionals(body.voiceId, body.exaggeration, body.reference)
    pieces = split_text(body.text)
    if not pieces:
        raise HTTPException(400, detail="nothing to say")
    t0 = time.time()
    out: list[np.ndarray] = []
    gap = np.zeros(int(model.sr * PAUSE_BETWEEN_PIECES_S), dtype=np.float32)
    with model_lock, torch.inference_mode():
        model.conds = prepared
        for i, piece in enumerate(pieces):
            wav = _generate(model, piece, body)
            out.append(_trim_tail(wav.squeeze(0).detach().cpu().numpy().astype(np.float32), model.sr))
            if i < len(pieces) - 1:
                out.append(gap)
    samples = np.clip(np.concatenate(out), -1.0, 1.0)
    synth_ms = int((time.time() - t0) * 1000)
    audio_ms = int(len(samples) / model.sr * 1000)
    log.info("spoke %d chars in %d pieces: %d ms of audio in %d ms", len(body.text), len(pieces), audio_ms, synth_ms)
    return Response(_wav_bytes(samples, model.sr), media_type="audio/wav",
                    headers={"X-Synth-Ms": str(synth_ms), "X-Audio-Ms": str(audio_ms)})


@app.exception_handler(Exception)
async def _unexpected(_request: Request, err: Exception):  # noqa: ANN001
    log.exception("voice server error")
    return JSONResponse(status_code=500, content={"detail": f"{type(err).__name__}: {err}"})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
