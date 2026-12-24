"""Port of `server/services/alan/RealtimeTokenService.ts`.

Hosted build: mints short-lived Cartesia access tokens for the browser to open
a direct WebSocket connection to Ink 2's automatic turn-detection STT
endpoint. Local build: there is no Cartesia. `mint_token` returns the local
STT configuration with the same response keys as
`PostBuddyRealtimeTokenResponse` (`accessToken`, `expiresAt`, `model`,
`sampleRate`, `encoding`, `apiVersion`, `turnDetection`, `continuation`) plus
`provider`: "browser" (the browser's SpeechRecognition produces the
transcript) or "whisper" (the server transcribes the uploaded utterance audio
with faster-whisper; the browser transcript is only a fallback).

The response also carries the turn-detection thresholds the browser should
end answers with, so "how eagerly does Buddy decide the candidate finished"
is resolved once, here, rather than once per surface. The code default is
`BUDDY_CARTESIA_TURN_DETECTION`; the GrowthBook flag
`alan_cartesia_turn_detection` is replaced locally by the `BUDDY_TURN_DETECTION`
(JSON or profile name) / `BUDDY_TURN_PROFILE` env vars, and the flag
`alan_answer_continuation` by `BUDDY_ANSWER_CONTINUATION` (kill switch).

Mint retry / audit / metrics (upstream Nov 2026). Hosted, `mintToken` wraps
the Cartesia `POST /access-token` call — the one network hop on the
live-transcription path — in `postAccessToken`: one quick retry on a
transient failure (no response / 5xx / 429, see `stt_token_retry.py`), a
per-session audit trail (`session.stt_token_mint_retried` /
`session.stt_token_mint_failed`, actor `system`), the
`stt_token_mint` duration metric by outcome and
`media_failure_count{component="stt_token", stage="mint"}` on a final failure.
The local build makes NO network call here: the "access token" is an opaque
id generated in-process (`_request_access_token`), so in practice there is
nothing that can fail transiently and nothing to retry. The whole
retry / audit / metric structure is nevertheless ported around that issuing
step, unchanged, so (a) the success metric and the `attempts` field of the
`[BuddySttToken]` log line exist locally too, and (b) a network-backed issuer
dropped into `_request_access_token` gets exactly the hosted behaviour — the
unit tests exercise it by making that one method fail. Not applicable locally
and therefore not ported: the pooled keep-alive `https.Agent`, the 5 s axios
timeout and the `CARTESIA_API_KEY is required` guard.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any, Optional

from buddy.config import get_properties
from buddy.container import Container
from buddy.metrics import record_media_failure, record_stt_token_mint
from buddy.services.buddy.constants import BUDDY_CARTESIA_TURN_DETECTION
from buddy.services.buddy.speech_to_text_service import SpeechToTextService
from buddy.services.buddy.early_transcript import early_transcript_enabled
from buddy.services.buddy.stt_token_retry import (
    STT_TOKEN_MINT_ATTEMPTS,
    STT_TOKEN_MINT_RETRY_DELAY_MS,
    is_transient_stt_token_mint_error,
    stt_token_mint_error_status,
)
from buddy.services.buddy import design_interview
from buddy.services.buddy.blueprint import live as blueprint_live
from buddy.services.buddy.turn_detection import resolve_buddy_cartesia_turn_detection

logger = logging.getLogger("buddy.realtime_token_service")

# GrowthBook flag names, kept for log parity with the hosted build.
BUDDY_CARTESIA_TURN_DETECTION_FLAG = "alan_cartesia_turn_detection"
BUDDY_ANSWER_CONTINUATION_FLAG = "alan_answer_continuation"

_ACCESS_TOKEN_TTL_SECONDS = 60
_LOCAL_SAMPLE_RATE = 16000

# Audit-log actions written for the per-session mint trail.
STT_TOKEN_MINT_RETRIED_ACTION = "session.stt_token_mint_retried"
STT_TOKEN_MINT_FAILED_ACTION = "session.stt_token_mint_failed"


def _now_ms() -> int:
    return int(time.time() * 1000)


def _err_field(err: Any, name: str) -> Any:
    """`err?.[name]` for an exception object or a JSON-shaped error dict."""
    if err is None:
        return None
    if isinstance(err, dict):
        return err.get(name)
    return getattr(err, name, None)


def _err_message(err: Any) -> Optional[str]:
    """`(err as Error).message` — an exception's text; a dict's `message`."""
    if isinstance(err, dict):
        return err.get("message")
    if isinstance(err, BaseException):
        return str(err)
    return _err_field(err, "message")


def _local_turn_detection_flag_value() -> Any:
    """Local stand-in for `getJsonFlagForUser(alan_cartesia_turn_detection)`.
    `BUDDY_TURN_DETECTION` wins (JSON object or profile name); otherwise an
    explicitly set `BUDDY_TURN_PROFILE`; otherwise "not served" (None)."""
    raw = os.environ.get("BUDDY_TURN_DETECTION")
    if raw not in (None, ""):
        return raw
    raw = os.environ.get("BUDDY_TURN_PROFILE")
    if raw not in (None, ""):
        return raw
    return None


def _browser_recognition(stt: Any) -> bool:
    """Whether the browser may run its own recognizer. Never fails the mint:
    this path opens the candidate's answer window."""
    try:
        check = getattr(stt, "browser_recognition_allowed", None)
        return True if check is None else bool(check())
    except Exception:  # noqa: BLE001
        return True


def _thinking_filler() -> dict:
    """Local addition: a short spoken "Mm-hm." while Buddy's reply is still
    being written, on the general and domain tracks (the technical track has
    its own). `BUDDY_THINKING_FILLER=false` turns it off;
    `BUDDY_THINKING_FILLER_MS` sets how slow a reply must be (default 1800)."""
    raw = (os.environ.get("BUDDY_THINKING_FILLER") or "").strip().lower()
    enabled = raw not in ("0", "false", "no", "off")
    try:
        after_ms = int(os.environ.get("BUDDY_THINKING_FILLER_MS") or 1800)
    except ValueError:
        after_ms = 1800
    # Local addition: the instant acknowledgement ("Okay." as soon as an answer
    # clearly ends, instead of only after a slow reply). BUDDY_INSTANT_ACK=false
    # turns it off.
    instant = (os.environ.get("BUDDY_INSTANT_ACK") or "true").strip().lower() not in ("0", "false", "no", "off")
    return {"enabled": enabled, "afterMs": max(600, min(after_ms, 10_000)), "instant": instant, "instantAfterMs": 150}


def _endpointing(early: bool = False) -> dict:
    """Local addition: the pause-aware end of turn (frontend lib/endOfTurn.ts).
    `BUDDY_ADAPTIVE_ENDPOINTING=false` keeps the original single wait; the three
    waits are settable (milliseconds)."""
    def ms(name: str, default: int) -> int:
        try:
            return max(400, min(int(os.environ.get(name) or default), 6000))
        except ValueError:
            return default

    on = (os.environ.get("BUDDY_ADAPTIVE_ENDPOINTING") or "true").strip().lower() not in ("0", "false", "no", "off")
    return {"adaptive": on, "completeQuietMs": ms("BUDDY_END_COMPLETE_MS", 900),
            "trailingQuietMs": ms("BUDDY_END_TRAILING_MS", 2200), "micOnlyQuietMs": ms("BUDDY_END_MIC_ONLY_MS", 1700),
            # Transcribed by this server during the pause (early_transcript.py).
            "earlyTranscript": on and early, "transcribedQuietMs": ms("BUDDY_END_TRANSCRIBED_MS", 1200)}


class RealtimeTokenService:
    def __init__(self) -> None:
        self.properties = get_properties()

    def _resolve_turn_detection(self, session_id: str, user_id: Optional[int], fallback: dict) -> dict:
        """Reads the turn-detection override, falling back to the compiled-in
        profile.

        Nothing here may throw: this runs on the path that opens a candidate's
        answer window, so a config problem or a malformed value must degrade
        to the code default rather than fail the mint and leave the candidate
        with no microphone."""
        if not user_id:
            return {**fallback, "source": "code"}

        try:
            flag_value = _local_turn_detection_flag_value()
            resolved = resolve_buddy_cartesia_turn_detection(flag_value, fallback)
            turn_detection = resolved["turnDetection"]
            rejection = resolved.get("rejection")
            if rejection:
                # Loud on purpose: the flag looks set but is doing nothing,
                # which otherwise reads as "we tried the new values and they
                # did not help".
                logger.warning(
                    "[BuddySttToken] ignoring %s — %s %s",
                    BUDDY_CARTESIA_TURN_DETECTION_FLAG,
                    rejection,
                    {
                        "sessionId": session_id,
                        "userId": user_id,
                        "flagValue": flag_value,
                        "rejection": rejection,
                        "turnDetection": turn_detection,
                    },
                )
            return turn_detection
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "[BuddySttToken] could not read %s; using the code default %s",
                BUDDY_CARTESIA_TURN_DETECTION_FLAG,
                {"sessionId": session_id, "userId": user_id, "message": str(error)},
            )
            return {**fallback, "source": "code"}

    def _resolve_continuation(self, session_id: str, user_id: Optional[int]) -> dict:
        """Answer-continuation switch for the browser: keep listening after the
        recogniser's end-of-turn and, if the candidate resumes while Buddy is
        still thinking, re-submit the whole answer instead of letting Buddy talk
        over them. Shipped ON; the flag is a kill switch. Nothing here may
        throw — a config problem must not change interview behaviour."""
        if not user_id:
            return {"enabled": True}
        try:
            raw = os.environ.get("BUDDY_ANSWER_CONTINUATION")
            enabled: Any = None if raw in (None, "") else raw.strip().lower() not in ("0", "false", "no", "off")
            return {"enabled": enabled is not False}
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "[BuddySttToken] could not read %s; continuation stays enabled %s",
                BUDDY_ANSWER_CONTINUATION_FLAG,
                {"sessionId": session_id, "userId": user_id, "message": str(error)},
            )
            return {"enabled": True}

    def mint_token(self, session_id: str, user_id: Optional[int] = None) -> dict:
        stt = Container.get(SpeechToTextService)
        provider = stt.provider()
        turn_detection = self._resolve_turn_detection(session_id, user_id, BUDDY_CARTESIA_TURN_DETECTION)
        continuation = self._resolve_continuation(session_id, user_id)
        access_token_ttl_seconds = max(10, min(_ACCESS_TOKEN_TTL_SECONDS, 300))

        model = (
            f"faster-whisper:{self.properties.speech.whisper_model}"
            if provider == "whisper"
            else "browser-speech-recognition"
        )

        t_start = _now_ms()
        progress = {"attempts": 0}
        try:
            response = self._post_access_token(
                session_id,
                {"provider": provider, "accessTokenTtlSeconds": access_token_ttl_seconds},
                progress,
            )
            latency_ms = _now_ms() - t_start
            record_stt_token_mint(latencyMs=latency_ms, outcome="success")
            # The whole effective STT configuration for this session, in one
            # line. Grep `[BuddySttToken]` + the sessionId to answer "what was
            # this interview actually running with" when reviewing a "Buddy cut
            # me off" report — `turnDetection.source` says whether the numbers
            # came from the override or the code default.
            #
            # Never add the access token here — hosted it is a live credential.
            logger.info(
                "[BuddySttToken] minted local STT config %s",
                {
                    "sessionId": session_id,
                    "provider": provider,
                    "model": model,
                    "apiVersion": "local",
                    "encoding": "pcm_s16le",
                    "sampleRate": _LOCAL_SAMPLE_RATE,
                    "latencyMs": latency_ms,
                    "attempts": progress["attempts"],
                    "expiresInSeconds": access_token_ttl_seconds,
                    "turnDetection": turn_detection,
                    "continuation": continuation,
                },
            )
            minted = {
                # No credential exists locally; an opaque per-mint id keeps the
                # DTO's required string populated.
                "accessToken": response["data"]["token"],
                "expiresAt": int(time.time()) + access_token_ttl_seconds,
                "model": model,
                "sampleRate": _LOCAL_SAMPLE_RATE,
                "encoding": "pcm_s16le",
                "apiVersion": "local",
                "turnDetection": turn_detection,
                "continuation": continuation,
                "provider": provider,
            }
            if self.properties.improved:
                # Local additions; production mode keeps the hosted contract.
                minted["browserRecognition"] = _browser_recognition(stt)
                minted["thinkingFiller"] = _thinking_filler()
                # Local addition: the fillers in Buddy's recorded voice, when one is active.
                try:
                    from buddy.services.buddy.voice_clone import filler_clip_urls

                    clips = filler_clip_urls()
                except Exception:  # noqa: BLE001 - the browser voice speaks the fillers instead
                    clips = {}
                if clips:
                    minted["thinkingFiller"]["clips"] = clips
                minted["endpointing"] = _endpointing(early_transcript_enabled(stt))
                if design_interview.is_design_session(session_id):
                    minted["endpointing"] = design_interview.patient_endpointing(minted["endpointing"])
                elif blueprint_live.needs_patience(session_id):
                    minted["endpointing"] = design_interview.patient_endpointing(minted["endpointing"])
            return minted
        except Exception as err:  # noqa: BLE001 - reported, then re-raised unchanged
            latency_ms = _now_ms() - t_start
            status = stt_token_mint_error_status(err)
            logger.error(
                "[BuddySttToken] failed to mint the STT access token %s",
                {
                    "sessionId": session_id,
                    "status": status,
                    "body": _err_field(_err_field(err, "response"), "data"),
                    "message": _err_message(err),
                    "attempts": progress["attempts"],
                    "latencyMs": latency_ms,
                },
                exc_info=err,
            )
            # No token = the candidate's microphone never reaches the recogniser.
            record_media_failure(component="stt_token", stage="mint", provider=provider)
            record_stt_token_mint(latencyMs=latency_ms, outcome="error")
            self._record_audit(
                session_id,
                STT_TOKEN_MINT_FAILED_ACTION,
                {
                    "attempts": progress["attempts"],
                    "code": _err_field(err, "code"),
                    "status": status,
                    "message": _err_message(err),
                    "latency_ms": latency_ms,
                },
            )
            raise

    def _record_audit(self, session_id: str, action: str, payload: dict) -> None:
        """Per-session trail of mint trouble in `alan_audit_log` (actor
        `system`), so a support investigation sees "the token mint timed out
        twice at 21:46" next to the turns without a log search.
        Fire-and-forget and never throws: the audit write must not add latency
        or failure modes to the mint path."""

        def _write() -> None:
            try:
                from buddy.services.buddy.audit_log_service import AuditLogService

                Container.get(AuditLogService).append(session_id, "system", None, action, payload)
            except Exception as error:  # noqa: BLE001
                logger.warning(
                    "[BuddySttToken] could not write the mint audit row %s",
                    {"sessionId": session_id, "action": action, "message": str(error)},
                )

        threading.Thread(target=_write, name="buddy-stt-token-audit", daemon=True).start()

    def _request_access_token(self, args: dict) -> dict:
        """ONE token-issuing attempt — the local stand-in for the hosted
        `axios.post(<cartesia>/access-token)`. Returns the axios-response shape
        `{"data": {"token": str}}`. Locally no network is involved: the token
        is an opaque per-mint id (no credential exists to protect)."""
        return {"data": {"token": f"local-{uuid.uuid4().hex}"}}

    def _post_access_token(self, session_id: str, args: dict, progress: Optional[dict] = None) -> dict:
        """One access-token call with a single quick retry on a transient
        failure (no response, 5xx, 429 — see stt_token_retry.py). A
        deterministic 4xx is thrown straight away. The retry is what keeps a
        one-off provider hiccup from becoming the candidate's "technical
        issues, retrying in 30 seconds" popup; a second failure is reported by
        the caller as before."""
        if progress is None:
            progress = {"attempts": 0}
        attempt = 1
        while True:
            progress["attempts"] = attempt
            attempt_start = _now_ms()
            try:
                return self._request_access_token(args)
            except Exception as err:  # noqa: BLE001
                if attempt >= STT_TOKEN_MINT_ATTEMPTS or not is_transient_stt_token_mint_error(err):
                    raise
                status = stt_token_mint_error_status(err)
                logger.warning(
                    "[BuddySttToken] access-token call failed transiently; retrying once %s",
                    {
                        "sessionId": session_id,
                        "attempt": attempt,
                        "status": status,
                        "code": _err_field(err, "code"),
                        "message": _err_message(err),
                    },
                )
                self._record_audit(
                    session_id,
                    STT_TOKEN_MINT_RETRIED_ACTION,
                    {
                        "attempt": attempt,
                        "code": _err_field(err, "code"),
                        "status": status,
                        "message": _err_message(err),
                        "latency_ms": _now_ms() - attempt_start,
                    },
                )
                time.sleep(STT_TOKEN_MINT_RETRY_DELAY_MS / 1000)
            attempt += 1
