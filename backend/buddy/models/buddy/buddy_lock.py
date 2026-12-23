from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base


class BuddyLock(Base):
    """A named lease lock shared by every process on the same database (local
    addition; see `buddy.locks`). One row per held lock; a row whose
    `expires_at` has passed may be taken over, so a crashed holder never blocks
    the lock for longer than its lease."""

    __tablename__ = "alan_locks"

    name: Mapped[str] = mapped_column(String(191), primary_key=True)
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
