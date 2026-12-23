"""Port of server/services/alan_interview/FetchUserAlanInterviewStatusUseCase/index.ts."""
from __future__ import annotations

from typing import Any, Optional

from buddy.db import db_session
from buddy.models.platform import ChallengeTypeKey
from buddy.services.buddy_interview import _platform
from buddy.services.buddy_interview._platform import UserChallengeState
from buddy.services.buddy_interview.fetch_user_buddy_interview_status_use_case.dto import (
    BuddyInterviewChallengeDto,
    FetchUserBuddyInterviewStatusBody,
    FetchUserBuddyInterviewStatusFilter,
    FetchUserBuddyInterviewStatusResponse,
)

__all__ = [
    "FetchUserBuddyInterviewStatusUseCase",
    "BuddyInterviewChallengeDto",
    "FetchUserBuddyInterviewStatusBody",
    "FetchUserBuddyInterviewStatusFilter",
    "FetchUserBuddyInterviewStatusResponse",
]


def _uniq(values: list[int]) -> list[int]:
    """lodash `_.uniq` — keeps first-occurrence order."""
    seen: set[int] = set()
    out: list[int] = []
    for v in values:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


class FetchUserBuddyInterviewStatusUseCase:
    def run(self, user_id: int, filter: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """`filter` is the FetchUserBuddyInterviewStatusFilter dict (`{"ids": [...]}`).
        Returns a FetchUserBuddyInterviewStatusResponse-shaped dict `{"challenges": [...]}`."""
        with db_session() as s:
            challenge_type_id = _platform.get_challenge_type_id_by_type_key(s, ChallengeTypeKey.BUDDY_INTERVIEW)

            if not challenge_type_id:
                raise _platform.ServerError(
                    "Buddy Interview challenge type is not found. Please contact support."
                )

            challenge_ids: list[int] = list((filter or {}).get("ids") or [])

            if len(challenge_ids) == 0:
                buddy_interview_challenges = _platform.get_by_challenge_type_id_and_active_true(s, challenge_type_id)
                challenge_ids = [c.challenge_id for c in buddy_interview_challenges]

            challenge_status: list[Optional[dict[str, Any]]] = []
            # TS runs these with Promise.all; sequential here (DB-only work).
            for challenge_id in _uniq(challenge_ids):
                alternative_challenge_id = _platform.get_alternative_challenge_id_for_user(s, user_id, challenge_id)

                challenge = _platform.get_challenge_by_id(s, alternative_challenge_id)

                if not challenge:
                    challenge_status.append(None)
                    continue

                status = _platform.get_challenge_status_for_user(
                    s,
                    {
                        "challengeId": challenge.challenge_id,
                        "challengeDuration": challenge.challenge_duration,
                        "challengeTypeId": challenge.challenge_type_id,
                    },
                    user_id,
                )

                state = (status or {}).get("state")
                stable_id = challenge.challenge_stable_id
                item: dict[str, Any] = {
                    "challengeId": challenge.challenge_id,
                    "challengeName": challenge.challenge_name,
                    "challengeDescription": challenge.challenge_description,
                    # `+challenge.challengeStableId`
                    "challengeStableId": _to_number(stable_id),
                    "passed": False
                    if state in (UserChallengeState.TODO, UserChallengeState.IN_PROGRESS)
                    else True,
                }
                # TS: `icon: challenge.icon ? getChallengeIconFullUrlByFilename(...) : undefined`
                # — an absent key (the DTO's `jf.string().optional()` rejects null).
                if challenge.icon:
                    item["icon"] = _platform.get_challenge_icon_full_url_by_filename(challenge.icon)
                current_state: dict[str, Any] = {"state": state}
                # `submitTime: buddyInterviewStatus?.submitTime` — undefined (absent) unless set.
                if "submitTime" in (status or {}):
                    current_state["submitTime"] = status["submitTime"]
                current_state["durationInSec"] = {
                    "total": (status or {}).get("challengeDurationInSec"),
                    "passed": (status or {}).get("timePassedInSec"),
                }
                challenge_status.append({**item, "currentState": current_state})

        return {"challenges": [c for c in challenge_status if c]}


def _to_number(value: Any) -> Any:
    """JS unary `+` on a string column: '' / null → 0, numeric strings → number, else NaN (None)."""
    if value is None or value == "":
        return 0
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f
