from __future__ import annotations

from typing import Optional

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, joinedload

from alan.models.alan.alan_brain_prompt import AlanBrainPrompt, BrainPromptCategory
from alan.repositories.alan._base import BaseRepository


class AlanBrainPromptRepository(BaseRepository[AlanBrainPrompt]):
    model = AlanBrainPrompt

    def find_active_by_key_and_challenge(
        self, db: Session, prompt_key: str, challenge_id: Optional[int]
    ) -> Optional[AlanBrainPrompt]:
        """Resolve the prompt the runtime should use for a step: the ACTIVE row for
        the EXACT (prompt_key, challenge_id). No global fallback — if the
        session's challenge has no active row for this key this returns None and
        PromptStore raises, so missing per-challenge config fails loud.

        Selection is by `is_active` only — `version` is a display label. The
        invariant is one active row per (prompt_key, challenge_id); if more than
        one exists we fail safe to the newest by `created_at`. Eager-loads
        `model` so PromptStore can read the literal model snapshot id.
        """
        stmt = self._active_query(prompt_key)
        if challenge_id is None:
            stmt = stmt.where(AlanBrainPrompt.challenge_id.is_(None))
        else:
            stmt = stmt.where(AlanBrainPrompt.challenge_id == challenge_id)
        return db.scalars(stmt.limit(1)).first()

    def _active_query(self, prompt_key: str) -> Select:
        return (
            select(AlanBrainPrompt)
            .options(joinedload(AlanBrainPrompt.model))
            .where(
                AlanBrainPrompt.prompt_key == prompt_key,
                AlanBrainPrompt.category == BrainPromptCategory.SYSTEM_PROMPT.value,
                AlanBrainPrompt.is_active == 1,
            )
            # Active-only selection; newest-created wins if multiple are active.
            .order_by(AlanBrainPrompt.created_at.desc(), AlanBrainPrompt.id.desc())
        )

    def find_active_by_key_and_version(
        self, db: Session, prompt_key: str, version: str
    ) -> Optional[AlanBrainPrompt]:
        """Active `system_prompt` row for a (key, version) pair (subcategory NULL).
        Eager-loads `model` so PromptStore can return model.model_name."""
        stmt = (
            select(AlanBrainPrompt)
            .options(joinedload(AlanBrainPrompt.model))
            .where(
                AlanBrainPrompt.prompt_key == prompt_key,
                AlanBrainPrompt.category == BrainPromptCategory.SYSTEM_PROMPT.value,
                AlanBrainPrompt.version == version,
                AlanBrainPrompt.is_active == 1,
            )
            .limit(1)
        )
        return db.scalars(stmt).first()

    def find_active_stage_signals(
        self, db: Session, prompt_key: str, version: str
    ) -> list[AlanBrainPrompt]:
        """All active stage_signal rows for a key+version. Caller buckets by
        subcategory (= stage_id)."""
        return self._find_active_by_category(
            db, prompt_key, version, BrainPromptCategory.STAGE_SIGNAL
        )

    def find_active_role_overlays(
        self, db: Session, prompt_key: str, version: str
    ) -> list[AlanBrainPrompt]:
        """Active role_overlay rows for a key+version. Caller buckets by
        subcategory (= role_key)."""
        return self._find_active_by_category(
            db, prompt_key, version, BrainPromptCategory.ROLE_OVERLAY
        )

    def _find_active_by_category(
        self, db: Session, prompt_key: str, version: str, category: BrainPromptCategory
    ) -> list[AlanBrainPrompt]:
        stmt = select(AlanBrainPrompt).where(
            AlanBrainPrompt.prompt_key == prompt_key,
            AlanBrainPrompt.category == category.value,
            AlanBrainPrompt.version == version,
            AlanBrainPrompt.is_active == 1,
        )
        return list(db.scalars(stmt).all())

    def find_one_by_key_sub_version(
        self, db: Session, prompt_key: str, subcategory: Optional[str], version: str
    ) -> Optional[AlanBrainPrompt]:
        sub_clause = (
            AlanBrainPrompt.subcategory.is_(None)
            if subcategory is None
            else AlanBrainPrompt.subcategory == subcategory
        )
        stmt = (
            select(AlanBrainPrompt)
            .where(
                AlanBrainPrompt.prompt_key == prompt_key,
                sub_clause,
                AlanBrainPrompt.version == version,
                AlanBrainPrompt.is_active == 1,
            )
            .limit(1)
        )
        return db.scalars(stmt).first()
