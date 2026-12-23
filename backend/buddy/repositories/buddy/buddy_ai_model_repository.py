from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_ai_model import BuddyAiModel
from buddy.repositories.buddy._base import BaseRepository


class BuddyAiModelRepository(BaseRepository[BuddyAiModel]):
    model = BuddyAiModel

    def find_active(self, db: Session) -> list[BuddyAiModel]:
        """Active models for the admin dropdown, grouped by provider then name."""
        stmt = (
            select(BuddyAiModel)
            .where(BuddyAiModel.is_active == 1)
            .order_by(BuddyAiModel.provider.asc(), BuddyAiModel.model_name.asc())
        )
        return list(db.scalars(stmt).all())
