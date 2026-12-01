from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_ai_model import AlanAiModel
from alan.repositories.alan._base import BaseRepository


class AlanAiModelRepository(BaseRepository[AlanAiModel]):
    model = AlanAiModel

    def find_active(self, db: Session) -> list[AlanAiModel]:
        """Active models for the admin dropdown, grouped by provider then name."""
        stmt = (
            select(AlanAiModel)
            .where(AlanAiModel.is_active == 1)
            .order_by(AlanAiModel.provider.asc(), AlanAiModel.model_name.asc())
        )
        return list(db.scalars(stmt).all())
