from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CHAR, JSON, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.buddy.buddy_interview_session import BuddyInterviewSession
    from buddy.models.buddy.buddy_interview_turn import BuddyInterviewTurn


class BuddyTurnStateSnapshot(Base):
    """The brain state (`alan_interview_states`) as it was immediately BEFORE the
    advance that consumed a candidate turn — one row per candidate turn, written
    right after that advance commits.

    Exists for answer continuation: when a candidate pauses, the brain advances
    on the half-answer, and the candidate then carries on, the browser
    re-submits the whole answer against the same question. To re-run the brain
    on the full answer the state (stage pointer, follow-up counters, ack history,
    meta/pause streaks) must be put back first — the state row is overwritten in
    place on every advance, so this snapshot is the only thing to restore from.

    `state_json` holds only the mutable business columns (STATE_SNAPSHOT_FIELDS
    in services/buddy/AnswerContinuation), never the row's identity/timestamps.
    If the snapshot write fails, continuation degrades to "treat the resumed
    speech as a new answer" — the hot path is never affected.
    """

    __tablename__ = "alan_turn_state_snapshots"
    __table_args__ = (
        UniqueConstraint("candidate_turn_id", name="uq_turn_state_snapshot_turn"),
        Index("idx_turn_state_snapshot_session", "session_id", "created_at"),
    )

    id: Mapped[str] = uuid_pk()
    session_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_sessions.id", ondelete="CASCADE"), nullable=False
    )
    session: Mapped["BuddyInterviewSession"] = relationship(lazy="select")
    # The candidate turn whose advance this snapshot precedes.
    candidate_turn_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("alan_interview_turns.id", ondelete="CASCADE"), nullable=False
    )
    candidate_turn: Mapped["BuddyInterviewTurn"] = relationship(lazy="select")
    state_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
