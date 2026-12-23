"""Local-only login credentials (roadmap B6). No TS entity: the hosted
platform authenticates users elsewhere. Used by `POST /api/local/login` when
auth is enabled (`BUDDY_AUTH_DISABLED=false`); rows are created by
`backend/scripts/create_admin.py`.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from buddy.db import Base
from buddy.models._common import created_at_col, updated_at_col


class BuddyLocalCredential(Base):
    __tablename__ = "alan_local_credentials"

    # `user_list_v4.id`.
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # `pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>` (buddy.security).
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_admin: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
