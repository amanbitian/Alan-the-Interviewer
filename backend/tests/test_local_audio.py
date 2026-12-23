"""Local audio path: server speech-to-text (Whisper), the device-check speech
test, and per-reply audio timing.

No model, microphone or network is used: the Whisper model is a stand-in, and
the API part runs in a subprocess on a throwaway SQLite database.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import textwrap
import wave
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def _wav(seconds: float = 0.5, rate: int = 8000) -> bytes:
    """A real (silent) wav file, so the decoder has something valid to read."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return out.getvalue()


class _Seg:
    def __init__(self, text: str) -> None:
        self.text = text


class _Model:
    def __init__(self, text: str = " hello there ") -> None:
        self.text = text
        self.calls: list[tuple[object, dict]] = []

    def transcribe(self, source, **kw):
        self.calls.append((source, kw))
        return [_Seg(self.text)], None


@pytest.fixture
def stt(monkeypatch):
    from buddy import config
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    def configure(provider: str = "auto", installed: bool = True, **env: str):
        monkeypatch.setenv("BUDDY_STT_PROVIDER", provider)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(SpeechToTextService, "is_whisper_installed", staticmethod(lambda: installed))
        config.get_properties.cache_clear()
        return SpeechToTextService()

    yield configure
    monkeypatch.undo()
    config.get_properties.cache_clear()


# ── provider selection ───────────────────────────────────────────────────────
def test_default_provider_is_auto(monkeypatch):
    from buddy.config import SpeechConfig

    for setting in ("BUDDY_STT_PROVIDER", "BUDDY_WHISPER_PRELOAD", "BUDDY_WHISPER_COMPUTE_TYPE", "BUDDY_WHISPER_DEVICE"):
        monkeypatch.delenv(setting, raising=False)
    cfg = SpeechConfig()
    assert cfg.stt_provider == "auto"
    assert cfg.whisper_preload is True and cfg.whisper_compute_type == "int8" and cfg.whisper_device == "auto"


@pytest.mark.parametrize(
    "provider,installed,expected",
    [
        ("auto", True, "whisper"),
        ("auto", False, "client"),
        ("whisper", False, "client"),
        ("client", True, "client"),
    ],
)
def test_effective_provider(stt, provider, installed, expected):
    svc = stt(provider, installed)
    assert svc.effective_provider() == expected
    status = svc.status()
    assert status["provider"] == expected and status["configuredProvider"] == provider
    assert status["whisperAvailable"] is installed and status["modelLoaded"] is False


# ── decoding ─────────────────────────────────────────────────────────────────
def test_decode_audio_resamples_to_16k_mono_float():
    np = pytest.importorskip("numpy")
    pytest.importorskip("av")
    from buddy.services.buddy.speech_to_text_service import WHISPER_SAMPLE_RATE, decode_audio

    samples = decode_audio(_wav(seconds=0.5, rate=8000))
    assert samples.dtype == np.float32 and samples.ndim == 1
    assert abs(len(samples) - WHISPER_SAMPLE_RATE // 2) < 400  # 0.5 s, resampled 8 kHz → 16 kHz
    with pytest.raises(Exception):
        decode_audio(b"not audio")


def test_transcribe_gives_the_model_decoded_samples_not_a_file(stt, monkeypatch):
    """faster-whisper's own file loader fails with newer PyAV releases, so the
    samples are decoded here and handed over as an array."""
    np = pytest.importorskip("numpy")
    pytest.importorskip("av")
    svc = stt("auto")
    model = _Model()
    monkeypatch.setattr(svc, "_get_model", lambda: model)
    out = svc.transcribe(_wav(seconds=0.5), "audio/wav")
    assert out["text"] == "hello there" and out["provider"] == "whisper"
    assert out["audioSeconds"] == 0.5 and out["latencyMs"] >= 0
    source, kwargs = model.calls[0]
    assert isinstance(source, np.ndarray)
    assert kwargs["vad_filter"] is True and kwargs["condition_on_previous_text"] is False
    assert kwargs["language"] == "en"


def test_transcribe_falls_back_to_the_library_loader_when_decoding_fails(stt, monkeypatch):
    svc = stt("auto")
    seen = {}

    class _PathModel:
        def transcribe(self, source, **kw):
            seen["bytes"] = Path(source).read_bytes()
            seen["suffix"] = Path(source).suffix
            seen["path"] = source
            return [_Seg("ok")], None

    monkeypatch.setattr(svc, "_get_model", lambda: _PathModel())
    out = svc.transcribe(b"not audio", "audio/ogg;codecs=opus")
    assert out["text"] == "ok" and out["audioSeconds"] is None
    assert seen["bytes"] == b"not audio" and seen["suffix"] == ".ogg"
    assert not Path(seen["path"]).exists()  # temp file removed


def test_empty_recording_is_an_empty_transcript_without_calling_the_model(stt, monkeypatch):
    pytest.importorskip("av")
    svc = stt("auto")
    model = _Model()
    monkeypatch.setattr(svc, "_get_model", lambda: model)
    out = svc.transcribe(_wav(seconds=0), "audio/wav")
    assert out["text"] == "" and model.calls == []


def test_a_failing_model_never_raises(stt, monkeypatch):
    svc = stt("auto")

    class _Broken:
        def transcribe(self, source, **kw):
            raise RuntimeError("boom")

    monkeypatch.setattr(svc, "_get_model", lambda: _Broken())
    assert svc.transcribe(_wav(), "audio/wav") is None
    assert stt("client").transcribe(_wav(), "audio/wav") is None


# ── model loading ────────────────────────────────────────────────────────────
def _fake_faster_whisper(monkeypatch, *, cached: bool):
    import types

    built: list[dict] = []

    class WhisperModel:
        def __init__(self, name, **kw):
            built.append({"name": name, **kw})
            if kw.get("local_files_only") and not cached:
                raise RuntimeError("not in the local cache")

        def transcribe(self, source, **kw):
            return [], None

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = WhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    return built


def test_model_loads_from_the_local_cache_first(stt, monkeypatch):
    built = _fake_faster_whisper(monkeypatch, cached=True)
    svc = stt("auto", BUDDY_WHISPER_MODEL="small.en", BUDDY_WHISPER_CPU_THREADS="6", BUDDY_WHISPER_DEVICE="cpu")
    assert svc._get_model() is not None
    assert built == [
        {"name": "small.en", "local_files_only": True, "device": "cpu", "compute_type": "int8", "cpu_threads": 6}
    ]
    status = svc.status()
    assert status["modelLoaded"] is True and status["modelLoadMs"] is not None and status["modelError"] is None


def test_model_is_downloaded_only_when_it_is_not_cached(stt, monkeypatch):
    built = _fake_faster_whisper(monkeypatch, cached=False)
    svc = stt("auto")
    assert svc._get_model() is not None
    assert [b.get("local_files_only", False) for b in built] == [True, False]


def test_a_load_failure_is_remembered_and_reported(stt, monkeypatch):
    svc = stt("auto")
    attempts = []

    def _fail(name):
        attempts.append(name)
        raise RuntimeError("no model")

    monkeypatch.setattr(type(svc), "_build_model", staticmethod(_fail))
    assert svc._get_model() is None and svc._get_model() is None
    assert len(attempts) == 1  # not retried on every answer
    assert svc.status()["modelError"] == "no model"
    assert svc.transcribe(_wav(), "audio/wav") is None


def test_warm_up_loads_the_model_once_and_is_a_no_op_when_off(stt, monkeypatch):
    pytest.importorskip("numpy")
    built = _fake_faster_whisper(monkeypatch, cached=True)
    svc = stt("auto")
    assert svc.warm_up(background=False) is True
    assert len(built) == 1 and svc.status()["modelLoaded"] is True
    assert svc.warm_up(background=False) is False  # already started

    off = stt("client")
    assert off.warm_up(background=False) is False and off.status()["modelLoaded"] is False


# ── speech check + timing helpers ────────────────────────────────────────────
def test_speech_match_ratio():
    from buddy.api.buddy_sessions import speech_match_ratio

    expected = "I am ready to start my interview"
    assert speech_match_ratio(expected, "I am ready to start my interview.") == 1.0
    assert speech_match_ratio(expected, "I'm ready to start the interview") == 0.57
    assert speech_match_ratio(expected, "") == 0.0
    assert speech_match_ratio("", "anything") is None and speech_match_ratio(None, "x") is None


def test_client_timing_is_derived_from_the_browser_timestamps():
    from buddy.services.buddy.local_turn_timing_service import client_timing_from_timestamps

    out = client_timing_from_timestamps(
        {
            "lastSpeechAt": "2026-11-27T10:00:00.000Z",
            "answerSubmittedAt": "2026-11-27T10:00:02.240Z",
            "responseReceivedAt": "2026-11-27T10:00:05.240+00:00",
            "playbackStartedAt": "2026-11-27T10:00:05.400Z",
            "playbackVia": "speech",
            "voiceName": "Samantha",
            "voiceLocal": True,
        }
    )
    assert out == {
        "end_of_speech_wait_ms": 2240,
        "round_trip_ms": 3000,
        "speech_start_delay_ms": 160,
        "total_silence_ms": 5400,
        "playback_via": "speech",
        "voice_name": "Samantha",
        "voice_local": 1,
    }
    # A silent turn has no "last speech": the silence is measured from the submit.
    silent = client_timing_from_timestamps(
        {"answerSubmittedAt": "2026-11-27T10:00:00Z", "playbackStartedAt": "2026-11-27T10:00:04Z"}
    )
    assert silent["end_of_speech_wait_ms"] is None and silent["total_silence_ms"] == 4000
    assert silent["voice_local"] is None and silent["playback_via"] is None
    # A span that is negative or absurd (clock change, sleeping laptop) is dropped.
    odd = client_timing_from_timestamps(
        {
            "lastSpeechAt": "2026-11-27T10:00:05Z",
            "answerSubmittedAt": "2026-11-27T10:00:00Z",
            "responseReceivedAt": "2026-11-27T12:00:00Z",
            "playbackStartedAt": "not a date",
        }
    )
    assert odd["end_of_speech_wait_ms"] is None and odd["round_trip_ms"] is None
    assert odd["total_silence_ms"] is None


# ── API (subprocess, throwaway database) ─────────────────────────────────────
API_SCRIPT = textwrap.dedent(
    r'''
    import base64, json, time, uuid

    from buddy.db import db_session, init_db
    init_db()
    from scripts.seed import DEMO_USER_ID, seed
    seed()

    from fastapi.testclient import TestClient
    from buddy.container import Container
    from buddy.main import app
    from buddy.models.buddy import BuddyInterviewTurn, BuddyLocalTurnTiming
    from buddy.services.buddy.claim_extraction_service import ClaimExtractionService
    from buddy.services.buddy.local_turn_timing_service import record_server_timing
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    class NoopClaims:
        def enqueue(self, session_id): pass

    class FakeStt:
        """Stands in for Whisper; `mode` picks what the server 'hears'."""
        mode = "whisper"
        def status(self):
            return {"provider": "client" if self.mode == "off" else "whisper", "configuredProvider": "auto",
                    "whisperAvailable": True, "model": "base.en", "modelLoaded": self.mode != "off",
                    "modelLoading": False, "modelLoadMs": 400, "modelError": None}
        def transcribe(self, audio, mime):
            if self.mode in ("off", "failed"):
                return None
            text = "" if self.mode == "silent" else "I am ready to start my interview."
            return {"text": text, "provider": "whisper", "latencyMs": 300, "audioSeconds": 2.0}

    Container.set(ClaimExtractionService, NoopClaims())
    stt = FakeStt()
    Container.set(SpeechToTextService, stt)
    SENTENCE = "I am ready to start my interview"
    AUDIO = base64.b64encode(b"x" * 2000).decode()

    with TestClient(app) as client:
        token = client.post("/api/local/login", json={"userId": DEMO_USER_ID}).json()["data"]["token"]
        headers = {"Authorization": f"Bearer {token}"}
        tc = client.get("/api/local/assignments", params={"userId": DEMO_USER_ID}).json()["data"][0]["trackChallengeId"]
        r = client.post("/api/buddy/sessions", json={"trackChallengeId": tc, "consentSigned": True}, headers=headers)
        assert r.status_code == 200, r.text
        sid = r.json()["data"]["sessionId"]

        def check(mode, client_text=None):
            stt.mode = mode
            body = {"audio": AUDIO, "mimeType": "audio/webm;codecs=opus", "expectedText": SENTENCE}
            if client_text is not None:
                body["clientTranscript"] = client_text
            resp = client.post(f"/api/buddy/sessions/{sid}/speech_check", json=body, headers=headers)
            assert resp.status_code == 200, resp.text
            return resp.json()["data"]

        # Local recognition hears the sentence.
        ok = check("whisper", "I am ready to start my interview")
        assert ok["usable"] is True and ok["problem"] is None and ok["heardBy"] == "whisper", ok
        assert ok["provider"] == "whisper" and ok["sttLatencyMs"] == 300 and ok["matchRatio"] == 1.0, ok
        assert ok["serverTranscript"] == "I am ready to start my interview." and ok["modelLoaded"] is True, ok

        # Offline browser recognition (no client transcript) is fine when Whisper hears it.
        assert check("whisper")["usable"] is True

        # Nothing recognised by anything: the interview could not work.
        none = check("silent", "")
        assert none["usable"] is False and none["problem"] == "nothing_recognized" and none["heardText"] == "", none

        # Whisper heard nothing but the browser did: the browser text is used (the interview's own rule).
        mixed = check("silent", "I am ready to start my interview")
        assert mixed["usable"] is True and mixed["heardBy"] == "browser", mixed

        # Local recognition is on but did not run: usable through the browser, and flagged.
        failed = check("failed", "I am ready to start my interview")
        assert failed["usable"] is True and failed["problem"] == "local_recognition_failed", failed
        assert failed["serverTranscript"] is None, failed

        # Browser-only mode with no browser transcript → nothing recognised.
        off = check("off")
        assert off["provider"] == "client" and off["usable"] is False and off["problem"] == "nothing_recognized", off

        # Heard, but not the sentence.
        stt.mode = "off"
        wrong = client.post(f"/api/buddy/sessions/{sid}/speech_check", headers=headers, json={
            "audio": AUDIO, "mimeType": "audio/webm", "expectedText": SENTENCE, "clientTranscript": "ready"}).json()["data"]
        assert wrong["usable"] is False and wrong["problem"] == "not_understood", wrong

        # Validation and ownership.
        bad = client.post(f"/api/buddy/sessions/{sid}/speech_check", json={"mimeType": "audio/webm"}, headers=headers)
        assert bad.status_code in (400, 422), bad.status_code
        other = client.post(f"/api/buddy/sessions/{uuid.uuid4()}/speech_check", headers=headers,
                            json={"audio": AUDIO, "mimeType": "audio/webm"})
        assert other.status_code in (403, 404), other.status_code

        # ── per-reply timing ────────────────────────────────────────────────
        with db_session() as s:
            q1 = BuddyInterviewTurn(session_id=sid, sequence_num=1, role="interviewer", content_text="Q1")
            a1 = BuddyInterviewTurn(session_id=sid, sequence_num=2, role="candidate", content_text="A1",
                                   brain_processing_duration_ms=2100)
            q2 = BuddyInterviewTurn(session_id=sid, sequence_num=3, role="interviewer", content_text="Q2")
            a2 = BuddyInterviewTurn(session_id=sid, sequence_num=4, role="candidate", content_text="A2",
                                   brain_processing_duration_ms=9000)
            q3 = BuddyInterviewTurn(session_id=sid, sequence_num=5, role="interviewer", content_text="Q3")
            s.add_all([q1, a1, q2, a2, q3])
            s.flush()
            q2_id, a1_id, q3_id, a2_id = q2.id, a1.id, q3.id, a2.id

        assert record_server_timing(sid, q2_id, candidate_turn_id=a1_id, transcript_source="whisper",
                                    answer_audio_seconds=23.04, stt_latency_ms=600, server_total_ms=2800)
        assert record_server_timing(sid, None) is False

        def report(turn_id, last, sent, got, play, **extra):
            body = {"interviewerTurnId": turn_id, "lastSpeechAt": last, "answerSubmittedAt": sent,
                    "responseReceivedAt": got, "playbackStartedAt": play, **extra}
            body = {k: v for k, v in body.items() if v is not None}  # absent, never null
            resp = client.post(f"/api/buddy/sessions/{sid}/turn_timing", json=body, headers=headers)
            assert resp.status_code == 200, resp.text
            return resp.json()["data"]["accepted"]

        assert report(q2_id, "2026-11-27T10:00:00.000Z", "2026-11-27T10:00:02.240Z", "2026-11-27T10:00:05.100Z",
                      "2026-11-27T10:00:05.250Z", playbackVia="speech", voiceName="Samantha", voiceLocal=True) is True
        # A second report for the same reply replaces the first (replayed question).
        assert report(q2_id, "2026-11-27T10:00:00.000Z", "2026-11-27T10:00:02.240Z", "2026-11-27T10:00:05.100Z",
                      "2026-11-27T10:00:05.300Z", playbackVia="speech", voiceName="Samantha", voiceLocal=True) is True
        # The browser half can arrive before/without the server half.
        assert report(q3_id, "2026-11-27T10:01:00.000Z", "2026-11-27T10:01:02.000Z", "2026-11-27T10:01:11.500Z",
                      "2026-11-27T10:01:12.000Z", playbackVia="speech", voiceName="Google US English",
                      voiceLocal=False) is True
        assert record_server_timing(sid, q3_id, candidate_turn_id=a2_id, transcript_source="client")
        # A turn that is not in this session is refused, not stored.
        assert report(str(uuid.uuid4()), None, None, None, None) is False

        with db_session() as s:
            assert s.query(BuddyLocalTurnTiming).count() == 2

        view = client.get(f"/api/local/sessions/{sid}/audio_timing", headers=headers)
        assert view.status_code == 200, view.text
        data = view.json()["data"]
        first, second = data["turns"]
        assert first["sequenceNum"] == 3 and second["sequenceNum"] == 5, data["turns"]
        assert first["totalSilenceMs"] == 5300 and first["endOfSpeechWaitMs"] == 2240, first
        assert first["roundTripMs"] == 2860 and first["speechStartDelayMs"] == 200, first
        assert first["sttLatencyMs"] == 600 and first["answerAudioMs"] == 23040 and first["serverTotalMs"] == 2800, first
        assert first["brainProcessingMs"] == 2100 and first["transcriptSource"] == "whisper", first
        assert first["voiceLocal"] is True and second["voiceLocal"] is False, (first, second)
        assert second["totalSilenceMs"] == 12000 and second["brainProcessingMs"] == 9000, second
        assert second["sttLatencyMs"] is None and second["transcriptSource"] == "client", second
        summary = data["summary"]
        assert summary["totalSilence"] == {"count": 2, "medianMs": 5300, "p95Ms": 12000, "maxMs": 12000}, summary
        # Medians: end-of-speech wait 2000, recognition 600, model 2100, voice start 200.
        assert summary["verdict"] == "slow" and summary["largestPart"] == "brainProcessingMs", summary
        assert summary["largestPartLabel"] == "the model deciding what to say", summary
        assert summary["speechRecognition"]["count"] == 1 and summary["model"]["maxMs"] == 9000, summary
        assert data["stt"]["provider"] == "client"  # FakeStt is in "off" mode by now

        empty = client.get(f"/api/local/sessions/{uuid.uuid4()}/audio_timing", headers=headers).json()["data"]
        assert empty["turns"] == [] and empty["summary"]["verdict"] == "not_measured", empty

        health = client.get("/api/local/health").json()["data"]["stt"]
        assert {"provider", "configuredProvider", "whisperAvailable", "modelLoaded", "model"} <= set(health), health

    print("LOCAL_AUDIO_API_OK")
    '''
)


def test_speech_check_and_turn_timing_api(tmp_path):
    env = dict(os.environ)
    env["BUDDY_DATABASE_URL"] = f"sqlite:///{tmp_path / 'audio.db'}"
    env["BUDDY_DATA_DIR"] = str(tmp_path)
    env["BUDDY_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
    env["BUDDY_AUTH_DISABLED"] = "true"
    env["BUDDY_DISABLE_SWEEPER"] = "true"
    env["BUDDY_DISABLE_JOB_RECOVERY"] = "true"
    env["BUDDY_DISABLE_JOB_WORKERS"] = "true"
    env["BUDDY_STT_PROVIDER"] = "client"
    env["BUDDY_WHISPER_PRELOAD"] = "false"
    proc = subprocess.run(
        [sys.executable, "-c", API_SCRIPT],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert "LOCAL_AUDIO_API_OK" in proc.stdout, proc.stdout[-3000:] + proc.stderr[-6000:]


def test_start_up_preload_is_wired_and_respects_the_switch(monkeypatch):
    """`_preload_speech_to_text` asks the shared service to warm up — unless
    BUDDY_WHISPER_PRELOAD is off."""
    from buddy import config, main
    from buddy.container import Container
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    calls = []

    class _Stt:
        def warm_up(self):
            calls.append("warm")
            return True

    previous = Container._instances.get(SpeechToTextService) if hasattr(Container, "_instances") else None
    Container.set(SpeechToTextService, _Stt())
    try:
        monkeypatch.setenv("BUDDY_WHISPER_PRELOAD", "true")
        config.get_properties.cache_clear()
        main._preload_speech_to_text()
        assert calls == ["warm"]
        monkeypatch.setenv("BUDDY_WHISPER_PRELOAD", "false")
        config.get_properties.cache_clear()
        main._preload_speech_to_text()
        assert calls == ["warm"]
    finally:
        monkeypatch.undo()
        config.get_properties.cache_clear()
        if previous is not None:
            Container.set(SpeechToTextService, previous)
        else:
            Container.reset()
