from __future__ import annotations

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_track_score import BuddyTrackScore
from buddy.repositories.buddy._base import BaseRepository
from buddy.services.buddy.types.enums import TrackDimension

# In MySQL `dimension` is an ENUM, so `ORDER BY dimension ASC` sorts by enum
# DECLARATION order, not alphabetically. Reproduce that portably.
_DIMENSION_ORDER = case(
    {d.value: i for i, d in enumerate(TrackDimension)},
    value=BuddyTrackScore.dimension,
    else_=len(TrackDimension),
)


class BuddyTrackScoreRepository(BaseRepository[BuddyTrackScore]):
    model = BuddyTrackScore

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyTrackScore]:
        stmt = (
            select(BuddyTrackScore)
            .where(BuddyTrackScore.session_id == session_id)
            .order_by(_DIMENSION_ORDER.asc())
        )
        return list(db.scalars(stmt).all())
