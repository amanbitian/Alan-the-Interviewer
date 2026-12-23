from __future__ import annotations

from buddy.models.buddy.buddy_turn_state_snapshot import BuddyTurnStateSnapshot
from buddy.repositories.buddy._base import BaseRepository


class BuddyTurnStateSnapshotRepository(BaseRepository[BuddyTurnStateSnapshot]):
    """No custom methods in the TS repository; base CRUD only."""

    model = BuddyTurnStateSnapshot
