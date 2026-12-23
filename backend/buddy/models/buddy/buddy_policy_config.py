from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import JSON, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buddy.db import Base
from buddy.models._common import created_at_col, uuid_pk

if TYPE_CHECKING:
    from buddy.models.platform import AdminUserV4


class BuddyPolicyConfig(Base):
    """Versioned policy / routing ruleset consumed by `RoutingEngineService`.
    `created_by` references `admin_user_v4.id`."""

    __tablename__ = "alan_policy_configs"
    __table_args__ = (UniqueConstraint("ruleset_id", "version", name="uq_policy_ruleset_version"),)

    id: Mapped[str] = uuid_pk()
    ruleset_id: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    rules: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Logical FK to admin_user_v4.id.
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)
    creator: Mapped["AdminUserV4"] = relationship(
        primaryjoin="foreign(BuddyPolicyConfig.created_by) == AdminUserV4.id", lazy="select"
    )
    is_active: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = created_at_col()
