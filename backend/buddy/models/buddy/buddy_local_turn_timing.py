from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import CHAR, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk


class BuddyLocalTurnTiming(Base):
    """Local-only (no hosted entity): where the silence between "the candidate
    stopped talking" and "Buddy started speaking" went, one row per reply.

    Keyed by the INTERVIEWER turn that was the reply. The server half is written
    when the reply is produced (speech-to-text and model time); the browser half
    arrives a moment later, once the reply has actually started playing (how long
    end-of-speech detection waited, the request round trip, and how long the
    voice took to start). Either half may be missing — a transcript-only turn
    has no speech-to-text time, a closed tab never reports playback.

    Kept in its own table so the ported `alan_interview_turns` entity stays
    column-for-column identical to the hosted one.
    """

    __tablename__ = "alan_local_turn_timings"
    __table_args__ = (
        UniqueConstraint("interviewer_turn_id", name="uq_local_turn_timing_turn"),
        Index("idx_local_turn_timing_session", "session_id", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    # Not foreign keys: an answer continuation deletes and re-creates turns, and
    # a timing row for a question nobody heard is simply never shown.
    interviewer_turn_id: Mapped[str] = mapped_column(CHAR(36), nullable=False)
    candidate_turn_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)

    # ── server half ──────────────────────────────────────────────────────────
    transcript_source: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    answer_audio_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    stt_latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    brain_processing_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Request received → reply ready to send (speech-to-text + model + database).
    server_total_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # ── browser half ─────────────────────────────────────────────────────────
    # Last detected voice → the browser decided the answer was over.
    end_of_speech_wait_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Answer sent → reply received (upload + server + download).
    round_trip_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Reply received → the first sound of Buddy's voice.
    speech_start_delay_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Last detected voice → the first sound of Buddy's voice: what the candidate sat through.
    total_silence_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    playback_via: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    voice_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    # 1 = a voice installed on the device, 0 = a network voice, NULL = unknown.
    voice_local: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = created_at_col()
