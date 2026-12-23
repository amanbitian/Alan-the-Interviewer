from __future__ import annotations

import enum
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import MediumText, created_at_col, updated_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_ai_model import BuddyAiModel
    from buddy.models.platform import Dv2Challenge


class BrainPromptCategory(str, enum.Enum):
    SYSTEM_PROMPT = "system_prompt"
    STAGE_SIGNAL = "stage_signal"
    ROLE_OVERLAY = "role_overlay"


class BuddyBrainPrompt(Base):
    """The brain's prompt library — single home for every prompt the brain uses.

    Three categories share this table:
      - system_prompt : the long system prompt for an LLM call (subcategory NULL;
                        e.g. M1 plan, M4 evaluator, M5 scorer)
      - stage_signal  : per-stage expected/risk signals fed into M4 context
                        (subcategory = stage_id, e.g. 'employment_0', 'education')
      - role_overlay  : per-role probes / priority claims fed into M1 context
                        (subcategory = role_key, e.g. 'software_developer')

    Runtime selection is by `is_active` (one active row per
    (prompt_key, challenge_id)); `version` is a label.
    """

    __tablename__ = "alan_brain_prompts"
    __table_args__ = (
        UniqueConstraint(
            "prompt_key", "challenge_id", "version", name="uq_prompt_key_challenge_version"
        ),
        Index("idx_brain_prompts_active", "prompt_key", "subcategory", "is_active"),
        Index("idx_brain_prompts_category", "category", "is_active"),
    )

    id: Mapped[str] = uuid_pk()
    # Which brain call this prompt feeds: m1_plan, m4_evaluator_fast, m4_liveness,
    # m5_scorer, cx_scorer, evidence_consolidator, dynamic_followup,
    # m0_claim_extractor, tone_check, ...
    prompt_key: Mapped[str] = mapped_column(String(100), nullable=False)
    # BrainPromptCategory value.
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    # stage_signal: stage_id; role_overlay: role_key; system_prompt: NULL.
    subcategory: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # Matches PROMPT_VERSION or SCORER_PROMPT_VERSION at authoring time.
    version: Mapped[str] = mapped_column(String(20), nullable=False)
    # FK -> alan_ai_models.id. NULL falls back to BUDDY_BRAIN_PROVIDER + tier
    # resolution in BrainLlmClient.
    model_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("alan_ai_models.id"), nullable=True
    )
    # Optional challenge association (logical FK -> dv2_challenge.challenge_id).
    challenge_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(MediumText, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()

    # Read-only relations for admin-list joins; the FK columns above remain the
    # source of truth for writes.
    challenge: Mapped[Optional["Dv2Challenge"]] = relationship(
        primaryjoin="foreign(BuddyBrainPrompt.challenge_id) == Dv2Challenge.challenge_id",
        lazy="select",
        viewonly=True,
    )
    model: Mapped[Optional["BuddyAiModel"]] = relationship(lazy="select", viewonly=True)
