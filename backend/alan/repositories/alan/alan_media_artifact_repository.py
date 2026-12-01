from __future__ import annotations

from typing import Optional, Union

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from alan.models.alan.alan_media_artifact import AlanMediaArtifact
from alan.repositories.alan._base import BaseRepository
from alan.services.alan.types.enums import MediaArtifactType

_TypeArg = Optional[Union[MediaArtifactType, str]]


def _type_value(t: Union[MediaArtifactType, str]) -> str:
    return t.value if isinstance(t, MediaArtifactType) else t


class AlanMediaArtifactRepository(BaseRepository[AlanMediaArtifact]):
    model = AlanMediaArtifact

    def find_by_session(
        self, db: Session, session_id: str, type: _TypeArg = None
    ) -> list[AlanMediaArtifact]:
        stmt = select(AlanMediaArtifact).where(AlanMediaArtifact.session_id == session_id)
        if type:
            stmt = stmt.where(AlanMediaArtifact.type == _type_value(type))
        stmt = stmt.order_by(AlanMediaArtifact.created_at.asc())
        return list(db.scalars(stmt).all())

    def count_by_type(
        self, db: Session, session_id: str, type: Union[MediaArtifactType, str]
    ) -> int:
        stmt = select(func.count()).select_from(AlanMediaArtifact).where(
            AlanMediaArtifact.session_id == session_id,
            AlanMediaArtifact.type == _type_value(type),
        )
        return int(db.scalar(stmt) or 0)

    def find_by_sessions(
        self, db: Session, session_ids: list[str], type: _TypeArg = None
    ) -> list[AlanMediaArtifact]:
        """Batch form of `find_by_session` — ordered by session, then capture order."""
        if not session_ids:
            return []
        stmt = select(AlanMediaArtifact).where(AlanMediaArtifact.session_id.in_(session_ids))
        if type:
            stmt = stmt.where(AlanMediaArtifact.type == _type_value(type))
        stmt = stmt.order_by(AlanMediaArtifact.session_id.asc(), AlanMediaArtifact.created_at.asc())
        return list(db.scalars(stmt).all())
