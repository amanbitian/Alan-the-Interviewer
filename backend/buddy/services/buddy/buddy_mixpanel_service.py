"""Port of server/services/alan/AlanMixpanelService.ts.

Server-side analytics for the Buddy AI Interviewer. Locally there is no
Mixpanel: `track()` keeps its public API and logs the event at DEBUG instead
of sending it.

All events are prefixed `buddy_` and always carry `session_id` as the
distinct_id so a funnel query can reconstruct the full journey for any given
candidate.

`track()` is also the single Buddy lifecycle funnel, so it bumps the metrics
counter `ve_alan_session_event_count{event}` for every event — exactly as the
hosted build does even when no Mixpanel token is set.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from buddy.metrics import record_session_event

logger = logging.getLogger("buddy.buddy_mixpanel_service")


class BuddyMixpanelService:
    def track(self, event: str, session_id: str, props: Optional[Dict[str, Any]] = None) -> None:
        record_session_event(event)
        try:
            logger.debug(
                "[BuddyMixpanel] %s %s",
                event,
                {
                    "distinct_id": session_id,
                    "session_id": session_id,
                    # `new Date().toISOString()` — millisecond precision, `Z` suffix.
                    "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    **(props or {}),
                },
            )
        except Exception as err:  # noqa: BLE001
            logger.warning("[BuddyMixpanel] track failed", extra={"event": event, "err": str(err)})


# ─── Event name constants ──────────────────────────────────────────────────


class _Events(dict):
    """dict that also supports attribute access (`BUDDY_EVENTS.SESSION_CREATED`)."""

    def __getattr__(self, name: str) -> str:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


BUDDY_EVENTS = _Events(
    {
        # Candidate lifecycle
        "SESSION_CREATED": "alan_session_created",
        "CONSENT_RECORDED": "alan_consent_recorded",
        "DEVICE_CHECK_PASSED": "alan_device_check_passed",
        "DEVICE_CHECK_FAILED": "alan_device_check_failed",
        "RECORDING_PREPARED": "alan_recording_prepared",
        "INTERVIEW_STARTED": "alan_interview_started",
        # /start called again for a session already in_progress (the candidate
        # came back through the launcher). Nothing is re-created; the room
        # resumes at the latest question. { latest_turn_id, sequence_num }
        "INTERVIEW_RESUMED": "alan_interview_resumed",
        "TURN_COMPLETED": "alan_turn_completed",
        # M1/M4 failed on the configured model AND its cross-provider fallback;
        # the candidate got the generic 503. { phase, call_type, models_tried }
        "INTERVIEWER_UNAVAILABLE": "alan_interviewer_unavailable",
        "INTERVIEW_COMPLETED": "alan_interview_completed",
        "INTERVIEW_ABANDONED": "alan_interview_abandoned",
        # Browser reported a live-transcription (STT socket) outage. STT_OUTAGE
        # fires once per episode (the first retry is scheduled),
        # STT_OUTAGE_TERMINAL when the retries were exhausted and the candidate
        # was told to come back later. The alert rule counts STT_OUTAGE =
        # affected candidates. { stage, reason }
        "STT_OUTAGE": "alan_stt_outage",
        "STT_OUTAGE_TERMINAL": "alan_stt_outage_terminal",
        "LIVENESS_RECORDED": "alan_liveness_recorded",
        "FEEDBACK_SUBMITTED": "alan_feedback_submitted",
        # Post-session pipeline
        "PIPELINE_STARTED": "alan_pipeline_started",
        "SCORING_COMPLETED": "alan_scoring_completed",
        "REPORT_ASSEMBLED": "alan_report_assembled",
        "PIPELINE_COMPLETED": "alan_pipeline_completed",
        "PIPELINE_FAILED": "alan_pipeline_failed",
        # Reviewer
        "DISPOSITION_SUBMITTED": "alan_disposition_submitted",
    }
)
