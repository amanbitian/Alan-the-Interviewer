from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_reviewer_disposition import BuddyReviewerDisposition
from buddy.repositories.buddy._base import BaseRepository


class BuddyReviewerDispositionRepository(BaseRepository[BuddyReviewerDisposition]):
    model = BuddyReviewerDisposition

    def find_by_session(self, db: Session, session_id: str) -> list[BuddyReviewerDisposition]:
        stmt = (
            select(BuddyReviewerDisposition)
            .where(BuddyReviewerDisposition.session_id == session_id)
            .order_by(BuddyReviewerDisposition.created_at.desc())
        )
        return list(db.scalars(stmt).all())

    def count_by_session_ids(self, db: Session, session_ids: list[str]) -> dict[str, int]:
        """`session_id → count` for every id in the input, in one aggregate query.
        Used by the reviewer session list to show how many dispositions exist."""
        if not session_ids:
            return {}
        stmt = (
            select(BuddyReviewerDisposition.session_id, func.count().label("count"))
            .where(BuddyReviewerDisposition.session_id.in_(session_ids))
            .group_by(BuddyReviewerDisposition.session_id)
        )
        return {sid: int(count) for sid, count in db.execute(stmt).all()}
