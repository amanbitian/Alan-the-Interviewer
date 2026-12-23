from __future__ import annotations

from typing import Optional, Union

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_media_artifact import BuddyMediaArtifact
from buddy.repositories.buddy._base import BaseRepository
from buddy.services.buddy.types.enums import MediaArtifactType

_TypeArg = Optional[Union[MediaArtifactType, str]]


def _type_value(t: Union[MediaArtifactType, str]) -> str:
    return t.value if isinstance(t, MediaArtifactType) else t


class BuddyMediaArtifactRepository(BaseRepository[BuddyMediaArtifact]):
    model = BuddyMediaArtifact

    def find_by_session(
        self, db: Session, session_id: str, type: _TypeArg = None
    ) -> list[BuddyMediaArtifact]:
        stmt = select(BuddyMediaArtifact).where(BuddyMediaArtifact.session_id == session_id)
        if type:
            stmt = stmt.where(BuddyMediaArtifact.type == _type_value(type))
        stmt = stmt.order_by(BuddyMediaArtifact.created_at.asc())
        return list(db.scalars(stmt).all())

    def count_by_type(
        self, db: Session, session_id: str, type: Union[MediaArtifactType, str]
    ) -> int:
        stmt = select(func.count()).select_from(BuddyMediaArtifact).where(
            BuddyMediaArtifact.session_id == session_id,
            BuddyMediaArtifact.type == _type_value(type),
        )
        return int(db.scalar(stmt) or 0)

    def find_by_sessions(
        self, db: Session, session_ids: list[str], type: _TypeArg = None
    ) -> list[BuddyMediaArtifact]:
        """Batch form of `find_by_session` — ordered by session, then capture order."""
        if not session_ids:
            return []
        stmt = select(BuddyMediaArtifact).where(BuddyMediaArtifact.session_id.in_(session_ids))
        if type:
            stmt = stmt.where(BuddyMediaArtifact.type == _type_value(type))
        stmt = stmt.order_by(BuddyMediaArtifact.session_id.asc(), BuddyMediaArtifact.created_at.asc())
        return list(db.scalars(stmt).all())
