"""Port of `server/services/alan/tts/types.ts`.

`stream` is the Python stand-in for a Node Readable: a binary file object or
an iterator of `bytes` chunks (see `stream_utils`).
"""
from __future__ import annotations

from typing import Any, Literal, TypedDict

# Hosted providers: 'cartesia' | 'openai'. Local providers: 'browser' (the
# client speaks `contentText` with speechSynthesis — no audio is generated
# server-side) and 'say' (macOS `say` → wav).
BuddyTtsProvider = Literal["cartesia", "openai", "browser", "say"]


class TtsStreamResult(TypedDict):
    stream: Any
    model: str
    voice: str
    contentType: str


class TtsSynthesisResult(TtsStreamResult):
    # The implementation that returned the stream, not the configured default.
    provider: str
