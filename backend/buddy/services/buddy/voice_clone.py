"""Local addition — Buddy speaking in a recorded (cloned) voice.

An admin records themself reading GUIDE_TEXT on the Voice page. The recording
is checked (length, loudness, clipping, and that the guide, including its
spoken consent sentence, was actually read: Whisper + speech_match_ratio),
stored in the voice store (`voice_store`: data/voices/voices.db, table
`alan_voice_profiles`, and data/voices/recordings/<id>.wav, 24 kHz mono) with
the consent record, the same store for every launch of Buddy; and enrolled with the local voice server
(voice/server.py: Chatterbox, MIT licence, watermarked output).

When a profile is ACTIVE and the TTS provider is the default `browser`, Buddy's
questions are spoken in that voice (`CloneTextToSpeechService`): the turn
carries the signed `/tts` URL, the audio is made when the room asks for it, and
any failure falls back to the browser voice (the room's `playTurn` does that on
an error or a 204). The short "Mm-hm." / "Okay." fillers are pre-made in the
same voice when a profile is activated, so the candidate hears one voice.
"""
from __future__ import annotations

import io
import logging
import os
import re
import threading
import time
import uuid
import wave
from typing import Any, Optional

import httpx

logger = logging.getLogger("buddy.voice_clone")

SAMPLE_RATE = 24_000
MIN_SECONDS = 10.0
MAX_SECONDS = 120.0
MIN_GUIDE_MATCH = 0.6
CONSENT_SENTENCE = "I'm recording my own voice, and I agree to Buddy speaking with it."
GUIDE_TEXT = (
    "Hi, I'm Buddy, and I'll be your interviewer today. Thanks for taking the time to speak with me. "
    "Before we begin, let me explain how this works. I'll ask you a few questions about your experience, "
    "and you can answer in your own words. Take a moment to think if you need it; there's no rush. "
    "If anything is unclear, just ask me to repeat the question. "
    "Let's start with something simple: tell me about a project you're proud of, and what you built yourself. "
    + CONSENT_SENTENCE
)
CONSENT_CHECKBOX_TEXT = (
    "This is my own voice. I agree to Buddy speaking with it in interviews on this system, "
    "and I can delete it at any time."
)


def guide_text_read(consent_text: Optional[str]) -> str:
    """The words in a saved recording. Voices recorded before the rename read
    the guide with the old name, and cloning needs the exact transcript."""
    return GUIDE_TEXT.replace("Buddy", "Alan") if "Alan" in (consent_text or "") else GUIDE_TEXT


# Spoken by the room while Buddy's reply is being written (Room.tsx FILLERS / INSTANT_FILLERS).
FILLER_TEXTS = ("Okay.", "Mm-hm.", "Right.", "Let me think about that for a second.",
                "Let me stop you there, one thing I want to understand.")


def server_url() -> str:
    return (os.environ.get("BUDDY_VOICE_SERVER_URL") or "http://127.0.0.1:18095").rstrip("/")


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(base_url=server_url(), timeout=timeout, trust_env=False)


_health_cache: dict[str, Any] = {"at": 0.0, "value": None}


def engine_health(max_age_s: float = 10.0) -> dict[str, Any]:
    """The voice server's /health (cached briefly; it is asked on every turn)."""
    now = time.time()
    if _health_cache["value"] is not None and now - _health_cache["at"] < max_age_s:
        return _health_cache["value"]
    try:
        with _client(1.5) as c:
            value = {**c.get("/health").json(), "reachable": True}
    except Exception as err:  # noqa: BLE001
        value = {"reachable": False, "ready": False, "error": f"voice server not reachable at {server_url()}: {err}"}
    _health_cache.update(at=now, value=value)
    return value


# ── audio ────────────────────────────────────────────────────────────────────
def decode_to_mono(audio_bytes: bytes, rate: int = SAMPLE_RATE) -> Any:
    """Any container PyAV reads (webm/opus, ogg, m4a, mp3, wav) → float32 mono at `rate`."""
    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
    chunks: list[Any] = []
    with av.open(io.BytesIO(audio_bytes), mode="r") as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def trim_silence(samples: Any, rate: int = SAMPLE_RATE, threshold: float = 0.01) -> Any:
    """Drop leading and trailing silence (keeping 0.2 s of margin)."""
    import numpy as np

    if len(samples) == 0:
        return samples
    frame = max(1, rate // 50)
    n = len(samples) // frame
    if n == 0:
        return samples
    rms = np.sqrt(np.mean(samples[: n * frame].reshape(n, frame) ** 2, axis=1))
    loud = np.where(rms > threshold)[0]
    if len(loud) == 0:
        return samples[:0]
    margin = int(0.2 * rate)
    start = max(0, loud[0] * frame - margin)
    end = min(len(samples), (loud[-1] + 1) * frame + margin)
    return samples[start:end]


def to_wav(samples: Any, rate: int = SAMPLE_RATE) -> bytes:
    import numpy as np

    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def check_recording(samples: Any, rate: int = SAMPLE_RATE) -> dict[str, Any]:
    """Length, loudness and clipping of a (trimmed) recording.
    {"ok", "problems": [...], "warnings": [...], "seconds", "rmsDb", "clipped"}"""
    import numpy as np

    seconds = len(samples) / rate if rate else 0.0
    rms = float(np.sqrt(np.mean(samples ** 2))) if len(samples) else 0.0
    rms_db = 20 * np.log10(rms) if rms > 0 else -120.0
    clipped = float(np.mean(np.abs(samples) >= 0.99)) if len(samples) else 0.0
    problems, warnings = [], []
    if seconds < MIN_SECONDS:
        problems.append(f"The recording is {seconds:.0f} s long; read the whole guide (about 30 s).")
    if seconds > MAX_SECONDS:
        problems.append(f"The recording is {seconds:.0f} s long; keep it under {MAX_SECONDS:.0f} s.")
    if rms_db < -40:
        problems.append("The recording is very quiet. Move closer to the microphone.")
    elif rms_db < -30:
        warnings.append("The recording is a little quiet; the voice may sound thin.")
    if clipped > 0.01:
        problems.append("The recording is distorted (too loud). Move back from the microphone.")
    elif clipped > 0.001:
        warnings.append("A few loud peaks were clipped.")
    return {"ok": not problems, "problems": problems, "warnings": warnings, "seconds": round(seconds, 1),
            "rmsDb": round(float(rms_db), 1), "clipped": round(clipped, 4)}


def guide_match(audio_bytes: bytes, mime_type: str) -> tuple[Optional[float], Optional[str]]:
    """Share of the guide's words Whisper heard, and what it heard (None when
    the server has no Whisper)."""
    from buddy.api.buddy_sessions import speech_match_ratio
    from buddy.container import Container
    from buddy.services.buddy.speech_to_text_service import SpeechToTextService

    try:
        heard = Container.get(SpeechToTextService).transcribe(audio_bytes, mime_type)
    except Exception as err:  # noqa: BLE001
        logger.warning("[VoiceClone] transcription failed %s", {"error": str(err)})
        return None, None
    text = (heard or {}).get("text") if isinstance(heard, dict) else None
    if text is None:
        return None, None
    return speech_match_ratio(GUIDE_TEXT, text), text


# ── profiles ─────────────────────────────────────────────────────────────────
def _media():
    from buddy.container import Container
    from buddy.services.buddy.media_service import MediaService

    return Container.get(MediaService)


# ── tone ─────────────────────────────────────────────────────────────────────
# Chatterbox's two delivery controls. exaggeration: how lively/emotional (0.5 is
# neutral; higher also speeds speech up). cfgWeight: how closely it keeps the
# recording's pace (lower = slower, more deliberate).
DEFAULT_TONE = {"exaggeration": 0.5, "cfgWeight": 0.5}
TONE_RANGE = {"exaggeration": (0.25, 1.0), "cfgWeight": (0.2, 0.8)}


def clean_tone(tone: Optional[dict[str, Any]]) -> dict[str, float]:
    out = dict(DEFAULT_TONE)
    for key, (lo, hi) in TONE_RANGE.items():
        value = (tone or {}).get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = round(min(hi, max(lo, float(value))), 2)
    return out


def profile_tone(profile_id: str) -> dict[str, float]:
    """The saved tone of a voice (defaults when none is saved or there is no database)."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    try:
        with db_session() as s:
            row = s.get(BuddyVoiceProfile, profile_id)
            return clean_tone(row.tone if row is not None else None)
    except Exception:  # noqa: BLE001
        return dict(DEFAULT_TONE)


def set_tone(profile_id: str, tone: dict[str, Any]) -> dict[str, float]:
    """Save how Buddy speaks in this voice. The voice's filler clips ("Mm-hmm",
    "Let me think") were made with the old tone, so they are made again."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.errors import NotFoundError
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    cleaned = clean_tone(tone)
    with db_session() as s:
        row = s.get(BuddyVoiceProfile, profile_id)
        if row is None:
            raise NotFoundError(f"Voice {profile_id} not found")
        changed = clean_tone(row.tone) != cleaned
        row.tone = cleaned
        active = bool(row.active)
    if changed:
        _delete_fillers(profile_id)
        if active:
            threading.Thread(target=ensure_filler_clips, args=(profile_id,), daemon=True).start()
    return cleaned


def _delete_fillers(profile_id: str) -> None:
    media = _media()
    for text in FILLER_TEXTS:
        try:
            target = media.resolve_path(_filler_path(profile_id, text))
            if target.exists():
                target.unlink()
        except Exception:  # noqa: BLE001
            pass


def _media_copy(profile_id: str) -> str:
    """Media key of the voice's recording, copying it from the voice store into
    this launch's media folder when it is not there (the media route serves only
    that folder). Returns the key either way."""
    from buddy.services.buddy import voice_store

    key = f"voices/{profile_id}.wav"
    try:
        media = _media()
        source = voice_store.recording_path(profile_id)
        if not media.exists(key) and source.is_file():
            media.upload_stream(key, source.read_bytes(), "audio/wav")
    except Exception as err:  # noqa: BLE001
        logger.warning("[VoiceClone] media copy failed %s", {"profileId": profile_id, "error": str(err)})
    return key


def _store_media_url(relative: Optional[str], key: str) -> Optional[str]:
    """Signed URL for a file of the voice store, served through a copy in this
    launch's media folder (made when missing). None when the file is not there."""
    from buddy.services.buddy import voice_store

    if not relative:
        return None
    try:
        source = voice_store.path_in_store(relative)
        if not source.is_file():
            return None
        media = _media()
        if not media.exists(key):
            media.upload_stream(key, source.read_bytes(), "audio/wav" if key.endswith(".wav") else "application/octet-stream")
        return media.signed(key)
    except Exception as err:  # noqa: BLE001
        logger.warning("[VoiceClone] media copy failed %s", {"path": relative, "error": str(err)})
        return None


def clip_view(c: Any) -> dict[str, Any]:
    return {
        "id": c.id, "profileId": c.profile_id, "text": c.text, "tone": clean_tone(c.tone), "engine": c.engine or "chatterbox",
        "audioMs": c.audio_ms, "createdAt": c.created_at.isoformat() + "Z" if c.created_at else None,
        "url": _store_media_url(c.path, f"voices/{c.profile_id}/clips/{c.id}.wav"),
    }


def list_clips(profile_id: str) -> list[dict[str, Any]]:
    """Clips kept for a voice, newest first (hidden ones left out)."""
    from sqlalchemy import select

    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceClip
    from buddy.services.buddy.voice_store import session as db_session

    with db_session() as s:
        rows = s.scalars(select(BuddyVoiceClip).where(BuddyVoiceClip.profile_id == profile_id, BuddyVoiceClip.deleted_at.is_(None))
                         .order_by(BuddyVoiceClip.created_at.desc())).all()
        return [clip_view(c) for c in rows]


def profile_view(p: Any) -> dict[str, Any]:
    original = getattr(p, "original_path", None)
    return {
        "id": p.id, "name": p.name, "ownerUserId": p.owner_user_id, "active": bool(p.active),
        "tone": clean_tone(p.tone),
        "engine": p.engine or "chatterbox",
        "engineReady": bool(p.engine != "voicestudio" or p.engine_voice_id),
        "durationS": p.duration_s, "guideMatch": p.guide_match,
        "qualityNotes": [n for n in (p.quality_notes or "").split("\n") if n],
        "consentText": p.consent_text,
        "consentedAt": p.consented_at.isoformat() + "Z" if p.consented_at else None,
        "createdAt": p.created_at.isoformat() + "Z" if p.created_at else None,
        "recordingUrl": _media().signed(_media_copy(p.id)),
        "deletedAt": p.deleted_at.isoformat() + "Z" if getattr(p, "deleted_at", None) else None,
        "originalUrl": _store_media_url(original, f"voices/{p.id}/original{os.path.splitext(original)[1]}") if original else None,
        "clips": list_clips(p.id),
    }


def list_profiles() -> list[dict[str, Any]]:
    from sqlalchemy import select

    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    with db_session() as s:
        rows = s.scalars(select(BuddyVoiceProfile).where(BuddyVoiceProfile.deleted_at.is_(None))
                         .order_by(BuddyVoiceProfile.created_at.desc())).all()
        return [profile_view(p) for p in rows]


def list_deleted_profiles() -> list[dict[str, Any]]:
    """Deleted voices, newest deletion first: they can be restored."""
    from sqlalchemy import select

    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    with db_session() as s:
        rows = s.scalars(select(BuddyVoiceProfile).where(BuddyVoiceProfile.deleted_at.is_not(None))
                         .order_by(BuddyVoiceProfile.deleted_at.desc())).all()
        return [profile_view(p) for p in rows]


def active_profile() -> Optional[dict[str, Any]]:
    """{"id", "name", "referencePath"} of the voice Buddy speaks with, or None."""
    from sqlalchemy import select

    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    try:
        with db_session() as s:
            p = s.scalars(select(BuddyVoiceProfile).where(BuddyVoiceProfile.active.is_(True),
                                                         BuddyVoiceProfile.deleted_at.is_(None)).limit(1)).first()
            return {"id": p.id, "name": p.name, "referencePath": p.reference_path,
                    "engine": p.engine or "chatterbox"} if p else None
    except Exception:  # noqa: BLE001 - no table yet (older database) → no cloned voice
        return None


class VoiceRejected(ValueError):
    """The recording cannot be used; `problems` says why."""

    def __init__(self, problems: list[str], report: dict[str, Any]):
        super().__init__("; ".join(problems))
        self.problems = problems
        self.report = report


def create_profile(*, name: str, audio_bytes: bytes, mime_type: str, owner_user_id: Optional[int],
                   consent: bool) -> dict[str, Any]:
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    if not consent:
        raise VoiceRejected(["Tick the consent box: only your own voice, with your agreement."], {})
    try:
        samples = trim_silence(decode_to_mono(audio_bytes))
    except Exception as err:  # noqa: BLE001
        raise VoiceRejected([f"The recording could not be read ({type(err).__name__})."], {}) from err
    report = check_recording(samples)
    match, heard = guide_match(audio_bytes, mime_type)
    report["guideMatch"] = match
    report["heard"] = heard
    problems = list(report["problems"])
    if match is not None and match < MIN_GUIDE_MATCH:
        problems.append(f"Only {round(match * 100)}% of the guide was heard. Read the whole guide text, "
                        "including the consent sentence at the end.")
    if problems:
        raise VoiceRejected(problems, report)
    profile_id = str(uuid.uuid4())
    from buddy.services.buddy import voice_store

    path = f"voices/{profile_id}.wav"
    wav = to_wav(samples)
    voice_store.engine()                       # opens the store (and its folders)
    voice_store.recording_path(profile_id).write_bytes(wav)
    original = f"originals/{profile_id}.{_extension(mime_type)}"
    voice_store.path_in_store(original).write_bytes(audio_bytes)   # exactly as uploaded / recorded
    _media().upload_stream(path, wav, "audio/wav")
    with db_session() as s:
        s.add(BuddyVoiceProfile(
            id=profile_id, name=(name or "My voice").strip()[:120], owner_user_id=owner_user_id,
            consent_text=CONSENT_CHECKBOX_TEXT + " Spoken: " + CONSENT_SENTENCE, reference_path=path,
            duration_s=report["seconds"], guide_match=match, quality_notes="\n".join(report["warnings"]),
            active=False, original_path=original))
    enroll(profile_id, wav)   # best effort: synthesis enrols again if the server was down
    return {"profile": next(p for p in list_profiles() if p["id"] == profile_id), "report": report}


ENGINES = ("chatterbox", "voicestudio")


def _engine_of(profile_id: str) -> tuple[str, Optional[str], str]:
    """(engine, the voice's id inside that engine, name). Defaults when the row is missing."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    try:
        with db_session() as s:
            row = s.get(BuddyVoiceProfile, profile_id)
            if row is None:
                return "chatterbox", None, "voice"
            return row.engine or "chatterbox", row.engine_voice_id, row.name
    except Exception:  # noqa: BLE001 - no table yet
        return "chatterbox", None, "voice"


def _recording(profile_id: str) -> bytes:
    """The voice's recording, from the voice store (older voices: the media folder)."""
    from buddy.services.buddy import voice_store

    source = voice_store.recording_path(profile_id)
    if source.is_file():
        return source.read_bytes()
    with _media().download(f"voices/{profile_id}.wav") as fh:
        return fh.read()


def _voicestudio_voice(profile_id: str) -> str:
    """The voice's VoiceStudio id, cloning it there from the recording the first time."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile
    from buddy.services.buddy import voicestudio

    _engine, voice_id, name = _engine_of(profile_id)
    if voice_id:
        return voice_id
    with db_session() as s:
        row = s.get(BuddyVoiceProfile, profile_id)
        consent_text = row.consent_text if row is not None else None
    voice_id = voicestudio.add_voice(f"Buddy - {name}", _recording(profile_id), transcript=guide_text_read(consent_text))
    with db_session() as s:
        row = s.get(BuddyVoiceProfile, profile_id)
        if row is not None:
            row.engine_voice_id = voice_id
    return voice_id


def engine_health_for(profile_id: Optional[str]) -> dict[str, Any]:
    """Health of the engine a voice uses (the voice server when none is given)."""
    engine = _engine_of(profile_id)[0] if profile_id else "chatterbox"
    if engine == "voicestudio":
        from buddy.services.buddy import voicestudio

        return voicestudio.health()
    return engine_health()


def set_engine(profile_id: str, engine: str) -> dict[str, Any]:
    """Switch the engine that makes this voice. VoiceStudio clones it from the
    same recording first; the filler clips are made again in the new engine."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.errors import BadRequestError, NotFoundError
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile

    if engine not in ENGINES:
        raise BadRequestError(f"engine must be one of {', '.join(ENGINES)}")
    with db_session() as s:
        row = s.get(BuddyVoiceProfile, profile_id)
        if row is None:
            raise NotFoundError(f"Voice {profile_id} not found")
        before = row.engine or "chatterbox"
        row.engine = engine
        active = bool(row.active)
    if engine == "voicestudio":
        try:
            _voicestudio_voice(profile_id)
        except Exception:
            with db_session() as s:
                row = s.get(BuddyVoiceProfile, profile_id)
                if row is not None:
                    row.engine = before
            raise
    if before != engine:
        _delete_fillers(profile_id)
        if active:
            threading.Thread(target=ensure_filler_clips, args=(profile_id,), daemon=True).start()
    return next(p for p in list_profiles() if p["id"] == profile_id)


def enroll(profile_id: str, wav: Optional[bytes] = None) -> bool:
    if _engine_of(profile_id)[0] == "voicestudio":
        try:
            _voicestudio_voice(profile_id)
            return True
        except Exception as err:  # noqa: BLE001
            logger.warning("[VoiceClone] VoiceStudio enrolment failed %s", {"profileId": profile_id, "error": str(err)})
            return False
    if wav is None:
        wav = _recording(profile_id)
    try:
        with _client(120) as c:
            r = c.put(f"/voices/{profile_id}", content=wav, headers={"Content-Type": "audio/wav"})
            r.raise_for_status()
        return True
    except Exception as err:  # noqa: BLE001
        logger.warning("[VoiceClone] enrolment failed %s", {"profileId": profile_id, "error": str(err)})
        return False


def set_active(profile_id: Optional[str]) -> None:
    """Make one profile Buddy's voice (None: back to the browser voice)."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile
    from buddy.errors import NotFoundError

    with db_session() as s:
        rows = s.query(BuddyVoiceProfile).filter(BuddyVoiceProfile.deleted_at.is_(None)).all()
        if profile_id and not any(r.id == profile_id for r in rows):
            raise NotFoundError(f"Voice {profile_id} not found")
        for r in rows:
            r.active = r.id == profile_id
    if profile_id:
        threading.Thread(target=ensure_filler_clips, args=(profile_id,), daemon=True).start()


def delete_profile(profile_id: str) -> None:
    """Delete a voice from the Voice page. It is only MARKED deleted: the record
    and the recording in the voice store stay, and `restore_profile` brings it
    back. The engines' copies and the media copies are removed (they are made
    again from the recording when needed)."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile
    from buddy.errors import NotFoundError
    from buddy.timeutil import utc_now

    with db_session() as s:
        row = s.get(BuddyVoiceProfile, profile_id)
        if row is None or row.deleted_at is not None:
            raise NotFoundError(f"Voice {profile_id} not found")
        studio_voice = row.engine_voice_id
        row.deleted_at = utc_now()
        row.active = False
        row.engine_voice_id = None      # VoiceStudio's copy goes below; a restore clones it again
    if studio_voice:   # also cloned in VoiceStudio: remove it there too (best effort)
        try:
            from buddy.services.buddy import voicestudio

            voicestudio.delete_voice(studio_voice)
        except Exception as err:  # noqa: BLE001
            logger.warning("[VoiceClone] VoiceStudio delete failed %s", {"profileId": profile_id, "error": str(err)})
    media = _media()
    for path in [f"voices/{profile_id}.wav", *[_filler_path(profile_id, t) for t in FILLER_TEXTS]]:
        try:
            target = media.resolve_path(path)
            if target.exists():
                target.unlink()
        except Exception:  # noqa: BLE001
            pass
    try:
        with _client(10) as c:
            c.delete(f"/voices/{profile_id}")
    except Exception:  # noqa: BLE001 - the server copy goes when it next restarts clean
        pass


_EXTENSIONS = {"webm": "webm", "ogg": "ogg", "wav": "wav", "wave": "wav", "x-wav": "wav", "mpeg": "mp3", "mp3": "mp3",
               "mp4": "m4a", "m4a": "m4a", "x-m4a": "m4a", "aac": "aac", "flac": "flac"}


def _extension(mime_type: str) -> str:
    sub = (mime_type or "").split(";")[0].strip().lower().rsplit("/", 1)[-1]
    return _EXTENSIONS.get(sub, "bin")


def keep_clip(profile_id: str, *, text: str, audio_bytes: bytes, tone: Optional[dict[str, Any]] = None,
              audio_ms: Optional[int] = None) -> dict[str, Any]:
    """Keep a preview the admin liked: the exact audio, with the text, tone and
    engine that made it (`tone` None: the voice's saved tone)."""
    from buddy.errors import BadRequestError, NotFoundError
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceClip, BuddyVoiceProfile
    from buddy.services.buddy import voice_store
    from buddy.services.buddy.voice_store import session as db_session

    if not audio_bytes.startswith(b"RIFF"):
        raise BadRequestError("The clip must be WAV audio from a preview.")
    with db_session() as s:
        row = s.get(BuddyVoiceProfile, profile_id)
        if row is None or row.deleted_at is not None:
            raise NotFoundError(f"Voice {profile_id} not found")
        used = clean_tone(tone) if tone is not None else clean_tone(row.tone)
        engine = row.engine or "chatterbox"
    clip_id = str(uuid.uuid4())
    path = f"clips/{clip_id}.wav"
    voice_store.path_in_store(path).write_bytes(audio_bytes)
    with db_session() as s:
        s.add(BuddyVoiceClip(id=clip_id, profile_id=profile_id, text=text.strip()[:2000], tone=used, engine=engine,
                            path=path, audio_ms=audio_ms))
    return next(c for c in list_clips(profile_id) if c["id"] == clip_id)


def delete_clip(clip_id: str) -> None:
    """Hide a kept clip. The record and the file stay in the voice store."""
    from buddy.errors import NotFoundError
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceClip
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.timeutil import utc_now

    with db_session() as s:
        row = s.get(BuddyVoiceClip, clip_id)
        if row is None or row.deleted_at is not None:
            raise NotFoundError(f"Clip {clip_id} not found")
        row.deleted_at = utc_now()


def restore_profile(profile_id: str) -> dict[str, Any]:
    """Bring a deleted voice back (not made active)."""
    from buddy.services.buddy.voice_store import session as db_session
    from buddy.models.buddy.buddy_voice_profile import BuddyVoiceProfile
    from buddy.errors import NotFoundError

    with db_session() as s:
        row = s.get(BuddyVoiceProfile, profile_id)
        if row is None or row.deleted_at is None:
            raise NotFoundError(f"Deleted voice {profile_id} not found")
        row.deleted_at = None
    enroll(profile_id)   # best effort, as when it was saved
    return next(p for p in list_profiles() if p["id"] == profile_id)


def _synth_body(profile_id: str, text: str, tone: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Request for the voice server: `tone` overrides (a preview), else the voice's saved tone."""
    return {"voiceId": profile_id, "text": text, **(clean_tone(tone) if tone is not None else profile_tone(profile_id))}


def synthesize(profile_id: str, text: str, timeout: float = 120.0,
               tone: Optional[dict[str, Any]] = None) -> tuple[bytes, dict[str, Any]]:
    """WAV bytes of `text` in the profile's voice, and timing headers."""
    if _engine_of(profile_id)[0] == "voicestudio":
        from buddy.services.buddy import voicestudio

        t0 = time.time()
        audio = voicestudio.speech(_voicestudio_voice(profile_id), text,
                                   clean_tone(tone) if tone is not None else profile_tone(profile_id), timeout)
        audio_ms = 0
        try:
            with wave.open(io.BytesIO(audio)) as w:
                audio_ms = int(w.getnframes() / (w.getframerate() or 1) * 1000)
        except Exception:  # noqa: BLE001
            pass
        return audio, {"synthMs": int((time.time() - t0) * 1000), "audioMs": audio_ms}
    body = _synth_body(profile_id, text, tone)
    with _client(timeout) as c:
        r = c.post("/synthesize", json=body)
        if r.status_code == 404:          # the server lost the voice (restart, new machine): enrol again
            if not enroll(profile_id):
                r.raise_for_status()
            r = c.post("/synthesize", json=body)
        r.raise_for_status()
        return r.content, {"synthMs": int(r.headers.get("X-Synth-Ms") or 0), "audioMs": int(r.headers.get("X-Audio-Ms") or 0)}


# ── streaming ────────────────────────────────────────────────────────────────
STREAM_SIZE = 0xFFFFFFFF   # "length unknown" in a WAV header: the browser plays until the stream ends


def wav_header(rate: int, data_bytes: Optional[int] = None) -> bytes:
    """44-byte header for 16-bit mono PCM. Without `data_bytes` it is a streaming
    header (sizes unknown); with it, the header of the finished file."""
    import struct

    data = STREAM_SIZE if data_bytes is None else data_bytes
    riff = STREAM_SIZE if data_bytes is None else 36 + data_bytes
    return (b"RIFF" + struct.pack("<I", riff) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
            + b"data" + struct.pack("<I", data))


def open_stream(profile_id: str, text: str, timeout: float = 120.0):
    """Start speaking `text` in the profile's voice. Returns (sample rate, an
    iterator of raw PCM chunks as each sentence is made). Raises before any audio
    when the voice server cannot speak (the caller then falls back)."""
    if _engine_of(profile_id)[0] == "voicestudio":
        from buddy.services.buddy import voicestudio

        return voicestudio.open_stream(_voicestudio_voice(profile_id), text, profile_tone(profile_id), timeout)
    body = _synth_body(profile_id, text, None)
    client = _client(timeout)
    try:
        response = client.send(client.build_request("POST", "/synthesize_stream", json=body), stream=True)
        if response.status_code == 404:          # the server lost the voice: enrol again
            response.close()
            if not enroll(profile_id):
                raise RuntimeError("the voice server does not know this voice and enrolment failed")
            response = client.send(client.build_request("POST", "/synthesize_stream", json=body), stream=True)
        if response.status_code >= 400:
            response.read()
            response.raise_for_status()
    except Exception:
        client.close()
        raise
    rate = int(response.headers.get("X-Sample-Rate") or SAMPLE_RATE)

    def chunks():
        try:
            for chunk in response.iter_bytes():
                if chunk:
                    yield chunk
        finally:
            response.close()
            client.close()

    return rate, chunks()


def stream_and_store(rate: int, chunks, on_complete) -> Any:
    """WAV bytes for the browser as they arrive: a streaming header, then each PCM
    chunk. When the stream ENDS NORMALLY, `on_complete(wav_bytes)` gets the whole
    file with a correct header (the stored copy reviewers play). A stream cut
    short (the candidate interrupted, the engine failed) is not stored, so the
    next request makes it again."""
    pcm = bytearray()
    complete = False
    try:
        yield wav_header(rate)
        for chunk in chunks:
            pcm.extend(chunk)
            yield chunk
        complete = True
    finally:
        if complete and pcm:
            try:
                on_complete(wav_header(rate, len(pcm)) + bytes(pcm))
            except Exception as err:  # noqa: BLE001
                logger.warning("[VoiceClone] storing the streamed audio failed %s", {"error": str(err)})


# ── fillers in the same voice ────────────────────────────────────────────────
def _filler_path(profile_id: str, text: str) -> str:
    slug = re.sub(r"[^a-z]+", "-", text.lower()).strip("-")
    return f"voices/{profile_id}/fillers/{slug}.wav"


def ensure_filler_clips(profile_id: str) -> int:
    media = _media()
    made = 0
    for text in FILLER_TEXTS:
        path = _filler_path(profile_id, text)
        if media.exists(path):
            continue
        try:
            audio, _ = synthesize(profile_id, text)
            media.upload_stream(path, audio, "audio/wav")
            made += 1
        except Exception as err:  # noqa: BLE001
            logger.warning("[VoiceClone] filler clip failed %s", {"profileId": profile_id, "text": text, "error": str(err)})
    return made


def filler_clip_urls() -> dict[str, str]:
    """{filler text: signed URL} for the active voice's ready clips ({} = use the browser voice)."""
    active = active_profile()
    if not active:
        return {}
    media = _media()
    out = {}
    for text in FILLER_TEXTS:
        path = _filler_path(active["id"], text)
        if media.exists(path):
            out[text] = media.signed_url_for(path)
    return out
