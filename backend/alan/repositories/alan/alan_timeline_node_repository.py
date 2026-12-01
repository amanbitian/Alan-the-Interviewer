from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_timeline_node import AlanTimelineNode
from alan.repositories.alan._base import BaseRepository


class AlanTimelineNodeRepository(BaseRepository[AlanTimelineNode]):
    model = AlanTimelineNode

    def find_by_session(self, db: Session, session_id: str) -> list[AlanTimelineNode]:
        stmt = select(AlanTimelineNode).where(AlanTimelineNode.session_id == session_id)
        return list(db.scalars(stmt).all())
