from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_prompt_library import AlanPromptLibrary
from alan.repositories.alan._base import BaseRepository


class AlanPromptLibraryRepository(BaseRepository[AlanPromptLibrary]):
    model = AlanPromptLibrary

    def find_active(self, db: Session) -> list[AlanPromptLibrary]:
        stmt = (
            select(AlanPromptLibrary)
            .where(AlanPromptLibrary.is_active == 1)
            .order_by(AlanPromptLibrary.interview_stage.asc(), AlanPromptLibrary.prompt_id.asc())
        )
        return list(db.scalars(stmt).all())

    def find_all(self, db: Session) -> list[AlanPromptLibrary]:
        stmt = select(AlanPromptLibrary).order_by(
            AlanPromptLibrary.interview_stage.asc(), AlanPromptLibrary.prompt_id.asc()
        )
        return list(db.scalars(stmt).all())
