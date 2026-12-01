from __future__ import annotations

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from alan.models.alan.alan_track_score import AlanTrackScore
from alan.repositories.alan._base import BaseRepository
from alan.services.alan.types.enums import TrackDimension

# In MySQL `dimension` is an ENUM, so `ORDER BY dimension ASC` sorts by enum
# DECLARATION order, not alphabetically. Reproduce that portably.
_DIMENSION_ORDER = case(
    {d.value: i for i, d in enumerate(TrackDimension)},
    value=AlanTrackScore.dimension,
    else_=len(TrackDimension),
)


class AlanTrackScoreRepository(BaseRepository[AlanTrackScore]):
    model = AlanTrackScore

    def find_by_session(self, db: Session, session_id: str) -> list[AlanTrackScore]:
        stmt = (
            select(AlanTrackScore)
            .where(AlanTrackScore.session_id == session_id)
            .order_by(_DIMENSION_ORDER.asc())
        )
        return list(db.scalars(stmt).all())
