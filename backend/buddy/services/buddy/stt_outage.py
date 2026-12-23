"""Port of `server/services/alan/SttOutage.ts`.

Live-transcription (Cartesia STT) outage vocabulary.

The candidate's browser talks to the speech recogniser directly (hosted: a
Cartesia WebSocket; locally: the browser's SpeechRecognition), so a
transcription outage that happens AFTER the backend minted the access token
is invisible server-side unless the browser reports it. The browser does so
through the `stt_outage` proctoring event: `detail` carries the stage of the
outage popup the candidate saw and `reason` the failure class the browser
observed. This module is the single definition of both closed sets — the
route validation, the session service and the metrics counter all read
them from here, so a label can never be an arbitrary string.

Deliberately dependency-free: it is imported by the API schema module.
"""
from __future__ import annotations

from typing import Literal, Optional

# Outage popup stages the candidate UI reports, in the order they happen.
STT_OUTAGE_STAGES = (
    "attempt_1",
    "attempt_2",
    "terminal",
)
SttOutageStage = Literal["attempt_1", "attempt_2", "terminal"]

# Why the browser's live transcription stopped, as classified by the browser:
#   token_mint        POST /realtime_token failed (HTTP status or network)
#   token_invalid     the mint answered 200 without an access token
#   socket_error      the Cartesia WebSocket raised `error` (blocked, TLS, DNS)
#   socket_closed     Cartesia (or the network) closed a live socket
#   cartesia_error    Cartesia sent an `error` frame on an open socket
#   no_mic            no microphone stream / audio track was available
#   audio_unsupported the browser has no AudioContext / AudioWorklet
#   audio_capture     the capture graph could not be built (worklet load, …)
#   unknown           anything else, or a browser build that sent no reason
STT_OUTAGE_REASONS = (
    "token_mint",
    "token_invalid",
    "socket_error",
    "socket_closed",
    "cartesia_error",
    "no_mic",
    "audio_unsupported",
    "audio_capture",
    "unknown",
)
SttOutageReason = Literal[
    "token_mint",
    "token_invalid",
    "socket_error",
    "socket_closed",
    "cartesia_error",
    "no_mic",
    "audio_unsupported",
    "audio_capture",
    "unknown",
]


def _in_closed_set(values: tuple, value: object) -> bool:
    """`Array.prototype.includes(value ?? '')` over a string array — strict
    equality, so only an actual string can match (Python's `in` would let
    e.g. a str-Enum member through; none exist here, but keep it exact)."""
    return isinstance(value, str) and value in values


def normalize_stt_outage_stage(detail: Optional[str]) -> str:
    """Normalises the reported stage to the closed set (`unknown` otherwise)."""
    return detail if _in_closed_set(STT_OUTAGE_STAGES, detail) else "unknown"


def normalize_stt_outage_reason(reason: Optional[str]) -> str:
    """Normalises the reported reason to the closed set (`unknown` otherwise)."""
    return reason if _in_closed_set(STT_OUTAGE_REASONS, reason) else "unknown"


def stt_outage_lifecycle(stage: str) -> Optional[Literal["episode", "terminal"]]:
    """Which lifecycle (Mixpanel + `ve_alan_session_event_count`) event an
    outage stage maps to. `attempt_1` opens an episode and `terminal` closes
    one with the candidate told to come back later; `attempt_2` is audit-only
    so the episode count is "affected candidates", not "retries". A stage this
    build does not know is counted as an episode rather than dropped."""
    if stage == "terminal":
        return "terminal"
    if stage == "attempt_2":
        return None
    return "episode"
