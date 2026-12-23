"""Port of server/services/alan/FraudStackPipeline.ts.

M5 v4 fraud stack — orchestration of the three post-scorer layers the brain
team handed off on Nov 10 2026 (Tier 4 deep-media checks, Location v2, the
M5 v2.9 scorecard), as `BrainScoringPipeline` drives them on the M5 v3 tiered
path:

  1. `resolve_gates`  which layers are switched on for the session's
                      challenge — one active prompt row per layer, the same
                      per-challenge rollout switch every other Buddy prompt
                      uses. Nothing runs on a challenge with no rows.
  2. `start`          kicks off Tier 4 (media + vision calls) and Location v2
                      (one small LLM call + the classifier) IN PARALLEL with
                      the tiered M5 calls, so their latency is hidden behind
                      Tier 2 / Tier 3. Both are non-fatal: a failure reads as
                      "unavailable", never as a verdict.
  3. (pipeline)       Location v2 supersedes the legacy location judgement
                      before the tiers are combined; R13 / R14 run after the
                      counter rules (`fraud_stack_rules`).
  4. `write_scorecard` the v2.9 call over the final report blob.

Regular Buddy flow only (the brain team: "For now Buddy flow"): the domain
track has its own scoring pipeline and never reaches this service.

Local port notes: the TS promises become `concurrent.futures.Future`s on a
small thread pool (PORTING.md rule 8); `handle["tier4"].result()` /
`handle["locationV2"].result()` stand in for `await handle.tier4` /
`await handle.locationV2`. Both futures settle to None on failure (logged),
never raise.
"""
from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Optional, TypedDict

from buddy.container import Container
from buddy.db import db_session

logger = logging.getLogger("buddy.fraud_stack_pipeline")


class FraudStackGates(TypedDict, total=False):
    tier4: dict[str, Any]  # Tier4Gates: {identity, curtain, video} → SystemPromptConfig | None
    locationExtractor: Any  # SystemPromptConfig | None
    scorecard: Any  # SystemPromptConfig | None
    # True when at least one layer is switched on.
    enabled: bool


class LocationV2Outcome(TypedDict, total=False):
    block: dict[str, Any]  # LocationV2Block
    extractor: dict[str, Any]  # LocationV2ExtractorOutcome


class FraudStackHandle(TypedDict, total=False):
    """The in-flight layers; both settle to None on failure (logged), never raise."""

    gates: FraudStackGates
    tier4: "Future[Optional[dict[str, Any]]]"
    locationV2: "Future[Optional[LocationV2Outcome]]"


def _resolved(value: Any) -> "Future[Any]":
    """`Promise.resolve(value)`."""
    f: "Future[Any]" = Future()
    f.set_result(value)
    return f


class FraudStackPipeline:
    def __init__(self) -> None:
        # Tier 4 + Location v2 for one session, alongside the tiered M5 calls.
        # Post-session scoring runs a handful of sessions at a time
        # (`BUDDY_JOB_WORKERS`), so a small shared pool is enough.
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="buddy-fraud-stack")

    # Collaborators (TypeDI constructor injection in TS) — resolved lazily.
    @property
    def tier4_runner(self):
        from buddy.services.buddy.brain.tier4.tier4_runner import Tier4Runner

        return Container.get(Tier4Runner)

    @property
    def location_extractor(self):
        from buddy.services.buddy.brain.location_v2_extractor import LocationV2Extractor

        return Container.get(LocationV2Extractor)

    @property
    def scorecard_writer(self):
        from buddy.services.buddy.brain.m5_scorecard_writer import M5ScorecardWriter

        return Container.get(M5ScorecardWriter)

    def resolve_gates(self, track_challenge_id: Optional[int]) -> FraudStackGates:
        from buddy.services.buddy.brain.tier4.tier4_runner import any_tier4_gate

        tier4 = self.tier4_runner.resolve_gates(track_challenge_id)
        location_extractor = self.location_extractor.resolve_prompt(track_challenge_id)
        scorecard = self.scorecard_writer.resolve_prompt(track_challenge_id)
        return {
            "tier4": tier4,
            "locationExtractor": location_extractor,
            "scorecard": scorecard,
            "enabled": any_tier4_gate(tier4) or location_extractor is not None or scorecard is not None,
        }

    def start(self, args: dict[str, Any]) -> FraudStackHandle:
        """`args`: `{session, gates, transcriptPairs}`."""
        from buddy.services.buddy.brain.tier4.tier4_runner import any_tier4_gate

        session = args["session"]
        gates: FraudStackGates = args["gates"]
        session_id = session.id

        def run_tier4() -> Optional[dict[str, Any]]:
            try:
                return self.tier4_runner.run({"sessionId": session_id, "gates": gates["tier4"]})
            except Exception as err:  # noqa: BLE001
                logger.error(
                    "[FraudStack] Tier 4 run failed; recorded as unavailable %s",
                    {"sessionId": session_id},
                    exc_info=err,
                )
                return None

        def run_location() -> Optional[LocationV2Outcome]:
            try:
                return self._run_location_v2(session, gates["locationExtractor"], args["transcriptPairs"])
            except Exception as err:  # noqa: BLE001
                logger.error(
                    "[FraudStack] Location v2 failed; recorded as unavailable "
                    "(legacy location rule stays) %s",
                    {"sessionId": session_id},
                    exc_info=err,
                )
                return None

        tier4 = self._executor.submit(run_tier4) if any_tier4_gate(gates["tier4"]) else _resolved(None)
        location_v2 = (
            self._executor.submit(run_location) if gates.get("locationExtractor") else _resolved(None)
        )
        return {"gates": gates, "tier4": tier4, "locationV2": location_v2}

    def write_scorecard(self, args: dict[str, Any], resolved: Any) -> dict[str, Any]:
        return self.scorecard_writer.write(args, resolved)

    def _run_location_v2(
        self, session: Any, prompt: Any, pairs: list[dict[str, Any]]
    ) -> LocationV2Outcome:
        """`run.py:run_location_v2`: profile country, consent-IP country and the
        browser timezone off the session, the said-country off the extractor,
        then the five-problem classifier.

        Profile country: `developer_detail.country`, the source of truth behind
        the brain's `curated.phase1_dev_level_data.country` (confirmed Nov 12
        2026), falling back to `country_id` → `tpm_countries` — see
        `profile_country_from_developer_detail`.
        """
        from buddy.repositories.developer_detail_repository import get_profile_country_by_user_id
        from buddy.services.buddy.brain.scoring.location_signals import country_from_ip_location
        from buddy.services.buddy.brain.scoring.location_v2 import (
            classify_location_v2,
            profile_country_from_developer_detail,
            to_location_v2_block,
        )

        with db_session() as s:
            detail = get_profile_country_by_user_id(s, session.user_id)
        extractor = self.location_extractor.extract(
            {
                "sessionId": session.id,
                "pairs": pairs,
                "trackChallengeId": session.track_challenge_id,
            },
            prompt,
        )
        profile = profile_country_from_developer_detail(detail)
        browser_metadata = session.browser_metadata
        result = classify_location_v2(
            {
                "profileCountry": profile["country"],
                "candidateSaidCountry": extractor["said"]["countryIso"],
                "deviceCountry": country_from_ip_location(session.consent_ip_location),
                "browserTimezone": browser_metadata.get("browserTimezone")
                if isinstance(browser_metadata, dict)
                else None,
            }
        )
        block = to_location_v2_block(
            result,
            {"city": extractor["said"].get("city"), "verbatim": extractor["said"].get("verbatim")},
        )
        logger.info(
            "[FraudStack] Location v2 classified %s",
            {
                "sessionId": session.id,
                "problem": block.get("problem"),
                "profileCountry": block.get("profileCountry"),
                "profileCountrySource": profile.get("source"),
                "candidateSaidCountry": block.get("candidateSaidCountry"),
                "deviceCountry": block.get("deviceCountry"),
                "browserTimezone": block.get("browserTimezone"),
                "browserTzCountryGuess": block.get("browserTzCountryGuess"),
                "utcOffsetTolerant": block.get("utcOffsetTolerant"),
                "extractorLatencyMs": extractor.get("latencyMs"),
            },
        )
        return {"block": block, "extractor": extractor}
