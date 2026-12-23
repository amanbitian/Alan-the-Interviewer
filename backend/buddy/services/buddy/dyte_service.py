"""Port of `server/services/alan/DyteService.ts`.

Hosted build: wraps the Dyte REST client (meeting, participant token, cloud
recording with a watermark). Local build: there is no Dyte. A "meeting" is a
local uuid, the participant token is an opaque local token the browser only
uses as "recording enabled", and the browser records itself with
MediaRecorder and uploads to `media_dir/<sessionId>/recording/`
(`MediaService.upload_recording`). Recording state is tracked in-process so
the orchestrator's warm-up / ensure-active / stop logic runs unchanged.

Method names, arguments and return shapes are kept.
"""
from __future__ import annotations

from buddy.timeutil import utc_now

import logging
import threading
import time
import uuid
from datetime import datetime
from typing import Optional, TypedDict

logger = logging.getLogger("buddy.dyte_service")

# Status values mirror Dyte's active-recording status strings.
_RECORDING = "RECORDING"
_STOPPED = "STOPPED"


class BuddyDyteMeeting(TypedDict):
    meetingId: str
    roomName: str


class BuddyDyteParticipantToken(TypedDict):
    participantId: str
    authToken: str


class BuddyDyteRecording(TypedDict):
    recordingId: str
    startedAt: datetime


class DyteService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        # meetingId -> {"title", "recording": {id, status, startedAt} | None, "ended": bool}
        self._meetings: dict[str, dict] = {}

    def _meeting(self, meeting_id: str) -> dict:
        with self._lock:
            m = self._meetings.get(meeting_id)
            if m is None:
                # Meetings outlive the process in the DB (session.dyte_meeting_id);
                # re-register lazily after a restart.
                m = {"title": None, "recording": None, "ended": False}
                self._meetings[meeting_id] = m
            return m

    def create_meeting(self, session_id: str) -> BuddyDyteMeeting:
        """Provisions a meeting room. Returns ids that get persisted on
        `alan_interview_sessions` (`dyte_meeting_id`, `dyte_room_name`)."""
        meeting_id = str(uuid.uuid4())
        with self._lock:
            self._meetings[meeting_id] = {"title": f"buddy-{session_id}", "recording": None, "ended": False}
        return {"meetingId": meeting_id, "roomName": f"buddy-{session_id}"}

    def issue_participant_token(self, meeting_id: str, candidate: dict) -> BuddyDyteParticipantToken:
        """Adds a participant to the meeting and returns their auth token. The
        token is what the candidate's browser uses to join the room (locally:
        the signal that it should start its MediaRecorder).

        Hosted FIX (#3): tokens are issued with a 4-hour TTL so "Meeting has
        expired" never fires mid-interview. Local tokens do not expire."""
        self._meeting(meeting_id)
        user_id = candidate.get("userId")
        return {
            "participantId": f"buddy-candidate-{user_id}",
            "authToken": f"local-{meeting_id}-{uuid.uuid4().hex}",
        }

    def start_recording(self, meeting_id: str) -> BuddyDyteRecording:
        """Starts "cloud" recording for the meeting. Locally this only flips
        the in-process state; the browser's MediaRecorder captures media."""
        m = self._meeting(meeting_id)
        started_at = utc_now()
        with self._lock:
            m["recording"] = {"id": str(uuid.uuid4()), "status": _RECORDING, "startedAt": started_at}
            m["ended"] = False
        return {"recordingId": m["recording"]["id"], "startedAt": started_at}

    def is_recording_active(self, meeting_id: str) -> bool:
        """True when an actively capturing recording exists for the meeting."""
        try:
            with self._lock:
                active = self._meetings.get(meeting_id, {}).get("recording")
            status = (active or {}).get("status")
            return status in ("RECORDING", "RECORDING_STARTED")
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddyDyte] isRecordingActive check failed %s", {"error": str(err), "meetingId": meeting_id}
            )
            return False

    def wait_until_recording_active(self, meeting_id: str, timeout_ms: int = 10_000, interval_ms: int = 500) -> bool:
        """Polls until the recorder is actually capturing, or until timeout.
        Returns True when active; False on timeout (caller may still proceed
        best-effort — better a late start than blocking the interview forever)."""
        deadline = time.time() * 1000 + timeout_ms
        while time.time() * 1000 < deadline:
            if self.is_recording_active(meeting_id):
                return True
            time.sleep(interval_ms / 1000)
        return self.is_recording_active(meeting_id)

    def stop_recording(self, meeting_id: str) -> None:
        """Stops the active recording (resolved by meeting so callers don't have
        to retain the recording id across the session)."""
        try:
            with self._lock:
                active = self._meetings.get(meeting_id, {}).get("recording")
                if active and active.get("id"):
                    active["status"] = _STOPPED
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddyDyte] stopRecording swallowed error %s", {"error": str(err), "meetingId": meeting_id}
            )

    def end_meeting(self, meeting_id: str) -> None:
        """Best-effort end of the meeting. Called from the post-session pipeline
        so the candidate cannot rejoin once the interview is complete."""
        try:
            with self._lock:
                m = self._meetings.get(meeting_id)
                if m is not None:
                    m["ended"] = True
                    if m.get("recording"):
                        m["recording"]["status"] = _STOPPED
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[BuddyDyte] endMeeting swallowed error %s", {"error": str(err), "meetingId": meeting_id}
            )

    def get_recording_state(self, meeting_id: str) -> Optional[dict]:
        """Local helper (no TS equivalent): the in-process recording state."""
        with self._lock:
            m = self._meetings.get(meeting_id)
            return dict(m["recording"]) if m and m.get("recording") else None
