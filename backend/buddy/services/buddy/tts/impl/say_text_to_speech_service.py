"""Local-only TTS provider "say" (no TS equivalent): macOS `say` → wav.

`say -v <voice> -o out.aiff -f text.txt` then
`afconvert -f WAVE -d LEI16 out.aiff out.wav`. The text goes through a file
(`-f`) so a turn starting with "-" can never be read as a flag.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from typing import Iterator

from buddy.config import get_properties
from buddy.services.buddy.tts.text_to_speech_service import TextToSpeechService, TtsNotAvailableError
from buddy.services.buddy.tts.types import TtsStreamResult

logger = logging.getLogger("buddy.tts.say_text_to_speech_service")

_TIMEOUT_SECONDS = 60


class SayTextToSpeechService(TextToSpeechService):
    provider = "say"

    def __init__(self) -> None:
        self.voice = get_properties().speech.tts_voice

    @staticmethod
    def is_available() -> bool:
        return shutil.which("say") is not None and shutil.which("afconvert") is not None

    def synthesize_to_file(self, text: str, target_wav: str) -> None:
        if not self.is_available():
            raise TtsNotAvailableError("BUDDY_TTS_PROVIDER=say requires macOS `say` and `afconvert`")
        with tempfile.TemporaryDirectory(prefix="buddy-say-") as tmp:
            text_file = os.path.join(tmp, "text.txt")
            aiff = os.path.join(tmp, "out.aiff")
            with open(text_file, "w", encoding="utf-8") as fh:
                fh.write(text)
            cmd = ["say", "-o", aiff, "-f", text_file]
            if self.voice:
                cmd[1:1] = ["-v", self.voice]
            subprocess.run(cmd, check=True, capture_output=True, timeout=_TIMEOUT_SECONDS)
            subprocess.run(
                ["afconvert", "-f", "WAVE", "-d", "LEI16", aiff, target_wav],
                check=True,
                capture_output=True,
                timeout=_TIMEOUT_SECONDS,
            )

    def synthesize_stream(self, text: str) -> TtsStreamResult:
        t_api = time.time()
        fd, wav = tempfile.mkstemp(prefix="buddy-say-", suffix=".wav")
        os.close(fd)
        try:
            self.synthesize_to_file(text, wav)
        except Exception:
            os.unlink(wav)
            raise
        logger.info(
            "[utterance-perf] tts.say.synthesizeStream.headers %s",
            {
                "step": "tts.say.synthesizeStream.headers",
                "apiMs": int((time.time() - t_api) * 1000),
                "model": "macos-say",
                "voice": self.voice,
                "textLen": len(text),
            },
        )

        def _stream() -> Iterator[bytes]:
            try:
                with open(wav, "rb") as fh:
                    while True:
                        chunk = fh.read(64 * 1024)
                        if not chunk:
                            return
                        yield chunk
            finally:
                try:
                    os.unlink(wav)
                except OSError:
                    pass

        return {"stream": _stream(), "model": "macos-say", "voice": self.voice or "", "contentType": "audio/wav"}
