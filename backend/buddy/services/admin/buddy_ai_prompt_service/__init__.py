"""Port of `server/services/admin/AlanAiPromptService/index.ts`.

Admin CRUD for the Buddy brain's system prompts (the "Buddy AI Prompts" admin
page). Operates on `system_prompt` rows of `alan_brain_prompts` — the rows
the runtime PromptStore loads — letting an admin set each prompt's model
(from `alan_ai_models`), an optional challenge, version, description and
active flag.

Edits update rows in place (not a version bump): the runtime looks prompts
up by (prompt_key, version), so an in-place edit + cache invalidation makes
the change live for sessions pinned to that version within seconds.

Request bodies are plain dicts with the TS DTO keys (camelCase). For updates,
"key absent" plays the role of TS `undefined` and an explicit `None` the role
of `null`.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from buddy.container import Container
from buddy.db import db_session
from buddy.errors import UnprocessableEntityError
from buddy.models.buddy.buddy_ai_model import BuddyAiModel
from buddy.models.buddy.buddy_brain_prompt import BuddyBrainPrompt, BrainPromptCategory
from buddy.models.platform import ChallengeTypeKey, Dv2Challenge, Dv2ChallengeType

logger = logging.getLogger("buddy.buddy_ai_prompt_service")

_SYSTEM_PROMPT = BrainPromptCategory.SYSTEM_PROMPT.value


def _iso(value: Optional[datetime]) -> Optional[str]:
    """JSON form of a TS `Date` (toISOString: ms precision + 'Z')."""
    if value is None:
        return None
    from buddy.api.common import iso

    # toISOString of the datetime(3) value (ms rounded half-up, as MySQL stores it)
    return iso(value)


class BuddyAiPromptService:
    # ------------------------------------------------------------------ list

    def get_prompts(self, body: dict[str, Any]) -> dict[str, Any]:
        limit = body.get("limit")
        offset = body.get("offset")
        filter_challenge_id = body.get("filterChallengeId")
        filter_prompt_key = body.get("filterPromptKey")
        filter_active_only = body.get("filterActiveOnly")
        sort_by = body.get("sortBy")
        sort_order = body.get("sortOrder")

        conditions = [BuddyBrainPrompt.category == _SYSTEM_PROMPT]
        if filter_challenge_id:
            conditions.append(BuddyBrainPrompt.challenge_id == filter_challenge_id)
        if filter_prompt_key:
            conditions.append(BuddyBrainPrompt.prompt_key == filter_prompt_key)
        if filter_active_only:
            conditions.append(BuddyBrainPrompt.is_active == 1)

        with db_session() as s:
            total = s.scalar(
                select(func.count()).select_from(BuddyBrainPrompt).where(*conditions)
            ) or 0
            stmt = (
                select(BuddyBrainPrompt)
                .options(
                    selectinload(BuddyBrainPrompt.challenge),
                    selectinload(BuddyBrainPrompt.model),
                )
                .where(*conditions)
                .order_by(*self._apply_sort(sort_by, sort_order))
            )
            # TypeORM `skip(offset).take(limit)`: a falsy (0) skip/take adds no
            # OFFSET/LIMIT at all — `take(0)` returns every row, not none.
            if offset:
                stmt = stmt.offset(offset)
            if limit:
                stmt = stmt.limit(limit)
            prompts = list(s.scalars(stmt).all())
            dtos = [self._to_dto(p) for p in prompts]

        return {"prompts": dtos, "total": total, "limit": limit, "offset": offset}

    def _apply_sort(self, sort_by: Optional[str], sort_order: Optional[str]) -> list[Any]:
        """Whitelist-based sort. Anything not in the allowed set falls back to the
        default (promptKey asc, version desc) to keep the list stable."""
        # String columns are compared case-insensitively, as under MySQL's
        # default `_ci` collation (SQLite's default collation is binary).
        prompt_key = func.lower(BuddyBrainPrompt.prompt_key)
        version = func.lower(BuddyBrainPrompt.version)
        column_map = {
            "createdAt": BuddyBrainPrompt.created_at,
            "createdBy": func.lower(BuddyBrainPrompt.created_by),
            "updatedAt": BuddyBrainPrompt.updated_at,
            "promptKey": prompt_key,
            "version": version,
        }
        column = column_map.get(sort_by) if sort_by else None
        if column is None:
            return [prompt_key.asc(), version.desc()]
        order = [column.asc() if (sort_order or "").lower() == "asc" else column.desc()]
        # Secondary sort keeps ordering deterministic when the primary column ties.
        if sort_by != "promptKey":
            order.append(prompt_key.asc())
        if sort_by != "version":
            order.append(version.desc())
        return order

    def get_models(self) -> dict[str, Any]:
        # BuddyAiModelRepository.findActive: isActive=1, order provider ASC, modelName ASC.
        with db_session() as s:
            models = s.scalars(
                select(BuddyAiModel)
                .where(BuddyAiModel.is_active == 1)
                .order_by(func.lower(BuddyAiModel.provider).asc(), func.lower(BuddyAiModel.model_name).asc())
            ).all()
            return {
                "models": [
                    {
                        "id": m.id,
                        "modelName": m.model_name,
                        "displayName": m.display_name,
                        "provider": m.provider,
                    }
                    for m in models
                ]
            }

    def get_buddy_challenges(self) -> list[dict[str, Any]]:
        """Buddy-scoped challenges dropdown source. Resolves the ALAN_INTERVIEW type_id
        from `dv2_challenge_type` and returns all active challenges of that type.
        Kept separate from the shared `/get_challenges_for_prompts` endpoint (which
        the AI-vetting prompts admin needs to remain type-agnostic).

        Returns the raw list so the route can wrap it as `{ challenges }`.
        """
        with db_session() as s:
            challenge_type_id = s.scalar(
                select(Dv2ChallengeType.challenge_type_id)
                .where(Dv2ChallengeType.type_key == ChallengeTypeKey.BUDDY_INTERVIEW.value)
                .limit(1)
            )
            if not challenge_type_id:
                # Fail soft — empty list is friendlier for a dropdown than a 5xx.
                logger.warning(
                    "[BuddyAiPromptService] ALAN_INTERVIEW challenge type not found; returning empty list"
                )
                return []
            rows = s.execute(
                select(Dv2Challenge.challenge_id, Dv2Challenge.challenge_name)
                .where(
                    Dv2Challenge.active == 1,
                    Dv2Challenge.challenge_type_id == challenge_type_id,
                )
                .order_by(func.lower(Dv2Challenge.challenge_name).asc())
            ).all()
            return [{"challengeId": r[0], "challengeName": r[1]} for r in rows]

    # ---------------------------------------------------------------- create

    def create_prompt(self, body: dict[str, Any], created_by: Optional[int]) -> dict[str, Any]:
        challenge_id = body.get("challengeId")
        model_id = body.get("modelId")
        with db_session() as s:
            self._assert_challenge_exists(s, challenge_id)
            self._assert_model_exists(s, model_id)

            existing = self._find_existing_by_key_challenge_version(
                s, body["promptKey"], challenge_id, body["version"]
            )
            if existing is not None:
                raise UnprocessableEntityError(
                    f"A prompt already exists for key='{body['promptKey']}'"
                    f" challenge={challenge_id if challenge_id is not None else 'global'}"
                    f" version='{body['version']}'."
                )

            row = BuddyBrainPrompt(
                prompt_key=body["promptKey"],
                category=_SYSTEM_PROMPT,
                subcategory=None,
                version=body["version"],
                content=body["content"],
                model_id=model_id,
                challenge_id=challenge_id,
                description=body.get("description") or None,
                is_active=0 if body.get("isActive") is False else 1,
                created_by=str(created_by) if created_by is not None else None,
            )
            s.add(row)
            s.flush()
            if row.is_active == 1:
                self._deactivate_other_active(s, row.prompt_key, row.challenge_id, row.id)
            saved_id = row.id
        self._invalidate_prompt_cache()

        return {"prompt": self._fetch_dto_by_id(saved_id)}

    # ---------------------------------------------------------------- update

    def update_prompt(self, body: dict[str, Any], _updated_by: Optional[int]) -> dict[str, Any]:
        with db_session() as s:
            row = s.get(BuddyBrainPrompt, body.get("id"))
            if row is None:
                raise UnprocessableEntityError("Prompt not found")

            # Resolve the target (challengeId, version) *before* mutating the row so
            # the uniqueness check reflects the post-save state.
            next_challenge_id = body["challengeId"] if "challengeId" in body else row.challenge_id
            next_version = (
                body["version"].strip() if body.get("version") is not None else row.version
            )

            if next_challenge_id != row.challenge_id or next_version != row.version:
                collision = self._find_existing_by_key_challenge_version(
                    s, row.prompt_key, next_challenge_id, next_version, row.id
                )
                if collision is not None:
                    raise UnprocessableEntityError(
                        f"Another prompt already exists for key='{row.prompt_key}'"
                        f" challenge={next_challenge_id if next_challenge_id is not None else 'global'}"
                        f" version='{next_version}'."
                    )

            if "challengeId" in body:
                self._assert_challenge_exists(s, body["challengeId"])
                row.challenge_id = body["challengeId"]
            if "modelId" in body:
                self._assert_model_exists(s, body["modelId"])
                row.model_id = body["modelId"]
            if body.get("content") is not None:
                row.content = body["content"]
            if "description" in body:
                row.description = body["description"] or None
            if "isActive" in body:
                row.is_active = 1 if body["isActive"] else 0
            if body.get("version") is not None:
                trimmed = body["version"].strip()
                if not trimmed:
                    raise UnprocessableEntityError("Version cannot be empty.")
                row.version = trimmed

            s.flush()
            if row.is_active == 1:
                self._deactivate_other_active(s, row.prompt_key, row.challenge_id, row.id)
            row_id = row.id
        self._invalidate_prompt_cache()

        return {"prompt": self._fetch_dto_by_id(row_id)}

    # ------------------------------------------------------------------ copy

    def copy_prompts(self, body: dict[str, Any], created_by: Optional[int]) -> dict[str, Any]:
        """Bulk-copy all system_prompt rows from a source challenge (or global) into
        a target challenge. Skips rows that would collide on
        (prompt_key, target_challenge_id, version) unless `overwrite` is true.

        Returns per-run counts + the keys that were skipped so the admin UI can
        surface which prompts still need attention.
        """
        source_challenge_id = body.get("sourceChallengeId")
        target_challenge_id = body.get("targetChallengeId")
        if source_challenge_id == target_challenge_id:
            raise UnprocessableEntityError("Source and target challenge must be different.")

        copied_count = 0
        skipped_count = 0
        overwritten_count = 0
        skipped_keys: list[str] = []
        created_by_str = str(created_by) if created_by is not None else None

        with db_session() as s:
            self._assert_challenge_exists(s, target_challenge_id)
            if source_challenge_id is not None:
                self._assert_challenge_exists(s, source_challenge_id)

            stmt = select(BuddyBrainPrompt).where(BuddyBrainPrompt.category == _SYSTEM_PROMPT)
            if source_challenge_id is None:
                stmt = stmt.where(BuddyBrainPrompt.challenge_id.is_(None))
            else:
                stmt = stmt.where(BuddyBrainPrompt.challenge_id == source_challenge_id)
            if body.get("activeOnly") is not False:
                stmt = stmt.where(BuddyBrainPrompt.is_active == 1)
            source_rows = list(s.scalars(stmt).all())

            for src in source_rows:
                collision = self._find_existing_by_key_challenge_version(
                    s, src.prompt_key, target_challenge_id, src.version
                )
                if collision is not None:
                    if body.get("overwrite"):
                        collision.content = src.content
                        collision.model_id = src.model_id
                        collision.description = src.description
                        collision.subcategory = src.subcategory
                        # Preserve the target's `isActive` state on overwrite so we don't
                        # silently reactivate an intentionally-disabled prompt.
                        s.flush()
                        overwritten_count += 1
                    else:
                        skipped_count += 1
                        skipped_keys.append(f"{src.prompt_key}@{src.version}")
                    continue
                clone = BuddyBrainPrompt(
                    prompt_key=src.prompt_key,
                    category=_SYSTEM_PROMPT,
                    subcategory=src.subcategory,
                    version=src.version,
                    content=src.content,
                    model_id=src.model_id,
                    challenge_id=target_challenge_id,
                    description=src.description,
                    is_active=src.is_active,
                    created_by=created_by_str,
                )
                s.add(clone)
                s.flush()
                if clone.is_active == 1:
                    self._deactivate_other_active(s, clone.prompt_key, clone.challenge_id, clone.id)
                copied_count += 1

        if copied_count > 0 or overwritten_count > 0:
            self._invalidate_prompt_cache()

        return {
            "copiedCount": copied_count,
            "skippedCount": skipped_count,
            "overwrittenCount": overwritten_count,
            "skippedKeys": skipped_keys,
        }

    def _deactivate_other_active(
        self, s: Session, prompt_key: str, challenge_id: Optional[int], except_id: str
    ) -> None:
        """Enforce one active row per (prompt_key, challenge_id) for system prompts:
        when a row is created/activated, deactivate any OTHER active rows for the
        same key + challenge so the runtime always resolves a single prompt
        (the version label is irrelevant to selection)."""
        stmt = (
            update(BuddyBrainPrompt)
            .where(
                BuddyBrainPrompt.prompt_key == prompt_key,
                BuddyBrainPrompt.category == _SYSTEM_PROMPT,
                BuddyBrainPrompt.is_active == 1,
                BuddyBrainPrompt.id != except_id,
            )
            .values(is_active=0)
            .execution_options(synchronize_session="fetch")
        )
        if challenge_id is None:
            stmt = stmt.where(BuddyBrainPrompt.challenge_id.is_(None))
        else:
            stmt = stmt.where(BuddyBrainPrompt.challenge_id == challenge_id)
        s.execute(stmt)

    # ---------------------------------------------------------------- helpers

    def _find_existing_by_key_challenge_version(
        self,
        s: Session,
        prompt_key: str,
        challenge_id: Optional[int],
        version: str,
        except_id: Optional[str] = None,
    ) -> Optional[BuddyBrainPrompt]:
        """Uniqueness lookup on (prompt_key, challenge_id, version) for system prompts.
        MySQL treats NULLs as distinct in unique indexes, so we can't rely on the
        DB alone for global prompts (challenge_id NULL) — this handles both."""
        stmt = select(BuddyBrainPrompt).where(
            BuddyBrainPrompt.prompt_key == prompt_key,
            BuddyBrainPrompt.category == _SYSTEM_PROMPT,
            BuddyBrainPrompt.version == version,
        )
        if challenge_id is None:
            stmt = stmt.where(BuddyBrainPrompt.challenge_id.is_(None))
        else:
            stmt = stmt.where(BuddyBrainPrompt.challenge_id == challenge_id)
        if except_id:
            stmt = stmt.where(BuddyBrainPrompt.id != except_id)
        return s.scalars(stmt.limit(1)).first()

    def _assert_challenge_exists(self, s: Session, challenge_id: Optional[int]) -> None:
        if challenge_id is None:
            return
        if s.get(Dv2Challenge, challenge_id) is None:
            raise UnprocessableEntityError(f"Challenge {challenge_id} not found.")

    def _assert_model_exists(self, s: Session, model_id: Optional[int]) -> None:
        if model_id is None:
            return
        if s.get(BuddyAiModel, model_id) is None:
            raise UnprocessableEntityError(
                f"Model id {model_id} is not in the allowed model list."
            )

    def _invalidate_prompt_cache(self) -> None:
        """Drop the runtime prompt cache so admin edits go live without a restart."""
        try:
            from buddy.services.buddy.brain.prompt_store import PromptStore

            Container.get(PromptStore).invalidate()
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddyAiPromptService] failed to invalidate PromptStore cache: %s", err
            )

    def _fetch_dto_by_id(self, prompt_id: str) -> dict[str, Any]:
        with db_session() as s:
            row = s.scalars(
                select(BuddyBrainPrompt)
                .options(
                    selectinload(BuddyBrainPrompt.challenge),
                    selectinload(BuddyBrainPrompt.model),
                )
                .where(BuddyBrainPrompt.id == prompt_id)
            ).first()
            if row is None:
                raise UnprocessableEntityError("Failed to load saved prompt")
            return self._to_dto(row)

    def _to_dto(self, p: BuddyBrainPrompt) -> dict[str, Any]:
        return {
            "id": p.id,
            "promptKey": p.prompt_key,
            "version": p.version,
            "modelId": p.model_id,
            "modelName": p.model.model_name if p.model is not None else None,
            "challengeId": p.challenge_id,
            "challengeName": p.challenge.challenge_name if p.challenge is not None else None,
            "content": p.content,
            "description": p.description,
            "isActive": p.is_active,
            "createdBy": p.created_by,
            "createdAt": _iso(p.created_at),
            "updatedAt": _iso(p.updated_at),
        }
