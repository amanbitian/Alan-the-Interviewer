from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from alan.models.alan.alan_reviewer_disposition import AlanReviewerDisposition
from alan.repositories.alan._base import BaseRepository


class AlanReviewerDispositionRepository(BaseRepository[AlanReviewerDisposition]):
    model = AlanReviewerDisposition

    def find_by_session(self, db: Session, session_id: str) -> list[AlanReviewerDisposition]:
        stmt = (
            select(AlanReviewerDisposition)
            .where(AlanReviewerDisposition.session_id == session_id)
            .order_by(AlanReviewerDisposition.created_at.desc())
        )
        return list(db.scalars(stmt).all())

    def count_by_session_ids(self, db: Session, session_ids: list[str]) -> dict[str, int]:
        """`session_id → count` for every id in the input, in one aggregate query.
        Used by the reviewer session list to show how many dispositions exist."""
        if not session_ids:
            return {}
        stmt = (
            select(AlanReviewerDisposition.session_id, func.count().label("count"))
            .where(AlanReviewerDisposition.session_id.in_(session_ids))
            .group_by(AlanReviewerDisposition.session_id)
        )
        return {sid: int(count) for sid, count in db.execute(stmt).all()}
