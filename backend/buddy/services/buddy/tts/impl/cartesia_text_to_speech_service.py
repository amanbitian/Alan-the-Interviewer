"""Port of `server/services/alan/tts/impl/CartesiaTextToSpeechService.ts`.

Not available locally unless `CARTESIA_API_KEY` is configured (then it calls
Cartesia's `/tts/bytes` exactly like the hosted build).
"""
from __future__ import annotations

import logging
import os
import re
import time

from buddy.services.buddy.tts.stream_utils import to_node_readable
from buddy.services.buddy.tts.text_to_speech_service import TextToSpeechService, TtsNotAvailableError
from buddy.services.buddy.tts.types import TtsStreamResult

logger = logging.getLogger("buddy.tts.cartesia_text_to_speech_service")


class CartesiaTextToSpeechService(TextToSpeechService):
    provider = "cartesia"

    def __init__(self) -> None:
        self.base_url = os.environ.get("CARTESIA_BASE_URL", "https://api.cartesia.ai")
        self.api_key = os.environ.get("CARTESIA_API_KEY") or None
        self.api_version = os.environ.get("CARTESIA_API_VERSION", "2026-08-14")
        self.model_id = os.environ.get("BUDDY_CARTESIA_TTS_MODEL", "sonic-3.5")
        self.voice_id = os.environ.get("BUDDY_CARTESIA_TTS_VOICE_ID") or "a167e0f3-df7e-4d52-a9c3-f949145efdab"

    def synthesize_stream(self, text: str) -> TtsStreamResult:
        if not self.api_key:
            raise TtsNotAvailableError(
                "Cartesia TTS is not available locally unless CARTESIA_API_KEY is configured "
                "(use BUDDY_TTS_PROVIDER=browser or say)"
            )
        import httpx

        t_api = time.time()
        response = httpx.post(
            f"{re.sub(r'/$', '', self.base_url)}/tts/bytes",
            json={
                "model_id": self.model_id,
                "transcript": text,
                "language": "en",
                "voice": {"mode": "id", "id": self.voice_id},
                "output_format": {"container": "mp3", "sample_rate": 44100, "bit_rate": 128000},
            },
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Cartesia-Version": self.api_version,
                "Content-Type": "application/json",
            },
            timeout=15.0,
        )
        response.raise_for_status()

        logger.info(
            "[utterance-perf] tts.cartesia.synthesizeStream.headers %s",
            {
                "step": "tts.cartesia.synthesizeStream.headers",
                "apiMs": int((time.time() - t_api) * 1000),
                "model": self.model_id,
                "voice": self.voice_id,
                "textLen": len(text),
            },
        )
        return {
            "stream": to_node_readable(response.content),
            "model": self.model_id,
            "voice": self.voice_id,
            "contentType": "audio/mpeg",
        }
