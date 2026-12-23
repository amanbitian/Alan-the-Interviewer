from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_prompt_library import BuddyPromptLibrary
from buddy.repositories.buddy._base import BaseRepository


class BuddyPromptLibraryRepository(BaseRepository[BuddyPromptLibrary]):
    model = BuddyPromptLibrary

    def find_active(self, db: Session) -> list[BuddyPromptLibrary]:
        stmt = (
            select(BuddyPromptLibrary)
            .where(BuddyPromptLibrary.is_active == 1)
            .order_by(BuddyPromptLibrary.interview_stage.asc(), BuddyPromptLibrary.prompt_id.asc())
        )
        return list(db.scalars(stmt).all())

    def find_all(self, db: Session) -> list[BuddyPromptLibrary]:
        stmt = select(BuddyPromptLibrary).order_by(
            BuddyPromptLibrary.interview_stage.asc(), BuddyPromptLibrary.prompt_id.asc()
        )
        return list(db.scalars(stmt).all())
