from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import created_at_col, updated_at_col, uuid_pk


class BuddyConfig(Base):
    """Simple key/value config for runtime toggles (e.g. `force_manual_review`)."""

    __tablename__ = "alan_config"
    __table_args__ = (UniqueConstraint("key", name="uq_alan_config_key"),)

    id: Mapped[str] = uuid_pk()
    key: Mapped[str] = mapped_column(String(150), nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
