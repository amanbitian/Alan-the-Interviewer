"""Local addition — VoiceStudio as a second engine for Buddy's cloned voice.

VoiceStudio (github.com/debpalash/VoiceStudio, AGPL-3.0) runs beside Buddy in
Docker on http://127.0.0.1:3900. Buddy uses two of its endpoints:

    POST /profiles                    clone a voice: the recording plus its transcript
                                      (`ref_text`; Buddy's recordings all read the guide,
                                      so the transcript is exact) → profile id
    POST /v1/audio/speech             speak text in a voice (OpenAI-compatible);
                                      `stream_format: "audio"` + `response_format:
                                      "pcm"` streams 24 kHz 16-bit mono as it is made
    DELETE /profiles/{id}             remove the voice
(The release build, 0.5.8, has no ElevenLabs-style routes; these are its own.)

The engine (model) is BUDDY_VOICESTUDIO_MODEL, default `voxcpm2` (OpenBMB
VoxCPM2: Apache-2.0 weights, commercial use allowed). The API key is
BUDDY_VOICESTUDIO_KEY, or the first line of BUDDY_VOICESTUDIO_KEY_FILE — Docker's
network makes Buddy look non-local to VoiceStudio, so every call carries it.
The URL is on this computer, so the strict offline guard allows it.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Iterator, Optional

import httpx

RATE = 24_000
_health_cache: dict[str, Any] = {"at": 0.0, "value": None}


def base_url() -> str:
    return (os.environ.get("BUDDY_VOICESTUDIO_URL") or "http://127.0.0.1:3900").rstrip("/")


def model() -> str:
    return os.environ.get("BUDDY_VOICESTUDIO_MODEL") or "voxcpm2"


def api_key() -> Optional[str]:
    key = (os.environ.get("BUDDY_VOICESTUDIO_KEY") or "").strip()
    if key:
        return key
    path = os.environ.get("BUDDY_VOICESTUDIO_KEY_FILE")
    if path and Path(path).is_file():
        return Path(path).read_text(encoding="utf-8").strip().splitlines()[0].strip() or None
    return None


def _client(timeout: float) -> httpx.Client:
    key = api_key()
    headers = {"Authorization": f"Bearer {key}", "xi-api-key": key} if key else {}
    return httpx.Client(base_url=base_url(), timeout=timeout, headers=headers, trust_env=False)


def health(max_age_s: float = 10.0) -> dict[str, Any]:
    """{"reachable", "ready", "engine", "model", "url", "error"?} (cached briefly)."""
    now = time.time()
    if _health_cache["value"] is not None and now - _health_cache["at"] < max_age_s:
        return _health_cache["value"]
    value: dict[str, Any] = {"engine": "voicestudio", "model": model(), "url": base_url(), "keySet": bool(api_key())}
    try:
        with _client(3.0) as c:
            r = c.get("/system/info")
            r.raise_for_status()
            value.update(reachable=True, ready=True)
    except Exception as err:  # noqa: BLE001
        value.update(reachable=False, ready=False, error=f"VoiceStudio not reachable at {base_url()}: {err}")
    _health_cache.update(at=now, value=value)
    return value


def add_voice(name: str, wav: bytes, transcript: str = "") -> str:
    """Clone a voice from one WAV recording (and what it says); returns VoiceStudio's profile id."""
    with _client(300) as c:
        r = c.post("/profiles",
                   data={"name": name[:80], "ref_text": transcript, "kind": "clone", "language": "en",
                         "engine": model()},
                   files={"ref_audio": ("reference.wav", wav, "audio/wav")})
        r.raise_for_status()
        body = r.json() or {}
        voice_id = body.get("id") or (body.get("profile") or {}).get("id") or body.get("voice_id")
    if not voice_id:
        raise RuntimeError("VoiceStudio did not return a voice_id")
    return str(voice_id)


def delete_voice(voice_id: str) -> None:
    with _client(30) as c:
        c.delete(f"/profiles/{voice_id}")


def _speed(tone: Optional[dict[str, Any]]) -> float:
    """Buddy's pace (cfgWeight 0.2 slower … 0.8 brisker) → speaking speed 0.85 … 1.15."""
    pace = float((tone or {}).get("cfgWeight", 0.5))
    return round(max(0.85, min(1.15, 1.0 + (pace - 0.5) * 0.5)), 2)


def speech(voice_id: str, text: str, tone: Optional[dict[str, Any]] = None, timeout: float = 300.0) -> bytes:
    """The whole clip as WAV bytes."""
    body = {"model": model(), "voice": voice_id, "input": text, "response_format": "wav", "speed": _speed(tone)}
    with _client(timeout) as c:
        r = c.post("/v1/audio/speech", json=body)
        r.raise_for_status()
        return r.content


def open_stream(voice_id: str, text: str, tone: Optional[dict[str, Any]] = None,
                timeout: float = 300.0) -> tuple[int, Iterator[bytes]]:
    """(sample rate, raw 16-bit PCM chunks as each sentence is made). Raises
    before any audio when VoiceStudio cannot speak, so the caller can fall back."""
    body = {"model": model(), "voice": voice_id, "input": text, "response_format": "pcm",
            "stream_format": "audio", "speed": _speed(tone)}
    client = _client(timeout)
    try:
        response = client.send(client.build_request("POST", "/v1/audio/speech", json=body), stream=True)
        if response.status_code >= 400:
            response.read()
            response.raise_for_status()
    except Exception:
        client.close()
        raise

    def chunks() -> Iterator[bytes]:
        carry = b""
        try:
            for chunk in response.iter_bytes():
                data = carry + chunk
                cut = len(data) - (len(data) % 2)            # whole 16-bit samples only
                carry = data[cut:]
                if cut:
                    yield data[:cut]
        finally:
            response.close()
            client.close()

    return RATE, chunks()
