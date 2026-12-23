"""Port of brain/PromptStore.ts — DB-backed prompt loader over `alan_brain_prompts`.

Resolution for a system prompt: the newest ACTIVE row for (prompt_key,
challenge of the session). Local addition: when the challenge has no row we
fall back to the global row (challenge_id IS NULL). `scripts/seed.py` loads
the global rows from `backend/prompts/defaults/*.md`, and
`scripts/import_prompts.py` loads a dump of the hosted table, so an exported
production prompt set runs here unchanged.

Resolved prompts are cached for 5 minutes per (key, challenge) so admin edits
propagate without a restart; `invalidate()` clears everything (the prompt
admin calls it on save).
"""
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from buddy.db import db_session
from buddy.services.buddy.brain.prompts.version import PROMPT_VERSION, SCORER_PROMPT_VERSION

logger = logging.getLogger("buddy.prompt_store")

CACHE_TTL_S = 5 * 60


@dataclass
class PromptVersionPair:
    promptVersion: str
    scorerPromptVersion: str


@dataclass
class SystemPromptConfig:
    content: str
    # Literal model id from alan_ai_models.model_name; None -> BrainLlmClient default.
    modelName: str | None
    promptId: str
    version: str
    isUnmodifiedSeed: bool = False


class PromptStore:
    def __init__(self) -> None:
        self._system_cache: dict[str, tuple[SystemPromptConfig, float]] = {}
        self._stage_signal_cache: dict[str, tuple[dict[str, str], float]] = {}
        self._role_overlay_cache: dict[str, tuple[dict[str, str], float]] = {}
        self._challenge_id_cache: dict[int, int | None] = {}

    @staticmethod
    def defaults() -> PromptVersionPair:
        return PromptVersionPair(promptVersion=PROMPT_VERSION, scorerPromptVersion=SCORER_PROMPT_VERSION)

    def get_system_prompt_with_model(self, prompt_key: str, track_challenge_id: int | None) -> SystemPromptConfig:
        value = self.try_get_system_prompt_with_model(prompt_key, track_challenge_id)
        if value is None:
            challenge_id = self._resolve_challenge_id(track_challenge_id)
            raise RuntimeError(
                f"[PromptStore] no active system_prompt for key='{prompt_key}' challengeId={challenge_id}. "
                "Configure an active prompt in the Buddy AI Prompts admin or run scripts/seed.py."
            )
        return value

    def try_get_system_prompt_with_model(self, prompt_key: str, track_challenge_id: int | None) -> SystemPromptConfig | None:
        from buddy.models.buddy import BuddyAiModel, BuddyBrainPrompt

        challenge_id = self._resolve_challenge_id(track_challenge_id)
        cache_key = f"{prompt_key}::{challenge_id if challenge_id is not None else 'global'}"
        hit = self._system_cache.get(cache_key)
        if hit and time.time() - hit[1] < CACHE_TTL_S:
            return hit[0]

        with db_session() as s:
            row = None
            for scope in ([challenge_id, None] if challenge_id is not None else [None]):
                stmt = select(BuddyBrainPrompt).where(
                    BuddyBrainPrompt.prompt_key == prompt_key,
                    BuddyBrainPrompt.category == "system_prompt",
                    BuddyBrainPrompt.is_active == 1,
                )
                stmt = stmt.where(BuddyBrainPrompt.challenge_id.is_(None) if scope is None else BuddyBrainPrompt.challenge_id == scope)
                row = s.execute(stmt.order_by(BuddyBrainPrompt.created_at.desc()).limit(1)).scalar_one_or_none()
                if row is not None:
                    break
            if row is None:
                # Not negative-cached: the domain-track gate asks about misses.
                return None
            model_name = None
            if row.model_id is not None:
                model = s.get(BuddyAiModel, row.model_id)
                model_name = model.model_name if model else None
            source_is_seed = (
                row.challenge_id is None and row.created_by == "seed"
                and row.created_at is not None and row.updated_at is not None
                and abs((row.updated_at - row.created_at).total_seconds()) < 1
            )
            value = SystemPromptConfig(
                content=row.content, modelName=model_name, promptId=row.id, version=row.version,
                isUnmodifiedSeed=source_is_seed,
            )
            logger.info(
                "[PromptStore] resolved system prompt key=%s id=%s version=%s scope=%s model=%s chars=%s sha=%s",
                prompt_key, row.id, row.version, "global" if row.challenge_id is None else "challenge",
                model_name, len(row.content), hashlib.sha1(row.content.encode()).hexdigest()[:7],
            )
        self._system_cache[cache_key] = (value, time.time())
        return value

    def has_active_system_prompts(self, prompt_keys: list[str] | tuple[str, ...], track_challenge_id: int | None) -> bool:
        return all(self.try_get_system_prompt_with_model(k, track_challenge_id) is not None for k in prompt_keys)

    def get_challenge_buddy_configuration(self, track_challenge_id: int | None) -> dict[str, Any] | None:
        from buddy.models.platform import Dv2Challenge

        challenge_id = self._resolve_challenge_id(track_challenge_id)
        if challenge_id is None:
            return None
        with db_session() as s:
            challenge = s.execute(select(Dv2Challenge).where(Dv2Challenge.challenge_id == challenge_id)).scalar_one_or_none()
            config = (challenge.alan_configuration if challenge else None) or None
            from buddy.services.buddy import coding_round, difficulty_layers

            job_text_cache: list[str] = []

            def job_text() -> str:
                if not job_text_cache:
                    job_text_cache.append(difficulty_layers.job_text_for_challenge(s, challenge_id))
                return job_text_cache[0]

            layers = difficulty_layers.get_assignment_layers(track_challenge_id)
            # Local addition: this candidate's coding round on/off and interview
            # length (assignment_options.py); builds the coding round itself.
            if layers.get("codingRound") or layers.get("durationMinutes"):
                from buddy.services.buddy.assignment_options import apply_assignment_options

                config = apply_assignment_options(config or {}, layers, job_text(), challenge.challenge_duration)
            # Local addition: an optional short coding round on a spoken-only role
            # (coding_round.py) becomes a technical_interview config here.
            if isinstance(config, dict) and coding_round.settings(config):
                config = coding_round.apply_coding_round(config, job_text(), challenge.challenge_duration)
            # Local addition: per-candidate difficulty and coding topics
            # (difficulty_layers.py), written into the challenge's own settings
            # here, so every reader sees them.
            challenge_overall = (config or {}).get("difficulty") if isinstance(config, dict) else None
            if (any(layers.get(k) for k in difficulty_layers.LAYERS) or layers.get("codingTopics")
                    or (isinstance(challenge_overall, dict) and challenge_overall.get("overall"))):
                config = difficulty_layers.apply_layers(config, layers, job_text()) or None
            return config

    def _resolve_challenge_id(self, track_challenge_id: int | None) -> int | None:
        from buddy.models.platform import Dv2TrackChallenge

        if track_challenge_id is None:
            return None
        if track_challenge_id in self._challenge_id_cache:
            return self._challenge_id_cache[track_challenge_id]
        with db_session() as s:
            tc = s.execute(
                select(Dv2TrackChallenge).where(Dv2TrackChallenge.track_challenge_id == track_challenge_id)
            ).scalar_one_or_none()
            challenge_id = tc.challenge_id if tc else None
        self._challenge_id_cache[track_challenge_id] = challenge_id
        return challenge_id

    def _keyed_blocks(self, cache: dict, category: str, prompt_key: str, version: str) -> dict[str, str]:
        from buddy.models.buddy import BuddyBrainPrompt

        cache_key = f"{prompt_key}::{version}"
        hit = cache.get(cache_key)
        if hit and time.time() - hit[1] < CACHE_TTL_S:
            return hit[0]
        with db_session() as s:
            rows = s.execute(
                select(BuddyBrainPrompt).where(
                    BuddyBrainPrompt.prompt_key == prompt_key,
                    BuddyBrainPrompt.category == category,
                    BuddyBrainPrompt.version == version,
                    BuddyBrainPrompt.is_active == 1,
                )
            ).scalars().all()
            out = {r.subcategory: r.content for r in rows if r.subcategory}
        cache[cache_key] = (out, time.time())
        return out

    def get_stage_signals(self, prompt_key: str, version: str) -> dict[str, str]:
        return self._keyed_blocks(self._stage_signal_cache, "stage_signal", prompt_key, version)

    def get_role_overlays(self, prompt_key: str, version: str) -> dict[str, str]:
        return self._keyed_blocks(self._role_overlay_cache, "role_overlay", prompt_key, version)

    def get_one(self, prompt_key: str, subcategory: str | None, version: str, category: str) -> str | None:
        from buddy.models.buddy import BuddyBrainPrompt

        with db_session() as s:
            stmt = select(BuddyBrainPrompt).where(
                BuddyBrainPrompt.prompt_key == prompt_key, BuddyBrainPrompt.version == version
            )
            stmt = stmt.where(
                BuddyBrainPrompt.subcategory.is_(None) if subcategory is None else BuddyBrainPrompt.subcategory == subcategory
            )
            row = s.execute(stmt.limit(1)).scalar_one_or_none()
            if row is None or row.category != category:
                return None
            return row.content

    def invalidate(self) -> None:
        self._system_cache.clear()
        self._stage_signal_cache.clear()
        self._role_overlay_cache.clear()
        logger.info("[PromptStore] caches invalidated")
