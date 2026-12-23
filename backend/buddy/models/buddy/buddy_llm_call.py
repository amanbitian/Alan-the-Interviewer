from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import CHAR, JSON, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_ai_model import BuddyAiModel
    from buddy.models.buddy.buddy_brain_prompt import BuddyBrainPrompt


class BuddyLlmCall(Base):
    """Append-only capture of every brain LLM call — the COMPLETE request and
    response objects, one row per call. Written fire-and-forget after the call
    settles (success OR error), so it never adds latency to the candidate-facing
    turn and a failed insert never breaks the interview.

    Scope: brain reasoning calls only (m0_claim_extractor, m1_plan,
    m4_evaluator_fast, m4_liveness, m5_scorer, cx_scorer, evidence_consolidator,
    dynamic_followup, tone_check) across providers. Payloads include candidate
    resume + answer text (PII) — treat as restricted, insert-only.

    `session_id` is a plain indexed column with NO foreign key: this is a
    best-effort audit sink, so a referential mismatch must never reject the insert.
    """

    __tablename__ = "alan_llm_calls"
    __table_args__ = (
        Index("idx_llm_call_session", "session_id", "created_at"),
        Index("idx_llm_call_type", "session_id", "call_type"),
        Index("idx_llm_call_model", "model_id"),
        Index("idx_llm_call_prompt", "prompt_id"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[Optional[str]] = mapped_column(CHAR(36), nullable=True)
    # BrainCallType — e.g. m4_evaluator_fast, m1_plan, dynamic_followup.
    call_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # Resolved provider for this call: 'anthropic' | 'openai'.
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    # Literal model snapshot id actually invoked — source of truth, always set
    # (including env/legacy models not registered in alan_ai_models).
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    # FK -> alan_ai_models.id, resolved by matching `model`; NULL when unregistered.
    model_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("alan_ai_models.id"), nullable=True
    )
    # FK -> alan_brain_prompts.id — the EXACT (version-pinned) prompt row used.
    # NULL for the legacy hardcoded-prompt path (rendered prompt is in `request`).
    prompt_id: Mapped[Optional[str]] = mapped_column(
        CHAR(36), ForeignKey("alan_brain_prompts.id"), nullable=True
    )
    # Full request payload sent to the provider (model, params, system, user).
    request: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # Full raw provider response object; null on error / no response.
    response: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cache_read_input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cache_creation_input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    queue_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_error: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()

    # Read-only relations for reviewer/analytics joins.
    model_ref: Mapped[Optional["BuddyAiModel"]] = relationship(lazy="select", viewonly=True)
    prompt_ref: Mapped[Optional["BuddyBrainPrompt"]] = relationship(lazy="select", viewonly=True)
