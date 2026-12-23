"""Port of server/services/alan_interview/assertAlanInterviewTrack.ts."""
from __future__ import annotations

from typing import Optional, TypedDict, Union

from buddy.db import db_session
from buddy.errors import BadRequestError, ForbiddenError
from buddy.models.platform import ChallengeTypeKey
from buddy.services.buddy_interview import _platform


class BuddyInterviewTrackChallenge(TypedDict):
    trackChallengeId: int
    challengeId: int
    userId: int
    submitId: Optional[int]
    currentStep: int
    randomizedProblems: Optional[str]
    bypass: Union[int, bool]
    solutionSubmitted: Union[int, bool]


class BuddyInterviewTrackContext(TypedDict):
    trackChallenge: BuddyInterviewTrackChallenge


def assert_buddy_interview_track(track_challenge_id: int, user_id: int) -> BuddyInterviewTrackContext:
    with db_session() as s:
        track_challenge = _platform.get_track_challenge_by_id(s, track_challenge_id)

        if (
            not track_challenge
            or not track_challenge.track_challenge_id
            or not track_challenge.challenge_id
            or track_challenge.bypass
        ):
            raise BadRequestError("Invalid quiz attempt")

        if track_challenge.user_id != user_id:
            raise ForbiddenError("You are not permitted to access this quiz.")

        challenge = _platform.get_challenge_by_id(s, track_challenge.challenge_id)
        buddy_type_id = _platform.get_challenge_type_id_by_type_key(s, ChallengeTypeKey.BUDDY_INTERVIEW)

        if not challenge or not challenge.challenge_type_id or buddy_type_id != challenge.challenge_type_id:
            raise BadRequestError("Invalid quiz attempt")

        return {
            "trackChallenge": {
                "trackChallengeId": track_challenge.track_challenge_id,
                "challengeId": track_challenge.challenge_id,
                "userId": track_challenge.user_id,
                "submitId": track_challenge.submit_id,
                "currentStep": track_challenge.current_step,
                "randomizedProblems": track_challenge.randomized_problems,
                "bypass": track_challenge.bypass,
                "solutionSubmitted": track_challenge.solution_submitted,
            }
        }
