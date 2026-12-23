"""Local-only TTS provider "browser" (no TS equivalent).

The candidate's browser speaks the interviewer turn's `contentText` with
`speechSynthesis`, so the server generates no audio: `ttsAudioUrl` is None
on every turn view and the `/tts` endpoint answers 204.
"""
from __future__ import annotations

from buddy.services.buddy.tts.text_to_speech_service import TextToSpeechService, TtsNotAvailableError
from buddy.services.buddy.tts.types import TtsStreamResult


class BrowserTextToSpeechService(TextToSpeechService):
    provider = "browser"
    generates_audio = False

    def synthesize_stream(self, text: str) -> TtsStreamResult:
        raise TtsNotAvailableError(
            "BUDDY_TTS_PROVIDER=browser: audio is synthesized by the client (speechSynthesis), not the server"
        )
