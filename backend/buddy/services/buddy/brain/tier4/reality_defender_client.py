"""Port of server/services/alan/brain/tier4/RealityDefenderClient.ts.

Minimal Reality Defender Platform API client — the three calls the Tier 4
voice-analysis pipeline needs, per the public API reference
(docs.realitydefender.com/api-reference, read Nov 11 2026):

  1. `POST /api/files/aws-presigned` `{fileName}`   → `response.signedUrl`
     (a signed S3 PUT URL) and the top-level `requestId` to poll — the
     field the brain team's SDK flow reads as `request_id` (confirmed
     Nov 12 2026);
  2. `PUT <signedUrl>` with the raw file bytes (no extra headers —
     "you should only pass in the file itself");
  3. `GET /api/media/users/{requestId}`               → `overallStatus`:
     AUTHENTIC (the SDK reports it as REAL; score 0-44) | SUSPICIOUS
     (45-55) | FAKE (56-100) | ANALYZING (keep polling) | NOT_APPLICABLE |
     UNABLE_TO_EVALUATE, with `resultsSummary.metadata.finalScore` and
     per-model `models[]`.

Auth is the `X-API-KEY` header. Audio uploads (mp3/wav/m4a/aac/ogg/flac)
are capped at 20 MB. One session costs one presign, one PUT and up to 30
status polls; the brain team's test key is free-tier (~10 requests/min
burst) and production needs a paid key.

Local port: axios → httpx (sync). As with axios, a non-2xx answer raises
(`httpx.HTTPStatusError`) and a request that gets no answer raises a
`httpx.TransportError`; `audio_pipeline.is_transient_poll_error` reads those.
Results are plain dicts with the TS keys.
"""
from __future__ import annotations

import math
from typing import Any, Dict, FrozenSet, List, Optional, TypedDict
from urllib.parse import quote

import httpx

from buddy.services.buddy.brain.scoring.m5_aggregator import (
    js_json_dumps,
    js_number,
    js_slice,
    js_string,
    js_trim,
    js_truthy,
)

REALITY_DEFENDER_DEFAULT_BASE_URL = "https://api.prd.realitydefender.xyz"

# `overallStatus` values the API documents as terminal.
RD_TERMINAL_STATUSES: FrozenSet[str] = frozenset(
    {
        "AUTHENTIC",
        "REAL",
        "SUSPICIOUS",
        "FAKE",
        "NOT_APPLICABLE",
        "UNABLE_TO_EVALUATE",
    }
)


class RealityDefenderPresign(TypedDict):
    signedUrl: str
    requestId: str


class RealityDefenderMediaDetail(TypedDict):
    requestId: Optional[str]
    overallStatus: Optional[str]
    finalScore: Optional[float]
    models: List[Dict[str, Any]]  # [{name, status, finalScore}]
    error: Optional[str]


def _timeout_seconds(timeout_ms: Any) -> Optional[float]:
    """axios `timeout` (ms; 0 = none) → httpx seconds."""
    return timeout_ms / 1000 if timeout_ms else None


def _response_data(response: httpx.Response) -> Any:
    """axios `response.data`: the parsed JSON body, or the raw text when it is not JSON."""
    try:
        return response.json()
    except ValueError:
        return response.text


def _get(obj: Any, key: str) -> Any:
    """`obj?.[key]` on a JSON value — None for anything that is not an object."""
    return obj.get(key) if isinstance(obj, dict) else None


class RealityDefenderClient:
    def __init__(self, args: Dict[str, Any]) -> None:
        """`args`: `{apiKey, baseUrl?, timeoutMs?}` — plus `transport?`, an
        `httpx` transport injectable for tests (`httpx.MockTransport`)."""
        timeout_ms = args.get("timeoutMs")
        self._transport = args.get("transport")
        self.http = httpx.Client(
            base_url=args.get("baseUrl") or REALITY_DEFENDER_DEFAULT_BASE_URL,
            timeout=_timeout_seconds(timeout_ms if timeout_ms is not None else 30_000),
            headers={"X-API-KEY": args["apiKey"], "Content-Type": "application/json"},
            follow_redirects=True,
            transport=self._transport,
        )

    def presign(self, file_name: str) -> RealityDefenderPresign:
        response = self.http.post("/api/files/aws-presigned", json={"fileName": file_name})
        response.raise_for_status()
        data = _response_data(response)
        nested = _get(data, "response")
        signed_url_raw = _get(nested, "signedUrl")
        request_id_raw = _get(data, "requestId")
        signed_url = js_string(signed_url_raw) if signed_url_raw is not None else ""
        request_id = js_string(request_id_raw) if request_id_raw is not None else ""
        if not signed_url or not request_id:
            missing = "response.signedUrl" if not signed_url else "requestId"
            raise RuntimeError(f"Reality Defender presign response missing {missing}")
        return {"signedUrl": signed_url, "requestId": request_id}

    def upload(self, signed_url: str, data: bytes) -> None:
        """Raw bytes to the signed URL, no API key, no content type (as the reference curl)."""
        with httpx.Client(timeout=120.0, follow_redirects=True, transport=self._transport) as http:
            response = http.put(signed_url, content=data)
            response.raise_for_status()

    def get_media_detail(self, request_id: str) -> RealityDefenderMediaDetail:
        # `encodeURIComponent(requestId)`
        response = self.http.get(f"/api/media/users/{quote(request_id, safe=_URI_COMPONENT_SAFE)}")
        response.raise_for_status()
        data = _response_data(response)
        summary = _get(data, "resultsSummary")
        metadata = _get(summary, "metadata")
        models_raw = _get(data, "models")
        models = models_raw if isinstance(models_raw, list) else []
        request_id_value = _get(data, "requestId")
        overall_status = _get(data, "overallStatus")
        summary_error = _get(summary, "error")
        if isinstance(summary_error, str):
            error: Optional[str] = summary_error
        elif js_truthy(summary_error):
            error = js_slice(js_json_dumps(summary_error), 0, 200)
        else:
            error = None
        return {
            "requestId": request_id_value if isinstance(request_id_value, str) else None,
            "overallStatus": overall_status.upper() if isinstance(overall_status, str) else None,
            "finalScore": to_number(_get(metadata, "finalScore")),
            "models": [
                {
                    "name": _get(model, "name") if isinstance(_get(model, "name"), str) else None,
                    "status": _get(model, "status").upper() if isinstance(_get(model, "status"), str) else None,
                    "finalScore": to_number(_get(model, "finalScore")),
                }
                for model in models
            ],
            "error": error,
        }


# The characters `encodeURIComponent` leaves alone besides ASCII letters and digits.
_URI_COMPONENT_SAFE = "-_.!~*'()"


def to_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None  # `typeof true !== 'number'`
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    if isinstance(value, str) and js_trim(value) != "":
        n = js_number(value)
        if not math.isfinite(n):
            return None
        return int(n) if n.is_integer() and abs(n) < 2**53 else n
    return None
