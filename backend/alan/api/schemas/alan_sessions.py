"""Request/response DTOs for the candidate-facing Alan session routes.

Port of `server/resources/api/alan/sessions/**`, `alan/_ping.ts`,
`alan/_self_check.ts`. Field names are the wire names.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from pydantic import Field

from alan.api.schemas._types import (  # noqa: F401
    JBool,
    JDate,
    JInt,
    JNum,
    JStr,
    JStrE,
    Num,
    RequestModel,
    ResponseModel,
    joi_array,
    joi_number,
    joi_string,
)
from alan.services.alan.stt_outage import STT_OUTAGE_REASONS


# ── _ping / _self-check ──────────────────────────────────────────────────────
class AlanPingResponse(ResponseModel):
    ok: JBool


class AlanSelfCheckProbe(ResponseModel):
    name: JStr
    status: JStr
    latencyMs: JInt
    detail: Optional[JStr] = None


class AlanSelfCheckResponse(ResponseModel):
    ok: JBool
    probes: list[AlanSelfCheckProbe]


# ── POST /alan/sessions ──────────────────────────────────────────────────────
class AlanBrowserMetadata(RequestModel):
    browserTimezone: joi_string(max=100) = None
    currentDate: joi_string(max=20) = None
    currentTime: joi_string(max=10) = None


class CreateAlanSessionBody(RequestModel):
    submitId: joi_number(integer=True, positive=True) = None
    trackChallengeId: joi_number(integer=True, positive=True) = None
    jobId: joi_number(integer=True, positive=True) = None
    roleApplied: joi_string(max=500) = None
    resumeUrl: joi_string(uri=True) = None
    linkedinUrl: joi_string(uri=True) = None
    browserMetadata: AlanBrowserMetadata = None
    applicationData: dict[str, Any] = None
    consentSigned: JBool = None


class AlanConsentRequirements(ResponseModel):
    recordingConsentRequired: JBool
    biometricConsentRequired: JBool


class CreateAlanSessionResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    interviewType: JStr
    consentRequirements: AlanConsentRequirements
    claimExtractionStatus: JStr
    dyteMeetingId: Optional[JStr] = None


# ── claim-graph ──────────────────────────────────────────────────────────────
class GetAlanClaimGraphResponse(ResponseModel):
    sessionId: JStr
    userId: JInt
    profileSource: dict[str, Any]
    claims: list[Any]
    chronology: dict[str, Any]
    weakPoints: list[JStr]


# ── complete ─────────────────────────────────────────────────────────────────
class CompleteAlanSessionResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    estimatedCompletionSeconds: Optional[JInt] = None


# ── consent ──────────────────────────────────────────────────────────────────
class SubmitAlanConsentBody(RequestModel):
    recordingConsent: JBool
    biometricConsent: JBool = None
    consentTextVersion: JStr = None


class SubmitAlanConsentResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    nextStep: JStr


# ── current_turn ─────────────────────────────────────────────────────────────
class GetAlanCurrentTurnResponse(ResponseModel):
    turnId: Optional[JStr]
    sequenceNum: Optional[JNum]
    contentText: Optional[JStr]
    ttsAudioUrl: Optional[JStr]
    ttsAudioStream: Optional[JBool] = None
    awaiting: JStr


# ── device-check ─────────────────────────────────────────────────────────────
class SubmitAlanDeviceCheckBody(RequestModel):
    browser: JStr = None
    os: JStr = None
    cameraAvailable: JBool
    cameraResolution: JStr = None
    microphoneAvailable: JBool
    screenShareAvailable: JBool
    networkQuality: JStr = None


class SubmitAlanDeviceCheckResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    ready: JBool
    missing: list[JStr]
    dyteAuthToken: Optional[JStr] = None


# ── face_snapshot ────────────────────────────────────────────────────────────
class SubmitAlanFaceSnapshotBody(RequestModel):
    image: joi_string(max=3000000)
    mimeType: joi_string(max=60)
    capturedAt: joi_string(iso_date=True) = None
    livenessResultId: joi_string(guid=True) = None


class SubmitAlanFaceSnapshotResponse(ResponseModel):
    accepted: JBool
    artifactId: JStr


# ── screen_snapshot ──────────────────────────────────────────────────────────
# M5 v4 Tier 4 screen snapshots. As soon as the candidate shares their screen
# on the device-check step, the candidate UI captures the whole shared screen
# every 10 s for two minutes (12 frames, t = 0 … 110 s), JPEG-encodes each and
# uploads it here (base64 JSON body, same transport as `face_snapshot`).
# Stored under `<session>/screen_snapshots/` in the media dir (hosted:
# `alan/<session>/screen_snapshots/` in GCS) and read by the post-session
# screen-recording analysis (active AI-tool use). Signals only.
class SubmitAlanScreenSnapshotBody(RequestModel):
    # Base64-encoded image. A `data:image/jpeg;base64,` prefix is tolerated.
    # ~3M chars ≈ 2.2MB decoded — matches the route's decoded-size cap.
    image: joi_string(max=3000000)
    # Browser-reported mime type, e.g. `image/jpeg`.
    mimeType: joi_string(max=60)
    # Client wallclock when the frame was grabbed (ISO).
    capturedAt: joi_string(iso_date=True) = None
    # 1-based position in the capture schedule (1 = t0, 2 = t10 s, …).
    sequenceNum: joi_number(integer=True, min=1, max=1000) = None


class SubmitAlanScreenSnapshotResponse(ResponseModel):
    accepted: JBool
    # `alan_media_artifacts.id` of the stored snapshot.
    artifactId: JStr


# ── feedback ─────────────────────────────────────────────────────────────────
class SubmitAlanFeedbackBody(RequestModel):
    rating: joi_number(integer=True, min=1, max=5) = None
    tags: joi_array(joi_string(max=120), max=20) = None
    comment: joi_string(allow_empty=True, max=2000) = None


class SubmitAlanFeedbackResponse(ResponseModel):
    feedbackId: JStr
    sessionId: JStr
    createdAt: JStr


# ── leave ────────────────────────────────────────────────────────────────────
class LeaveAlanSessionBody(RequestModel):
    # Local addition: the page was closed or reloaded; absent = the Leave button.
    reason: Literal["disconnected"] = None


class LeaveAlanSessionResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    abandoned: JBool
    paused: JBool = None


# ── liveness ─────────────────────────────────────────────────────────────────
class SubmitAlanLivenessClientResult(RequestModel):
    detected: JBool = None
    confidence: joi_number(min=0, max=1) = None
    framing: joi_string(valid=('ok', 'partial', 'absent')) = None
    inFrame: JBool = None
    centered: JBool = None
    lookingAway: JBool = None
    # B4 (docs/local-alan-roadmap.md), Alan Tech extension — not in the TS DTO
    # (listed in tests/alan_tech_extensions.py EXTRA_DTO_FIELDS). Accepted in
    # every mode; LivenessService only stores them in `improved` fidelity mode.
    multipleFaces: JBool = None
    virtualBackground: JBool = None


class SubmitAlanLivenessBody(RequestModel):
    challengeType: JStr
    promptId: JStr = None
    clientResult: SubmitAlanLivenessClientResult = None


class SubmitAlanLivenessResponse(ResponseModel):
    accepted: JBool
    serverValidationStatus: JStr
    livenessResultId: JStr


# ── network_environment ──────────────────────────────────────────────────────
class SubmitAlanNetworkEnvironmentBody(RequestModel):
    macAddress: Optional[joi_string(allow_empty=True, max=128)] = None
    networkType: Optional[joi_string(allow_empty=True, max=40)] = None


class SubmitAlanNetworkEnvironmentResponse(ResponseModel):
    accepted: JBool


# ── network_telemetry ────────────────────────────────────────────────────────
class SubmitAlanNetworkTelemetryBody(RequestModel):
    timestamp: joi_string(iso_date=True)
    uploadSpeed: Optional[JNum] = None
    downloadSpeed: Optional[JNum] = None
    ping: Optional[JNum] = None
    packetLoss: Optional[joi_number(min=0, max=100)] = None


class SubmitAlanNetworkTelemetryResponse(ResponseModel):
    accepted: JBool


# ── prepare_recording ────────────────────────────────────────────────────────
class PrepareAlanRecordingResponse(ResponseModel):
    sessionId: JStr
    recordingReady: JBool


# ── proctoring_event ─────────────────────────────────────────────────────────
class SubmitProctoringEventBody(RequestModel):
    # `stt_outage` — live-transcription outage seen by the browser: the
    # candidate gets the "technical issues, retrying" popup. `detail` carries
    # the stage: attempt_1 | attempt_2 | terminal; `reason` the failure class.
    eventType: joi_string(valid=('tab_switch', 'fullscreen_exit', 'external_screen', 'connection_lost', 'camera_disabled', 'mic_disabled', 'screen_share_disabled', 'camera_device_changed', 'mic_device_changed', 'stt_outage', 'window_blur', 'copy', 'paste', 'cut'))
    # Optional free-form metadata — e.g. new device label after a switch.
    detail: Optional[JStrE] = None
    # `stt_outage` only: the failure class the browser observed (closed set,
    # see services/alan/stt_outage.py). Drives the `reason` label of
    # `ve_alan_stt_outage_count` so "how many STT failures, and why" is
    # answerable from the metrics. Ignored for every other event type.
    reason: Optional[joi_string(valid=tuple(STT_OUTAGE_REASONS))] = None


class SubmitProctoringEventResponse(ResponseModel):
    accepted: JBool


# ── realtime_token ───────────────────────────────────────────────────────────
class PostAlanRealtimeTokenResponse(ResponseModel):
    accessToken: JStr
    expiresAt: JInt
    model: JStr
    sampleRate: JInt
    encoding: JStr
    apiVersion: JStr
    turnDetection: dict[str, Any]
    continuation: dict[str, Any] = None
    # Local additions: whether the browser's own recognizer may run (off when
    # this server transcribes with Whisper), and the thinking-filler setting.
    browserRecognition: JBool = None
    thinkingFiller: dict[str, Any] = None
    endpointing: dict[str, Any] = None


# ── turns (start / turns / utterance) ────────────────────────────────────────
class StartAlanSessionTurn(ResponseModel):
    turnId: JStr
    sequenceNum: JInt
    role: JStr
    promptId: Optional[JStr] = None
    contentText: Optional[JStr] = None
    ttsAudioUrl: Optional[JStr] = None
    # Local addition: the audio is a live stream (cloned voice); the room plays it as it arrives.
    ttsAudioStream: Optional[JBool] = None
    ttsGeneratedMs: Optional[JNum] = None
    awaiting: JStr
    isWait: JBool = None


class EarlierTurn(ResponseModel):
    role: JStr
    text: JStr


class StartAlanSessionResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    recordingStarted: JBool
    dyteAuthToken: Optional[JStr] = None
    turn: StartAlanSessionTurn
    remainingMs: Optional[JInt] = None
    # Mock interviews: the conversation before `turn`, so a resumed session
    # shows what was already said.
    earlierTurns: Optional[list[EarlierTurn]] = None


class GetAlanSessionStatusResponse(ResponseModel):
    sessionId: JStr
    status: JStr
    recommendedAction: Optional[JStr] = None
    reportAvailable: JBool
    interviewType: Optional[JStr] = None
    planGenerationStatus: Optional[JStr] = None
    planReady: JBool
    planFailed: JBool
    # Local addition: read by the device check's speech test (see the token).
    browserRecognition: JBool = None
    # Local addition: interview time used so far, without the time away.
    elapsedSeconds: JInt = None


class SubmitAlanTurnBody(RequestModel):
    sequenceNum: JInt = None
    transcriptText: JStrE = None
    startedAt: joi_string(iso_date=True) = None
    endedAt: joi_string(iso_date=True) = None
    ttsPlaybackStartedAt: joi_string(iso_date=True) = None
    ttsPlaybackEndedAt: joi_string(iso_date=True) = None
    candidateResponseStartedAt: joi_string(iso_date=True) = None
    # Local addition: the interviewer turn this answer replies to (offline_plan 1.5).
    answersTurnId: joi_string(guid=True) = None
    # Local addition: the browser already played a neutral acknowledgement.
    clientAcknowledged: Optional[bool] = None
    # Local addition: "typed" when the candidate typed this answer (voice unavailable or unsuitable).
    inputMode: Optional[Literal["voice", "typed"]] = None


class SubmitAlanTurnNextTurn(ResponseModel):
    turnId: JStr
    sequenceNum: JInt
    role: JStr
    promptId: Optional[JStr] = None
    contentText: Optional[JStr] = None
    ttsAudioUrl: Optional[JStr] = None
    # Local addition: the audio is a live stream (cloned voice); the room plays it as it arrives.
    ttsAudioStream: Optional[JBool] = None
    ttsGeneratedMs: Optional[JNum] = None
    awaiting: JStr
    isWait: JBool = None
    # Alan Tech: nothing to say — keep listening on the same question.
    silent: JBool = None


class SubmitAlanTurnResponse(ResponseModel):
    turnAccepted: JBool
    nextTurn: Optional[SubmitAlanTurnNextTurn] = None
    completeAvailable: JBool


# Local fix: a cap on base64 audio (~12 MB of audio; a two-minute answer is ~1 MB).
MAX_AUDIO_BASE64_CHARS = 16_000_000


class SubmitAlanUtteranceBody(RequestModel):
    audio: joi_string(max=MAX_AUDIO_BASE64_CHARS)
    mimeType: joi_string(max=120)
    startedAt: joi_string(iso_date=True) = None
    endedAt: joi_string(iso_date=True) = None
    ttsPlaybackStartedAt: joi_string(iso_date=True) = None
    ttsPlaybackEndedAt: joi_string(iso_date=True) = None
    candidateResponseStartedAt: joi_string(iso_date=True) = None
    clientTranscript: joi_string(allow_empty=True, max=4000) = None
    supersedesAnswerToTurnId: joi_string(guid=True) = None
    # Local addition: the interviewer turn this answer replies to (offline_plan 1.5).
    answersTurnId: joi_string(guid=True) = None
    # Local addition: the browser already played a neutral acknowledgement.
    clientAcknowledged: Optional[bool] = None
    # Local addition: the capture this answer came from, and the early
    # transcript request that covered everything the room heard (if any).
    captureId: joi_string(guid=True) = None
    earlySeq: Optional[int] = None


class EarlyTranscriptBody(RequestModel):
    """Local addition: the answer so far, sent while the candidate pauses."""

    audio: joi_string(max=MAX_AUDIO_BASE64_CHARS)
    mimeType: joi_string(max=120)
    captureId: joi_string(guid=True)
    seq: int


class EarlyTranscriptResponse(ResponseModel):
    text: Optional[JStrE] = None


# ── local-only: speech check (device check) and per-reply audio timing ───────
class CheckAlanSpeechBody(RequestModel):
    audio: joi_string(max=MAX_AUDIO_BASE64_CHARS)
    mimeType: joi_string(max=120)
    clientTranscript: joi_string(allow_empty=True, max=1000) = None
    expectedText: joi_string(allow_empty=True, max=300) = None


class CheckAlanSpeechResponse(ResponseModel):
    provider: JStr
    usable: JBool
    problem: Optional[JStr] = None
    heardText: JStrE
    heardBy: JStr
    serverTranscript: Optional[JStrE] = None
    clientTranscript: Optional[JStrE] = None
    matchRatio: Optional[JNum] = None
    sttLatencyMs: Optional[JNum] = None
    audioSeconds: Optional[JNum] = None
    modelLoaded: JBool


class SubmitAlanTurnTimingBody(RequestModel):
    interviewerTurnId: joi_string(guid=True)
    lastSpeechAt: joi_string(iso_date=True) = None
    answerSubmittedAt: joi_string(iso_date=True) = None
    responseReceivedAt: joi_string(iso_date=True) = None
    playbackStartedAt: joi_string(iso_date=True) = None
    playbackVia: joi_string(allow_empty=True, max=16) = None
    voiceName: joi_string(allow_empty=True, max=200) = None
    voiceLocal: JBool = None


class SubmitAlanTurnTimingResponse(ResponseModel):
    accepted: JBool


class SubmitAlanUtteranceNextTurn(ResponseModel):
    turnId: JStr
    sequenceNum: JInt
    role: JStr
    promptId: Optional[JStr] = None
    contentText: Optional[JStr] = None
    ttsAudioUrl: Optional[JStr] = None
    # Local addition: the audio is a live stream (cloned voice); the room plays it as it arrives.
    ttsAudioStream: Optional[JBool] = None
    ttsGeneratedMs: Optional[JNum] = None
    awaiting: JStr
    isWait: JBool = None
    # Alan Tech: nothing to say — keep listening on the same question.
    silent: JBool = None


class SubmitAlanUtteranceResponse(ResponseModel):
    turnAccepted: JBool
    transcript: JStrE
    nextTurn: Optional[SubmitAlanUtteranceNextTurn] = None
    completeAvailable: JBool
    supersededPreviousAnswer: JBool = None


# ── recording upload (local-only; replaces Dyte cloud recording) ─────────────
class UploadAlanRecordingResponse(ResponseModel):
    accepted: bool
    gcsPath: str
    signedUrl: Optional[str] = None
    sizeBytes: int
