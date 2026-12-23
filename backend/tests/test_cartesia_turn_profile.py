"""Port of `test/server/unit/services/alan/CartesiaTurnProfile.test.ts` (every case).

TS → Python mapping of the two infra-bound cases:
* "is what the STT config exposes to RealtimeTokenService" — the TS reads
  `Properties.externalServicesConfig.buddy.stt.cartesia.turnDetection`; the
  local `RealtimeTokenService` falls back to `BUDDY_CARTESIA_TURN_DETECTION`
  directly, so the check is that a mint with no override returns exactly it.
* "survives NewResponseBuilder validation" — validated through the FastAPI
  response model `PostBuddyRealtimeTokenResponse`.
"""
from __future__ import annotations

import copy
import importlib.util
import math

import pytest

from buddy.api.schemas.buddy_sessions import PostBuddyRealtimeTokenResponse
from buddy.services.buddy import constants as constants_module
from buddy.services.buddy.constants import (
    BUDDY_CARTESIA_TURN_DETECTION,
    BUDDY_CARTESIA_TURN_LIMITS,
    BUDDY_CARTESIA_TURN_PROFILE,
    BUDDY_CARTESIA_TURN_PROFILES,
    BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS,
)
from buddy.services.buddy.turn_detection import resolve_buddy_cartesia_turn_detection


# ── Buddy Cartesia turn detection ─────────────────────────────────────────────


def test_ships_with_the_patient_profile_selected():
    # Tripwire for the shipped decision, not an invariant.
    assert BUDDY_CARTESIA_TURN_PROFILE == "patient"


def test_derives_the_wire_values_from_the_selected_profile_never_a_second_copy():
    assert BUDDY_CARTESIA_TURN_DETECTION == {
        "profile": BUDDY_CARTESIA_TURN_PROFILE,
        "source": "code",
        **BUDDY_CARTESIA_TURN_PROFILES[BUDDY_CARTESIA_TURN_PROFILE],
    }


def test_is_unaffected_by_env_vars_no_deployment_can_revert_it_to_balanced(monkeypatch):
    # Re-evaluate the module (as a fresh, separate module object) with the old
    # env names set to prove they are inert rather than merely unused.
    monkeypatch.setenv("BUDDY_CARTESIA_STT_TURN_PROFILE", "responsive")
    monkeypatch.setenv("BUDDY_CARTESIA_STT_TURN_END_TIMEOUT_MS", "640")
    spec = importlib.util.spec_from_file_location("_buddy_constants_reloaded", constants_module.__file__)
    reloaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reloaded)  # type: ignore[union-attr]
    assert reloaded.BUDDY_CARTESIA_TURN_DETECTION == BUDDY_CARTESIA_TURN_DETECTION


def test_patient_waits_longer_than_balanced_before_ending_a_turn():
    patient = BUDDY_CARTESIA_TURN_PROFILES["patient"]
    balanced = BUDDY_CARTESIA_TURN_PROFILES["balanced"]
    assert patient["endThreshold"] < balanced["endThreshold"]
    assert patient["eagerEndThreshold"] < balanced["eagerEndThreshold"]
    assert patient["endTimeoutMs"] > balanced["endTimeoutMs"]


def test_keeps_every_shipped_profile_inside_the_ranges_cartesia_accepts():
    for profile in BUDDY_CARTESIA_TURN_PROFILES.values():
        assert 0.5 <= profile["startThreshold"] <= 0.9
        assert 0.3 <= profile["eagerEndThreshold"] <= 0.6
        assert 0.05 <= profile["endThreshold"] <= 0.5
        assert 640 <= profile["endTimeoutMs"] <= 11200


def test_keeps_strict_start_gt_eager_end_gt_end_ordering_for_every_shipped_profile():
    for profile in BUDDY_CARTESIA_TURN_PROFILES.values():
        assert profile["startThreshold"] > profile["eagerEndThreshold"]
        assert profile["eagerEndThreshold"] > profile["endThreshold"]


def test_is_what_the_stt_config_exposes_to_realtime_token_service(monkeypatch):
    monkeypatch.delenv("BUDDY_TURN_DETECTION", raising=False)
    monkeypatch.delenv("BUDDY_TURN_PROFILE", raising=False)
    from buddy.services.buddy.realtime_token_service import RealtimeTokenService

    svc = RealtimeTokenService()
    assert svc.mint_token("sess-1", 42)["turnDetection"] == BUDDY_CARTESIA_TURN_DETECTION
    assert svc.mint_token("sess-1")["turnDetection"] == BUDDY_CARTESIA_TURN_DETECTION


# ── PostBuddyRealtimeTokenResponse ────────────────────────────────────────────


def test_survives_response_validation_with_the_nested_thresholds_intact():
    payload = {
        "accessToken": "tok_123",
        "expiresAt": 1893456000,
        "model": "ink-2",
        "sampleRate": 16000,
        "encoding": "pcm_s16le",
        "apiVersion": "2026-08-14",
        "turnDetection": BUDDY_CARTESIA_TURN_DETECTION,
    }
    result = PostBuddyRealtimeTokenResponse.model_validate(payload)
    assert result.turnDetection == BUDDY_CARTESIA_TURN_DETECTION
    assert result.model_dump()["turnDetection"] == BUDDY_CARTESIA_TURN_DETECTION


# ── resolveBuddyCartesiaTurnDetection (GrowthBook override) ───────────────────

PATIENT = BUDDY_CARTESIA_TURN_PROFILES["patient"]
_UNDEFINED = object()


def _resolve(flag_value):
    if flag_value is _UNDEFINED:
        return resolve_buddy_cartesia_turn_detection(None)
    return resolve_buddy_cartesia_turn_detection(flag_value)


@pytest.mark.parametrize(
    "label,flag_value",
    [
        ("undefined", _UNDEFINED),
        ("null", None),
        ("false (flag not served)", False),
        ("an empty string", ""),
        ("whitespace", "   "),
    ],
)
def test_falls_back_to_the_code_default_when_growthbook_says_nothing(label, flag_value):
    resolved = _resolve(flag_value)
    assert resolved.get("rejection") is None
    assert resolved["turnDetection"] == BUDDY_CARTESIA_TURN_DETECTION
    assert resolved["turnDetection"]["source"] == "code"


def test_applies_a_partial_override_on_top_of_the_code_default():
    resolved = resolve_buddy_cartesia_turn_detection({"endThreshold": 0.05})
    assert resolved.get("rejection") is None
    assert resolved["turnDetection"] == {
        "profile": "custom",
        "source": "growthbook",
        "startThreshold": PATIENT["startThreshold"],
        "eagerEndThreshold": PATIENT["eagerEndThreshold"],
        "endThreshold": 0.05,
        "endTimeoutMs": PATIENT["endTimeoutMs"],
    }


def test_accepts_the_full_four_value_object():
    resolved = resolve_buddy_cartesia_turn_detection(
        {"profile": "patient", "startThreshold": 0.8, "eagerEndThreshold": 0.3, "endThreshold": 0.05, "endTimeoutMs": 8000}
    )
    assert resolved.get("rejection") is None
    assert resolved["turnDetection"]["source"] == "growthbook"
    assert resolved["turnDetection"]["endThreshold"] == 0.05


def test_accepts_a_bare_profile_name_for_a_string_typed_flag():
    resolved = resolve_buddy_cartesia_turn_detection("balanced")
    assert resolved.get("rejection") is None
    assert resolved["turnDetection"] == {
        "profile": "balanced",
        "source": "growthbook",
        **BUDDY_CARTESIA_TURN_PROFILES["balanced"],
    }


def test_accepts_json_handed_over_as_a_string_and_numbers_typed_as_strings():
    assert resolve_buddy_cartesia_turn_detection('{"endThreshold": 0.05}')["turnDetection"]["endThreshold"] == 0.05
    assert resolve_buddy_cartesia_turn_detection({"endThreshold": "0.05"})["turnDetection"]["endThreshold"] == 0.05


def test_labels_the_resolved_numbers_with_the_preset_they_match_for_logs():
    assert resolve_buddy_cartesia_turn_detection({"profile": "responsive"})["turnDetection"]["profile"] == "responsive"
    # Reconstructing a preset field by field still gets the preset's name.
    assert (
        resolve_buddy_cartesia_turn_detection({**BUDDY_CARTESIA_TURN_PROFILES["balanced"]})["turnDetection"]["profile"]
        == "balanced"
    )


@pytest.mark.parametrize(
    "label,flag_value",
    [
        ("endThreshold under the 0.05 floor", {"endThreshold": 0.01}),
        ("endThreshold over the 0.5 ceiling", {"endThreshold": 0.8}),
        ("startThreshold over the 0.9 ceiling", {"startThreshold": 0.95}),
        ("eagerEndThreshold under the 0.3 floor", {"eagerEndThreshold": 0.1}),
        ("endTimeoutMs over the 11200 ceiling", {"endTimeoutMs": 20000}),
        ("a fractional endTimeoutMs", {"endTimeoutMs": 8000.5}),
        ("eagerEnd above start", {"startThreshold": 0.5, "eagerEndThreshold": 0.6}),
        ("end equal to eagerEnd", {"eagerEndThreshold": 0.3, "endThreshold": 0.3}),
        ("a misspelled key", {"endThresold": 0.05}),
        ("an unknown profile name", {"profile": "very_patient"}),
        ("a bare unknown profile name", "very_patient"),
        ("a non-numeric threshold", {"endThreshold": "soon"}),
        ("a null threshold", {"endThreshold": None}),
        ("NaN", {"endThreshold": math.nan}),
        ("malformed JSON", '{"endThreshold": '),
        ("a bare number", 0.05),
        ("an array", [0.8, 0.3, 0.05, 8000]),
        ("true", True),
    ],
)
def test_rejects_anything_cartesia_would_refuse_the_handshake_for(label, flag_value):
    resolved = resolve_buddy_cartesia_turn_detection(flag_value)
    assert isinstance(resolved.get("rejection"), str)
    assert resolved["turnDetection"] == BUDDY_CARTESIA_TURN_DETECTION
    assert resolved["turnDetection"]["source"] == "code"


def test_never_returns_values_outside_cartesias_ranges_whatever_the_flag_says():
    inputs = [
        _UNDEFINED,
        False,
        "patient",
        "balanced",
        "responsive",
        {"endThreshold": 0.05},
        {"endThreshold": 0.001},
        {"startThreshold": 99},
        {"profile": "responsive", "endTimeoutMs": 11200},
        {"nonsense": True},
        '{"endTimeoutMs": 640}',
        [],
    ]
    for flag in inputs:
        td = _resolve(flag)["turnDetection"]
        for field in BUDDY_CARTESIA_TURN_THRESHOLD_FIELDS:
            limit = BUDDY_CARTESIA_TURN_LIMITS[field]
            assert td[field] >= limit["min"]
            assert td[field] <= limit["max"]
        assert td["startThreshold"] > td["eagerEndThreshold"]
        assert td["eagerEndThreshold"] > td["endThreshold"]


def test_does_not_mutate_the_preset_table_or_the_code_default():
    before_profiles = copy.deepcopy(BUDDY_CARTESIA_TURN_PROFILES)
    before_default = copy.deepcopy(BUDDY_CARTESIA_TURN_DETECTION)
    resolve_buddy_cartesia_turn_detection({"profile": "patient", "endThreshold": 0.05})
    assert BUDDY_CARTESIA_TURN_PROFILES["patient"]["endThreshold"] == 0.1
    assert BUDDY_CARTESIA_TURN_DETECTION["endThreshold"] == 0.1
    assert BUDDY_CARTESIA_TURN_PROFILES == before_profiles
    assert BUDDY_CARTESIA_TURN_DETECTION == before_default
