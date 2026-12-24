"""Local-only server-side speech-to-text (no TS equivalent).

The hosted build never transcribes on the hot path: the browser streams audio
to Cartesia Ink 2 and posts the finalised text as `clientTranscript`. Locally,
when `BUDDY_STT_PROVIDER` is `whisper` or `auto` (the default) and
`faster-whisper` is installed, the uploaded utterance audio is transcribed here
instead and preferred over the browser's (Web Speech API) transcript; otherwise
`transcribe()` returns None and OrchestratorService uses the client transcript,
exactly like the hosted build.

Why this matters locally: Chrome's Web Speech API sends the microphone audio to
an online service, so without Whisper an interview has no transcript when the
machine is offline (or in a browser without SpeechRecognition). With Whisper
the recognition is on this machine.

Audio is decoded here with PyAV (installed with faster-whisper; ffmpeg is not
required) into the 16 kHz mono samples the model takes. Decoding it ourselves
matters: faster-whisper's own file loader passes PyAV an argument that newer
PyAV releases reject (faster-whisper 1.2.1 with PyAV 19 fails on every file).
Only when our decode fails is the file handed to the library's loader.

Lag: the model is loaded at server start (`warm_up`, a background thread) so
the first answer does not pay the load, and it is loaded from the local cache
first so a start-up with no network does not wait on a download check.
"""
from __future__ import annotations

import logging
import os
import tempfile
import threading
import time
from typing import Any, Optional

from buddy.config import get_properties

logger = logging.getLogger("buddy.speech_to_text_service")

_SUFFIX_BY_MIME = {
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/wave": ".wav",
    "audio/x-wav": ".wav",
    "audio/aiff": ".aiff",
    "audio/x-aiff": ".aiff",
}

_WHISPER_INSTALLED: Optional[bool] = None

WHISPER_SAMPLE_RATE = 16_000
LARGER_MODEL = "small.en"


def decode_audio(audio_bytes: bytes) -> Any:
    """Any container/codec PyAV reads (webm/opus, ogg, m4a, mp3, wav) → float32
    mono samples at 16 kHz in [-1, 1]. Raises on undecodable input."""
    import io

    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=WHISPER_SAMPLE_RATE)
    chunks: list[Any] = []
    with av.open(io.BytesIO(audio_bytes), mode="r") as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # flush
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


class SpeechToTextService:
    def __init__(self, model_name: Optional[str] = None) -> None:
        """`model_name`: another model than the configured one, used only when it is on this computer already."""
        self._model_name = model_name
        self._larger: Optional[SpeechToTextService] = None
        self._model: Any = None
        self._model_lock = threading.Lock()
        # Set once loading failed so we do not retry the (slow) load per turn.
        self._load_error: Optional[str] = None
        self._load_ms: Optional[int] = None
        self._loading = False
        self._warm_up_started = False

    @staticmethod
    def is_whisper_installed() -> bool:
        # Cached: with the "auto" default this runs on every utterance, and a
        # failed import is re-attempted (a filesystem scan) each time otherwise.
        global _WHISPER_INSTALLED
        if _WHISPER_INSTALLED is None:
            try:
                import faster_whisper  # noqa: F401
            except Exception:  # noqa: BLE001
                _WHISPER_INSTALLED = False
            else:
                _WHISPER_INSTALLED = True
        return _WHISPER_INSTALLED

    @classmethod
    def effective_provider(cls) -> str:
        """B11 — the provider actually in use: "whisper" or "client".

        * `BUDDY_STT_PROVIDER=whisper` → whisper when faster-whisper is
          installed (else the client transcript, as before);
        * `auto` (the default) → whisper when faster-whisper is importable,
          else the client transcript;
        * `client` (or anything else) → the client transcript.
        """
        configured = (get_properties().speech.stt_provider or "").strip().lower()
        if configured in ("whisper", "auto") and cls.is_whisper_installed():
            return "whisper"
        return "client"

    def is_enabled(self) -> bool:
        return self.effective_provider() == "whisper"

    def provider(self) -> str:
        """"whisper" when server STT is active, else "browser" (client transcript)."""
        return "whisper" if self.is_enabled() else "browser"

    def browser_recognition_allowed(self) -> bool:
        """Local addition: may the candidate's browser run its own speech
        recognizer? In Chrome that recognizer sends the audio to an online
        service, so with `BUDDY_BROWSER_SPEECH_RECOGNITION=auto` (the default) it
        is off whenever this server transcribes with Whisper and the model has
        not failed to load. `on` / `off` force it either way. With it off the
        candidate sees the server's transcript after each answer instead of
        live captions, and the end of an answer is found from the microphone
        level alone."""
        import os

        mode = (os.environ.get("BUDDY_BROWSER_SPEECH_RECOGNITION") or "auto").strip().lower()
        if mode in ("on", "true", "1", "yes"):
            return True
        if mode in ("off", "false", "0", "no"):
            return False
        return not (self.is_enabled() and self._load_error is None)

    # ── model ────────────────────────────────────────────────────────────────
    @staticmethod
    def _build_model(model_name: str, local_only: bool = False) -> Any:
        """Local cache first (no network round trip, works offline); only when
        the model has never been downloaded does it go to the model hub."""
        from faster_whisper import WhisperModel

        speech = get_properties().speech
        kwargs: dict[str, Any] = {
            "device": speech.whisper_device or "auto",
            "compute_type": speech.whisper_compute_type or "int8",
        }
        if speech.whisper_cpu_threads > 0:
            kwargs["cpu_threads"] = speech.whisper_cpu_threads
        elif get_properties().improved and (os.cpu_count() or 0) >= 16:
            # The library uses 4 by default; 8 was about 20% faster on a 16-core PC, 16 no better.
            kwargs["cpu_threads"] = 8
            # Two at once: a pause the candidate talked past, and the end of the answer.
            kwargs["num_workers"] = 2
        try:
            return WhisperModel(model_name, local_files_only=True, **kwargs)
        except Exception:  # noqa: BLE001 - not cached yet (or a path that needs the hub)
            if local_only:
                raise
            return WhisperModel(model_name, **kwargs)

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        if self._load_error is not None:
            return None
        with self._model_lock:
            if self._model is None and self._load_error is None:
                model_name = self._model_name or get_properties().speech.whisper_model
                self._loading = True
                try:
                    t0 = time.time()
                    self._model = self._build_model(model_name, *([True] if self._model_name else []))
                    self._load_ms = int((time.time() - t0) * 1000)
                    logger.info(
                        "[BuddyStt] loaded faster-whisper model %s",
                        {"model": model_name, "loadMs": self._load_ms},
                    )
                except Exception as err:  # noqa: BLE001
                    self._load_error = str(err)
                    logger.warning(
                        "[BuddyStt] could not load faster-whisper; using the client transcript %s",
                        {"model": model_name, "error": str(err)},
                    )
                finally:
                    self._loading = False
        return self._model

    # ── the larger model (Admin → Feature switches) ──────────────────────────
    def _larger_service(self) -> "SpeechToTextService":
        if not (get_properties().speech.whisper_model or "").startswith(("tiny", "base")):
            return self  # the configured model is at least as large
        with self._model_lock:
            if self._larger is None:
                self._larger = SpeechToTextService(LARGER_MODEL)
            return self._larger

    def larger(self) -> Optional["SpeechToTextService"]:
        """The same service with the larger model, or None when it cannot be used here."""
        service = self._larger_service() if self.is_enabled() else None
        return service if service is not None and service._get_model() is not None else None

    def prepare_larger(self) -> None:
        if self.is_enabled():
            self._larger_service().warm_up()

    def warm_up(self, *, background: bool = True) -> bool:
        """Load the model (and run one tiny transcription so the first real
        answer does not pay for lazy initialisation). Called at server start.
        Returns False when server STT is off; never raises."""
        if not self.is_enabled() or self._warm_up_started:
            return False
        self._warm_up_started = True

        def _run() -> None:
            try:
                model = self._get_model()
                if model is None:
                    return
                import numpy as np

                t0 = time.time()
                segments, _info = model.transcribe(
                    np.zeros(16_000, dtype=np.float32), language="en", beam_size=1, vad_filter=False
                )
                for _ in segments:
                    pass
                logger.info("[BuddyStt] warm-up transcription done %s", {"ms": int((time.time() - t0) * 1000)})
            except Exception as err:  # noqa: BLE001 - warm-up is best effort
                logger.warning("[BuddyStt] warm-up failed %s", {"error": str(err)})

        if background:
            threading.Thread(target=_run, name="buddy-stt-warm-up", daemon=True).start()
        else:
            _run()
        return True

    def status(self) -> dict:
        """What the health page and the device check show."""
        speech = get_properties().speech
        return {
            "provider": self.effective_provider(),
            "configuredProvider": speech.stt_provider,
            "whisperAvailable": self.is_whisper_installed(),
            "model": speech.whisper_model,
            "device": speech.whisper_device or "auto",
            "modelLoaded": self._model is not None,
            "modelLoading": self._loading,
            "modelLoadMs": self._load_ms,
            "modelError": self._load_error,
            "vocabularyHint": bool(speech.whisper_vocabulary),
        }

    def transcribe_samples(self, samples: Any, hotwords: Optional[str] = None) -> Optional[str]:
        """Text of 16 kHz mono samples, with the same options as `transcribe`.
        None when the model is not available; raises when recognition fails."""
        model = self._get_model() if self.is_enabled() else None
        if model is None:
            return None
        options = {"language": "en", "vad_filter": True, "beam_size": 1, "condition_on_previous_text": False}
        hint = (hotwords or "").strip()
        try:
            segments, _info = model.transcribe(samples, **({**options, "hotwords": hint} if hint else options))
        except TypeError:
            if not hint:
                raise
            segments, _info = model.transcribe(samples, **options)
        return " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip()).strip()

    # ── transcription ────────────────────────────────────────────────────────
    def transcribe(self, audio_bytes: bytes, mime_type: str, hotwords: Optional[str] = None) -> Optional[dict]:
        """Returns `{"text", "provider", "latencyMs"}`, or None when server STT is
        disabled/unavailable or failed (the caller then uses the client
        transcript).

        `hotwords` is an optional vocabulary hint (see speech_vocabulary):
        comma-separated names the answer is likely to contain. It is applied to
        every 30-second window, unlike `initial_prompt`, which this service's
        `condition_on_previous_text=False` would limit to the first one."""
        if not self.is_enabled() or not audio_bytes:
            return None
        model = self._get_model()
        if model is None:
            return None

        t_start = time.time()
        path: Optional[str] = None
        try:
            source: Any
            audio_seconds: Optional[float] = None
            try:
                source = decode_audio(audio_bytes)
                audio_seconds = round(len(source) / WHISPER_SAMPLE_RATE, 2)
            except Exception as decode_err:  # noqa: BLE001 - let the library's loader try the file
                base_mime = (mime_type or "").split(";")[0].strip().lower()
                fd, path = tempfile.mkstemp(prefix="buddy-utt-", suffix=_SUFFIX_BY_MIME.get(base_mime, ".webm"))
                with os.fdopen(fd, "wb") as fh:
                    fh.write(audio_bytes)
                source = path
                logger.info("[BuddyStt] own decode failed; using the library loader %s", {"error": str(decode_err)})
            hint = (hotwords or "").strip()
            if audio_seconds == 0:
                text = ""
                hint = ""
            else:
                # `condition_on_previous_text=False`: each window is decoded on
                # its own, so one misheard phrase cannot snowball into a loop.
                options = {"language": "en", "vad_filter": True, "beam_size": 1, "condition_on_previous_text": False}
                try:
                    segments, _info = model.transcribe(source, **({**options, "hotwords": hint} if hint else options))
                except TypeError:
                    # A faster-whisper too old to know `hotwords`: the answer
                    # still has to be transcribed, just without the hint.
                    if not hint:
                        raise
                    logger.warning("[BuddyStt] this faster-whisper does not accept hotwords; transcribing without them")
                    hint = ""
                    segments, _info = model.transcribe(source, **options)
                text = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip()).strip()
            latency_ms = int((time.time() - t_start) * 1000)
            logger.info(
                "[BuddyStt] transcribed utterance %s",
                {
                    "bytes": len(audio_bytes),
                    "mimeType": mime_type,
                    "audioSeconds": audio_seconds,
                    "textLen": len(text),
                    "latencyMs": latency_ms,
                    "vocabularyHint": bool(hint),
                },
            )
            return {"text": text, "provider": "whisper", "latencyMs": latency_ms, "audioSeconds": audio_seconds}
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddyStt] faster-whisper transcription failed; using the client transcript %s",
                {"bytes": len(audio_bytes), "mimeType": mime_type, "error": str(err)},
            )
            return None
        finally:
            if path is not None:
                try:
                    os.unlink(path)
                except OSError:
                    pass


def speech_for_session(stt: Any, session_id: str) -> Any:
    """The recogniser for one interview: the larger model when its switch is on
    and the model is here, otherwise `stt`. Never raises."""
    try:
        from buddy.services.buddy import feature_switches as fs
        from buddy.services.buddy.blueprint.live import is_blueprint_session

        # A blueprint interview is scored on what was said, so it always gets the better model.
        if fs.is_on(fs.LARGER_SPEECH_MODEL, session_id) or is_blueprint_session(session_id):
            return stt.larger() or stt
    except Exception as err:  # noqa: BLE001 - an answer must not be lost over this
        logger.warning("[BuddyStt] larger model not used: %r", err)
    return stt
