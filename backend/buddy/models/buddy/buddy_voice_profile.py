from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from buddy.timeutil import utc_now


class VoiceStoreBase(DeclarativeBase):
    """Tables of the voice store (data/voices/voices.db, see
    `buddy.services.buddy.voice_store`), kept apart from the app database so
    every launch of Buddy sees the same voices."""


class BuddyVoiceProfile(VoiceStoreBase):
    """A recorded voice Buddy can speak with (local addition; see
    `buddy.services.buddy.voice_clone`). Kept in the voice store: the recording
    is `data/voices/recordings/<id>.wav`; the row keeps who recorded it and
    their consent."""

    __tablename__ = "alan_voice_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Admin who recorded it (the voice's owner) and their consent statement.
    owner_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    consent_text: Mapped[str] = mapped_column(Text, nullable=False)
    consented_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    reference_path: Mapped[str] = mapped_column(String(255), nullable=False)
    duration_s: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Recording checks: share of the guide text heard, loudness, clipping.
    guide_match: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    quality_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Buddy speaks with the active profile; at most one is active.
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # How Buddy speaks in this voice: {"exaggeration", "cfgWeight"} (null = defaults).
    tone: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    # Which engine makes this voice: "chatterbox" (Buddy's voice server, null = this)
    # or "voicestudio" (VoiceStudio in Docker); and the voice's id inside that engine.
    engine: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    engine_voice_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    # Set when the voice is deleted on the Voice page. The record and recording
    # stay, so it can be restored; nothing removes them for good.
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # The recording exactly as uploaded or recorded (before trimming and
    # converting), relative to the voice store: originals/<id>.<ext>. Null for
    # voices saved before originals were kept.
    original_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class BuddyVoiceClip(VoiceStoreBase):
    """A preview the admin liked and kept ("Keep this clip" on the Voice page):
    the exact audio heard, with the text, tone and engine that made it. The
    file is clips/<id>.wav in the voice store; deleting only hides it."""

    __tablename__ = "alan_voice_clips"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    profile_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # {"exaggeration", "cfgWeight"} the clip was made with.
    tone: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    engine: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    audio_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
