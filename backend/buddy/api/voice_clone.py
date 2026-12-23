"""Local addition — Voice page API (admin only): record a voice for Buddy,
check it, preview it and choose the voice Buddy speaks with.
See `buddy.services.buddy.voice_clone`."""
from __future__ import annotations

import base64
import binascii
import re
from typing import Optional

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from buddy.api.auth import require_admin
from buddy.api.common import respond_raw
from buddy.errors import BadRequestError, NotFoundError
from buddy.services.buddy import voice_clone

router = APIRouter(prefix="/api/local/voice")


def voicestudio_health() -> dict:
    from buddy.services.buddy import voicestudio

    return voicestudio.health(max_age_s=0)


def voice_store_info() -> dict:
    from buddy.services.buddy import voice_store

    return {"database": str(voice_store.db_path()), "recordings": str(voice_store.recordings_dir()),
            "backups": str(voice_store.store_dir() / "backups")}


_DATA_URL_PREFIX = re.compile(r"^data:[^,]*,")


class VoiceProfileBody(BaseModel):
    name: str = Field(default="My voice", max_length=120)
    # The recording as a data URL or bare base64 (webm/ogg from the recorder, or an uploaded wav/mp3/m4a).
    audio: str = Field(min_length=16)
    mimeType: str = Field(default="audio/webm", max_length=100)
    consent: bool = False
    # Local addition: the cloning method — "chatterbox" (Buddy's voice server, GPU) or
    # "voicestudio" (VoiceStudio's VoxCPM2). Default: chatterbox.
    engine: str = Field(default="chatterbox", max_length=16)


class EngineBody(BaseModel):
    engine: str = Field(max_length=16)


class ActiveVoiceBody(BaseModel):
    profileId: Optional[str] = None


class ToneBody(BaseModel):
    exaggeration: float = Field(default=0.5, ge=0.0, le=2.0)
    cfgWeight: float = Field(default=0.5, ge=0.0, le=1.0)


class PreviewBody(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    # Try a tone without saving it (None: the voice's saved tone).
    tone: Optional[ToneBody] = None


class ClipBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    # The preview's WAV as a data URL or bare base64: exactly what was heard.
    audio: str = Field(min_length=16)
    # The tone the preview was made with (None: the voice's saved tone).
    tone: Optional[ToneBody] = None
    audioMs: Optional[int] = None


@router.get("")
def get_voice_page(user: dict = Depends(require_admin)):
    profiles = voice_clone.list_profiles()
    return respond_raw({
        "engine": voice_clone.engine_health(max_age_s=0),
        # Local addition: VoiceStudio, the second engine (services/buddy/voicestudio.py).
        "voicestudio": voicestudio_health(),
        "guideText": voice_clone.GUIDE_TEXT,
        "consentText": voice_clone.CONSENT_CHECKBOX_TEXT,
        "minSeconds": voice_clone.MIN_SECONDS,
        "maxSeconds": voice_clone.MAX_SECONDS,
        "profiles": profiles,
        "activeId": next((p["id"] for p in profiles if p["active"]), None),
        # Local addition: deleted voices can be restored; where every voice is kept.
        "deletedProfiles": voice_clone.list_deleted_profiles(),
        "store": voice_store_info(),
    })


@router.post("/profiles")
def post_voice_profile(body: VoiceProfileBody = Body(...), user: dict = Depends(require_admin)):
    try:
        audio = base64.b64decode(_DATA_URL_PREFIX.sub("", body.audio, count=1), validate=False)
    except (binascii.Error, ValueError) as err:
        raise BadRequestError("audio must be base64") from err
    try:
        result = voice_clone.create_profile(name=body.name, audio_bytes=audio, mime_type=body.mimeType,
                                            owner_user_id=user.get("userId"), consent=body.consent)
    except voice_clone.VoiceRejected as rejected:
        # 422 with the reasons, so the page can say what to fix.
        return JSONResponse(status_code=422, content={"success": False, "data": {
            "problems": rejected.problems, "report": rejected.report}, "message": "; ".join(rejected.problems)})
    if body.engine != "chatterbox":
        # The voice is saved either way; cloning it in the chosen engine is a second step.
        try:
            result["profile"] = voice_clone.set_engine(result["profile"]["id"], body.engine)
        except Exception as err:  # noqa: BLE001
            result["engineError"] = f"Saved, but VoiceStudio could not clone it yet: {err}"
    return respond_raw(result)


@router.put("/active")
def put_active_voice(body: ActiveVoiceBody = Body(...), user: dict = Depends(require_admin)):
    voice_clone.set_active(body.profileId)
    return respond_raw({"activeId": body.profileId})


@router.post("/profiles/{profileId}/preview")
def preview_voice(profileId: str, body: PreviewBody = Body(...), user: dict = Depends(require_admin)):
    if not any(p["id"] == profileId for p in voice_clone.list_profiles()):
        raise NotFoundError(f"Voice {profileId} not found")
    health = voice_clone.engine_health_for(profileId)
    if not health.get("ready"):
        return JSONResponse(status_code=503, content={"success": False, "message": health.get("error")
                                                      or "The voice engine is still loading."})
    try:
        audio, timing = voice_clone.synthesize(profileId, body.text,
                                               tone=body.tone.model_dump() if body.tone else None)
    except Exception as err:  # noqa: BLE001
        return JSONResponse(status_code=502, content={"success": False, "message": f"The voice engine failed: {err}"})
    return Response(audio, media_type="audio/wav", headers={
        "X-Synth-Ms": str(timing["synthMs"]), "X-Audio-Ms": str(timing["audioMs"]), "Cache-Control": "no-store"})


@router.put("/profiles/{profileId}/tone")
def put_voice_tone(profileId: str, body: ToneBody = Body(...), user: dict = Depends(require_admin)):
    return respond_raw({"tone": voice_clone.set_tone(profileId, body.model_dump())})


@router.put("/profiles/{profileId}/engine")
def put_voice_engine(profileId: str, body: EngineBody = Body(...), user: dict = Depends(require_admin)):
    """Switch which engine makes this voice (VoiceStudio clones it from the same recording)."""
    try:
        return respond_raw({"profile": voice_clone.set_engine(profileId, body.engine)})
    except (BadRequestError, NotFoundError):
        raise
    except Exception as err:  # noqa: BLE001
        return JSONResponse(status_code=502, content={"success": False, "message": f"VoiceStudio could not clone this voice: {err}"})


@router.delete("/profiles/{profileId}")
def delete_voice_profile(profileId: str, user: dict = Depends(require_admin)):
    voice_clone.delete_profile(profileId)
    return respond_raw({"deleted": profileId})


@router.post("/profiles/{profileId}/restore")
def restore_voice_profile(profileId: str, user: dict = Depends(require_admin)):
    return respond_raw({"profile": voice_clone.restore_profile(profileId)})


@router.post("/profiles/{profileId}/clips")
def keep_voice_clip(profileId: str, body: ClipBody = Body(...), user: dict = Depends(require_admin)):
    """Keep a preview the admin liked (the voice store's alan_voice_clips)."""
    try:
        audio = base64.b64decode(_DATA_URL_PREFIX.sub("", body.audio, count=1), validate=False)
    except (binascii.Error, ValueError) as err:
        raise BadRequestError("audio must be base64") from err
    return respond_raw({"clip": voice_clone.keep_clip(profileId, text=body.text, audio_bytes=audio,
                                                      tone=body.tone.model_dump() if body.tone else None,
                                                      audio_ms=body.audioMs)})


@router.delete("/clips/{clipId}")
def delete_voice_clip(clipId: str, user: dict = Depends(require_admin)):
    voice_clone.delete_clip(clipId)
    return respond_raw({"deleted": clipId})
