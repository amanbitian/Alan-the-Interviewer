from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CHAR, BigInteger, ForeignKey, Index, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import DateTime3, created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession


class BuddyMediaArtifact(Base):
    """Only TTS audio chunks and per-turn snapshots — full interview recordings
    are written to `vetting_video_recording` by the recording webhook."""

    __tablename__ = "alan_media_artifacts"
    __table_args__ = (Index("idx_media_session", "session_id"),)

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    # MediaArtifactType value.
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    gcs_bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    gcs_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sequence_num: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    # For SNAPSHOT rows: the alan_liveness_results row this frame was grabbed for
    # (snapshots ride the liveness-check cadence). Null for older snapshots,
    # TTS/audio artifacts, and when the liveness POST failed but the frame uploaded.
    liveness_result_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    encryption_key_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    retention_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime3, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
