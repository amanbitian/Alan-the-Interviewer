from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import uuid_pk
from buddy.timeutil import utc_now


class BuddyInvite(Base):
    """A candidate's invite link to one assignment (local addition; see
    `buddy.invites`). Only a hash of the link's secret is stored."""

    __tablename__ = "alan_invites"
    __table_args__ = (Index("idx_invites_track_challenge", "track_challenge_id"),
                      Index("idx_invites_token_hash", "token_hash", unique=True))

    id: Mapped[str] = uuid_pk()
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    track_challenge_id: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    first_opened_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_opened_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    open_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
