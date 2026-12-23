"""Port of `server/services/alan/tts/TextToSpeechService.ts`.

Provider-agnostic Buddy TTS facade. The implementation is selected via
`BUDDY_TTS_PROVIDER` (`properties.speech.tts_provider`):

* ``browser`` (local default) — no server audio; the client speaks the turn's
  `contentText` with speechSynthesis.
* ``say``     — macOS `say` → wav file.
* ``cartesia`` / ``openai`` — the hosted providers; only usable when an API
  key is configured, otherwise they raise a clear "not available locally"
  error.

`Container.get(TextToSpeechService)` returns the configured implementation
(the TS `@Service({ factory })`).
"""
from __future__ import annotations

import logging
import time
from typing import Optional

from buddy.config import get_properties
from buddy.container import Container
from buddy.metrics import record_media_failure
from buddy.services.buddy.tts.stream_utils import stream_to_buffer
from buddy.services.buddy.tts.types import TtsStreamResult, TtsSynthesisResult

logger = logging.getLogger("buddy.tts.text_to_speech_service")

_EXTENSION_BY_CONTENT_TYPE = {
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
}


class TtsNotAvailableError(Exception):
    """A TTS provider cannot run in this (local) environment."""


def resolve_text_to_speech_service(provider_override: Optional[str] = None) -> "TextToSpeechService":
    provider = provider_override if provider_override is not None else get_properties().speech.tts_provider

    # Local addition: a recorded voice made active on the Voice page replaces the
    # default browser voice (voice_clone.py); BUDDY_TTS_PROVIDER=clone asks for it
    # explicitly. Other configured providers are left alone.
    if provider == "clone" or (provider == "browser" and provider_override is None):
        from buddy.services.buddy import voice_clone

        if provider == "clone" or voice_clone.active_profile() is not None:
            from buddy.services.buddy.tts.impl.clone_text_to_speech_service import CloneTextToSpeechService

            return Container.get(CloneTextToSpeechService)

    # Lazy imports avoid a circular import: impls subclass this class and
    # would otherwise load before TextToSpeechService is defined.
    if provider == "browser":
        from buddy.services.buddy.tts.impl.browser_text_to_speech_service import BrowserTextToSpeechService

        return Container.get(BrowserTextToSpeechService)
    if provider == "say":
        from buddy.services.buddy.tts.impl.say_text_to_speech_service import SayTextToSpeechService

        return Container.get(SayTextToSpeechService)
    if provider == "openai":
        from buddy.services.buddy.tts.impl.open_ai_text_to_speech_service import OpenAiTextToSpeechService

        return Container.get(OpenAiTextToSpeechService)
    if provider == "cartesia":
        from buddy.services.buddy.tts.impl.cartesia_text_to_speech_service import CartesiaTextToSpeechService

        return Container.get(CartesiaTextToSpeechService)

    # Hosted build falls back to cartesia; locally the safe default is the
    # browser voice (no key needed).
    logger.warning("[BuddyTts] unknown BUDDY_TTS_PROVIDER; falling back to browser %s", {"provider": provider})
    from buddy.services.buddy.tts.impl.browser_text_to_speech_service import BrowserTextToSpeechService

    return Container.get(BrowserTextToSpeechService)


class TextToSpeechService:
    """Abstract facade. Subclasses set `provider` and implement `synthesize_stream`."""

    # Provider id resolved at runtime (for health probes / logging).
    provider: str = "browser"
    # False only for the browser provider: no server-side audio exists.
    generates_audio: bool = True

    def __new__(cls, *args, **kwargs):  # noqa: D401 - factory, like the TS @Service({ factory })
        if cls is TextToSpeechService:
            return resolve_text_to_speech_service()
        return super().__new__(cls)

    def synthesize_stream(self, text: str) -> TtsStreamResult:  # pragma: no cover - abstract
        raise NotImplementedError

    def synthesize_stream_with_fallback(self, text: str) -> TtsSynthesisResult:
        """Generate audio with the configured provider and retry with the other
        provider if the configured provider cannot produce a stream. The
        returned provider is always taken from the implementation that
        succeeded, so callers can persist the actual provider used for the turn.

        A provider stream error after headers have been returned cannot be
        replaced without corrupting an already-started HTTP response; this
        fallback covers provider/API failures during stream acquisition."""
        try:
            result = self.synthesize_stream(text)
            return {**result, "provider": self.provider}  # type: ignore[typeddict-item]
        except Exception as primary_error:  # noqa: BLE001
            fallback_provider = "openai" if self.provider == "cartesia" else "cartesia"
            logger.warning(
                "[BuddyTts] primary provider failed; trying fallback provider %s",
                {"provider": self.provider, "fallbackProvider": fallback_provider, "error": str(primary_error)},
            )
            record_media_failure(component="tts", stage="primary", provider=self.provider)
            fallback = resolve_text_to_speech_service(fallback_provider)
            try:
                result = fallback.synthesize_stream(text)
                return {**result, "provider": fallback.provider}  # type: ignore[typeddict-item]
            except Exception:
                # Both providers down: the candidate hears nothing for this turn
                # (locally the client then speaks the text itself).
                record_media_failure(component="tts", stage="fallback", provider=fallback.provider)
                raise

    def synthesize(self, text: str) -> bytes:
        result = self.synthesize_stream(text)
        return stream_to_buffer(result["stream"])

    # ── local helper (no TS method; the TS streaming /tts route did this) ────

    def synthesize_turn_audio(self, session_id: str, turn_id: str, text: str) -> Optional[dict]:
        """Synthesizes an interviewer turn to `media_dir/<sessionId>/tts/<turnId>.<ext>`
        (cached: an existing file is reused) and returns
        `{url, gcsPath, provider, model, voice, contentType, ttsDurationMs, cached}`.
        Returns None for the browser provider (no server audio)."""
        if not self.generates_audio:
            return None
        from buddy.services.buddy.media_service import MediaService

        media = Container.get(MediaService)
        for ext in ("wav", "mp3"):
            path = f"{session_id}/tts/{turn_id}.{ext}"
            if media.exists(path):
                return {
                    "url": media.signed_url_for(path),
                    "gcsPath": path,
                    "provider": self.provider,
                    "model": None,
                    "voice": None,
                    "contentType": "audio/wav" if ext == "wav" else "audio/mpeg",
                    "ttsDurationMs": None,
                    "cached": True,
                }

        t_start = time.time()
        result = self.synthesize_stream_with_fallback(text)
        ext = _EXTENSION_BY_CONTENT_TYPE.get(result["contentType"], "mp3")
        path = f"{session_id}/tts/{turn_id}.{ext}"
        media.upload_stream(path, result["stream"], result["contentType"])
        return {
            "url": media.signed_url_for(path),
            "gcsPath": path,
            "provider": result["provider"],
            "model": result["model"],
            "voice": result["voice"],
            "contentType": result["contentType"],
            "ttsDurationMs": int((time.time() - t_start) * 1000),
            "cached": False,
        }
