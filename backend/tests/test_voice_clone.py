"""Buddy speaking in a recorded voice (voice_clone.py, CloneTextToSpeechService)."""
from __future__ import annotations

import math

import httpx
import numpy as np
import pytest

from buddy.services.buddy import voice_clone as vc

RATE = vc.SAMPLE_RATE


def _tone(seconds: float, amp: float = 0.2) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * math.pi * 220 * t)).astype(np.float32)


# ── audio checks ─────────────────────────────────────────────────────────────
def test_wav_round_trip_through_the_decoder():
    wav = vc.to_wav(_tone(1.5))
    back = vc.decode_to_mono(wav)
    assert abs(len(back) - int(1.5 * RATE)) < RATE // 100
    assert np.max(np.abs(back)) == pytest.approx(0.2, abs=0.01)


def test_trim_removes_leading_and_trailing_silence():
    samples = np.concatenate([np.zeros(RATE * 2, np.float32), _tone(3), np.zeros(RATE * 2, np.float32)])
    trimmed = vc.trim_silence(samples)
    assert 3.0 <= len(trimmed) / RATE <= 3.5
    assert len(vc.trim_silence(np.zeros(RATE, np.float32))) == 0


def test_check_recording_flags_short_quiet_and_clipped():
    assert vc.check_recording(_tone(20))["ok"]
    short = vc.check_recording(_tone(4))
    assert not short["ok"] and "long" in short["problems"][0]
    quiet = vc.check_recording(_tone(20, amp=0.005))
    assert not quiet["ok"] and any("quiet" in p for p in quiet["problems"])
    loud = vc.check_recording(np.clip(_tone(20, amp=3.0), -1, 1))
    assert not loud["ok"] and any("distorted" in p for p in loud["problems"])


def test_guide_ends_with_the_spoken_consent():
    assert vc.GUIDE_TEXT.endswith(vc.CONSENT_SENTENCE)
    assert 60 <= len(vc.GUIDE_TEXT.split()) <= 120      # about 30 seconds of reading


# ── saving a voice ───────────────────────────────────────────────────────────
def test_no_consent_no_voice():
    with pytest.raises(vc.VoiceRejected) as err:
        vc.create_profile(name="x", audio_bytes=vc.to_wav(_tone(20)), mime_type="audio/wav", owner_user_id=1, consent=False)
    assert "consent" in err.value.problems[0]


def test_reading_something_else_is_rejected(monkeypatch):
    monkeypatch.setattr(vc, "guide_match", lambda *_: (0.2, "a different text"))
    with pytest.raises(vc.VoiceRejected) as err:
        vc.create_profile(name="x", audio_bytes=vc.to_wav(_tone(20)), mime_type="audio/wav", owner_user_id=1, consent=True)
    assert any("guide" in p for p in err.value.problems)


def test_unreadable_audio_is_rejected():
    with pytest.raises(vc.VoiceRejected) as err:
        vc.create_profile(name="x", audio_bytes=b"not audio at all" * 10, mime_type="audio/webm", owner_user_id=1, consent=True)
    assert "could not be read" in err.value.problems[0]


# ── talking to the voice server ──────────────────────────────────────────────
def test_synthesize_enrols_again_when_the_server_lost_the_voice(monkeypatch):
    calls = []
    known = set()

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "PUT":
            known.add(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/synthesize":
            if "p1" not in known:
                return httpx.Response(404, json={"detail": "unknown_voice"})
            return httpx.Response(200, content=b"RIFFwav", headers={"X-Synth-Ms": "900", "X-Audio-Ms": "1800"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(vc, "_client", lambda timeout: httpx.Client(base_url="http://voice", transport=transport))
    monkeypatch.setattr(vc, "enroll", lambda pid, wav=None: httpx.Client(base_url="http://voice", transport=transport)
                        .put(f"/voices/{pid}", content=b"x").status_code == 200)
    audio, timing = vc.synthesize("p1", "Hello there.")
    assert audio == b"RIFFwav" and timing == {"synthMs": 900, "audioMs": 1800}
    assert [c[0] for c in calls] == ["POST", "PUT", "POST"]


def test_engine_health_when_the_server_is_down(monkeypatch):
    monkeypatch.setenv("BUDDY_VOICE_SERVER_URL", "http://127.0.0.1:9")
    vc._health_cache.update(at=0.0, value=None)
    h = vc.engine_health(max_age_s=0)
    assert h["reachable"] is False and h["ready"] is False and "not reachable" in h["error"]


# ── provider choice ──────────────────────────────────────────────────────────
def test_browser_provider_switches_to_the_clone_only_with_an_active_voice(monkeypatch):
    from buddy.services.buddy.tts.impl.browser_text_to_speech_service import BrowserTextToSpeechService
    from buddy.services.buddy.tts.impl.clone_text_to_speech_service import CloneTextToSpeechService
    from buddy.services.buddy.tts.text_to_speech_service import resolve_text_to_speech_service

    monkeypatch.setattr(vc, "active_profile", lambda: None)
    assert isinstance(resolve_text_to_speech_service(), BrowserTextToSpeechService)
    monkeypatch.setattr(vc, "active_profile", lambda: {"id": "p1", "name": "Me", "referencePath": "voices/p1.wav"})
    assert isinstance(resolve_text_to_speech_service(), CloneTextToSpeechService)
    # An explicit override (the hosted fallback path) is never redirected.
    assert isinstance(resolve_text_to_speech_service("browser"), BrowserTextToSpeechService)


def test_clone_provider_makes_no_audio_while_the_engine_is_not_ready(monkeypatch):
    from buddy.services.buddy.tts.impl.clone_text_to_speech_service import CloneTextToSpeechService

    monkeypatch.setattr(vc, "active_profile", lambda: {"id": "p1", "name": "Me", "referencePath": "voices/p1.wav"})
    monkeypatch.setattr(vc, "engine_health", lambda max_age_s=10.0: {"ready": False})
    assert CloneTextToSpeechService().generates_audio is False
    monkeypatch.setattr(vc, "engine_health", lambda max_age_s=10.0: {"ready": True})
    assert CloneTextToSpeechService().generates_audio is True


def test_clone_stream_has_no_hosted_fallback(monkeypatch):
    from buddy.services.buddy.tts.impl.clone_text_to_speech_service import CloneTextToSpeechService

    monkeypatch.setattr(vc, "active_profile", lambda: {"id": "p1", "name": "Me", "referencePath": "voices/p1.wav"})

    def boom(*_a, **_k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(vc, "synthesize", boom)
    with pytest.raises(httpx.ConnectError):
        CloneTextToSpeechService().synthesize_stream_with_fallback("Hello.")
    monkeypatch.setattr(vc, "synthesize", lambda pid, text: (b"RIFF", {"synthMs": 1, "audioMs": 2}))
    out = CloneTextToSpeechService().synthesize_stream_with_fallback("Hello.")
    assert out["provider"] == "clone" and out["contentType"] == "audio/wav" and out["stream"] == [b"RIFF"]


# ── streaming ────────────────────────────────────────────────────────────────
def test_streaming_and_final_wav_headers():
    import io
    import wave

    hdr = vc.wav_header(24000)
    assert len(hdr) == 44 and hdr[4:8] == b"\xff\xff\xff\xff" and hdr[40:44] == b"\xff\xff\xff\xff"
    pcm = (np.arange(2400, dtype="<i2")).tobytes()
    with wave.open(io.BytesIO(vc.wav_header(24000, len(pcm)) + pcm)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) == (24000, 1, 2, 2400)


def test_stream_is_passed_through_and_stored_only_when_complete():
    stored = []
    out = list(vc.stream_and_store(24000, iter([b"ab", b"cd"]), stored.append))
    assert out[0] == vc.wav_header(24000) and out[1:] == [b"ab", b"cd"]
    assert stored == [vc.wav_header(24000, 4) + b"abcd"]

    stored.clear()
    gen = vc.stream_and_store(24000, iter([b"ab", b"cd"]), stored.append)
    next(gen), next(gen)
    gen.close()                     # the candidate interrupted Buddy mid-stream
    assert stored == []             # not stored: the next request makes it again


def test_open_stream_enrols_again_when_the_server_lost_the_voice(monkeypatch):
    calls = []
    known = set()

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "PUT":
            known.add("p1")
            return httpx.Response(200, json={"ok": True})
        if "p1" not in known:
            return httpx.Response(404, json={"detail": "unknown_voice"})
        return httpx.Response(200, content=b"\x01\x00\x02\x00", headers={"X-Sample-Rate": "24000"})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(vc, "_client", lambda timeout: httpx.Client(base_url="http://voice", transport=transport))
    monkeypatch.setattr(vc, "enroll", lambda pid, wav=None: httpx.Client(base_url="http://voice", transport=transport)
                        .put(f"/voices/{pid}", content=b"x").status_code == 200)
    rate, chunks = vc.open_stream("p1", "Hello there. How are you?")
    assert rate == 24000 and b"".join(chunks) == b"\x01\x00\x02\x00"
    assert [c[0] for c in calls] == ["POST", "PUT", "POST"]


def test_open_stream_raises_before_any_audio_when_the_engine_fails(monkeypatch):
    transport = httpx.MockTransport(lambda r: httpx.Response(503, json={"detail": "loading"}))
    monkeypatch.setattr(vc, "_client", lambda timeout: httpx.Client(base_url="http://voice", transport=transport))
    with pytest.raises(httpx.HTTPStatusError):
        vc.open_stream("p1", "Hello.")


def test_a_stream_that_fails_midway_is_not_stored():
    def chunks():
        yield b"ab"
        raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")

    stored = []
    gen = vc.stream_and_store(24000, chunks(), stored.append)
    assert next(gen) == vc.wav_header(24000) and next(gen) == b"ab"
    with pytest.raises(httpx.RemoteProtocolError):
        next(gen)
    assert stored == []


# ── tone (expressiveness and pace) ───────────────────────────────────────────
@pytest.fixture
def voice_db(tmp_path, monkeypatch):
    """A fresh voice store in tmp_path with one voice, "p1"."""
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile
    from buddy.services.buddy import voice_store

    monkeypatch.setenv("BUDDY_VOICE_STORE_DIR", str(tmp_path / "voices"))
    monkeypatch.setenv("BUDDY_VOICE_IMPORT_LEGACY", "false")
    voice_store.reset()
    with voice_store.session() as s:
        s.add(BuddyVoiceProfile(id="p1", name="Me", consent_text="ok", reference_path="voices/p1.wav", active=False))
    voice_store.recording_path("p1").write_bytes(vc.to_wav(_tone(12)))
    deleted: list[str] = []
    monkeypatch.setattr(vc, "_delete_fillers", lambda pid: deleted.append(pid))
    yield deleted
    voice_store.reset()


def _capture(monkeypatch) -> list[dict]:
    import json

    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=b"RIFFwav", headers={"X-Synth-Ms": "1", "X-Audio-Ms": "1"})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(vc, "_client", lambda timeout: httpx.Client(base_url="http://voice", transport=transport))
    return sent


def test_clean_tone_clamps_and_fills_defaults():
    assert vc.clean_tone(None) == vc.DEFAULT_TONE
    assert vc.clean_tone({"exaggeration": 5, "cfgWeight": -1}) == {"exaggeration": 1.0, "cfgWeight": 0.2}
    assert vc.clean_tone({"exaggeration": "loud", "cfgWeight": True}) == vc.DEFAULT_TONE
    assert vc.clean_tone({"exaggeration": 0.712}) == {"exaggeration": 0.71, "cfgWeight": 0.5}


def test_saved_tone_is_used_and_a_preview_can_override_it(voice_db, monkeypatch):
    sent = _capture(monkeypatch)
    vc.synthesize("p1", "Hello.")
    assert sent[-1]["exaggeration"] == 0.5 and sent[-1]["cfgWeight"] == 0.5   # nothing saved yet
    assert vc.set_tone("p1", {"exaggeration": 0.7, "cfgWeight": 0.35}) == {"exaggeration": 0.7, "cfgWeight": 0.35}
    vc.synthesize("p1", "Hello.")
    assert sent[-1] == {"voiceId": "p1", "text": "Hello.", "exaggeration": 0.7, "cfgWeight": 0.35}
    vc.synthesize("p1", "Hello.", tone={"exaggeration": 0.3, "cfgWeight": 0.6})   # try without saving
    assert sent[-1]["exaggeration"] == 0.3 and sent[-1]["cfgWeight"] == 0.6
    assert vc.profile_tone("p1") == {"exaggeration": 0.7, "cfgWeight": 0.35}
    assert vc.list_profiles()[0]["tone"] == {"exaggeration": 0.7, "cfgWeight": 0.35}


def test_changing_the_tone_remakes_the_filler_clips(voice_db):
    vc.set_tone("p1", {"exaggeration": 0.7, "cfgWeight": 0.5})
    vc.set_tone("p1", {"exaggeration": 0.7, "cfgWeight": 0.5})      # unchanged: keep the clips
    assert voice_db == ["p1"]
    from buddy.errors import NotFoundError
    with pytest.raises(NotFoundError):
        vc.set_tone("nope", {})


def test_live_stream_uses_the_saved_tone(voice_db, monkeypatch):
    import json

    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=b"\x00\x00" * 10, headers={"X-Sample-Rate": "24000"})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(vc, "_client", lambda timeout: httpx.Client(base_url="http://voice", transport=transport))
    vc.set_tone("p1", {"exaggeration": 0.65, "cfgWeight": 0.4})
    rate, chunks = vc.open_stream("p1", "Hello there.")
    list(chunks)
    assert sent[-1]["exaggeration"] == 0.65 and sent[-1]["cfgWeight"] == 0.4


# ── VoiceStudio as a second engine ───────────────────────────────────────────
def _fake_voicestudio(monkeypatch, calls: list):
    import json

    from buddy.services.buddy import voicestudio as vs

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/system/info":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/profiles":
            assert b"I'm recording my own voice" in request.content            # the guide transcript is sent
            return httpx.Response(200, json={"id": "vs-123", "name": "Buddy - Me"})
        if request.url.path == "/v1/audio/speech":
            body = json.loads(request.content)
            calls.append(("body", body))
            if body.get("stream_format") == "audio":
                return httpx.Response(200, content=b"\x01\x00\x02\x00\x03")    # odd length: a split sample
            return httpx.Response(200, content=vc.to_wav(_tone(0.5)))
        return httpx.Response(204)

    transport = httpx.MockTransport(handler)
    monkeypatch.setenv("BUDDY_VOICESTUDIO_KEY", "secret-key")
    monkeypatch.setattr(vs, "_client", lambda timeout: httpx.Client(
        base_url="http://vs", transport=transport, headers={"Authorization": "Bearer secret-key"}))
    vs._health_cache.update(at=0.0, value=None)
    monkeypatch.setattr(vc, "_recording", lambda pid: vc.to_wav(_tone(12)))
    return vs


def test_switching_a_voice_to_voicestudio_clones_it_and_routes_speech(voice_db, monkeypatch):
    calls: list = []
    _fake_voicestudio(monkeypatch, calls)
    view = vc.set_engine("p1", "voicestudio")
    assert view["engine"] == "voicestudio" and view["engineReady"] is True
    assert ("POST", "/profiles", "Bearer secret-key") in calls
    vc.set_tone("p1", {"exaggeration": 0.5, "cfgWeight": 0.8})
    audio, timing = vc.synthesize("p1", "Hello there.")
    assert audio.startswith(b"RIFF") and timing["audioMs"] == 500
    body = next(c[1] for c in calls if c[0] == "body")
    assert body["voice"] == "vs-123" and body["model"] == "voxcpm2" and body["speed"] == 1.15
    rate, chunks = vc.open_stream("p1", "Hello there.")
    assert rate == 24000 and b"".join(chunks) == b"\x01\x00\x02\x00"          # whole 16-bit samples only
    assert vc.engine_health_for("p1")["ready"] is True
    assert sum(1 for c in calls if c[1:2] == ("/profiles",)) == 1                   # cloned once, then reused


def test_unknown_engine_is_refused_and_a_failed_clone_keeps_the_old_engine(voice_db, monkeypatch):
    from buddy.errors import BadRequestError
    from buddy.services.buddy import voicestudio as vs

    with pytest.raises(BadRequestError):
        vc.set_engine("p1", "elevenlabs")
    monkeypatch.setattr(vc, "_recording", lambda pid: vc.to_wav(_tone(12)))
    monkeypatch.setattr(vs, "add_voice", lambda name, wav, transcript="": (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(RuntimeError):
        vc.set_engine("p1", "voicestudio")
    assert vc.list_profiles()[0]["engine"] == "chatterbox"


# ── the single voice store ───────────────────────────────────────────────────
def _no_engines(monkeypatch):
    monkeypatch.setattr(vc, "enroll", lambda pid, wav=None: True)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True}))
    monkeypatch.setattr(vc, "_client", lambda timeout: httpx.Client(base_url="http://voice", transport=transport))


def test_a_deleted_voice_keeps_its_recording_and_can_be_restored(voice_db, monkeypatch):
    from buddy.services.buddy import voice_store

    _no_engines(monkeypatch)
    vc.set_active("p1")
    vc.delete_profile("p1")
    assert [p["id"] for p in vc.list_profiles()] == []
    assert [p["id"] for p in vc.list_deleted_profiles()] == ["p1"]
    assert vc.active_profile() is None
    assert voice_store.recording_path("p1").is_file()       # never erased
    restored = vc.restore_profile("p1")
    assert restored["id"] == "p1" and restored["deletedAt"] is None and not restored["active"]
    assert [p["id"] for p in vc.list_profiles()] == ["p1"]
    assert vc.list_deleted_profiles() == []


def test_a_deleted_voice_cannot_be_made_active_or_deleted_twice(voice_db, monkeypatch):
    from buddy.errors import NotFoundError

    _no_engines(monkeypatch)
    vc.delete_profile("p1")
    with pytest.raises(NotFoundError):
        vc.set_active("p1")
    with pytest.raises(NotFoundError):
        vc.delete_profile("p1")


def _old_database(path, rows):
    import sqlite3

    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("create table alan_voice_profiles (id text primary key, name text, owner_user_id int, consent_text text, "
                "consented_at text, reference_path text, duration_s real, guide_match real, quality_notes text, "
                "active int, created_at text, tone text)")
    for r in rows:
        con.execute("insert into alan_voice_profiles values (?,?,?,?,?,?,?,?,?,?,?,?)", r)
    con.commit()
    con.close()


def test_voices_in_older_databases_are_imported_once(voice_db, tmp_path, monkeypatch):
    from buddy.services.buddy import voice_store

    old = tmp_path / "old" / "alan.db"
    media = tmp_path / "old" / "media"
    (media / "voices").mkdir(parents=True)
    (media / "voices" / "v-old.wav").write_bytes(b"RIFFold")
    _old_database(old, [
        ("v-old", "Aman", 2, "ok", "2026-12-01 08:12:45.056816", "voices/v-old.wav", 30.0, 0.9, "", 1,
         "2026-12-01 08:12:45.056816", '{"exaggeration": 0.7, "cfgWeight": 0.4}'),
        ("v-lost", "No recording", 2, "ok", "2026-12-01 09:00:00", "voices/v-lost.wav", 30.0, 0.9, "", 0,
         "2026-12-01 09:00:00", None),
        ("p1", "Me (already in the store)", 2, "ok", "2026-12-01 09:00:00", "voices/p1.wav", 30.0, 0.9, "", 0,
         "2026-12-01 09:00:00", None),
    ])
    monkeypatch.setattr(voice_store, "legacy_sources", lambda: [(str(old), [media])])
    assert voice_store.import_legacy() == ["Aman"]
    assert voice_store.import_legacy() == []                 # a second start imports nothing again
    names = {p["name"]: p for p in vc.list_profiles()}
    assert set(names) == {"Aman", "Me"}
    assert names["Aman"]["active"]                            # the store had no voice in use
    assert names["Aman"]["tone"] == {"exaggeration": 0.7, "cfgWeight": 0.4}
    assert voice_store.recording_path("v-old").read_bytes() == b"RIFFold"


def test_a_deleted_voice_is_not_imported_back(voice_db, tmp_path, monkeypatch):
    from buddy.services.buddy import voice_store

    _no_engines(monkeypatch)
    old = tmp_path / "old" / "alan.db"
    _old_database(old, [("p1", "Me", 2, "ok", "2026-12-01 09:00:00", "voices/p1.wav", 30.0, 0.9, "", 0,
                         "2026-12-01 09:00:00", None)])
    vc.delete_profile("p1")
    monkeypatch.setattr(voice_store, "legacy_sources", lambda: [(str(old), [voice_store.recordings_dir()])])
    assert voice_store.import_legacy() == []
    assert vc.list_profiles() == []


def test_the_store_is_backed_up_each_time_it_opens(voice_db):
    from buddy.services.buddy import voice_store

    voice_store.reset()
    voice_store.engine()
    backups = list((voice_store.store_dir() / "backups").glob("voices-*.db"))
    assert len(backups) == 1
    import sqlite3

    con = sqlite3.connect(backups[0])
    assert con.execute("select name from alan_voice_profiles").fetchall() == [("Me",)]
    con.close()


def test_a_worktree_uses_the_main_checkouts_store(tmp_path, monkeypatch):
    from buddy import config
    from buddy.services.buddy import voice_store

    main = tmp_path / "repo"
    worktree = main / ".claude" / "worktrees" / "w1"
    (main / ".git" / "worktrees" / "w1").mkdir(parents=True)
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {(main / '.git' / 'worktrees' / 'w1').as_posix()}\n")
    monkeypatch.setattr(config, "PROJECT_ROOT", worktree)
    monkeypatch.delenv("BUDDY_VOICE_STORE_DIR", raising=False)
    assert voice_store.main_repo_root() == main
    assert voice_store.db_path() == main / "data" / "voices" / "voices.db"


# ── originals and kept clips ─────────────────────────────────────────────────
def test_the_original_upload_is_kept_exactly(voice_db, monkeypatch):
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile
    from buddy.services.buddy import voice_store

    monkeypatch.setattr(vc, "guide_match", lambda *_: (0.95, "ok"))
    monkeypatch.setattr(vc, "enroll", lambda pid, wav=None: True)
    upload = vc.to_wav(np.concatenate([np.zeros(RATE, np.float32), _tone(20)]))   # leading silence gets trimmed
    pid = vc.create_profile(name="New", audio_bytes=upload, mime_type="audio/wav", owner_user_id=1, consent=True)["profile"]["id"]
    with voice_store.session() as s:
        row = s.get(BuddyVoiceProfile, pid)
    assert row.original_path == f"originals/{pid}.wav"
    assert voice_store.path_in_store(row.original_path).read_bytes() == upload
    assert voice_store.recording_path(pid).read_bytes() != upload                   # the cleaned copy differs
    assert vc._extension("audio/webm;codecs=opus") == "webm" and vc._extension("audio/mpeg") == "mp3"


def test_a_kept_clip_stores_the_audio_text_and_tone(voice_db):
    from buddy.services.buddy import voice_store

    vc.set_tone("p1", {"exaggeration": 0.5, "cfgWeight": 0.45})
    saved = vc.keep_clip("p1", text="Tell me about a project.", audio_bytes=b"RIFFclip", audio_ms=1400)
    tried = vc.keep_clip("p1", text="Faster", audio_bytes=b"RIFFfast", tone={"exaggeration": 0.8, "cfgWeight": 0.6})
    assert saved["tone"] == {"exaggeration": 0.5, "cfgWeight": 0.45}     # none given: the voice's saved tone
    assert tried["tone"] == {"exaggeration": 0.8, "cfgWeight": 0.6}
    assert saved["audioMs"] == 1400 and saved["engine"] == "chatterbox"
    assert voice_store.path_in_store(f"clips/{saved['id']}.wav").read_bytes() == b"RIFFclip"
    assert [c["id"] for c in vc.list_profiles()[0]["clips"]] == [tried["id"], saved["id"]]


def test_a_removed_clip_is_hidden_but_its_file_stays(voice_db):
    from buddy.errors import BadRequestError
    from buddy.services.buddy import voice_store

    clip = vc.keep_clip("p1", text="hi", audio_bytes=b"RIFFx")
    vc.delete_clip(clip["id"])
    assert vc.list_clips("p1") == []
    assert voice_store.path_in_store(f"clips/{clip['id']}.wav").is_file()
    with pytest.raises(BadRequestError):
        vc.keep_clip("p1", text="hi", audio_bytes=b"not a wav")


def test_paths_cannot_leave_the_store(voice_db):
    from buddy.services.buddy import voice_store

    with pytest.raises(ValueError):
        voice_store.path_in_store("../outside.wav")
