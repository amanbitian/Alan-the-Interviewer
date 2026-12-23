"""Port of server/services/alan_interview/GetTestStatusUseCase/index.ts.

Returns the GetRlhfTestStatusResponse shape (server/services/rlhf/GetTestStatusUseCase/dto.ts):
`{challenge: {id, name, description, totalProblems, icon, useProblemDuration, useWaitingRoom,
proctoringType}, currentState: {step, durationInSec: {total, passed}, timePassedByProblem},
problemIds, recording, autoEvaluationCreditCount}`.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from buddy.db import db_session
from buddy.models.platform import ChallengeProctoringType, VideoRecordingType
from buddy.services.buddy import reconnect
from buddy.services.buddy_interview import _platform
from buddy.services.buddy_interview.assert_buddy_interview_track import assert_buddy_interview_track

logger = logging.getLogger("buddy.buddy_interview.get_test_status_use_case")


class BuddyInterviewGetTestStatusUseCase:
    def run(self, track_challenge_id: int, user_id: Optional[int] = None) -> dict[str, Any]:
        logger.info(
            "[gcs] GET_BUDDY_INTERVIEW_TEST_STATUS %s",
            {"category": "TESTS", "metric": "TESTS", "data": {"userId": user_id, "trackChallengeId": track_challenge_id}},
        )

        track_challenge = assert_buddy_interview_track(track_challenge_id, user_id)["trackChallenge"]

        with db_session() as s:
            challenge = _platform.get_challenge_by_id(s, track_challenge["challengeId"])

            if track_challenge.get("submitId"):
                challenge_submit = _platform.get_challenge_submit_by_id(s, track_challenge["submitId"])
            else:
                challenge_submit = _platform.get_challenge_submit_by_user_and_challenge_desc(
                    s, track_challenge["challengeId"], track_challenge["userId"]
                )
            # `challengeSubmit?.challengeDuration * 60`: no submit → NaN (which the
            # response DTO's `jf.number().required()` then rejects → 500); a null
            # duration column → `null * 60` = 0.
            if challenge_submit is None:
                challenge_duration_in_seconds = float("nan")
            elif challenge_submit.challenge_duration is None:
                challenge_duration_in_seconds = 0
            else:
                challenge_duration_in_seconds = challenge_submit.challenge_duration * 60

            time_passed = _platform.get_time_passed_by_track_challenge_for_non_pausable_test(
                s, track_challenge["trackChallengeId"]
            )

        initiate_video_recording_response = None
        try:
            if challenge.proctoring_type != ChallengeProctoringType.NONE.value:
                initiate_video_recording_response = _platform.initiate_video_recording(
                    VideoRecordingType.BUDDY_INTERVIEW, track_challenge_id, user_id
                )
        except Exception as e:  # noqa: BLE001
            logger.error(e)

        challenge_info: dict[str, Any] = {
            "id": challenge.challenge_id,
            "name": challenge.challenge_name,
            "description": challenge.challenge_description,
            "totalProblems": 1,
        }
        # `icon: challenge.icon ? getChallengeIconFullUrlByFilename(challenge.icon) : undefined`
        if challenge.icon:
            challenge_info["icon"] = _platform.get_challenge_icon_full_url_by_filename(challenge.icon)
        challenge_info.update(
            {
                "useProblemDuration": bool(challenge.use_problem_duration),
                "useWaitingRoom": bool(challenge.use_waiting_room),
                "proctoringType": challenge.proctoring_type,
            }
        )
        return {
            "challenge": challenge_info,
            "currentState": {
                "step": track_challenge["currentStep"],
                "durationInSec": {
                    "total": challenge_duration_in_seconds,
                    "passed": time_passed,
                },
                "timePassedByProblem": [],
            },
            "problemIds": [],
            "recording": initiate_video_recording_response,
            "autoEvaluationCreditCount": 0,
            **({"resumable": resumable} if (resumable := reconnect.resumable(track_challenge_id)) else {}),
        }
