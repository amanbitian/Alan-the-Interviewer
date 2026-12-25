"""Local-only TTS provider "clone" (no TS equivalent): Buddy speaks in the
active recorded voice, made by the local voice server (voice/server.py).

Chosen automatically when a voice profile is active and BUDDY_TTS_PROVIDER is
the default `browser` (or explicitly with BUDDY_TTS_PROVIDER=clone). The turn
carries the signed `/tts` URL; the audio is made when the room asks for it.
Names like "nginx" are written the way they are said just before the voice gets the
text (coach/pronounce.py); the turn itself keeps the normal spelling.
There is no hosted fallback: on any failure the `/tts` route answers 204 and
the room speaks the text with the browser voice (`playTurn`).
"""
from __future__ import annotations

import logging

from buddy.services.buddy import voice_clone
from buddy.services.buddy.coach.pronounce import spoken
from buddy.services.buddy.tts.text_to_speech_service import TextToSpeechService, TtsNotAvailableError
from buddy.services.buddy.tts.types import TtsStreamResult, TtsSynthesisResult

logger = logging.getLogger("buddy.tts.clone")


class CloneTextToSpeechService(TextToSpeechService):
    provider = "clone"
    # The /tts route streams this provider's audio sentence by sentence.
    streams_audio = True

    def open_stream(self, text: str):
        """(sample rate, PCM chunk iterator) in the active voice; raises when it cannot speak."""
        active = voice_clone.active_profile()
        if not active:
            raise TtsNotAvailableError("no active cloned voice")
        return voice_clone.open_stream(active["id"], spoken(text))

    @property
    def generates_audio(self) -> bool:  # type: ignore[override]
        # Only when a voice is active and the voice server has its model loaded;
        # otherwise the turn carries no audio URL and the browser voice speaks.
        active = voice_clone.active_profile()
        return active is not None and bool(voice_clone.engine_health_for(active["id"]).get("ready"))

    def synthesize_stream(self, text: str) -> TtsStreamResult:
        active = voice_clone.active_profile()
        if not active:
            raise TtsNotAvailableError("no active cloned voice")
        audio, timing = voice_clone.synthesize(active["id"], spoken(text))
        logger.info("[BuddyTts] cloned voice %s", {"voice": active["name"], "chars": len(text), **timing})
        return {"stream": [audio], "model": active.get("engine") or "chatterbox", "voice": active["name"], "contentType": "audio/wav"}

    def synthesize_stream_with_fallback(self, text: str) -> TtsSynthesisResult:
        # No hosted provider to fall back to: the caller turns a failure into the
        # browser voice.
        return {**self.synthesize_stream(text), "provider": self.provider}  # type: ignore[typeddict-item]
