"""Port of server/services/alan_interview/SubmitProblemUseCase/index.ts."""
from __future__ import annotations

from alan.timeutil import utc_now

import logging
from datetime import datetime
from typing import Any

from alan.db import db_session
from alan.errors import ForbiddenError, UnprocessableEntityError
from alan.models.platform import Dv2ChallengeSubmit, VideoRecordingType
from alan.services.alan_interview import _platform
from alan.services.alan_interview.assert_alan_interview_track import assert_alan_interview_track
from alan.services.alan_interview.submit_problem_use_case.dto import (
    AlanInterviewSubmitProblemUseCaseReqDto,
    AlanInterviewSubmitProblemUseCaseResDto,
)

__all__ = [
    "AlanInterviewSubmitProblemUseCase",
    "AlanInterviewSubmitProblemUseCaseReqDto",
    "AlanInterviewSubmitProblemUseCaseResDto",
]

logger = logging.getLogger("alan.alan_interview.submit_problem_use_case")


class AlanInterviewSubmitProblemUseCase:
    def run(self, params: dict[str, Any], decoded_jwt: dict[str, Any]) -> dict[str, Any]:
        """`params` = AlanInterviewSubmitProblemUseCaseReqDto dict (camelCase keys);
        `decoded_jwt` = `{"userId": ..., "admin": ..., ...}` (DecodedJWT).
        Returns `{"problemSubmitId": <submitId>}`."""
        user_id = (decoded_jwt or {}).get("userId")
        logger.info(
            "[gcs] SUBMIT_ALAN_INTERVIEW_PROBLEM_USE_CASE %s",
            {"category": "TESTS", "metric": "TESTS", "data": {**params, "userId": user_id}},
        )

        track_challenge_id = params.get("trackChallengeId")
        track_challenge = assert_alan_interview_track(track_challenge_id, user_id)["trackChallenge"]

        with db_session() as s:
            track_row = _platform.get_track_challenge_by_id(s, track_challenge_id)
            track_submit_id = track_row.submit_id if track_row else None
            track_solution_submitted = track_row.solution_submitted if track_row else None

        if not track_challenge.get("challengeId") or track_challenge.get("bypass") or not track_submit_id:
            raise UnprocessableEntityError("Invalid quiz attempt")
        if track_challenge["userId"] != user_id:
            raise ForbiddenError("You are not permitted to access this quiz")
        if track_solution_submitted:
            raise UnprocessableEntityError("Test has already been submitted")

        if not params.get("finish"):
            raise UnprocessableEntityError(
                "Alan interview is completed in one step; submit with finish: true."
            )

        try:
            _platform.stop_track_challenge_session({"trackChallengeId": track_challenge_id, "setBackNull": False})
        except Exception as error:  # noqa: BLE001
            logger.warning("Stop track session after submit: %s", error)

        _platform.update_developer_status(decoded_jwt)

        with db_session() as s:
            _platform.update_solution_submitted_by_track_challenge(s, track_challenge_id)

        logger.info(
            "[AlanInterviewSubmit] %s",
            {
                "trackChallengeId": track_challenge_id,
                "submitId": track_submit_id,
                "answer": params.get("answer") if params.get("answer") is not None else "",
            },
        )

        with db_session() as s:
            submit = s.get(Dv2ChallengeSubmit, track_submit_id)
            if submit is not None:
                submit.submit_time = utc_now()

        try:
            _platform.stop_recording(VideoRecordingType.ALAN_INTERVIEW, track_challenge_id)
        except Exception as error:  # noqa: BLE001
            logger.error(error)

        # No dv2_problem_submit row; return challenge submit id for client correlation.
        return {"problemSubmitId": track_submit_id}
