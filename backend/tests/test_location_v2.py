"""Port of test/server/unit/services/alan/M5FraudStack.test.ts — the parts that
cover Location v2: scoring/LocationV2 (timezone tolerance + the five-problem
classifier + the profile-country picker), scoring/TranscriptPairs and the
LocationV2Extractor helpers.

Added on top of the upstream cases (nothing upstream covers them):
  - `LocationV2Extractor.extract` against a fake brain (success, repaired
    JSON, error propagation, the caller-resolved prompt);
  - the zoneinfo side of `utc_offset_hours` (fixed instants, DST, zone-name
    resolution) — the TS leans on `Intl` for all of it;
  - `DeveloperDetailRepository.get_profile_country_by_user_id`, the local
    twin of the hosted profile-country query.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine
from sqlalchemy.orm import Session

from buddy.models.platform import DeveloperDetail
from buddy.repositories import developer_detail_repository as ddr
from buddy.repositories.developer_detail_repository import DeveloperDetailRepository
from buddy.services.buddy.brain.brain_llm_client import BrainCallArgs, BrainCallResult, TokenUsage
from buddy.services.buddy.brain.location_v2_extractor import (
    LOCATION_EXTRACTOR_PAIR_COUNT,
    M5_LOCATION_EXTRACTOR_PROMPT_KEY,
    LocationV2Extractor,
    build_location_extractor_user_message,
    normalise_candidate_said,
)
from buddy.services.buddy.brain.prompt_store import SystemPromptConfig
from buddy.services.buddy.brain.scoring import location_v2
from buddy.services.buddy.brain.scoring.location_v2 import (
    COUNTRY_TZ_PRIMARY,
    classify_location_v2,
    countries_within_tz_tolerance,
    guess_country_from_tz,
    normalise_location_v2_country,
    profile_country_from_developer_detail,
    to_location_v2_block,
    tz_for_country,
    tz_matches_country,
    utc_offset_hours,
)
from buddy.services.buddy.brain.scoring.transcript_pairs import build_evidence_index, pair_transcript_turns
from buddy.services.buddy.types.enums import TurnRole

UTC = timezone.utc


# ── Location v2 — tz_tolerance.py ───────────────────────────────────────────


class TestLocationV2TimezoneTolerance:
    def test_reads_utc_offsets_including_iana_aliases(self):
        assert utc_offset_hours("Asia/Kolkata") == 5.5
        assert utc_offset_hours("Asia/Calcutta") == 5.5
        assert utc_offset_hours("America/New_York") in (-5, -4)
        assert utc_offset_hours("Not/AZone") is None
        assert utc_offset_hours(None) is None

    def test_guesses_the_country_from_the_zone_exact_inverse_first_then_the_first_table_offset_match(self):
        assert guess_country_from_tz("Asia/Kolkata") == "IN"
        assert guess_country_from_tz("Asia/Calcutta") == "IN"
        assert guess_country_from_tz("Asia/Almaty") == "KZ"
        assert guess_country_from_tz("Europe/Istanbul") == "TR"
        assert guess_country_from_tz(None) is None
        assert guess_country_from_tz("Not/AZone") is None
        assert list(COUNTRY_TZ_PRIMARY)[0] == "IN"

    def test_applies_the_1h_tolerance_between_countries_and_between_a_browser_zone_and_a_country(self):
        assert countries_within_tz_tolerance("IN", "KZ") is True
        assert countries_within_tz_tolerance("IN", "US") is False
        assert countries_within_tz_tolerance("IN", "XX") is False
        assert tz_matches_country("Asia/Kolkata", "IN") is True
        assert tz_matches_country("Asia/Karachi", "US") is False
        assert tz_matches_country(None, "US") is False


# ── Location v2 — classifier.py ─────────────────────────────────────────────

BASE = {
    "profileCountry": "India",
    "candidateSaidCountry": "IN",
    "deviceCountry": "IN",
    "browserTimezone": "Asia/Kolkata",
}


class TestLocationV2Classifier:
    def test_normalises_iso_codes_and_the_reference_name_table_else_null(self):
        assert normalise_location_v2_country("India") == "IN"
        assert normalise_location_v2_country("in") == "IN"
        assert normalise_location_v2_country("United States") == "US"
        assert normalise_location_v2_country("Narnia") is None
        assert normalise_location_v2_country("") is None
        assert normalise_location_v2_country(None) is None

    def test_problem_2_when_the_candidate_never_stated_a_location_highest_precedence(self):
        r = classify_location_v2(
            {**BASE, "candidateSaidCountry": "BLANK", "deviceCountry": "US", "browserTimezone": "Asia/Karachi"}
        )
        assert r["problem"] == "PROBLEM_2"
        assert r["candidateSaidCountry"] == "BLANK"
        assert re.search(r"did not state a location", r["narrative"])

    def test_problem_5_for_a_us_device_with_a_non_us_browser_zone_ahead_of_problem_3(self):
        r = classify_location_v2(
            {**BASE, "candidateSaidCountry": "IN", "deviceCountry": "US", "browserTimezone": "Asia/Kolkata"}
        )
        assert r["problem"] == "PROBLEM_5"
        assert re.search(r"US-impersonation pattern", r["narrative"])

    def test_problem_3_when_said_device_and_browser_zone_are_three_different_countries(self):
        r = classify_location_v2(
            {**BASE, "candidateSaidCountry": "IN", "deviceCountry": "GB", "browserTimezone": "Europe/Berlin"}
        )
        assert r["problem"] == "PROBLEM_3"
        assert r["browserTzCountryGuess"] == "DE"

    def test_problem_4_when_said_and_device_agree_but_the_browser_zone_is_elsewhere_non_us(self):
        r = classify_location_v2({**BASE, "browserTimezone": "Europe/Berlin"})
        assert r["problem"] == "PROBLEM_4"
        assert re.search(r"outside the US and outside the expected zone", r["narrative"])

    def test_problem_1_when_the_said_country_contradicts_the_profile_country(self):
        r = classify_location_v2({**BASE, "profileCountry": "United States"})
        assert r["problem"] == "PROBLEM_1"
        assert r["profileCountry"] == "US"
        assert re.search(r"Turing profile country is US", r["narrative"])

    def test_is_clean_when_everything_agrees_with_the_reference_narrative(self):
        r = classify_location_v2(BASE)
        assert r["problem"] is None
        assert r["narrative"] == "Location signals are consistent (said=IN, device=IN, tz=IN)."
        assert r["utcOffsetTolerant"] is False

    def test_reproduces_the_brains_sample_session_no_device_country_aliased_zone(self):
        r = classify_location_v2(
            {
                "profileCountry": "IN",
                "candidateSaidCountry": "IN",
                "deviceCountry": None,
                "browserTimezone": "Asia/Calcutta",
            }
        )
        assert r["problem"] is None
        assert r["browserTzCountryGuess"] == "IN"
        # The TS (like JS) prints a missing signal as `null` where the Python reference prints `None`.
        assert r["narrative"] == "Location signals are consistent (said=IN, device=None, tz=IN).".replace(
            "None", "null"
        )

    def test_suppresses_problem_1_and_problem_3_inside_the_same_timezone_tolerance(self):
        r = classify_location_v2(
            {
                "profileCountry": "India",
                "candidateSaidCountry": "KZ",
                "deviceCountry": "IN",
                "browserTimezone": "Asia/Kolkata",
            }
        )
        assert r["problem"] is None
        assert r["utcOffsetTolerant"] is True
        assert re.search(r"Same-timezone tolerance applied", r["narrative"])

    def test_does_not_read_an_unknown_said_value_as_a_country_and_never_as_blank(self):
        r = classify_location_v2({**BASE, "candidateSaidCountry": "XYZ"})
        assert r["problem"] is None
        assert r["candidateSaidCountry"] == "XYZ"

    def test_builds_the_camelcase_m5_block_with_the_extractor_extras(self):
        block = to_location_v2_block(classify_location_v2(BASE), {"city": "Bangalore", "verbatim": "in Bangalore"})
        expected = {
            "profileCountry": "IN",
            "candidateSaidCountry": "IN",
            "deviceCountry": "IN",
            "browserTimezone": "Asia/Kolkata",
            "browserTzCountryGuess": "IN",
            "utcOffsetTolerant": False,
            "problem": None,
            "candidateSaidCity": "Bangalore",
            "candidateSaidVerbatim": "in Bangalore",
        }
        assert {k: block[k] for k in expected} == expected
        assert set(block) == set(expected) | {"narrative"}


# ── transcript pairing ──────────────────────────────────────────────────────

TURNS = [
    {
        "role": TurnRole.INTERVIEWER,
        "contentText": "Hi Rajeev, thanks for making time — where are you joining us from today?",
    },
    {
        "role": TurnRole.CANDIDATE,
        "contentText": "From Bangalore, India.",
        "responseStartLatencyMs": 2149,
        "answerClassification": "answered",
    },
    {"role": TurnRole.INTERVIEWER, "contentText": "Great. Tell me about HPE."},
    {"role": TurnRole.INTERVIEWER, "contentText": "Still there?"},
    {"role": TurnRole.CANDIDATE, "contentText": "Yes, at HPE I worked on iLO."},
    {"role": TurnRole.CANDIDATE, "contentText": "orphan answer"},
]


class TestTranscriptPairs:
    def test_pairs_each_buddy_question_with_the_candidate_turn_that_follows_it(self):
        pairs = pair_transcript_turns(TURNS)
        assert [p["q"] for p in pairs] == ["Q1", "Q2", "Q3"]
        assert pairs[0] == {
            "q": "Q1",
            "question": TURNS[0]["contentText"],
            "candidateResponse": "From Bangalore, India.",
            "candidateResponseDelayMs": 2149,
            "candidateAnswerClassification": "answered",
        }
        assert pairs[1]["q"] == "Q2"
        assert pairs[1]["candidateResponse"] == ""
        assert pairs[1]["candidateResponseDelayMs"] is None
        assert pairs[1]["candidateAnswerClassification"] is None
        assert pairs[2]["q"] == "Q3"
        assert pairs[2]["question"] == "Still there?"
        assert pairs[2]["candidateResponse"] == "Yes, at HPE I worked on iLO."

    def test_indexes_evidence_by_the_first_six_words_of_the_question(self):
        assert build_evidence_index(pair_transcript_turns(TURNS))[0] == {
            "q": "Q1",
            "topic": "Hi Rajeev, thanks for making time",
        }
        assert build_evidence_index(pair_transcript_turns(TURNS))[2] == {"q": "Q3", "topic": "Still there?"}

    # Local: the pipeline hands over `BuddyInterviewTurn` rows (DB column names,
    # role as the stored string), where the TS hands over its entities.
    def test_reads_buddy_interview_turn_rows_like_the_ts_reads_its_entities(self):
        rows = [
            SimpleNamespace(
                role=t["role"].value,
                content_text=t.get("contentText"),
                response_start_latency_ms=t.get("responseStartLatencyMs"),
                answer_classification=t.get("answerClassification"),
            )
            for t in TURNS
        ]
        assert pair_transcript_turns(rows) == pair_transcript_turns(TURNS)
        assert pair_transcript_turns([{**t, "role": t["role"].value} for t in TURNS]) == pair_transcript_turns(TURNS)


# ── extractor user message + normaliser ─────────────────────────────────────


def _pairs(n: int) -> list[dict[str, Any]]:
    return [
        {
            "q": f"Q{i + 1}",
            "question": f"q{i + 1}",
            "candidateResponse": f"a{i + 1}",
            "candidateResponseDelayMs": None,
            "candidateAnswerClassification": None,
        }
        for i in range(n)
    ]


class TestLocationV2ExtractorHelpers:
    def test_formats_the_first_five_pairs_as_the_reference_does(self):
        msg = build_location_extractor_user_message(_pairs(7))
        assert len(msg.split("\n\n")) == 5
        assert msg.startswith("[Q1] BUDDY: q1\nCANDIDATE: a1")
        assert "[Q6]" not in msg

    def test_normalises_the_extractor_answer_like_llm_extract_py(self):
        assert normalise_candidate_said({"country_iso": "uk", "city": "London", "verbatim": "from London"}) == {
            "countryIso": "GB",
            "city": "London",
            "verbatim": "from London",
        }
        assert normalise_candidate_said({"country_iso": "BLANK", "city": None}) == {
            "countryIso": "BLANK",
            "city": None,
            "verbatim": "",
        }
        assert normalise_candidate_said({"country_iso": "IND"})["countryIso"] == "BLANK"
        assert normalise_candidate_said({"countryIso": "in"})["countryIso"] == "IN"
        assert normalise_candidate_said(None)["countryIso"] == "BLANK"


# ── profile country from developer_detail ───────────────────────────────────


class TestProfileCountryFromDeveloperDetail:
    def test_prefers_developer_detail_country_then_the_country_id_reference(self):
        assert profile_country_from_developer_detail(
            {"country": "India", "countryCode": "US", "countryName": "United States"}
        ) == {"country": "India", "source": "developer_detail.country"}
        assert profile_country_from_developer_detail(
            {"country": None, "countryCode": "us", "countryName": "United States"}
        ) == {"country": "us", "source": "developer_detail.country_id"}
        assert profile_country_from_developer_detail(
            {"country": "  ", "countryCode": None, "countryName": "Pakistan"}
        ) == {"country": "Pakistan", "source": "developer_detail.country_id"}

    def test_skips_a_free_text_country_the_classifier_cannot_read_and_reports_an_empty_profile(self):
        assert profile_country_from_developer_detail(
            {"country": "Bharat", "countryCode": "IN", "countryName": "India"}
        ) == {"country": "IN", "source": "developer_detail.country_id"}
        assert profile_country_from_developer_detail(
            {"country": "Narnia", "countryCode": None, "countryName": None}
        ) == {"country": None, "source": None}
        assert profile_country_from_developer_detail(None) == {"country": None, "source": None}


# ════════════════════════════════════════════════════════════════════════════
# Local additions
# ════════════════════════════════════════════════════════════════════════════

# ── LocationV2Extractor.extract with a fake brain ───────────────────────────

PROMPT = SystemPromptConfig(content="EXTRACTOR SYSTEM PROMPT", modelName="gpt-x-mini", promptId="prompt-7", version="LOC-1.0")


class FakeBrain:
    def __init__(self, text: str = "", error: Optional[Exception] = None) -> None:
        self.text = text
        self.error = error
        self.calls: list[BrainCallArgs] = []

    def call(self, args: BrainCallArgs) -> BrainCallResult:
        self.calls.append(args)
        if self.error is not None:
            raise self.error
        return BrainCallResult(
            text=self.text,
            usage=TokenUsage(inputTokens=321, outputTokens=17),
            latencyMs=456,
            model=args.model or "default-model",
        )


class FakePromptStore:
    def __init__(self, prompt: Optional[SystemPromptConfig] = PROMPT) -> None:
        self.prompt = prompt
        self.lookups: list[tuple[str, Optional[int]]] = []

    def try_get_system_prompt_with_model(self, key: str, track_challenge_id: Optional[int]) -> Optional[SystemPromptConfig]:
        self.lookups.append((key, track_challenge_id))
        return self.prompt


def _args(n_pairs: int = 7, track_challenge_id: Optional[int] = 12) -> dict[str, Any]:
    return {"sessionId": "sess-1", "pairs": _pairs(n_pairs), "trackChallengeId": track_challenge_id}


class TestLocationV2Extractor:
    def test_resolve_prompt_reads_the_active_extractor_row(self):
        store = FakePromptStore()
        extractor = LocationV2Extractor(FakeBrain(), store)
        assert extractor.resolve_prompt(12) is PROMPT
        assert store.lookups == [(M5_LOCATION_EXTRACTOR_PROMPT_KEY, 12)]
        assert LocationV2Extractor(FakeBrain(), FakePromptStore(None)).resolve_prompt(None) is None

    def test_success_sends_the_first_five_pairs_and_normalises_the_answer(self):
        brain = FakeBrain('{"country_iso": "uk", "city": " London ", "verbatim": "I am joining from London"}')
        store = FakePromptStore()
        outcome = LocationV2Extractor(brain, store).extract(_args())

        assert outcome == {
            "said": {"countryIso": "GB", "city": "London", "verbatim": "I am joining from London"},
            "inputTokens": 321,
            "outputTokens": 17,
            "latencyMs": 456,
            "repaired": False,
            "promptVersion": "LOC-1.0",
            "modelName": "gpt-x-mini",
        }
        assert store.lookups == [(M5_LOCATION_EXTRACTOR_PROMPT_KEY, 12)]
        (call,) = brain.calls
        assert call.model == "gpt-x-mini"
        assert call.system == "EXTRACTOR SYSTEM PROMPT"
        assert call.user == build_location_extractor_user_message(_pairs(LOCATION_EXTRACTOR_PAIR_COUNT))
        assert call.user.count("BUDDY: ") == 5 and "[Q6]" not in call.user
        assert call.maxTokens == 150
        assert call.sessionId == "sess-1"
        assert call.callType == "m5_location_extractor"
        assert call.promptId == "prompt-7"
        assert call.temperature is None and call.reasoningEffort is None
        # Reference: response_format json_object.
        assert getattr(call, "jsonObject", True) is True

    def test_a_blank_answer_stays_blank(self):
        brain = FakeBrain('```json\n{"country_iso": "BLANK", "city": null, "verbatim": ""}\n```')
        outcome = LocationV2Extractor(brain, FakePromptStore()).extract(_args(2))
        assert outcome["said"] == {"countryIso": "BLANK", "city": None, "verbatim": ""}
        assert outcome["repaired"] is False

    def test_truncated_json_is_repaired_and_flagged(self):
        # max_tokens is 150: a long verbatim quote can be cut mid-string.
        brain = FakeBrain('{"country_iso": "IN", "city": "Pune", "verbatim": "I am based out of Pu')
        outcome = LocationV2Extractor(brain, FakePromptStore()).extract(_args(3))
        assert outcome["repaired"] is True
        # The repair keeps the complete fields and drops the one that was cut
        # (same as the TS for this payload); a missing verbatim reads as ''.
        assert outcome["said"] == {"countryIso": "IN", "city": "Pune", "verbatim": ""}

    def test_a_caller_resolved_prompt_skips_the_store(self):
        brain = FakeBrain('{"countryIso": "in"}')
        store = FakePromptStore(None)
        resolved = SystemPromptConfig(content="RESOLVED", modelName=None, promptId="prompt-9", version="LOC-2.0")
        outcome = LocationV2Extractor(brain, store).extract(_args(), resolved)
        assert store.lookups == []
        assert outcome["said"]["countryIso"] == "IN"
        assert outcome["promptVersion"] == "LOC-2.0" and outcome["modelName"] is None
        assert brain.calls[0].system == "RESOLVED" and brain.calls[0].model is None
        assert brain.calls[0].promptId == "prompt-9"

    def test_no_active_prompt_raises_before_any_llm_call(self):
        brain = FakeBrain("{}")
        with pytest.raises(RuntimeError) as err:
            LocationV2Extractor(brain, FakePromptStore(None)).extract(_args(track_challenge_id=None))
        assert str(err.value) == (
            "[brain/LocationV2Extractor] no active m5_location_extractor prompt for trackChallengeId=null"
        )
        with pytest.raises(RuntimeError, match=r"trackChallengeId=4051$"):
            LocationV2Extractor(brain, FakePromptStore(None)).extract(_args(track_challenge_id=4051))
        assert brain.calls == []

    def test_a_brain_error_propagates_untouched(self):
        # The upstream divergence from the reference: an infrastructure failure
        # must NOT read as `BLANK` (→ PROBLEM_2 → an UNCERTAIN floor).
        class BrainDown(Exception):
            pass

        error = BrainDown("Brain LLM circuit breaker is open")
        with pytest.raises(BrainDown) as err:
            LocationV2Extractor(FakeBrain(error=error), FakePromptStore()).extract(_args())
        assert err.value is error

    @pytest.mark.parametrize("text", ["", "I could not find a location.", "{", "}{"])
    def test_unparseable_json_raises_instead_of_reading_as_blank(self, text):
        brain = FakeBrain(text)
        with pytest.raises(RuntimeError) as err:
            LocationV2Extractor(brain, FakePromptStore()).extract(_args())
        assert str(err.value) == "[brain/LocationV2Extractor] unparseable JSON for session sess-1"
        assert len(brain.calls) == 1

    def test_extractor_output_feeds_the_classifier_block(self):
        brain = FakeBrain('{"country_iso": "in", "city": "Bangalore", "verbatim": "From Bangalore, India."}')
        said = LocationV2Extractor(brain, FakePromptStore()).extract(_args(1))["said"]
        block = to_location_v2_block(classify_location_v2({**BASE, "candidateSaidCountry": said["countryIso"]}), said)
        assert block["problem"] is None
        assert block["candidateSaidCity"] == "Bangalore"
        assert block["candidateSaidVerbatim"] == "From Bangalore, India."


# ── utc_offset_hours on zoneinfo ────────────────────────────────────────────


@contextmanager
def clock(*ymdhms: int):
    original = location_v2._now
    location_v2._now = lambda: datetime(*ymdhms, tzinfo=UTC)
    try:
        yield
    finally:
        location_v2._now = original


class TestUtcOffsetHoursOnZoneinfo:
    def test_fixed_instants_follow_dst(self):
        assert utc_offset_hours("America/New_York", datetime(2020, 1, 15, 12, tzinfo=UTC)) == -5
        assert utc_offset_hours("America/New_York", datetime(2020, 7, 15, 12, tzinfo=UTC)) == -4
        # The switch itself: 2020-03-08 07:00:00Z is 02:00 EST → 03:00 EDT.
        assert utc_offset_hours("America/New_York", datetime(2020, 3, 8, 6, 59, 59, tzinfo=UTC)) == -5
        assert utc_offset_hours("America/New_York", datetime(2020, 3, 8, 7, 0, 0, tzinfo=UTC)) == -4
        assert utc_offset_hours("Europe/London", datetime(2021, 6, 1, tzinfo=UTC)) == 1
        assert utc_offset_hours("Australia/Sydney", datetime(2021, 1, 1, tzinfo=UTC)) == 11
        assert utc_offset_hours("Australia/Sydney", datetime(2021, 7, 1, tzinfo=UTC)) == 10

    def test_fractional_offsets(self):
        when = datetime(2021, 6, 15, 12, tzinfo=UTC)
        assert utc_offset_hours("Asia/Kathmandu", when) == 5.75
        assert utc_offset_hours("Australia/Adelaide", when) == 9.5
        assert utc_offset_hours("Pacific/Chatham", when) == 12.75
        assert utc_offset_hours("America/St_Johns", when) == -2.5

    def test_a_naive_datetime_is_utc_and_an_aware_one_is_the_same_instant(self):
        naive = datetime(2020, 3, 8, 7, 0, 0)
        aware = datetime(2020, 3, 8, 7, 0, 0, tzinfo=UTC)
        elsewhere = aware.astimezone(timezone(timedelta(hours=5, minutes=30)))
        assert utc_offset_hours("America/New_York", naive) == -4
        assert utc_offset_hours("America/New_York", aware) == -4
        assert utc_offset_hours("America/New_York", elsewhere) == -4
        assert utc_offset_hours("America/New_York", naive.replace(microsecond=999_000) - timedelta(seconds=1)) == -5

    def test_zone_names_resolve_like_intl(self):
        when = datetime(2021, 1, 15, 12, tzinfo=UTC)
        # ASCII case-insensitive, on every OS.
        assert utc_offset_hours("asia/kolkata", when) == 5.5
        assert utc_offset_hours("ASIA/KOLKATA", when) == 5.5
        assert utc_offset_hours("america/argentina/buenos_aires", when) == -3
        # Links and ICU's legacy ids.
        assert utc_offset_hours("US/Eastern", when) == -5
        assert utc_offset_hours("Etc/GMT+5", when) == -5
        assert utc_offset_hours("UTC", when) == 0
        assert utc_offset_hours("IST", when) == 5.5
        assert utc_offset_hours("pst", when) == -8
        assert utc_offset_hours("US/Pacific-New", when) == -8
        # Intl stringifies its `timeZone` option.
        assert utc_offset_hours(["Asia/Kolkata"], when) == 5.5

    @pytest.mark.parametrize(
        "name",
        [
            "", " ", "Not/AZone", "Asia", "Asia/", "/Asia/Kolkata", "../UTC", "posix/UTC", "right/UTC", "localtime",
            "posixrules", " Asia/Kolkata", "Asia/Kolkata ", "Asia/Kolkata\n", "Asia/Kolkata", "+05:30", "GMT+5",
            "UTC+5", "Etc/GMT+13", "India", "IN", 0, 5, True, False, [], {}, {"timeZone": "UTC"},
            # ICU-only ids with their own rules — a known gap, see location_v2._ICU_LEGACY_ZONE_ALIASES.
            "SystemV/EST5EDT",
        ],
    )
    def test_unknown_zone_names_read_as_none(self, name):
        assert utc_offset_hours(name, datetime(2021, 1, 15, 12, tzinfo=UTC)) is None
        assert guess_country_from_tz(name) is None
        assert tz_matches_country(name, "US") is False

    def test_the_default_when_is_now(self):
        with clock(2020, 1, 15, 12):
            assert utc_offset_hours("America/New_York") == -5
        with clock(2020, 7, 15, 12):
            assert utc_offset_hours("America/New_York") == -4

    def test_tz_for_country_is_case_insensitive_and_table_only(self):
        assert tz_for_country("in") == "Asia/Kolkata"
        assert tz_for_country("US") == "America/New_York"
        assert tz_for_country("NL") is None  # in the name table, not in the zone table
        assert tz_for_country(" IN") is None  # no trimming here — the classifier normalises first
        assert tz_for_country("") is None and tz_for_country(None) is None

    def test_dst_moves_a_zone_in_and_out_of_the_tolerance(self):
        # Saskatchewan keeps UTC-6 all year; New York is UTC-5 in winter, UTC-4 in summer.
        with clock(2023, 1, 15, 12):
            assert tz_matches_country("America/Regina", "US") is True
            assert countries_within_tz_tolerance("US", "MX") is True
        with clock(2023, 7, 15, 12):
            assert tz_matches_country("America/Regina", "US") is False
            assert countries_within_tz_tolerance("US", "MX") is False
            assert tz_matches_country("America/Regina", "US", 2) is True
            assert countries_within_tz_tolerance("US", "MX", 2.0) is True

    def test_the_classifier_reads_the_clock(self):
        inp = {"profileCountry": "US", "candidateSaidCountry": "US", "deviceCountry": "US",
               "browserTimezone": "America/Regina"}
        with clock(2023, 1, 15, 12):
            winter = classify_location_v2(inp)
        with clock(2023, 7, 15, 12):
            summer = classify_location_v2(inp)
        assert winter["browserTzCountryGuess"] == summer["browserTzCountryGuess"] == "MX"
        assert winter["problem"] is None
        assert winter["narrative"] == "Location signals are consistent (said=US, device=US, tz=MX)."
        assert summer["problem"] == "PROBLEM_5"
        assert summer["narrative"] == (
            "Device IP resolves to United States but browser timezone is America/Regina (likely MX). "
            "Candidate browser indicates a different location compared to their profile — US-impersonation pattern."
        )

    def test_narratives_verbatim(self):
        with clock(2021, 1, 15, 12):
            p2 = classify_location_v2({**BASE, "candidateSaidCountry": " blank "})
            p3 = classify_location_v2({**BASE, "deviceCountry": "GB", "browserTimezone": "Europe/Berlin"})
            p4 = classify_location_v2({**BASE, "browserTimezone": "Europe/Berlin"})
            p1 = classify_location_v2({**BASE, "profileCountry": "United States"})
            none = classify_location_v2({})
        assert p2["candidateSaidCountry"] == "BLANK"
        assert p2["narrative"] == (
            "Candidate did not state a location in the opening turns. We cannot cross-check their stated country "
            "against device signals, which removes a key verification anchor."
        )
        assert p3["narrative"] == (
            "Three location signals all point to different countries: candidate said IN, device IP GB, browser "
            "timezone Europe/Berlin (DE). Live location not the same as profile or stated location."
        )
        assert p4["narrative"] == (
            "Candidate and device agree on IN, but browser timezone is Europe/Berlin (DE) — outside the US and "
            "outside the expected zone. Live location from browser contradicts profile or stated location."
        )
        assert p1["narrative"] == (
            "Candidate said they are in IN but their Turing profile country is US. loc_candidate_said doesn't "
            "match loc_profile — direct contradiction between onboarding and interview declarations."
        )
        assert none == {
            "profileCountry": None,
            "candidateSaidCountry": None,
            "deviceCountry": None,
            "browserTimezone": None,
            "browserTzCountryGuess": None,
            "utcOffsetTolerant": False,
            "problem": None,
            "narrative": "Location signals are consistent.",
        }


# ── DeveloperDetailRepository.get_profile_country_by_user_id ────────────────


def _hosted_schema() -> tuple[MetaData, Table, Table]:
    """The hosted columns the query reads (developer_detail + tpm_countries)."""
    meta = MetaData()
    d = Table(
        "developer_detail", meta,
        Column("id", Integer, primary_key=True),
        Column("user_id", Integer, nullable=False),
        Column("country", String(100)),
        Column("country_id", Integer),
    )
    c = Table(
        "tpm_countries", meta,
        Column("id", Integer, primary_key=True),
        Column("code", String(8)),
        Column("name", String(100)),
    )
    return meta, d, c


class TestDeveloperDetailProfileCountry:
    def test_hosted_shape_joins_country_id_to_tpm_countries(self):
        meta, d, c = _hosted_schema()
        engine = create_engine("sqlite://")
        meta.create_all(engine)
        with Session(engine) as db:
            db.execute(c.insert(), [{"id": 1, "code": "IN", "name": "India"}, {"id": 2, "code": "US", "name": "United States"}])
            db.execute(d.insert(), [
                {"id": 1, "user_id": 101, "country": "India", "country_id": 2},
                {"id": 2, "user_id": 102, "country": None, "country_id": None},
                {"id": 3, "user_id": 103, "country": None, "country_id": 999},  # dangling reference
                {"id": 4, "user_id": 104, "country": "  ", "country_id": 1},
            ])

            def read(user_id: int) -> Any:
                row = db.execute(ddr._profile_country_select(d, c, user_id)).mappings().first()
                return dict(row) if row is not None else None

            assert read(101) == {"country": "India", "countryCode": "US", "countryName": "United States"}
            assert read(102) == {"country": None, "countryCode": None, "countryName": None}
            assert read(103) == {"country": None, "countryCode": None, "countryName": None}
            assert read(104) == {"country": "  ", "countryCode": "IN", "countryName": "India"}
            assert read(999) is None
            # … and on through the picker, as FraudStackPipeline.runLocationV2 does.
            assert profile_country_from_developer_detail(read(101)) == {
                "country": "India", "source": "developer_detail.country"}
            assert profile_country_from_developer_detail(read(104)) == {
                "country": "IN", "source": "developer_detail.country_id"}
            assert profile_country_from_developer_detail(read(103)) == {"country": None, "source": None}
            assert profile_country_from_developer_detail(read(999)) == {"country": None, "source": None}

    def test_columns_the_local_schema_lacks_read_as_null(self):
        _meta, d_full, c_full = _hosted_schema()
        meta = MetaData()
        d_min = Table("developer_detail", meta, Column("id", Integer, primary_key=True), Column("user_id", Integer))
        c_no_code = Table("tpm_countries", meta, Column("id", Integer, primary_key=True), Column("name", String(100)))
        engine = create_engine("sqlite://")
        _meta.create_all(engine)
        with Session(engine) as db:
            db.execute(c_full.insert(), [{"id": 1, "code": "IN", "name": "India"}])
            db.execute(d_full.insert(), [{"id": 1, "user_id": 7, "country": "India", "country_id": 1}])

            def read(d: Table, c: Optional[Table]) -> Any:
                return dict(db.execute(ddr._profile_country_select(d, c, 7)).mappings().one())

            # No `country` / `country_id` on developer_detail: nothing to read, nothing to join on.
            assert read(d_min, c_full) == {"country": None, "countryCode": None, "countryName": None}
            # No tpm_countries table at all.
            assert read(d_full, None) == {"country": "India", "countryCode": None, "countryName": None}
            # tpm_countries without `code`.
            assert read(d_full, c_no_code) == {"country": "India", "countryCode": None, "countryName": "India"}

    def test_against_the_local_developer_detail_model(self, monkeypatch):
        table = DeveloperDetail.__table__
        countries = DeveloperDetail.metadata.tables["tpm_countries"]
        engine = create_engine("sqlite://")
        table.create(engine)
        countries.create(engine)
        # The local model carries the hosted profile-country columns.
        assert {"country", "country_id"} <= set(table.c.keys())
        repo = DeveloperDetailRepository()
        with Session(engine) as db:
            db.execute(countries.insert().values(id=5, code="IN", name="India"))
            db.execute(table.insert().values(user_id=77, country="India"))
            db.execute(table.insert().values(user_id=79, country=None, country_id=5))
            expected = {"country": "India", "countryCode": None, "countryName": None}
            assert repo.get_profile_country_by_user_id(db, 79) == {
                "country": None, "countryCode": "IN", "countryName": "India"}
            assert repo.get_profile_country_by_user_id(db, 77) == expected
            assert ddr.get_profile_country_by_user_id(db, 77) == expected
            assert repo.get_profile_country_by_user_id(db, 78) is None

            # `None` for the session → the repository opens its own unit of work.
            @contextmanager
            def fake_db_session():
                yield db

            monkeypatch.setattr(ddr, "db_session", fake_db_session)
            assert repo.get_profile_country_by_user_id(None, 77) == expected
            assert ddr.get_profile_country_by_user_id(None, 78) is None
