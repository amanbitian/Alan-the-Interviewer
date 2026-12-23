"""Business logic lifted out of `server/router/api/admin/alan/prompts/index.ts`
(the TS route did the `alan_prompt_library` repository work inline). The FastAPI
route stays thin: auth + adminAuth + body validation, then calls these methods.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, select

from buddy.db import db_session
from buddy.models.buddy.buddy_prompt_library import BuddyPromptLibrary


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    from buddy.api.common import iso

    # toISOString of the datetime(3) value (ms rounded half-up, as MySQL stores it)
    return iso(value)


def _to_item(p: BuddyPromptLibrary) -> dict[str, Any]:
    return {
        "id": p.id,
        "promptId": p.prompt_id,
        "version": p.version,
        "claimCategory": p.claim_category,
        "claimSubtype": p.claim_subtype,
        "interviewStage": p.interview_stage,
        "goal": p.goal,
        "promptText": p.prompt_text,
        "expectedSignalTypes": p.expected_signal_types,
        "followupLogic": p.followup_logic,
        "notes": p.notes,
        "isActive": p.is_active == 1,
        "createdAt": _iso(p.created_at),
    }


class BuddyPromptLibraryService:
    def list_prompts(self) -> dict[str, Any]:
        """GET /api/admin/buddy/prompts → `{ prompts }`.
        BuddyPromptLibraryRepository.findAll: order interviewStage ASC, promptId ASC.
        (MySQL's default `_ci` collation orders case-insensitively; SQLite's
        default is binary, so the keys are lower-cased to match.)"""
        with db_session() as s:
            rows = s.scalars(
                select(BuddyPromptLibrary).order_by(
                    func.lower(BuddyPromptLibrary.interview_stage).asc(),
                    func.lower(BuddyPromptLibrary.prompt_id).asc(),
                )
            ).all()
            return {"prompts": [_to_item(p) for p in rows]}

    def create_prompt(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/admin/buddy/prompts → `{ prompt }`.

        body: `{ promptId, version?, claimCategory?, claimSubtype?, interviewStage,
        goal, promptText, expectedSignalTypes, followupLogic?, notes?, isActive? }`.
        """
        with db_session() as s:
            version = body.get("version")
            if version is None:
                existing = s.scalars(
                    select(BuddyPromptLibrary.version).where(
                        BuddyPromptLibrary.prompt_id == body["promptId"]
                    )
                ).all()
                version = 1 if len(existing) == 0 else max(existing) + 1
            is_active = body.get("isActive")
            entity = BuddyPromptLibrary(
                id=str(uuid.uuid4()),
                prompt_id=body["promptId"],
                version=version,
                claim_category=body.get("claimCategory"),
                claim_subtype=body.get("claimSubtype"),
                interview_stage=body["interviewStage"],
                goal=body["goal"],
                prompt_text=body["promptText"],
                expected_signal_types=body["expectedSignalTypes"],
                followup_logic=body.get("followupLogic"),
                notes=body.get("notes"),
                # TS: `req.body.isActive ?? true ? 1 : 0`
                is_active=1 if (True if is_active is None else is_active) else 0,
            )
            s.add(entity)
            s.flush()
            return {"prompt": _to_item(entity)}
