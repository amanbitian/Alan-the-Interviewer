from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk


class BuddyPromptLibrary(Base):
    """Versioned prompt library. One row per (prompt_id, version) tuple."""

    __tablename__ = "alan_prompt_library"
    __table_args__ = (
        UniqueConstraint("prompt_id", "version", name="uq_prompts_id_version"),
        Index("idx_prompts_active", "is_active"),
    )

    id: Mapped[str] = uuid_pk()
    prompt_id: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # ClaimCategory value.
    claim_category: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    claim_subtype: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    interview_stage: Mapped[str] = mapped_column(String(50), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_text: Mapped[str] = mapped_column(Text, nullable=False)
    expected_signal_types: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    followup_logic: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = created_at_col()
