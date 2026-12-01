"""Port of `server/services/alan/tts/streamUtils.ts`.

Python has no Node `Readable`; a "stream" here is either a binary file-like
object (has `.read`) or an iterable of `bytes` chunks.
"""
from __future__ import annotations

from typing import Any, Iterator

_CHUNK = 64 * 1024


def to_node_readable(body: Any) -> Iterator[bytes]:
    """Normalize an HTTP/SDK response body into an iterator of byte chunks."""
    if isinstance(body, (bytes, bytearray, memoryview)):
        data = bytes(body)

        def _single() -> Iterator[bytes]:
            yield data

        return _single()
    if body is not None and hasattr(body, "iter_bytes"):  # httpx / openai SDK responses
        return iter(body.iter_bytes())
    if body is not None and hasattr(body, "iter_content"):  # requests responses
        return iter(body.iter_content(chunk_size=_CHUNK))
    if body is not None and hasattr(body, "read"):
        def _reader() -> Iterator[bytes]:
            try:
                while True:
                    chunk = body.read(_CHUNK)
                    if not chunk:
                        return
                    yield chunk
            finally:
                close = getattr(body, "close", None)
                if callable(close):
                    close()

        return _reader()
    if body is not None and hasattr(body, "__iter__"):
        return iter(body)
    raise TypeError("TTS response body is neither a file-like object nor an iterable of bytes")


def stream_to_buffer(stream: Any) -> bytes:
    chunks = []
    for chunk in to_node_readable(stream):
        chunks.append(chunk if isinstance(chunk, (bytes, bytearray)) else bytes(chunk))
    return b"".join(chunks)
