"""Port of server/services/alan_interview/FetchAllActiveAlanInterviewChallengesForAdminUserUsecase/index.ts."""
from __future__ import annotations

from typing import Any

from buddy.db import db_session
from buddy.errors import NotFoundError
from buddy.models.platform import ChallengeTypeKey
from buddy.services.buddy_interview import _platform
from buddy.services.buddy_interview.fetch_all_active_buddy_interview_challenges_for_admin_user_usecase.dto import (
    ActiveBuddyInterviewChallengeInfoDto,
    BuddyInterviewChallengeInfo,
)

__all__ = [
    "FetchAllActiveBuddyInterviewChallengesForAdminUserUsecase",
    "ActiveBuddyInterviewChallengeInfoDto",
    "BuddyInterviewChallengeInfo",
]


class FetchAllActiveBuddyInterviewChallengesForAdminUserUsecase:
    # (GrowthBookClient / FeatureFlagStatusService are injected in the TS but unused.)

    def run(self) -> list[dict[str, Any]]:
        """Mirrors the RLHF active listing for the Buddy Interview challenge type.
        1. Fetch the Buddy Interview type id from dv2_challenge_type.
        2. Fetch all active Buddy Interview challenges from dv2_challenge.
        3. Map to the active challenge DTO.
        Returns a list of ActiveBuddyInterviewChallengeInfoDto-shaped dicts."""
        with db_session() as s:
            challenge_type_id = _platform.get_challenge_type_id_by_type_key(s, ChallengeTypeKey.BUDDY_INTERVIEW)

            if not challenge_type_id:
                raise _platform.ServerError(
                "Buddy Interview challenge type is not found. Please contact support."
                )

            buddy_interview_challenges = _platform.get_active_challenge_data(s, challenge_type_id)

        if not buddy_interview_challenges:
            raise NotFoundError("Buddy Interview challenges are not found.")

        return [{"challenge": self._map(c)} for c in buddy_interview_challenges]

    @staticmethod
    def _map(c: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "challengeId": c["challengeId"],
            "challengeDescription": c.get("challengeDescription"),
            "challengeName": c["challengeName"],
        }
        # `icon: ... ? getChallengeIconFullUrlByFilename(icon) : undefined` → absent key.
        if c.get("icon"):
            out["icon"] = _platform.get_challenge_icon_full_url_by_filename(c["icon"])
        out.update(
            {
                "challengeStableId": c["challengeStableId"],
                "challengeTypeId": c["challengeTypeId"],
                "maxScore": c["maxScore"],
                "challengeVersionId": c["challengeVersionId"],
                "passScoreId": c["passScoreId"],
                "passScore": c["passScore"],
                "passProblems": c["passProblems"],
                "isVetsmithClonedFlowId": c["isVetsmithClonedFlowId"],
                "typeKey": c["typeKey"],
                "passCriteriaType": c["passCriteriaType"],
            }
        )
        return out
