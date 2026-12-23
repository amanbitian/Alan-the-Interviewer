from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import DateTime3, created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyInterviewTurn(Base):
    """Every conversational exchange as an ordered sequence. Contains TTS timing,
    latency and episode-marker columns needed for reviewer playback."""

    __tablename__ = "alan_interview_turns"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence_num", name="uq_turns_session_seq"),
        Index("idx_turns_session", "session_id", "sequence_num"),
        Index("idx_turns_tts_provider", "tts_provider"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    sequence_num: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # TurnRole value.
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    content_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    audio_gcs_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    utterance_start: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    total_utterance_latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tts_duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Provider that actually synthesized this turn, including fallbacks.
    tts_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    # Provider model id that actually synthesized this turn.
    tts_model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    gcs_upload_duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    brain_processing_duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    tts_audio_gcs_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    tts_generated_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    tts_playback_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    tts_playback_ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    tts_delivery_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    candidate_response_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    response_start_latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    answer_duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    answer_classification: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    # Local addition: how the candidate gave this answer — "voice" or "typed" (null = voice, older rows).
    input_mode: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    # Per-turn classification payload. Brain path: {classification,
    # brainClassification, latencyMs} + meta markers (meta.resumedFromAnsweredPause,
    # meta-request gate fields). Legacy fallback path (brain.advance threw):
    # ClassificationService's {classification, keySignals, inlineEvidence, latencyMs}.
    classification_payload: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    response_delay_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    episode_label: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    episode_video_offset_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
