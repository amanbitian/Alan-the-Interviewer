from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from alan.models.alan.alan_policy_config import AlanPolicyConfig
from alan.repositories.alan._base import BaseRepository


class AlanPolicyConfigRepository(BaseRepository[AlanPolicyConfig]):
    model = AlanPolicyConfig

    def find_active(self, db: Session) -> Optional[AlanPolicyConfig]:
        stmt = (
            select(AlanPolicyConfig)
            .where(AlanPolicyConfig.is_active == 1)
            .order_by(AlanPolicyConfig.created_at.desc())
            .limit(1)
        )
        return db.scalars(stmt).first()

    def find_by_ruleset(self, db: Session, ruleset_id: str) -> list[AlanPolicyConfig]:
        stmt = (
            select(AlanPolicyConfig)
            .where(AlanPolicyConfig.ruleset_id == ruleset_id)
            .order_by(AlanPolicyConfig.version.desc())
        )
        return list(db.scalars(stmt).all())
