from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from buddy.models.buddy.buddy_policy_config import BuddyPolicyConfig
from buddy.repositories.buddy._base import BaseRepository


class BuddyPolicyConfigRepository(BaseRepository[BuddyPolicyConfig]):
    model = BuddyPolicyConfig

    def find_active(self, db: Session) -> Optional[BuddyPolicyConfig]:
        stmt = (
            select(BuddyPolicyConfig)
            .where(BuddyPolicyConfig.is_active == 1)
            .order_by(BuddyPolicyConfig.created_at.desc())
            .limit(1)
        )
        return db.scalars(stmt).first()

    def find_by_ruleset(self, db: Session, ruleset_id: str) -> list[BuddyPolicyConfig]:
        stmt = (
            select(BuddyPolicyConfig)
            .where(BuddyPolicyConfig.ruleset_id == ruleset_id)
            .order_by(BuddyPolicyConfig.version.desc())
        )
        return list(db.scalars(stmt).all())
