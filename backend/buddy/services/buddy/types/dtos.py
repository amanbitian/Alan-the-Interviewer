"""Port of server/services/alan/types/dtos.ts.

Internal service-layer payloads. Resource / router classes validate the
request bodies and map into these shapes. All are plain dicts with the TS
(camelCase) keys; the TypedDicts below are documentation only (rule 5).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict

from buddy.services.buddy.types.enums import RecommendedAction, SessionStatus


class BuddyBrowserMetadata(TypedDict, total=False):
    browserTimezone: Optional[str]
    currentDate: Optional[str]
    currentTime: Optional[str]


class CreateSessionPayload(TypedDict, total=False):
    jobId: Optional[int]
    roleApplied: Optional[str]
    resumeUrl: Optional[str]
    linkedinUrl: Optional[str]
    browserMetadata: Optional[BuddyBrowserMetadata]
    applicationData: Optional[Dict[str, Any]]
    interviewType: Optional[str]
    # Candidate ticked the mandatory consent checkbox on the "Meet Buddy" screen
    # before launching. Persisted to `alan_interview_sessions.consent_signed`.
    consentSigned: bool


class ConsentPayload(TypedDict, total=False):
    recordingConsent: bool
    biometricConsent: bool
    consentTextVersion: Optional[str]


class ConsentRequestContext(TypedDict, total=False):
    """VE-5061 — request metadata captured server-side at the consent endpoint.
    Not part of the candidate-submitted body: the router extracts it from the
    HTTP request itself (`req.ip` behind `trust proxy`).
    """

    ipAddress: Optional[str]


class DeviceCheckPayload(TypedDict, total=False):
    browser: Optional[str]
    os: Optional[str]
    cameraAvailable: bool
    cameraResolution: Optional[str]
    microphoneAvailable: bool
    screenShareAvailable: bool
    networkQuality: Optional[str]


class BuddyNetworkTelemetryReading(TypedDict, total=False):
    """One per-minute network sample captured during the interview room. Any
    field may be null when that particular probe failed on the client —
    telemetry is best-effort and never blocks the interview.
    """

    timestamp: str
    uploadSpeed: Optional[float]  # kbps
    downloadSpeed: Optional[float]  # kbps
    ping: Optional[float]  # ms
    packetLoss: Optional[float]  # percent, 0-100


class BuddyNetworkEnvironmentPayload(TypedDict, total=False):
    """Once-per-session network/device environment facts, captured at
    device-check time. `macAddress` holds a browser-fingerprint hash — no
    browser API exposes a real MAC address — kept under this key so
    consumers (reviewer UI, tpm_dashboard) read one stable field name; do not
    treat it as an actual hardware MAC.
    """

    macAddress: Optional[str]  # Browser fingerprint hash, NOT a real MAC.
    networkType: Optional[str]  # `navigator.connection.type` — Chromium-only.


class BuddyNetworkTelemetry(TypedDict, total=False):
    """Full shape of `alan_interview_sessions.network_telemetry`. `ipAddress` is
    always resolved server-side from the request, never trusted from the
    client body. `isVpnDetected` is always null for now — no VPN-detection
    vendor is wired up yet.
    """

    ipAddress: Optional[str]
    macAddress: Optional[str]
    isVpnDetected: Optional[bool]
    networkType: Optional[str]
    readings: List[BuddyNetworkTelemetryReading]


class SessionStatusView(TypedDict, total=False):
    sessionId: str
    status: SessionStatus
    recommendedAction: Optional[RecommendedAction]
    reportAvailable: bool
    # `alan_interview_sessions.interview_type` — which Buddy track this session
    # was stamped with at creation (see DomainTrackResolver). Exposed to the
    # candidate UI so the pre-interview "what we'll cover" roadmap can show the
    # domain-track sections instead of the general five.
    interviewType: Optional[str]
    # Current state of the M1 plan-generation job. Drives the candidate-side
    # "preparing your interview…" gate — Start is only enabled when this is
    # `ready`.
    planGenerationStatus: Optional[str]
    # Convenience boolean: plan generation finished successfully (or the
    # session predates plan telemetry). False while QUEUED / RUNNING and when
    # FAILED. The candidate UI shouldn't have to enumerate enum values.
    planReady: bool
    # True when M1 plan generation failed on the configured model AND its
    # cross-provider fallback. The candidate UI shows the generic "technical
    # issue" message instead of the Start button; /start refuses with a 503.
    planFailed: bool


class SessionSummaryResponse(TypedDict, total=False):
    sessionId: str
    status: SessionStatus
    interviewType: str
    roleApplied: Optional[str]
    recommendedAction: Optional[RecommendedAction]
    durationSeconds: Optional[int]
    startedAt: Optional[str]
    completedAt: Optional[str]


class FeedbackPayload(TypedDict, total=False):
    rating: Optional[int]
    tags: Optional[List[str]]
    comment: Optional[str]


class TurnTimingPayload(TypedDict, total=False):
    sequenceNum: int
    startedAt: str
    endedAt: str
    ttsPlaybackStartedAt: str
    ttsPlaybackEndedAt: str
    candidateResponseStartedAt: str
