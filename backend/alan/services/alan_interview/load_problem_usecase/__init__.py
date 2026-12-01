"""Port of server/services/alan_interview/LoadProblemUsecase/index.ts."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select

from alan.db import db_session
from alan.errors import UnprocessableEntityError
from alan.models.platform import Dv2TrackChallenge
from alan.services.alan.types.enums import SessionStatus
from alan.services.alan_interview import _platform
from alan.services.alan_interview.assert_alan_interview_track import assert_alan_interview_track
from alan.services.alan_interview.constants import (
    ALAN_INTERVIEW_DEFAULT_PROMPT,
    ALAN_INTERVIEW_VIRTUAL_PROBLEM_ID,
)
from alan.services.alan_interview.load_problem_usecase.dto import (
    AlanInterviewLoadProblemParams,
    AlanInterviewProblemPayload,
    LoadAlanInterviewProblemResponse,
)

__all__ = [
    "AlanInterviewLoadProblemUseCase",
    "TERMINAL_ALAN_STATUSES",
    "AlanInterviewLoadProblemParams",
    "AlanInterviewProblemPayload",
    "LoadAlanInterviewProblemResponse",
]

logger = logging.getLogger("alan.alan_interview.load_problem_usecase")

# Status set indicating the candidate's one Alan attempt is over and a
# re-entry should be treated as a fresh launch. Anything outside this set
# (CREATED, PREPARING, CONSENT_PENDING, DEVICE_CHECK, READY, IN_PROGRESS)
# is an in-flight attempt — load_problem must not stop the timer, reset
# the step, or kick off a new recording, otherwise reloading mid-interview
# resets the candidate to question 1 and orphans the original recording.
TERMINAL_ALAN_STATUSES = {
    SessionStatus.PROCESSING.value,
    SessionStatus.COMPLETED.value,
    SessionStatus.FAILED.value,
    SessionStatus.ABANDONED.value,
}


class AlanInterviewLoadProblemUseCase:
    def run(self, params: AlanInterviewLoadProblemParams) -> dict[str, Any]:
        """Returns a LoadAlanInterviewProblemResponse-shaped dict
        `{currentStep, encryptedProblemData, trackSessionId, timePassed}`."""
        from alan.models.alan.alan_interview_session import AlanInterviewSession

        track_challenge_id = params["trackChallengeId"]
        user_id = params["userId"]
        jwk = params["jwk"]

        logger.info(
            "[gcs] LOAD_ALAN_INTERVIEW_PROBLEM %s",
            {"category": "TESTS", "metric": "TESTS", "data": {"userId": user_id, "trackChallengeId": track_challenge_id}},
        )

        track_challenge = assert_alan_interview_track(track_challenge_id, user_id)["trackChallenge"]

        if track_challenge["solutionSubmitted"]:
            raise UnprocessableEntityError("Test has already been submitted")

        # Detect a reload mid-interview: the candidate already has a
        # non-terminal Alan session for this track challenge. Skip the
        # state-mutating bits (timer stop, step reset, fresh recording) so
        # the existing recording + brain state stay intact.
        with db_session() as s:
            latest_alan_session = (
                s.execute(
                    select(AlanInterviewSession)
                    .where(AlanInterviewSession.track_challenge_id == track_challenge_id)
                    .order_by(AlanInterviewSession.created_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
        is_resume = bool(latest_alan_session and latest_alan_session.status not in TERMINAL_ALAN_STATUSES)

        if not is_resume:
            _platform.stop_track_challenge_session({"trackChallengeId": track_challenge_id, "setBackNull": False})

            with db_session() as s:
                tc = s.get(Dv2TrackChallenge, track_challenge_id)
                if tc is not None:
                    tc.current_step = 1

        current_step = (
            (track_challenge["currentStep"] if track_challenge["currentStep"] is not None else 1) if is_resume else 1
        )

        response_data: AlanInterviewProblemPayload = {
            "problem": {
                "id": ALAN_INTERVIEW_VIRTUAL_PROBLEM_ID,
                "type": 0,
                "content": ALAN_INTERVIEW_DEFAULT_PROMPT,
                "duration": None,
            },
            "timePassedInfo": [],
        }

        iv = bytes(_parse_int(a) for a in jwk["iv"].split(","))
        encrypted_problem_data = _platform.crypto_encrypt(
            response_data, _platform.crypto_key_options(jwk["k"], iv)
        )

        with db_session() as s:
            time_passed = _platform.get_time_passed_by_track_challenge_for_non_pausable_test(s, track_challenge_id)

        challenge_session = None
        try:
            challenge_session = _platform.start_track_challenge_session(
                {"trackChallengeId": track_challenge_id, "problemId": None, "checkExisting": True}
            )
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "%s",
                {
                    "error": repr(error),
                    "trackChallengeId": track_challenge_id,
                    "message": "Failed to create track challenge session for Alan interview",
                },
            )

        # Cloud recording is intentionally NOT started here. For Alan interviews
        # the meeting is created early (test_status / device-check) so the
        # candidate can grant camera/mic/screen permissions and preview, but the
        # recording must begin only when the candidate clicks "Start Interview".
        # That single trigger lives in OrchestratorService.start_interview()
        # (POST /api/alan/sessions/:id/start) — so the saved recording starts at
        # the interview screen instead of capturing the consent / device-check UI.

        out: dict[str, Any] = {
            "currentStep": current_step,
            "encryptedProblemData": encrypted_problem_data,
        }
        # `trackSessionId: challengeSession?.trackSessionId` — undefined (absent) when
        # the session could not be started; the DTO's `jf.number().optional()` rejects null.
        if challenge_session is not None and challenge_session.get("trackSessionId") is not None:
            out["trackSessionId"] = challenge_session["trackSessionId"]
        out["timePassed"] = time_passed
        return out


def _parse_int(value: str) -> int:
    """JS parseInt on one iv element (Uint8Array wraps modulo 256; NaN → 0)."""
    s = value.strip()
    digits = ""
    for i, ch in enumerate(s):
        if ch.isdigit() or (i == 0 and ch in "+-"):
            digits += ch
        else:
            break
    try:
        return int(digits) % 256
    except ValueError:
        return 0
