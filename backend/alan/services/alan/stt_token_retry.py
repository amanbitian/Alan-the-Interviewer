"""Port of `server/services/alan/sttTokenRetry.ts`.

Retry policy for minting the candidate's STT access token.

The mint is the one server-side hop on the live-transcription path: when it
fails the browser shows the candidate the "technical issues, retrying in
30 seconds" popup and cannot hear them until the retry succeeds. One quick
in-process retry turns a single provider hiccup (5xx, 429, a dropped TLS
connection, the 5 s timeout) into nothing the candidate notices, without
hiding a real outage: a second failure is still logged, counted and thrown.

Local build: `RealtimeTokenService` issues a local STT config instead of
calling Cartesia, so the policy is applied around that issuing step (see the
module docstring there); the policy itself is ported unchanged.
"""
from __future__ import annotations

from typing import Any

STT_TOKEN_MINT_ATTEMPTS = 2
STT_TOKEN_MINT_RETRY_DELAY_MS = 300


def _prop(obj: Any, name: str) -> Any:
    """`obj?.[name]` for the shapes an error crosses the port in: a dict (a
    JSON-shaped axios error) or an exception / response object."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def stt_token_mint_error_status(err: Any) -> Any:
    """`err?.response?.status` — the HTTP status of the failed mint, when the
    provider answered at all. Python HTTP clients (httpx / requests) expose the
    same field as `response.status_code`, so for a response OBJECT that
    spelling is read too; a JSON-shaped (dict) error is read exactly like the
    TS reads an axios error."""
    response = _prop(err, "response")
    status = _prop(response, "status")
    if status is None and response is not None and not isinstance(response, dict):
        status = getattr(response, "status_code", None)
    return status


def is_transient_stt_token_mint_error(err: Any) -> bool:
    """True for failures a second attempt a moment later can plausibly fix: no
    HTTP response at all (timeout, connection reset, DNS), a 5xx, or a 429. A
    4xx other than 429 (revoked key, bad request) is deterministic and is not
    retried."""
    status = stt_token_mint_error_status(err)
    # `typeof status !== 'number'` — a JS boolean is not a number.
    if isinstance(status, bool) or not isinstance(status, (int, float)):
        return True
    return status >= 500 or status == 429
