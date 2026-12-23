from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import created_at_col, updated_at_col


class BuddyAiModel(Base):
    """Allowed LLM models for the Buddy brain — the authoritative list surfaced as
    the model dropdown in the "Buddy AI Prompts" admin page and referenced by
    `alan_brain_prompts.model_id`.

    `model_name` is the exact literal snapshot id sent to the provider SDK
    (e.g. 'gpt-5.4', 'claude-sonnet-4-6'); `provider` records which family it
    belongs to so the admin UI can group them and the runtime can pick the
    right client.
    """

    __tablename__ = "alan_ai_models"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # 'openai' | 'anthropic' — which SDK client the runtime routes this to.
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
