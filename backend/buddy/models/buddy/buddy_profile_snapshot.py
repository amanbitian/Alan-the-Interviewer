from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import JSON, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.platform import UserListV4


class BuddyProfileSnapshot(Base):
    """Immutable copy of the candidate profile at interview creation.
    One row per (user, checksum) tuple — dedupes identical profiles."""

    __tablename__ = "alan_profile_snapshots"
    __table_args__ = (
        UniqueConstraint("user_id", "checksum", name="uq_snapshot_user_checksum"),
        Index("idx_profile_snapshots_user", "user_id"),
    )

    id: Mapped[str] = uuid_pk()
    # Logical FK to `user_list_v4.id`. INT — not a UUID.
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    user: Mapped["UserListV4"] = relationship(
        primaryjoin="foreign(BuddyProfileSnapshot.user_id) == UserListV4.id", lazy="select"
    )
    # Source kinds e.g. ["resume","linkedin","application_form"].
    source_types: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    raw_profile: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # Canonical brain claims dict (M0 output). Single source of truth for the
    # claim graph; BuddyClaim rows are a denormalized view derived from this.
    # Shape: {candidate_name, applied_role, identity, education[], employment[],
    #         credentials[], timeline_flags[]}
    claims_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
