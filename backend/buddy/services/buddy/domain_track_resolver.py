"""Port of `server/services/alan/DomainTrackResolver.ts`.

Decides whether a challenge runs Buddy's domain-expertise track, and hands
the resolved domain/application/policy to the three steps that need it.

Two gates, both required:

  1. `dv2_challenge.alan_configuration.domain_interview` carries a non-empty
     `domain` AND `application`;
  2. `m1_domain`, `m4_domain` and `m5_scorer_domain` are all ACTIVE for that
     challenge in `alan_brain_prompts`.

Either gate alone is not enough, and the second is the one that matters
operationally: prompts are authored per challenge in the Buddy AI Prompts
admin, so a challenge can be configured for the domain track days before its
prompts are seeded. Switching on config alone would send those candidates
into an interview whose prompts do not exist yet — M1 would fall to the
scaffold plan and the session would be scored by the wrong rubric.

Failure mode is "stay general": any lookup error is logged and treated as
not-a-domain-challenge, because a general interview on a domain challenge is
a degraded screen, while a half-configured domain interview is a broken one.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from buddy.container import Container
from buddy.services.buddy.brain.domain_interview import (
    BUDDY_DOMAIN_INTERVIEW_TYPE,
    REQUIRED_DOMAIN_PROMPT_KEYS,
    parse_applications,
    resolve_hiring_policy,
)
from buddy.services.buddy.brain.prompt_store import PromptStore

logger = logging.getLogger("buddy.domain_track_resolver")


_JS_WS = (
    "\t\n\x0b\x0c\r \xa0\u1680"
    + "".join(chr(c) for c in range(0x2000, 0x200B))
    + "\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def _trimmed(value: Any) -> str:
    """TS `(value ?? '').trim()` — JS whitespace set; a non-string value has no
    `.trim` and throws a TypeError out of `resolve()` exactly as in TS."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(f"(value ?? '').trim is not a function (got {type(value).__name__})")
    return value.strip(_JS_WS)


class DomainTrackResolver:
    def __init__(self) -> None:
        self.prompt_store: PromptStore = Container.get(PromptStore)

    def resolve(self, track_challenge_id: Optional[int]) -> Optional[dict[str, Any]]:
        """Resolve the domain context (DomainInterviewContext dict) for a
        challenge, or None when either gate fails. Call at session creation to
        decide `interviewType`; call again per step (M1 / M4 / M5) to get the
        context for a session already stamped as domain — `resolve_for_session`
        is the guarded form for that."""
        if track_challenge_id is None:
            return None

        try:
            config = self.prompt_store.get_challenge_buddy_configuration(track_challenge_id)
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[DomainTrack] alan_configuration lookup failed; staying on the general track %s",
                {"trackChallengeId": track_challenge_id, "error": str(err)},
            )
            return None

        # `config?.domain_interview?.x` — any non-object along the path reads undefined.
        domain_interview = config.get("domain_interview") if isinstance(config, dict) else None
        if not isinstance(domain_interview, dict):
            domain_interview = {}
        domain = _trimmed(domain_interview.get("domain"))
        # The editor stores one Application field; a comma-separated list in it is
        # a multi-app anchor set. An `applications` array set directly in the JSON
        # config wins when both are present.
        applications = parse_applications(domain_interview.get("applications"))
        from_field = parse_applications(domain_interview.get("application"))
        anchor_set = applications if len(applications) > 0 else from_field
        application = anchor_set[0] if len(anchor_set) > 0 else ""
        if not domain or not application:
            return None

        try:
            prompts_ready = self.prompt_store.has_active_system_prompts(
                list(REQUIRED_DOMAIN_PROMPT_KEYS), track_challenge_id
            )
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "[DomainTrack] domain prompt probe failed; staying on the general track %s",
                {"trackChallengeId": track_challenge_id, "error": str(err)},
            )
            return None

        if not prompts_ready:
            # Loud on purpose: someone filled in the challenge config expecting a
            # domain interview and is about to get a general one instead.
            logger.warning(
                "[DomainTrack] challenge is configured for the domain track but not all "
                "domain prompts are active for it; staying on the general track %s",
                {
                    "trackChallengeId": track_challenge_id,
                    "domain": domain,
                    "applications": anchor_set,
                    "requiredPromptKeys": list(REQUIRED_DOMAIN_PROMPT_KEYS),
                },
            )
            return None

        context: dict[str, Any] = {
            "domain": domain,
            "application": application,
            "applications": anchor_set,
            "hiringPolicy": resolve_hiring_policy(domain_interview.get("hiring_policy")),
        }
        logger.info(
            "[DomainTrack] domain-expertise track resolved for challenge %s",
            {
                "trackChallengeId": track_challenge_id,
                "domain": domain,
                "application": application,
                "applications": anchor_set,
            },
        )
        return context

    def resolve_for_session(
        self, interview_type: Optional[str], track_challenge_id: Optional[int]
    ) -> Optional[dict[str, Any]]:
        """Context for a session already stamped `domain_expertise_screen`.

        The stamp on the session row is authoritative for WHICH track a session is
        on — this only re-reads the domain/application/policy VALUES for a session
        that is already on it. A session stamped domain whose challenge config has
        since been cleared still gets a context (from the stamp plus whatever
        config survives) rather than silently falling back to general mid-flight;
        a session on the general track always gets None.
        """
        if interview_type != BUDDY_DOMAIN_INTERVIEW_TYPE:
            return None
        context = self.resolve(track_challenge_id)
        if context:
            return context
        logger.error(
            "[DomainTrack] session is stamped as a domain interview but its challenge "
            "no longer resolves to one (config cleared, or domain prompts deactivated) %s",
            {"trackChallengeId": track_challenge_id, "error": "domain session lost its challenge configuration"},
        )
        return None
