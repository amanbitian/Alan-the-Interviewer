"""Mock (practice) interviews: `alan_configuration.mock_interview = true`.

A mock interview runs like any other, except the candidate is free to leave
fullscreen, switch tabs or windows, and copy and paste. Those actions are still
recorded (audit log, reviewer's Audit Log tab), but they do not raise the
integrity counters that feed the proctoring score, so practising with notes
open is not marked as cheating.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("buddy.mock_mode")

# Events the browser reports; in mock mode they are recorded but not counted.
MOCK_RECORD_ONLY = ("tab_switch", "fullscreen_exit", "window_blur", "copy", "paste", "cut")


def is_mock_challenge(track_challenge_id: Optional[int]) -> bool:
    if not track_challenge_id:
        return False
    from buddy.container import Container
    from buddy.services.buddy.brain.prompt_store import PromptStore

    try:
        config = Container.get(PromptStore).get_challenge_buddy_configuration(track_challenge_id) or {}
    except Exception:  # noqa: BLE001
        logger.warning("[mock] could not read configuration for challenge %s", track_challenge_id)
        return False
    return isinstance(config, dict) and config.get("mock_interview") is True
