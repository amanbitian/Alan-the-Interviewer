"""Tier 4 voice analysis: `RealityDefenderClient` against `httpx.MockTransport`
and `run_audio_pipeline` end to end (no network, no ffmpeg, no API key).

Upstream has no unit suite for these two files; the cases follow the
documented contract of RealityDefenderClient.ts / AudioPipeline.ts: presign →
PUT → poll, the 429 ride-out, the terminal statuses, the verdict mapping and
every INSUFFICIENT_DATA / NOT_CHECKED exit.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import pytest

from buddy.services.buddy.brain.tier4 import audio_pipeline
from buddy.services.buddy.brain.tier4.audio_pipeline import (
    RD_MAX_AUDIO_BYTES,
    RD_POLL_INTERVAL_MS,
    RD_POLL_TIMEOUT_MS,
    TIER4_AUDIO_DISABLED_REASON,
    TIER4_AUDIO_NOT_CONFIGURED_REASON,
    audio_disabled_result,
    is_audio_pipeline_enabled,
    is_transient_poll_error,
    map_reality_defender_status,
    merge_clips,
    run_audio_pipeline,
)
from buddy.services.buddy.brain.tier4.reality_defender_client import (
    RD_TERMINAL_STATUSES,
    REALITY_DEFENDER_DEFAULT_BASE_URL,
    RealityDefenderClient,
    to_number,
)

BASE_URL = "https://rd.test"
SIGNED_URL = "https://uploads.rd.test/bucket/alan.m4a?X-Amz-Signature=secret-signature"
REQUEST_ID = "req-123"


class FakeRealityDefender:
    """The three endpoints behind an `httpx.MockTransport`. `polls` is the
    scripted sequence of status answers (the last one repeats): a dict is a 200
    JSON body, an int an HTTP error status, an Exception is raised."""

    def __init__(self, polls: Optional[list[Any]] = None) -> None:
        self.polls = list(polls if polls is not None else [detail("AUTHENTIC", 12)])
        self.presign_answer: Any = {"response": {"signedUrl": SIGNED_URL}, "requestId": REQUEST_ID}
        self.upload_status = 200
        self.requests: list[httpx.Request] = []
        self.poll_count = 0
        self.uploaded: Optional[bytes] = None
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST" and request.url.path == "/api/files/aws-presigned":
            if isinstance(self.presign_answer, int):
                return httpx.Response(self.presign_answer, json={"message": "nope"})
            if isinstance(self.presign_answer, str):
                return httpx.Response(200, text=self.presign_answer)
            return httpx.Response(200, json=self.presign_answer)
        if request.method == "PUT":
            self.uploaded = request.content
            return httpx.Response(self.upload_status)
        if request.method == "GET" and request.url.path.startswith("/api/media/users/"):
            answer = self.polls[min(self.poll_count, len(self.polls) - 1)]
            self.poll_count += 1
            if isinstance(answer, Exception):
                raise answer
            if isinstance(answer, int):
                return httpx.Response(answer, json={"message": "error"})
            return httpx.Response(200, json=answer)
        return httpx.Response(404)

    def client(self) -> RealityDefenderClient:
        return RealityDefenderClient({"apiKey": "rd-key", "baseUrl": BASE_URL, "transport": self.transport})


def detail(status: Optional[str], score: Any = None, models: Any = None, error: Any = None) -> dict[str, Any]:
    summary: dict[str, Any] = {"metadata": {"finalScore": score}}
    if error is not None:
        summary["error"] = error
    return {
        "requestId": REQUEST_ID,
        "overallStatus": status,
        "resultsSummary": summary,
        "models": models if models is not None else [{"name": "rd-voice", "status": status, "finalScore": score}],
    }


# ─── RealityDefenderClient ────────────────────────────────────────────────


def test_client_presign_upload_and_detail_success():
    rd = FakeRealityDefender([detail("AUTHENTIC", 12.5)])
    client = rd.client()

    presign = client.presign("buddy-s1.m4a")
    assert presign == {"signedUrl": SIGNED_URL, "requestId": REQUEST_ID}
    request = rd.requests[0]
    assert str(request.url) == f"{BASE_URL}/api/files/aws-presigned"
    assert request.headers["x-api-key"] == "rd-key"
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {"fileName": "buddy-s1.m4a"}

    client.upload(presign["signedUrl"], b"\x00\x01audio-bytes")
    put = rd.requests[1]
    assert put.method == "PUT" and str(put.url) == SIGNED_URL
    assert put.content == b"\x00\x01audio-bytes"
    # Raw bytes only: no API key, no content type (as the reference curl).
    assert "x-api-key" not in put.headers
    assert "content-type" not in put.headers

    result = client.get_media_detail(REQUEST_ID)
    assert rd.requests[2].url.path == f"/api/media/users/{REQUEST_ID}"
    assert rd.requests[2].headers["x-api-key"] == "rd-key"
    assert result == {
        "requestId": REQUEST_ID,
        "overallStatus": "AUTHENTIC",
        "finalScore": 12.5,
        "models": [{"name": "rd-voice", "status": "AUTHENTIC", "finalScore": 12.5}],
        "error": None,
    }
    assert map_reality_defender_status(result["overallStatus"]) == "REAL"


def test_client_reads_the_suspicious_band():
    # Lower-case status and a string score, as a looser API answer might carry them.
    rd = FakeRealityDefender(
        [detail("suspicious", "50", models=[{"name": "m1", "status": "suspicious", "finalScore": "49.5"}, "junk", None])]
    )
    result = rd.client().get_media_detail(REQUEST_ID)
    assert result["overallStatus"] == "SUSPICIOUS"
    assert result["finalScore"] == 50
    assert result["models"] == [
        {"name": "m1", "status": "SUSPICIOUS", "finalScore": 49.5},
        {"name": None, "status": None, "finalScore": None},
        {"name": None, "status": None, "finalScore": None},
    ]
    assert map_reality_defender_status(result["overallStatus"]) == "VOICE_SUSPICIOUS"


def test_client_reads_a_fake_verdict_and_the_summary_error():
    rd = FakeRealityDefender([detail("FAKE", 97, error={"code": "E1", "detail": "x" * 400})])
    result = rd.client().get_media_detail(REQUEST_ID)
    assert result["overallStatus"] == "FAKE" and result["finalScore"] == 97
    assert map_reality_defender_status(result["overallStatus"]) == "AI_VOICE"
    # A non-string error is JSON.stringify'd (no spaces) and cut to 200 chars.
    assert result["error"] == ('{"code":"E1","detail":"' + "x" * 400)[:200]

    rd = FakeRealityDefender([detail("FAKE", 97, error="model crashed")])
    assert rd.client().get_media_detail(REQUEST_ID)["error"] == "model crashed"
    # '' is a string and comes back as is; other falsy values are no error; `[]` is truthy in JS.
    for raw, expected in ((0, None), (False, None), ("", ""), ([], "[]"), ({}, "{}")):
        body = detail("FAKE", 97)
        body["resultsSummary"]["error"] = raw
        rd = FakeRealityDefender([body])
        assert rd.client().get_media_detail(REQUEST_ID)["error"] == expected


def test_client_tolerates_a_sparse_or_non_json_detail_body():
    rd = FakeRealityDefender([{}])
    assert rd.client().get_media_detail(REQUEST_ID) == {
        "requestId": None,
        "overallStatus": None,
        "finalScore": None,
        "models": [],
        "error": None,
    }
    rd = FakeRealityDefender([{"requestId": 7, "overallStatus": 3, "models": "none", "resultsSummary": "n/a"}])
    assert rd.client().get_media_detail(REQUEST_ID)["models"] == []
    assert rd.client().get_media_detail(REQUEST_ID)["requestId"] is None
    # `encodeURIComponent(requestId)`
    rd.client().get_media_detail("a b/c?d'(e)")
    assert rd.requests[-1].url.raw_path == b"/api/media/users/a%20b%2Fc%3Fd'(e)"


def test_client_429_and_server_errors_are_retryable_and_auth_errors_are_final():
    rd = FakeRealityDefender([429, 503, 401, 404])
    client = rd.client()
    outcomes = []
    for _ in range(4):
        with pytest.raises(httpx.HTTPStatusError) as raised:
            client.get_media_detail(REQUEST_ID)
        outcomes.append((raised.value.response.status_code, is_transient_poll_error(raised.value)))
    assert outcomes == [(429, True), (503, True), (401, False), (404, False)]


def test_client_timeout_is_a_transient_no_response_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    client = RealityDefenderClient({"apiKey": "k", "timeoutMs": 50, "transport": httpx.MockTransport(handler)})
    assert str(client.http.base_url).rstrip("/") == REALITY_DEFENDER_DEFAULT_BASE_URL
    assert client.http.timeout == httpx.Timeout(0.05)
    with pytest.raises(httpx.ReadTimeout) as raised:
        client.get_media_detail(REQUEST_ID)
    assert is_transient_poll_error(raised.value) is True
    assert is_transient_poll_error(httpx.ConnectError("refused")) is True
    # Not an HTTP-layer failure at all (a malformed body, a bug): final.
    assert is_transient_poll_error(ValueError("bad body")) is False
    assert is_transient_poll_error(None) is False
    # Default timeout 30 s; `timeoutMs: 0` is axios for "none".
    assert RealityDefenderClient({"apiKey": "k"}).http.timeout == httpx.Timeout(30.0)
    assert RealityDefenderClient({"apiKey": "k", "timeoutMs": 0}).http.timeout == httpx.Timeout(None)


def test_client_presign_rejects_an_incomplete_answer():
    rd = FakeRealityDefender()
    rd.presign_answer = {"requestId": REQUEST_ID}
    with pytest.raises(RuntimeError, match=r"presign response missing response\.signedUrl"):
        rd.client().presign("a.m4a")
    rd.presign_answer = {"response": {"signedUrl": SIGNED_URL}}
    with pytest.raises(RuntimeError, match="presign response missing requestId"):
        rd.client().presign("a.m4a")
    rd.presign_answer = "<html>gateway</html>"  # not JSON
    with pytest.raises(RuntimeError, match=r"missing response\.signedUrl"):
        rd.client().presign("a.m4a")
    rd.presign_answer = {"response": {"signedUrl": SIGNED_URL}, "requestId": 42}
    assert rd.client().presign("a.m4a")["requestId"] == "42"  # String(requestId)
    rd.presign_answer = 403
    with pytest.raises(httpx.HTTPStatusError):
        rd.client().presign("a.m4a")
    rd = FakeRealityDefender()
    rd.upload_status = 403
    with pytest.raises(httpx.HTTPStatusError):
        rd.client().upload(SIGNED_URL, b"x")


def test_to_number_follows_the_ts_helper():
    assert to_number(45) == 45
    assert to_number(45.5) == 45.5
    assert to_number("56") == 56
    assert to_number(" 44.25 ") == 44.25
    assert to_number("") is None
    assert to_number("   ") is None
    assert to_number("abc") is None
    assert to_number("Infinity") is None
    assert to_number(None) is None
    assert to_number(True) is None  # typeof true !== 'number'
    assert to_number([1]) is None
    assert to_number(float("nan")) is None
    assert RD_TERMINAL_STATUSES == {"AUTHENTIC", "REAL", "SUSPICIOUS", "FAKE", "NOT_APPLICABLE", "UNABLE_TO_EVALUATE"}


# ─── pure pipeline helpers ────────────────────────────────────────────────


def test_verdict_mapping():
    assert map_reality_defender_status("FAKE") == "AI_VOICE"
    assert map_reality_defender_status("MANIPULATED") == "AI_VOICE"
    assert map_reality_defender_status("AUTHENTIC") == "REAL"
    assert map_reality_defender_status("REAL") == "REAL"
    assert map_reality_defender_status("real") == "REAL"
    assert map_reality_defender_status("SUSPICIOUS") == "VOICE_SUSPICIOUS"
    for other in ("NOT_APPLICABLE", "UNABLE_TO_EVALUATE", "ANALYZING", "", None, "whatever"):
        assert map_reality_defender_status(other) == "INSUFFICIENT_DATA"


def test_enabled_needs_the_key_and_the_switch():
    assert is_audio_pipeline_enabled({"apiKey": "k", "enabled": True}) is True
    assert is_audio_pipeline_enabled({"apiKey": "k", "enabled": False}) is False
    assert is_audio_pipeline_enabled({"apiKey": "", "enabled": True}) is False
    assert is_audio_pipeline_enabled({"apiKey": "   ", "enabled": True}) is False
    assert is_audio_pipeline_enabled({"apiKey": None, "enabled": True}) is False
    assert is_audio_pipeline_enabled({"enabled": True}) is False
    assert audio_disabled_result({"apiKey": None, "enabled": True})["reason"] == TIER4_AUDIO_NOT_CONFIGURED_REASON
    assert audio_disabled_result({"apiKey": "k", "enabled": False})["reason"] == TIER4_AUDIO_DISABLED_REASON
    # No key wins over the switch.
    assert audio_disabled_result({"apiKey": " ", "enabled": False})["reason"] == TIER4_AUDIO_NOT_CONFIGURED_REASON


# ─── run_audio_pipeline ───────────────────────────────────────────────────


class FakeMedia:
    """Stands in for `Tier4MediaSource`: `load()` returns the session-media dict."""

    def __init__(self, media: Any = None, error: Optional[Exception] = None) -> None:
        self.media = media
        self.error = error
        self.loads = 0

    def load(self) -> Any:
        self.loads += 1
        if self.error:
            raise self.error
        return self.media


class Clock:
    """A fake `Date.now()` that only moves when the pipeline sleeps."""

    def __init__(self) -> None:
        self.now = 1_000_000
        self.sleeps: list[float] = []

    def sleep(self, ms: float) -> None:
        self.sleeps.append(ms)
        self.now += ms


@pytest.fixture
def media_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A local media directory (`properties.media_dir`) with three recorded answers."""
    from buddy.services.buddy.media_service import MediaService

    root = (tmp_path / "media").resolve()
    (root / "s1" / "utterances").mkdir(parents=True)
    for n in (1, 2, 3):
        (root / "s1" / "utterances" / f"turn{n}.webm").write_bytes(f"clip-{n}".encode())
    monkeypatch.setattr(MediaService, "root", lambda self: root)
    return root


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(audio_pipeline, "_now_ms", lambda: fake.now)
    return fake


@pytest.fixture
def ffmpeg(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """A stand-in ffmpeg: records every argv and writes the output file."""
    calls: list[list[str]] = []

    def run(args: Any) -> None:
        calls.append(list(args))
        Path(args[-1]).write_bytes(b"merged-audio" if args[-1].endswith(".m4a") else b"wav")

    monkeypatch.setattr(audio_pipeline, "_run_ffmpeg", run)
    return calls


def session_media(clips: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    if clips is None:
        clips = [
            {"sequenceNum": 2, "audioUrl": "/api/buddy/media/s1/utterances/turn1.webm", "audioFormat": "webm"},
            {"sequenceNum": 4, "audioUrl": "/api/buddy/media/s1/utterances/turn2.webm", "audioFormat": "webm"},
            {"sequenceNum": 6, "audioUrl": None, "audioFormat": None},  # signing failed upstream: skipped
            {"sequenceNum": 8, "audioUrl": "/api/buddy/media/s1/utterances/turn3.webm", "audioFormat": None},
        ]
    return {
        "sessionId": "s1",
        "developerId": 7,
        "profilePicUrl": None,
        "videoRecordingUrl": None,
        "alanInterview": {"sessionId": "s1", "faceSnapshots": [], "candidateAudio": clips, "screenSnapshots": []},
    }


def context(rd: Optional[FakeRealityDefender], media: Any, clock: Optional[Clock] = None, **config: Any) -> dict[str, Any]:
    ctx: dict[str, Any] = {
        "sessionId": "s1",
        "media": media if isinstance(media, FakeMedia) else FakeMedia(media),
        "logger": logging.getLogger("test.tier4.audio"),
        "config": {"apiKey": "rd-key", "enabled": True, "baseUrl": BASE_URL, **config},
    }
    if rd is not None:
        ctx["client"] = rd.client()
    if clock is not None:
        ctx["sleep"] = clock.sleep
    return ctx


def test_pipeline_not_configured_is_not_checked_without_touching_anything():
    media = FakeMedia(session_media())
    result = run_audio_pipeline(context(None, media, apiKey=None))
    assert result == {
        "pipeline": "audio",
        "status": "disabled",
        "finalVerdict": "NOT_CHECKED",
        "reason": TIER4_AUDIO_NOT_CONFIGURED_REASON,
        "latencyMs": 0,
    }
    assert run_audio_pipeline(context(None, media, apiKey="  "))["reason"] == TIER4_AUDIO_NOT_CONFIGURED_REASON
    assert media.loads == 0


def test_pipeline_disabled_by_the_kill_switch():
    media = FakeMedia(session_media())
    result = run_audio_pipeline(context(None, media, enabled=False))
    assert result == {
        "pipeline": "audio",
        "status": "disabled",
        "finalVerdict": "NOT_CHECKED",
        "reason": TIER4_AUDIO_DISABLED_REASON,
        "latencyMs": 0,
    }
    assert media.loads == 0


def test_pipeline_media_lookup_failure(clock):
    result = run_audio_pipeline(context(None, FakeMedia(error=RuntimeError("db down"))))
    assert result == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "ve_media: db down",
        "latencyMs": 0,
    }


@pytest.mark.parametrize(
    "media",
    [
        None,
        {"alanInterview": None},
        {"alanInterview": {}},
        session_media([]),
        session_media([{"sequenceNum": 1, "audioUrl": None, "audioFormat": None}, {"sequenceNum": 2, "audioUrl": ""}]),
    ],
)
def test_pipeline_no_clips(media, clock):
    assert run_audio_pipeline(context(None, media)) == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "no_candidate_audio",
        "clipsTotal": 0,
        "clipsMerged": 0,
        "latencyMs": 0,
    }


def test_pipeline_no_clip_could_be_downloaded(media_root, clock, caplog):
    media = session_media(
        [
            {"sequenceNum": 1, "audioUrl": "/api/buddy/media/s1/utterances/missing.webm", "audioFormat": "webm"},
            {"sequenceNum": 2, "audioUrl": "/api/buddy/media/../../etc/passwd", "audioFormat": "webm"},
            {"sequenceNum": 3, "audioUrl": "/etc/hosts", "audioFormat": "webm"},  # outside the media root
        ]
    )
    (media_root / "s1" / "utterances" / "empty.webm").write_bytes(b"")
    media["alanInterview"]["candidateAudio"].append(
        {"sequenceNum": 4, "audioUrl": "/api/buddy/media/s1/utterances/empty.webm", "audioFormat": "webm"}
    )
    with caplog.at_level(logging.WARNING, logger="test.tier4.audio"):
        result = run_audio_pipeline(context(None, media))
    assert result == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "no_clips_downloaded",
        "clipsTotal": 4,
        "clipsMerged": 0,
        "latencyMs": 0,
    }
    # Three failed downloads are logged; the empty clip is skipped silently.
    assert caplog.text.count("[tier4/audio] clip download failed") == 3


def test_pipeline_ffmpeg_missing_is_insufficient_data_not_an_exception(media_root, clock, monkeypatch, caplog):
    scratch: list[str] = []
    real_mkdtemp = audio_pipeline.tempfile.mkdtemp

    def mkdtemp(**kwargs: Any) -> str:
        scratch.append(real_mkdtemp(**kwargs))
        return scratch[-1]

    def no_ffmpeg(argv: list[str], **kwargs: Any) -> None:
        assert argv[0] == "ffmpeg"
        raise FileNotFoundError(2, "No such file or directory", "ffmpeg")

    monkeypatch.setattr(audio_pipeline.tempfile, "mkdtemp", mkdtemp)
    monkeypatch.setattr(audio_pipeline.subprocess, "run", no_ffmpeg)
    rd = FakeRealityDefender()
    with caplog.at_level(logging.WARNING, logger="test.tier4.audio"):
        result = run_audio_pipeline(context(rd, session_media()))
    assert result == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "merge_failed",
        "clipsTotal": 3,
        "clipsMerged": 3,
        "latencyMs": 0,
    }
    assert caplog.text.count("[tier4/audio] clip decode failed; skipped") == 3
    assert rd.requests == []  # nothing was sent to Reality Defender
    assert scratch and not os.path.exists(scratch[0])  # the scratch directory is removed


@pytest.mark.skipif(shutil.which("ffmpeg") is not None, reason="ffmpeg is installed on this machine")
def test_pipeline_on_a_machine_without_ffmpeg(media_root):
    """The real `subprocess` path, no stubs: this machine has no ffmpeg binary."""
    result = run_audio_pipeline(context(FakeRealityDefender(), session_media()))
    assert (result["status"], result["finalVerdict"], result["error"]) == ("error", "INSUFFICIENT_DATA", "merge_failed")
    assert (result["clipsTotal"], result["clipsMerged"]) == (3, 3)


def test_pipeline_real_voice_end_to_end(media_root, clock, ffmpeg):
    rd = FakeRealityDefender([detail("ANALYZING"), detail("AUTHENTIC", 7, models=[{"name": "m", "status": "ANALYZING"}]), detail("AUTHENTIC", 7)])
    result = run_audio_pipeline(context(rd, session_media(), clock))
    assert result == {
        "pipeline": "audio",
        "status": "ok",
        "finalVerdict": "REAL",
        "requestId": REQUEST_ID,
        "rdStatus": "AUTHENTIC",
        "rdScore": 7,
        "rdModels": [{"name": "rd-voice", "status": "AUTHENTIC", "finalScore": 7}],
        "clipsTotal": 3,
        "clipsMerged": 3,
        # Two non-terminal polls (ANALYZING, then a model still ANALYZING) → two sleeps.
        "latencyMs": 2 * RD_POLL_INTERVAL_MS,
    }
    assert clock.sleeps == [RD_POLL_INTERVAL_MS, RD_POLL_INTERVAL_MS]
    assert json.loads(rd.requests[0].content) == {"fileName": "buddy-s1.m4a"}
    assert rd.uploaded == b"merged-audio"

    # ffmpeg: one decode per clip to 16 kHz mono WAV, then one concat → AAC/m4a.
    decodes, concat = ffmpeg[:3], ffmpeg[3]
    work_dir = os.path.dirname(concat[-1])
    names = ["clip_0002.webm", "clip_0004.webm", "clip_0008.bin"]
    for call, name in zip(decodes, names):
        clip = os.path.join(work_dir, name)
        assert call == ["-y", "-hide_banner", "-loglevel", "error", "-i", clip, "-ac", "1", "-ar", "16000", "-vn", "-f", "wav", f"{clip}.wav"]
    assert concat == [
        "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
        "-i", os.path.join(work_dir, "clips.txt"),
        "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-ar", "16000",
        os.path.join(work_dir, "merged.m4a"),
    ]  # fmt: skip
    assert not os.path.exists(work_dir)


@pytest.mark.parametrize(
    ("status", "score", "verdict"),
    [("FAKE", 91, "AI_VOICE"), ("SUSPICIOUS", 50, "VOICE_SUSPICIOUS"), ("REAL", 3, "REAL"), ("AUTHENTIC", 0, "REAL")],
)
def test_pipeline_verdict_mapping(status, score, verdict, media_root, clock, ffmpeg):
    result = run_audio_pipeline(context(FakeRealityDefender([detail(status, score)]), session_media(), clock))
    assert (result["status"], result["finalVerdict"]) == ("ok", verdict)
    assert (result["rdStatus"], result["rdScore"]) == (status, score)
    assert "error" not in result and "reason" not in result


@pytest.mark.parametrize("status", ["UNABLE_TO_EVALUATE", "NOT_APPLICABLE"])
def test_pipeline_terminal_but_unusable_status(status, media_root, clock, ffmpeg):
    rd = FakeRealityDefender([detail(status, None, error="audio too short")])
    result = run_audio_pipeline(context(rd, session_media(), clock))
    assert result == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": f"rd_{status.lower()}",
        "reason": "audio too short",
        "requestId": REQUEST_ID,
        "rdStatus": status,
        "rdScore": None,
        "rdModels": [{"name": "rd-voice", "status": status, "finalScore": None}],
        "clipsTotal": 3,
        "clipsMerged": 3,
        "latencyMs": 0,
    }


def test_pipeline_rides_out_429_and_transient_failures(media_root, clock, ffmpeg, caplog):
    rd = FakeRealityDefender([429, 503, httpx.ConnectError("connection reset"), 429, detail("FAKE", 88)])
    with caplog.at_level(logging.WARNING, logger="test.tier4.audio"):
        result = run_audio_pipeline(context(rd, session_media(), clock))
    assert (result["status"], result["finalVerdict"], result["rdScore"]) == ("ok", "AI_VOICE", 88)
    assert rd.poll_count == 5
    assert clock.sleeps == [RD_POLL_INTERVAL_MS] * 4
    assert caplog.text.count("Reality Defender poll failed transiently; retrying") == 4


def test_pipeline_poll_timeout(media_root, clock, ffmpeg):
    rd = FakeRealityDefender([detail("ANALYZING")])
    result = run_audio_pipeline(context(rd, session_media(), clock))
    assert result == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "rd_timeout",
        "reason": "Reality Defender did not finish within 150s",
        "requestId": REQUEST_ID,
        "clipsTotal": 3,
        "clipsMerged": 3,
        "latencyMs": RD_POLL_TIMEOUT_MS,
    }
    # 150 s budget at a 5 s cadence: 30 polls.
    assert rd.poll_count == RD_POLL_TIMEOUT_MS // RD_POLL_INTERVAL_MS == 30

    # A key that is rate-limited for the whole budget ends the same way.
    rd = FakeRealityDefender([429])
    result = run_audio_pipeline(context(rd, session_media(), clock))
    assert (result["error"], result["finalVerdict"]) == ("rd_timeout", "INSUFFICIENT_DATA")
    assert rd.poll_count == 30


def test_pipeline_final_poll_error_and_upload_errors(media_root, clock, ffmpeg):
    rd = FakeRealityDefender([401])
    result = run_audio_pipeline(context(rd, session_media(), clock))
    assert result == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "rd_poll: Request failed with status code 401",
        "requestId": REQUEST_ID,
        "clipsTotal": 3,
        "clipsMerged": 3,
        "latencyMs": 0,
    }
    assert rd.poll_count == 1 and clock.sleeps == []

    rd = FakeRealityDefender()
    rd.upload_status = 403
    result = run_audio_pipeline(context(rd, session_media(), clock))
    # The presign succeeded, so the request id is kept; the signed URL never reaches the result.
    assert result["error"] == "rd_upload: Request failed with status code 403"
    assert result["requestId"] == REQUEST_ID
    assert "secret-signature" not in json.dumps(result)
    assert rd.poll_count == 0

    rd = FakeRealityDefender()
    rd.presign_answer = {"response": {}, "requestId": REQUEST_ID}
    result = run_audio_pipeline(context(rd, session_media(), clock))
    assert result["error"] == "rd_upload: Reality Defender presign response missing response.signedUrl"
    assert result["requestId"] is None
    assert (result["status"], result["finalVerdict"]) == ("error", "INSUFFICIENT_DATA")


def test_pipeline_refuses_audio_over_the_reality_defender_cap(media_root, clock, monkeypatch):
    def huge(args: Any) -> None:
        with open(args[-1], "wb") as handle:
            if args[-1].endswith(".m4a"):
                handle.truncate(RD_MAX_AUDIO_BYTES + 1)

    monkeypatch.setattr(audio_pipeline, "_run_ffmpeg", huge)
    rd = FakeRealityDefender()
    result = run_audio_pipeline(context(rd, session_media(), clock))
    assert result == {
        "pipeline": "audio",
        "status": "error",
        "finalVerdict": "INSUFFICIENT_DATA",
        "error": "audio_too_large",
        "reason": f"merged audio {RD_MAX_AUDIO_BYTES + 1} bytes exceeds the 20 MB Reality Defender cap",
        "clipsTotal": 3,
        "clipsMerged": 3,
        "latencyMs": 0,
    }
    assert rd.requests == []


def test_pipeline_builds_its_own_client_from_the_config(media_root, clock, ffmpeg, monkeypatch):
    built: list[dict[str, Any]] = []
    rd = FakeRealityDefender([detail("REAL", 1)])

    def factory(args: dict[str, Any]) -> RealityDefenderClient:
        built.append(dict(args))
        return RealityDefenderClient({**args, "transport": rd.transport})

    monkeypatch.setattr(audio_pipeline, "RealityDefenderClient", factory)
    ctx = context(None, session_media(), clock)
    assert run_audio_pipeline(ctx)["finalVerdict"] == "REAL"
    assert built == [{"apiKey": "rd-key", "baseUrl": BASE_URL}]
    assert rd.requests[0].headers["x-api-key"] == "rd-key"
    ctx["config"] = {"apiKey": "rd-key", "enabled": True, "baseUrl": None}
    assert run_audio_pipeline(ctx)["finalVerdict"] == "REAL"
    assert built[1] == {"apiKey": "rd-key"}  # `baseUrl ?? undefined` → the client's default


def test_pipeline_survives_some_clips_failing(media_root, clock, monkeypatch):
    """A clip that cannot be fetched or decoded is skipped; the rest are still analysed."""
    calls: list[list[str]] = []

    def flaky(args: Any) -> None:
        calls.append(list(args))
        if args[-1].endswith("clip_0004.webm.wav"):
            raise subprocess.CalledProcessError(1, "ffmpeg", stderr=b"Invalid data found when processing input")
        Path(args[-1]).write_bytes(b"merged" if args[-1].endswith(".m4a") else b"wav")

    monkeypatch.setattr(audio_pipeline, "_run_ffmpeg", flaky)
    media = session_media()
    media["alanInterview"]["candidateAudio"].append(
        {"sequenceNum": 10, "audioUrl": "/api/buddy/media/s1/utterances/gone.webm", "audioFormat": "webm"}
    )
    result = run_audio_pipeline(context(FakeRealityDefender([detail("REAL", 2)]), media, clock))
    assert (result["finalVerdict"], result["clipsTotal"], result["clipsMerged"]) == ("REAL", 4, 3)
    assert len(calls) == 4  # three decodes (one failing) + the concat


def test_merge_clips_quotes_the_concat_list_and_reports_failures(tmp_path):
    logged: list[tuple[str, dict[str, Any]]] = []
    original = audio_pipeline._run_ffmpeg
    calls: list[list[str]] = []

    def run(args: Any) -> None:
        calls.append(list(args))
        Path(args[-1]).write_bytes(b"x")

    work_dir = tmp_path / "it's here"
    work_dir.mkdir()
    clips = [str(work_dir / "clip_0001.webm"), str(work_dir / "clip_0002.m4a")]
    audio_pipeline._run_ffmpeg = run
    try:
        merged = merge_clips(clips, str(work_dir), lambda msg, extra=None: logged.append((msg, extra or {})))
        assert merged == str(work_dir / "merged.m4a")
        def quoted(name: str) -> str:  # the OS's own separator: ffmpeg accepts either on Windows
            return str(work_dir / name).replace("'", "'\\''")

        assert (work_dir / "clips.txt").read_text() == (
            f"file '{quoted('clip_0001.webm.wav')}'\nfile '{quoted('clip_0002.m4a.wav')}'"
        )
        assert logged == []

        def failing(args: Any) -> None:
            if args[-1].endswith(".m4a"):
                raise subprocess.CalledProcessError(1, "ffmpeg", stderr=b"E" * 500)
            Path(args[-1]).write_bytes(b"x")

        audio_pipeline._run_ffmpeg = failing
        assert merge_clips(clips, str(work_dir), lambda msg, extra=None: logged.append((msg, extra or {}))) is None
        assert logged[0][0] == "clip concat failed"
        assert logged[0][1]["stderr"] == "E" * 300

        def always_failing(args: Any) -> None:
            raise subprocess.TimeoutExpired("ffmpeg", 120)

        audio_pipeline._run_ffmpeg = always_failing
        logged.clear()
        assert merge_clips(clips, str(work_dir), lambda msg, extra=None: logged.append((msg, extra or {}))) is None
        assert [entry[0] for entry in logged] == ["clip decode failed; skipped"] * 2
        assert logged[0][1]["clip"] == "clip_0001.webm" and logged[0][1]["stderr"] == ""
    finally:
        audio_pipeline._run_ffmpeg = original


def test_local_clip_urls_resolve_inside_the_media_root_only(media_root):
    resolve: Callable[[str], Optional[Path]] = audio_pipeline._local_clip_path
    expected = media_root / "s1" / "utterances" / "turn1.webm"
    assert resolve("/api/buddy/media/s1/utterances/turn1.webm") == expected
    assert resolve("/api/buddy/media/s1/utterances/turn1.webm?v=2#t=1") == expected
    assert resolve("/api/buddy/media/s1/utterances/turn%31.webm") == expected
    assert resolve(str(expected)) == expected  # a filesystem path under the media root
    assert resolve("s1/utterances/turn1.webm") == expected  # an object key
    assert resolve(expected.as_uri()) == expected
    assert resolve("https://storage.example.test/signed/clip.webm") is None  # fetched over HTTP
    assert resolve("HTTP://localhost:8000/api/buddy/media/s1/x.webm") is None
    for outside in ("/api/buddy/media/../secret.webm", "/etc/hosts", "../secret.webm", str(media_root.parent / "x")):
        with pytest.raises(ValueError):
            resolve(outside)
    assert audio_pipeline._fetch_clip("/api/buddy/media/s1/utterances/turn2.webm") == b"clip-2"


# ─── parity with the ORIGINAL TypeScript (skipped without the Node harness) ───

from tests.parity._bridge_ext import ts_call_batch_ext  # noqa: E402
from tests.parity.ts_bridge import requires_ts  # noqa: E402

TS_AUDIO = "server/services/alan/brain/tier4/AudioPipeline"
TS_CLIENT = "server/services/alan/brain/tier4/RealityDefenderClient"

# The TS client with its axios instance swapped for an echo: the JSON passed as
# the request id / file name comes back as the response body, so the
# normalisation code runs on arbitrary bodies. The Python client gets the same
# echo as an httpx transport.
ECHO_HTTP = """
self.http = {
  get: async (url) => ({ data: JSON.parse(decodeURIComponent(url.slice('/api/media/users/'.length))) }),
  post: async (url, body) => ({ data: JSON.parse(body.fileName) }),
};
"""


def echo_client() -> RealityDefenderClient:
    from urllib.parse import unquote

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            body = unquote(request.url.raw_path.decode("ascii")[len("/api/media/users/") :])
        else:
            body = json.loads(request.content)["fileName"]
        return httpx.Response(200, content=body.encode("utf-8"), headers={"content-type": "application/json"})

    return RealityDefenderClient({"apiKey": "k", "baseUrl": BASE_URL, "transport": httpx.MockTransport(handler)})


def json_values(rng: Any) -> list[Any]:
    return [
        None, True, False, 0, 1, -3, 44, 45.5, 56, 100, 1e20, "", " ", "0", "45", " 55.5 ", "5.", ".5", "+7", "-0",
        "0x1A", "1e3", "1_000", "12abc", "Infinity", "-Infinity", "NaN", "nan", "inf", " 12﻿", "٣",
        "authentic", "Fake", "SUSPICIOUS", "analyzing", "straße", "ǆ", "ﬁ", "😀 ok", [], {}, [1], ["x", None],
        {"a": 1, "b": [True, None, "é"]}, {"code": "E" * rng.randint(0, 300), "n": 1.5},
    ]  # fmt: skip


@requires_ts
def test_parity_pure_audio_helpers():
    import random

    rng = random.Random(21)
    statuses = [[v] for v in json_values(rng) if v is None or isinstance(v, str)]
    statuses += [[s] for s in ("FAKE", "fake", "MANIPULATED", "AUTHENTIC", "REAL", "Real", "SUSPICIOUS", "NOT_APPLICABLE", "UNABLE_TO_EVALUATE", "ANALYZING")]
    assert ts_call_batch_ext(TS_AUDIO, "mapRealityDefenderStatus", statuses) == [
        map_reality_defender_status(*args) for args in statuses
    ]
    configs = [
        [{"apiKey": key, "enabled": enabled, "baseUrl": None}]
        for key in (None, "", " ", "\t﻿", "k", " k ")
        for enabled in (True, False)
    ] + [[{"enabled": True}], [{"enabled": False}]]
    assert ts_call_batch_ext(TS_AUDIO, "isAudioPipelineEnabled", configs) == [
        is_audio_pipeline_enabled(*args) for args in configs
    ]
    assert ts_call_batch_ext(TS_AUDIO, "audioDisabledResult", configs) == [audio_disabled_result(*args) for args in configs]


@requires_ts
def test_parity_reality_defender_response_normalisation():
    import random

    rng = random.Random(22)
    values = json_values(rng)

    def body() -> Any:
        shape = rng.random()
        if shape < 0.08:
            return rng.choice(values)  # not even an object
        out: dict[str, Any] = {}
        if rng.random() < 0.9:
            out["requestId"] = rng.choice(values)
        if rng.random() < 0.9:
            out["overallStatus"] = rng.choice(values)
        if rng.random() < 0.9:
            summary: Any = rng.choice(values) if rng.random() < 0.15 else {}
            if isinstance(summary, dict):
                summary = {}
                if rng.random() < 0.8:
                    summary["metadata"] = rng.choice(values) if rng.random() < 0.2 else {"finalScore": rng.choice(values)}
                if rng.random() < 0.6:
                    summary["error"] = rng.choice(values)
            out["resultsSummary"] = summary
        if rng.random() < 0.9:
            if rng.random() < 0.15:
                out["models"] = rng.choice(values)
            else:
                out["models"] = [
                    rng.choice(values)
                    if rng.random() < 0.2
                    else {"name": rng.choice(values), "status": rng.choice(values), "finalScore": rng.choice(values)}
                    for _ in range(rng.randint(0, 4))
                ]
        return out

    client = echo_client()
    bodies = [json.dumps(body(), ensure_ascii=False) for _ in range(600)]
    expected = ts_call_batch_ext(TS_CLIENT, "proto:RealityDefenderClient.getMediaDetail", [[b] for b in bodies], prelude=ECHO_HTTP)
    mismatches = [(b, client.get_media_detail(b), e) for b, e in zip(bodies, expected) if client.get_media_detail(b) != e]
    assert not mismatches, f"{len(mismatches)}/600; first: {mismatches[0]}"

    def presign_body() -> Any:
        if rng.random() < 0.08:
            return rng.choice(values)
        out: dict[str, Any] = {}
        if rng.random() < 0.9:
            out["requestId"] = rng.choice(values + ["req-1"] * 20)
        if rng.random() < 0.9:
            out["response"] = (
                rng.choice(values) if rng.random() < 0.15 else {"signedUrl": rng.choice(values + ["https://s3/x"] * 20)}
            )
        return out

    bodies = [json.dumps(presign_body(), ensure_ascii=False) for _ in range(600)]
    expected = ts_call_batch_ext(TS_CLIENT, "proto:RealityDefenderClient.presign", [[b] for b in bodies], prelude=ECHO_HTTP)
    accepted = 0
    for b, e in zip(bodies, expected):
        try:
            actual: Any = client.presign(b)
            accepted += 1
        except RuntimeError as err:
            actual = {"__error__": str(err)}
        if "__error__" in e:
            e = {"__error__": e["__error__"]}
        assert actual == e, (b, actual, e)
    assert 50 < accepted < 550  # both branches really ran
