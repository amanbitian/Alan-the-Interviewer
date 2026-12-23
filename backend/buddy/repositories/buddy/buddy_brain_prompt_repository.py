from __future__ import annotations

from typing import Optional

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, joinedload

from buddy.models.buddy.buddy_brain_prompt import BuddyBrainPrompt, BrainPromptCategory
from buddy.repositories.buddy._base import BaseRepository


class BuddyBrainPromptRepository(BaseRepository[BuddyBrainPrompt]):
    model = BuddyBrainPrompt

    def find_active_by_key_and_challenge(
        self, db: Session, prompt_key: str, challenge_id: Optional[int]
    ) -> Optional[BuddyBrainPrompt]:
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
            stmt = stmt.where(BuddyBrainPrompt.challenge_id.is_(None))
        else:
            stmt = stmt.where(BuddyBrainPrompt.challenge_id == challenge_id)
        return db.scalars(stmt.limit(1)).first()

    def _active_query(self, prompt_key: str) -> Select:
        return (
            select(BuddyBrainPrompt)
            .options(joinedload(BuddyBrainPrompt.model))
            .where(
                BuddyBrainPrompt.prompt_key == prompt_key,
                BuddyBrainPrompt.category == BrainPromptCategory.SYSTEM_PROMPT.value,
                BuddyBrainPrompt.is_active == 1,
            )
            # Active-only selection; newest-created wins if multiple are active.
            .order_by(BuddyBrainPrompt.created_at.desc(), BuddyBrainPrompt.id.desc())
        )

    def find_active_by_key_and_version(
        self, db: Session, prompt_key: str, version: str
    ) -> Optional[BuddyBrainPrompt]:
        """Active `system_prompt` row for a (key, version) pair (subcategory NULL).
        Eager-loads `model` so PromptStore can return model.model_name."""
        stmt = (
            select(BuddyBrainPrompt)
            .options(joinedload(BuddyBrainPrompt.model))
            .where(
                BuddyBrainPrompt.prompt_key == prompt_key,
                BuddyBrainPrompt.category == BrainPromptCategory.SYSTEM_PROMPT.value,
                BuddyBrainPrompt.version == version,
                BuddyBrainPrompt.is_active == 1,
            )
            .limit(1)
        )
        return db.scalars(stmt).first()

    def find_active_stage_signals(
        self, db: Session, prompt_key: str, version: str
    ) -> list[BuddyBrainPrompt]:
        """All active stage_signal rows for a key+version. Caller buckets by
        subcategory (= stage_id)."""
        return self._find_active_by_category(
            db, prompt_key, version, BrainPromptCategory.STAGE_SIGNAL
        )

    def find_active_role_overlays(
        self, db: Session, prompt_key: str, version: str
    ) -> list[BuddyBrainPrompt]:
        """Active role_overlay rows for a key+version. Caller buckets by
        subcategory (= role_key)."""
        return self._find_active_by_category(
            db, prompt_key, version, BrainPromptCategory.ROLE_OVERLAY
        )

    def _find_active_by_category(
        self, db: Session, prompt_key: str, version: str, category: BrainPromptCategory
    ) -> list[BuddyBrainPrompt]:
        stmt = select(BuddyBrainPrompt).where(
            BuddyBrainPrompt.prompt_key == prompt_key,
            BuddyBrainPrompt.category == category.value,
            BuddyBrainPrompt.version == version,
            BuddyBrainPrompt.is_active == 1,
        )
        return list(db.scalars(stmt).all())

    def find_one_by_key_sub_version(
        self, db: Session, prompt_key: str, subcategory: Optional[str], version: str
    ) -> Optional[BuddyBrainPrompt]:
        sub_clause = (
            BuddyBrainPrompt.subcategory.is_(None)
            if subcategory is None
            else BuddyBrainPrompt.subcategory == subcategory
        )
        stmt = (
            select(BuddyBrainPrompt)
            .where(
                BuddyBrainPrompt.prompt_key == prompt_key,
                sub_clause,
                BuddyBrainPrompt.version == version,
                BuddyBrainPrompt.is_active == 1,
            )
            .limit(1)
        )
        return db.scalars(stmt).first()
