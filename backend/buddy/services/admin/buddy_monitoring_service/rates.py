"""Port of `server/services/admin/AlanMonitoringService/rates.ts`.

Cost rate constants for the Buddy monitoring page. All rates are USD.

Sources (verified 2026-06-24):
  - OpenAI per-token rates  → https://openai.com/api/pricing
  - OpenAI TTS / Whisper    → https://openai.com/api/pricing
  - Cloudflare RealtimeKit  → contracted rate (per Turing agreement)

There is no public per-model rates API. When OpenAI/Anthropic publish a
pricing change, update this file and redeploy. As a runtime sanity check:
BuddyMonitoringService.get_overview totals can be compared against the OpenAI
org-level /v1/organization/costs endpoint (admin-key scoped) weekly; drift
>10% means these constants are stale.

(Locally every brain call runs on an OpenAI-compatible local model, so these
rates are an *estimate of what the hosted build would have cost*; unknown
model names fall through to the gpt-5.4 rates, same as the hosted SQL.)
"""
from __future__ import annotations

# OpenAI per-million-token rates
OPENAI_RATES: dict[str, dict[str, float]] = {
    "gpt-5.4": {
        "inputPerM": 2.5,
        "cachedInputPerM": 0.25,
        "outputPerM": 15,
    },
    "gpt-5.4-mini": {
        "inputPerM": 0.75,
        "cachedInputPerM": 0.075,
        "outputPerM": 4.5,
    },
    "gpt-4o": {
        "inputPerM": 2.5,
        "cachedInputPerM": 1.25,
        "outputPerM": 10,
    },
    "gpt-4o-mini": {
        "inputPerM": 0.15,
        "cachedInputPerM": 0.075,
        "outputPerM": 0.6,
    },
}

# Default brain rate used when model is unknown (treated as gpt-5.4 for safety)
DEFAULT_BRAIN_RATE = OPENAI_RATES["gpt-5.4"]

# STT (gpt-4o-transcribe): audio input billed in tokens. 6000 tokens / minute of audio.
STT_RATES = {
    "audioInputPerM": 2.5,
    "textOutputPerM": 10,
    "tokensPerMinute": 6000,
}

# TTS (tts-1): $15 per million characters synthesized
TTS_RATES = {
    "perMillionChars": 15,
}

# Cloudflare RealtimeKit
RTK_RATES = {
    "videoPerMinute": 0.004,
    # Recording bills at 2x video minutes
    "recordingPerMinuteMultiplier": 0.01,
    "recordingDurationMultiplier": 2,
}
