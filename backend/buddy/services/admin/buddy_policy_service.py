"""Business logic lifted out of `server/router/api/admin/alan/policies/index.ts`
(the TS route did the repository work inline). The FastAPI route stays thin:
auth + adminAuth + body validation, then calls these methods.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select, update

from buddy.db import db_session
from buddy.errors import UnauthorizedError
from buddy.models.buddy.buddy_policy_config import BuddyPolicyConfig


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    from buddy.api.common import iso

    # toISOString of the datetime(3) value (ms rounded half-up, as MySQL stores it)
    return iso(value)


def _to_item(p: BuddyPolicyConfig) -> dict[str, Any]:
    return {
        "id": p.id,
        "rulesetId": p.ruleset_id,
        "version": p.version,
        "rules": p.rules,
        "description": p.description,
        "createdBy": p.created_by,
        "isActive": p.is_active == 1,
        "createdAt": _iso(p.created_at),
    }


class BuddyPolicyService:
    def list_policies(self) -> dict[str, Any]:
        """GET /api/admin/buddy/policies → `{ policies }`, newest first."""
        with db_session() as s:
            rows = s.scalars(
                # Local fix: rows created in the same instant came back in any
                # order (a flaky test); the higher version is the newer one.
                select(BuddyPolicyConfig).order_by(BuddyPolicyConfig.created_at.desc(), BuddyPolicyConfig.version.desc())
            ).all()
            return {"policies": [_to_item(p) for p in rows]}

    def create_policy(self, body: dict[str, Any], admin_id: Optional[int]) -> dict[str, Any]:
        """POST /api/admin/buddy/policies → `{ policy }`.

        body: `{ rulesetId, version?, rules, description?, isActive? }`.
        """
        if not admin_id:
            raise UnauthorizedError("Missing admin identity on token")
        with db_session() as s:
            # Auto-bump version when not supplied: max(existing) + 1.
            version = body.get("version")
            if version is None:
                # BuddyPolicyConfigRepository.findByRuleset (order version DESC).
                existing = s.scalars(
                    select(BuddyPolicyConfig.version)
                    .where(BuddyPolicyConfig.ruleset_id == body["rulesetId"])
                    .order_by(BuddyPolicyConfig.version.desc())
                ).all()
                version = 1 if len(existing) == 0 else max(existing) + 1
            is_active = bool(body.get("isActive"))
            if is_active:
                # Pilot rule: only one active policy at a time. Deactivate any
                # existing rows when a new active version is published.
                s.execute(
                    update(BuddyPolicyConfig)
                    .where(BuddyPolicyConfig.is_active == 1)
                    .values(is_active=0)
                    .execution_options(synchronize_session="fetch")
                )
            entity = BuddyPolicyConfig(
                id=str(uuid.uuid4()),
                ruleset_id=body["rulesetId"],
                version=version,
                rules=body["rules"],
                description=body.get("description"),
                created_by=admin_id,
                is_active=1 if is_active else 0,
            )
            s.add(entity)
            s.flush()
            return {"policy": _to_item(entity)}
