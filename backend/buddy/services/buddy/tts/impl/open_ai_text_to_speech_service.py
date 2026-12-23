"""Port of `server/services/alan/tts/impl/OpenAiTextToSpeechService.ts`.

Not available locally unless `OPENAI_BUDDY_API_KEY` is configured (then it
calls `/audio/speech` on `BUDDY_OPENAI_TTS_BASE_URL`, default the OpenAI API).
"""
from __future__ import annotations

import logging
import os
import time

from buddy.config import get_properties
from buddy.services.buddy.tts.stream_utils import to_node_readable
from buddy.services.buddy.tts.text_to_speech_service import TextToSpeechService, TtsNotAvailableError
from buddy.services.buddy.tts.types import TtsStreamResult

logger = logging.getLogger("buddy.tts.open_ai_text_to_speech_service")

# 'alloy' | 'echo' | 'fable' | 'onyx' | 'nova' | 'shimmer'
OpenAiTtsVoice = str


class OpenAiTextToSpeechService(TextToSpeechService):
    provider = "openai"

    def __init__(self) -> None:
        self.api_key = get_properties().llm.openai_api_key
        self.base_url = os.environ.get("BUDDY_OPENAI_TTS_BASE_URL") or "https://api.openai.com/v1"
        self.voice = os.environ.get("BUDDY_OPENAI_TTS_VOICE") or "nova"
        self.model = os.environ.get("BUDDY_OPENAI_MODEL_TTS") or "tts-1"

    def synthesize_stream(self, text: str) -> TtsStreamResult:
        if not self.api_key:
            raise TtsNotAvailableError(
                "OpenAI TTS is not available locally unless OPENAI_BUDDY_API_KEY is configured "
                "(use BUDDY_TTS_PROVIDER=browser or say)"
            )
        import httpx

        t_api = time.time()
        last_err: Exception | None = None
        # maxRetries: 2 in the TS SDK call → up to 3 attempts.
        for _attempt in range(3):
            try:
                response = httpx.post(
                    f"{self.base_url.rstrip('/')}/audio/speech",
                    json={"model": self.model, "voice": self.voice, "input": text, "response_format": "mp3"},
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=15.0,
                )
                response.raise_for_status()
                break
            except Exception as err:  # noqa: BLE001
                last_err = err
        else:
            raise last_err  # type: ignore[misc]

        logger.info(
            "[utterance-perf] tts.openai.synthesizeStream.headers %s",
            {
                "step": "tts.openai.synthesizeStream.headers",
                "apiMs": int((time.time() - t_api) * 1000),
                "model": self.model,
                "voice": self.voice,
                "textLen": len(text),
            },
        )
        return {
            "stream": to_node_readable(response.content),
            "model": self.model,
            "voice": self.voice,
            "contentType": "audio/mpeg",
        }
