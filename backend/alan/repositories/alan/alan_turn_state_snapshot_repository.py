from __future__ import annotations

from alan.models.alan.alan_turn_state_snapshot import AlanTurnStateSnapshot
from alan.repositories.alan._base import BaseRepository


class AlanTurnStateSnapshotRepository(BaseRepository[AlanTurnStateSnapshot]):
    """No custom methods in the TS repository; base CRUD only."""

    model = AlanTurnStateSnapshot
